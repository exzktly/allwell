"""The agent worker with the real app behind it: the command the MCP server starts, in a process of its own.

Slow lane: each test starts the app once. Nothing is stubbed in the first; the second slows the gating pass, whose timing
is what the test is about.
"""

from __future__ import annotations

import base64
import hashlib
import json
from pathlib import Path

import pytest

from tests._agent_worker import AgentProcess
from tests.fixtures.mini_dataset import build_mini_dataset

pytestmark = [pytest.mark.slow, pytest.mark.timeout(300)]

#: Applied by the gate: gfp above 115 leaves 12, 13, 18 and 18 of each well's 18 cells.
_GATED = {"A01": 12, "A02": 13, "B01": 18, "B02": 18}


def _snapshot(root: Path) -> dict:
    """The dataset's own files by content; the read cache beside its tables is All-Well's."""
    return {str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(root.rglob("*"))
            if p.is_file() and ".aw_parquet" not in p.parts}


def _edit(path: Path, **blocks) -> None:
    path.write_text(json.dumps({**(json.loads(path.read_text()) if path.exists() else {}), **blocks}))


def _configured(root: Path) -> Path:
    """The mini dataset in the in/ and out/ layout, with something saved of every kind."""
    out = build_mini_dataset(root / "out", n_fovs=2)
    (root / "in").mkdir()
    _edit(out / "pipeline_info.json",
          cell_gating={"fluor_gates": {"gfp": 115.0}, "thresh_frac_on": {"mcherry": 61.0}},
          sample_definitions={"schema_version": 2, "well_labels": {}, "notes": "", "plot_groups": [], "current_id": None,
                              "selections": [{"id": "s1", "name": "Treated", "wells": ["B02", "H12", "A02"]}]},
          variables={"schema_version": 1, "assignments": {"v1": {"B01": "d1"}},
                     "variables": [{"id": "v1", "name": "Dose", "kind": "number", "unit": "uM",
                                    "values": [{"id": "d1", "label": "10", "number": 10.0}]}]})
    _edit(out / "persistence.json", schema_version=1, view_state={"use_fov_replicates": True},
          saved_plots=[{"id": "p1", "created_at": "2026-01-01T00:00:00", "tab": "Bar Plots", "title": "GFP at 48 h",
                        "png_filename": "p1.png", "params": {}}])
    return root


def test_the_worker_opens_describes_refuses_and_moves_on(tmp_path):
    first = _configured(tmp_path / "exp1")
    second = build_mini_dataset(tmp_path / "plain")
    empty = tmp_path / "empty"
    empty.mkdir()
    before = _snapshot(first), _snapshot(second)
    with AgentProcess(tmp_path) as worker:
        (worker.state / "allwell-boot.log").write_text("the open window's log")
        assert {"open_dataset", "describe_dataset", "shutdown"} <= set(worker.hello["methods"])
        opened = worker.ask("open_dataset", path=str(first))["result"]
        assert (opened["path"], opened["name"], opened["cells"]) == (str(first), "exp1", 144)
        assert opened["fields_per_well"]["B02"] == ["1", "2"]
        assert opened["gates"] == [{"kind": "fluorescence", "channel": "gfp", "keeps_above": 115.0}]
        assert [c["on_above"] for c in opened["cutoffs"]] == [None, 61.0, None]
        assert opened["groups"] == [{"name": "Treated", "wells": ["B02", "A02"], "wells_not_in_dataset": ["H12"]}]
        assert opened["variables"][0]["values"] == [{"label": "10 uM", "number": 10.0, "wells": ["B01"]}]
        assert opened["replicate_unit"] == "field"
        assert opened["saved_plots"] == [{"id": "p1", "title": "GFP at 48 h", "kind": "Bar Plots",
                                           "saved_by_agent": False}]

        assert "Unknown key in params 'folder'" in worker.ask("describe_dataset", folder="x")["error"]["message"]
        assert worker.send("{")["error"]["message"].startswith("The request is not JSON")
        assert worker.ask("describe_dataset")["result"] == opened, "a refused request changes nothing"

        # The app answers this folder with a message box.
        error = worker.ask("open_dataset", path=str(empty))["error"]
        assert error == {"kind": "refused", "message": f"No CSVs: No .csv or .csv.gz files found in: {empty}. "
                                                       "No dataset is open now."}
        assert worker.ask("describe_dataset")["error"]["message"].startswith("No dataset is open.")

        # Nothing of the first dataset is carried to the second.
        plain = worker.ask("open_dataset", path=str(second))["result"]
        assert (plain["path"], plain["cells"], plain["replicate_unit"]) == (str(second), 72, "well")
        assert [plain[k] for k in ("gates", "groups", "variables", "saved_plots", "notices")] == [[]] * 5
        assert [c["on_above"] for c in plain["cutoffs"]] == [None, None, None]
        assert worker.ask("open_dataset", path=str(first))["result"] == opened
        assert worker.ask("shutdown")["result"] == {}
        assert worker.proc.wait(60) == 0
    assert (_snapshot(first), _snapshot(second)) == before
    assert (worker.state / "allwell-boot.log").read_text() == "the open window's log"
    assert not (worker.state / "settings.ini").exists(), "the person's recent datasets are theirs"


_SLOW_GATING = """
import sys, time
import allwell_agent as A
from review.features.home.cell_gating.controller import GatingWorker
run = GatingWorker._run_inner
def slowly(self):
    time.sleep(1.5)
    if "torn" in str(self._ctx.state.dataset.data_dir): raise ValueError("no such column")
    run(self)
GatingWorker._run_inner = slowly
def counted(worker, params):
    from review.core import plot_hold
    from review.data.data_loading import df_included_mask, get_rows
    ctx = worker.app._ctx
    return {"held": plot_hold.held_for(ctx), "metric": ctx.state.channel.active_metric, "cells": {w: int(df_included_mask(get_rows(ctx, w)).sum())
                                                       for w in ctx.state.dataset.well_paths}}
A.METHODS_HERE["describe_dataset"] = counted
sys.exit(A.main())
"""


def test_a_plot_drawn_by_the_worker_is_a_picture_and_what_it_shows(tmp_path):
    first = _configured(tmp_path / "exp1")
    before = _snapshot(first)
    with AgentProcess(tmp_path) as worker:
        assert "draw_plot" in worker.hello["methods"]
        assert worker.ask("open_dataset", path=str(first))["ok"]
        described = worker.ask("describe_dataset")["result"]
        # B02 in field 1 and 2 at 24 h, mCherry: 51.75 + 15 + 24 = 90.75, and 3 more.
        ask = {"kind": "Bar Plots", "channel": "mcherry", "groups": [{"name": "late", "wells": ["B02"]}],
               "timepoints_h": [24.0]}
        result = worker.ask("draw_plot", **ask)["result"]
        assert base64.b64decode(result["png"]).startswith(b"\x89PNG")
        drawn = result["drawn"]
        assert (drawn["channel"], drawn["timepoints_h"], drawn["replicate_unit"]) == ("mcherry", [24.0], "field")
        assert drawn["cells_counted"]["in_words"] == ["A cell counts only when its gfp is > 115.",
                                                      "A cell is ON when its mcherry is > 61."]
        row, = drawn["values"]
        assert (row["group"], row["n"]) == ("late", 2)
        assert (row["value"], row["spread"]) == pytest.approx((92.25, 1.5))
        error = worker.ask("draw_plot", **{**ask, "channel": "cy5"})["error"]
        assert error["kind"] == "refused" and error["message"].startswith("Unknown channel 'cy5'. Available: gfp, mcherry")
        # Neither the draw nor the refusal is seen by the next request. Each draw writes a file of its own.
        again = worker.ask("draw_plot", **ask)["result"]
        assert {**again, "picture_files": None} == {**result, "picture_files": None}
        assert len(again["picture_files"]) == len(result["picture_files"]) == 1
        assert again["picture_files"] != result["picture_files"]
        # A plate map is read beside the open dataset, whose own variables and groups stay as they are.
        plate_map = tmp_path / "map.csv"
        plate_map.write_text("Well,Drug\nB2,X\nA1,X\nC5,Y\n")
        read = worker.ask("read_plate_map", path=str(plate_map))["result"]
        assert read["dataset"] == {"path": str(first), "name": "exp1", "wells_only_in_map": ["C05"],
                                   "wells_only_in_dataset": ["A02", "B01"]}
        assert [(g["name"], g["wells"], g["wells_in_dataset"]) for g in read["group_sizes"]] == [("X", 2, 2), ("Y", 1, 0)]
        assert worker.ask("describe_dataset")["result"] == described
    assert _snapshot(first) == before


def test_the_saved_gates_are_applied_before_the_open_is_answered(tmp_path):
    from tests.fixtures.nanowell_dataset import build_nanowell_dataset

    gated, torn = build_mini_dataset(tmp_path / "gated"), build_mini_dataset(tmp_path / "torn")
    for path in (gated, torn):
        _edit(path / "pipeline_info.json", cell_gating={"fluor_gates": {"gfp": 115.0}})
    _edit(gated / "persistence.json", schema_version=1, view_state={"active_metric": "total_intensity"})
    plain = build_mini_dataset(tmp_path / "plain")
    nanowells = build_nanowell_dataset(tmp_path / "nanowells")
    near = {"match": "all", "conditions": [{"field": "ring", "op": "le", "a": 21}, {"field": "n0", "op": "ge", "a": 6}]}
    _edit(nanowells / "out" / "persistence.json", schema_version=1,
          nanowell={"baseline": "tp:24h", "subset": near, "saved_subsets": {"Near and busy": near}})
    with AgentProcess(tmp_path, _SLOW_GATING) as worker:
        assert worker.ask("open_dataset", path=str(gated))["ok"]
        assert worker.ask("describe_dataset")["result"] == {"held": "", "metric": "total_intensity", "cells": _GATED}
        error = worker.ask("open_dataset", path=str(torn))["error"]
        assert error["kind"] == "failed" and "saved gates could not be applied: no such column" in error["message"]
        said = worker.ask("open_dataset", path=str(nanowells))["result"]["nanowells"]
        # The page's metrics on a dataset with one channel and no size classes: which of them need a channel named.
        assert {m["name"]: m["needs_channel"] for m in said.pop("metrics")} == {
            "n": False, "c": False, "brightness": True, "signal": True, "count_fc": False, "log2_count_fc": False,
            "confluence_fc": False, "brightness_fc": True, "signal_fc": True, "growth_rate": False,
            "occupancy_class": False}
        row = {"name": "Near and busy", "conditions": "Ring (steps from the centre) ≤21 and Starting cells ≥6"}
        assert said == {"saved_subsets": [row], "active_subset": {**row, "app_default": True}, "baseline": "tp:24h"}
        # A dataset without them, straight after: the page's choices do not travel either.
        assert worker.ask("open_dataset", path=str(plain))["result"]["nanowells"] is None
        # Nor the metric, which the gated dataset saved and this one did not.
        assert worker.ask("open_dataset", path=str(gated))["ok"] and worker.ask("open_dataset", path=str(plain))["ok"]
        assert worker.ask("describe_dataset")["result"] == {"held": "", "metric": "mean_intensity",
                                                            "cells": dict.fromkeys(_GATED, 18)}
