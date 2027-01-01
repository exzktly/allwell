"""``scripts/test.sh`` holds a container-wide gate, so runs started side by side cannot run the container out of memory.

Several agents and a coordinator ran test lanes in one container at once; together they took it past its memory and
the kernel killed workers of runs that had done nothing wrong. The gate has four slots, a run takes one per xdist
worker (two for the every-page tour), and a run started by another run passes straight through. A heavy run (the whole
fast lane, or over 5,000 tests) waits for any other heavy run to end and then takes every free slot. These tests drive
the real script against a gate directory of their own, holding its locks from this process to stand for other runs;
the heavy ones run the whole lane of a stand-in repository that holds one test.
"""

from __future__ import annotations

import fcntl
import os
import shutil
import subprocess
import sys
import time
from contextlib import contextmanager
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "scripts"))
import run_estimate  # noqa: E402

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


def _start(tmp_path: Path, *extra: str, held: bool = False, workers: str = "0") -> subprocess.Popen:
    env = {k: v for k, v in os.environ.items()
           if k not in ("PYTEST_CURRENT_TEST", "ALLWELL_TEST_GATE_HELD", "ALLWELL_TEST_GATE")}
    env.update(
        ALLWELL_TEST_GATE_DIR=str(tmp_path / "gate"),
        ALLWELL_TEST_GATE_MIN_MB="0",
        ALLWELL_TEST_TEMP_ROOT=str(tmp_path / "bt"),
        ALLWELL_TEST_RESULTS_DIR=str(tmp_path / "results"),
        ALLWELL_TEST_REPORT=str(tmp_path / "report.xml"),
        ALLWELL_TEST_WORKERS=workers,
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


def test_a_one_worker_run_takes_the_slot_other_runs_left_free(tmp_path):
    with _holding(tmp_path / "gate", "slot1", "slot2", "slot3"):
        proc = _start(tmp_path)
        assert _finishes_within(proc, 60), "a one-worker run waited although a slot was free"
    assert "test slots taken (1 of 4;" in _finish(proc)


def test_a_run_waits_while_every_slot_is_held(tmp_path):
    with _holding(tmp_path / "gate", "slot1", "slot2", "slot3", "slot4"):
        proc = _start(tmp_path)
        assert not _finishes_within(proc, 8), "a run started while others held every slot"
    assert _finishes_within(proc, 60)
    err = _finish(proc)
    assert "waiting (light run): 0 of 4 slots free, and it needs 1. It will get 1 slot(s)" in err, err
    assert "test slots taken (1 of 4;" in err, err


def test_a_two_worker_run_waits_for_two_free_slots(tmp_path):
    with _holding(tmp_path / "gate", "slot1", "slot2", "slot3"):
        proc = _start(tmp_path, workers="2")
        assert not _finishes_within(proc, 8), "a two-worker run started with one slot free"
    assert _finishes_within(proc, 90)
    assert "test slots taken (2 of 4;" in _finish(proc)


def test_the_every_page_tour_takes_two_slots_on_one_worker(tmp_path):
    with _holding(tmp_path / "gate", "slot1", "slot2", "slot3"):
        proc = _start(tmp_path, "tests/test_every_page_renders.py", "--collect-only")
        assert not _finishes_within(proc, 8), "the page tour started with one slot free"
    assert _finishes_within(proc, 90)
    assert "test slots taken (2 of 4;" in _finish(proc)


def test_a_run_started_by_a_run_passes_straight_through(tmp_path):
    with _holding(tmp_path / "gate", "slot1", "slot2", "slot3", "slot4"):
        proc = _start(tmp_path, held=True)
        assert _finishes_within(proc, 60), "a run inside a gated run waited for its parent's slot"
    err = _finish(proc)
    assert "test slot" not in err, err


# ── heavy runs take turns, and every free slot ──────────────────────────────


@pytest.fixture
def standin(tmp_path):
    """A repository with the real scripts and one test, which waits for a file named ``go`` when one is asked for,
    and stand-ins for ``nproc`` (4) and for the read of the free memory (``FAKE_FREE_MB``)."""
    root = tmp_path / "repo"
    for rel in ("scripts/test.sh", "scripts/run_estimate.py", "tests/_lane_files.py", "tests/_results_log.py"):
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(REPO / rel, root / rel)
    (root / "pyproject.toml").write_text("[tool.pytest.ini_options]\nminversion = '7'\ntestpaths = ['tests']\n")
    (root / "tests" / "test_one.py").write_text(
        "import os, pathlib, time\n\n\ndef test_one():\n    go = os.environ.get('WAIT_FOR')\n"
        "    while go and not pathlib.Path(go).exists():\n        time.sleep(0.1)\n")
    tools = tmp_path / "bin"
    tools.mkdir()
    (tools / "nproc").write_text("#!/bin/sh\necho 4\n")
    (tools / "awk").write_text("#!/bin/sh\ncase \"$1\" in *MemAvailable*'print int'*) echo \"$FAKE_FREE_MB\" ;; "
                               f"*) exec {shutil.which('awk')} \"$@\" ;; esac\n")
    for tool in tools.iterdir():
        tool.chmod(0o755)
    return root


def _start_whole(root: Path, *args: str, workers: str | None = None, why: str | None = None, free_mb: int = 64_000,
                 wait_for: Path | None = None) -> subprocess.Popen:
    tmp_path = root.parent
    env = {k: v for k, v in os.environ.items()
           if k not in ("PYTEST_CURRENT_TEST", "ALLWELL_TEST_GATE_HELD", "ALLWELL_TEST_GATE", "ALLWELL_TEST_WORKERS",
                        "ALLWELL_TEST_WORKERS_WHY", "ALLWELL_TEST_GATE_MIN_MB", "ALLWELL_SHARD", "ALLWELL_TEST_REPORT", "ALLWELL_TEST_RESULTS")}
    env.update(ALLWELL_TEST_GATE_DIR=str(tmp_path / "gate"), ALLWELL_TEST_TEMP_ROOT=str(tmp_path / "bt"),
               ALLWELL_TEST_RESULTS_DIR=str(tmp_path / "results"), ALLWELL_FULL_LANE="1", FAKE_FREE_MB=str(free_mb),
               PATH=os.pathsep.join([str(tmp_path / "bin"), str(Path(sys.executable).parent), env.get("PATH", "")]))
    if workers is not None:
        env["ALLWELL_TEST_WORKERS"] = workers
    if why is not None:
        env["ALLWELL_TEST_WORKERS_WHY"] = why
    if wait_for is not None:
        env["WAIT_FOR"] = str(wait_for)
    return subprocess.Popen(["bash", "scripts/test.sh", *args, "-v"], cwd=root, env=env, stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, text=True)


def _ran(proc: subprocess.Popen) -> tuple[str, str]:
    """The run's worker count, as xdist printed it, and its stderr."""
    out, err = proc.communicate(timeout=120)
    assert proc.returncode == 0, out + err
    return next(line for line in out.splitlines() if " worker" in line and "[" in line).split(" [")[0], err


def _locked(path: Path) -> bool:
    try:
        with open(path) as handle:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except FileNotFoundError:
        return False
    except BlockingIOError:
        return True
    return False


def _until(condition, seconds: float = 60) -> bool:
    end = time.monotonic() + seconds
    while not condition():
        if time.monotonic() > end:
            return False
        time.sleep(0.1)
    return True


def test_a_heavy_run_alone_takes_every_slot_and_runs_a_worker_for_each(standin):
    workers, err = _ran(_start_whole(standin))
    assert workers == "4 workers" and "test slots taken (4 of 4; heavy run, 4 worker(s))" in err, (workers, err)
    record = next((standin.parent / "results").glob("*.results")).read_text()
    assert " workers=4 " in record.splitlines()[0]


def test_a_heavy_run_takes_the_slots_that_are_free(standin):
    with _holding(standin.parent / "gate", "slot2"):
        workers, err = _ran(_start_whole(standin))
    assert workers == "3 workers" and "test slots taken (3 of 4; heavy run, 3 worker(s))" in err, (workers, err)


def test_a_heavy_run_takes_no_more_slots_than_the_memory_allows(standin):
    # 4,000 MB kept free and 1,500 a slot: 9,900 MB holds three, and would hold four at 10,000.
    workers, err = _ran(_start_whole(standin, free_mb=9_900))
    assert workers == "3 workers" and "test slots taken (3 of 4;" in err, (workers, err)


def test_a_heavy_run_waits_rather_than_run_on_one_slot(standin):
    with _holding(standin.parent / "gate", "slot1", "slot2", "slot3"):
        proc = _start_whole(standin)
        assert not _finishes_within(proc, 8), "a heavy run started with one slot free"
    workers, err = _ran(proc)
    assert workers == "4 workers"
    assert ("waiting (heavy run): 1 of 4 slots free, and it needs 2. It will get every free slot, 2 to 4, with a "
            "worker for each") in err, err


@pytest.mark.parametrize("spelled, count", [(None, "2"), (None, "0"), (["-n", "3"], None), (["-n3"], None),
                                            (["--numprocesses=3"], None)])
def test_a_heavy_run_ignores_a_worker_count_set_by_hand_and_says_so(standin, spelled, count):
    workers, err = _ran(_start_whole(standin, *(spelled or []), workers=count))
    assert workers == "4 workers" and "test slots taken (4 of 4; heavy run, 4 worker(s))" in err, (workers, err)
    assert f"ignoring the worker count set by hand ({count or 3}): a heavy run takes every free slot" in err, err


def test_an_overruled_count_follows_the_slots_that_are_free(standin):
    with _holding(standin.parent / "gate", "slot2"):
        workers, err = _ran(_start_whole(standin, "-n", "1"))
    assert workers == "3 workers" and "test slots taken (3 of 4; heavy run, 3 worker(s))" in err, (workers, err)


def test_a_reason_keeps_the_worker_count_set_by_hand(standin):
    workers, err = _ran(_start_whole(standin, workers="2", why="the container is short of memory"))
    assert workers == "2 workers" and "test slots taken (2 of 4; heavy run, 2 worker(s))" in err, (workers, err)
    assert "2 worker(s), as set by hand: the container is short of memory" in err, err


def test_a_light_run_keeps_its_worker_count(standin):
    workers, err = _ran(_start_whole(standin, "tests/test_one.py", workers="2"))
    assert workers == "2 workers" and "ignoring" not in err, (workers, err)


@pytest.mark.parametrize("spelled", [["-n", "3"], ["-n3"], ["--numprocesses=3"], None])
def test_a_heavy_run_with_a_reason_for_its_count_waits_for_that_many_slots(standin, spelled):
    with _holding(standin.parent / "gate", "slot1", "slot2"):
        proc = _start_whole(standin, *(spelled or []), workers=None if spelled else "3", why="a test")
        said = next(line for line in proc.stderr if "waiting" in line or "slots taken" in line)
    assert said == ("scripts/test.sh: waiting (heavy run): 2 of 4 slots free, and it needs 3. It will get 3 slot(s)\n")
    workers, err = _ran(proc)
    assert workers == "3 workers" and "test slots taken (3 of 4; heavy run, 3 worker(s))" in err, (workers, err)


def test_two_heavy_runs_queue_and_a_light_one_runs_beside_them(standin):
    gate, go = standin.parent / "gate", standin.parent / "go"
    # One worker each, so three slots stay free and only the turn can hold the second one back.
    first = _start_whole(standin, workers="1", why="a test", wait_for=go)
    try:
        assert _until(lambda: _locked(gate / "slot1")), "the first heavy run never took its slot"
        second = _start_whole(standin, workers="1", why="a test")
        with _holding(gate, "slot2", "slot3", "slot4"):          # every slot taken: the light run has the spare
            workers, err = _ran(_start_whole(standin, "tests/test_one.py"))
        assert workers == "1 worker", workers
        assert "the spare test slot taken, beside a heavy run (light run, 1 worker(s))" in err, err
        assert not _finishes_within(second, 4), "two heavy runs overlapped"
        assert first.poll() is None
    finally:
        go.write_text("")
    _ran(first)
    assert not _locked(gate / "slot1") or _locked(gate / "heavy"), "a finished run still holds its slot"
    _workers, err = _ran(second)
    assert ("waiting (heavy run): another heavy run is going, and they run one at a time. It will get 1 slot(s)"
            in err), err


def test_a_finished_run_leaves_no_lock_behind(standin):
    _ran(_start_whole(standin))
    held = [name for name in ("heavy", "slot1", "slot2", "slot3", "slot4") if _locked(standin.parent / "gate" / name)]
    assert held == [], "the memory sampler, or anything else that outlives pytest, holds the gate"


def test_a_light_run_takes_one_slot_and_waits_when_no_heavy_run_is_going(standin):
    workers, err = _ran(_start_whole(standin, "tests/test_one.py"))
    assert workers == "1 worker" and "test slots taken (1 of 4; light run, 1 worker(s))" in err, (workers, err)
    (standin.parent / "gate" / "heavy").touch()           # left by an earlier heavy run, and held by nobody
    with _holding(standin.parent / "gate", "slot1", "slot2", "slot3", "slot4"):
        proc = _start_whole(standin, "tests/test_one.py")
        assert not _finishes_within(proc, 8), "a light run took the spare slot with no heavy run going"
    _ran(proc)


def _collected(directory: Path, lane: str, counts: dict[str, int]) -> None:
    stem = directory / f"{lane}-abc1234-20270101T000000Z"
    ids = [f"{file}::test_{i}" for file, n in counts.items() for i in range(n)]
    stem.with_suffix(".results").write_text(f"# lane={lane}\n# collected {len(ids)}\n")
    stem.with_suffix(".collected").write_text("\n".join(ids) + "\n")


def test_the_size_of_a_run_is_what_it_runs(tmp_path):
    def size(lane, files, *rest):
        return run_estimate.size(lane, files, list(rest), tmp_path)

    files = [f"tests/test_{i}.py" for i in range(10)]
    assert [size(lane, None) for lane in ("fast", "no-ui", "remote", "gl")] == ["heavy"] * 4
    assert size("fast", None, "--collect-only") == size("fast", None, "-k", "x") == size("fast", None, "-kx") == "ordinary"
    assert [size("files", files[:n]) for n in (1, 3, 4)] == ["light", "light", "ordinary"]
    assert size("files", [f"{files[0]}::test_{i}" for i in range(9)]) == "light"
    assert size("files", ["tests/"]) == "heavy"
    # What a change reaches of a lane is a lane too, past three files: 10 files here, which are ordinary when named.
    assert [size("nanowell", files), size("remote", files[:3]), size("files", files)] == ["heavy", "light", "ordinary"]
    # With nothing recorded, 13 tests a file: 384 files are 4,992 and 385 are 5,005.
    many = [f"tests/test_{i}.py" for i in range(385)]
    assert [size("files", many[:384]), size("files", many)] == ["ordinary", "heavy"]
    _collected(tmp_path, "fast", {f: 500 for f in files} | {"tests/test_big.py": 1})
    assert [size("files", files), size("files", [*files, "tests/test_big.py"])] == ["ordinary", "heavy"]


def test_a_size_that_cannot_be_worked_out_is_ordinary(tmp_path):
    done = subprocess.run([sys.executable, "scripts/run_estimate.py", "--size", "--lane", "fast", "--files-from",
                           str(tmp_path / "missing")], cwd=REPO, capture_output=True, text=True)
    assert (done.returncode, done.stdout) == (0, "ordinary\n")
