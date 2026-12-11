"""A remote run keeps the user's ``cell_gating`` and the earlier Z setting, as a run on this computer does (row P14).

Reported (P9 review): the host's auto-threshold pass wrote a fresh ``cell_gating`` into the sidecar the fetch brings
home, and ``restore_user_blocks`` restored only blocks the fetched sidecar *lacked*, so a whole-plate remote run
dropped the user's typed thresholds, drawn gates and Z stamp, and re-estimated even under the same Z setting. A remote
run that changed the setting also left no ``z_previous``, so a focus cut saved on the earlier setting was not reset.

Every test drives the real ``FetchedOutputVerifier.verify`` (the end-of-run fetch), with the host's sidecar answered
through ``_rsync_optional`` and the transport offline, and reads the sidecar left in the output folder.

Wrong implementations these reject: restoring only absent blocks (the defect: the host's 250 replaces the typed 123);
keeping the local block whole (a stale automatic value survives a change of setting); re-estimating under the same
setting (the automatic 40 becomes 60 though nothing about the intensities changed); never writing ``z_previous``;
stamping when the setting did not change; stamping over a stamp already there.
"""

from __future__ import annotations

import json
import subprocess
import types
from pathlib import Path

import pytest

from services import remote_fetch
from services.remote_config import RemoteHost
from services.remote_run_state import LocalInputMode, _RemoteRun

pytestmark = pytest.mark.usefixtures("offline_transport")

MAX = {"handling": "max", "plane_index": None, "range_index": None, "step_every": 1}
MEAN = {"handling": "mean", "plane_index": None, "range_index": None, "step_every": 1}
PAGE0 = {"handling": None, "plane_index": None, "range_index": None, "step_every": 1}


def _z(handling, **kw):
    return {"handling": handling, "planes_total": 5, **kw}


def _auto(value, setting):
    return {"value": value, "z_setting": setting}


def _local(out: Path, *, z, gating, extra=None) -> Path:
    path = out / "pipeline_info.json"
    path.write_text(json.dumps({"z": z, "cell_gating": gating, **(extra or {})}))
    return path


def _fetch(out: Path, monkeypatch, host_sidecar: dict, lines=None) -> dict:
    """The end-of-run fetch of *host_sidecar* over whatever sidecar is in *out*; the sidecar it leaves."""
    run = _RemoteRun(run_id="r1", cache_key="k", remote_input_dir="/r/in", remote_output_dir="/r/out",
                     remote_pidfile="/r/pid", local_output_dir=out, local_input_mode=LocalInputMode.ZIP)
    cache = types.SimpleNamespace(_ssh_script=lambda *a, **k: subprocess.CompletedProcess([], 0, "", ""))
    verifier = remote_fetch.FetchedOutputVerifier(RemoteHost(name="t", ssh_alias="cluster"), run, cache, None)

    def _optional(src, dest, **kw):
        if str(src).endswith("pipeline_info.json"):
            Path(dest).write_text(json.dumps(host_sidecar))
            return True
        return False

    monkeypatch.setattr(verifier, "_rsync_optional", _optional)
    monkeypatch.setattr(remote_fetch, "pull_nanowell_results", lambda *a, **k: ())
    verifier.verify(True, log=(lines.append if lines is not None else (lambda _m: None)))
    return json.loads((out / "pipeline_info.json").read_text())


def _host(z, tfo, auto):
    """What the host wrote in an output folder that started empty: its block and its own auto-threshold pass."""
    return {"z": z, "cell_gating": {"thresh_frac_on": tfo, "thresh_frac_on_auto": auto}}


def test_the_reported_remote_run_keeps_the_typed_threshold_the_gate_and_the_stamp(tmp_path, monkeypatch):
    """P9's ``remote.py``: local gfp typed as 123 with a drawn gate, then a remote run on Max projection."""
    _local(tmp_path, z=_z(None), gating={"thresh_frac_on": {"gfp": 123.0, "rfp": 40.0},
                                         "fluor_gates": {"gfp": {"x": 1}}})
    info = _fetch(tmp_path, monkeypatch, _host(_z("max"), {"gfp": 250.0, "rfp": 60.0},
                                               {"gfp": _auto(250.0, MAX), "rfp": _auto(60.0, MAX)}))
    cg = info["cell_gating"]
    assert cg["thresh_frac_on"] == {"gfp": 123.0, "rfp": 40.0}      # the host's 250 and 60 did not replace them
    assert cg["fluor_gates"] == {"gfp": {"x": 1}}
    assert not (cg.get("thresh_frac_on_auto") or {}), "the host's records describe values that were not kept"
    assert cg["z_setting_at_save"] == PAGE0                       # set on page 0; the output now reads Max
    assert info["z_previous"] == PAGE0
    assert info["z"]["handling"] == "max"                         # the block still describes the host's run


def test_under_the_same_setting_user_values_and_the_automatic_value_are_kept(tmp_path, monkeypatch):
    _local(tmp_path, z=_z("max"), gating={"thresh_frac_on": {"gfp": 123.0, "rfp": 40.0},
                                          "thresh_frac_on_auto": {"rfp": _auto(40.0, MAX)},
                                          "thresh_count_on": {"gfp": 3}})
    info = _fetch(tmp_path, monkeypatch, _host(_z("max"), {"gfp": 250.0, "rfp": 60.0},
                                               {"gfp": _auto(250.0, MAX), "rfp": _auto(60.0, MAX)}))
    cg = info["cell_gating"]
    assert cg["thresh_frac_on"] == {"gfp": 123.0, "rfp": 40.0}      # automatic 40 kept, as a local run keeps it
    assert cg["thresh_frac_on_auto"] == {"rfp": _auto(40.0, MAX)}
    assert cg["thresh_count_on"] == {"gfp": 3}
    assert "z_setting_at_save" not in cg and "z_previous" not in info


def test_under_another_setting_user_values_are_stamped_and_automatic_ones_estimated_again(tmp_path, monkeypatch):
    _local(tmp_path, z=_z("mean"), gating={"thresh_frac_on": {"gfp": 123.0, "rfp": 40.0},
                                           "thresh_frac_on_auto": {"rfp": _auto(40.0, MEAN)},
                                           "scatter_gates": {"a": [1]}})
    lines: list[str] = []
    info = _fetch(tmp_path, monkeypatch,
                  _host(_z("max"), {"gfp": 250.0, "rfp": 60.0, "dapi": 9.0},
                        {"gfp": _auto(250.0, MAX), "rfp": _auto(60.0, MAX), "dapi": _auto(9.0, MAX)}), lines)
    cg = info["cell_gating"]
    assert cg["thresh_frac_on"] == {"gfp": 123.0, "rfp": 60.0, "dapi": 9.0}   # typed kept; automatic re-estimated
    assert cg["thresh_frac_on_auto"] == {"rfp": _auto(60.0, MAX), "dapi": _auto(9.0, MAX)}
    assert cg["scatter_gates"] == {"a": [1]}
    assert cg["z_setting_at_save"] == MEAN
    assert info["z_previous"] == MEAN
    assert any("kept the local cell_gating" in m for m in lines)


def test_a_stamp_already_there_is_not_overwritten_and_z_previous_is_carried_on_the_same_setting(tmp_path, monkeypatch):
    earlier = {"handling": "plane", "plane_index": 1, "range_index": None, "step_every": 1}
    _local(tmp_path, z=_z("max"), extra={"z_previous": earlier},
           gating={"thresh_frac_on": {"gfp": 123.0}, "z_setting_at_save": earlier})
    info = _fetch(tmp_path, monkeypatch, _host(_z("max"), {"gfp": 250.0}, {"gfp": _auto(250.0, MAX)}))
    assert info["cell_gating"]["z_setting_at_save"] == earlier
    assert info["cell_gating"]["thresh_frac_on"] == {"gfp": 123.0}
    assert info["z_previous"] == earlier                          # carried, as a local run on the same setting does

    _local(tmp_path, z=_z("mean"), gating={"thresh_frac_on": {"gfp": 123.0}, "z_setting_at_save": earlier})
    info = _fetch(tmp_path, monkeypatch, _host(_z("max"), {"gfp": 250.0}, {"gfp": _auto(250.0, MAX)}))
    assert info["cell_gating"]["z_setting_at_save"] == earlier    # the user's stamp stands over the changed setting
    assert info["z_previous"] == MEAN


def test_a_first_run_with_no_local_gating_keeps_the_hosts_estimates(tmp_path, monkeypatch):
    (tmp_path / "pipeline_info.json").write_text(json.dumps({"z": _z("max")}))
    info = _fetch(tmp_path, monkeypatch, _host(_z("max"), {"gfp": 250.0}, {"gfp": _auto(250.0, MAX)}))
    assert info["cell_gating"] == {"thresh_frac_on": {"gfp": 250.0}, "thresh_frac_on_auto": {"gfp": _auto(250.0, MAX)}}
    assert "z_previous" not in info


def test_a_local_block_with_only_automatic_values_takes_the_hosts_on_another_setting(tmp_path, monkeypatch):
    """Nothing is the user's, so nothing is stamped; the changed setting is still recorded."""
    _local(tmp_path, z=_z("mean"), gating={"thresh_frac_on": {"rfp": 40.0}, "thresh_frac_on_auto": {"rfp": _auto(40.0, MEAN)}})
    info = _fetch(tmp_path, monkeypatch, _host(_z("max"), {"rfp": 60.0}, {"rfp": _auto(60.0, MAX)}))
    assert info["cell_gating"]["thresh_frac_on"] == {"rfp": 60.0}
    assert "z_setting_at_save" not in info["cell_gating"]
    assert info["z_previous"] == MEAN


def test_only_the_hosts_threshold_estimates_are_taken_and_no_other_key_fills_a_local_gap(tmp_path, monkeypatch):
    """A key absent locally means the default; the host must not fill it. Every local value wins over the host's."""
    _local(tmp_path, z=_z("max"), gating={"thresh_frac_on": {"gfp": 123.0}, "fluor_gates": {"gfp": {"x": 1}}})
    host = _host(_z("max"), {"gfp": 250.0, "rfp": 60.0}, {"gfp": _auto(250.0, MAX), "rfp": _auto(60.0, MAX)})
    host["cell_gating"].update({"fluor_gates": {"gfp": {"x": 9}, "rfp": {"x": 9}}, "thresh_count_on": {"gfp": 7},
                                "scatter_gates": {"h": [1]}, "z_setting_at_save": MEAN})
    cg = _fetch(tmp_path, monkeypatch, host)["cell_gating"]
    assert cg["fluor_gates"] == {"gfp": {"x": 1}}                   # the local value wins
    assert "thresh_count_on" not in cg and "scatter_gates" not in cg and "z_setting_at_save" not in cg
    assert cg["thresh_frac_on"] == {"gfp": 123.0, "rfp": 60.0}      # the estimate for a channel the user has none for
