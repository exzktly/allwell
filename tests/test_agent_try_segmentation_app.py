"""``try_segmentation`` asked of the real worker process, with its real job, beside the Playground page and a real run.

StarDist is the stand-in of ``tests/fixtures/stand_in_stardist``, for the worker, the job and the run alike. Slow lane: it
starts the app.
"""

from __future__ import annotations

import base64
import hashlib
import io
import shutil
import time
import zipfile
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from agent import jobs
from tests._agent_worker import AgentProcess
from tests._stand_in_stardist import FOLDER
from tests.fixtures.field_image_dataset import SHAPE, build_field_image_dataset

pytestmark = [pytest.mark.slow, pytest.mark.timeout(400)]

#: The worker as it is, with ``describe_dataset`` replaced by a person who opens the Playground and presses Segment.
_WITH_A_PERSON = """
import base64, io, sys, time
import allwell_agent as A
def looked_at(worker, params):
    from PIL import Image
    from PySide6.QtWidgets import QApplication
    from review.features.image_browser.playground import controller as ctl
    ctx = worker.app._ctx
    st = ctx.state.playground
    before = [st.well, st.seg_live, st.seg_labels is None, st.background_method, ctx.state.image_view.z_view.kind]
    from review.features.image_browser.controller import build_image_browser_subtab
    ctx.runtime.centre.build_pending("Image Browser")
    pages = ctx.runtime.image_browser.subtabs
    build_image_browser_subtab(ctx, next(i for i in range(pages.count()) if pages.tabText(i) == "Playground"))
    ctx.features.get("Playground").on_activate(ctx)
    ctl.playground_segment_now(ctx)
    until = time.monotonic() + 60
    while st.seg_running and time.monotonic() < until:
        QApplication.processEvents()
        time.sleep(0.01)
    held = io.BytesIO()
    Image.fromarray(st.base_rgb).save(held, format="PNG")
    return {"png": base64.b64encode(held.getvalue()).decode(), "before": before, "read_out": st.status_text,
            "count": ctx.widgets.get("_playground_count").text()}
A.METHODS_HERE["describe_dataset"] = looked_at
sys.exit(A.main())
"""


def _snapshot(root: Path) -> dict:
    return {str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(root.rglob("*"))
            if p.is_file() and ".aw_parquet" not in p.parts}


def _rgb(png: str) -> np.ndarray:
    return np.asarray(Image.open(io.BytesIO(base64.b64decode(png))))


def _ended(worker, job_id: str) -> dict:
    until = time.monotonic() + 150
    while (status := worker.ask("job_status", job_id=job_id)["result"])["state"] in jobs.LIVE:
        assert time.monotonic() < until, status
        time.sleep(0.2)
    return status


def _tried(worker, **asked) -> dict:
    """The answer, once the job that an answer named has ended."""
    reply = worker.ask("try_segmentation", **asked)
    assert reply["ok"], reply
    if "going" in reply["result"]:
        job_id = reply["result"]["going"]["job_id"]
        status = _ended(worker, job_id)
        assert (status["state"], status["kind"]) == ("done", "segmentation-try"), status
        reply = worker.ask("try_segmentation", **asked, job_id=job_id)
        assert reply["ok"], reply
    return reply["result"]


@pytest.fixture
def stardist(tmp_path, monkeypatch):
    monkeypatch.setenv("PYTHONPATH", str(FOLDER))
    monkeypatch.setenv("KERAS_HOME", str(tmp_path / "keras"))


def test_the_worker_shows_what_the_playground_shows_and_changes_nothing(tmp_path, stardist):
    root = build_field_image_dataset(tmp_path / "plate")
    loose = tmp_path / "one.tif"
    with zipfile.ZipFile(root / "in" / "A01.zip") as held:
        loose.write_bytes(held.read("exp_DAPI_A01_1_24h.tif"))
    before = _snapshot(root)
    with AgentProcess(tmp_path, _WITH_A_PERSON) as worker:
        assert "try_segmentation" in worker.hello["methods"]
        assert worker.ask("try_segmentation")["error"]["message"].startswith("No dataset is open.")
        # The model is not here yet, and nothing is fetched before that is said.
        said = worker.ask("try_segmentation", image=str(loose))["error"]["message"]
        assert "would download it from the internet into" in said and not list((tmp_path / "keras").rglob("*.h5"))
        alone = _tried(worker, image=str(loose), download_model=True)["drawn"]
        assert alone["cells"]["found"] == 3 and list((tmp_path / "keras").rglob("*.h5"))

        assert worker.ask("open_dataset", path=str(root))["ok"]
        mine = _tried(worker, max_px=SHAPE[1])
        as_it_is = _tried(worker, max_px=SHAPE[1])
        assert as_it_is["drawn"]["stardist"]["segmented_by_an_earlier_request"] and as_it_is["png"] == mine["png"]
        _tried(worker, fov="2", settings={"background": "top_hat", "radius": 9, "seg_nms": 0.7})
        page = worker.ask("describe_dataset")["result"]
        assert page["before"][1:] == [False, True, "none", "measured"], page["before"]
        assert mine["drawn"]["read_out"] == page["read_out"]
        np.testing.assert_array_equal(_rgb(mine["png"]), _rgb(page["png"]))
        assert page["count"].startswith("Cells: 3 drawn") and mine["drawn"]["cells"]["kept"] == 3
        assert _tried(worker, max_px=SHAPE[1])["drawn"]["settings_in_force"] == mine["drawn"]["settings_in_force"], \
            "what a person did on the page is not the next request's"
        assert [j["kind"] for j in worker.ask("job_status")["result"]["jobs"]] == ["segmentation-try"] * 3
    assert _snapshot(root) == before


@pytest.mark.parametrize("settings, cells", [
    ({}, 3),
    ({"seg_nms": 0.7, "seg_prob": 0.3, "background": "top_hat", "radius": 40}, 6),
    ({"background": "robust_mesh", "flatfield": "gaussian", "qc_min": 400}, 3)], ids=["as it opens", "split", "mesh"])
def test_a_run_with_the_settings_that_were_tried_finds_the_same_cells(tmp_path, stardist, settings, cells):
    """The names go into plan_run word for word, and the label map the run saves is the one the try showed."""
    import tifffile

    root = build_field_image_dataset(tmp_path / "plate")
    fresh = tmp_path / "never-analysed"
    shutil.copytree(root / "in", fresh / "in")
    with AgentProcess(tmp_path) as worker:
        assert worker.ask("open_dataset", path=str(root))["ok"]
        drawn = _tried(worker, settings=settings, download_model=True)["drawn"]
        assert drawn["cells"]["found"] == cells
        ask = {"path": str(fresh), "settings": {**drawn["as_a_run"], "plate": "ordinary", "wells": ["A01"]}}
        planned = worker.ask("plan_run", **ask)
        assert planned["ok"] and planned["result"]["needs_an_answer"] == [], planned
        begun = worker.ask("start_run", **ask, plan_id=planned["result"]["plan_id"], approved=True)
        assert begun["ok"], begun
        ended = _ended(worker, begun["result"]["job_id"])
        assert ended["state"] == "done", ended
    with zipfile.ZipFile(next((fresh / "out").glob("A01_out.zip"))) as held:
        member = next(n for n in held.namelist() if "_1_24h" in n and n.endswith("_labels.tif"))
        saved = tifffile.imread(io.BytesIO(held.read(member)))
    found = [np.load(p)["labels"] for p in (tmp_path / "state" / "agent" / "tries").glob("*.npz")]
    assert len(found) == 1 and saved.max() == cells
    np.testing.assert_array_equal(saved, found[0])
