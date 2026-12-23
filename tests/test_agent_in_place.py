"""Concatenate in place, Subset in place, and undoing an addition, for an agent (``datasets/core/agent_in_place.py``).

These are the only ways an agent has of changing raw image files, which are the person's only copy. So every test compares
each image's bytes, which name the dataset, well, channel, field and timepoint they were written for, and the work is killed
at every point of the page's own code, in the job's real process.
"""

from __future__ import annotations

import io
import json
import os
import re
import sys
import time
import zipfile
from pathlib import Path

import pytest

from agent import app_jobs, jobs, links, recipes
from agent import protocol as P
from analyze.agent_run import plan as plan_run
from core.open_datasets import WindowRecord
from datasets import agent_change as A
from datasets.core.agent_in_place import size_words
from datasets.subset.subset_compute import IN_PLACE_MARKER
from pipeline.suspend import ALIVE_FILENAME
from services.job_queue import JobSpec, queue_path
from tests._append_crash import crash_append
from tests.test_agent_change import _analysed, _bytes, _members, _raw, _run, own_state  # noqa: F401 (an autouse fixture)
from tests.test_agent_change import _through_the_worker
from util import zip_append
from util.acquisition_record import read_record, validate_against_archives
from util.process_identity import pid_alive

ONE = {"wells": ("A01", "B02", "C03"), "timepoints": ("0h", "6h", "24h"), "pixel": 0.5}
CUT = {"wells": ["A01", "B02"], "timepoints": ["0h", "24h"], "channels": ["GFP"]}


def _images(root) -> dict[str, bytes]:
    return {name: data for archive in sorted((root / "in").glob("*.zip")) for name, data in _members(archive).items()}


def _kept(images: dict) -> dict:
    """What CUT leaves of ONE."""
    return {n: d for n, d in images.items() if re.fullmatch(r"E_GFP_(A01|B02)_f\d_(0h|24h)\.tif", n)}


def _cut(root, **what):
    return A.plan(P.PlanSubset(str(root), in_place=True, **what))


def _add(one, two, gap="6h", **more):
    return A.plan(P.PlanConcatenate(str(one), str(two), gap=gap, in_place=True, **more))


def _undo(root):
    return A.plan(P.PlanUndoAddition(str(root)))


def _begin(plan):
    return A.start(P.StartDatasetChange(plan["plan_id"], approved=True))


def _ended(job_id: str) -> dict:
    deadline = time.monotonic() + 60
    while (got := jobs.status(job_id))["state"] in jobs.LIVE:
        assert time.monotonic() < deadline
        time.sleep(0.05)
    return got


def _through_a_job(monkeypatch, plan, point: str, how: str = "kill") -> dict:
    script = Path(__file__).with_name("_in_place_job.py")
    with monkeypatch.context() as m:
        m.setattr(jobs, "job_command", lambda folder: [sys.executable, "-u", str(script), point, how, str(folder)])
        ended = _ended(_begin(plan)["job_id"])
    # It is known to have died from its lock, which the system lets go of a moment before the process itself is gone.
    pid, deadline = json.loads((jobs.jobs_dir() / ended["job_id"] / "process.json").read_text())["pid"], time.monotonic() + 20
    while pid_alive(pid):
        assert time.monotonic() < deadline
        jobs.state(ended["job_id"])         # collects a job that this process started
        time.sleep(0.02)
    return ended


def _pair(tmp_path):
    return (_raw(tmp_path / "day0", **ONE),
            _raw(tmp_path / "day1", wells=("A01", "B02", "D04"), timepoints=("0h", "3h"), pixel=0.5))


def _added(two: Path, *, gap=30) -> dict:
    """Dataset 2's images under the names they get in dataset 1, whose last timepoint is 24h."""
    return {re.sub(r"_(\d)h\.", lambda m: f"_{gap + int(m[1])}h.", n): d for n, d in _images(two).items()}


# ── through the real worker ─────────────────────────────────────────────────

def test_a_dataset_is_cut_in_place_by_a_real_job(tmp_path):
    root = _raw(tmp_path / "plate", **ONE)
    before = _images(root)
    plan, got = _through_the_worker(tmp_path, "plan_subset", source=str(root), in_place=True, **CUT)
    assert _images(root) == _kept(before) and len(_kept(before)) == 8
    assert sorted(p.name for p in root.iterdir()) == ["in"]
    assert sorted(p.name for p in (root / "in").iterdir()) == ["A01.zip", "B02.zip", "acquisition.json"]
    assert validate_against_archives(root, read_record(root)).ok and sorted(read_record(root)["timepoints"]) == ["0h", "24h"]
    assert plan["asks"] == ("An AI agent asks to DELETE raw images from a dataset for good. No copy of them is kept, and nothing "
                            "can bring them back.")
    size = sum(i.compress_size for a in ("A01", "B02", "C03") for i in _infos(root, a, before))
    assert plan["told"][:2] == [f"Dataset: {root} (3 well(s), 3 timepoint(s), 36 image(s))",
                                f"WILL BE DELETED FOR GOOD: 28 of 36 image(s), about {size_words(size)}"]
    assert plan["deletes"] == [{"what": "whole wells", "count": 1, "names": ["C03"]},
                               {"what": "timepoints", "count": 1, "names": ["6h"]},
                               {"what": "channels", "count": 1, "names": ["DAPI"]}]
    assert plan["named"] == [{"what": "What stays: 8 image(s), in wells", "count": 2, "names": ["A01", "B02"]}]
    assert plan["last"].startswith("If the work is stopped part-way, some wells are cut and others are not")
    assert got["result"]["images"] == 8 and got["result"]["wells"]["names"] == ["A01", "B02"]
    assert "plan_run" in got["result"]["next"] and got["result"]["shortfall"] is None


def _infos(root, well, before):
    """The sizes of the images that went, which are stored as they are."""
    kept = _kept(before)
    return [type("I", (), {"compress_size": len(data)}) for name, data in before.items() if f"_{well}_" in name and name not in kept]


def test_a_timepoint_is_added_in_place_by_a_real_job(tmp_path):
    one, two = _pair(tmp_path)
    before, second = _images(one), _bytes(two)
    plan, got = _through_the_worker(tmp_path, "plan_concatenate", dataset1=str(one), dataset2=str(two), gap="6h", in_place=True)
    assert _images(one) == {**before, **_added(two)} and _bytes(two) == second
    assert sorted(p.name for p in (one / "in").iterdir()) == ["A01.zip", "B02.zip", "C03.zip", "D04.zip", "acquisition.json"]
    assert plan["asks"].startswith("An AI agent asks to ADD images to a dataset's own raw archives. The images that are in them stay")
    size = size_words(sum(len(d) for d in _images(two).values()))
    assert plan["told"] == [
        f"Dataset 1, which is changed: {one} (3 well(s), 3 timepoint(s), 36 image(s))",
        f"Dataset 2, which is only read: {two} (3 well(s), 2 timepoint(s), 24 image(s))",
        "Dataset 2 begins 6h after dataset 1's last timepoint (24h), as given",
        "Dataset 2's timepoints become: 0h -> 30h, 3h -> 33h", f"ADDED: 24 image(s), about {size}, at 30h, 33h"]
    assert plan["named"] == [{"what": "Archives that are added to, of wells", "count": 2, "names": ["A01", "B02"]},
                             {"what": "Archives that are new, of wells", "count": 1, "names": ["D04"]}]
    assert plan["deletes"] == [] and "put back exactly as they were" in plan["last"] and "no undo" in plan["last"]
    assert "Wells only in dataset 1: C03." in plan["warnings"]
    assert got["result"]["added_to"]["names"] == ["A01", "B02", "D04"] and "plan_run" in got["result"]["next"]
    with pytest.raises(P.Refused, match="already in dataset 1"):
        _add(one, two, gap="0.001h")


def test_an_addition_that_was_cut_short_is_undone_by_a_real_job(tmp_path):
    root = _raw(tmp_path / "plate", **ONE)
    before = _bytes(root)
    crash_append(root / "in" / "B02.zip", "mid")
    assert _bytes(root) != before
    plan, got = _through_the_worker(tmp_path, "plan_undo_addition", path=str(root))
    assert _bytes(root) == before
    assert plan["told"] == [f"Dataset: {root}", "Also put back: acquisition.json"] and plan["deletes"] == []
    assert plan["named"] == [{"what": "Archives put back as they were before it, of wells", "count": 1, "names": ["B02"]}]
    assert "Nothing of the addition is left" in got["result"]["next"] and "B02.zip" in got["result"]["summary"]
    with pytest.raises(P.Refused, match="nothing to undo"):
        _undo(root)


# ── killed at every point ───────────────────────────────────────────────────

CUTTING = ["written down", "half a copy", "copy whole", "one well cut", "all wells cut", "record cut", "before struck out"]


@pytest.mark.parametrize("point", CUTTING)
def test_a_cut_that_is_killed_keeps_every_image_that_was_to_stay_and_can_be_finished(tmp_path, monkeypatch, qapp, point):
    root = _raw(tmp_path / "plate", **ONE)
    before = _images(root)
    got = _through_a_job(monkeypatch, _cut(root, **CUT), point)
    assert got["state"] == "died", got
    there = _images(root)
    assert _kept(before).items() <= there.items() <= before.items()
    cut_wells = {"written down": 0, "half a copy": 0, "copy whole": 0, "one well cut": 1}.get(point, 3)
    assert len(there) == 36 - cut_wells * 8 - (4 if cut_wells == 3 else 0)
    assert "plan_subset with in_place and nothing chosen" in got["what_next"]
    # what an agent is told, and what the page says and offers
    for ask in (lambda: plan_run(P.PlanRun(path=str(root))), lambda: A.plan(P.PlanSubset(str(root), str(tmp_path / "new"))),
                lambda: _add(root, _raw(tmp_path / f"n{time.monotonic_ns()}"))):
        with pytest.raises(P.Refused, match="did not finish.*plan_subset with in_place and nothing chosen"):
            ask()
    with pytest.raises(P.Refused, match="interrupted in-place edit that kept .*Run that same edit again"):
        _cut(root, wells=["A01"])
    from datasets.subset.controller import SubsetController

    ctrl = SubsetController(on_open_in_review=lambda _p: None)
    try:
        ctrl.page._src_field.set_path(str(root))
        ctrl.page._on_source_changed()
        assert "interrupted in-place edit that keeps wells A01, B02; timepoints" in ctrl.page._interrupted_note.text()
        assert ctrl.page._run_btn.text() == "Finish the interrupted edit" and ctrl.page._run_btn.isEnabled()
    finally:
        ctrl.shutdown()
    # finished by the agent, with nothing chosen, to what an edit that was not interrupted leaves
    plan = _cut(root)
    assert plan["told"][0].startswith("This finishes an edit that was interrupted, and keeps wells A01, B02;")
    assert plan["deletes_images"] == len(there) - 8 and plan["settings"]["channels"] == ["GFP"]
    assert plan["plan_id"] == _cut(root, **CUT)["plan_id"]
    assert _ended(_begin(plan)["job_id"])["state"] == "done"
    assert _images(root) == _kept(before) and [p.name for p in root.iterdir()] == ["in"]
    assert sorted(p.name for p in (root / "in").iterdir()) == ["A01.zip", "B02.zip", "acquisition.json"]
    assert validate_against_archives(root, read_record(root)).ok


@pytest.mark.parametrize("point, archives", [
    ("run noted", []), ("half an archive", ["A01.zip"]), ("one archive added to", ["A01.zip"]),
    ("new archive made", ["A01.zip", "B02.zip"]), ("record merged", ["A01.zip", "B02.zip"])])
def test_an_addition_that_is_killed_is_undone_to_the_byte(tmp_path, monkeypatch, point, archives):
    one, two = _pair(tmp_path)
    before, second = _bytes(one), _bytes(two)
    got = _through_a_job(monkeypatch, _add(one, two), point)
    assert got["state"] == "died" and "plan_undo_addition" in got["what_next"]
    for ask in (lambda: plan_run(P.PlanRun(path=str(one))), lambda: _add(one, two), lambda: _cut(one, **CUT),
                lambda: A.plan(P.PlanSubset(str(one), str(tmp_path / "new")))):
        with pytest.raises(P.Refused, match="unfinished in-place addition.*plan_undo_addition"):
            ask()
    assert zip_append.pending_journals(one / "in")         # what the page's undo button goes by
    plan = _undo(one)
    assert list(plan["settings"]["puts_back"]) == archives
    new = ["D04.zip"] if point in ("new archive made", "record merged") else []
    assert plan["deletes"] == ([{"what": "archives the addition had begun to make, of wells", "count": 1,
                                 "names": [Path(name).stem for name in new]}] if new else [])
    assert bool(archives) == bool(plan["named"]) != ("No archive that was there before it had been changed" in plan["told"])
    # Each image of before is there already, although an archive cut off in the middle needs its undo to be read.
    assert _ended(_begin(plan)["job_id"])["state"] == "done"
    assert (_bytes(one), _bytes(two)) == (before, second)
    _run(tmp_path, _add(one, two))
    assert set(_images(one)) == _names(before) | set(_added(two))


def _names(before: dict) -> set[str]:
    return {name for path, data in before.items() if path.endswith(".zip") for name in zipfile.ZipFile(io.BytesIO(data)).namelist()}


@pytest.mark.parametrize("point", ["committed", "before the tracks"])
def test_an_addition_killed_after_it_was_committed_is_whole(tmp_path, monkeypatch, point):
    one, two = _pair(tmp_path)
    whole = {**_images(one), **_added(two)}
    got = _through_a_job(monkeypatch, _add(one, two), point)
    assert got["state"] == "died" and "the addition had finished" in got["what_next"] and _images(one) == whole
    if point == "committed":
        plan = _undo(one)
        assert plan["told"][1].startswith("The addition had finished, so its images stay") and plan["settings"]["only_notes"]
        assert plan["deletes"] == []
        got = _ended(_begin(plan)["job_id"])
        assert got["state"] == "done" and "its images are in the dataset" in got["result"]["next"]
    assert _images(one) == whole and not zip_append.pending_journals(one / "in")
    with pytest.raises(P.Refused, match="nothing to undo"):
        _undo(one)
    with pytest.raises(P.Refused, match="has this dataset already been added|already in"):
        A.plan(P.PlanConcatenate(str(one), str(two), gap="0.5h", in_place=True))


@pytest.mark.parametrize("point", ["one put back", "all put back"])
def test_an_undo_that_is_killed_is_done_again(tmp_path, monkeypatch, point):
    one, two = _pair(tmp_path)
    before = _bytes(one)
    _through_a_job(monkeypatch, _add(one, two), "record merged")
    got = _through_a_job(monkeypatch, _undo(one), point)
    assert got["state"] == "died" and "plan_undo_addition" in got["what_next"]
    assert _ended(_begin(_undo(one))["job_id"])["state"] == "done" and _bytes(one) == before


# ── asked to stop, and failing ──────────────────────────────────────────────

def test_a_cut_that_is_stopped_says_what_it_leaves(tmp_path, monkeypatch):
    root = _raw(tmp_path / "plate", **ONE)
    before = _images(root)
    got = _through_a_job(monkeypatch, _cut(root, **CUT), "one well cut", "stop")
    assert got["state"] == "stopped" and got["result"]["cut_in_part"]
    assert "cut in part: some wells hold only what is kept" in got["error"] and "nothing chosen" in got["error"]
    there = _images(root)
    assert _kept(before).items() <= there.items() and len(there) == 28
    assert _ended(_begin(_cut(root))["job_id"])["state"] == "done" and _images(root) == _kept(before)


def test_a_cut_archive_that_does_not_read_back_is_not_put_in_the_originals_place(tmp_path, monkeypatch):
    root = _raw(tmp_path / "plate", **ONE)
    before = _bytes(root)
    ended = _through_a_job(monkeypatch, _cut(root, **CUT), "copy cut short")
    said = json.dumps(ended)
    assert ended["state"] == "failed" and "archive A01.zip was not replaced and is as it was" in said and "did not read back whole" in said
    assert "call plan_subset with in_place and nothing chosen" in said
    assert {name: data for name, data in _bytes(root).items() if not name.startswith(".aw_")} == before
    assert _ended(_begin(_cut(root))["job_id"])["state"] == "done" and len(_images(root)) == 8


def test_two_images_of_one_name_stop_a_copy_for_an_agent_too(tmp_path):
    root = _raw(tmp_path / "plate", **ONE)
    with pytest.warns(UserWarning), zipfile.ZipFile(root / "in" / "A01.zip", "a") as archive:
        archive.writestr(archive.namelist()[0], b"corrected")
    with pytest.raises(P.Refused, match="holds two different files called .*The new dataset would hold only one of them"):
        A.plan(P.PlanSubset(str(root), str(tmp_path / "new")))


def test_an_addition_that_is_stopped_leaves_dataset_1_as_it_was(tmp_path, monkeypatch):
    one, two = _pair(tmp_path)
    before = _bytes(one)
    got = _through_a_job(monkeypatch, _add(one, two), "one archive added to", "stop")
    assert got["state"] == "stopped" and _bytes(one) == before and not got["result"]["unfinished"]
    assert got["error"] == f"It was stopped before it had finished. {one} is as it was before."


def test_an_addition_that_fails_is_put_back_and_one_that_cannot_be_says_so(tmp_path, monkeypatch):
    from agent.job_process import Failed
    from datasets.concatenate import in_place

    one, two = _pair(tmp_path)
    before, plan = _bytes(one), _add(one, two)

    def bad(item):
        raise in_place.ConcatError("a bad disk")

    with monkeypatch.context() as m:
        m.setattr(in_place, "verify_well", bad)
        with pytest.raises(Failed, match="a bad disk.*is as it was before") as failed:
            _run(tmp_path, plan)
        assert _bytes(one) == before and failed.value.result == {
            "dataset": str(one), "unfinished": False, "added": False, "says": f"{one} is as it was before."}
        m.setattr(zip_append, "_restore", lambda journal: (_ for _ in ()).throw(zip_append.AppendJournalError("no way back")))
        with pytest.raises(Failed, match="Not every archive .* could be put back.*plan_undo_addition"):
            _run(tmp_path, _add(one, two))
        with pytest.raises(P.Refused, match="still running|this process|unfinished"):
            _add(one, two)


def test_what_fails_after_the_images_were_added_does_not_deny_them(tmp_path, monkeypatch):
    from agent.job_process import Failed
    from datasets.concatenate import in_place

    one, two = _pair(tmp_path)
    whole = {**_images(one), **_added(two)}
    monkeypatch.setattr(in_place, "_drop_tracks", lambda *a: (_ for _ in ()).throw(OSError("read-only")))
    with pytest.raises(Failed, match="read-only. The images had all been added .* Do not add them again") as failed:
        _run(tmp_path, _add(one, two))
    assert failed.value.result["added"] and _images(one) == whole


# ── what the approval stands for ────────────────────────────────────────────

def _touch(root):
    """The same names with other bytes in them, as a plate that is converted again has."""
    names = list(_members(root / "in" / "C03.zip"))
    with zipfile.ZipFile(root / "in" / "C03.zip", "w") as archive:
        for name in names:
            archive.writestr(name, b"new")


@pytest.mark.parametrize("ask", [lambda one, two: _cut(one, **CUT), _add])
def test_a_dataset_that_changed_after_the_plan_is_not_changed(tmp_path, ask):
    one, two = _pair(tmp_path)
    plan = ask(one, two)
    _touch(one)
    before = _bytes(one)
    for do in (lambda: A.start(P.StartDatasetChange(plan["plan_id"])), lambda: _begin(plan), lambda: _run(tmp_path, plan)):
        with pytest.raises(P.Refused, match="not what was planned: C03.zip was changed"):
            do()
    assert _bytes(one) == before and not jobs.every()


def test_a_dataset_that_changes_between_the_approval_and_the_work_is_not_changed(tmp_path, monkeypatch):
    """The job looks at every file again when its turn has come."""
    root = _raw(tmp_path / "plate", **ONE)
    plan = _cut(root, **CUT)
    script = ("import sys\nfrom pathlib import Path\nfrom agent import job_process, turns\n"
              "real = turns.wait\n"
              "from tests.test_agent_in_place import _touch\n"
              "def wait(*a):\n    real(*a)\n    _touch(Path(sys.argv[2]))\n"
              "turns.wait = wait\nsys.exit(job_process.main(Path(sys.argv[1])))")
    monkeypatch.setattr(jobs, "job_command", lambda folder: [sys.executable, "-c", script, str(folder), str(root)])
    got = _ended(_begin(plan)["job_id"])
    assert got["state"] == "failed" and "C03.zip was changed" in got["error"]
    assert len(_images(root)) == 36 and not (root / IN_PLACE_MARKER).exists()


def test_the_plan_writes_nothing_and_the_approval_is_never_in_it(tmp_path):
    one, two = _pair(tmp_path)
    before = _bytes(one), _bytes(two)
    for plan in (_cut(one, **CUT), _add(one, two)):
        shown = A.start(P.StartDatasetChange(plan["plan_id"]))
        assert shown == plan and "job_id" not in shown
    assert (_bytes(one), _bytes(two)) == before and not jobs.every()
    assert not A.plan(P.PlanSubset(str(one), str(tmp_path / "new"), wells=["A01"])).get("in_place")


# ── never without its own approval, and never in a queue ────────────────────

def _job_on_record(kind="conversion", *, writes, reads=(), lane="local", ended=False):
    folder = jobs.jobs_dir() / jobs.new_id(kind)
    folder.mkdir(parents=True)
    (folder / "job.json").write_text(json.dumps({
        "kind": kind, "title": "Other work", "writes": str(writes), "reads": [str(r) for r in reads], "lane": lane, "after": [],
        "if_it_stops": "", "created": time.time(), "started_at": "", "instructions": {}, "makes": None, "app_job": None}))
    if ended:
        (folder / "result.json").write_text(json.dumps({"state": "done", "result": {}}))
    return folder.name


@pytest.mark.parametrize("lane, reads_it, waits", [
    ("local", False, True), ("remote", True, True), ("watch", True, True), ("remote", False, False)])
def test_work_in_place_does_not_wait_behind_another_job(tmp_path, lane, reads_it, waits):
    one, two = _pair(tmp_path)
    asks = [lambda: _cut(one, **CUT), lambda: _add(one, two)]
    plans_made = [ask() for ask in asks]
    _job_on_record(writes=tmp_path / "x", ended=True)
    other = _job_on_record(writes=tmp_path / "elsewhere", reads=[one] if reads_it else [], lane=lane)
    before = _bytes(one)
    for plan in plans_made:
        if waits:           # also for the look before the person is asked
            for approved in (False, True):
                with pytest.raises(P.Refused, match=f"Job {other} .*has not ended. Work in place never waits in the queue"):
                    A.start(P.StartDatasetChange(plan["plan_id"], approved=approved))
        else:
            assert A.start(P.StartDatasetChange(plan["plan_id"]))["plan_id"] == plan["plan_id"]
    assert _bytes(one) == before


def test_nothing_waits_for_work_in_place_and_it_waits_for_nothing(tmp_path):
    one, two = _pair(tmp_path)
    for ask in (P.PlanSubset(str(one), in_place=True, after_jobs=["x"], **CUT),
                P.PlanConcatenate(str(one), str(two), gap="1h", in_place=True, after_jobs=["x"])):
        with pytest.raises(P.Refused, match="in place cannot wait for a job"):
            A.plan(ask)
    job = _ended(_begin(_cut(one, **CUT))["job_id"])
    begun = jobs.asked(job["job_id"])
    assert begun["makes"] is None and begun["app_job"]["spec"]["in_place"] is True
    with pytest.raises(P.Refused, match="makes no dataset that can be planned with"):
        links.follow(job["job_id"])
    with pytest.raises(P.Refused, match="works in place, which changes raw image files. That is never a step of other work"):
        recipes.save("mine", job["job_id"])
    assert app_jobs.of_change("undo_addition", P.PlanUndoAddition(str(one))) is None


# ── who else is at the dataset ──────────────────────────────────────────────

def _refused_everywhere(tmp_path, plan, says):
    for do in (lambda: A.start(P.StartDatasetChange(plan["plan_id"])), lambda: _begin(plan), lambda: _run(tmp_path, plan)):
        with pytest.raises(P.Refused, match=says):
            do()


def test_an_open_window_an_analysis_or_the_persons_own_job_stops_it(tmp_path):
    one, two = _pair(tmp_path)
    before, plans_made = _bytes(one), [_cut(one, **CUT), _add(one, two)]
    window = WindowRecord()
    window.holds(one, one / "out")
    try:
        for plan in plans_made:
            _refused_everywhere(tmp_path, plan, "window on this computer has .* open, so nothing was changed")
        warned = _cut(one, **CUT)
        assert warned["plan_id"] == plans_made[0]["plan_id"] and any("refused until that window is closed" in w for w in warned["warnings"])
    finally:
        window.close()
    for state, stops in (("running", True), ("pending", False)):
        _persons_job(one, state)
        if stops:
            for plan in plans_made:
                _refused_everywhere(tmp_path, plan, "person's own Job Queue is at work on this dataset now: Count cells")
        else:
            assert A.start(P.StartDatasetChange(plans_made[0]["plan_id"]))
    plan = _add(_analysed(tmp_path / "an"), _raw(tmp_path / "later", wells=("A01",), timepoints=("0h",), pixel=0.5))
    (tmp_path / "an" / "out" / ALIVE_FILENAME).write_text(str(os.getpid()))
    _refused_everywhere(tmp_path, plan, rf"is analysing .*an now \(process {os.getpid()}\)")
    assert _bytes(one) == before


def _persons_job(root, state):
    from agent.persons_files import app_folder

    path = queue_path(app_folder())
    path.parent.mkdir(parents=True, exist_ok=True)
    job = JobSpec(id="j", kind="subset", spec={"source": str(root), "destination": str(root.parent / "z")}, label="Count cells").to_json()
    path.write_text(json.dumps({"version": 1, "jobs": [{**job, "state": state}]}))


def test_a_job_that_is_writing_there_stops_the_plan(tmp_path):
    one, two = _pair(tmp_path)
    crashed = _raw(tmp_path / "crashed", **ONE)
    crash_append(crashed / "in" / "A01.zip")
    for root in (one, two, crashed):
        _job_on_record(writes=root)
    for ask in (lambda: _cut(one, **CUT), lambda: _add(one, two), lambda: _undo(crashed)):
        with pytest.raises(P.Refused, match="writes in .*, now or when its turn comes"):
            ask()


# ── what is refused by name ─────────────────────────────────────────────────

def test_archives_that_are_not_the_datasets_own_files_are_not_changed(tmp_path):
    one, two = _pair(tmp_path)
    real = tmp_path / "elsewhere.zip"
    (one / "in" / "B02.zip").rename(real)
    (one / "in" / "B02.zip").symlink_to(real)
    before = real.read_bytes()
    for ask in (lambda: _cut(one, **CUT), lambda: _add(one, two)):
        with pytest.raises(P.Refused, match="B02.zip in .*only a link to a file that is elsewhere"):
            ask()
    (one / "in" / "B02.zip").unlink()
    os.link(real, one / "in" / "B02.zip")
    with pytest.raises(P.Refused, match="B02.zip in .*second name elsewhere on this disk"):
        _add(one, two)
    _run(tmp_path, _cut(one, **CUT))        # an archive is replaced there and not written into
    assert real.read_bytes() == before


def test_a_linked_folder_is_named_for_the_server_to_judge(tmp_path):
    one, two = _pair(tmp_path)
    (one / "in").rename(tmp_path / "far")
    (one / "in").symlink_to(tmp_path / "far")
    for plan in (_cut(one, **CUT), _add(one, two)):
        assert str(tmp_path / "far") in plan["folders"]["writes"]


@pytest.mark.parametrize("ask, says", [
    (lambda one, two: _cut(one), "Say what to keep.*no edit in place that was interrupted"),
    (lambda one, two: _cut(one, wells=["A01", "B02", "C03"]), "Nothing to remove"),
    (lambda one, two: _cut(one, wells=["A01", "H12"]), "does not hold wells? H12"),
    (lambda one, two: _cut(one, destination=str(one.parent / "new"), wells=["A01"]), "in place has no destination"),
    (lambda one, two: _add(one, two, destination=str(one.parent / "new")), "in place has no destination"),
    (lambda one, two: _add(one, one), "same folder|same dataset|different"),
    (lambda one, two: _add(one, one.parent / "none"), "is not a folder"),
    (lambda one, two: _cut(_analysed(one.parent / "an"), wells=["A01"]), "only for a dataset that has not been analysed"),
    (lambda one, two: _add(one, _analysed(one.parent / "an")), "raw dataset|analysed"),
])
def test_what_cannot_be_done_in_place_says_why(tmp_path, ask, says):
    one, two = _pair(tmp_path)
    before = _bytes(one), _bytes(two)
    with pytest.raises(P.Refused, match=says):
        ask(one, two)
    assert (_bytes(one), _bytes(two)) == before


def test_an_edit_whose_record_cannot_be_read_is_left_to_the_person(tmp_path):
    root = _raw(tmp_path / "plate", **ONE)
    (root / IN_PLACE_MARKER).write_text("{")
    with pytest.raises(P.Refused, match="can't be read, so what it was keeping is not known"):
        _cut(root)


def test_an_edit_is_not_finished_over_an_unfinished_addition(tmp_path):
    root = _raw(tmp_path / "plate", **ONE)
    (root / IN_PLACE_MARKER).write_text(json.dumps({"schema": "", "separator": "_", "filter": {
        "wells": ["A01"], "timepoints": None, "fovs": None, "channels": None}}))
    assert _cut(root)["settings"]["finishes_an_interrupted_edit"]
    crash_append(root / "in" / "A01.zip")
    with pytest.raises(P.Refused, match="unfinished in-place addition.*plan_undo_addition"):
        _cut(root)


def test_an_addition_that_may_still_be_running_is_not_undone_for_an_agent(tmp_path):
    root = _raw(tmp_path / "plate", **ONE)
    crash_append(root / "in" / "A01.zip")
    run = root / "in" / zip_append.RUN_JOURNAL_NAME
    header = json.loads(run.read_text())
    from util.process_identity import process_started

    run.write_text(json.dumps({**header, "pid": os.getppid(), "started": header["started"],
                               **{k: process_started(os.getppid()) for k in header if "start" in k and k != "started"}}))
    before = _bytes(root)
    with pytest.raises(P.Refused, match="An agent cannot undo it then. The person can, on All-Well's Concatenate page"):
        _undo(root)
    run.write_text("{")
    with pytest.raises(P.Refused, match="cannot be read"):
        _undo(root)
    assert {k: v for k, v in _bytes(root).items() if "run.json" not in k} == {k: v for k, v in before.items() if "run.json" not in k}


# ── what else the person is told ────────────────────────────────────────────

def test_the_gap_is_asked_for_in_place_too(tmp_path):
    one, two = _pair(tmp_path)
    plan = _add(one, two, gap=None)
    assert plan["plan_id"] is None and "How long after dataset 1's last timepoint (24h)" in plan["needs_an_answer"][0]["question"]
    assert plan["told"] == [] == plan["deletes"]


def test_an_analysed_dataset_1_keeps_its_results_and_the_tracks_that_go_are_named(tmp_path):
    one = _analysed(tmp_path / "an")
    (one / "out" / "tracks").mkdir()
    for well in ("A01", "B02"):
        (one / "out" / "tracks" / f"{well}_record.json").write_text("{}")
    two = _raw(tmp_path / "later", wells=("A01",), timepoints=("0h",), pixel=0.5)
    plan = _add(one, two)
    assert "Dataset 1's results stay as they are. They hold nothing of the added images until those are measured." in plan["explains"]
    assert plan["deletes"] == [{"what": "cell tracks, which would no longer fit, of wells", "count": 1, "names": ["A01"]}]
    tables = {p.name: p.read_bytes() for p in (one / "out").glob("*.csv")}
    got = _run(tmp_path, plan)
    assert {p.name: p.read_bytes() for p in (one / "out").glob("*.csv")} == tables
    assert "not measured yet" in got["next"] and "Fill in what's missing" in got["next"]
    assert not (one / "out" / "tracks" / "A01_record.json").exists() and (one / "out" / "tracks" / "B02_record.json").exists()


def test_fields_emptied_wells_unread_names_and_planes_are_named(tmp_path):
    root = _raw(tmp_path / "plate", wells=("A01", "B02"), timepoints=("0h",), fields=("f0", "f1", "f2"))
    with zipfile.ZipFile(root / "in" / "D04.zip", "w") as archive:
        archive.writestr("E_GFP_D04_f2_0h.tif", b"only f2")
    plan = _cut(root, fovs=["f0", "f1"])
    assert plan["deletes"] == [{"what": "whole wells", "count": 1, "names": ["D04"]}, {"what": "fields", "count": 1, "names": ["f2"]}]
    assert any("can no longer add wells" in w for w in plan["warnings"])
    _run(tmp_path, plan)
    assert sorted(p.name for p in (root / "in").glob("*.zip")) == ["A01.zip", "B02.zip"] and len(_images(root)) == 8

    from tests.test_zstack_subset_raw import _pages
    from tests.test_zstack_subset_raw import _raw as stacks

    deep = stacks(tmp_path / "deep")
    plan = _cut(deep, z_plane_indices=[4, 1])
    gone = plan["deletes"][0]
    assert gone["what"] == "Z planes, counted from 0" and "1" not in gone["names"] and "4" not in gone["names"] and "0" in gone["names"]
    held = gone["count"] + 2
    assert f"Every Z stack that stays is cut to 2 of its {held} planes" in plan["told"] and plan["deletes_images"] == 0
    assert plan["deletes_about_bytes"] > 0
    _run(tmp_path, plan)
    assert _pages(deep, "A02")[0] == [1, 4]


def test_too_little_room_is_said(tmp_path, monkeypatch):
    import shutil

    one, two = _pair(tmp_path)
    monkeypatch.setattr(shutil, "disk_usage", lambda _p: shutil._ntuple_diskusage(10, 10, 0))
    assert any("not be enough free space" in w for w in _cut(one, **CUT)["warnings"])
    assert any("not enough free space" in w for w in _add(one, two)["warnings"])


def test_a_size_is_in_words():
    assert [size_words(n) for n in (999, 1500, 3_100_000_000, 250_000_000)] == ["999 bytes", "1.5 KB", "3.1 GB", "250 MB"]
