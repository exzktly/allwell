"""What an agent saves, through the real processes: the worker that saves it, a worker that opens the dataset afterwards, and
the headless report. Slow lane: each process starts the app once.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys

import pytest

from tests._agent_worker import AgentProcess
from tests._repo_scan import REPO_ROOT
from tests.test_agent_worker_app import _configured, _snapshot

pytestmark = [pytest.mark.slow, pytest.mark.timeout(400)]


def _read(path) -> dict:
    return json.loads(path.read_text())


def test_groups_from_a_map_and_plots_of_them_are_there_when_the_dataset_is_opened_again(tmp_path):
    root = _configured(tmp_path / "exp1")
    out = root / "out"
    before, info, doc = _snapshot(root), _read(out / "pipeline_info.json"), _read(out / "persistence.json")
    plate_map = tmp_path / "map.csv"
    # Against plate order, with a well the dataset lacks; the person's own group holds B02 and A02.
    plate_map.write_text("Well,Drug\nB1,Y\nA1,X\nC5,Y\n")
    with AgentProcess(tmp_path) as worker:
        opened = worker.ask("open_dataset", path=str(root))["result"]
        proposal = worker.ask("read_plate_map", path=str(plate_map))["result"]["proposal"]
        saved = worker.ask("save_groups", plate_map=proposal)["result"]
        assert saved["changes"]["groups_added"] == ["Y", "X"] or saved["changes"]["groups_added"] == ["X", "Y"]
        assert saved["wells_only_in_map"] == ["C05"]
        # No groups asked for: the ones just saved are the dataset's own.
        bars = worker.ask("draw_plot", kind="Bar Plots", channel="mcherry", timepoints_h=[24.0])["result"]
        assert [g["name"] for g in bars["drawn"]["groups"]] == ["Treated", *saved["changes"]["groups_added"]]
        cells = worker.ask("draw_plot", kind="Scatter Plot", channel="mcherry", channel_y="gfp",
                           groups=[{"name": "late", "wells": ["B02", "B01"]}], timepoints_h=[48.0])["result"]
        plots = [worker.ask("save_plot", figure_id=f["figure_id"], title=t)["result"]
                 for f, t in ((bars, "Reporter by drug"), (cells, "Late wells"))]
        assert [p["saved_as"] for p in plots] == ["plot", "plot"], plots
        error = worker.ask("remove_saved_plot", plot_id="p1")["error"]
        assert error["kind"] == "refused" and "saved by a person" in error["message"]
        described = worker.ask("describe_dataset")["result"]
    changed = {k for k, v in _snapshot(root).items() if before.get(k) != v}
    pictures = {f"out/saved_plots/{p['plot_id']}.{ext}" for p in plots for ext in ("png", "svg")}
    assert changed == {"out/pipeline_info.json", "out/persistence.json", "out/provenance.jsonl"} | pictures
    now, now_doc = _read(out / "pipeline_info.json"), _read(out / "persistence.json")
    assert {k for k in now if now[k] != info.get(k)} == {"sample_definitions", "variables"}
    assert {k for k in now_doc if now_doc[k] != doc.get(k)} == {"saved_plots"}
    assert now_doc["saved_plots"][0] == doc["saved_plots"][0]

    with AgentProcess(tmp_path) as worker:
        again = worker.ask("open_dataset", path=str(root))["result"]
        assert again == described
        assert [g["name"] for g in again["groups"]] == ["Treated", *saved["changes"]["groups_added"]]
        assert [v["name"] for v in again["variables"]] == ["Dose", "Drug"] and again["gates"] == opened["gates"]
        # The gallery's order, newest first.
        assert [(p["title"], p["saved_by_agent"]) for p in again["saved_plots"]] == [
            ("Late wells", True), ("Reporter by drug", True), ("GFP at 48 h", False)]
        assert "There is no figure" in worker.ask("save_plot", figure_id=bars["figure_id"], title="t")["error"]["message"]

    # The report draws the figures the agent was shown.
    report = tmp_path / "report"
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen", PYTHONPATH=str(REPO_ROOT), ALLWELL_STATE_DIR=str(tmp_path / "state"))
    proc = subprocess.run([sys.executable, str(REPO_ROOT / "allwell_report.py"), "--dataset", str(root), "--output",
                           str(report)], cwd=REPO_ROOT, env=env, capture_output=True, text=True, timeout=300)
    drawn = {p["id"]: p for p in _read(report / "manifest.json")["plots"]}
    for plot in plots:
        assert drawn[plot["plot_id"]]["status"] == "drawn", (drawn, proc.stderr[-2000:])
        picture = report / drawn[plot["plot_id"]]["png"]
        assert picture.read_bytes() == (out / "saved_plots" / f"{plot['plot_id']}.png").read_bytes(), plot["title"]

    # Everything is put back but the log of it: what was there before can be had again.
    with AgentProcess(tmp_path) as worker:
        assert worker.ask("open_dataset", path=str(root))["ok"]
        for plot in plots:
            assert worker.ask("remove_saved_plot", plot_id=plot["plot_id"])["result"]["removed"] is True
        assert worker.ask("save_groups", restore=saved["before"])["ok"]
    assert (_read(out / "pipeline_info.json"), _read(out / "persistence.json")) == (info, doc)
    assert _snapshot(root).keys() - before.keys() == {"out/provenance.jsonl"}
