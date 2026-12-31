"""A run on a Slurm connection asks for the node that is kept between runs (``services/remote_keep_node.py``), and the Run button does so
unless the connection says not to.

On the host of ``tests/test_a_failed_run_is_rerun_on_the_same_granted_node.py``: real files, real bash, a stand-in scheduler. Wrong
implementations these reject: a node that goes with the failed run, a second request beside a node that is there, a run lost because no
node could be kept, and a connection's setting that is shown and not read.
"""

from __future__ import annotations

import shutil
import threading
from pathlib import Path

import pytest

import services.pipeline_runner as pr
from services import remote_hold
from services.remote_config import RemoteHost, load_remotes, write_remote
from services.remote_keep_node import keep_a_node
from tests._hold_cluster import granted_files
from tests._remote_run_fixtures import _fresh_registry, plate  # noqa: F401
from tests.test_a_failed_run_is_rerun_on_the_same_granted_node import HOLD, _Remote, _run_once, host  # noqa: F401

pytestmark = pytest.mark.skipif(shutil.which("bash") is None, reason="needs bash")


@pytest.fixture
def remote(tmp_path, monkeypatch, host):  # noqa: F811
    """The host, on which a node asked for by a run is granted before the run looks for it."""
    monkeypatch.setattr(remote_hold, "HOLD_POLL_S", 0.05)
    it = _Remote(tmp_path, monkeypatch, host)
    (it.cluster.fake / "next_id").write_text(f"{HOLD}\n")

    def kept_and_granted(*a, **k):
        asked = len(it.cluster.sbatch_calls())
        keep_a_node(*a, **k)
        if len(it.cluster.sbatch_calls()) > asked:
            it.cluster.set_job(int(HOLD), "RUNNING", "None", "gpu-node-1")
            granted_files(it.cluster, host, job=int(HOLD))

    monkeypatch.setattr(pr, "keep_a_node", kept_and_granted)
    init = pr.PipelineRunner.__init__

    def keeping(self, *a, **k):
        init(self, *a, **k)
        self._run.keep_node = True
    monkeypatch.setattr(pr.PipelineRunner, "__init__", keeping)
    return it


def test_a_run_asks_for_a_node_that_stays_when_it_fails_and_the_next_goes_to_it(remote, plate, host, stop_fetchers):  # noqa: F811
    _r, first = _run_once(plate, host, stop_fetchers)
    assert "exited with code 1" in first
    assert f"requested for this run and kept when it ends or fails (job {HOLD})" in first
    _r, second = _run_once(plate, host, stop_fetchers)
    assert "exited with code" not in second and "requested for this run" not in second
    launches = [c for c in remote.commands if "srun" in c]
    assert len(launches) == 2 and all(f"--jobid={HOLD}" in c and "--partition" not in c for c in launches)
    assert len(remote.cluster.sbatch_calls()) == 1, "one node for both"
    assert HOLD not in [line.split()[-1] for line in remote.cluster.scancels()]
    node, = remote_hold.live_nodes()
    assert node.owned and node.job_id == HOLD, "it is this window's, to show, release and give back when it quits"
    node.release("the test is over")


def test_a_run_goes_on_when_no_node_can_be_kept_and_says_so(remote, monkeypatch, plate, host, stop_fetchers):  # noqa: F811
    def refused(self):
        raise remote_hold.HoldError("the scheduler refused the request: no such partition")

    monkeypatch.setattr(remote_hold.GrantedNode, "request", refused)
    _r, said = _run_once(plate, host, stop_fetchers)
    assert "WARN granted node: none could be kept (the scheduler refused the request: no such partition); this run asks" in said
    assert "--partition=gpu" in remote.commands[-1] and "--jobid" not in remote.commands[-1]


def test_a_host_without_a_scheduler_is_not_asked(host):  # noqa: F811
    said = []
    keep_a_node(RemoteHost(name="bench", ssh_alias="bench"), None, log_fn=said.append, stop_event=threading.Event())
    assert said == [] and remote_hold.live_nodes() == []


def test_the_choice_is_on_until_it_is_turned_off_and_is_kept(tmp_path, qtbot):
    pytest.importorskip("PySide6")
    from analyze.remote_dialog import RemoteFormDialog

    saved = tmp_path / "remotes.toml"
    write_remote(RemoteHost(name="hpc", ssh_alias="hpc", compute_launcher="srun -p gpu"), path=saved)
    assert load_remotes(saved)["hpc"].keep_node is True and "keep_node" not in saved.read_text()
    dialog = RemoteFormDialog(host=load_remotes(saved)["hpc"])
    qtbot.addWidget(dialog)
    assert dialog._keep_node_cb.isChecked() and dialog.result_host().keep_node is True
    dialog._keep_node_cb.click()
    write_remote(dialog.result_host(), path=saved)
    assert load_remotes(saved)["hpc"].keep_node is False
    again = RemoteFormDialog(host=load_remotes(saved)["hpc"])
    qtbot.addWidget(again)
    assert not again._keep_node_cb.isChecked()


@pytest.mark.parametrize("keep", [True, False, None])
def test_the_run_button_does_as_the_connection_says(keep, tmp_path, qtbot, monkeypatch):
    """Through ``start_run``, which the Run button, Resume and the job queue share. ``None`` is a run on this computer."""
    pytest.importorskip("PySide6")
    from analyze.tab import AnalyzeTab
    from services.run_spec import RunSpec

    (tmp_path / "in").mkdir()
    saved = None if keep is None else RemoteHost(name="hpc", ssh_alias="hpc", compute_launcher="srun -p gpu", keep_node=keep)
    monkeypatch.setattr(RunSpec, "resolve_remote", lambda self: saved)
    tab = AnalyzeTab()
    qtbot.addWidget(tab)
    given = []
    monkeypatch.setattr(type(tab._runner), "start", lambda self, *a, **k: given.append(k["keep_node"]))
    monkeypatch.setattr(type(tab), "_validate_run_request", lambda self: Path("pm.py"))
    spec = tab._collect_run_spec()
    spec.opts["raw"] = str(tmp_path / "in")
    assert tab.start_run(spec, pipeline=Path("pm.py")) is None
    assert given == [bool(keep)]
