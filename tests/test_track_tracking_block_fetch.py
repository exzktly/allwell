"""A remote run that does not track keeps the plate's ``tracking`` block (tracker row C11, decision 16).

The host wrote its ``pipeline_info.json`` in a run folder that holds only this run's wells, so its own rewrite had no
earlier block to carry. ``FetchedOutputVerifier.verify`` pulls that file over the local one; the local block is read
before the pull and put back after it, as the user-side blocks are, for as long as a tracking record is here.
"""

from __future__ import annotations

import json
import subprocess
import types
from pathlib import Path

from services import remote_fetch
from services.remote_config import RemoteHost
from services.remote_run_state import _RemoteRun
from services.remote_runner import LocalInputMode

EARLIER = {"format_version": 1, "mode": "ilp", "model": "ctc", "drift_correction": False, "frame_interval_min": 12.5}


def _verify(tmp_path: Path, pulled: dict) -> dict:
    run = _RemoteRun(run_id="r", cache_key="k", remote_input_dir="/r/in", remote_output_dir="/r/out",
                     remote_pidfile="/r/pid", local_output_dir=tmp_path, local_input_mode=LocalInputMode.ZIP)
    cache = types.SimpleNamespace(_ssh_script=lambda *a, **k: subprocess.CompletedProcess([], 0, "", ""))
    verifier = remote_fetch.FetchedOutputVerifier(RemoteHost(name="t", ssh_alias="cluster"), run, cache, None)

    def _optional(src, dest, **kw):
        if str(src).endswith("pipeline_info.json"):
            Path(dest).write_text(json.dumps(pulled))
            return True
        return False

    verifier._rsync_optional = _optional
    import pytest

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(remote_fetch, "pull_nanowell_results", lambda *a, **k: ())
        verifier.verify(True, log=lambda m: None)
    return json.loads((tmp_path / "pipeline_info.json").read_text())


def _earlier_run(tmp_path: Path, *, record: bool) -> None:
    (tmp_path / "pipeline_info.json").write_text(json.dumps({"schema": "local", "tracking": EARLIER}))
    if record:
        (tmp_path / "tracks").mkdir()
        (tmp_path / "tracks" / "A01_record.json").write_text("{}")


def test_a_later_remote_run_without_tracking_keeps_the_block(tmp_path):
    _earlier_run(tmp_path, record=True)
    info = _verify(tmp_path, {"schema": "host"})
    assert info["schema"] == "host", "the pulled file did not replace the local one"
    assert info["tracking"] == EARLIER


def test_it_is_dropped_when_no_record_is_here(tmp_path):
    _earlier_run(tmp_path, record=False)
    info = _verify(tmp_path, {"schema": "host"})
    assert info["schema"] == "host" and "tracking" not in info


def test_a_remote_run_that_tracked_brings_its_own_block(tmp_path):
    _earlier_run(tmp_path, record=True)
    own = {"format_version": 1, "mode": "greedy", "model": "general_2d", "drift_correction": True,
           "frame_interval_min": None}
    assert _verify(tmp_path, {"schema": "host", "tracking": own})["tracking"] == own
