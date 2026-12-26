"""Converting CZI files for an agent (``datasets/czi_import/agent_conversion.py``): plan, start, and the job.

The files are real CZI containers (``tests/_czi_fixture.py``). Unless a test says otherwise they are two files whose
wells are out of name order, with three timepoints, two channels and two fields.
"""

from __future__ import annotations

import asyncio
import dataclasses
import hashlib
import json
import os
import signal
import subprocess
import sys
import time
import zipfile
from pathlib import Path
from types import SimpleNamespace

import pytest

from agent import jobs, plans
from agent import protocol as P
from agent.job_process import Job, Stopped
from agent.mcp_server.supervisor import Supervisor, worker_command
from datasets import agent_conversion as C
from datasets.core import agent_conversion as core
from datasets.czi_import import agent_conversion as czi
from datasets.czi_import.czi_import_compute import ConversionParams
from tests._agent_processes import alive
from tests._agent_worker import AgentProcess
from tests._czi_fixture import plate_metadata_xml, plate_tiles, write_czi
from tests._repo_scan import REPO_ROOT

FILES = {"run0.czi": ("B02", "A10"), "run1.czi": ("A01", "C03")}


@pytest.fixture(autouse=True)
def own_state(tmp_path, monkeypatch):
    monkeypatch.setenv("ALLWELL_STATE_DIR", str(tmp_path / "state"))
    monkeypatch.setenv("ALLWELL_DESKTOP", "1")


def _czi(path, wells=(), *, tiles=None, channels=("DAPI", "GFP"), **shape):
    shape = {"fovs": 2, "timepoints": 3, "channels": len(channels), "wells": len(wells) or 2, **shape}
    named = {i: w for i, w in enumerate(wells) if w}
    return write_czi(path, tiles or plate_tiles(**shape), xml=plate_metadata_xml(scene_wells=named, channels=list(channels)))


def _source(tmp_path, files=FILES, **shape) -> Path:
    folder = tmp_path / "scans"
    folder.mkdir(exist_ok=True)
    for name, wells in files.items():
        _czi(folder / name, wells, **shape)
    return folder


def _plan(source, dest, **settings):
    return C.plan(P.PlanConversion(str(source), str(dest), P.ConversionSettings(**settings)))


def _request(source, dest, plan_id, approved=True, **settings):
    return P.StartConversion(str(source), str(dest), plan_id, P.ConversionSettings(**settings), approved)


def _run(tmp_path, source, dest, **settings):
    """Plan and convert, in this process."""
    plan_id = _plan(source, dest, **settings)["plan_id"]
    folder = tmp_path / "job"
    folder.mkdir(exist_ok=True)
    return C.run(dataclasses.asdict(_request(source, dest, plan_id, **settings)), Job(folder))


def _hashes(folder):
    return {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in folder.iterdir()}


# ── through the real processes ──────────────────────────────────────────────

def test_the_real_worker_plans_starts_and_finishes_and_leaves_the_sources_alone(tmp_path):
    source, dest = _source(tmp_path, z=3), tmp_path / "plate"
    before = _hashes(source)
    settings = {"z_import": "kept", "z_plane_indices": [0, 2]}
    with AgentProcess(tmp_path) as worker:
        plan = worker.ask("plan_conversion", source=str(source), destination=str(dest), settings=settings)["result"]
        assert plan["found"]["wells"] == ["B02", "A10", "A01", "C03"] and not dest.exists()
        begun = worker.ask("start_conversion", source=str(source), destination=str(dest), settings=settings,
                           plan_id=plan["plan_id"], approved=True)["result"]
        assert begun["state"] in ("running", "done") and begun["folder"] == str(dest)
        deadline = time.monotonic() + 60
        while (got := worker.ask("job_status", job_id=begun["job_id"])["result"])["state"] == "running":
            assert time.monotonic() < deadline
            time.sleep(0.05)
        assert worker.ask("stop_job", job_id=begun["job_id"])["result"] == got
    assert got["state"] == "done", got
    result = got["result"]
    assert (result["folder_to_analyse"], result["channel_tokens"], result["images_written"], result["shortfall"]) == (
        str(dest), ["DAPI", "GFP"], 48, None)
    assert got["progress"]["done"] == got["progress"]["total"] == 4
    assert sorted(p.stem for p in (dest / "in").glob("*.zip")) == ["A01", "A10", "B02", "C03"]
    assert _hashes(source) == before
    assert (tmp_path / "state" / "agent" / "jobs" / begun["job_id"] / "result.json").is_file()
    assert not (tmp_path / "state" / "jobs").exists()


def test_a_conversion_outlives_the_worker_that_is_killed(tmp_path):
    """As the MCP server kills it, by the worker's whole process group, with the conversion under way."""
    wells = [f"{row}{col:02d}" for row in "ABCDEF" for col in range(1, 9)]
    source, dest = tmp_path / "scans", tmp_path / "plate"
    source.mkdir()
    _czi(source / "plate.czi", wells, shape=(256, 256), timepoints=2)

    async def body():
        sup = Supervisor(worker_command(sys.executable), tmp_path / "log")

        async def ask(method, **params):
            answer = await sup.call(method, params)
            assert answer.error is None, answer.error
            return answer.result

        pid = None
        try:
            await sup.start()
            where = {"source": str(source), "destination": str(dest)}
            plan = await ask("plan_conversion", **where)
            begun = await ask("start_conversion", **where, plan_id=plan["plan_id"], approved=True)
            record = tmp_path / "state" / "agent" / "jobs" / begun["job_id"] / "process.json"
            pid = json.loads(record.read_text())["pid"]
            while not list(dest.glob("in/*.zip")):
                await asyncio.sleep(0.002)
            os.killpg(pid, signal.SIGSTOP)              # held where it is, so that the worker surely dies first
            assert len(list(dest.glob("in/*.zip"))) < len(wells)
            first = sup._proc.pid
            sup.kill()
            while alive(first) or sup._proc.returncode is None:
                await asyncio.sleep(0.01)
            assert alive(pid)
            held = await ask("job_status", job_id=begun["job_id"])
            assert sup._proc.pid != first and held["state"] == "running"
            os.killpg(pid, signal.SIGCONT)
            while (got := await ask("job_status", job_id=begun["job_id"]))["state"] == "running":
                await asyncio.sleep(0.05)
            assert got["state"] == "done" and sorted(got["result"]["wells"]) == wells
        finally:
            if pid and alive(pid):
                os.killpg(pid, signal.SIGKILL)
            await sup.close()

    asyncio.run(asyncio.wait_for(body(), 80))


def test_no_window_is_built_and_no_qt_is_loaded(tmp_path):
    source = _source(tmp_path)
    lines = [{"id": 1, "method": "plan_conversion", "params": {"source": str(source), "destination": str(tmp_path / "o")}},
             {"id": 2, "method": "job_status", "params": {"job_id": "x"}},
             {"id": 3, "method": "stop_job", "params": {"job_id": "x"}}]
    said = subprocess.run(
        [sys.executable, "-c", "import sys, allwell_agent as A\n"
         "w = A.Worker(lambda: 1 / 0)\n"
         "for line in sys.stdin: print(A.answer(w, A.METHODS_HERE, line), end='')\n"
         "print('PySide6' in sys.modules)"],
        cwd=REPO_ROOT, input="\n".join(map(json.dumps, lines)), capture_output=True, text=True, timeout=60).stdout
    *replies, qt = said.splitlines()
    assert [json.loads(r)["ok"] for r in replies] == [True, False, False] and qt == "False"
    assert all("There is no job" in json.loads(r)["error"]["message"] for r in replies[1:])


# ── what the plan says ──────────────────────────────────────────────────────

def _czi_params(**settings) -> ConversionParams:
    return czi.CziConversion(Path("s"), Path("d"), P.ConversionSettings(**settings)).params


def test_the_settings_are_the_converters_own():
    """Each is a field of the converter's own form, or its answer is listed in ``tests/test_agent_dataset_tools.py``."""
    assert czi.CziConversion.SETTINGS == {f.name for f in dataclasses.fields(ConversionParams)}
    assert _czi_params() == ConversionParams()
    assert _czi_params(
        well_source="grid", grid_rows=2, grid_cols=3, origin="B02", direction="col", serpentine=False,
        timepoint_subset=["t1"], z_plane_indices=[2], use_folder=False) == ConversionParams(
        well_source="grid", grid_rows=2, grid_cols=3, origin="B02", direction="col", serpentine=False,
        timepoint_subset=("t1",), z_plane_indices=(2,), use_folder=False)


def test_what_else_is_in_a_folder_is_told_and_another_format_asked_about(tmp_path):
    source = _source(tmp_path)
    for name in (".DS_Store", "._run0.czi", "notes.txt"):
        (source / name).write_bytes(b"x")
    assert _plan(source, tmp_path / "o")["left_out"] == [
        {"what": "other files in the source folder, which this conversion does not read", "count": 1, "names": ["notes.txt"]}]
    (source / "overview.tif").write_bytes(b"x")
    assert [q["settings"] for q in _plan(source, tmp_path / "o")["needs_an_answer"]] == [["format"]]
    assert _plan(source, tmp_path / "o", format="czi")["left_out"][0]["names"] == ["notes.txt", "overview.tif"]


def test_a_plan_says_what_would_be_made_and_writes_nothing(tmp_path):
    source, dest = _source(tmp_path), tmp_path / "new" / "plate"
    got = _plan(source, dest, well_subset=["C03", "B02"], timepoint_subset=["t2", "t0"])
    assert got["needs_an_answer"] == [] and got["found"]["fields_per_well"] == {"B02": 2, "A10": 2, "A01": 2, "C03": 2}
    assert got["found"]["timepoints"] == ["t0", "t1", "t2"] and got["timepoints_kept"] == ["t0", "t2"]
    would = got["would_write"]
    assert would["wells"] == ["B02", "C03"] and would["images"] == 2 * 2 * 2 * 2
    assert would["about_bytes"] == 16 * 4 * 6 * 2 and would["free_bytes"] > 0
    assert any("named by position" in text for text in got["warnings"]) and "2 file(s)" in got["summary"]
    assert got["source"]["bytes"] == sum(p.stat().st_size for p in source.iterdir())
    assert not (tmp_path / "new").exists()


def test_the_size_is_what_the_kept_planes_take(tmp_path):
    """A stack beside a channel of one plane, with planes picked and strided: checked against the images written."""
    tiles = [t for t in plate_tiles(wells=2, fovs=1, timepoints=2, channels=2, z=5) if t.c == 0 or t.z == 0]
    source = _source(tmp_path, {})
    _czi(source / "a.czi", ("B01", "A01"), tiles=tiles)
    sizes = {}
    for name, settings in {"all": {"z_import": "kept"}, "flat": {"z_import": "max_projection"},
                           "some": {"z_import": "kept", "z_plane_indices": [0, 1, 4], "z_plane_stride": 2}}.items():
        dest = tmp_path / name
        sizes[name] = _plan(source, dest, **settings)["would_write"]["about_bytes"]
        _run(tmp_path, source, dest, **settings)
        assert sizes[name] == _pixel_bytes(dest), name
    assert sizes["all"] == 4 * 6 * 48 and sizes["flat"] == 4 * 2 * 48 and sizes["some"] == 4 * 3 * 48


def _pixel_bytes(dest) -> int:
    import io

    import tifffile
    total = 0
    for archive in (dest / "in").glob("*.zip"):
        with zipfile.ZipFile(archive) as z:
            total += sum(tifffile.imread(io.BytesIO(z.read(n))).nbytes for n in z.namelist() if n.endswith(".tif"))
    return total


def test_a_plan_that_does_not_fit_and_stacks_that_are_short_are_said(tmp_path, monkeypatch):
    short = [t for t in plate_tiles(wells=2, fovs=2, z=3) if (t.scene, t.tile, t.c, t.z) != (1, 1, 0, 2)]
    source = _source(tmp_path, {})
    _czi(source / "a.czi", ("B01", "A01"), tiles=short)
    monkeypatch.setattr(core.shutil, "disk_usage", lambda _p: SimpleNamespace(free=1000))
    got = _plan(source, tmp_path / "o", z_import="kept")
    assert any(text.startswith("1 stack(s) hold fewer Z planes") for text in got["warnings"])
    assert any("not enough free space" in text for text in got["warnings"])
    result = _run(tmp_path, source, tmp_path / "o", z_import="kept")
    assert result["shortfall"]["stacks_short_of_planes"] == {"A01": 1}


def test_the_stand_in_plan_of_the_servers_tests_has_the_real_ones_shape(tmp_path):
    def shape(value):
        return {k: shape(v) for k, v in value.items()} if isinstance(value, dict) else type(value).__name__

    real = _plan(_source(tmp_path), tmp_path / "o")
    fake = json.loads((REPO_ROOT / "tests" / "_agent_plan.json").read_text())
    for answer in (real, fake):
        answer["found"]["fields_per_well"] = answer["settings"] = None
    assert shape(fake) == shape(real)


# ── what is asked and not guessed ───────────────────────────────────────────

GRID = {"well_source": "grid", "grid_rows": 1, "grid_cols": 2, "origin": "B02", "direction": "row", "serpentine": False}


@pytest.mark.parametrize("files, shape, given, asked, answers", [
    # Wells the files do not name, all of them or one; then how the grid was walked, whatever is still unsaid.
    ({"a.czi": ("", "")}, {}, {}, ["well_source", *core.GRID_SETTINGS], GRID),
    ({"a.czi": ("A01", "")}, {}, {}, ["well_source", *core.GRID_SETTINGS], GRID),
    ({"a.czi": ("", "")}, {}, {"well_source": "grid", "grid_rows": 1, "grid_cols": 2, "origin": "B02"},
     ["direction", "serpentine"], GRID),
    # A Z stack nobody chose for.
    (FILES, {"z": 3}, {}, ["z_import"], {"z_import": "max_projection"}),
])
def test_what_only_the_person_knows_is_asked(tmp_path, files, shape, given, asked, answers):
    source, dest = _source(tmp_path, files, **shape), tmp_path / "o"
    got = _plan(source, dest, **given)
    assert [q["settings"] for q in got["needs_an_answer"]] == [asked] and got["needs_an_answer"][0]["question"]
    assert got["plan_id"] is got["would_write"] is got["summary"] is got["settings"] is None
    with pytest.raises(P.Refused, match=f"still needs an answer about .*{asked[-1]}"):
        C.start(_request(source, dest, "x", **given))
    settled = _plan(source, dest, **{**given, **answers})
    assert settled["needs_an_answer"] == [] and settled["plan_id"]


def test_the_grids_answers_place_the_wells(tmp_path):
    source = _source(tmp_path, {"a.czi": ("", "", "", "")})
    answers = {**GRID, "grid_rows": 2, "direction": "col", "serpentine": True}
    assert _plan(source, tmp_path / "o", **answers)["found"]["wells"] == ["B02", "C02", "C03", "B03"]


def test_one_file_of_several_asks_whether_it_is_the_plate(tmp_path):
    source = _source(tmp_path) / "run1.czi"
    got = _plan(source, tmp_path / "o")
    assert [q["settings"] for q in got["needs_an_answer"]] == [["use_folder"]]
    assert _plan(source, tmp_path / "o", use_folder=False)["found"]["wells"] == ["A01", "C03"]
    assert _plan(source, tmp_path / "o", use_folder=True)["found"]["wells"] == ["B02", "A10", "A01", "C03"]


def test_files_that_disagree_are_a_question(tmp_path):
    source = _source(tmp_path)
    _czi(source / "run2.czi", ("D01", "D02"), timepoints=2)
    got = _plan(source, tmp_path / "o")
    assert [q["settings"] for q in got["needs_an_answer"]] == [["source"]] and got["found"] is None
    assert "run2.czi" in got["needs_an_answer"][0]["question"]


def test_files_of_different_depth_can_be_projected(tmp_path):
    source = _source(tmp_path, z=3)
    _czi(source / "run2.czi", ("D01", "D02"), z=2)
    got = _plan(source, tmp_path / "o", z_import="kept")
    assert [(q["settings"], q["options"]) for q in got["needs_an_answer"]] == [(["z_import"], ["max_projection"])]
    assert _plan(source, tmp_path / "o", z_import="max_projection")["plan_id"]


@pytest.mark.parametrize("settings, says", [
    ({"grid_rows": 2}, "grid_rows are used only with well_source"),
    ({**GRID, "grid_rows": -2}, "[Rr]ows"),
    ({**GRID, "grid_rows": 5}, "10|position"),
    ({"timepoint_stride": 0}, "[Tt]imepoint"),
    ({"workers": -1}, "Worker threads must be a positive whole number"),
    ({"timepoint_subset": ["t9"]}, "t9"),
    ({"well_subset": ["H12"]}, "H12"),
    ({"z_plane_stride": 2}, "these files hold one plane"),
])
def test_settings_that_cannot_be_are_refused(tmp_path, settings, says):
    with pytest.raises(P.Refused, match=says):
        _plan(_source(tmp_path), tmp_path / "o", **settings)


def test_a_source_that_cannot_be_read_is_refused(tmp_path):
    source = _source(tmp_path)
    for given, says in ((tmp_path / "nope", "does not exist"), (tmp_path, "holds nothing All-Well converts")):
        with pytest.raises(P.Refused, match=says):
            _plan(given, tmp_path / "o")
    (source / "torn.czi").write_bytes(b"not a CZI")
    with pytest.raises(P.Refused, match="torn.czi"):
        _plan(source, tmp_path / "o")
    with pytest.raises(P.Refused, match="not an absolute path"):
        _plan("scans", tmp_path / "o")


# ── raw files ───────────────────────────────────────────────────────────────

def _spellings(tmp_path, source):
    (tmp_path / "link").symlink_to(source)
    (tmp_path / "has-in").mkdir()
    (tmp_path / "has-in" / "in").symlink_to(source)
    (tmp_path / "file-link").symlink_to(source / "run0.czi")
    return {"itself": source, "above": tmp_path, "a link": tmp_path / "link", "its in is a link": tmp_path / "has-in",
            "dots": source / "sub" / "..", "a file": source / "run0.czi", "in a file": source / "run0.czi" / "x",
            "a link to a file": tmp_path / "file-link"}


@pytest.mark.parametrize("how", ["itself", "above", "a link", "its in is a link", "dots", "a file", "in a file",
                                 "a link to a file"])
def test_a_destination_that_holds_or_is_a_raw_file_is_refused(tmp_path, how):
    source = _source(tmp_path)
    before = _hashes(source)
    dest = _spellings(tmp_path, source)[how]
    for request in (lambda d: _plan(source, d), lambda d: C.start(_request(source, d, "x")),
                    lambda d: C.run(dataclasses.asdict(_request(source, d, "x")), Job(tmp_path))):
        with pytest.raises(P.Refused, match="Raw files are never written over"):
            request(dest)
    assert _hashes(source) == before


def test_a_source_reached_through_links_is_protected_where_it_really_is(tmp_path):
    real = _source(tmp_path)
    linked = tmp_path / "linked"
    linked.mkdir()
    for name in FILES:
        (linked / name).symlink_to(real / name)
    for dest in (real, linked):
        with pytest.raises(P.Refused, match="Raw files are never written over"):
            _plan(linked, dest)
    assert _plan(linked, tmp_path / "beside")["plan_id"] and _plan(real, real / "new")["plan_id"]


def test_a_raw_file_beside_the_one_chosen_is_protected_too(tmp_path):
    source = _source(tmp_path)
    with pytest.raises(P.Refused, match="is a source file, or inside one"):
        _plan(source / "run0.czi", source / "run1.czi", use_folder=False)


def test_a_destination_that_holds_other_images_or_cannot_be_made_is_refused(tmp_path, monkeypatch):
    source = _source(tmp_path)
    (tmp_path / "other" / "in").mkdir(parents=True)
    with zipfile.ZipFile(tmp_path / "other" / "in" / "A01.zip", "w") as z:
        z.writestr("raw.tif", b"x")
    for settings in ({}, {"use_folder": None, "z_import": None}):
        with pytest.raises(P.Refused, match="Already holds converted wells"):
            _plan(source, tmp_path / "other", **settings)
    (tmp_path / "a-file").write_text("x")
    with pytest.raises(P.Refused, match="a-file is a file"):
        _plan(source, tmp_path / "a-file" / "plate")
    monkeypatch.setattr(core.os, "access", lambda p, _mode: Path(p) != tmp_path)
    with pytest.raises(P.Refused, match="does not let All-Well write in"):
        _plan(source, tmp_path / "plate")


def test_a_taken_destination_is_refused_before_the_questions(tmp_path):
    source = _source(tmp_path, z=3)
    (tmp_path / "other" / "in").mkdir(parents=True)
    with zipfile.ZipFile(tmp_path / "other" / "in" / "A01.zip", "w") as z:
        z.writestr("raw.tif", b"x")
    with pytest.raises(P.Refused, match="Already holds converted wells"):
        _plan(source, tmp_path / "other")


# ── start holds to the plan ─────────────────────────────────────────────────

@pytest.fixture
def begun(monkeypatch):
    calls = []
    monkeypatch.setattr(jobs, "start", lambda *a, **k: calls.append((a, k)) or {"job_id": "j"})
    return calls


def test_only_an_approved_start_begins_a_job(tmp_path, begun):
    source, dest = _source(tmp_path), tmp_path / "plate"
    plan = _plan(source, dest)
    assert C.start(_request(source, dest, plan["plan_id"], approved=False))["plan_id"] == plan["plan_id"]
    assert begun == []
    assert C.start(_request(source, dest, plan["plan_id"])) == {"job_id": "j"}
    assert begun[0][1]["title"] == "Convert 4 wells from scans into plate" and begun[0][1]["writes"] == dest


def _touch(source):
    os.utime(source / "run1.czi", ns=(1, 1))


@pytest.mark.parametrize("change, settings, dest, says", [
    (_touch, {}, "o", "run1.czi was changed"),
    (lambda s: (s / "run1.czi").unlink(), {}, "o", "run1.czi is gone"),
    (lambda s: _czi(s / "run2.czi", ("D01", "D02")), {}, "o", "run2.czi is new"),
    (lambda s: None, {"timepoint_stride": 2}, "o", "timepoint_stride was 1 and is 2"),
    (lambda s: None, {}, "p", "the destination was .*/o and is .*/p"),
])
def test_a_start_that_is_not_what_was_planned_says_what_changed(tmp_path, begun, change, settings, dest, says):
    source = _source(tmp_path)
    plan_id = _plan(source, tmp_path / "o")["plan_id"]
    change(source)
    with pytest.raises(P.Refused, match=says) as said:
        C.start(_request(source, tmp_path / dest, plan_id, **settings))
    assert str(said.value).count(";") == 0, "it names more than what changed"
    assert begun == []


def test_a_plan_id_nobody_gave_starts_nothing(tmp_path, begun):
    with pytest.raises(P.Refused, match="There is no plan 'approved'"):
        C.start(_request(_source(tmp_path), tmp_path / "o", "approved"))
    assert begun == []


def test_a_destination_that_became_a_link_is_not_the_one_planned(tmp_path, begun):
    source, dest = _source(tmp_path), tmp_path / "o"
    plan_id = _plan(source, dest)["plan_id"]
    (tmp_path / "elsewhere").mkdir()
    dest.symlink_to(tmp_path / "elsewhere")
    with pytest.raises(P.Refused, match="the destination was .*/o and is .*/elsewhere"):
        C.start(_request(source, dest, plan_id))


def test_the_job_checks_once_more_before_it_writes(tmp_path):
    source, dest = _source(tmp_path), tmp_path / "o"
    asked = dataclasses.asdict(_request(source, dest, _plan(source, dest)["plan_id"]))
    _touch(source)
    with pytest.raises(P.Refused, match="run1.czi was changed"):
        C.run(asked, Job(tmp_path))
    assert not dest.exists()


def test_old_plans_are_forgotten(tmp_path, monkeypatch):
    monkeypatch.setattr(plans, "KEEP_PLANS", 2)
    source = _source(tmp_path)
    ids = []
    for n in (1, 2, 3):
        ids.append(_plan(source, tmp_path / "o", timepoint_stride=n)["plan_id"])
        os.utime(plans.plans_dir() / f"{ids[-1]}.json", ns=(n * 10**18 // 10**9, n * 10**9))
    assert {p.stem for p in plans.plans_dir().glob("*.json")} == set(ids[1:])


# ── what is there already ───────────────────────────────────────────────────

class _StopsAfter(Job):
    """Asked to stop once *n* wells are whole."""

    def __init__(self, folder, dest, n):
        super().__init__(folder)
        self._dest, self._n = dest, n

    def stop_asked(self):
        return len(list(self._dest.glob("in/*.zip"))) >= self._n


def test_a_stopped_conversion_is_finished_and_not_done_again(tmp_path, monkeypatch):
    source, dest = _source(tmp_path), tmp_path / "o"
    plan = _plan(source, dest, workers=1)
    with pytest.raises(Stopped):
        C.run(dataclasses.asdict(_request(source, dest, plan["plan_id"], workers=1)), _StopsAfter(tmp_path, dest, 1))
    there = {p.name: p.stat().st_mtime_ns for p in dest.glob("in/*.zip")}
    assert 1 <= len(there) < 4
    again = _plan(source, dest, workers=1)
    kept = sorted(Path(n).stem for n in there)
    assert sorted(again["would_write"]["keeps_wells"]) == kept and again["would_write"]["replaces_wells"] == []
    assert not set(kept) & set(again["would_write"]["wells"])
    assert again["plan_id"] == plan["plan_id"] and any("interrupted" in t.lower() or "resum" in t.lower()
                                                       for t in again["warnings"])
    assert sorted(again["destination"]["converted_wells"]) == kept
    kept_at_first = []
    monkeypatch.setattr(Job, "progress", lambda _self, **p: kept_at_first.append(p["done"]) if "total" in p else None)
    result = _run(tmp_path, source, dest, workers=1)
    assert sorted(result["wells"]) == ["A01", "A10", "B02", "C03"] and sorted(result["wells_kept"]) == kept
    assert {n: (dest / "in" / n).stat().st_mtime_ns for n in there} == there
    assert kept_at_first == [len(kept)], "the wells already there are counted as done from the start"
    # Another way of converting them cannot be added to what is there.
    with pytest.raises(P.Refused, match="Already holds converted wells"):
        _plan(source, dest, timepoint_stride=2)


def test_a_window_with_the_destination_open_is_told_and_does_not_stop_it(tmp_path):
    from agent import open_windows
    from core.open_datasets import WindowRecord

    source, dest, window = _source(tmp_path), tmp_path / "o", WindowRecord()
    _run(tmp_path, source, dest, well_subset=["B02"])
    window.holds(source)
    planned = _plan(source, dest)
    assert open_windows.WRITES not in planned["warnings"]
    for folder in (dest / "out", dest):
        window.holds(folder)
        shown = C.start(_request(source, dest, planned["plan_id"], approved=False))
        assert open_windows.WRITES in shown["warnings"] and shown["plan_id"] == planned["plan_id"]
        assert [t for t in shown["warnings"] if t != open_windows.WRITES] == planned["warnings"]
    assert sorted(_run(tmp_path, source, dest)["wells"]) == ["A01", "A10", "B02", "C03"]
    window.close()


def test_wells_converted_before_are_named_as_replaced_and_are_part_of_what_is_approved(tmp_path, begun):
    source, dest = _source(tmp_path), tmp_path / "o"
    both = {"well_subset": ["A01", "B02"]}
    fresh = _plan(source, dest, **both)
    assert fresh["would_write"]["replaces_wells"] == []
    _run(tmp_path, source, dest, well_subset=["B02", "C03"])
    with pytest.raises(P.Refused, match="would write over were none and are B02"):
        C.start(_request(source, dest, fresh["plan_id"], **both))
    again = _plan(source, dest, **both)
    assert again["would_write"]["replaces_wells"] == ["B02"] and again["would_write"]["wells"] == ["B02", "A01"]
    assert "1 well(s) this conversion made before are written again: B02." in again["warnings"]
    assert again["destination"]["holds"]["names"] == [".aw_converted", "in"]
    # What another set of files would make is another plate, whatever the settings.
    _czi(source / "run2.czi", ("D01", "D02"))
    with pytest.raises(P.Refused, match="Already holds converted wells"):
        _plan(source, dest, **both)


def test_a_shortfall_is_its_own_field_and_covers_the_wells_converted_before(tmp_path):
    source = _source(tmp_path, {})
    tiles = [t for t in plate_tiles(wells=2, fovs=2, timepoints=3) if (t.scene, t.tile, t.t, t.c) != (0, 1, 2, 1)]
    _czi(source / "a.czi", ("B02", "A01"), tiles=tiles)
    plan = _plan(source, tmp_path / "o")
    assert any("1" in t and "missing" in t.lower() or "short" in t.lower() for t in plan["warnings"])
    first = _run(tmp_path, source, tmp_path / "o", well_subset=["B02"])
    assert first["shortfall"]["images_missing"] == {"B02": 1} and "B02" in first["shortfall"]["details"]["names"][0]
    second = _run(tmp_path, source, tmp_path / "o", well_subset=["A01"])
    assert second["wells"] == ["A01"] and second["shortfall"]["images_missing"] == {"B02": 1}


def test_a_converter_refusal_in_the_job_is_an_answer_and_a_defect_is_not(tmp_path, monkeypatch):
    source, dest = _source(tmp_path), tmp_path / "o"
    asked = dataclasses.asdict(_request(source, dest, _plan(source, dest)["plan_id"]))
    for raised, expected in ((ValueError("no"), P.Refused), (OSError("disk"), OSError)):
        def fails(*_a, _raised=raised, **_k):
            raise _raised
        monkeypatch.setattr(czi, "convert_with_result", fails)
        with pytest.raises(expected):
            C.run(asked, Job(tmp_path))


def test_wells_that_end_together_are_all_counted(tmp_path, monkeypatch):
    """The first of two is held between counting and telling. Told after the second, its lower count stood as the last word."""
    import threading
    from types import SimpleNamespace

    from datasets import agent_conversion as C

    told, first_counts, second_done = [], threading.Event(), threading.Event()

    def progress(**what):
        if what == {"done": 1}:
            first_counts.set()
            second_done.wait(1.0)
        told.append(what)

    def convert(_job, on_well):
        first = threading.Thread(target=on_well, args=("A01", 1, 1))
        first.start()
        assert first_counts.wait(5)
        second = threading.Thread(target=lambda: (on_well("A02", 1, 1), second_done.set()))
        second.start()
        first.join()
        second.join()

    monkeypatch.setattr(C, "read_params", lambda _of, _what: None)
    monkeypatch.setattr(C, "_checked", lambda _request: SimpleNamespace(kept=[], writes=["A01", "A02"], convert=convert))
    C.run({}, SimpleNamespace(progress=progress, show=lambda *_: None, event=lambda *_: None))
    assert [t["done"] for t in told if set(t) == {"done"}] == [1, 2]
