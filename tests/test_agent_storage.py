"""What All-Well keeps on a host, listed and deleted for an AI agent (``analyze/agent_storage.py``).

The scripts of ``services.remote_storage`` run for real in a folder of this computer. What they protect on the host by themselves
is in ``tests/test_remote_storage*.py``.
"""

from __future__ import annotations

import json
import os
import shutil
import socket
import time

import pytest

from agent import jobs
from agent import protocol as P
from agent.job_process import Failed, Job, Short, Stopped
from analyze import agent_storage as S
from services import remote_storage as rs
from services import run_journal
from services.job_queue import JobQueue, JobSpec, JobState, save_queue
from services.remote_config import RemoteHost, write_remote
from tests._agent_worker import AgentProcess
from tests.test_remote_storage import _key, _LocalCache, _old_dataset, _old_run, _run_name
from util.process_identity import process_started

pytestmark = pytest.mark.skipif(shutil.which("bash") is None, reason="needs bash")

RUN, OTHER, DATASET = f"runs/{_run_name(1)}", f"runs/{_run_name(2)}", f"datasets/{_key(1)}"


@pytest.fixture(autouse=True)
def own_state(tmp_path, monkeypatch, offline_transport):
    monkeypatch.setenv("ALLWELL_STATE_DIR", str(tmp_path / "state"))
    monkeypatch.setenv("ALLWELL_APP_STATE_DIR", str(tmp_path / "app"))
    monkeypatch.setenv("ALLWELL_REMOTES", str(tmp_path / "remotes.toml"))
    monkeypatch.setattr(S, "_check_sign_in", lambda host: None)


@pytest.fixture
def plate(tmp_path):
    (tmp_path / "plate" / "in" / "A01").mkdir(parents=True)
    return tmp_path / "plate"


@pytest.fixture
def host(tmp_path, monkeypatch, plate):
    """A host with two runs and a dataset, all of *plate*."""
    staging = tmp_path / "staging"
    write_remote(RemoteHost(name="gpu", ssh_alias="gpu.example.org", remote_project_dir="~/p", remote_staging_dir=str(staging),
                            compute_launcher="srun --account=lab-secret", ssh_key_path="/k/id_private"))
    cache = _LocalCache(staging)
    monkeypatch.setattr(S, "DatasetCache", lambda host: cache)
    label = {"project": "plate", "input_dir": str(plate / "in"), "output_dir": str(plate / "out"), "client": socket.gethostname()}
    for which in (RUN, OTHER):
        folder = _old_run(staging, which[5:])
        _label(folder / rs.RUN_LABEL, {**label, "run_id": which[5:]})
        _back(folder)
    _old_dataset(staging, DATASET[9:])
    (staging / "datasets" / rs.DATASET_LABEL_DIR).mkdir()
    _label(staging / "datasets" / rs.DATASET_LABEL_DIR / f"{DATASET[9:]}.json", {**label, "cache_key": DATASET[9:]})
    return staging


def _label(path, label):
    path.write_text(json.dumps(label))


def _back(folder, days=40):
    then = time.time() - days * 86400
    os.utime(folder, (then, then))


def _show() -> dict[str, dict]:
    return {f["folder"]: f for f in S.show(P.HostStorage("gpu"))["folders"]}


class _Told(Job):
    def __init__(self, folder, stop=False):
        super().__init__(folder)
        self.stop = stop

    def progress(self, **now):
        pass

    def stop_asked(self):
        return self.stop


def _delete(tmp_path, folders, *, approve=None, stop=False) -> dict:
    plan = approve or S.delete(P.DeleteStorage("gpu", folders))
    return S.run({"run_on": "gpu", "folders": folders, "plan_id": plan["plan_id"]}, _Told(tmp_path, stop))


def test_the_list_is_the_windows_and_says_what_can_go(host, plate):
    (host / "runs" / "my own things").mkdir()
    (host / "runs" / "notes").mkdir()
    (host / RUN / rs.RUN_FETCHED).write_text("")
    _back(host / RUN)
    answer = S.show(P.HostStorage("gpu"))
    found = {f["folder"]: f for f in answer["folders"]}
    assert set(found) == {RUN, OTHER, DATASET, "runs/notes"} and answer["folders_in_all"] == 4
    assert (found[RUN]["project"], found[RUN]["local_output"], found[RUN]["results_downloaded"]) == ("plate", str(plate / "out"), True)
    assert found[OTHER]["results_downloaded"] is False and found[DATASET]["results_downloaded"] is None
    assert found[RUN]["can_be_deleted"] and found[RUN]["why_not"] is None and found[RUN]["bytes"] >= 1000
    assert (found["runs/notes"]["can_be_deleted"], found["runs/notes"]["why_not"]) == (False, "All-Well did not make it")
    said = json.dumps(answer)
    assert "lab-secret" not in said and "id_private" not in said


def test_a_long_list_says_how_many_it_left_out(host, monkeypatch):
    monkeypatch.setattr(S, "MOST_LISTED", 1)
    answer = S.show(P.HostStorage("gpu"))
    assert (len(answer["folders"]), answer["smaller_ones_not_listed"], answer["folders_in_all"]) == (1, 2, 3)
    assert answer["folders"][0]["kind"] == "run", "the largest first"


def test_only_what_was_chosen_and_approved_is_deleted(host, tmp_path, monkeypatch):
    begun = {}
    monkeypatch.setattr(jobs, "start", lambda kind, what, **how: begun.update(how, kind=kind, what=what) or {"job_id": "x"})
    plan = S.delete(P.DeleteStorage("gpu", [RUN, DATASET]))
    assert begun == {} and (host / RUN).is_dir()
    assert [f["folder"] for f in plan["folders"]] == [RUN, DATASET] and all(f["size"] != "?" for f in plan["folders"])
    assert any("never confirmed as downloaded" in line for line in plan["loses"])
    with pytest.raises(P.Refused, match="not what the person approved"):
        S.delete(P.DeleteStorage("gpu", [RUN, DATASET], plan_id="another", approved=True))
    assert begun == {}
    S.delete(P.DeleteStorage("gpu", [RUN, DATASET], plan_id=plan["plan_id"], approved=True))
    assert (begun["kind"], begun["lane"], begun["writes"]) == (S.KIND, "watch", None) and (host / RUN).is_dir()
    got = S.run(begun["what"], _Told(tmp_path))
    assert got["deleted"] == [RUN, DATASET] and got["left"] == [] and "2 folder(s) deleted" in got["said"]
    assert not (host / RUN).exists() and not (host / DATASET).exists() and (host / OTHER).is_dir()


def test_a_folder_that_changed_since_the_approval_is_left(host, tmp_path):
    plan = S.delete(P.DeleteStorage("gpu", [RUN]))
    (host / RUN / "out" / "A2_out.zip").write_bytes(b"y" * 5000)
    for path in (host / RUN / "out" / "A2_out.zip", host / RUN / "out", host / RUN):
        _back(path)
    with pytest.raises(P.Refused, match="changed since the person approved"):
        _delete(tmp_path, [RUN], approve=plan)
    assert (host / RUN).is_dir()


def test_one_that_was_stopped_first_deletes_nothing(host, tmp_path):
    with pytest.raises(Stopped, match="before anything was deleted"):
        _delete(tmp_path, [RUN], stop=True)
    assert (host / RUN).is_dir()


@pytest.mark.parametrize("folders, says", [
    ([], "between 1 and 12"), ([RUN] * 13, "between 1 and 12"), (["runs/run-gone"], "has no runs/run-gone"),
    (["../elsewhere"], "has no ../elsewhere"), ([RUN[5:]], "has no run-")])
def test_a_folder_the_host_does_not_list_is_refused(host, folders, says):
    with pytest.raises(P.Refused, match=says):
        S.delete(P.DeleteStorage("gpu", folders))


def test_one_folder_that_must_stay_keeps_them_all(host):
    (host / OTHER / "out" / "new").write_text("just now")
    assert "in use" in _show()[OTHER]["why_not"]
    with pytest.raises(P.Refused, match=f"Nothing was deleted.*{OTHER}, because it is in use"):
        S.delete(P.DeleteStorage("gpu", [RUN, OTHER]))


def test_anothers_and_an_unchecked_folder_are_left():
    item = rs.StorageItem(kind="run", name=_run_name(1), modified=1, last_used=1, active=False)
    assert S._why_not(item, []) is None
    assert "another user" in S._why_not(rs.StorageItem(kind="run", name=_run_name(1), modified=1, last_used=1, active=False, mine=False), [])
    assert "in use" in S._why_not(rs.StorageItem(kind="run", name=_run_name(1), modified=1, last_used=1), []), "nobody looked"


# ── what a run still wants ──────────────────────────────────────────────────

def _journal(plate, outcome, *, alias="gpu.example.org"):
    out = plate / "out"
    run_journal.open_run(out, input_dir=str(plate / "in"), mode="remote", spec={})
    run_journal.record_remote(out, run_id="run-elsewhere", cache_key=DATASET[9:], host_alias=alias, remote_input_dir="i",
                              remote_output_dir="o")
    if outcome:
        run_journal.close_run(out, outcome=outcome)


@pytest.mark.parametrize("outcome, alias, kept", [
    ("suspended", "gpu.example.org", True), (None, "gpu.example.org", True), ("suspended", "other.example.org", False),
    ("stopped", "gpu.example.org", False), ("ok", "gpu.example.org", False)])
def test_what_a_suspended_run_goes_on_with_stays(host, plate, outcome, alias, kept):
    _journal(plate, outcome, alias=alias)
    found = _show()
    assert {f: not found[f]["can_be_deleted"] for f in (RUN, OTHER, DATASET)} == dict.fromkeys((RUN, OTHER, DATASET), kept)
    if kept:
        with pytest.raises(P.Refused, match="would use it"):
            S.delete(P.DeleteStorage("gpu", [DATASET]))


def test_a_suspended_run_the_person_discarded_keeps_nothing(host, plate):
    _journal(plate, "suspended")
    run_journal.dismiss(plate / "out")
    assert _show()[DATASET]["can_be_deleted"]


def test_a_dataset_is_known_by_its_name_when_its_label_is_of_another_plate(host, plate):
    _label(host / "datasets" / rs.DATASET_LABEL_DIR / f"{DATASET[9:]}.json", {"input_dir": "/a/copy/in", "cache_key": DATASET[9:]})
    assert _show()[DATASET]["can_be_deleted"]
    _journal(plate, "suspended")
    assert not _show()[DATASET]["can_be_deleted"]


def test_a_run_the_window_is_at_work_on_counts_too(host, plate, tmp_path, monkeypatch):
    """The page does not offer it for resuming, so the list of unfinished runs has it not."""
    index = tmp_path / "app" / run_journal.INDEX_FILENAME
    index.parent.mkdir()
    index.write_text(json.dumps([{"output_dir": str(plate / "out"), "input_dir": str(plate / "in"), "opened_at": time.time(),
                                  "closed_at": None, "outcome": None, "by": {"pid": os.getpid(), "started": process_started(os.getpid())}}]))
    assert run_journal.unfinished_runs() == []
    assert not _show()[RUN]["can_be_deleted"]


@pytest.mark.parametrize("state, kept", [(JobState.PENDING, True), (JobState.SUSPENDED, True), (JobState.BLOCKED, True),
                                         (JobState.SUCCEEDED, False), (JobState.CANCELLED, False)])
def test_what_the_persons_queue_still_wants_stays(host, plate, tmp_path, state, kept):
    save_queue(JobQueue([JobSpec(id="1", kind="analyze", label="Tonight", state=state, spec={"opts": {"raw": str(plate)}})]), tmp_path / "app")
    found = _show()
    assert (found[DATASET]["can_be_deleted"], found[RUN]["can_be_deleted"]) == (not kept, not kept)
    if kept:
        assert "Tonight" in found[DATASET]["why_not"]


def test_a_queue_that_cannot_be_read_is_no_empty_queue(host, tmp_path):
    (tmp_path / "app").mkdir()
    (tmp_path / "app" / "job_queue.json").write_text("{not json")
    with pytest.raises(P.Refused, match="Job Queue could not be read"):
        S.delete(P.DeleteStorage("gpu", [RUN]))


@pytest.mark.parametrize("state, kept", [(jobs.WAITING, True), (jobs.STOPPED, False)])
def test_what_an_agents_job_wants_stays(host, plate, monkeypatch, state, kept):
    monkeypatch.setattr(jobs, "every", lambda: ["run-1"])
    monkeypatch.setattr(jobs, "state", lambda job_id: state)
    monkeypatch.setattr(jobs, "asked", lambda job_id: {"kind": "run", "title": "Analyse", "reads": [str(plate)], "writes": str(plate / "out")})
    found = _show()
    assert (found[DATASET]["can_be_deleted"], found[RUN]["can_be_deleted"]) == (not kept, not kept)


# ── what the host answers ───────────────────────────────────────────────────

@pytest.mark.parametrize("first, second, ends", [("gone", "busy: a heartbeat", Short), ("busy: a heartbeat", "fail", Failed)])
def test_what_the_host_kept_is_named(host, tmp_path, monkeypatch, first, second, ends):
    """It decides at that moment: a run may have come to use a folder since the last look."""
    monkeypatch.setattr(rs, "delete_items", lambda cache, items: (
        dict(zip([(i.kind, i.name) for i in items], (first, second), strict=True)), ""))
    with pytest.raises(ends, match="1 in use and left alone") as ended:
        _delete(tmp_path, [RUN, OTHER])
    assert type(ended.value) is ends
    assert ended.value.result["left"] == ([OTHER] if first == "gone" else [RUN, OTHER])


@pytest.mark.parametrize("answer", [(None, "exit 124: timed out"), (rs.Listing((), 5, None, "it is a link"), "it is a link")])
def test_a_host_that_lists_nothing_is_not_an_empty_one(host, monkeypatch, answer):
    asked = {}
    monkeypatch.setattr(rs, "list_storage", lambda cache, **how: asked.update(how) or answer)
    with pytest.raises(P.Refused, match=answer[1]):
        S.show(P.HostStorage("gpu"))
    assert asked["timeout_s"] < 180, "a client waits no longer"


def test_the_form_is_told_what_the_person_marked_and_what_came_from_elsewhere(host):
    (host / RUN / rs.RUN_EXPIRY).write_text(rs.KEEP)
    _label(host / RUN / rs.RUN_LABEL, {"run_id": RUN[5:], "client": "bench-pc"})
    _back(host / RUN)
    plan = S.delete(P.DeleteStorage("gpu", [RUN, OTHER]))
    assert [f["kept_forever"] for f in plan["folders"]] == [True, False] and plan["other_computers"] == ["bench-pc"]


def _ask(worker, method, **params) -> dict:
    reply = worker.ask(method, **params)
    assert "result" in reply, reply
    return reply["result"]


def test_a_real_worker_lists_and_deletes(host, plate, tmp_path, monkeypatch):
    """Through ``allwell_agent.py`` and its job process, with a program in ssh's place that runs what it is given here."""
    programs = tmp_path / "programs"
    programs.mkdir()
    (programs / "ssh").write_text('#!/bin/sh\nwhile [ "$1" != "gpu.example.org" ]; do shift; done\nshift\nexec sh -c "$*"\n')
    (programs / "ssh").chmod(0o755)
    monkeypatch.setenv("PATH", f"{programs}{os.pathsep}{os.environ['PATH']}")
    with AgentProcess(tmp_path) as worker:
        found = _ask(worker, "list_host_storage", run_on="gpu")
        assert {f["folder"] for f in found["folders"]} == {RUN, OTHER, DATASET}
        plan = _ask(worker, "delete_host_storage", run_on="gpu", folders=[RUN])
        begun = _ask(worker, "delete_host_storage", run_on="gpu", folders=[RUN], plan_id=plan["plan_id"], approved=True)
        deadline = time.monotonic() + 60
        while (now := _ask(worker, "job_status", job_id=begun["job_id"]))["state"] in jobs.LIVE:
            assert time.monotonic() < deadline, now
            time.sleep(0.2)
    assert now["state"] == "done" and now["result"]["deleted"] == [RUN], now
    assert not (host / RUN).exists() and (host / OTHER).is_dir()
