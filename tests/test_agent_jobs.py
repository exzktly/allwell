"""Jobs that outlive the worker which began them (``agent/jobs.py``, ``agent/job_process.py``).

Every job here is a real process running the real loop, with one of the small kinds below in place of a conversion. The
kinds are named to it through a stand-in for the module's ``KINDS``, so nothing here knows about CZI either.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time

import pytest

from agent import jobs
from agent.protocol import Refused
from tests._agent_processes import alive, gone
from tests._repo_scan import REPO_ROOT
from util.process_identity import process_started, still_running

CHILD = """
import sys, time, subprocess
from pathlib import Path
from agent import job_process as J
from agent.protocol import Refused
def quick(i, job):
    print("printed", flush=True); job.log("logged\\n"); job.progress(done=1, total=3, unit="wells"); job.progress(done=3)
    return {"double": i["n"] * 2}
def polite(i, job):
    job.progress(done=1, total=9)
    while not job.stop_asked(): time.sleep(.02)
    raise J.Stopped
def deaf(i, job):
    child = subprocess.Popen(["sleep", "60"]); print("child", child.pid, flush=True); time.sleep(60)
def refuses(i, job): raise Refused("No room left.")
def breaks(i, job): raise KeyError("gfp")
def short(i, job): raise J.Short("2 of 3 wells.", {"wells": 2})
def failed(i, job): raise J.Failed("The disk is full.", {"wells": 1})
J.main(Path(sys.argv[1]), {k: globals()[k] for k in ("quick", "polite", "deaf", "refuses", "breaks", "short", "failed")})
"""


@pytest.fixture(autouse=True)
def own_jobs(tmp_path, monkeypatch):
    """State in this test's folder, short waits, and no process left behind."""
    monkeypatch.setenv("ALLWELL_STATE_DIR", str(tmp_path / "state"))
    monkeypatch.setattr(jobs, "STOP_WAIT_S", 1.0)
    launched = []

    def launch(folder):
        with open(folder / "log.txt", "ab") as log:
            p = subprocess.Popen([sys.executable, "-c", CHILD, str(folder)], cwd=REPO_ROOT, stdout=log, stderr=log,
                                 stdin=subprocess.DEVNULL, start_new_session=True)
        launched.append(p)
        jobs._started.append(p)
        return p

    monkeypatch.setattr(jobs, "_launch", launch)
    yield launched
    for p in launched:
        if p.poll() is None:
            os.killpg(p.pid, 9)
        p.wait()
    jobs._started.clear()


def _start(kind, writes, **instructions):
    return jobs.start(kind, instructions, title=f"A {kind} one", writes=writes, if_it_stops="Start it again.")


def _until_ended(job_id, limit_s=30):
    deadline = time.monotonic() + limit_s
    while jobs.state(job_id) in jobs.LIVE:
        assert time.monotonic() < deadline, jobs.status(job_id)
        time.sleep(0.02)
    return jobs.status(job_id)


def _record(tmp_path, job_id="conversion-1", created=None, **files):
    """A job as another worker left it."""
    folder = jobs.jobs_dir() / job_id
    folder.mkdir(parents=True)
    job = {"kind": "conversion", "title": "t", "writes": str(tmp_path / job_id), "if_it_stops": "Again.",
           "created": time.time() if created is None else created, "started_at": "then",
           "instructions": {"source": "x", "colour": "red"}}
    for name, value in {"job": job, **files}.items():
        (folder / f"{name}.json").write_text(json.dumps(value))
    return folder


def test_a_finished_job_answers_with_its_result_log_and_last_progress(tmp_path):
    begun = _start("quick", tmp_path / "out", n=21)
    assert begun["state"] in (jobs.RUNNING, jobs.DONE) and begun["job_id"].startswith("quick-")
    got = _until_ended(begun["job_id"])
    assert (got["state"], got["result"], got["error"]) == ("done", {"double": 42}, None)
    # The second progress came within the half second that is held back, and was the last there was.
    assert {k: got["progress"][k] for k in ("done", "total", "unit")} == {"done": 3, "total": 3, "unit": "wells"}
    assert got["log"] == ["printed", "logged"] and got["folder"] == str(tmp_path / "out") and got["ended_at"]
    assert "what_next" not in got


def test_every_job_is_listed_newest_first_for_one_who_has_lost_its_id(tmp_path):
    assert jobs.listing() == {"jobs": []}
    _record(tmp_path, "run-old", created=5.0, result={"state": "partial", "ended_at": "later"})
    _record(tmp_path, "conversion-new", created=9.0)
    assert jobs.listing() == {"jobs": [
        {"job_id": "conversion-new", "kind": "conversion", "title": "t", "state": "died",
         "folder": str(tmp_path / "conversion-new"), "started_at": "then", "ended_at": None},
        {"job_id": "run-old", "kind": "conversion", "title": "t", "state": "partial", "folder": str(tmp_path / "run-old"),
         "started_at": "then", "ended_at": "later"}]}


@pytest.mark.parametrize("then", ["log", "stop_asked", "progress"])
def test_what_was_held_back_is_written_by_the_next_thing_the_job_does(tmp_path, monkeypatch, then):
    """A stage that began just after another was written stood unsaid for as long as nothing else changed."""
    from agent import job_process

    monkeypatch.setattr(job_process, "_EVERY_S", 0.2)
    job = job_process.Job(tmp_path)

    def stage():
        return jobs.read(tmp_path / "progress.json")["stage"]

    job.progress(stage="Waiting")
    job.progress(stage="Running")
    job.log("a line at once")
    assert stage() == "Waiting", "held back, since it may be one of thousands"
    time.sleep(0.25)
    {"log": lambda: job.log("later"), "stop_asked": job.stop_asked, "progress": lambda: job.progress(done=1)}[then]()
    assert stage() == "Running"
    written = jobs.read(tmp_path / "progress.json")
    time.sleep(1.1)
    job.log("nothing new")
    assert jobs.read(tmp_path / "progress.json") == written, "written without a change"


@pytest.mark.parametrize("kind, error", [("refuses", "No room left."), ("breaks", "KeyError: 'gfp'")])
def test_a_job_that_fails_says_why_and_what_to_do(tmp_path, kind, error):
    got = _until_ended(_start(kind, tmp_path / "out")["job_id"])
    assert (got["state"], got["error"], got["result"], got["what_next"]) == ("failed", error, None, "Start it again.")
    assert any("Traceback" in line for line in got["log"]) is (kind == "breaks")


@pytest.mark.parametrize("kind, state, error, wells", [
    ("short", "partial", "2 of 3 wells.", 2), ("failed", "failed", "The disk is full.", 1)])
def test_work_that_is_not_all_there_says_what_is(tmp_path, kind, state, error, wells):
    got = _until_ended(_start(kind, tmp_path / "out")["job_id"])
    assert (got["state"], got["error"], got["result"]) == (state, error, {"wells": wells})
    assert got["what_next"] == "Start it again." and not any("Traceback" in line for line in got["log"])


def test_a_job_may_write_where_the_job_it_waits_for_writes(tmp_path):
    first = _start("polite", tmp_path / "plate")["job_id"]
    with pytest.raises(Refused, match="already writing to that folder"):
        _start("quick", tmp_path / "plate" / "out", n=1)
    second = jobs.start("quick", {"n": 1}, title="t", writes=tmp_path / "plate" / "out", if_it_stops=".", after=first,
                        makes={"wells": {"A01": 2}})
    assert _until_ended(second["job_id"])["state"] == "done"
    assert jobs.asked(second["job_id"])["makes"] == {"wells": {"A01": 2}} and jobs.asked(first)["makes"] is None


def test_waiting_for_a_job_ends_with_it_or_with_a_stop(tmp_path, monkeypatch):
    monkeypatch.setattr(jobs, "_WAIT_S", 0.02)
    first = _start("polite", tmp_path / "out")["job_id"]
    looks = iter([False, False, True])
    assert jobs.wait_for(first, lambda: next(looks)) == jobs.RUNNING and next(looks, "all read") == "all read"
    (jobs.jobs_dir() / first / "stop").touch()
    assert jobs.wait_for(first, lambda: False) == jobs.STOPPED


def test_a_job_that_is_asked_to_stop_stops(tmp_path):
    job_id = _start("polite", tmp_path / "out")["job_id"]
    assert jobs.status(job_id)["state"] == "running"
    got = jobs.stop(job_id)
    assert (got["state"], got["error"], got["what_next"]) == ("stopped", None, "Start it again.")
    assert jobs.stop(job_id, force=True) == got, "stopping it again changes nothing"


def test_a_job_that_does_not_stop_is_killed_only_when_forced(tmp_path):
    job_id = _start("deaf", tmp_path / "out")["job_id"]
    folder = jobs.jobs_dir() / job_id
    while not jobs.status(job_id)["log"]:
        time.sleep(0.02)
    pid, child = json.loads((folder / "process.json").read_text())["pid"], int(jobs.status(job_id)["log"][0].split()[1])
    assert jobs.stop(job_id)["state"] == "stopping"
    assert alive(pid) and alive(child)
    got = jobs.stop(job_id, force=True)
    assert got["state"] == "stopped" and "its process was ended" in got["error"]
    assert gone(pid) and gone(child), "what the job had started outlived it"


def test_a_job_killed_from_outside_has_died(tmp_path):
    job_id = _start("deaf", tmp_path / "out")["job_id"]
    os.killpg(json.loads((jobs.jobs_dir() / job_id / "process.json").read_text())["pid"], 9)
    got = _until_ended(job_id)
    assert got["state"] == "died" and "left no result" in got["error"] and got["what_next"] == "Start it again."


def test_a_reused_pid_is_not_the_job(tmp_path, own_jobs):
    """The number belongs to a running program, and not to the one that was recorded: it is not the job, nor stopped."""
    bystander = subprocess.Popen(["sleep", "60"], start_new_session=True)
    own_jobs.append(bystander)
    folder = _record(tmp_path, process={"pid": bystander.pid, "started": "linux:1"})
    assert jobs.status("conversion-1")["state"] == "died"
    jobs._kill(folder)
    jobs.stop("conversion-1", force=True)
    assert bystander.poll() is None
    (folder / "process.json").write_text(
        json.dumps({"pid": bystander.pid, "started": process_started(bystander.pid)}))
    assert jobs.status("conversion-1")["state"] == "running"


def test_an_ended_process_nobody_collected_is_not_running():
    ended = subprocess.Popen(["sleep", "60"])
    started = process_started(ended.pid)
    assert still_running(ended.pid, started) and not still_running(ended.pid, None)
    ended.kill()
    deadline = time.monotonic() + 5
    while alive(ended.pid) and time.monotonic() < deadline:
        time.sleep(0.01)
    assert process_started(ended.pid) == started, "still listed, which is the case under test"
    assert not still_running(ended.pid, started)
    ended.wait()


def test_a_job_that_never_wrote_who_it_is_is_given_a_while(tmp_path):
    _record(tmp_path, "young")
    _record(tmp_path, "old", created=time.time() - jobs.START_LIMIT_S - 1)
    assert (jobs.status("young")["state"], jobs.status("old")["state"]) == ("starting", "died")


def test_a_result_written_just_before_the_process_went_is_seen(tmp_path, monkeypatch):
    folder = _record(tmp_path, process={"pid": 1, "started": "x"})

    def ends_now(_folder):
        (folder / "result.json").write_text(json.dumps({"state": "done", "result": {}, "ended_at": "now"}))
        return False

    monkeypatch.setattr(jobs, "_is_there", ends_now)
    assert jobs.state("conversion-1") == "done"


@pytest.mark.parametrize("given", ["nope", "../state", "", "."])
def test_only_a_job_there_is_can_be_named(tmp_path, given):
    _record(tmp_path, "a", created=5)
    _record(tmp_path, "b", created=9)
    for ask in (jobs.status, jobs.stop):
        with pytest.raises(Refused, match="There is no job") as said:
            ask(given)
        assert said.value.available == ["b", "a"]


def test_one_job_at_a_time_writes_in_a_folder(tmp_path):
    first = _start("polite", tmp_path / "plates" / "one")["job_id"]
    for near in ("plates/one", "plates", "plates/one/in"):
        with pytest.raises(Refused, match=f"Job {first} is already writing"):
            _start("quick", tmp_path / near, n=1)
    assert [p.name for p in jobs.jobs_dir().iterdir()] == [first], "a refused job leaves no record"
    _start("quick", tmp_path / "plates" / "one-more", n=1)
    jobs.stop(first)
    _start("quick", tmp_path / "plates" / "one", n=1)


def test_a_record_taken_back_while_it_is_looked_at_is_nobodys_job(tmp_path, monkeypatch):
    """Of two workers starting on one folder at once, each can list the other's record as the other removes it."""
    monkeypatch.setattr(jobs, "_all", lambda: ["taken-back"])
    assert jobs._writing_near(tmp_path / "out", besides="mine") is None


def test_the_oldest_ended_jobs_are_forgotten_and_a_running_one_is_not(tmp_path, monkeypatch, own_jobs):
    monkeypatch.setattr(jobs, "KEEP", 2)
    me = {"pid": os.getpid(), "started": process_started(os.getpid())}
    _record(tmp_path, "oldest-running", created=1, process=me)
    for age in (2, 3, 4, 5):
        _record(tmp_path, f"ended-{age}", created=age, result={"state": "done"})
    new = _start("quick", tmp_path / "elsewhere", n=1)["job_id"]
    assert {p.name for p in jobs.jobs_dir().iterdir()} == {"oldest-running", "ended-4", "ended-5", new}


def test_a_long_log_is_answered_with_its_end(tmp_path):
    folder = _record(tmp_path, result={"state": "done"})
    (folder / "log.txt").write_text("\n\n".join(f"line {n} " + "x" * 600 for n in range(400)))
    log = jobs.status("conversion-1")["log"]
    assert len(log) == jobs.LOG_LINES and log[-1].startswith("line 399 ") and len(log[-1]) == 500


def test_the_real_launch_leaves_the_workers_group_and_pipes(tmp_path, monkeypatch):
    """The process itself, through ``-m agent.job_process``, given instructions the conversion refuses."""
    monkeypatch.undo()
    monkeypatch.setenv("ALLWELL_STATE_DIR", str(tmp_path / "state"))
    folder = _record(tmp_path)
    process = jobs._launch(folder)
    assert os.getpgid(process.pid) == process.pid != os.getpgid(0)
    process.wait(30)
    got = jobs.status("conversion-1")
    assert got["state"] == "failed" and "colour" in got["error"]


def test_the_real_launch_knows_a_stop_for_one(tmp_path, monkeypatch):
    """Run with ``-m`` the module is ``__main__``, and a kind of job raises the ``Stopped`` of ``agent.job_process``."""
    from util.process_identity import process_started

    monkeypatch.undo()
    monkeypatch.setenv("ALLWELL_STATE_DIR", str(tmp_path / "state"))
    awaited = subprocess.Popen(["sleep", "60"])
    try:
        _record(tmp_path, process={"pid": awaited.pid, "started": process_started(awaited.pid)})
        folder = _record(tmp_path, "run-1")
        begun = json.loads((folder / "job.json").read_text())
        begun |= {"kind": "run", "instructions": {"plan_id": "x", "after_job": "conversion-1", "approved": True,
                                                  "path": None, "settings": {}, "run_on": None, "replace": False}}
        (folder / "job.json").write_text(json.dumps(begun))
        process = jobs._launch(folder)
        deadline = time.monotonic() + 40
        while not (folder / "progress.json").exists():
            assert time.monotonic() < deadline and process.poll() is None
            time.sleep(0.05)
        (folder / "stop").touch()
        process.wait(30)
        got = jobs.status("run-1")
        assert (got["state"], got["error"]) == ("stopped", "It was stopped before the analysis began."), got
    finally:
        awaited.kill()
        awaited.wait()
