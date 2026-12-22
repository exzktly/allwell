"""A tracked run on this computer, from the real runner to the tracks on disk, and a Stop while the step links.

The real ``PipelineRunner`` starts the real pipeline as its own process over a small rendered plate
(``tests/_track_e2e``), whose interpreter runs the real tracking step with a stand-in linker. The check of the chosen
Python is patched to ready, because the stand-in has no weights.
"""

from __future__ import annotations

import json
import os
import signal
import time
from pathlib import Path

import pytest

from services import pipeline_runner as pr
from services import tracking_env
from tests import _track_e2e as e2e
from tests._track_env_stub import alive, gone

SCRIPT = Path(__file__).resolve().parent.parent / "process_microscopy.py"


@pytest.fixture(autouse=True)
def _the_check_answers_ready(monkeypatch):
    monkeypatch.setattr(tracking_env, "check_local_tracking",
                        lambda path, **kw: tracking_env.LocalTracking(path=path, weights={"general_2d": True}))


@pytest.fixture
def runners():
    """Runners whose pipeline, with its workers and step, is killed afterwards if it is still going."""
    made: list = []
    yield made
    for runner in made:
        proc = runner._proc
        if proc is not None and proc.poll() is None:
            os.killpg(proc.pid, signal.SIGKILL)
        if runner._thread is not None:
            runner._thread.join(30)


def _plate(tmp_path: Path) -> Path:
    plate = tmp_path / "plate"
    e2e.render_plate(plate / "in")
    return plate


def _start(runners, plate: Path, python: Path) -> pr.PipelineRunner:
    opts = {"raw": str(plate / "in"), "nuclear_token": "DAPI", "fluor_tokens": ["GFP"], "csv_prefix": "measurements",
            "filename_schema": "experiment:channel:well:fov:timepoint", "filename_sep": "_",
            "segmentation_method": "classical_threshold", "workers": 1, "run_check": False, "track": "greedy",
            "track_no_drift": True}
    runner = pr.PipelineRunner()
    runners.append(runner)
    runner.start(SCRIPT, opts, resolve_dirs=lambda _opts, _q: (plate / "in", plate / "out"),
                 local_track_python=str(python))
    return runner


def _finish(runner, within: float = 80.0) -> tuple[list[str], list[str]]:
    """``(log lines, kinds of the events)`` of a run that has ended."""
    runner._thread.join(within)
    assert not runner._thread.is_alive(), "the run did not end"
    events = []
    while not runner.log_q.empty():
        events.append(runner.log_q.get_nowait())
    return [p for k, p in events if k == "line"], [k for k, _ in events]


def test_a_local_run_from_the_runner_tracks_its_wells(tmp_path, runners):
    plate = _plate(tmp_path)
    python, _log = e2e.make_interpreter(tmp_path / "interpreter env")

    lines, kinds = _finish(_start(runners, plate, python))

    assert "done" in kinds and "error" not in kinds, "".join(lines)
    record = json.loads((plate / "out" / "tracks" / f"{e2e.WELL}_record.json").read_text())
    assert {e["status"] for e in record.get("fields", {}).values()} == {"tracked"}, "".join(lines)
    info = json.loads((plate / "out" / "pipeline_info.json").read_text())
    assert info["execution_options"]["track_python"] == ""
    for path in (p for p in (plate / "out").rglob("*") if p.is_file()):
        assert b"interpreter env" not in path.read_bytes(), path

    lines, kinds = _finish(_start(runners, plate, python))

    assert "done" in kinds and "error" not in kinds, "".join(lines)
    assert [line for line in lines if f"SKIP well {e2e.WELL}" in line], "".join(lines)
    assert not [line for line in lines if "not tracked" in line or "are not tracked" in line]


def test_stop_during_tracking_leaves_no_step_running(tmp_path, runners):
    plate = _plate(tmp_path)
    python, log = e2e.make_interpreter(tmp_path / "interpreter env", delay_s=120.0)
    runner = _start(runners, plate, python)
    pid_file = log / "step.pid"
    deadline = time.monotonic() + 60.0
    while not (pid_file.exists() and pid_file.read_text()):
        assert time.monotonic() < deadline and runner._thread.is_alive(), "the step never reached the linker"
        time.sleep(0.05)
    step = int(pid_file.read_text())
    assert alive(step)

    runner.stop()

    assert gone(step, within=15.0), "the step is still running 15 s after Stop"
    _finish(runner, within=30.0)
