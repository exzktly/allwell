"""An agent's steps that follow one another, a recipe made of them, and a watch that starts them, through the real worker,
real jobs and the real pipeline, in the order the app calls them. What is refused is in ``tests/test_agent_recipes.py``."""

from __future__ import annotations

import hashlib
import io
import time

import pytest
import tifffile

from agent import jobs
from tests._agent_worker import AgentProcess
from tests._czi_fixture import Tile, plate_metadata_xml, write_czi
from tests._standin_remote import _blobs_tif

SETTINGS = {"plate": "ordinary", "segmentation_method": "classical_threshold"}


def czi(folder, name="run.czi", timepoints=2):
    """Two wells with three bright cells in each image, so that a run on them measures something."""
    folder.mkdir(exist_ok=True)
    tiles = [Tile(tifffile.imread(io.BytesIO(_blobs_tif(s * 8 + t * 2 + c))), scene=s, t=t, c=c)
             for s in range(2) for t in range(timepoints) for c in range(2)]
    # Written beside the folder and moved in: a watch must not find half a file of a test's making.
    write_czi(folder.parent / f"{folder.name}-{name}", tiles,
              xml=plate_metadata_xml(scene_wells={0: "A01", 1: "B02"}, channels=["DAPI", "GFP"])).rename(folder / name)
    return folder


def _hashes(folder):
    return {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(folder.rglob("*")) if p.is_file()}


@pytest.fixture
def worker(tmp_path):
    with AgentProcess(tmp_path) as process:
        def ask(method, **params):
            got = process.ask(method, **params)
            assert got["ok"], got
            return got["result"]
        ask.refused = lambda method, **params: process.ask(method, **params)["error"]
        yield ask


def _all_ended(ask, ids, limit_s=120):
    deadline = time.monotonic() + limit_s
    while any((got := ask("job_status", job_id=job_id))["state"] in jobs.LIVE for job_id in ids):
        assert time.monotonic() < deadline, got
        time.sleep(0.2)
    return [ask("job_status", job_id=job_id) for job_id in ids]


def _chain(ask, tmp_path):
    """Convert, take one well out, analyse that, and take one timepoint out of the results. Each approved on its own."""
    source = czi(tmp_path / "run7")
    convert = {"source": str(source), "destination": str(tmp_path / "run7_dataset"), "settings": {}}
    planned = ask("plan_conversion", **convert)
    ids = [ask("start_conversion", **convert, plan_id=planned["plan_id"], approved=True)["job_id"]]
    planned = ask("plan_subset", source=convert["destination"], destination=str(tmp_path / "run7_A01"), wells=["A01"], after_jobs=ids)
    assert planned["sources"][0]["wells"]["names"] == ["A01", "B02"]
    # A quick machine has the dataset whole by now, and then it is read and not taken from the job's promise.
    if planned["sources"][0]["made_by_job"] is None:
        assert ask("job_status", job_id=ids[0])["state"] == "done"
    else:
        assert planned["sources"][0]["made_by_job"] == ids[0] and planned["would_write"]["images"] is None
        assert any("may be called otherwise" in w for w in planned["warnings"])
    ids.append(ask("start_dataset_change", plan_id=planned["plan_id"], approved=True)["job_id"])
    run = {"after_job": ids[1], "settings": SETTINGS}
    planned = ask("plan_run", **run)
    assert planned["found"]["wells"] == ["A01"]
    ids.append(ask("start_run", **run, plan_id=planned["plan_id"], approved=True)["job_id"])
    planned = ask("plan_subset", source=str(tmp_path / "run7_A01"), destination=str(tmp_path / "run7_t1"), timepoints=["t1"],
                  after_jobs=[ids[2]])
    assert planned["sources"][0]["analysed"] is True
    ids.append(ask("start_dataset_change", plan_id=planned["plan_id"], approved=True)["job_id"])
    return ids


def _measured(folder, well="A01"):
    import pandas as pd

    return pd.read_csv(next((folder / "out").glob(f"*_{well}.csv*"))).select_dtypes("number")


def test_a_chain_a_recipe_and_a_watch(worker, tmp_path):
    ids = _chain(worker, tmp_path)
    raw = _hashes(tmp_path / "run7")
    listed = worker("list_jobs")
    waits = {job["job_id"]: job["stage"] for job in listed["jobs"] if job["state"] == "waiting"}
    assert ids[3] in waits and "makes the dataset this one takes" in waits[ids[3]]
    ended = _all_ended(worker, ids)
    assert [e["state"] for e in ended] == ["done"] * 4, [e["error"] for e in ended]
    assert _hashes(tmp_path / "run7") == raw
    assert len(_measured(tmp_path / "run7_A01")) == 6 and len(_measured(tmp_path / "run7_t1")) == 3, "three cells at a timepoint"

    saved = worker("save_recipe", name="one well", job_id=ids[1])["saved"]
    assert saved["steps"] == "Convert CZI → Subset → Analyze → Subset" and saved["fixed_paths"] == []
    assert [r["name"] for r in worker("list_recipes")["recipes"]] == ["one well"]
    assert str(tmp_path) not in str(worker("read_recipe", name="one well")), "it holds nothing of the files it was made with"

    # On other files, as one plan and one approval.
    planned = worker("plan_recipe", name="one well", source=str(czi(tmp_path / "run8")))
    assert not planned["needs_an_answer"] and [s["method"] for s in planned["steps"]] == [
        "plan_conversion", "plan_subset", "plan_run", "plan_subset"]
    assert planned["steps"][2]["plan"]["settings"] and not (tmp_path / "run8_dataset").exists()
    assert "plan_id" in worker("start_recipe", plan_id=planned["plan_id"], approved=False), "not approved: nothing is started"
    started = worker("start_recipe", plan_id=planned["plan_id"], approved=True)["started"]
    again = worker.refused("start_recipe", plan_id=planned["plan_id"], approved=True)
    assert again["kind"] == "refused" and "start" in again["message"]
    ended = _all_ended(worker, [job["job_id"] for job in started])
    assert [e["state"] for e in ended] == ["done"] * 4, [e["error"] for e in ended]
    assert _measured(tmp_path / "run8_t1").equals(_measured(tmp_path / "run7_t1")), "the same images, the same numbers"

    # And by itself, for files that are not there yet.
    inbox = tmp_path / "run9"
    planned = worker("plan_watch", folder=str(inbox), recipe="one well", quiet_minutes=0.1)
    assert planned["files_there_now"] is None and str(tmp_path / "run9_t1" / "in") in planned["folders"]["writes"]
    assert planned["steps"][2]["settings"], "the analysis's settings are said before its images are there"
    watch = worker("start_watch", plan_id=planned["plan_id"], approved=True)
    assert "has to stay on and awake" in watch["must_stay_running"] and watch["state"] == "running"
    czi(inbox)
    ended, = _all_ended(worker, [watch["job_id"]])
    assert ended["state"] == "done", ended["error"]
    ended = _all_ended(worker, [job["job_id"] for job in ended["result"]["started"]])
    assert [e["state"] for e in ended] == ["done"] * 4, [e["error"] for e in ended]
    assert _measured(tmp_path / "run9_t1").equals(_measured(tmp_path / "run7_t1"))
    assert worker.refused("start_watch", plan_id=planned["plan_id"], approved=True)["kind"] == "refused", "it works once"


def test_a_step_whose_dataset_turned_out_otherwise_is_refused(worker, tmp_path):
    """The files the conversion reads change between the plan of the run and its turn, so the promise is not kept."""
    first = czi(tmp_path / "one")
    convert = {"source": str(first), "destination": str(tmp_path / "one_dataset"), "settings": {}}
    planned = worker("plan_conversion", **convert)
    job = worker("start_conversion", **convert, plan_id=planned["plan_id"], approved=True)["job_id"]
    planned = worker("plan_run", after_job=job, settings=SETTINGS)
    _all_ended(worker, [job])
    (tmp_path / "one_dataset" / "in" / "B02.zip").rename(tmp_path / "B02.zip")
    said = worker.refused("start_run", after_job=job, settings=SETTINGS, plan_id=planned["plan_id"], approved=True)
    assert "the wells was ['A01', 'B02'] and is ['A01']" in said["message"], said
