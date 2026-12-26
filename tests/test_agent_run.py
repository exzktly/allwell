"""Running the analysis for an agent (``analyze/agent_run.py``): plan, start, and the job, on this computer.

The pipeline here is the real one: ``classical_threshold`` needs no model, so a plate of tiny frames is measured in about
two seconds. The other machine is ``tests/test_agent_run_remote.py``; what a run's settings are made of,
``tests/test_agent_run_settings.py``.
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
import os
import re
import shutil
import subprocess
import time
import zipfile
from pathlib import Path

import pytest

from agent import jobs, plans
from agent import protocol as P
from agent.job_process import Failed, Job, Short, Stopped
from analyze import agent_run as R
from pipeline.converter_record import TileSource, build_record
from tests._agent_worker import AgentProcess
from tests._czi_fixture import plate_metadata_xml, plate_tiles, write_czi
from tests._standin_remote import _blobs_tif, field_plate
from util.acquisition_record import write_record

SETTINGS = {"plate": "ordinary", "segmentation_method": "classical_threshold"}
WELLS = ("A01", "A02", "B01")


@pytest.fixture(autouse=True)
def own_state(tmp_path, monkeypatch):
    monkeypatch.setenv("ALLWELL_STATE_DIR", str(tmp_path / "state"))
    monkeypatch.setenv("ALLWELL_REMOTES", str(tmp_path / "remotes.toml"))


def _hashes(folder: Path) -> dict:
    return {str(p.relative_to(folder)): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(folder.rglob("*")) if p.is_file()}


def _plan(folder, *, replace=False, run_on=None, after_job=None, **said):
    return R.plan(P.PlanRun(path=None if after_job else str(folder), after_job=after_job, run_on=run_on, replace=replace,
                            settings=P.RunSettings(**{**SETTINGS, **said})))


def _request(folder, plan_id, *, approved=True, replace=False, run_on=None, after_job=None, **said) -> P.StartRun:
    return P.StartRun(plan_id=plan_id, path=None if after_job else str(folder), after_job=after_job, run_on=run_on,
                      replace=replace, approved=approved, settings=P.RunSettings(**{**SETTINGS, **said}))


def _run(plate, job, **how) -> dict:
    plan_id = _plan(plate, **how)["plan_id"]
    return R.run(dataclasses.asdict(_request(plate, plan_id, **how)), job)


def _csv(plate, well) -> Path:
    return next((plate / "out").glob(f"*_{well}.csv.gz"))


@pytest.fixture(scope="module")
def measured(tmp_path_factory):
    """Three wells, of which A01 and A02 are measured under :data:`SETTINGS`."""
    base = tmp_path_factory.mktemp("measured")
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("ALLWELL_STATE_DIR", str(base / "state"))
        patch.setenv("ALLWELL_REMOTES", str(base / "none.toml"))
        # A run without a scratch folder of its own takes the variable out of its process: put back here for the next file.
        patch.setenv("ALLWELL_SCRATCH_DIR", str(base / "scratch"))
        inp, _out = field_plate(base, WELLS)
        _run(inp.parent, Job(base), wells=["A01", "A02"])
    return inp.parent


@pytest.fixture
def plate(measured, tmp_path):
    return Path(shutil.copytree(measured, tmp_path / "plate"))


@pytest.fixture
def begun(monkeypatch):
    calls = []
    monkeypatch.setattr(jobs, "start", lambda *a, **k: calls.append((a, k)) or {"job_id": "j"})
    return calls


# ── end to end ──────────────────────────────────────────────────────────────

def _follow(worker, job_id, limit_s=80) -> dict:
    deadline = time.monotonic() + limit_s
    while True:
        status = worker.ask("job_status", job_id=job_id)["result"]
        if status["state"] not in jobs.LIVE:
            return status
        assert time.monotonic() < deadline, status
        time.sleep(0.2)


def test_the_real_worker_plans_runs_and_replaces_and_leaves_the_images_alone(tmp_path):
    inp, out = field_plate(tmp_path, ("A01", "A02"))
    raw, ask = _hashes(inp), {"path": str(inp.parent), "settings": SETTINGS}
    with AgentProcess(tmp_path) as worker:
        planned = worker.ask("plan_run", **ask)["result"]
        assert planned["would_do"]["runs_wells"] == ["A01", "A02"] and not out.exists()
        begun = worker.ask("start_run", **ask, plan_id=planned["plan_id"], approved=True)["result"]
        ended = _follow(worker, begun["job_id"])
        assert (ended["state"], ended["error"], ended["kind"]) == ("done", None, "run"), ended
        assert {k: ended["progress"][k] for k in ("done", "total", "unit")} == {"done": 2, "total": 2, "unit": "wells"}
        assert ended["result"]["wells_measured"] == ["A01", "A02"] and ended["result"]["shortfall"] is None
        assert ended["result"]["error_records"] == 0 and any("Zip mode complete" in line for line in ended["log"])

        again = worker.ask("plan_run", **ask)
        assert "nothing to run: all 2 well(s)" in again["error"]["message"]
        planned = worker.ask("plan_run", **ask, replace=True)["result"]
        assert planned["would_do"]["replaces_wells"] == ["A01", "A02"]
        old = _csv(inp.parent, "A02").stat().st_mtime_ns
        begun = worker.ask("start_run", **ask, replace=True, plan_id=planned["plan_id"], approved=True)["result"]
        assert _follow(worker, begun["job_id"])["state"] == "done"
        assert _csv(inp.parent, "A02").stat().st_mtime_ns > old
    assert _hashes(inp) == raw


def _source(tmp_path) -> Path:
    source = tmp_path / "raw"
    source.mkdir()
    write_czi(source / "run.czi", plate_tiles(wells=2, fovs=1, timepoints=1, channels=2),
              xml=plate_metadata_xml(scene_wells={0: "A01", 1: "B02"}, channels=["DAPI", "GFP"]))
    return source


def test_a_run_follows_the_conversion_that_makes_its_plate(tmp_path):
    source, dest = _source(tmp_path), tmp_path / "plate"
    convert = {"source": str(source), "destination": str(dest), "settings": {}}
    with AgentProcess(tmp_path) as worker:
        planned = worker.ask("plan_conversion", **convert)["result"]
        first = worker.ask("start_conversion", **convert, plan_id=planned["plan_id"], approved=True)["result"]["job_id"]
        ask = {"after_job": first, "settings": SETTINGS}
        planned = worker.ask("plan_run", **ask)["result"]
        assert planned["found"]["channels"] == ["DAPI", "GFP"] and planned["found"]["fields_per_well"] == {"A01": 1, "B02": 1}
        begun = worker.ask("start_run", **ask, plan_id=planned["plan_id"], approved=True)["result"]
        ended = _follow(worker, begun["job_id"])
    # The fixture's frames hold no cells. What matters here is that both wells of the converted plate were run.
    assert ended["progress"]["total"] == 2 and set(ended["result"]["wells_measured"] + ended["result"]["failed_wells"]) == {
        "A01", "B02"}, ended


# ── what would happen to the results there are ──────────────────────────────

def test_finished_wells_are_kept_and_the_rest_run(plate):
    would = _plan(plate)["would_do"]
    assert (would["keeps_wells"], would["runs_wells"], would["replaces_wells"]) == (["A01", "A02"], ["B01"], [])
    assert _plan(plate, wells=["A02", "B01"])["would_do"]["keeps_wells"] == ["A02"]


def test_results_of_other_settings_are_named_as_replaced_and_are(plate, tmp_path):
    raw, old = _hashes(plate / "in"), {w: _csv(plate, w).stat().st_mtime_ns for w in ("A01", "A02")}
    how = {"segmentation_channel": "GFP", "wells": ["A02", "B01"]}
    would = _plan(plate, **how)["would_do"]
    assert (would["replaces_wells"], would["runs_wells"], would["keeps_wells"]) == (["A02"], ["A02", "B01"], [])
    result = _run(plate, Job(tmp_path), **how)
    assert result["wells_measured"] == ["A02", "B01"]
    assert _csv(plate, "A02").stat().st_mtime_ns > old["A02"] and _csv(plate, "A01").stat().st_mtime_ns == old["A01"]
    assert _hashes(plate / "in") == raw


def test_a_well_with_results_that_are_not_finished_is_named_and_measured_again(plate, tmp_path):
    from pipeline.run_report import withdraw_seal

    withdraw_seal(plate / "out", "A02")
    would = _plan(plate)["would_do"]
    assert (would["keeps_wells"], would["replaces_wells"]) == (["A01"], ["A02"])
    worked = R._checked(_request(plate, _plan(plate)["plan_id"]))
    assert worked.spec.opts["force_wells"] == ["A02"], "what is named as replaced has to be what the pipeline replaces"
    old = _csv(plate, "A02").stat().st_mtime_ns
    assert _run(plate, Job(tmp_path))["wells_measured"] == ["A01", "A02", "B01"]
    assert _csv(plate, "A02").stat().st_mtime_ns > old


# ── the raw images ──────────────────────────────────────────────────────────

def _out_is(plate, how):
    out, raw = plate / "out", plate / "in"
    shutil.rmtree(out)
    if how == "the images":
        out.symlink_to(raw)
    elif how == "inside the images":
        (raw / "sub").mkdir()
        out.symlink_to(raw / "sub")
    elif how == "above the images":
        out.symlink_to(plate)
    else:
        out.mkdir()
        target = {"a link to an image": raw / "A01.zip", "a link to the images": raw, "a second name": raw / "A01.zip"}[how]
        if how == "a second name":
            os.link(target, out / "A01_out.zip")
        else:
            (out / "A01_out.zip").symlink_to(target)


@pytest.mark.parametrize("how, says", [
    ("the images", "is, holds or lies in"), ("inside the images", "is, holds or lies in"),
    ("above the images", "is, holds or lies in"), ("a link to an image", "leads out of the results folder"),
    ("a link to the images", "leads out of the results folder"), ("a second name", "second name of a raw image")])
def test_results_that_could_reach_a_raw_image_are_refused(plate, how, says):
    plan_id = _plan(plate)["plan_id"]
    _out_is(plate, how)
    raw = _hashes(plate / "in")
    with pytest.raises(P.Refused, match=says):
        _plan(plate)
    # The folder can become that after the person approved, so the job looks as well.
    with pytest.raises(P.Refused, match=says):
        R.run(dataclasses.asdict(_request(plate, plan_id)), Job(plate.parent))
    assert _hashes(plate / "in") == raw


def test_images_that_are_links_protect_the_folder_that_holds_the_links_too(plate, tmp_path):
    """Then ``in`` holds no file of its own, and results written there would still lie among the images' names."""
    shutil.move(plate / "in", tmp_path / "store")
    (plate / "in").mkdir()
    for archive in (tmp_path / "store").glob("*.zip"):
        (plate / "in" / archive.name).symlink_to(archive)
    assert _plan(plate)["would_do"]["keeps_wells"] == ["A01", "A02"]
    shutil.rmtree(plate / "out")
    for target in (plate / "in", tmp_path / "store"):
        (plate / "out").symlink_to(target)
        with pytest.raises(P.Refused, match="is, holds or lies in"):
            _plan(plate)
        (plate / "out").unlink()


def _with_a_linked_well_folder(plate, store) -> Path:
    """``in/more`` is a link to a folder of raw images kept elsewhere."""
    linked = store / "raw" / "more"
    (linked / "deep").mkdir(parents=True)
    shutil.copy(plate / "in" / "A01.zip", linked / "kept.zip")
    (plate / "in" / "more").symlink_to(linked)
    return linked


@pytest.mark.parametrize("where, says", [
    ("raw/more", "is, holds or lies in"), ("raw", "is, holds or lies in"), ("raw/more/deep", "is, holds or lies in"),
    ("raw/more/deep/new", "is, holds or lies in"), ("a second name", "second name of a raw image")])
def test_a_linked_folder_of_images_is_protected_where_it_really_is(plate, tmp_path, where, says):
    plan_id = _plan(plate)["plan_id"]
    linked = _with_a_linked_well_folder(plate, tmp_path)
    raw = _hashes(tmp_path / "raw")
    if where == "a second name":
        os.link(linked / "kept.zip", plate / "out" / "Z01_out.zip")
    else:
        shutil.rmtree(plate / "out")
        (plate / "out").symlink_to(tmp_path / where)
    for attempt in (lambda: _plan(plate), lambda: R.run(dataclasses.asdict(_request(plate, plan_id)), Job(tmp_path))):
        with pytest.raises(P.Refused, match=says):
            attempt()
    assert _hashes(tmp_path / "raw") == raw


def test_a_folder_holding_an_empty_linked_folder_is_not_a_place_for_results(plate, tmp_path):
    """It holds no image yet; the folder is part of the input all the same."""
    (tmp_path / "raw" / "more").mkdir(parents=True)
    (plate / "in" / "more").symlink_to(tmp_path / "raw" / "more")
    assert _plan(plate)["plan_id"]
    shutil.rmtree(plate / "out")
    (plate / "out").symlink_to(tmp_path / "raw")
    with pytest.raises(P.Refused, match="is, holds or lies in"):
        _plan(plate)


def test_an_ordinary_linked_folder_of_images_is_planned_and_watched_for_changes(plate, tmp_path):
    linked = _with_a_linked_well_folder(plate, tmp_path)
    planned = _plan(plate)
    assert planned["would_do"]["keeps_wells"] == ["A01", "A02"]
    (linked / "kept.zip").write_bytes(b"another image")
    with pytest.raises(P.Refused, match="kept.zip was changed"):
        R.start(_request(plate, planned["plan_id"]))


def test_a_link_loop_among_the_images_ends(plate, monkeypatch):
    """Each folder is read once, so an image has one name however many ways lead to it, and two loops do not multiply."""
    (plate / "in" / "sub").mkdir()
    (plate / "in" / "sub" / "round").symlink_to(plate / "in")
    assert _plan(plate)["plan_id"]
    listed, scandir = [], os.scandir
    monkeypatch.setattr(os, "scandir", lambda at: listed.append(str(at)) or scandir(at))
    files = R._keep_off_the_raw_images(plate / "in", plate / "out")
    assert files == sorted(p for p in (plate / "in").iterdir() if p.is_file())
    # The input, the folder in it, and the link back to the input, which is listed once to be recognised.
    assert len([at for at in listed if Path(at).is_relative_to(plate / "in")]) == 3


@pytest.mark.parametrize("there_yet", [True, False])
def test_a_link_among_the_images_to_the_dataset_itself_is_refused(plate, there_yet):
    """The results would lie among the images, whether or not the results folder exists yet."""
    (plate / "in" / "round").symlink_to(plate)
    if not there_yet:
        shutil.rmtree(plate / "out")
    with pytest.raises(P.Refused, match="is, holds or lies in"):
        _plan(plate)


def test_a_results_folder_on_another_disk_is_allowed_and_said(plate, tmp_path):
    shutil.move(plate / "out", tmp_path / "big")
    (plate / "out").symlink_to(tmp_path / "big")
    (tmp_path / "big" / "note").symlink_to(tmp_path / "big" / "pipeline_info.json")
    got = _plan(plate)
    assert got["dataset"]["output_is_really"] == str(tmp_path / "big") != got["dataset"]["output"]
    assert got["would_do"]["keeps_wells"] == ["A01", "A02"]


def test_images_with_an_unfinished_addition_are_refused(plate, monkeypatch):
    """The app would undo it, which writes in the raw folder."""
    from util.zip_append import JOURNAL_SUFFIX

    (plate / "in" / f".A01.zip{JOURNAL_SUFFIX}").write_text("{}")
    with pytest.raises(P.Refused, match="unfinished in-place addition"):
        _plan(plate)


def test_the_pixel_size_is_the_records_and_one_that_cannot_be_read_is_refused(plate):
    from util.acquisition_record import new_record, new_timepoint, write_record_file

    record = new_record()
    record["timepoints"]["T01"] = {**new_timepoint(), "pixel_size_um": {"x": 0.7, "y": 0.7}}
    record["tiles"] = [{"well": "A01", "timepoint": "T01", "field": "1", "mosaic_xy_px": None, "stage_xy_um": None}]
    write_record_file(plate / "in" / "acquisition.json", record)
    assert _plan(plate)["found"]["pixel_size_um"] == 0.7
    (plate / "in" / "acquisition.json").write_text("{")
    with pytest.raises(P.Refused, match="acquisition record .* cannot be read"):
        _plan(plate)


def test_a_build_without_nanowells_plans_an_ordinary_plate(plate, monkeypatch):
    monkeypatch.setattr("analyze.nanowell_hook.nanowells_in_build", lambda: False)
    assert _plan(plate)["plan_id"]


def test_a_plate_another_run_is_writing_is_refused(plate):
    from pipeline.suspend import ALIVE_FILENAME

    (plate / "out" / ALIVE_FILENAME).write_text(str(os.getpid()))
    with pytest.raises(P.Refused, match="still writing"):
        _plan(plate)


# ── starting ────────────────────────────────────────────────────────────────

def test_only_an_approved_start_begins_a_job(plate, begun):
    planned = _plan(plate)
    assert R.start(_request(plate, planned["plan_id"], approved=False)) == planned | {
        "would_do": planned["would_do"] | {"free_bytes_here": pytest.approx(planned["would_do"]["free_bytes_here"], rel=0.5)}}
    assert begun == []
    R.start(_request(plate, planned["plan_id"]))
    (args, how), = begun
    assert args[0] == "run" and how["writes"] == plate / "out" and how["after"] == [] and how["reads"] == [plate / "in"]
    assert how["title"] == "Analyse 1 well of plate"


def test_an_open_question_starts_nothing(plate, begun):
    got = _plan(plate, plate=None)
    assert got["plan_id"] is None and [q["settings"] for q in got["needs_an_answer"]] == [["plate"]]
    assert got["settings"] is got["run_on"] is got["would_do"] is None
    with pytest.raises(P.Refused, match="still needs an answer about plate. Call plan_run"):
        R.start(_request(plate, "x", plate=None))
    assert begun == []


@pytest.mark.parametrize("change, how, says", [
    (lambda p: os.utime(p / "in" / "B01.zip", (1, 1)), {}, "B01.zip was changed"),
    (lambda p: shutil.copy(p / "in" / "B01.zip", p / "in" / "C03.zip"), {}, "C03.zip is new"),
    (lambda p: ((p / "out").rename(p.parent / "disk"), (p / "out").symlink_to(p.parent / "disk")), {},
     "output_is_really was '.*/plate/out' and is '.*/disk'"),
    (lambda p: None, {"segmentation_channel": "GFP"}, "nuclear_token was 'NIR' and is 'GFP'"),
    (lambda p: None, {"replace": True}, "the wells whose results it would replace were none and are A01, A02"),
])
def test_a_start_that_is_not_what_was_planned_says_what_changed(plate, begun, change, how, says):
    plan_id = _plan(plate)["plan_id"]
    change(plate)
    with pytest.raises(P.Refused, match=says):
        R.start(_request(plate, plan_id, **how))
    assert begun == []


def test_a_plan_of_other_work_is_no_plan_of_this(plate, begun):
    plans.remember({"work": "conversion", "settings": {}})
    other = plans.plan_id({"work": "conversion", "settings": {}})
    for wrong in ("approved", other):
        with pytest.raises(P.Refused, match=f"There is no plan '{wrong}'"):
            R.start(_request(plate, wrong))


@pytest.mark.parametrize("asked", [P.PlanRun(), P.PlanRun(path="/a", after_job="b")])
def test_one_dataset_is_named_one_way(asked):
    with pytest.raises(P.Refused, match="Give either path"):
        R.plan(asked)


def test_a_folder_that_cannot_be_run_is_refused_in_the_apps_words(tmp_path):
    (tmp_path / "loose").mkdir()
    (tmp_path / "loose" / "a_GFP_A01_1_0h.tif").write_bytes(_blobs_tif(1))
    with pytest.raises(P.Refused, match="Zip loose folder"):
        _plan(tmp_path / "loose")


def test_an_engine_this_computer_lacks_is_said(plate, monkeypatch):
    monkeypatch.setattr(R.importlib.util, "find_spec", lambda name: None)
    assert any("The stardist package" in t for t in _plan(plate, segmentation_method="stardist_nuclei")["warnings"])
    assert not any("package" in t for t in _plan(plate)["warnings"])


# ── how it ends ─────────────────────────────────────────────────────────────

def _damage(plate, well, fields):
    """*well* with one good field and *fields* whose images cannot be read."""
    with zipfile.ZipFile(plate / "in" / f"{well}.zip", "w") as zf:
        for fov, good in fields.items():
            for channel in ("NIR", "GFP"):
                zf.writestr(f"exp_{channel}_{well}_{fov}_T01.tif", _blobs_tif(1) if good else b"II*\0 not an image")


def test_a_run_that_measured_part_of_the_plate_is_not_done(tmp_path):
    inp, _out = field_plate(tmp_path, WELLS)
    _damage(inp.parent, "A02", {"1": True, "2": False})
    _damage(inp.parent, "B01", {"1": False})
    with pytest.raises(Short) as ended:
        _run(inp.parent, Job(tmp_path))
    result = ended.value.result
    assert (result["wells_measured"], result["partial_wells"], result["failed_wells"]) == (["A01"], ["A02"], ["B01"])
    assert result["error_records"] >= 2 and result["reached_its_end"] and str(ended.value) == result["shortfall"]
    assert result["shortfall"] == ("Of 3 wells, 1 are complete. Measured only in part: A02; not measured: B01.")


@pytest.mark.parametrize("fields, kind", [({"1": False}, Failed), ({"1": True, "2": False}, Short)])
def test_a_run_that_completed_no_well_failed_unless_it_measured_some_of_one(tmp_path, fields, kind):
    inp, _out = field_plate(tmp_path, ("A01",))
    _damage(inp.parent, "A01", fields)
    with pytest.raises(Stopped) as ended:
        _run(inp.parent, Job(tmp_path))
    assert type(ended.value) is kind and ended.value.result["wells_measured"] == []


def test_a_run_with_no_record_of_its_own_names_what_it_did_not_measure_and_claims_nothing_else(plate, tmp_path, monkeypatch):
    """The plate has an earlier run's record, which says that two wells are complete. It is not this run's."""
    script = tmp_path / "process_microscopy.py"
    script.write_text("import sys; print('No space left on the disk.'); sys.exit(3)")
    plan_id = _plan(plate)["plan_id"]
    monkeypatch.setattr(R, "find_pipeline_script", lambda: script)
    with pytest.raises(Failed) as ended:
        R.run(dataclasses.asdict(_request(plate, plan_id)), Job(tmp_path))
    assert "code 3" in str(ended.value)
    result = ended.value.result
    assert (result["wells_measured"], result["error_records"]) == ([], None)
    assert (result["failed_wells"], result["wells_not_judged"]) == (["B01"], ["A01", "A02"])
    assert result["shortfall"] == (
        "The pipeline left no record of how complete this run was, so it cannot be called complete. Not measured: B01. "
        "Results are there for A01, A02, but nothing says that they are whole or that this run made them.")


class _StopsOnce(Job):
    """Asked to stop once the run has said *word*."""

    def __init__(self, folder, word):
        super().__init__(folder)
        self.word, self.seen = word, False

    def log(self, line):
        self.seen = self.seen or self.word in line

    def stop_asked(self):
        return self.seen


def test_a_stop_ends_the_pipeline_and_says_what_there_is(tmp_path, monkeypatch):
    inp, out = field_plate(tmp_path, WELLS)
    script = tmp_path / "process_microscopy.py"
    script.write_text("import time, os\nprint('pid', os.getpid(), flush=True)\ntime.sleep(60)\n")
    plan_id = _plan(inp.parent)["plan_id"]
    monkeypatch.setattr(R, "find_pipeline_script", lambda: script)
    job, lines = _StopsOnce(tmp_path, "pid"), []
    log = job.log
    job.log = lambda line: (lines.append(line), log(line))
    began = time.monotonic()
    with pytest.raises(Stopped) as ended:
        R.run(dataclasses.asdict(_request(inp.parent, plan_id)), job)
    assert type(ended.value) is Stopped and time.monotonic() - began < 30
    pid = int(next(line for line in lines if line.startswith("pid")).split()[1])
    with pytest.raises(ProcessLookupError):
        os.kill(pid, 0)


def test_the_stand_in_plan_of_the_servers_tests_has_the_real_ones_shape(plate):
    """It is a Slurm run's, so the place it runs on is compared in ``tests/test_agent_run_remote.py``."""
    def shape(value):
        return {k: shape(v) for k, v in value.items()} if isinstance(value, dict) else type(value).__name__

    real, fake = _plan(plate), json.loads((Path(__file__).with_name("_agent_run_plan.json")).read_text())
    for answer in (real, fake):
        answer["found"]["fields_per_well"] = answer["found"]["pixel_size_um"] = answer["run_on"] = None
        answer["settings"] = sorted(answer["settings"])
    assert shape(fake) == shape(real)


def test_the_job_ends_only_after_the_runner_has_cleaned_up(tmp_path):
    """The kill and the ``scancel`` on a host run on a thread that dies with this process."""
    from queue import SimpleQueue
    from types import SimpleNamespace

    queue, cleaned = SimpleQueue(), []
    queue.put(("finished", None))
    assert R._follow(SimpleNamespace(log_q=queue, wait_for_teardown=lambda: cleaned.append(1)), Job(tmp_path)) == ([], False)
    assert cleaned == [1]


def _told(*lines) -> list[dict]:
    """The progress a run reports for *lines* of its log."""
    from queue import Queue
    from types import SimpleNamespace

    queue, told = Queue(), []
    for line in (*lines, None):
        queue.put(("line", line) if line else ("finished", None))
    job = SimpleNamespace(stop_asked=lambda: False, suspend_asked=lambda: False, progress=lambda **how: told.append(how), log=lambda _line: None,
                          event=lambda *_what: None)
    R._follow(SimpleNamespace(log_q=queue, wait_for_teardown=lambda: None), job)
    return told


def test_a_well_that_comes_out_short_is_named_while_the_run_goes_on():
    partial = "Well A02 \u2014 PARTIAL: 1 of 4 FOV-group(s) FAILED (2). The per-well CSV / out.zip cover only the 3."
    told = [t["attention"] for t in _told("Well B02 \u2014 starting", "Well A01 failed (ValueError): no", partial, partial)
            if "attention" in t]
    first = "A01 failed"
    assert told == [[first], [first, "A02: 1 of 4 FOV-group(s) failed; the CSV and out.zip cover the rest"]]


def test_a_wait_in_the_clusters_queue_is_told():
    from services.remote_process import _scheduler_handoff_lines

    told = _told(*_scheduler_handoff_lines("srun -p gpu").splitlines(),
                 "[remote] scheduler: allocation granted \u2014 job 4812 on n02 (partition gen)")
    assert told == [{"stage": "Waiting in the cluster's queue"}, {"stage": "Running on the cluster"}]


def test_a_note_that_is_the_same_for_several_images_is_said_once():
    seam = "the tiles overlap by 78 um: a seam."
    assert R._said_once([f"Overlap: A01 at 0h: {seam}", f"Overlap: A01 at 24h: {seam}", "Overlap: A02 at 0h: other.",
                         "Overlap: and 9 more.", "No pixel size: B01 at 0h."]) == [
        f"Overlap: A01 at 0h, A01 at 24h: {seam}", "Overlap: A02 at 0h: other.", "Overlap: and 9 more.", "No pixel size: B01 at 0h."]


def test_a_wells_transfer_is_told_in_words(tmp_path):
    """The window reads these lines into a gauge; a job's stage is read by an agent and by the person it tells."""
    from queue import SimpleQueue
    from types import SimpleNamespace

    queue, stages = SimpleQueue(), []
    for line in ("[remote] ⋯ xfer up A02 1.0000", "[remote] ⋯ xfer down B04 0.4180", "[remote] ⋯ waiting for a node"):
        queue.put(("line", line))
    queue.put(("finished", None))
    job = SimpleNamespace(stop_asked=lambda: False, event=lambda *_what: None, suspend_asked=lambda: False, progress=lambda **how: stages.append(how["stage"]))
    R._follow(SimpleNamespace(log_q=queue, wait_for_teardown=lambda: None), job)
    assert stages == ["Sending A02: 100%", "Fetching B04: 42%", "[remote] ⋯ waiting for a node"]


# ── after a conversion ──────────────────────────────────────────────────────

MAKES = {"wells": {"A01": 1, "A02": 1, "B01": 1}, "channels": ["NIR", "GFP"], "timepoints": ["T01"], "z_planes": 1,
         "pixel_size_um": None, "schema": "experiment:channel:well:fov:timepoint", "separator": "_", "recorded": False,
         "analysed": [], "info": {}}


def _conversion(plate, *, alive=True, **result) -> tuple[str, subprocess.Popen]:
    """A conversion as its worker left it: one whose process is there, or one that ended with *result*."""
    from util.process_identity import process_started

    folder = jobs.jobs_dir() / "conversion-1"
    folder.mkdir(parents=True, exist_ok=True)
    process = subprocess.Popen(["sleep", "60" if alive else "0"])
    files = {"job": {"kind": "conversion", "title": "t", "writes": str(plate), "if_it_stops": "Again.", "lane": "local",
                     "makes": {**MAKES, "folder": str(plate)}, "reads": [], "after": [], "created": time.time(), "started_at": "then", "instructions": {}},
             "process": {"pid": process.pid, "started": process_started(process.pid)}, "began": {}}
    if result:
        files["result"] = {"ended_at": "now", **result}
    for name, value in files.items():
        (folder / f"{name}.json").write_text(json.dumps(value))
    return folder.name, process


@pytest.fixture
def converting(tmp_path):
    """``(the plate it will have made, its job, end it)``: the plate appears when it ends."""
    ready, _out = field_plate(tmp_path / "made", WELLS)
    # The converter's own naming has every slot a value; a field "1" is one.
    dest = tmp_path / "dest"
    job_id, process = _conversion(dest)

    def end(state="done", shortfall=None, **more):
        if not dest.exists():
            shutil.copytree(ready, dest / "in")
        (jobs.jobs_dir() / job_id / "result.json").write_text(json.dumps(
            {"state": state, "ended_at": "now", "result": {"shortfall": shortfall}, **more}))
        process.kill()
        process.wait()

    yield dest, job_id, end
    process.kill()
    process.wait()


def test_a_window_with_the_dataset_open_is_told_before_the_run_and_does_not_stop_it(measured, tmp_path):
    from agent import open_windows
    from core.open_datasets import WindowRecord

    plate = tmp_path / "plate"
    shutil.copytree(measured, plate)
    window = WindowRecord()
    window.holds(tmp_path)
    planned = _plan(plate)
    assert open_windows.WRITES not in planned["warnings"]
    # A window has the results open, or the folder itself where that held no results yet.
    for folder in (plate / "out", plate):
        window.holds(folder)
        assert _plan(plate)["warnings"] == [*planned["warnings"], open_windows.WRITES]
        # What the person is asked is made of this answer, and the plan is still the one they were shown.
        shown = R.start(_request(plate, planned["plan_id"], approved=False))
        assert shown["warnings"][-1] == open_windows.WRITES and shown["plan_id"] == planned["plan_id"]
    result = R.run(dataclasses.asdict(_request(plate, planned["plan_id"])), Job(tmp_path))
    window.close()
    assert result["wells_measured"] == list(WELLS)


def _as_a_job(request, monkeypatch, meanwhile=lambda: None) -> dict:
    """What becomes of the approved *request*, through the job's own process code: *meanwhile* happens while it waits."""
    from types import SimpleNamespace

    from agent import job_process, turns

    monkeypatch.setattr(jobs, "_launch", lambda _folder: SimpleNamespace(poll=lambda: 0))
    job_id = R.start(request)["job_id"]
    waited = []
    monkeypatch.setattr(turns.time, "sleep", lambda _s: waited or (waited.append(1), meanwhile()))
    job_process.main(jobs.jobs_dir() / job_id)
    return jobs.status(job_id) | {"waited": bool(waited)}


def test_a_run_waits_for_its_conversion_and_then_runs_what_was_planned(converting, monkeypatch):
    dest, job_id, end = converting
    planned = _plan(dest, after_job=job_id)
    assert planned["found"]["wells"] == list(WELLS) and planned["after_job"] == job_id
    assert any("still being made" in text for text in planned["warnings"])
    ended = _as_a_job(_request(dest, planned["plan_id"], after_job=job_id), monkeypatch, end)
    assert ended["state"] == "done" and ended["waited"] and ended["after"] == [job_id], ended
    assert ended["result"]["wells_measured"] == list(WELLS)


def test_a_run_is_planned_while_the_conversion_renames_an_archive(converting, monkeypatch):
    """Each archive is written under another name first. One is renamed between being found and being looked at."""
    dest, job_id, _end = converting
    (dest / "in").mkdir(parents=True)
    (dest / "in" / "A01.zip").write_bytes(b"whole")
    being_written = dest / "in" / "__aw_tmp_A02.zip.pid1"
    being_written.write_bytes(b"half")
    is_file = Path.is_file

    def found_and_then_renamed(path):
        found = is_file(path)
        if path == being_written and found:
            path.rename(dest / "in" / "A02.zip")
        return found

    monkeypatch.setattr(Path, "is_file", found_and_then_renamed)
    planned = _plan(dest, after_job=job_id)
    assert planned["plan_id"] and (dest / "in" / "A02.zip").exists()


def test_a_start_after_the_conversion_ended_is_still_the_one_planned(converting, begun):
    dest, job_id, end = converting
    plan_id = _plan(dest, after_job=job_id)["plan_id"]
    R.start(_request(dest, plan_id, after_job=job_id))
    assert begun[-1][1]["after"] == [job_id], "it writes inside the folder the conversion is writing"
    end()
    said = R.start(_request(dest, plan_id, after_job=job_id))
    assert begun[-1][1]["after"] == [job_id]
    note, = said["warnings"]
    assert note.startswith("No pixel size is recorded"), "the note that it is being converted is no longer so"


@pytest.mark.parametrize("how, says", [
    ({"shortfall": {"images_missing": {"A01": 3}}}, "ended short of what it was asked for"),
    ({"state": "stopped"}, 'did not finish: it is "stopped"'),
    ({"state": "failed", "error": "The disk is full."}, 'did not finish: it is "failed".*The disk is full'),
])
def test_a_conversion_that_did_not_end_whole_is_not_followed(converting, monkeypatch, how, says):
    dest, job_id, end = converting
    asked = _request(dest, _plan(dest, after_job=job_id)["plan_id"], after_job=job_id)
    ended = _as_a_job(asked, monkeypatch, lambda: end(**how))
    assert ended["state"] == "failed" and ended["waited"] and re.search(says, ended["error"]), ended
    assert not (dest / "out").exists()
    with pytest.raises(P.Refused, match=says):
        _plan(dest, after_job=job_id)


@pytest.mark.parametrize("how, says", [
    ("a well less", "the wells was ['A01', 'A02', 'B01'] and is ['A01', 'A02']"),
    ("a pixel size", "the pixel size in µm was None and is 0.5")])
def test_a_conversion_that_made_something_else_is_not_run(converting, tmp_path, monkeypatch, how, says):
    dest, job_id, end = converting
    asked = _request(dest, _plan(dest, after_job=job_id)["plan_id"], after_job=job_id)
    made = tmp_path / "made" / "plate"
    if how == "a well less":
        (made / "in" / "B01.zip").unlink()
    else:
        write_record(made, build_record("run.nd2", {
            (well, "1", "T01"): TileSource((0.0, 0.0), (0.5, 0.5), (8, 8)) for well in WELLS}))
    ended = _as_a_job(asked, monkeypatch, end)
    assert ended["state"] == "failed" and says in ended["error"], ended


def test_a_run_stopped_while_it_waits_never_begins(converting, monkeypatch):
    dest, job_id, _end = converting
    asked = _request(dest, _plan(dest, after_job=job_id)["plan_id"], after_job=job_id)
    ended = _as_a_job(asked, monkeypatch, lambda: next(jobs.jobs_dir().glob("run-*/")).joinpath("stop").touch())
    assert (ended["state"], ended["error"]) == ("stopped", "It was stopped while it waited, and nothing was done.")
    assert not dest.exists()


def test_results_there_before_the_conversion_are_replaced_only_when_asked(converting, plate):
    dest, job_id, _end = converting
    dest.mkdir()
    shutil.copytree(plate / "out", dest / "out")
    with pytest.raises(P.Refused, match="holds results of A01, A02 already"):
        _plan(dest, after_job=job_id)
    assert _plan(dest, after_job=job_id, replace=True)["would_do"]["replaces_wells"] == ["A01", "A02"]


def test_a_job_that_promises_no_dataset_cannot_be_followed(plate):
    job_id, process = _conversion(plate)
    process.kill(), process.wait()
    path = jobs.jobs_dir() / job_id / "job.json"
    path.write_text(json.dumps(json.loads(path.read_text()) | {"makes": None}))
    with pytest.raises(P.Refused, match="makes no dataset that can be planned with before it is there"):
        _plan(plate, after_job=job_id)
