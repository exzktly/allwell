"""``scripts/fleet_status.py`` prints the status table from what is on disk: worktrees, run records, the gate, backups.

Each fixture is one where a wrong reading gives a different answer: a hung run beside a running one, a dirty worktree
beside a clean one, a lane whose older run failed and whose newest passed, a slot held beside slots merely created.
"""
from __future__ import annotations

import fcntl
import os
import re
import subprocess
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import fleet_status as fs  # noqa: E402

NOW = 1_800_000_000          # 2027-01-15 08:00:00 UTC, midnight in Los Angeles


def _git(root: Path, *args: str, when: int = NOW) -> None:
    env = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t",
           "GIT_COMMITTER_EMAIL": "t@t", "GIT_COMMITTER_DATE": f"{when} +0000", "GIT_AUTHOR_DATE": f"{when} +0000"}
    subprocess.run(["git", *args], cwd=root, env=env, capture_output=True, check=True)


@pytest.fixture
def repo(tmp_path):
    root = tmp_path / "repo"
    root.mkdir()
    (root / "a.txt").write_text("a\n")
    (root / ".gitignore").write_text(".claude/\n")
    _git(root, "init", "-q", "-b", "main")
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", "base", when=NOW - 3 * 3600)
    return root


def _record(directory: Path, lane: str, *, started: int, last: int, collected: int | None, outcomes=(),
            finished: int | None = None, commit: str = "abc1234", dirty: int = 0, pid: int = 77) -> None:
    directory.mkdir(exist_ok=True)
    stamp = time.gmtime(started)
    path = directory / f"{lane}-{commit}-{time.strftime('%Y%m%dT%H%M%SZ', stamp)}.results"
    lines = [f"# lane={lane} commit={commit} dirty={dirty} workers=2 pid={pid} "
             f"started={time.strftime('%Y-%m-%dT%H:%M:%SZ', stamp)}"]
    lines += [f"# collected {collected}"] if collected is not None else []
    lines += [f"{outcome}\ttests/test_x.py::test_{i}" for i, outcome in enumerate(outcomes)]
    lines += [f"# finished exitstatus={finished}"] if finished is not None else []
    path.write_text("\n".join(lines) + "\n")
    os.utime(path, (last, last))


def _report(repo: Path, tmp_path: Path, *, alive=(), booted: float | None = None) -> list[str]:
    return fs.report(repo, now=NOW, results=tmp_path / "results", gate_dir=tmp_path / "gate", booted=booted,
                     alive_fn=lambda run: run.lane in alive)


def _row(lines: list[str], name: str) -> list[str]:
    found = [line for line in lines if line.startswith(f"| {name} |")]
    assert len(found) == 1, lines
    return [cell.strip() for cell in found[0].strip("|").split("|")][1:]


def test_each_worktree_says_its_branch_age_and_what_is_uncommitted(repo, tmp_path, monkeypatch):
    monkeypatch.delenv("ALLWELL_STATUS_TZ", raising=False)
    trees = repo / ".claude" / "worktrees"
    for name in ("clean", "dirty"):
        _git(repo, "worktree", "add", "-q", "-b", f"row-{name}", str(trees / name))
    (trees / "dirty" / "b.txt").write_text("b\n")
    _git(trees / "dirty", "add", "-A")
    _git(trees / "dirty", "commit", "-q", "-m", "more", when=NOW - 600)
    (trees / "dirty" / "a.txt").write_text("changed\n")
    (trees / "dirty" / "new.txt").write_text("new\n")
    (trees / "a-file").write_text("not a worktree\n")
    (trees / "leftover").mkdir()
    head = subprocess.run(["git", "rev-parse", "--short", "row-dirty"], cwd=repo, capture_output=True,
                          text=True).stdout.strip()
    lines = _report(repo, tmp_path)
    assert lines[:3] == ["Status at 12:00 AM PST:", "", "| Row | Where it is | Next | Expected |"]
    assert _row(lines, "dirty") == [f"`row-dirty` at {head}, committed 10 min ago, 2 files uncommitted", "commit", "—"]
    where, following, _ = _row(lines, "clean")
    assert where.startswith("`row-clean` at ") and where.endswith(", committed 3 h ago, clean") and following == "—"
    assert _row(lines, "this checkout")[0].startswith("`main` at ")
    assert _row(lines, "leftover") == ["not a git checkout", "look at it by hand", "—"]
    assert not any("a-file" in line for line in lines)


def test_each_lanes_newest_run_says_where_it_is_and_what_is_next(repo, tmp_path):
    results = tmp_path / "results"
    # 10 of 40 in 20 minutes: the other 30 take an hour. A result a minute ago, so it is running.
    _record(results, "fast", started=NOW - 1200, last=NOW - 60, collected=40, outcomes=["passed"] * 10)
    # The same, but silent for 11 minutes.
    _record(results, "remote", started=NOW - 1200, last=NOW - 660, collected=40, outcomes=["passed"] * 10, pid=88)
    # An older run that failed, and the newest, which passed: the newest speaks.
    _record(results, "gl", started=NOW - 9000, last=NOW - 8000, collected=1, outcomes=["failed"], finished=1)
    _record(results, "gl", started=NOW - 7200, last=NOW - 7000, collected=1, outcomes=["passed"], finished=0)
    _record(results, "nanowell", started=NOW - 1200, last=NOW - 300, collected=6, dirty=1,
            outcomes=["passed", *["failed"] * 4, "error"], finished=1)
    _record(results, "ui", started=NOW - 13 * 3600, last=NOW - 13 * 3600, collected=1, outcomes=["failed"], finished=1)
    lines = _report(repo, tmp_path, alive={"fast", "remote"})
    assert _row(lines, "fast lane") == ["RUNNING at abc1234: 10 of 40 reported, 0 failed", "the run ends",
                                        "about 1:00 AM PST"]
    assert _row(lines, "remote lane") == ["HUNG at abc1234: 10 of 40 reported, 0 failed, last result 11 min ago",
                                          "stop pid 88", "—"]
    assert _row(lines, "gl lane") == ["DONE (passed) at abc1234: 1 of 1 reported, 0 failed, last result 116 min ago",
                                      "nothing: settled", "—"]
    assert _row(lines, "nanowell lane") == [
        "DONE (failed) at abc1234 (uncommitted changes): 6 of 6 reported, 5 failed (tests/test_x.py::test_1, "
        "tests/test_x.py::test_2, tests/test_x.py::test_3 and 2 more), last result 5 min ago", "fix the failures", "—"]
    assert not any(line.startswith("| ui lane") for line in lines), "a run from 13 hours ago is not in the table"


def test_a_run_that_ended_early_is_told_apart_by_the_containers_start(repo, tmp_path):
    results = tmp_path / "results"
    _record(results, "fast", started=NOW - 1200, last=NOW - 600, collected=4, outcomes=["passed"])
    _record(results, "remote", started=NOW - 200, last=NOW - 100, collected=None)
    lines = _report(repo, tmp_path, booted=NOW - 300)
    assert _row(lines, "fast lane")[0].startswith("KILLED BY RESTART at abc1234: 1 of 4 reported")
    assert _row(lines, "remote lane")[:2] == ["DIED at abc1234: not collected yet, last result 1 min ago",
                                              "finish it with ALLWELL_RESUME=1"]
    lines = _report(repo, tmp_path, alive={"remote"})
    assert _row(lines, "remote lane") == ["RUNNING at abc1234: not collected yet", "the run ends", "unknown"]


def test_the_gate_counts_the_slots_that_are_locked_not_the_files_that_exist(repo, tmp_path):
    assert "- Test gate: 0 of 4 slots held" in _report(repo, tmp_path)
    gate = tmp_path / "gate"
    gate.mkdir()
    files = [open(gate / f"slot{n}", "w") for n in (1, 2, 3)]
    try:
        for held in files[1:]:
            fcntl.flock(held, fcntl.LOCK_EX)
        assert "- Test gate: 2 of 4 slots held" in _report(repo, tmp_path)
        fcntl.flock(files[0], fcntl.LOCK_EX | fcntl.LOCK_NB)      # the probe kept no lock of its own
    finally:
        for held in files:
            held.close()


def test_the_gate_line_names_the_spare_slot_and_the_heavy_turn(repo, tmp_path):
    """``scripts/test.sh`` also locks ``spare`` (a light run beside a heavy one) and ``heavy`` (the heavy runs' turn).
    Wrong implementation: counting ``slot1``–``slot4`` alone, which read "0 of 4 slots held" while a run held the spare."""
    gate = tmp_path / "gate"
    gate.mkdir()
    files = {name: open(gate / name, "w") for name in ("slot1", "spare", "heavy")}
    try:
        fcntl.flock(files["spare"], fcntl.LOCK_EX)
        assert "- Test gate: 0 of 4 slots held, and the spare slot" in _report(repo, tmp_path)
        fcntl.flock(files["heavy"], fcntl.LOCK_EX)
        fcntl.flock(files["slot1"], fcntl.LOCK_EX)
        assert "- Test gate: 1 of 4 slots held, and the spare slot; a heavy run has its turn" in _report(repo, tmp_path)
    finally:
        for held in files.values():
            held.close()
    assert [ln for ln in _report(repo, tmp_path) if ln.startswith("- Test gate")] == ["- Test gate: 0 of 4 slots held"]


def test_the_backup_loops_last_pass_is_the_newest_wip_branch(repo, tmp_path):
    assert _report(repo, tmp_path)[-1] == "- Backup loop: last pass none: no wip/ branch pushed from here"
    for ref, minutes in (("wip/agent-a", 45), ("wip/test-reports", 7), ("main", 1)):
        _git(repo, "commit", "-q", "--allow-empty", "-m", ref, when=NOW - minutes * 60)
        _git(repo, "update-ref", f"refs/remotes/origin/{ref}", "HEAD")
    assert _report(repo, tmp_path)[-1] == "- Backup loop: last pass 7 min ago (origin/wip/test-reports)"


def test_the_command_prints_the_table_for_this_repository(tmp_path):
    env = {**os.environ, "ALLWELL_TEST_RESULTS_DIR": str(tmp_path), "ALLWELL_TEST_GATE_DIR": str(tmp_path)}
    done = subprocess.run([sys.executable, "scripts/fleet_status.py"], cwd=ROOT, env=env, capture_output=True, text=True,
                          check=True)
    assert "| this checkout | `" in done.stdout
    assert re.search(r"^- Disk: \d+ GB free$", done.stdout, re.M), done.stdout
    assert re.search(r"^- Memory: \d+\.\d GB free$", done.stdout, re.M), done.stdout
