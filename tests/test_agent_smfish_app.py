"""The smFISH requests asked of the real worker process, beside the app's own page on a copy of the same dataset.

Slow lane: it starts the app twice, once in the worker. The answers themselves are ``tests/test_agent_smfish_image.py`` and
``test_agent_smfish_save.py``; this is that they arrive from a dataset the app opened itself, that the tables saved are byte for
byte those *Apply global threshold* writes, and that a figure drawn next has the counts.
"""

from __future__ import annotations

import base64
import csv
import json
import shutil

import pytest

from tests._agent_worker import AgentProcess
from tests.fixtures.smfish_dataset import WELLS, build_smfish_dataset, extra_of

pytestmark = [pytest.mark.slow, pytest.mark.timeout(400)]


def _tables(root) -> dict:
    return {p.name: p.read_bytes() for p in (root / "out").glob("*.csv")}


def test_the_worker_shows_and_saves_what_the_page_does(viewer_app, qtbot, tmp_path):
    from PySide6.QtWidgets import QMessageBox

    from review.features.smfish import tab_view

    asked = build_smfish_dataset(tmp_path / "asked", smfish=("cy5",))
    by_hand = tmp_path / "by_hand"
    shutil.copytree(asked, by_hand)
    frame = {"well": "B02", "fov": "2", "timepoint_h": 48}
    extra = extra_of("B02", "2", 48)
    untouched = _tables(asked)
    with AgentProcess(tmp_path) as worker:
        assert worker.ask("smfish_image", well="A01")["error"]["message"].startswith("No dataset is open.")
        assert worker.ask("save_spot_counts", channel="cy5", threshold=5)["error"]["message"].startswith("No dataset is open.")
        assert worker.ask("open_dataset", path=str(asked / "out"))["ok"]
        got = worker.ask("smfish_image", **frame, threshold=5)["result"]
        assert base64.b64decode(got["png"]).startswith(b"\x89PNG") and got["drawn"]["spots"]["on_the_image_shown"] == 3 + extra
        assert _tables(asked) == untouched
        # A figure of a column that is not there yet, then of the one saved, then of the same at another threshold.
        plot = {"kind": "Line Graphs", "channel": "cy5", "groups": [{"name": "B02", "wells": ["B02"]}],
                "settings": {"plotting_metric": "smFISH Count"}}
        none = worker.ask("draw_plot", **plot)
        assert not none["ok"], none["result"]["drawn"]
        planned = worker.ask("save_spot_counts", channel="cy5", threshold=5)["result"]
        assert planned["wells_to_write"] == list(WELLS) and _tables(asked) == untouched
        saved = worker.ask("save_spot_counts", channel="cy5", threshold=5, plan_id=planned["plan_id"], approved=True)
        assert saved["ok"] and saved["result"]["wells_written"] == list(WELLS)
        first = worker.ask("draw_plot", **plot)
        assert first["ok"], first
        planned = worker.ask("save_spot_counts", channel="cy5", threshold=20)["result"]
        assert planned["wells_with_counts"] == list(WELLS) and planned["threshold_before"] == 5
        assert worker.ask("save_spot_counts", channel="cy5", threshold=20, plan_id=planned["plan_id"], approved=True)["ok"]
        second = worker.ask("draw_plot", **plot)["result"]
        assert second["drawn"] != first["result"]["drawn"], "the counts drawn are those just saved"
        assert worker.ask("smfish_image", well="A01")["result"]["drawn"]["threshold"]["saved"] == 20

    said = []
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(QMessageBox, "information", lambda *a: said.append(a[-1]))
        viewer_app._load_path(by_hand / "out")
        ctx = viewer_app._ctx
        viewer_app.show()
        qtbot.waitExposed(viewer_app)
        assert viewer_app._notebook.setCurrentByName("smFISH")
        ctx.state.selection.selected_wells = {"B02"}
        tab_view.smfish_sync_from_app(ctx)
        ctx.widgets.get("_smfish_binder").store.write("smfish.threshold", "20")
        tab_view._smfish_apply_to_all(ctx)
        qtbot.waitUntil(lambda: bool(said), timeout=30_000)
    assert _tables(by_hand) == _tables(asked) != untouched
    here, there = (json.loads((root / "out" / "pipeline_info.json").read_text()) for root in (by_hand, asked))
    assert here["smfish_thresholds"] == there["smfish_thresholds"] == {"cy5": 20}
    rows = csv.DictReader(_tables(asked)["measurements_B02.csv"].decode().splitlines())
    assert {r["cy5_smfish_count"] for r in rows if (r["fov"], r["timepoint_hours"], r["nucleus_id"]) == ("2", "48", "1")} == {"2"}
