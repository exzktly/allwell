"""Every test run is recorded as it goes, so a run that is killed still says what it settled and how it ended.

A run killed by a container restart writes no JUnit report and no summary, and its progress dots name no test. Each
time, the next run started over, the failure the dots had shown was never named, and a dead log was read as a live
run for twenty minutes. CLAUDE.md asked for ``-v`` and a memory log by hand and was not followed, three times in one
afternoon; so ``scripts/test.sh`` now records every run itself (``tests/_results_log.py``), ``scripts/lane_status.py``
reads the record and gives one verdict, and ``ALLWELL_RESUME=1 scripts/test.sh`` runs only what is left.

These drive the plugin in a real pytest subprocess — serially and under xdist, and killed mid-run — and the status
and resume logic over recorded runs whose answers differ: a run killed by a restart against one that died on its
own, a test failed in one run and passed in the next, a file no run reached.
"""

from __future__ import annotations

import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "scripts"))

import lane_status as ls  # noqa: E402

_TESTS = '''
import os, time, pytest

def test_passes():
    pass

def test_fails():
    assert False

@pytest.fixture
def broken():
    raise RuntimeError("setup")

def test_errors_in_setup(broken):
    pass

@pytest.mark.skip(reason="no")
def test_skipped():
    pass

def test_waits():
    if os.environ.get("WAIT_FOR_KILL"):
        time.sleep(60)
'''


def _run_pytest(where: Path, stem: Path, *extra, wait_for_kill=False, cloud=False, stderr=subprocess.DEVNULL):
    (where / "test_sample.py").write_text(_TESTS, encoding="utf-8")
    env = {k: v for k, v in os.environ.items() if not k.startswith(("PYTEST_", "ALLWELL_TEST"))}
    env.update(PYTHONPATH=str(REPO), ALLWELL_TEST_RESULTS=str(stem),
               ALLWELL_TEST_RESULTS_HEAD="lane=fast commit=abc1234 dirty=0")
    if wait_for_kill:
        env["WAIT_FOR_KILL"] = "1"
    env.pop("CLAUDE_CODE_REMOTE", None)
    if cloud:
        env["CLAUDE_CODE_REMOTE"] = "true"
    cmd = [sys.executable, "-m", "pytest", "-p", "tests._results_log", "-p", "no:cacheprovider", "-c", os.devnull,
           "--rootdir", str(where), "-q", str(where / "test_sample.py"), *extra]
    return subprocess.Popen(cmd, cwd=where, env=env, stdout=subprocess.DEVNULL, stderr=stderr, text=True)


def _lines(stem: Path) -> list[str]:
    return stem.with_suffix(".results").read_text(encoding="utf-8").splitlines()


@pytest.mark.parametrize("workers", [[], ["-n", "2"]], ids=["serial", "xdist"])
def test_every_outcome_is_recorded_with_the_run_s_head_and_end(tmp_path, workers):
    if workers:
        pytest.importorskip("xdist")
    stem = tmp_path / "out" / "fast-abc1234-1"
    assert _run_pytest(tmp_path, stem, *workers).wait(timeout=120) == 1
    lines = _lines(stem)
    assert lines[0].startswith("# lane=fast commit=abc1234 dirty=0 started=") and " pid=" in lines[0]
    assert "# collected 5" in lines and lines[-1] == "# finished exitstatus=1"
    outcomes = dict(line.split("\t")[::-1] for line in lines if "\t" in line)
    assert outcomes == {
        "test_sample.py::test_passes": "passed", "test_sample.py::test_fails": "failed",
        "test_sample.py::test_errors_in_setup": "error", "test_sample.py::test_skipped": "skipped",
        "test_sample.py::test_waits": "passed"}
    assert sorted(stem.with_suffix(".collected").read_text().split()) == sorted(outcomes)


def test_a_killed_run_keeps_what_it_settled_and_reads_as_died(tmp_path):
    """The case the whole record exists for: SIGKILL, as the out-of-memory killer or a restart delivers it."""
    stem = tmp_path / "out" / "fast-abc1234-1"
    proc = _run_pytest(tmp_path, stem, wait_for_kill=True)
    deadline = time.time() + 60
    while time.time() < deadline and not any("test_skipped" in line for line in _lines_or_empty(stem)):
        time.sleep(0.2)
    proc.send_signal(signal.SIGKILL)
    proc.wait(timeout=30)
    run = ls.read_run(stem.with_suffix(".results"))
    assert run.finished is None and run.outcomes["test_sample.py::test_passes"] == "passed"
    assert "test_sample.py::test_waits" not in run.outcomes
    assert ls.verdict(run, now=time.time(), booted=run.started - 3600, alive=False, hung_after_s=600) == "DIED"


def _lines_or_empty(stem: Path) -> list[str]:
    path = stem.with_suffix(".results")
    return path.read_text(encoding="utf-8").splitlines() if path.exists() else []


def _record(directory: Path, name: str, *, commit="abc1234", lane="fast", started="2026-01-01T10:00:00Z",
            outcomes=(), collected=None, finished=None, dirty=0, pid=999999) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"{name}.results"
    lines = [f"# lane={lane} commit={commit} dirty={dirty} started={started} pid={pid}"]
    if collected is not None:
        lines.append(f"# collected {len(collected)}")
        (directory / f"{name}.collected").write_text("".join(f"{c}\n" for c in collected))
    lines += [f"{o}\t{n}" for n, o in outcomes]
    if finished is not None:
        lines.append(f"# finished exitstatus={finished}")
    path.write_text("\n".join(lines) + "\n")
    return path


def test_the_verdict_tells_a_restart_from_a_death_and_a_hang_from_progress(tmp_path):
    """Wrong implementations: a dead run read as running because its file says nothing of an end (the misreading
    that cost twenty minutes), or a restart and a crash given one name — one is a finding, the other is not."""
    path = _record(tmp_path, "r", outcomes=[("tests/test_a.py::t", "passed")], collected=["tests/test_a.py::t", "x"])
    run = ls.read_run(path)
    last = path.stat().st_mtime
    assert ls.verdict(run, now=last + 30, booted=last + 10, alive=False, hung_after_s=600) == "KILLED BY RESTART"
    assert ls.verdict(run, now=last + 30, booted=last - 10, alive=False, hung_after_s=600) == "DIED"
    assert ls.verdict(run, now=last + 30, booted=last - 10, alive=True, hung_after_s=600) == "RUNNING"
    assert ls.verdict(run, now=last + 900, booted=last - 10, alive=True, hung_after_s=600) == "HUNG"
    # A pid from before the restart is not the run, whatever process holds that number now.
    assert not ls.pid_alive(os.getpid(), since=time.time() - 100, booted=time.time() - 50)
    done = ls.read_run(_record(tmp_path, "d", outcomes=[("a", "passed"), ("b", "failed")], finished=1))
    assert ls.verdict(done, now=0, booted=None, alive=False, hung_after_s=600) == "DONE (failed)"


def test_unsettled_is_what_no_run_at_this_commit_passed(tmp_path):
    """Two runs at one commit: the first killed after a failure, the second resumed and passing it. Wrong
    implementations: reading only the newest run (which never collected the first run's files), letting the first
    run's failure stand after the second passed it, or counting a dirty run's results as the commit's."""
    _record(tmp_path, "one", started="2026-01-01T10:00:00Z",
            collected=["tests/test_a.py::t1", "tests/test_a.py::t2", "tests/test_b.py::t", "tests/test_c.py::t"],
            outcomes=[("tests/test_a.py::t1", "passed"), ("tests/test_a.py::t2", "failed"),
                      ("tests/test_b.py::t", "passed")])
    code, files = ls.unsettled("fast", tmp_path, head="abc1234")
    assert (code, files) == (0, ["tests/test_a.py", "tests/test_c.py"])
    _record(tmp_path, "dirty", started="2026-01-01T10:30:00Z", dirty=1, collected=["tests/test_c.py::t"],
            outcomes=[("tests/test_c.py::t", "passed")], finished=0)
    _record(tmp_path, "two", started="2026-01-01T11:00:00Z", collected=["tests/test_a.py::t2"],
            outcomes=[("tests/test_a.py::t2", "passed")], finished=0)
    assert ls.unsettled("fast", tmp_path, head="abc1234") == (0, ["tests/test_c.py"])
    _record(tmp_path, "three", started="2026-01-01T12:00:00Z", collected=["tests/test_c.py::t"],
            outcomes=[("tests/test_c.py::t", "passed")], finished=0)
    assert ls.unsettled("fast", tmp_path, head="abc1234") == (ls.NOTHING_UNSETTLED, [])
    assert ls.unsettled("remote", tmp_path, head="abc1234") == (ls.NO_RUN, [])


def test_a_run_at_an_earlier_commit_adds_what_the_changes_since_reach(tmp_path, monkeypatch):
    _record(tmp_path, "old", commit="0ld0000", collected=["tests/test_a.py::t", "tests/test_b.py::t"],
            outcomes=[("tests/test_a.py::t", "passed")])
    monkeypatch.setattr(ls, "_reached_since", lambda lane, commit: ["tests/test_z.py"] if commit == "0ld0000" else None)
    assert ls.unsettled("fast", tmp_path, head="new1111") == (0, ["tests/test_b.py", "tests/test_z.py"])
    monkeypatch.setattr(ls, "_reached_since", lambda lane, commit: None)        # the change reaches the whole lane
    assert ls.unsettled("fast", tmp_path, head="new1111") == (0, ["ALL"])


def test_the_runner_records_every_run_and_offers_resume():
    """``scripts/test.sh`` is what makes the record unconditional: drop the plugin from its command, or the memory
    sampler, or the resume step, and nothing else fails — the next killed run is simply lost again."""
    script = (REPO / "scripts" / "test.sh").read_text(encoding="utf-8")
    assert '"${RESULTS[@]+"${RESULTS[@]}"}"' in script.split("exec python -m pytest", 1)[1]
    assert "RESULTS=(-p tests._results_log)" in script
    assert '>> "$stem.mem"' in script and "/proc/meminfo" in script
    assert "lane_status.py --lane \"$LANE_NAME\" --unsettled" in script


class _Clock:
    """A clock the watch reads, and a sleep that moves it on and lets the test change the records in between."""

    def __init__(self, start: float, step):
        self.now, self.step, self.calls = start, step, 0

    def __call__(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.now += seconds
        self.calls += 1
        self.step(self.calls, self.now)


def _stamp(t: float) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t))


def test_watch_follows_lanes_in_turn_and_names_each_failure_once(tmp_path):
    """Two lanes run one after the other; the first fails a test. Wrong implementations: a watch that ends when the
    first lane ends, one that reports an old run from before it began, or one that repeats a failure every poll."""
    start = time.time()
    _record(tmp_path, "old", started=_stamp(start - 3600), outcomes=[("tests/test_old.py::t", "failed")], finished=1)

    def step(calls, now):
        if calls == 1:
            _record(tmp_path, "fast", started=_stamp(now), collected=["tests/test_a.py::t", "tests/test_b.py::t"],
                    outcomes=[("tests/test_a.py::t", "failed")], pid=os.getpid())
        elif calls == 3:
            _record(tmp_path, "fast", started=_stamp(now - 60), collected=["tests/test_a.py::t", "tests/test_b.py::t"],
                    outcomes=[("tests/test_a.py::t", "failed"), ("tests/test_b.py::t", "passed")], finished=1)
        elif calls == 4:
            _record(tmp_path, "remote", lane="remote", started=_stamp(now), collected=["tests/test_r.py::t"],
                    outcomes=[("tests/test_r.py::t", "passed")], finished=0)

    clock = _Clock(start, step)
    lines: list[str] = []
    code = ls.watch(["fast", "remote"], directory=tmp_path, clock=clock, sleep=clock.sleep, out=lines.append,
                    poll_s=30, every_min=60, booted_fn=lambda: start - 86400,
                    alive_fn=lambda run: run.finished is None)
    assert code == 1
    assert [line for line in lines if "test_" in line] == ["fast: failed tests/test_a.py::t"]
    assert any(line.startswith("fast: DONE (failed)") for line in lines)
    assert any(line.startswith("remote: DONE (passed)") for line in lines)


def test_watch_stops_on_a_run_killed_by_a_restart_and_names_the_cloud_cause(tmp_path, monkeypatch):
    """The case the watch is for in a cloud session: the container restarted under the run. It stops at once with
    that verdict's exit code, and says what most likely killed it there and what to do."""
    start = time.time()
    monkeypatch.setenv("CLAUDE_CODE_REMOTE", "true")
    path = _record(tmp_path, "fast", started=_stamp(start), collected=["tests/test_a.py::t", "tests/test_b.py::t"],
                   outcomes=[("tests/test_a.py::t", "passed")], pid=os.getpid())
    os.utime(path, (start, start))
    clock = _Clock(start + 5, lambda calls, now: None)
    lines: list[str] = []
    code = ls.watch(["fast"], directory=tmp_path, clock=clock, sleep=clock.sleep, out=lines.append,
                    booted_fn=lambda: start + 2,              # the container booted after the run's last result
                    alive_fn=lambda run: False)
    assert code == ls.EXIT["KILLED BY RESTART"]
    assert lines[-2] == "fast: KILLED BY RESTART — 1 of 2 reported" and lines[-1] == ls.CLOUD_NOTE


def test_a_run_in_a_cloud_session_says_at_its_top_how_to_keep_it_alive(tmp_path):
    """Said where whoever starts a run reads, at the moment they start it — which is when the rule was forgotten."""
    from tests._results_log import CLOUD_REMINDER

    proc = _run_pytest(tmp_path, tmp_path / "out" / "a", cloud=True, stderr=subprocess.PIPE)
    _, err = proc.communicate(timeout=120)
    assert CLOUD_REMINDER.format(lane="fast") in err, err
    assert "lane_status.py --watch --every 25 --lane fast'" in err
    proc = _run_pytest(tmp_path, tmp_path / "out" / "b", stderr=subprocess.PIPE)
    _, err = proc.communicate(timeout=120)
    assert "cloud session" not in err
