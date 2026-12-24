"""The tracking requests asked of the real worker process, beside the real app's own Tracking page on the same dataset.

Slow lane: it starts the app twice, once in the worker. What the answers hold is ``tests/test_tracking_agent_draw.py`` and
``test_tracking_agent_list.py``; this is that they arrive from a dataset the app opened itself, that with nothing else asked
they are what the page shows of the dataset as it was saved, and that no file changes.
"""

from __future__ import annotations

import base64
import hashlib
import json
from pathlib import Path

import pytest

from tests._agent_worker import AgentProcess
from tests.fixtures.compare_dataset import build_compare_dataset
from tests.fixtures.tracked_dataset import build_tracked_dataset

pytestmark = [pytest.mark.slow, pytest.mark.timeout(400)]


def _files(root: Path) -> dict:
    return {str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(root.rglob("*"))
            if p.is_file() and ".aw_parquet" not in p.parts}


def test_the_worker_gives_what_the_page_shows_of_the_dataset_as_saved(viewer_app, qtbot, tmp_path):
    from agent.protocol import jsonable
    from review.features.tracking import _agent_values, controller

    ds = build_tracked_dataset(tmp_path / "ds", fovs=("001",), gap_fov=None, with_images=True, pixel_size_um=0.5)
    plain = build_compare_dataset(tmp_path / "plain")
    answers = {}
    with AgentProcess(tmp_path) as worker:
        assert {"draw_tracks", "list_tracks", "track_images"} <= set(worker.hello["methods"])
        assert worker.ask("draw_tracks")["error"]["message"].startswith("No dataset is open.")
        assert worker.ask("open_dataset", path=str(plain))["ok"]
        assert worker.ask("draw_tracks")["error"]["message"].startswith("This dataset has no tracks.")
        assert worker.ask("open_dataset", path=str(ds.out_dir))["ok"]
        assert worker.ask("describe_dataset")["result"]["tracks"]["wells"] == ["A01", "A02", "B01"]
        # Saved with the dataset, and no defaults: the groups, and a floor that leaves out every cell of A01 and more.
        assert worker.ask("save_groups", add=[{"name": "Late", "wells": ["B01"]}, {"name": "Early", "wells": ["A02", "A01"]}])["ok"]
        assert worker.ask("save_cell_rules", cells={"inclusion_floors": {"gfp": 250}})["ok"]
        before = _files(tmp_path / "ds")
        for view in ("traces", "divisions", "motility", "lineage"):
            got = worker.ask("draw_tracks", view=view)["result"]
            assert base64.b64decode(got["png"]).startswith(b"\x89PNG")
            answers[view] = got["drawn"]
        listed = worker.ask("list_tracks")["result"]
        shown = worker.ask("track_images", track={"well": "A02", "track_id": 1}, channel="gfp")["result"]
        assert base64.b64decode(shown["png"]).startswith(b"\x89PNG") and len(shown["drawn"]["frames"]) == 12
        assert worker.ask("draw_tracks", view="traces")["result"]["drawn"] == answers["traces"], "nothing left behind"
        assert _files(tmp_path / "ds") == before

    viewer_app._load_path(ds.out_dir)
    ctx = viewer_app._ctx
    viewer_app.show()
    qtbot.waitExposed(viewer_app)
    assert viewer_app._notebook.setCurrentByName("Tracking")
    st = ctx.state.feature_slice("tracking")
    qtbot.waitUntil(lambda: st.bridge is None and st.drawn is not None, timeout=30000)
    for view, answer in answers.items():
        controller.set_view(ctx, view)
        assert st.drawn.view == view
        page = json.loads(json.dumps(jsonable(_agent_values.values_of(st.drawn, st))))
        assert page == {name: answer[name] for name in page} and list(st.drawn.caption) == answer["caption_on_the_figure"]
    assert [g["name"] for g in answers["traces"]["groups_named"]] == ["Late", "Early"]
    drawn = {w["well"]: w["tracks"] for w in answers["traces"]["wells"]}
    assert drawn["A01"] == 0 and drawn["A02"] > 0 and drawn["B01"] > 0, "the saved floor leaves no cell of A01"
    from review.features.tracking._table_page import plan_table

    assert plan_table(ctx, st).rows == listed["table"]["rows"][:len(plan_table(ctx, st).rows)]
    assert listed["table"]["rows_in_all"] == len(plan_table(ctx, st).rows)
