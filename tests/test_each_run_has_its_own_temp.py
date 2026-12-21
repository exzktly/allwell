"""``scripts/test.sh`` gives every run a base temp directory of its own, named after the run's pid.

Left to pytest, every run in the container draws a numbered directory from one shared pool
(``/tmp/pytest-of-<user>/pytest-<N>``) and nothing says which run owns which. A worker that cleared ``pytest-15*`` and
``pytest-16*`` to free disk took a reviewer's every-page run's directory while that run was still going; it wrote into
deleted files and its result meant nothing. These tests drive the real script, collecting one tiny file, and read
where its run was told to keep its temp files and what it removed on the way in.
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]

#: A pid no process in a container has: Linux's pid_max defaults to 4,194,304 at most.
DEAD_PID = 4_194_399


def _run(tmp_path: Path, *extra: str) -> subprocess.CompletedProcess:
    env = {k: v for k, v in os.environ.items() if k != "PYTEST_CURRENT_TEST"}
    env.update(
        ALLWELL_TEST_TEMP_ROOT=str(tmp_path / "bt"),
        ALLWELL_TEST_RESULTS_DIR=str(tmp_path / "results"),
        ALLWELL_TEST_REPORT=str(tmp_path / "report.xml"),
        ALLWELL_TEST_WORKERS="0",
        ALLWELL_FULL_LANE="1",
        PATH=f"{Path(sys.executable).parent}{os.pathsep}{env.get('PATH', '')}",
    )
    return subprocess.run(
        ["bash", "scripts/test.sh", "tests/test_each_run_has_its_own_temp.py::test_a_marker_test", "-q", *extra],
        cwd=REPO, env=env, capture_output=True, text=True, timeout=120,
    )


def test_a_marker_test():
    """What the driven runs collect: it does nothing."""


def _named_temp(stderr: str) -> Path:
    match = re.search(r"scripts/test\.sh: temp -> (\S+) \(this run's own\)", stderr)
    assert match, f"the run named no temp directory of its own:\n{stderr}"
    return Path(match.group(1))


def test_a_run_is_told_its_own_temp_named_after_its_pid(tmp_path):
    proc = _run(tmp_path)
    assert proc.returncode == 0, proc.stderr + proc.stdout
    temp = _named_temp(proc.stderr)
    assert temp.parent == tmp_path / "bt"
    assert re.fullmatch(r"files-\d+", temp.name), temp.name
    assert temp.is_dir(), "pytest never used the directory it was given"


def test_finished_runs_are_cleared_down_to_three_and_a_live_run_s_is_left_alone(tmp_path):
    root = tmp_path / "bt"
    root.mkdir()
    dead = []
    for age in range(5):
        d = root / f"fast-{DEAD_PID + age}"
        d.mkdir()
        os.utime(d, (1_000_000 + age, 1_000_000 + age))
        dead.append(d)
    live = root / f"fast-{os.getpid()}"  # this test process is running, so this directory is a live run's
    live.mkdir()
    os.utime(live, (1, 1))  # the oldest of all: a rule that kept only the newest would remove it

    proc = _run(tmp_path)

    assert proc.returncode == 0, proc.stderr + proc.stdout
    assert live.is_dir(), "a running run's temp directory was removed"
    survivors = sorted(d.name for d in dead if d.exists())
    assert survivors == sorted(d.name for d in dead[2:]), survivors


def test_a_basetemp_of_the_caller_s_own_wins(tmp_path):
    mine = tmp_path / "mine"
    proc = _run(tmp_path, f"--basetemp={mine}")
    assert proc.returncode == 0, proc.stderr + proc.stdout
    assert "this run's own" not in proc.stderr
    assert mine.is_dir()
    assert not (tmp_path / "bt").exists() or not any((tmp_path / "bt").iterdir())
