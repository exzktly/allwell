#!/usr/bin/env python3
"""Print the status table of a night of parallel work (CLAUDE.md §6.3 item 9), measured at the moment it is asked.

    python scripts/fleet_status.py [--since 12]

A check-in by hand read each worktree, each run's record, the gate, the disk and the backup branches one command at a
time, and each command re-read the coordinator's whole context. This is all of them in one. It prints:

* ``Status at <time>:``, in ``ALLWELL_STATUS_TZ`` (Pacific by default);
* a table with the columns **Row**, **Where it is**, **Next** and **Expected**: one row for this checkout and one for
  each worktree in ``.claude/worktrees/*`` (branch, head, the age of its last commit, how many files are uncommitted),
  then one for each lane's newest run started within ``--since`` hours (progress, failures, and the verdict of
  ``scripts/lane_status.py``). *Expected* is when a running lane ends at the rate it has kept so far;
* the machine: which of the test gate's slots are held, the free disk and memory, and the backup loop's last pass,
  which is the newest commit on a ``wip/`` branch this repository has pushed or fetched.

What a tracker row means, and when an agent's build will finish, no file on disk says: add those by hand. It changes
nothing, and exits 0 whatever it finds. Standard library only.
"""
from __future__ import annotations

import argparse
import fcntl
import os
import shutil
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "scripts"))
import lane_status  # noqa: E402

SLOTS = 4
_NEXT = {"RUNNING": "the run ends", "DONE (passed)": "nothing: settled", "DONE (failed)": "fix the failures",
         "KILLED BY RESTART": "finish it with ALLWELL_RESUME=1", "DIED": "finish it with ALLWELL_RESUME=1"}


def clock(when: float) -> str:
    zone = ZoneInfo(os.environ.get("ALLWELL_STATUS_TZ") or "America/Los_Angeles")
    return datetime.fromtimestamp(when, zone).strftime("%-I:%M %p %Z")


def age(seconds: float) -> str:
    minutes = max(0, int(seconds // 60))
    return f"{minutes} min" if minutes < 120 else f"{minutes // 60} h" if minutes < 2880 else f"{minutes // 1440} d"


def _git(root: Path, *args: str) -> str:
    done = subprocess.run(["git", *args], cwd=root, capture_output=True, text=True, encoding="utf-8",
                          errors="replace")
    return done.stdout.rstrip("\n") if done.returncode == 0 else ""


def worktree_row(path: Path, name: str, now: float) -> tuple[str, str, str, str]:
    head, _, committed = _git(path, "log", "-1", "--format=%h %ct").partition(" ")
    # Git answers for a plain folder in here too, with the checkout around it.
    if not head or not (path / ".git").exists():
        return name, "not a git checkout", "look at it by hand", "—"
    branch = _git(path, "branch", "--show-current") or "detached"
    changed = len(_git(path, "status", "--porcelain").splitlines())
    state = f"{changed} file{'s' if changed > 1 else ''} uncommitted" if changed else "clean"
    return (name, f"`{branch}` at {head}, committed {age(now - int(committed))} ago, {state}",
            "commit" if changed else "—", "—")


def run_row(run: lane_status.Run, now: float, booted: float | None, alive: bool) -> tuple[str, str, str, str]:
    word = lane_status.verdict(run, now=now, booted=booted, alive=alive, hung_after_s=600)
    reported, collected = len(run.outcomes), run.collected or 0
    failed = [node for node, outcome in run.outcomes.items() if outcome in lane_status.FAILED]
    where = f"{word} at {run.commit}{' (uncommitted changes)' if run.dirty else ''}: "
    where += f"{reported:,} of {collected:,} reported, {len(failed)} failed" if collected else "not collected yet"
    if failed:
        where += " (" + ", ".join(failed[:3]) + (f" and {len(failed) - 3} more" if len(failed) > 3 else "") + ")"
    if word != "RUNNING":
        where += f", last result {age(now - run.path.stat().st_mtime)} ago"
    expected = "—"
    if word == "RUNNING":
        left = max(0, collected - reported)
        expected = f"about {clock(now + (now - run.started) * left / reported)}" if reported and collected else "unknown"
    return f"{run.lane} lane", where, f"stop pid {run.pid}" if word == "HUNG" else _NEXT[word], expected


def _locked(path: Path) -> bool:
    """Whether another process holds a lock on *path*; a shared lock, taken and dropped at once, is the probe."""
    try:
        with open(path, encoding="utf-8") as handle:
            fcntl.flock(handle, fcntl.LOCK_SH | fcntl.LOCK_NB)
    except BlockingIOError:
        return True
    except FileNotFoundError:
        return False
    return False


def slots_held(gate_dir: Path) -> list[int]:
    """The gate's slots another process holds a lock on."""
    return [n for n in range(1, SLOTS + 1) if _locked(gate_dir / f"slot{n}")]


def gate_line(gate_dir: Path) -> str:
    """The test gate's line: the four slots, and the two locks beside them that ``scripts/test.sh`` also takes — the spare
    slot a light run takes beside a heavy one, and the heavy runs' turn. Counting the slots alone read "0 of 4 slots
    held" while a run held the spare (WEEKLY_REVIEW_DEC26_TRACKER.md H5)."""
    line = f"- Test gate: {len(slots_held(gate_dir))} of {SLOTS} slots held"
    if _locked(gate_dir / "spare"):
        line += ", and the spare slot"
    if _locked(gate_dir / "heavy"):
        line += "; a heavy run has its turn"
    return line


def last_backup(root: Path, now: float) -> str:
    newest = _git(root, "for-each-ref", "--sort=-committerdate", "--count=1",
                  "--format=%(committerdate:unix) %(refname:short)", "refs/remotes/origin/wip")
    when, _, ref = newest.partition(" ")
    return f"{age(now - int(when))} ago ({ref})" if ref else "none: no wip/ branch pushed from here"


def report(root: Path, *, now: float, results: Path, gate_dir: Path, since_h: float = 12, booted: float | None = None,
           alive_fn=None) -> list[str]:
    rows = [worktree_row(root, "this checkout", now)]
    rows += [worktree_row(p, p.name, now) for p in sorted((root / ".claude" / "worktrees").glob("*")) if p.is_dir()]
    newest = {run.lane: run for run in lane_status.runs(directory=results)}
    for run in newest.values():
        if now - run.started <= since_h * 3600:
            alive = alive_fn(run) if alive_fn else lane_status.pid_alive(run.pid, run.started, booted)
            rows.append(run_row(run, now, booted, alive))
    memory = "unknown"
    if Path("/proc/meminfo").exists():
        kb = next(ln for ln in Path("/proc/meminfo").read_text().splitlines() if ln.startswith("MemAvailable"))
        memory = f"{int(kb.split()[1]) / 1024 ** 2:.1f} GB free"
    return [f"Status at {clock(now)}:", "", "| Row | Where it is | Next | Expected |", "|---|---|---|---|",
            *("| " + " | ".join(cell.replace("|", "\\|") for cell in row) + " |" for row in rows), "",
            "Machine state:",
            gate_line(gate_dir),
            f"- Disk: {shutil.disk_usage(root).free / 1024 ** 3:.0f} GB free",
            f"- Memory: {memory}",
            f"- Backup loop: last pass {last_backup(root, now)}"]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--since", type=float, default=12, metavar="HOURS",
                        help="leave out runs started longer ago than this (default 12)")
    args = parser.parse_args(argv)
    gate_dir = os.environ.get("ALLWELL_TEST_GATE_DIR") or f"{os.environ.get('TMPDIR') or '/tmp'}/allwell-test-gate"
    print("\n".join(report(REPO, now=time.time(), results=lane_status.results_dir(), gate_dir=Path(gate_dir),
                           since_h=args.since, booted=lane_status.boot_time())))
    return 0


if __name__ == "__main__":
    sys.exit(main())
