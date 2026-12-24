"""Testing a saved connection for an AI agent (``analyze/agent_connection.py``).

The scheduler's test runs its real launch, as ``tests/test_scheduler_probe.py`` does, with only Slurm and conda stood in for.
"""

from __future__ import annotations

import json
import subprocess
import threading
import time

import pytest

from agent import jobs
from agent import protocol as P
from agent.job_process import Job, Stopped
from analyze import agent_connection as C
from analyze import agent_node
from services.remote_config import RemoteHost, write_remote
from services.remote_hold import HoldState
from services.scheduler_probe import ProbeRun, parse_probe
from tests.test_scheduler_probe import _run_as_login_shell, cluster  # noqa: F401 — a fixture

COMMAND = "srun --partition=gpu --cpus-per-task=16 --account=lab-secret"
KEY = "/k/id_private"


@pytest.fixture(autouse=True)
def own_state(tmp_path, monkeypatch, offline_transport):
    monkeypatch.setenv("ALLWELL_STATE_DIR", str(tmp_path / "state"))
    monkeypatch.setenv("ALLWELL_REMOTES", str(tmp_path / "remotes.toml"))
    monkeypatch.setattr(C, "_check_sign_in", lambda host: None)
    monkeypatch.setattr(C, "_LOOK_EVERY_S", 0.02)


def _save(launcher=COMMAND, **what) -> None:
    write_remote(RemoteHost(**{"name": "gpu", "ssh_alias": "gpu.example.org", "remote_project_dir": "~/p", "compute_launcher": launcher,
                               "ssh_key_path": KEY, **what}))


class _Told(Job):
    def __init__(self, folder, stop=False):
        super().__init__(folder)
        self.stages, self.lines, self.stop = [], [], stop

    def log(self, line):
        self.lines.append(line)

    def progress(self, **now):
        self.stages.append(now["stage"])

    def stop_asked(self):
        return self.stop


def _nothing_private(answer) -> None:
    said = json.dumps(answer)
    assert "lab-secret" not in said and KEY not in said and "srun --" not in said, said


@pytest.mark.parametrize("answered, passed, said", [
    ((True, ""), True, "gpu.example.org responded."), ((False, "ssh: connect to host: No route to host"), False, "No route to host")])
def test_the_ssh_test_is_the_dialogs_own_with_the_saved_key(monkeypatch, answered, passed, said):
    _save()
    asked = []
    monkeypatch.setattr(C, "probe_ssh_connection", lambda *a: asked.append(a) or answered)
    got = C.test(P.TestConnection("gpu"))
    assert (got["passed"], asked) == (passed, [("gpu.example.org", KEY)]) and said in got["said"][0]
    _nothing_private(got)


def test_a_host_that_wants_a_person_is_said_so_by_every_test(monkeypatch):
    _save()
    monkeypatch.setattr(C, "probe_ssh_connection", lambda *a: (False, "user@gpu: Permission denied (publickey,password)."))
    with pytest.raises(P.Refused, match="The person must sign in themselves.*Do not ask them for a password"):
        C.test(P.TestConnection("gpu"))

    def refuse(host):
        raise P.Refused("sign in first")
    monkeypatch.setattr(C, "_check_sign_in", refuse)
    for which in ("scheduler", "node"):
        with pytest.raises(P.Refused, match="sign in first"):
            C.test(P.TestConnection("gpu", which))


def test_what_cannot_be_tested_is_refused_and_no_job_begun(monkeypatch):
    monkeypatch.setattr(jobs, "start", lambda *a, **k: pytest.fail("a job was begun"))
    with pytest.raises(P.Refused, match="saved connection"):
        C.test(P.TestConnection("nowhere"))
    _save(launcher="")
    with pytest.raises(P.Refused, match="has no scheduler"):
        C.test(P.TestConnection("gpu", "scheduler"))
    _save(launcher="srun --account=lab-secret g4dn.12xlarge")
    with pytest.raises(P.Refused, match="g4dn.12xlarge") as refused:
        C.test(P.TestConnection("gpu", "scheduler"))
    _nothing_private(str(refused.value))
    _save()
    monkeypatch.setattr(agent_node, "_state", lambda node: HoldState(phase="queued", job_id="7"))
    with pytest.raises(P.Refused, match="no node to test: queued"):
        C.test(P.TestConnection("gpu", "node"))


def test_the_scheduler_test_is_a_job_that_holds_up_no_other(monkeypatch):
    _save()
    begun = {}
    monkeypatch.setattr(jobs, "start", lambda kind, instructions, **how: begun.update(how, kind=kind, instructions=instructions))
    C.test(P.TestConnection("gpu", "scheduler"))
    assert (begun["kind"], begun["lane"], begun["writes"], begun["brief"]) == (C.KIND, "watch", None, True)
    assert begun["instructions"] == {"run_on": "gpu", "test": "scheduler"}
    _nothing_private(begun)


def test_the_scheduler_test_goes_the_way_a_run_does(tmp_path, monkeypatch, cluster):  # noqa: F811
    _save()

    def run(probe, on_line):
        lines, code = _run_as_login_shell(probe, cluster)
        for line in lines:
            on_line(line)
        return parse_probe(lines, code)
    monkeypatch.setattr(ProbeRun, "run", run)
    job = _Told(tmp_path)
    got = C.run({"run_on": "gpu", "test": "scheduler"}, job)
    assert got["said"][0].endswith("as Slurm job 4242.") and any(line.startswith("CPUs: ") for line in got["said"])
    assert got["passed"] is False and any("Torch not importable" in line for line in got["said"])
    assert job.stages == ["Waiting for the scheduler to grant a node", "Running on the node"]
    _nothing_private(got)


def test_a_failed_launch_is_told_without_the_account(tmp_path, monkeypatch):
    _save()
    lines = ["srun: error: Invalid account lab-secret\n", f"ran {COMMAND}\n"]
    monkeypatch.setattr(ProbeRun, "run", lambda probe, on_line: parse_probe(lines, 1))
    job = _Told(tmp_path)
    got = C.run({"run_on": "gpu", "test": "scheduler"}, job)
    assert got["passed"] is False and "srun: error: Invalid account (the account)" in got["said"] and job.lines == []
    _nothing_private(got)


def test_the_nodes_test_is_a_step_on_the_node_that_is_there(tmp_path, monkeypatch):
    _save()
    monkeypatch.setattr(agent_node, "_state", lambda node: HoldState(phase="granted", job_id="4001", node="n1"))
    sent = []
    monkeypatch.setattr(C, "ProbeRun", lambda host, launcher: sent.append(launcher) or _Quick())
    C.run({"run_on": "gpu", "test": "node"}, _Told(tmp_path))
    assert "--jobid=4001" in sent[0] and "--overlap" in sent[0]


class _Quick:
    def run(self, on_line):
        return parse_probe(["[probe] node=n1\n", "[probe] done=1\n"], 0)


@pytest.mark.parametrize("stop, limit, says", [(True, 60.0, "given up, as asked"), (False, 0.1, "had not ended after")])
def test_a_test_that_is_given_up_ends_its_session(tmp_path, monkeypatch, stop, limit, says):
    """Ending the session is what gives the allocation back."""
    _save()
    ended = threading.Event()

    class Waits:
        def run(self, on_line):
            ended.wait(20)
            return parse_probe([], None)

        def cancel(self):
            ended.set()
    monkeypatch.setattr(C, "ProbeRun", lambda host, launcher: Waits())
    monkeypatch.setattr(C, "LIMIT_S", limit)
    began = time.monotonic()
    with pytest.raises(Stopped, match=says):
        C.run({"run_on": "gpu", "test": "scheduler"}, _Told(tmp_path, stop))
    assert ended.is_set() and time.monotonic() - began < 10


def test_an_exception_of_the_launch_is_the_jobs_own(tmp_path, monkeypatch):
    _save()

    def broken(probe, on_line):
        raise subprocess.SubprocessError("no ssh here")
    monkeypatch.setattr(ProbeRun, "run", broken)
    with pytest.raises(subprocess.SubprocessError, match="no ssh here"):
        C.run({"run_on": "gpu", "test": "scheduler"}, _Told(tmp_path))
