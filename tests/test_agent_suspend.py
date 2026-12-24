"""Suspending an agent's analysis on this computer and going on with it (``agent.jobs.suspend``, ``analyze/agent_run.py``).

The pipeline is the real one, suspended by ``PipelineRunner.suspend``, which is what Suspend on the Analyze page calls. A run
on a host is in ``tests/test_agent_run_remote.py``.
"""

from __future__ import annotations

import dataclasses
import json
import threading
import time
import zipfile
from types import SimpleNamespace

import pandas as pd
import pytest

from agent import jobs, plans, turns
from agent import protocol as P
from agent.job_process import Job, Suspended
from analyze import agent_resume as resume
from analyze import agent_run as R
from analyze.suspend import AnalyzeSuspendMixin
from services import run_journal, suspend_record
from tests import test_agent_run as T
from tests._agent_job_children import own_jobs, start  # noqa: F401 — a fixture
from tests._agent_worker import AgentProcess
from tests._standin_remote import _blobs_tif, field_plate
from tests.test_agent_jobs import _record
from util.state_dir import AGENT_SUBDIR, APP_FOLDER_ENV, gui_state_dir

own_state = T.own_state
FIELDS = 40
ONE_AT_A_TIME = {"analyze_workers": 1}


def _plate(tmp_path):
    """A01 has one field, A02 has many, B01 has one, so a suspend after A01 finds A02 part-way."""
    inp = tmp_path / "plate" / "in"
    inp.mkdir(parents=True)
    for well, fields in (("A01", 1), ("A02", FIELDS), ("B01", 1)):
        with zipfile.ZipFile(inp / f"{well}.zip", "w") as zf:
            for fov in range(1, fields + 1):
                for channel in ("NIR", "GFP"):
                    zf.writestr(f"exp_{channel}_{well}_{fov}_T01.tif", _blobs_tif(fov))
    return inp.parent


class _SuspendsOnce(Job):
    """Asked to suspend once *when* is true of the results folder."""

    def __init__(self, folder, when):
        super().__init__(folder)
        self.when, self.lines, self.stages = when, [], []

    def log(self, line):
        self.lines.append(line)

    def progress(self, **what):
        self.stages.append(what.get("stage"))

    def suspend_asked(self):
        return self.when()


def _go_on(planned: dict, job) -> dict:
    """start_run's job, with the arguments the answer gives for it and no other."""
    return R.run({"plan_id": planned["plan_id"], "approved": True, **planned["start_with"]}, job)


def test_a_suspended_run_keeps_what_it_measured_and_goes_on_from_there(tmp_path):
    plate = _plate(tmp_path)
    out, raw = plate / "out", T._hashes(plate / "in")
    job = _SuspendsOnce(tmp_path, lambda: any("Well A02 — FOV 2/" in line for line in job.lines))
    with pytest.raises(Suspended) as ended:
        T._run(plate, job, other=ONE_AT_A_TIME)
    result, next_ = ended.value.result, ended.value.what_next
    assert result["partial_wells"] == ["A02"] and "B01" not in result["wells_measured"], job.lines[-20:]
    measured = len(pd.read_csv(T._csv(plate, "A02"))["fov"].unique())
    assert 0 < measured < FIELDS
    # As a suspend on the page leaves it, so that the page offers to resume it.
    assert run_journal.read_journal(out).outcome == "suspended"
    assert "call plan_resume with" in next_ and str(plate) in next_
    assert result["wells_measured"] == ["A01"] and "Suspending: finishing the images it is measuring" in job.stages
    done = T._csv(plate, "A01").stat().st_mtime_ns
    # Without filling in, the well that was part-way is measured again from the start, and named as replaced.
    assert T._plan(plate, other=ONE_AT_A_TIME)["would_do"]["replaces_wells"] == ["A02"]
    planned = resume.plan(P.PlanResume(str(plate)))
    would = planned["would_do"]
    assert (would["keeps_wells"], would["adds_to_wells"], would["replaces_wells"]) == (["A01"], ["A02"], [])
    assert planned["resumes"]["run"] == "Suspended run"
    again = _SuspendsOnce(tmp_path, lambda: False)
    ended = _go_on(planned, again)
    assert ended["shortfall"] is None and set(ended["wells_measured"]) == {"A01", "A02", "B01"}
    assert len(pd.read_csv(T._csv(plate, "A02"))["fov"].unique()) == FIELDS
    assert sum("processed in" in line and "_A02_" in line for line in again.lines) == FIELDS - measured
    assert T._csv(plate, "A01").stat().st_mtime_ns == done
    assert T._hashes(plate / "in") == raw and not run_journal.read_journal(out).is_unfinished


def test_a_run_suspended_through_one_worker_is_resumed_through_the_next(tmp_path):
    """The real worker and its jobs, closed in between; the job that was to follow does not start."""
    plate = _plate(tmp_path)
    ask = {"path": str(plate), "settings": {**T.SETTINGS, "other": ONE_AT_A_TIME}}
    with AgentProcess(tmp_path) as worker:
        planned = worker.ask("plan_run", **ask)["result"]
        begun = worker.ask("start_run", **ask, plan_id=planned["plan_id"], approved=True)["result"]
        follow = {"dataset1": str(plate), "destination": str(tmp_path / "part"), "wells": ["A01"], "after_jobs": [begun["job_id"]]}
        follow["source"] = follow.pop("dataset1")
        after = worker.ask("start_dataset_change", plan_id=worker.ask("plan_subset", **follow)["result"]["plan_id"],
                           approved=True)["result"]
        deadline = time.monotonic() + 40
        while not list((plate / "out").glob("*_A01.csv.gz")):
            assert time.monotonic() < deadline
            time.sleep(0.05)
        said = worker.ask("suspend_job", job_id=begun["job_id"])["result"]
        assert said["jobs_that_follow_it"] == [after["job_id"]]
    with AgentProcess(tmp_path) as worker:
        ended = T._follow(worker, begun["job_id"])
        assert ended["state"] == "suspended" and "plan_resume" in ended["what_next"], ended
        waited = T._follow(worker, after["job_id"])
        assert waited["state"] == "failed" and 'did not finish: it is "suspended"' in waited["error"]
        planned = worker.ask("plan_resume", path=str(plate))["result"]
        again = {**planned["start_with"], "plan_id": planned["plan_id"]}
        assert "job_id" not in worker.ask("start_run", **again)["result"], "a resumed run was begun without a yes"
        going = worker.ask("start_run", **again, approved=True)["result"]
        ended = T._follow(worker, going["job_id"])
        assert (ended["state"], ended["result"]["wells_measured"]) == ("done", ["A01", "A02", "B01"])
        assert "has no unfinished run" in worker.ask("plan_resume", path=str(plate))["error"]["message"]


# ── when the runner is asked ────────────────────────────────────────────────

class _Runner:
    """A runner that says nothing until it was asked to suspend *times* times; a host that did not answer forgets the ask."""

    def __init__(self, times=1, **is_):
        import queue

        self.log_q, self.asked, self.times = queue.Queue(), 0, times
        self.is_running, self.last_output_dir, self.was_suspended = True, "/out", False
        self.__dict__.update(is_)
        self.log_q.put(("line", "begun"))

    def suspend(self):
        self.asked += 1
        if self.asked == self.times:
            self.log_q.put(("suspended", "wound down"))
            self.log_q.put(("finished", None))

    def stop(self):
        self.log_q.put(("finished", None))

    def wait_for_teardown(self):
        pass


def _told_to_suspend(tmp_path, stop=lambda: False):
    job = _SuspendsOnce(tmp_path, lambda: True)
    job.stop_asked = stop
    return job


@pytest.mark.parametrize("not_yet", [{"is_running": False}, {"last_output_dir": None}, {"was_suspended": True}])
def test_a_run_with_nothing_to_leave_in_order_is_not_asked(tmp_path, monkeypatch, not_yet):
    """Asked before its pipeline runs, the runner would cancel the run; asked twice, a local pipeline ends at once."""
    monkeypatch.setattr(R, "_LOOK_EVERY_S", 0.01)
    runner = _Runner(**not_yet)
    threading.Timer(0.3, lambda: runner.log_q.put(("finished", None))).start()
    assert R._follow(runner, _told_to_suspend(tmp_path)) == ([], False) and runner.asked == 0


def test_a_host_that_was_not_reached_is_asked_again_but_not_all_the_time(tmp_path, monkeypatch):
    monkeypatch.setattr(R, "_LOOK_EVERY_S", 0.01)
    monkeypatch.setattr(R, "_ASK_TO_SUSPEND_AGAIN_S", 0.4)
    runner, began = _Runner(times=2), time.monotonic()
    assert R._follow(runner, _told_to_suspend(tmp_path)) == ([], True)
    assert runner.asked == 2 and time.monotonic() - began >= 0.4


def test_a_run_that_is_stopping_is_not_suspended(tmp_path, monkeypatch):
    monkeypatch.setattr(R, "_LOOK_EVERY_S", 0.01)
    runner = _Runner(is_running=False)

    def stop():
        runner.is_running = True
        return True
    assert R._follow(runner, _told_to_suspend(tmp_path, stop)) == ([], False)
    assert runner.asked == 0


# ── which run is resumed, and with what ─────────────────────────────────────

SPEC = {"remote_name": None}


@pytest.fixture
def plate(tmp_path):
    """Two wells, neither measured."""
    return field_plate(tmp_path, ("A01", "A02"))[0].parent


def _opts(plate, **said) -> dict:
    """The options the Analyze form has for this plate and these settings."""
    planned = T._plan(plate, **said)
    return {**plans.recall(planned["plan_id"], "run")["settings"], "raw": str(plate)}


def _app(tmp_path):
    folder = tmp_path / "app"
    folder.mkdir(exist_ok=True)
    return folder


@pytest.fixture
def window(tmp_path, monkeypatch):
    """Do something as the person's window: in its state folder, which this worker's lies in."""
    import contextlib

    own, app = tmp_path / "app" / AGENT_SUBDIR, _app(tmp_path)
    own.mkdir()
    monkeypatch.setenv("ALLWELL_STATE_DIR", str(own))
    monkeypatch.setenv(APP_FOLDER_ENV, str(app))
    # conftest.py gives every test one index; here there are the two of real life.
    monkeypatch.setattr(run_journal, "index_path", lambda: gui_state_dir() / run_journal.INDEX_FILENAME)

    @contextlib.contextmanager
    def as_the_window():
        with monkeypatch.context() as m:
            m.setenv("ALLWELL_STATE_DIR", str(app))
            m.delenv(APP_FOLDER_ENV)
            yield
    return as_the_window


def _ran(plate, opts, outcome="suspended", **how):
    """A run of *opts* that got nowhere, on record as the app writes it."""
    out = plate / "out"
    token = run_journal.open_run(out, spec={**SPEC, "opts": opts}, mode="local", input_dir=plate / "in", **how)
    if outcome:
        run_journal.close_run(out, outcome=outcome, run_token=token)
    return out


@pytest.mark.parametrize("outcome, kicker", [("suspended", "Suspended run"), ("stopped", "Stopped run"), ("error", "Failed run")])
def test_a_run_the_person_began_is_resumed_with_its_own_settings(plate, window, outcome, kicker):
    opts = _opts(plate, wells=["A02"], cytoplasm_channel=None)
    with window():
        _ran(plate, opts, outcome)
    planned = resume.plan(P.PlanResume(str(plate)))
    assert planned["resumes"]["run"] == kicker and planned["would_do"]["runs_wells"] == ["A02"]
    assert planned["start_with"]["settings"]["wells"] == ["A02"]
    request = P.read_params(P.StartRun, {"plan_id": planned["plan_id"], **planned["start_with"]})
    assert R.start(request)["plan_id"] == planned["plan_id"], "what start_run is given is not what was planned"


def test_settings_that_cannot_be_taken_over_are_named_and_never_dropped(plate, window):
    opts = {**_opts(plate), "background": "none"}
    with window():
        _ran(plate, opts)
    with pytest.raises(P.Refused, match="cannot be taken over by themselves: background 'none' .*Either the person resumes it"):
        resume.plan(P.PlanResume(str(plate)))


def test_an_agents_own_run_is_resumed_as_it_was_asked_for(plate, tmp_path):
    """Its settings by name, which the options alone would not give back."""
    said = {"analyze_background": "none"}
    opts = _opts(plate, other=said)
    job = _record(tmp_path, "run-1", created=time.time())
    begun = {**jobs.asked("run-1"), "kind": "run", "writes": str(plate / "out"), "instructions": dataclasses.asdict(
        T._request(plate, "gone", replace=True, other={**said, "analyze_existing_output": "incremental"}))}
    (job / "job.json").write_text(json.dumps(begun))
    (job / "result.json").write_text(json.dumps({"state": "suspended"}))
    _ran(plate, opts)
    planned = resume.plan(P.PlanResume(str(plate)))
    assert planned["start_with"]["settings"]["other"] == said and "replace" not in planned["start_with"]
    # One the person began since is theirs, and is not taken for it, here and on another host.
    (job / "job.json").write_text(json.dumps({**begun, "instructions": {**begun["instructions"], "run_on": "a host since removed"}}))
    with pytest.raises(P.Refused, match="background 'none'"):
        resume.plan(P.PlanResume(str(plate)))
    (job / "job.json").write_text(json.dumps(begun))
    _ran(plate, {**opts, "background": "rolling"})
    with pytest.raises(P.Refused, match="background 'rolling'"):
        resume.plan(P.PlanResume(str(plate)))


@pytest.mark.parametrize("record, says", [
    (lambda plate, opts: None, "has no unfinished run"), (lambda plate, opts: _ran(plate, opts, "ok"), "has no unfinished run"),
    (lambda plate, opts: _ran(plate, opts, queued=True), "person's own Job Queue"),
    (lambda plate, opts: run_journal.dismiss(_ran(plate, opts)), "discarded the offer"),
    (lambda plate, opts: _ran(plate, opts, None), "still going on")])
def test_what_the_page_would_not_offer_is_refused(plate, window, record, says):
    opts = _opts(plate)
    with window():
        record(plate, opts)
    with pytest.raises(P.Refused, match=says):
        resume.plan(P.PlanResume(str(plate)))


def test_a_run_whose_app_is_gone_is_offered(plate, window, monkeypatch):
    opts = _opts(plate)
    with window():
        _ran(plate, opts, None)
    monkeypatch.setattr(run_journal, "still_running", lambda pid, started: False)
    assert resume.plan(P.PlanResume(str(plate)))["resumes"]["run"] == "Interrupted run"


def test_a_job_that_waits_to_write_there_is_named(plate, tmp_path, monkeypatch):
    _ran(plate, _opts(plate))
    job = _record(tmp_path, "run-1")
    (job / "job.json").write_text(json.dumps({**jobs.asked("run-1"), "writes": str(plate / "out")}))
    monkeypatch.setattr(jobs, "_is_there", lambda _f: True)
    with pytest.raises(P.Refused, match="Job run-1 is at work"):
        resume.plan(P.PlanResume(str(plate)))


@pytest.mark.parametrize("spec, fills_in", [
    ({"opts": {}}, True), ({"opts": {"track": "lap"}}, False), ({"opts": {"force": True}}, False),
    ({"opts": {"nanowell_format": "50um"}}, True), ({"opts": {"nanowell_format": "50um"}, "remote_name": "hpc"}, False),
    ({"opts": {}, "remote_name": "hpc"}, True)])
def test_a_well_is_filled_in_only_where_resume_does(spec, fills_in):
    assert resume._fills_in(spec) == fills_in


def test_a_run_goes_on_with_the_newest_of_the_two_records(plate, window):
    """The agent finished what the person had suspended, and the person's own record still says suspended."""
    opts = _opts(plate)
    with window():
        out = _ran(plate, opts)
        assert run_journal.unfinished_runs()
    _ran(plate, opts, "ok")
    assert run_journal.unfinished_runs() == []
    with window():
        assert run_journal.unfinished_runs() == []
        _ran(plate, opts)
    assert [e["output_dir"] for e in run_journal.unfinished_runs()] == [str(out)]


def test_the_page_offers_what_an_agent_left_and_not_what_it_went_on_with(plate, window):
    opts, out = _opts(plate), str(plate / "out")
    offered = AnalyzeSuspendMixin
    _ran(plate, opts)
    with window():
        assert [o.kicker for o in offered._journal_offers(only_dir=out)] == ["Suspended run"]
        run_journal.dismiss(out)
        assert offered._journal_offers(only_dir=out) == [] and run_journal.unfinished_runs()
        suspend_record.save(suspend_record.SuspendedRun(spec={"opts": opts}, input_dir=str(plate), output_dir=out,
                                                        suspended_at=time.time()))
        assert len(offered._suspended_offers(only_dir=out)) == 1
    _ran(plate, opts, "ok")
    with window():
        assert offered._suspended_offers(only_dir=out) == [] and run_journal.unfinished_runs() == []


# ── the job ─────────────────────────────────────────────────────────────────

def test_a_job_that_suspends_says_so_and_how_to_go_on(tmp_path, own_jobs, monkeypatch):
    begun = start("suspends", tmp_path / "out")
    monkeypatch.setattr(jobs, "CAN_BE_SUSPENDED", "suspends")
    got = jobs.suspend(begun["job_id"])
    assert (got["state"], got["result"], got["error"], got["what_next"]) == (
        "suspended", {"wells": 1}, "In order.", "Go on like this.")
    assert got["job_id"] not in [q.id for q in turns._live()]
    with pytest.raises(P.Refused, match='not running any more: it is "suspended"'):
        jobs.suspend(begun["job_id"])


def test_only_an_analysis_that_has_begun_can_be_suspended(tmp_path, monkeypatch):
    folder = _record(tmp_path, "conversion-1")
    monkeypatch.setattr(jobs, "_is_there", lambda _f: True)
    (folder / "began.json").write_text("{}")
    with pytest.raises(P.Refused, match="only an analysis run can"):
        jobs.suspend("conversion-1")
    (folder / "job.json").write_text(json.dumps({**jobs.asked("conversion-1"), "kind": "run"}))
    (folder / "began.json").unlink()
    with pytest.raises(P.Refused, match="has not begun.*stop_job takes it out of the queue"):
        jobs.suspend("conversion-1")
    (folder / "stop").touch()
    (folder / "process.json").write_text("{}")
    with pytest.raises(P.Refused, match="already stopping"):
        jobs.suspend("conversion-1")
    (folder / "stop").unlink()
    (folder / "began.json").write_text("{}")
    with monkeypatch.context() as windows:
        windows.setattr(jobs, "os", SimpleNamespace(name="nt"))
        with pytest.raises(P.Refused, match="On Windows a run on this computer cannot be wound down"):
            jobs.suspend("conversion-1")
    assert not (folder / "suspend").exists()
