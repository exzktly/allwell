"""The Z-stack measurements use the host's granted node instead of asking the scheduler for another.

Manage Remotes' **Z-stack measurements…** (``analyze/zstack_measure_dialog.py`` -> ``services.zstack_measure.MeasureRun``)
used to launch with the host's own scheduler command whatever the host held, so a measurement beside a granted GPU
node queued for a second one. It now claims the node as a remote run does (``services.remote_hold.GrantedRun``) and
launches as a step of it; the claim is the ``busy`` marker that stops the node's idle rule, and it ends with the run.

The hold's scripts run for real under ``bash`` against the stand-in cluster (``tests/_hold_cluster.py``); ``ssh`` is
never started: the script copy and the launch are the recorded stand-ins ``test_zstack_measure.py`` uses.

Wrong implementations these are written to reject: a measurement launched with the host's own command beside a granted
node (the report); one that is a step of the node but takes no claim, so the idle rule can release the node under it;
a claim never given back, or not on Cancel; a cancel that cannot end a wait for a node another run is using; and a host
with no granted node being launched on anything but its own command.
"""

from __future__ import annotations

import shutil
import subprocess
import threading
import time
import types

import pytest

from services import zstack_measure as zm
from services.remote_config import RemoteHost
from tests._hold_cluster import HOST, Cluster, granted_files
from tests.test_zstack_measure import SCRIPTED, _unpacked

pytestmark = pytest.mark.skipif(shutil.which("bash") is None, reason="needs bash")

NODE_HOST = RemoteHost(**HOST)


@pytest.fixture
def cluster(tmp_path, monkeypatch):
    from services import remote_hold
    from services.remote_runner import RemoteRunner

    remote_hold._NODES.clear()
    cluster = Cluster(tmp_path)
    built = RemoteRunner.__init__

    def with_the_cluster(self, host):
        """The run's one door to the host is the stand-in cluster (set on the runner, not reached through its module)."""
        built(self, host)
        self._cache = cluster

    monkeypatch.setattr(RemoteRunner, "__init__", with_the_cluster)
    yield cluster
    for node in remote_hold.live_nodes():
        node.release("test over")
    remote_hold._NODES.clear()


def _grant(cluster, host=NODE_HOST, job=4001):
    cluster.set_job(job, "RUNNING", "None", "gpu-node-1")
    d = cluster.hold_dir(host)
    d.mkdir(parents=True, exist_ok=True)
    (d / "job").write_text(str(job), encoding="utf-8")
    granted_files(cluster, host, granted_at=int(time.time()) - 60, job=job)


class _Popen:
    """A launch that records the claim as it stands while the measurements run, and may cancel mid-run."""

    seen: list[dict] = []

    def __init__(self, argv, cluster, on_stream=None):
        self.argv, self.returncode = argv, 0
        self.stdout = self._lines(cluster, on_stream)

    def _lines(self, cluster, on_stream):
        type(self).seen.append({"argv": self.argv, "busy": (cluster.hold_dir(NODE_HOST) / "busy").exists()})
        if on_stream is not None:
            on_stream()
        yield from SCRIPTED

    def wait(self):
        return self.returncode


def _patch_transport(monkeypatch, cluster, on_stream=None):
    monkeypatch.setattr(_Popen, "seen", [])
    # Names in `services.zstack_measure`, not the `subprocess` module's: the stand-in cluster runs real `bash` through it.
    monkeypatch.setattr(zm, "run_bounded", lambda *_a, **_kw: types.SimpleNamespace(returncode=0, stdout="", stderr=""))
    monkeypatch.setattr(zm, "subprocess", types.SimpleNamespace(
        Popen=lambda argv, **_kw: _Popen(argv, cluster, on_stream), PIPE=subprocess.PIPE, STDOUT=subprocess.STDOUT,
        TimeoutExpired=subprocess.TimeoutExpired))


def _busy(cluster):
    return (cluster.hold_dir(NODE_HOST) / "busy").exists()


def test_a_granted_node_is_what_the_measurements_launch_on_and_the_claim_is_given_back(cluster, monkeypatch):
    _grant(cluster)
    _patch_transport(monkeypatch, cluster)
    run = zm.MeasureRun(NODE_HOST, ["m2"], granted_node=True)
    result = run.run(lambda _line: None)

    (seen,) = _Popen.seen
    launch = _unpacked(seen["argv"])
    assert "srun --jobid=4001 --overlap --nodes=1 --ntasks=1 --cpus-per-task=8 --gres=gpu:1" in launch
    assert "--partition=gpu" not in launch and "--time=4:00:00" not in launch        # not the host's own allocation
    assert seen["busy"], "the run held no claim on the node while the measurements ran"
    assert run.on_granted_node and zm.summarize(result)[0]
    assert not _busy(cluster), "the claim was not given back when the measurements ended"
    assert cluster.sbatch_calls() == []                                              # and no node of its own was asked for


def test_cancelling_while_the_measurements_run_gives_the_claim_back(cluster, monkeypatch):
    _grant(cluster)
    holder: list[zm.MeasureRun] = []
    _patch_transport(monkeypatch, cluster, on_stream=lambda: holder[0].cancel())
    run = zm.MeasureRun(NODE_HOST, ["m2"], granted_node=True)
    holder.append(run)
    result = run.run(lambda _line: None)
    assert _Popen.seen[0]["busy"] and result.returncode is None                      # it was running, and it was cancelled
    assert not _busy(cluster), "Cancel left the node marked busy for a run that is over"


def test_cancelling_a_wait_for_a_node_another_run_is_using_ends_it_without_a_claim_of_ours(cluster, monkeypatch):
    from services import remote_hold
    from services.remote_hold import claim_node

    _grant(cluster)
    other = claim_node(NODE_HOST, cluster, log_fn=lambda _m: None)           # another run holds the node
    monkeypatch.setattr(remote_hold, "HOLD_POLL_S", 0.05)
    _patch_transport(monkeypatch, cluster)
    monkeypatch.setattr(zm.subprocess, "Popen", lambda *_a, **_kw: pytest.fail("launched without the node"))
    run = zm.MeasureRun(NODE_HOST, ["m2"], granted_node=True)
    out: list[zm.MeasureResult] = []
    lines: list[str] = []
    worker = threading.Thread(target=lambda: out.append(run.run(lines.append)), daemon=True)
    worker.start()
    deadline = time.time() + 10
    while not any("busy with another run" in ln for ln in lines) and time.time() < deadline:
        time.sleep(0.02)
    run.cancel()
    worker.join(10)
    assert not worker.is_alive(), "Cancel did not end the wait for the node"
    assert "could not be used" in out[0].error and "stopped" in out[0].error
    assert _busy(cluster)                              # still the other run's marker, not released by this one
    other.release()
    assert not _busy(cluster)


def test_a_host_with_no_granted_node_is_launched_on_with_its_own_scheduler_command_as_before(cluster, monkeypatch):
    _patch_transport(monkeypatch, cluster)
    run = zm.MeasureRun(NODE_HOST, ["m2"], granted_node=True)
    expected = _unpacked(zm.MeasureRun(NODE_HOST, ["m2"]).argv)
    run.run(lambda _line: None)
    (seen,) = _Popen.seen
    launch = _unpacked(seen["argv"])
    assert "srun --partition=gpu --gres=gpu:1 --cpus-per-task=8 --time=4:00:00" in launch
    assert "--jobid" not in launch and "--jobid" not in expected
    assert not run.on_granted_node and not seen["busy"] and not _busy(cluster)


def test_the_window_runs_the_measurements_on_the_granted_node_and_says_so(qtbot, cluster, monkeypatch):
    pytest.importorskip("PySide6")
    from analyze.zstack_measure_dialog import ZStackMeasureDialog

    _grant(cluster)
    holder: list[ZStackMeasureDialog] = []
    shown: list[str] = []
    _patch_transport(monkeypatch, cluster, on_stream=lambda: shown.append(holder[0]._run.on_granted_node))
    dlg = ZStackMeasureDialog(None, NODE_HOST)
    qtbot.addWidget(dlg)
    holder.append(dlg)
    dlg._run_btn.click()
    qtbot.waitUntil(lambda: dlg._state.has_result, timeout=10000)

    (seen,) = _Popen.seen
    assert "--jobid=4001" in _unpacked(seen["argv"]) and seen["busy"]
    assert shown == [True]
    dlg._started = time.monotonic()
    dlg._tick()
    assert dlg._status_lbl.text() == "Running on gpu (granted node)… 0:00"
    assert not _busy(cluster)
