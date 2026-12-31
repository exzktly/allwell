"""Fixtures the remote-run tests share: the host they run against, a two-well plate, and a clean node registry.

The host names a cluster no test reaches: every transport goes through ``tests/_fake_remote.FakeRemote`` or the
``offline_transport`` fixture, never ``ssh`` (CLAUDE.md §2 rule 3).
"""

from __future__ import annotations

import zipfile

import pytest

from services import run_journal as J
from services.remote_config import RemoteHost

#: The wells of the :func:`plate` fixture's plate.
WELLS = ("A01", "B02")


@pytest.fixture
def host() -> RemoteHost:
    return RemoteHost(
        name="test", ssh_alias="test-host",
        remote_project_dir="~/allwell",
        remote_staging_dir="~/.allwell-staging",
        remote_python="/opt/python",
        cpu_only=False, extra_args=(),
        cache_budget_gb=10, measured_bandwidth_mbps=100.0,
    )


@pytest.fixture
def plate(tmp_path, monkeypatch):
    monkeypatch.setattr(J, "index_path", lambda: tmp_path / "index.json")
    inp, out = tmp_path / "in", tmp_path / "out"
    inp.mkdir()
    out.mkdir()
    for well in WELLS:
        with zipfile.ZipFile(inp / f"{well}.zip", "w") as zf:
            for fov in (1, 2):
                for ch in ("DAPI", "GFP"):
                    zf.writestr(f"e_{ch}_{well}_{fov}_T01.tif", b"x" * 64)
    return inp, out


@pytest.fixture(autouse=True)
def _fresh_registry():
    """Imported, this autouse fixture applies to the importing module: every test starts and ends with no node in
    ``services.remote_hold``'s registry, and none left beating."""
    from services import remote_hold

    remote_hold._NODES.clear()
    yield
    for node in remote_hold.live_nodes():
        node.stop_beating()
    remote_hold._NODES.clear()


def _pipeline_runner(host, stop_fetchers):
    import services.pipeline_runner as pr
    from services.remote_runner import RemoteRunner

    r = pr.PipelineRunner()
    r._run.remote = host
    r._run.remote_runner = RemoteRunner(host)
    stop_fetchers(r._run.remote_runner)
    r._run.journal_spec = {"opts": {}}
    return r
