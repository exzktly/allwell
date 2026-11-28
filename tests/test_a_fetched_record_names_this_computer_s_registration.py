"""A remote nanowell run's fetched ``pipeline_info.json`` names this computer's Reuse registration folder, not the host's.

Reported: after setting anchors and choosing *Re-run anchored wells…*, the run looked for a ``reg`` folder to reuse
registration from that did not exist. A remote nanowell run is given ``--nanowell_registration_from <run_dir>/reg`` —
the host's copy of this computer's grid records (``services.remote_registration``) — and the host's sidecar records
its own ``vars(args)``, so the dataset's record named that host folder, with ``nanowell_registration_carried`` or
``nanowell_registration_identity`` beside it. The re-run restores the record into the Analyze form, which put the
host's path into *Reuse registration from* and refused the run: "… is not a folder."

The fix has two halves, and these tests hold each:

* every time the sidecar is fetched (mid-run and at the end), ``localize_recorded_registration`` puts back the folder
  the person named here, or none, and resets the host-only flags — without changing the settings key, so no well
  looks stale for it;
* a dataset fetched before that, which still names the host's folder, restores an empty field and says why.

Wrong implementations these reject: leaving the host's path in the record (the defect); blanking a folder the person
named (the run would stop taking its located timepoints as they are); keeping ``carried`` / ``identity`` (the record
would still say the folder is the host's, and the settings key would be the host's view of it); rewriting a sidecar
that records a different folder from the one this run sent (another run's record); a fetch that never calls it; a
restore that blanks a folder a local run recorded.
"""

from __future__ import annotations

import json
import subprocess
import types
from pathlib import Path

import pytest

from pipeline.cli_args import build_parser
from services import remote_fetch
from services.remote_config import RemoteHost
from services.remote_registration import localize_recorded_registration, named_registration
from services.remote_runner import LocalInputMode, OutputFilter, RemoteRunner
from util.settings_digest import settings_key_for

HOST_REG = "~/.allwell-staging/runs/run-abc/reg"


def _local_argv(named: str | None = None) -> list[str]:
    argv = ["/py", "/pm.py", "--input_dir", "/plate/in", "--output_dir", "/plate/out", "--nanowell_format", "100um"]
    return argv + (["--nanowell_registration_from", named] if named else [])


def _host_opts(local_argv: list[str]) -> dict:
    """The ``execution_options`` the host's pipeline records: ``vars(args)`` of the argv the real rewrite builds."""
    runner = RemoteRunner(RemoteHost(name="t", ssh_alias="t"))
    runner._run = types.SimpleNamespace(registration_dir=HOST_REG)
    remote = runner._build_remote_argv(local_argv, "/r/in", "/r/out", OutputFilter.FULL, LocalInputMode.ZIP)
    start = next(i for i, a in enumerate(remote) if a.startswith("--"))
    return json.loads(json.dumps(vars(build_parser().parse_known_args(remote[start:])[0]), default=str))


def _sidecar(path: Path, opts: dict) -> Path:
    path.write_text(json.dumps({"schema": "x", "execution_options": opts}))
    return path


def _recorded(path: Path) -> dict:
    return json.loads(path.read_text())["execution_options"]


@pytest.mark.parametrize("named", [None, "/data/earlier_out"])
def test_the_record_names_this_computer_s_folder_and_keeps_the_settings_key(tmp_path, named):
    local = _local_argv(named)
    host = _host_opts(local)
    assert host["nanowell_registration_from"] == HOST_REG          # the host records its own copy: the report
    info = _sidecar(tmp_path / "pipeline_info.json", host)
    assert localize_recorded_registration(info, HOST_REG, named_registration(local))
    rec = _recorded(info)
    assert rec["nanowell_registration_from"] == named
    assert rec["nanowell_registration_carried"] is False
    assert rec["nanowell_registration_identity"] is None
    assert rec["nanowell_format"] == "100um"                        # nothing else in the record is touched
    # The record now states what a run of the same settings on this computer states, and keys the same.
    here = vars(build_parser().parse_known_args(local[2:])[0])
    assert rec["nanowell_registration_from"] == here["nanowell_registration_from"]
    assert settings_key_for(rec) == settings_key_for(host) == settings_key_for(here)


def test_a_record_of_another_folder_or_a_run_that_sent_none_is_left_alone(tmp_path):
    other = _host_opts(_local_argv())
    other["nanowell_registration_from"] = "~/.allwell-staging/runs/run-OTHER/reg"
    info = _sidecar(tmp_path / "pipeline_info.json", other)
    before = info.read_text()
    assert not localize_recorded_registration(info, HOST_REG, "")
    assert not localize_recorded_registration(info, "", "")
    assert info.read_text() == before


def _fake_rsync(monkeypatch, payload: dict) -> None:
    def _run(cmd, **kwargs):
        Path(cmd[-1]).write_text(json.dumps(payload))
        return subprocess.CompletedProcess(cmd, returncode=0)

    monkeypatch.setattr(remote_fetch, "_rsync_with_retry", _run)


def _fetcher(tmp_path, named: str):
    from unittest.mock import patch

    from services.remote_run_state import _RemoteRun

    run = _RemoteRun(run_id="run-abc", cache_key="k", remote_input_dir="/r/in", remote_output_dir="/r/out",
                     remote_pidfile="/r/pid", local_output_dir=tmp_path, local_input_mode=LocalInputMode.ZIP,
                     nanowell=True, registration_dir=HOST_REG, registration_named=named)
    with patch.object(remote_fetch.Fetcher, "_loop", lambda self: None):
        return remote_fetch.Fetcher(RemoteHost(name="t", ssh_alias="cluster"), run,
                                    output_filter=OutputFilter.FULL, log_fn=None)


def test_the_mid_run_sidecar_is_recorded_with_this_computer_s_folder(tmp_path, monkeypatch):
    _fake_rsync(monkeypatch, {"schema": "x", "execution_options": _host_opts(_local_argv("/data/earlier_out"))})
    f = _fetcher(tmp_path, "/data/earlier_out")
    assert f._pull_sidecar_once("cluster:/r/out/pipeline_info.json", tmp_path / "pipeline_info.json")
    assert _recorded(tmp_path / "pipeline_info.json")["nanowell_registration_from"] == "/data/earlier_out"


def test_the_end_of_run_sidecar_is_recorded_with_this_computer_s_folder(tmp_path, monkeypatch):
    payload = {"schema": "x", "execution_options": _host_opts(_local_argv())}
    run = _fetcher(tmp_path, "").run
    cache = types.SimpleNamespace(_ssh_script=lambda *a, **k: subprocess.CompletedProcess([], 0, "", ""))
    f = remote_fetch.FetchedOutputVerifier(RemoteHost(name="t", ssh_alias="cluster"), run, cache, None)

    def _optional(src, dest, **kw):
        if str(src).endswith("pipeline_info.json"):
            Path(dest).write_text(json.dumps(payload))
            return True
        return False

    monkeypatch.setattr(f, "_rsync_optional", _optional)
    monkeypatch.setattr(remote_fetch, "pull_nanowell_results", lambda *a, **k: ())
    f.verify(True, log=lambda m: None)
    rec = _recorded(tmp_path / "pipeline_info.json")
    assert rec["nanowell_registration_from"] is None and rec["nanowell_registration_carried"] is False


def test_both_prepare_paths_record_the_folder_named_here():
    """The single-shot and the batched prepare each set what the fetch puts back, beside the host folder it sent."""
    from tests._repo_scan import parse_source
    import ast

    for rel in ("services/remote_runner.py", "services/remote_process.py"):
        tree = parse_source(Path(__file__).resolve().parents[1] / rel)
        set_attrs = {t.attr for node in ast.walk(tree) if isinstance(node, ast.Assign)
                     for t in node.targets if isinstance(t, ast.Attribute)}
        assert {"registration_dir", "registration_named"} <= set_attrs, rel
