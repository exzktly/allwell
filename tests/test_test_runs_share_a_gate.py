"""``scripts/test.sh`` holds a container-wide gate, so runs started side by side cannot run the container out of memory.

Several agents and a coordinator ran test lanes in one container at once; together they took it past its memory and
the kernel killed workers of runs that had done nothing wrong. The gate allows two runs at a time, a heavy run takes
both slots, and a run started by another run passes straight through. These tests drive the real script against a
gate directory of their own, holding its slot locks from this process to stand for other runs.
"""

from __future__ import annotations

import fcntl
import os
import subprocess
import sys
import time
from contextlib import contextmanager
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
MARKER = "tests/test_test_runs_share_a_gate.py::test_a_marker_test"


def test_a_marker_test():
    """What the driven runs collect: it does nothing."""


@contextmanager
def _holding(gate: Path, *slots: str):
    """Hold the named slot locks, as another run would."""
    gate.mkdir(parents=True, exist_ok=True)
    files = [open(gate / slot, "w") for slot in slots]
    try:
        for f in files:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield
    finally:
        for f in files:
            f.close()


def _start(tmp_path: Path, *extra: str, held: bool = False) -> subprocess.Popen:
    env = {k: v for k, v in os.environ.items()
           if k not in ("PYTEST_CURRENT_TEST", "ALLWELL_TEST_GATE_HELD", "ALLWELL_TEST_GATE")}
    env.update(
        ALLWELL_TEST_GATE_DIR=str(tmp_path / "gate"),
        ALLWELL_TEST_GATE_MIN_MB="0",
        ALLWELL_TEST_TEMP_ROOT=str(tmp_path / "bt"),
        ALLWELL_TEST_RESULTS_DIR=str(tmp_path / "results"),
        ALLWELL_TEST_REPORT=str(tmp_path / "report.xml"),
        ALLWELL_TEST_WORKERS="0",
        ALLWELL_FULL_LANE="1",
        PATH=f"{Path(sys.executable).parent}{os.pathsep}{env.get('PATH', '')}",
    )
    if held:
        env["ALLWELL_TEST_GATE_HELD"] = "1"
    return subprocess.Popen(["bash", "scripts/test.sh", MARKER, "-q", *extra], cwd=REPO, env=env,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)


def _finishes_within(proc: subprocess.Popen, seconds: float) -> bool:
    try:
        proc.wait(timeout=seconds)
        return True
    except subprocess.TimeoutExpired:
        return False


def _finish(proc: subprocess.Popen) -> str:
    out, err = proc.communicate(timeout=120)
    assert proc.returncode == 0, out + err
    return err


def test_a_light_run_takes_the_slot_another_run_left_free(tmp_path):
    with _holding(tmp_path / "gate", "slot1"):
        proc = _start(tmp_path)
        assert _finishes_within(proc, 60), "a light run waited although one slot was free"
    assert "test slot taken (light)" in _finish(proc)


def test_a_light_run_waits_while_both_slots_are_held(tmp_path):
    with _holding(tmp_path / "gate", "slot1", "slot2"):
        proc = _start(tmp_path)
        assert not _finishes_within(proc, 8), "a run started while two others held both slots"
    assert _finishes_within(proc, 60)
    err = _finish(proc)
    assert "waiting for a test slot" in err and "test slot taken (light)" in err, err


def test_a_heavy_run_waits_for_both_slots(tmp_path):
    with _holding(tmp_path / "gate", "slot2"):
        proc = _start(tmp_path, "-m", "")  # lets the slow full-app tests in: heavy
        assert not _finishes_within(proc, 8), "a heavy run started beside another run"
    assert _finishes_within(proc, 60)
    assert "test slot taken (heavy: both slots)" in _finish(proc)


def test_a_run_started_by_a_run_passes_straight_through(tmp_path):
    with _holding(tmp_path / "gate", "slot1", "slot2"):
        start = time.monotonic()
        proc = _start(tmp_path, held=True)
        assert _finishes_within(proc, 60), "a run inside a gated run waited for its parent's slot"
    err = _finish(proc)
    assert "test slot" not in err, err
    assert time.monotonic() - start < 60
