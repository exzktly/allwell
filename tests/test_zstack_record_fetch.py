"""A remote fetch keeps the page-0 wells of wells the host did not measure (tracker row P3).

The host wrote its ``pipeline_info.json`` in a run folder that held only this run's wells, so its ``z`` block names
none of the wells this computer kept from a build that read page 0. They are put back, except the wells the run sent.
"""
from __future__ import annotations

import json
import subprocess
import threading
import types
from pathlib import Path

import pytest

from pipeline.zstack_record import merge_fetched_z_block, z_block_for_run
from services import remote_fetch
from services.remote_config import RemoteHost
from services.remote_run_state import _RemoteRun
from services.remote_runner import LocalInputMode

pytestmark = pytest.mark.usefixtures("offline_transport")


def _write(path: Path, info: dict) -> Path:
    path.write_text(json.dumps(info))
    return path


def test_the_remote_fetch_keeps_page0_wells_of_wells_it_did_not_run(tmp_path):
    prior = {"handling": None, "page0_wells": ["A01", "B01"]}
    path = _write(tmp_path / "pipeline_info.json", {"z": {"handling": "max", "page0_wells": []}})
    assert merge_fetched_z_block(path, prior, measured_wells=["B01"]) is True
    z = json.loads(path.read_text())["z"]
    assert z["page0_wells"] == ["A01"]               # B01 was measured by the host, so it is no longer page 0
    assert z["handling"] == "max"                    # the fetched block describes the run that just ran


def test_the_fetched_and_the_carried_wells_are_both_listed(tmp_path):
    path = _write(tmp_path / "pipeline_info.json", {"z": {"handling": "max", "page0_wells": ["C01"]}})
    prior = {"handling": None, "page0_wells": ["A01", "B01"]}
    assert merge_fetched_z_block(path, prior, measured_wells=["B01"]) is True
    assert json.loads(path.read_text())["z"]["page0_wells"] == ["A01", "C01"]


def test_a_prior_block_with_no_page0_wells_changes_nothing(tmp_path):
    path = _write(tmp_path / "pipeline_info.json", {"z": {"handling": "max", "page0_wells": []}})
    before = path.read_bytes()
    assert merge_fetched_z_block(path, {"handling": "max", "page0_wells": ["B01"]}, measured_wells=["B01"]) is False
    assert merge_fetched_z_block(path, {"handling": None}, measured_wells=[]) is False
    assert path.read_bytes() == before


def test_a_fetched_sidecar_without_a_block_gets_an_unset_one_not_the_earlier_handling(tmp_path):
    path = _write(tmp_path / "pipeline_info.json", {"schema": "host"})
    prior = {"handling": "mean", "plane_indices": [0, 1, 2], "planes_total": 3, "page0_wells": ["A01"]}
    assert merge_fetched_z_block(path, prior, measured_wells=[]) is True
    z = json.loads(path.read_text())["z"]
    assert z == z_block_for_run({}, planes_total=None, z_step_um=None) | {"page0_wells": ["A01"]}
    assert z["handling"] is None and z["plane_indices"] == []


def _verify(out: Path, pulled: dict, sent: set[str]) -> dict:
    run = _RemoteRun(run_id="r", cache_key="k", remote_input_dir="/r/in", remote_output_dir="/r/out",
                     remote_pidfile="/r/pid", local_output_dir=out, local_input_mode=LocalInputMode.ZIP,
                     expected_wells=set(sent))
    cache = types.SimpleNamespace(_ssh_script=lambda *a, **k: subprocess.CompletedProcess([], 0, "", ""))
    verifier = remote_fetch.FetchedOutputVerifier(RemoteHost(name="t", ssh_alias="cluster"), run, cache, threading.Event())

    def _optional(src, dest, **kw):
        if str(src).endswith("pipeline_info.json"):
            Path(dest).write_text(json.dumps(pulled))
            return True
        return False

    verifier._rsync_optional = _optional
    verifier._verify_local_manifest = lambda **k: []       # every sent well 'arrived': no retry reaches the host
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(remote_fetch, "pull_nanowell_results", lambda *a, **k: ())
        verifier.verify(True, log=lambda m: None)
    return json.loads((out / "pipeline_info.json").read_text())


def test_the_fetcher_s_verify_step_keeps_the_page0_wells_it_did_not_send(tmp_path):
    _write(tmp_path / "pipeline_info.json", {"schema": "local", "z": {"handling": None, "page0_wells": ["A01", "B01"]}})
    info = _verify(tmp_path, {"schema": "host", "z": {"handling": "max", "page0_wells": []}}, sent={"B01"})
    assert info["schema"] == "host", "the pulled file did not replace the local one"
    assert info["z"]["page0_wells"] == ["A01"], "A01 was not finished by the host and must stay a page-0 well"
    assert info["z"]["handling"] == "max"
