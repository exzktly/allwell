"""What ``RemoteRunner.spawn`` leaves behind for the rest of the run.

Row R4 of the remediation plan (deleted when its last row closed; ``git log --
_Docs/Markdowns/IMPLEMENTATION_REMEDIATION_PLAN.md`` recovers it) splits
``spawn`` into phases. Characterised by mutation first, against every test that
drives the remote client, and two of spawn's own outputs had no test at all —
each of these survived with the whole set green:

* the suspend request was armed on a full cache hit, where no pipeline is
  launched to read it, so Suspend was offered for a run that could only ignore
  it;
* the runner stopped keeping the ``Fetcher`` it handed to the process, so Stop
  tore down the ssh and left the per-well download running on its own thread.

Both are asserted on what a caller can see: ``can_request_suspend``, and the
``Fetcher`` the returned process reads from being the one ``cancel`` stops.
"""

from __future__ import annotations

import subprocess
from dataclasses import replace
from unittest.mock import MagicMock

import pytest

from services.remote_config import RemoteHost
from services.remote_fetch import Fetcher, FetchedOutputVerifier
from services.remote_runner import LocalInputMode, RemoteRunner, ZippedInput
from services.remote_upload import DatasetCache


def _host() -> RemoteHost:
    return RemoteHost(
        name="test", ssh_alias="test-host", remote_project_dir="~/allwell",
        remote_staging_dir="~/.allwell-staging", remote_python="/opt/python",
        cpu_only=False, extra_args=(), cache_budget_gb=10,
        measured_bandwidth_mbps=100.0, compute_launcher="")


def _spawn(monkeypatch, tmp_path, stop_fetchers, *, already_done: set[str], launcher: str = ""):
    key = "cachekey" + "0" * 24
    monkeypatch.setattr(DatasetCache, "_ssh_run",
                        lambda self, argv, *, check, **kw:
                        MagicMock(stdout="", returncode=0))
    monkeypatch.setattr(DatasetCache, "cache_key", lambda self, zipped: key)
    monkeypatch.setattr(DatasetCache, "ensure_uploaded",
                        lambda self, zipped, **kw: (key, 1234, 0.5))
    monkeypatch.setattr(DatasetCache, "gc", lambda self, budget, **kw: None)
    monkeypatch.setattr(RemoteRunner, "sync_required_files",
                        lambda self, **kw: None)
    monkeypatch.setattr(FetchedOutputVerifier, "_list_remote_completed_wells",
                        lambda self: set(already_done))
    # The pre-flight reads the remote through the one listing of finished (sealed) wells.
    from services import remote_finished_wells

    monkeypatch.setattr(remote_finished_wells, "list_remote_outputs", lambda cache, d: remote_finished_wells.RemoteOutputs(
        frozenset(already_done), frozenset(already_done)))

    def fake_popen(argv, **kw):
        m = MagicMock()
        m.stdout = iter(())
        m.wait.return_value = 0
        m.returncode = 0
        return m

    monkeypatch.setattr("subprocess.Popen", fake_popen)
    monkeypatch.setattr(
        "subprocess.run",
        lambda argv, **kw: subprocess.CompletedProcess(argv, 0, "", ""))

    zip_path = tmp_path / "A01.zip"
    zip_path.write_bytes(b"PK\x05\x06" + b"\0" * 18)
    zipped = ZippedInput(zip_dir=tmp_path, mode=LocalInputMode.ZIP,
                         well_zips=(zip_path,))
    runner = RemoteRunner(replace(_host(), compute_launcher=launcher))
    stop_fetchers(runner)
    proc = runner.spawn(zipped, tmp_path / "out",
                        ["python", "process_microscopy.py"],
                        output_filter=None, log_fn=lambda _m: None)
    return runner, proc


@pytest.mark.parametrize(("already_done", "suspendable"), [
    (set(), True),
    ({"A01"}, False),
])
def test_suspend_is_offered_only_when_a_pipeline_was_launched(
        monkeypatch, tmp_path, stop_fetchers, already_done, suspendable):
    """A full cache hit launches ``true`` instead of the pipeline: there is
    nothing on the host that would ever read a suspend request."""
    runner, _ = _spawn(monkeypatch, tmp_path, stop_fetchers,
                       already_done=already_done)
    assert runner.can_request_suspend is suspendable


def test_stop_cancels_the_downloads_the_process_is_feeding(
        monkeypatch, tmp_path, stop_fetchers):
    cancelled: list[Fetcher] = []
    real_cancel = Fetcher.cancel

    def spy(self):
        cancelled.append(self)
        real_cancel(self)

    monkeypatch.setattr(Fetcher, "cancel", spy)
    runner, proc = _spawn(monkeypatch, tmp_path, stop_fetchers,
                          already_done=set())
    runner.cancel(proc)
    assert cancelled, "Stop never reached the per-well downloads"
    assert cancelled[0] is proc._fetcher


@pytest.mark.parametrize("launcher", ["", "srun -p gpu"])
@pytest.mark.parametrize(("already_done", "submits"), [(set(), True), ({"A01"}, False)])
def test_a_full_cache_hit_submits_no_job_of_its_own(monkeypatch, tmp_path, stop_fetchers, launcher, already_done, submits):
    """What the end of the run reads before it calls a job closed, and what a Stop reads before it cancels one."""
    runner, _proc = _spawn(monkeypatch, tmp_path, stop_fetchers, already_done=already_done, launcher=launcher)
    assert runner.run.owns_remote_job is submits
