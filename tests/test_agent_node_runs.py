"""Which node an AI agent's run goes to when the host keeps one, in the order the app runs it.

The run is an agent's own (``analyze.agent_run.run``) and the keeper its job (``analyze.agent_node.keep``) or the person's
All-Well, on the host of ``tests/test_a_failed_run_is_rerun_on_the_same_granted_node.py``: real files and real bash, with a
stand-in scheduler. The two share no handle, as two processes do not: they meet in the files on the host.

Wrong implementations these reject: a run that asks for a node of its own beside the one that is there (a second ``sbatch``,
or a plain ``srun --partition``), one that goes on a node in use, and one whose end takes the node away.
"""

from __future__ import annotations

import dataclasses
import json
import re
import shutil
import threading

import pytest

from agent import protocol as P
from analyze import agent_node as N
from analyze import agent_run as R
from services import remote_hold
from services.remote_config import write_remote
from tests._remote_run_fixtures import _fresh_registry  # noqa: F401
from tests._standin_remote import field_plate
from tests.test_a_failed_run_is_rerun_on_the_same_granted_node import HOLD, _Remote, host  # noqa: F401
from tests.test_agent_node import _until, _Watched
from util.json_write import write_json_atomic

pytestmark = pytest.mark.skipif(shutil.which("bash") is None, reason="needs bash")

SETTINGS = P.RunSettings(plate="ordinary", segmentation_method="classical_threshold")


@pytest.fixture
def remote(tmp_path, monkeypatch, host, stop_fetchers):  # noqa: F811
    monkeypatch.setenv("ALLWELL_STATE_DIR", str(tmp_path / "state"))
    monkeypatch.setenv("ALLWELL_REMOTES", str(tmp_path / "remotes.toml"))
    for module in (R, N):
        monkeypatch.setattr(module, "_check_sign_in", lambda _host: None)
    monkeypatch.setattr(N, "_LOOK_EVERY_S", 0.02)
    monkeypatch.setattr(N, "_BETWEEN_THEM_S", 0.01)
    monkeypatch.setattr(N, "HOLD_POLL_S", 0.05)
    write_remote(host)
    start = R.PipelineRunner.start

    def started(self, *a, **k):
        start(self, *a, **k)
        wait = self.log_q.get

        def get(*a, **k):
            if self._run.remote_runner is not None:
                stop_fetchers(self._run.remote_runner)
            return wait(*a, **k)
        self.log_q.get = get
    monkeypatch.setattr(R.PipelineRunner, "start", started)
    return _Remote(tmp_path, monkeypatch, host)


def _run(tmp_path, keep_node=False) -> tuple[_Watched, threading.Thread]:
    """An agent's run, begun in a thread. What the stand-in host measures is nothing, which is not asked here."""
    folder = tmp_path / "plate"
    if not folder.exists():
        field_plate(folder, ("A01",))
    plate = next(folder.rglob("in")).parent
    plan_id = R.plan(P.PlanRun(path=str(plate), run_on="gpu", settings=SETTINGS, keep_node=keep_node))["plan_id"]
    job = _Watched(tmp_path)

    def work():
        try:
            R.run({"plan_id": plan_id, "path": str(plate), "run_on": "gpu", "approved": True, "keep_node": keep_node,
                   "settings": {"plate": "ordinary", "segmentation_method": "classical_threshold"}}, job)
        except Exception as exc:
            job.lines.append(f"ended: {exc}")
    thread = threading.Thread(target=work, daemon=True)
    thread.start()
    return job, thread


def _launches(remote) -> list[str]:
    """What was launched on the host: each command, with the script on the host it reads in when it is a long one."""
    launched = []
    for command in remote.commands:
        script = re.search(r'\. "\$HOME"(/\S+/launch\.sh)', command)
        launched.append(remote.fake.path("~" + script.group(1)).read_text() if script else command)
    return launched


def test_an_agents_runs_go_to_the_node_the_agent_keeps(tmp_path, monkeypatch, remote, host):  # noqa: F811
    monkeypatch.setattr(remote_hold, "HOLD_POLL_S", 0.05)
    cluster = remote.cluster
    (cluster.fake / "next_id").write_text(f"{HOLD}\n")
    keeper, ended = _Watched(tmp_path), []

    def keep():
        try:
            N.keep({"run_on": "gpu", "command": host.compute_launcher, "alias": host.ssh_alias}, keeper)
        except Exception as exc:
            ended.append(str(exc))
    keeping = threading.Thread(target=keep, daemon=True)
    keeping.start()
    _until(lambda: "queued" in keeper.phases)
    cluster.set_job(int(HOLD), "RUNNING", "None", "gpu-node-1")
    remote_files(cluster, host)
    _until(lambda: "granted" in keeper.phases)
    try:
        for n in (1, 2):            # the first fails, and the second need not queue either
            job, thread = _run(tmp_path)
            thread.join(60)
            assert len(_launches(remote)) == n, job.lines
            assert f"--jobid={HOLD}" in _launches(remote)[-1] and "--partition" not in _launches(remote)[-1]
        assert len(cluster.sbatch_calls()) == 1, "the agent's own request is the only one"
        assert HOLD not in [line.split()[-1] for line in cluster.scancels()], "no run's end takes the node away"
        assert keeping.is_alive() and ended == []
    finally:
        keeper.stop = True
        keeping.join(30)
    assert ended == ["The node was released."]
    assert [line.split()[-1] for line in cluster.scancels()][-1] == HOLD


def test_an_agents_run_uses_the_persons_node_waits_its_turn_and_leaves_it(tmp_path, monkeypatch, remote, host):  # noqa: F811
    """All-Well's window keeps this one, and has a run on it as the agent's begins."""
    monkeypatch.setattr(remote_hold, "HOLD_POLL_S", 0.05)
    cluster = remote.cluster
    persons = remote.request_the_node(host)
    remote_hold._NODES.clear()          # the agent's job is another process, which has no handle of it
    busy = cluster.hold_dir(host) / "busy"
    busy.write_text("999@another-computer the-persons-run\n")
    job, thread = _run(tmp_path)
    _until(lambda: any("in use" in line or "waiting" in line.lower() for line in job.lines))
    assert _launches(remote) == [] and thread.is_alive()
    busy.unlink()
    thread.join(60)
    (launch,) = _launches(remote)
    assert f"--jobid={HOLD}" in launch and "--partition" not in launch
    assert len(cluster.sbatch_calls()) == 1, "the person's request is the only one"
    assert HOLD not in [line.split()[-1] for line in cluster.scancels()] and not busy.exists()
    # And there is nothing by which the agent could give it back.
    assert persons.state().phase == "granted"
    with pytest.raises(P.Refused, match="There is no job"):
        N.release(HOLD)


@pytest.fixture
def jobs_in_threads(monkeypatch):
    """The job that keeps a node, in a thread of this process, where the stand-in cluster is."""
    begun = []

    def start(kind, instructions, **_how):
        folder = N.jobs.jobs_dir() / f"keeper{len(begun)}"
        folder.mkdir(parents=True)
        (folder / "job.json").write_text(json.dumps({"kind": kind, "instructions": instructions, "title": "", "created": 0}))
        job, ended = _Kept(folder), []

        def work():
            try:
                N.keep(instructions, job)
            except Exception as exc:
                ended.append(str(exc))
        thread = threading.Thread(target=work, daemon=True)
        begun.append((job, thread, ended))
        thread.start()
        return {"job_id": folder.name}

    monkeypatch.setattr(N.jobs, "start", start)
    monkeypatch.setattr(N.jobs, "every", lambda: [f"keeper{n}" for n in range(len(begun))])
    monkeypatch.setattr(N.jobs, "state", lambda job_id: "running" if begun[int(job_id[6:])][1].is_alive() else "failed")
    yield begun
    for job, thread, _ended in begun:
        job.stop = True
        thread.join(30)


class _Kept(_Watched):
    def __init__(self, folder):
        super().__init__(folder)
        self.folder = folder

    def progress(self, **now):
        super().progress(**now)
        write_json_atomic(self.folder / "progress.json", self.seen)


def test_a_run_asks_for_a_node_first_and_leaves_it_there_when_it_fails(tmp_path, monkeypatch, remote, host, jobs_in_threads):  # noqa: F811
    monkeypatch.setattr(remote_hold, "HOLD_POLL_S", 0.05)
    cluster = remote.cluster
    (cluster.fake / "next_id").write_text(f"{HOLD}\n")
    asks = N.keep_for_a_run

    def asked_and_granted(*a):
        # Granted between the request and the run's look: this host takes no upload, which a run whose node still queues begins with.
        kept = asks(*a)
        cluster.set_job(int(HOLD), "RUNNING", "None", "gpu-node-1")
        remote_files(cluster, host)
        return kept

    monkeypatch.setattr(N, "keep_for_a_run", asked_and_granted)
    job, thread = _run(tmp_path, keep_node=None)
    thread.join(60)
    (launch,) = _launches(remote)
    assert f"--jobid={HOLD}" in launch and "--partition" not in launch
    assert any(line.startswith("ended: ") for line in job.lines), "what the stand-in measures is nothing, so the run failed"
    assert any("Job keeper0 keeps the node on gpu. It stays" in line for line in job.lines)
    assert jobs_in_threads[0][1].is_alive() and HOLD not in [line.split()[-1] for line in cluster.scancels()]
    monkeypatch.setattr(N, "keep_for_a_run", asks)
    job, thread = _run(tmp_path, keep_node=None)
    thread.join(60)
    assert len(jobs_in_threads) == 1 == len(cluster.sbatch_calls()), "the next run goes to the same node"
    assert f"--jobid={HOLD}" in _launches(remote)[-1]


def test_a_run_goes_on_with_a_node_of_its_own_where_none_can_be_kept(tmp_path, monkeypatch, remote, host):  # noqa: F811
    def start(*_a, **_k):
        raise P.Refused("no room")

    monkeypatch.setattr(N.jobs, "start", start)
    job, thread = _run(tmp_path, keep_node=None)
    thread.join(60)
    assert any("WARN No node is kept on gpu: no room. This run asks for one of its own" in line for line in job.lines)
    assert "--partition" in _launches(remote)[-1]


def test_a_plan_says_the_node_it_would_keep_and_only_where_one_can_be_kept(tmp_path, remote, host):  # noqa: F811
    field_plate(tmp_path / "plate", ("A01",))
    plate = next((tmp_path / "plate").rglob("in")).parent

    def goes_to(**how):
        return R.plan(P.PlanRun(path=str(plate), settings=SETTINGS, **how))["run_on"]["keeps_a_node"]

    assert goes_to(run_on="gpu") == {"time_limit_min": host.granted_time_limit_h * 60, "idle_release_min": host.granted_idle_release_min}
    write_remote(dataclasses.replace(host, keep_node=False))
    assert goes_to(run_on="gpu") is None and goes_to(run_on="gpu", keep_node=True) is not None, "the person turned it off there"
    assert goes_to(run_on="gpu", keep_node=False) is goes_to(run_on="this computer") is None
    with pytest.raises(P.Refused, match="keep_node does not apply to this computer"):
        goes_to(run_on="this computer", keep_node=True)


def remote_files(cluster, host):  # noqa: F811
    from tests._hold_cluster import granted_files

    granted_files(cluster, host, job=int(HOLD))
