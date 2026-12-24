"""A node an AI agent asks for and keeps between runs (``analyze/agent_node.py``), against the stand-in scheduler of
``tests/_hold_cluster.py``. The scripts the app sends run for real; only Slurm's programs stand in.

Which runs go to such a node, with a real run, is in ``tests/test_agent_node_runs.py``.
"""

from __future__ import annotations

import json
import shutil
import threading
import time
from pathlib import Path

import pytest

from agent import jobs, turns
from agent import protocol as P
from agent.job_process import Failed, Job, Stopped
from analyze import agent_node as N
from services import remote_hold
from services.remote_config import RemoteHost, load_remotes, write_remote
from services.remote_hold_owner import claim_owner
from tests._hold_cluster import HOST, Cluster, granted_files

pytestmark = pytest.mark.skipif(shutil.which("bash") is None, reason="needs bash")

COMMAND = "srun --partition=gpu --gres=gpu:1 --cpus-per-task=8 --mem=64G --time=4:00:00 --account=lab-secret"


@pytest.fixture(autouse=True)
def own_state(tmp_path, monkeypatch):
    monkeypatch.setenv("ALLWELL_STATE_DIR", str(tmp_path / "state"))
    monkeypatch.setenv("ALLWELL_REMOTES", str(tmp_path / "remotes.toml"))
    monkeypatch.setattr(remote_hold, "HOLD_POLL_S", 0.05)
    monkeypatch.setattr(N, "HOLD_POLL_S", 0.05)
    monkeypatch.setattr(N, "_LOOK_EVERY_S", 0.02)
    monkeypatch.setattr(N, "_BETWEEN_THEM_S", 0.01)
    monkeypatch.setattr(N, "_check_sign_in", lambda host: None)


@pytest.fixture
def cluster(tmp_path, monkeypatch):
    it = Cluster(tmp_path / "cluster")
    monkeypatch.setattr(N, "DatasetCache", lambda host: it)
    return it


def _save(**what) -> RemoteHost:
    write_remote(RemoteHost(**{**HOST, "compute_launcher": COMMAND, "granted_idle_release_min": 30, "ssh_key_path": "/k/id_private",
                               **what}))
    return load_remotes()[what.get("name", "gpu")]


def _grant(cluster, host, job=4001, **files):
    granted_files(cluster, host, job=job, **files)
    cluster.set_job(job, "RUNNING", "None", "gpu-node-1")


def _node_there(cluster, host, job=4001):
    """A node somebody else asked for: what the host holds of it."""
    d = cluster.hold_dir(host)
    d.mkdir(parents=True, exist_ok=True)
    (d / "job").write_text(str(job))
    _grant(cluster, host, job)


def _until(true, limit_s=20):
    deadline = time.monotonic() + limit_s
    while not true():
        assert time.monotonic() < deadline
        time.sleep(0.01)


class _Watched(Job):
    def __init__(self, folder):
        super().__init__(folder)
        self.lines, self.seen, self.phases, self.stop = [], {}, [], False

    def log(self, line):
        self.lines.append(line)

    def progress(self, **now):
        self.seen.update(now)
        self.phases += [now["phase"]] if "phase" in now else []

    def stop_asked(self):
        return self.stop


@pytest.fixture
def keeping(cluster, tmp_path):
    """Begin keeping a node in a thread; answers the job, and a list its end is put in."""
    going = []

    def begin(host):
        job, ended = _Watched(tmp_path), []

        def work():
            try:
                ended.append(N.keep({"run_on": host.name, "command": host.compute_launcher, "alias": host.ssh_alias}, job))
            except Exception as exc:
                ended.append(exc)
        thread = threading.Thread(target=work, daemon=True)
        thread.start()
        going.append((job, thread))
        return job, ended, thread

    yield begin
    for job, thread in going:
        job.stop = True
        thread.join(30)
        assert not thread.is_alive()


# ── what the person approves ────────────────────────────────────────────────

def test_what_is_asked_for_is_said_without_the_scheduler_command(cluster):
    host = _save(queue_wait_timeout_min=90, granted_time_limit_h=24)
    (cluster.fake / "sinfo.out").write_text("12:00:00\n")
    got = N.request(P.RequestNode(run_on="gpu"))
    plan_id = got.pop("plan_id")
    assert got == {"run_on": {"name": "gpu", "kind": "slurm", "host": "login", "partition": "gpu", "cpus": 8, "gpus": 1},
                   "time_limit_min": 720, "memory": "64G", "whole_node": False, "idle_release_min": 30, "queue_wait_min": 90}
    assert cluster.sbatch_calls() == [] and jobs.every() == [], "nothing is asked for before the person agreed"
    fake = json.loads(Path(__file__).with_name("_agent_node_asked.json").read_text())
    assert {k: type(v) for k, v in {**got, "plan_id": plan_id}.items()} == {k: type(v) for k, v in fake.items()}
    assert fake["run_on"].keys() == got["run_on"].keys()
    # A part of the command the form does not show is still part of what was approved.
    _save(queue_wait_timeout_min=90, granted_time_limit_h=24, compute_launcher=host.compute_launcher + "2")
    with pytest.raises(P.Refused, match="not what the person approved"):
        N.request(P.RequestNode(run_on="gpu", plan_id=plan_id, approved=True))
    with pytest.raises(P.Refused, match="was changed since the person approved"):
        N.keep({"run_on": "gpu", "command": host.compute_launcher, "alias": host.ssh_alias}, _Watched(cluster.root))
    assert jobs.every() == [] and cluster.sbatch_calls() == []


@pytest.mark.parametrize("command, why", [("", "On|on a node it schedules"), ("bsub -n 4", "srun")])
def test_a_connection_that_schedules_no_node_through_slurm_is_refused(cluster, command, why):
    _save(compute_launcher=command)
    for asked in (N.request, N.status):
        with pytest.raises(P.Refused, match=why):
            asked(P.RequestNode(run_on="gpu"))
    with pytest.raises(P.Refused, match="Unknown saved connection 'other'.*gpu"):
        N.request(P.RequestNode(run_on="other"))


def test_a_node_beside_one_that_is_there_is_not_asked_for(cluster):
    host = _save()
    _node_there(cluster, host)
    with pytest.raises(P.Refused, match=r"has a node already \(job 4001, granted\), kept by the person's All-Well"):
        N.request(P.RequestNode(run_on="gpu"))
    (cluster.hold_dir(host) / "granted").unlink()
    (cluster.fake / "scontrol.down").touch()
    with pytest.raises(P.Refused, match="did not answer about a node"):
        N.request(P.RequestNode(run_on="gpu"))


def test_a_host_that_wants_a_person_is_an_answer(cluster, monkeypatch):
    _save()

    def wants(_host):
        raise P.Refused("The person must sign in themselves")
    monkeypatch.setattr(N, "_check_sign_in", wants)
    for asked in (N.request, N.status):
        with pytest.raises(P.Refused, match="sign in themselves"):
            asked(P.RequestNode(run_on="gpu"))


# ── the job ─────────────────────────────────────────────────────────────────

def test_an_approved_node_is_a_job_that_holds_up_no_other(cluster, monkeypatch):
    _save()
    monkeypatch.setattr(jobs, "_launch", lambda folder: _NeverEnds())
    monkeypatch.setattr(jobs, "START_LIMIT_S", 0.0)
    monkeypatch.setattr(jobs, "_is_there", lambda folder: True)
    plan_id = N.request(P.RequestNode(run_on="gpu"))["plan_id"]
    begun = N.request(P.RequestNode(run_on="gpu", plan_id=plan_id, approved=True))
    assert (begun["kind"], begun["title"], begun["folder"]) == ("node", "Keep a node on gpu", None)
    assert COMMAND not in json.dumps(begun)
    assert jobs.listing()["jobs"][0]["folder"] is None and turns.listed()["jobs"][0]["job_id"] == begun["job_id"]
    (jobs.jobs_dir() / begun["job_id"] / "began.json").write_text("{}")
    run = jobs.start("run", {}, title="r", writes=cluster.root / "out", if_it_stops="", lane="remote")
    here = jobs.start("run", {}, title="r", writes=cluster.root / "out2", if_it_stops="", lane="local")
    for a_run in (run, here):
        assert turns.waits_for(a_run["job_id"]) is None, "no run waits for a node to end"
    with pytest.raises(P.Refused, match=f"Job {begun['job_id']} keeps a node on gpu already"):
        N.request(P.RequestNode(run_on="gpu"))


class _NeverEnds:
    def poll(self):
        return None


def test_a_node_is_asked_for_waited_for_kept_and_given_back(cluster, keeping):
    host = _save()
    job, ended, thread = keeping(host)
    _until(lambda: "queued" in job.phases)
    (sent,) = cluster.sbatch_calls()
    assert "--partition=gpu" in sent and "--account=lab-secret" in sent
    assert job.seen["scheduler_job"] == "4001" and job.seen["stage"].startswith("Queued")
    _grant(cluster, host)
    _until(lambda: job.phases[-1] == "granted")
    beat = cluster.hold_dir(host) / "heartbeat"
    assert job.seen["node"] == "gpu-node-1" and "released after 30 min idle" in job.seen["stage"] and beat.exists()
    (cluster.hold_dir(host) / "status").write_text("state=busy\nidle_s=0\n")
    _until(lambda: job.phases[-1] == "busy")
    job.stop = True
    thread.join(30)
    assert type(ended[0]) is Stopped and str(ended[0]) == "The node was released."
    assert [line.split()[-1] for line in cluster.scancels()] == ["4001"], "cancelled, and only once"
    assert "lab-secret" not in json.dumps([job.lines, job.seen])


def test_a_request_is_given_up_while_it_is_in_the_queue(cluster, keeping, monkeypatch):
    """At once, and not when the look it naps before is due. Another window's node, asked for right after, stays."""
    monkeypatch.setattr(remote_hold, "HOLD_POLL_S", 60)
    host, began = _save(), time.monotonic()
    job, ended, thread = keeping(host)
    _until(lambda: "queued" in job.phases)
    release = N.GrantedNode.release

    def and_then_another_window_asks(node, reason):
        done = release(node, reason)
        (cluster.hold_dir(host) / "job").write_text("5001")
        cluster.set_job(5001, "PENDING")
        return done
    monkeypatch.setattr(N.GrantedNode, "release", and_then_another_window_asks)
    job.stop = True
    thread.join(30)
    assert str(ended[0]) == "The node was released." and time.monotonic() - began < 25
    assert [line.split()[-1] for line in cluster.scancels()] == ["4001"]
    assert not (cluster.hold_dir(host) / "release").exists() or (cluster.fake / "jobs" / "5001").read_text().startswith("PENDING")


def test_a_job_stopped_as_it_begins_leaves_no_node_and_takes_nobodys(cluster, keeping):
    """Before the scheduler has answered with a number there is none to cancel by. Without one, the script cancels whatever
    node the host has."""
    host = _save()
    _node_there(cluster, host, job=5001)
    job, ended, thread = keeping(host)
    job.stop = True
    thread.join(30)
    assert isinstance(ended[0], Exception) and cluster.scancels() == [] and cluster.sbatch_calls() == []
    (cluster.hold_dir(host) / "job").unlink()
    (cluster.hold_dir(host) / "granted").unlink()
    slow = cluster.bin / "sbatch"
    slow.write_text(slow.read_text().replace("\n", "\nsleep 0.7\n", 1))
    job, ended, thread = keeping(host)
    job.stop = True
    thread.join(30)
    assert str(ended[0]) == "The node was released." and len(cluster.sbatch_calls()) == 1
    assert {line.split()[-1] for line in cluster.scancels()} == {"4001"}


def test_a_refused_request_fails_with_the_schedulers_words(cluster, keeping):
    (cluster.fake / "sbatch.refuse").touch()
    job, ended, thread = keeping(_save())
    thread.join(30)
    assert type(ended[0]) is Failed and "Requested node configuration is not available" in str(ended[0])


def _another_windows(cluster, host):
    (cluster.hold_dir(host) / "job").write_text("5001")
    cluster.set_job(5001, "RUNNING", "None", "gpu-node-2")


@pytest.mark.parametrize("how, why", [
    (lambda c, h: (c.hold_dir(h) / "ended").write_text("idle 30 min\n"), "idle 30 min"),
    (_another_windows, "the host has no more of it")])
def test_a_node_that_ends_by_itself_ends_the_job(cluster, keeping, how, why):
    host = _save()
    job, ended, thread = keeping(host)
    _until(lambda: "queued" in job.phases)
    _grant(cluster, host)
    _until(lambda: "granted" in job.phases)
    how(cluster, host)
    thread.join(30)
    assert ended == [{"node": "gpu-node-1", "scheduler_job": "4001", "ended_because": why}]
    assert cluster.scancels() == [], "nothing is left for this job to cancel, and what is there now is another's"


def test_a_host_that_goes_quiet_does_not_end_a_node(cluster, keeping, monkeypatch):
    host = _save()
    job, ended, _thread = keeping(host)
    _until(lambda: "queued" in job.phases)
    _grant(cluster, host)
    _until(lambda: "granted" in job.phases)
    state, looks = N.GrantedNode.state, []

    def silent(node):
        looks.append(1)
        raise remote_hold.HoldError("timed out")
    monkeypatch.setattr(N.GrantedNode, "state", silent)
    _until(lambda: len(looks) > 4)
    monkeypatch.setattr(N.GrantedNode, "state", state)
    seen = len(job.phases)
    _until(lambda: len(job.phases) > seen + 1)
    assert ended == [] and sum("did not answer about the node" in line for line in job.lines) == 1


def test_a_job_that_breaks_gives_its_node_back(cluster, keeping, monkeypatch):
    """Nobody is left to use it, and it would cost until it noticed."""
    host = _save()
    job, ended, thread = keeping(host)
    _until(lambda: "queued" in job.phases)
    _grant(cluster, host)
    _until(lambda: "granted" in job.phases)

    def breaks(_node):
        raise RuntimeError("a bug")
    monkeypatch.setattr(N.GrantedNode, "state", breaks)
    thread.join(30)
    assert str(ended[0]) == "a bug" and [line.split()[-1] for line in cluster.scancels()] == ["4001"]


def test_a_release_the_host_does_not_confirm_is_said_so(cluster, keeping, monkeypatch):
    host = _save()
    job, ended, thread = keeping(host)
    _until(lambda: "queued" in job.phases)
    _grant(cluster, host)
    _until(lambda: "granted" in job.phases)
    (cluster.bin / "scancel").write_text("#!/bin/bash\nexit 0\n")
    job.stop = True
    thread.join(30)
    assert "did not confirm that job 4001 has ended" in str(ended[0])


# ── looking, and giving back ────────────────────────────────────────────────

def _kept(host, *, phase="granted", kind="node", slurm="4001"):
    """The job that keeps *host*'s node, as its process leaves it."""
    folder = jobs.jobs_dir() / "node-1"
    folder.mkdir(parents=True)
    (folder / "job.json").write_text(json.dumps({
        "kind": kind, "title": "t", "writes": None, "reads": [], "lane": "watch", "after": [], "if_it_stops": "Again.",
        "created": time.time(), "started_at": "then", "instructions": {"run_on": host.name}}))
    (folder / "began.json").write_text("{}")
    (folder / "progress.json").write_text(json.dumps({"phase": phase, "scheduler_job": slurm}))
    return "node-1"


def test_the_node_is_told_with_who_keeps_it_and_nothing_private(cluster):
    host = _save()
    got = N.status(P.NodeStatus(run_on="gpu"))
    assert (got["phase"], got["said"], got["kept_by"], got["job_id"]) == ("none", ["No node granted."], None, None)
    _node_there(cluster, host)
    d = cluster.hold_dir(host)
    (d / "log").write_text("allocation granted\n")
    (d / "status").write_text("state=idle\nidle_s=61\n")
    got = N.status(P.NodeStatus(run_on="gpu"))
    assert (got["phase"], got["node"], got["scheduler_job"], got["gpus"], got["idle_seconds"]) == (
        "granted", "gpu-node-1", "4001", "NVIDIA A10G", 61)
    assert got["kept_by"] == "the person's All-Well, or one on another computer" and got["job_id"] is None
    assert got["log"] == ["allocation granted", "(it has not ended)"] and 86000 < got["seconds_left"] <= 86400
    assert not (d / "heartbeat").exists(), "a look keeps no node from ending"
    told = json.dumps(got)
    assert not any(word in told for word in ("lab-secret", "id_private", "JobName", "UserId", "stage/"))
    _kept(host)
    got = N.status(P.NodeStatus(run_on="gpu"))
    assert (got["kept_by"], got["job_id"]) == ("an agent's job", "node-1")
    # A node somebody asked for after this job's own ended is not the job's.
    (jobs.jobs_dir() / "node-1" / "progress.json").write_text(json.dumps({"scheduler_job": "3999"}))
    got = N.status(P.NodeStatus(run_on="gpu"))
    assert (got["kept_by"], got["job_id"]) == ("the person's All-Well, or one on another computer", None)


@pytest.fixture
def stopped(monkeypatch):
    calls = []
    monkeypatch.setattr(jobs, "stop", lambda job_id, force=False: calls.append((job_id, force)) or {"state": "stopped"})
    return calls


def test_a_node_a_run_is_on_is_not_released_and_an_idle_one_is(cluster, stopped):
    import allwell_agent

    host = _save()
    _node_there(cluster, host)
    _kept(host, phase="granted")
    busy, said = (cluster.hold_dir(host) / name for name in ("busy", "status"))
    ways = [lambda: N.release("node-1"), lambda: allwell_agent._stop_job(None, P.StopJob("node-1", force=True))]
    # A run that has just claimed it, which the node has not noticed yet; and one the node knows of.
    for claim, state in ((claim_owner(), "idle"), ("", "busy")):
        busy.write_text(claim + "\n")
        said.write_text(f"state={state}\nidle_s=0\n")
        for way in ways:            # stop_job is no way round it
            with pytest.raises(P.Refused, match="A run is on the node that job node-1 keeps"):
                way()
    assert stopped == []
    # What a run left behind whose process is gone is no run.
    busy.write_text(claim_owner().replace(claim_owner().split()[1], "another-token") + "\n")
    said.write_text("state=idle\nidle_s=0\n")
    for way in ways:
        assert way()["state"] == "stopped"
    assert stopped == [("node-1", False), ("node-1", True)]


@pytest.mark.parametrize("last, refused", [("busy", True), ("granted", False)])
def test_what_the_job_heard_last_decides_when_the_host_does_not_answer(cluster, stopped, monkeypatch, last, refused):
    host = _save()
    _kept(host, phase=last)

    def silent(_node):
        raise remote_hold.HoldError("timed out")
    monkeypatch.setattr(N.GrantedNode, "state", silent)
    if refused:
        with pytest.raises(P.Refused, match="A run is on the node"):
            N.release("node-1")
    else:
        N.release("node-1")
    assert len(stopped) == (not refused)


def test_another_nodes_run_is_no_reason_to_keep_this_job(cluster, stopped):
    host = _save()
    _node_there(cluster, host, job=5001)
    (cluster.hold_dir(host) / "status").write_text("state=busy\nidle_s=0\n")
    _kept(host, slurm="4001")
    N.release("node-1")
    assert stopped == [("node-1", False)]


def test_a_job_that_has_ended_answers_how_it_ended(cluster, stopped, monkeypatch):
    host = _save()
    _node_there(cluster, host)
    (cluster.hold_dir(host) / "status").write_text("state=busy\nidle_s=0\n")
    _kept(host)
    monkeypatch.setattr(jobs, "state", lambda _job_id: jobs.DONE)
    assert N.release("node-1")["state"] == "stopped"
    assert N.status(P.NodeStatus(run_on="gpu"))["job_id"] is None, "a job that ended keeps nothing, whatever it said last"


def test_only_a_node_an_agent_asked_for_can_be_released(cluster, stopped):
    host = _save()
    _kept(host, kind="run")
    with pytest.raises(P.Refused, match="keeps no node.*the person's All-Well keeps is theirs"):
        N.release("node-1")
    with pytest.raises(P.Refused, match="There is no job"):
        N.release("4001")
    assert stopped == []
