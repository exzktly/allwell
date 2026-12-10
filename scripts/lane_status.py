#!/usr/bin/env python3
"""Say what a test run is doing, from the files it leaves behind — and what is left to run when it did not finish.

``scripts/test.sh`` records every run (``tests/_results_log.py``): one ``<lane>-<commit>-<time>.results`` file per
run, a line per test as it lands, and a ``.mem`` file of memory samples beside it. This reads them, so that checking
on a run is one command rather than a judgement made by eye off a log — the judgement that went wrong here: a run
read as "41%, healthy" twenty minutes after its container had restarted and killed it, because nobody compared the
log's age with the clock.

    python scripts/lane_status.py [--lane fast] [--hung-after 10]
        The newest run (of that lane): its commit, how far it got, the failures by name, how long since its last
        result, whether its process is alive, the container's uptime, its last memory sample, and one verdict:

            DONE (passed)       exit 0     the run ended and nothing failed
            DONE (failed)       exit 1     the run ended with failures, named above it
            RUNNING             exit 10    alive, and a result arrived within --hung-after minutes
            HUNG                exit 11    alive, and no result for --hung-after minutes: stop it by its pid
            KILLED BY RESTART   exit 12    the container started after the run's last result: the run is gone
            DIED                exit 13    its process is gone without ending the run (killed, crashed, OOM)

        It also prints what every run at the same commit settled between them, which is the number to report
        ("17,240 passed across two runs at 39111c5").

    python scripts/lane_status.py --lane fast --unsettled
        The test files that still need to run for the current commit: those holding a test no run at this commit
        passed (it failed, or no run reached it), plus — when the newest run was at an earlier commit — the files the
        changes since can reach (``scripts/lane_needed.py <gate> --base <commit>``). One path per line, or ``ALL``.
        Exit 0 with files, 3 when nothing is unsettled, 2 when no run can be resumed from (none recorded, or none
        that got as far as collecting). ``ALLWELL_RESUME=1 scripts/test.sh [lane]`` runs exactly these.

The files live in ``${ALLWELL_TEST_RESULTS_DIR:-${TMPDIR:-/tmp}/allwell-test-reports}``. Qt-free, standard library
only.
"""

from __future__ import annotations

import argparse
import calendar
import os
import subprocess
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent

#: Outcomes that settle a test: a later run need not run it again at the same commit.
SETTLED = frozenset({"passed", "skipped", "xfailed", "xpassed"})
#: Outcomes that are failures, named in the status.
FAILED = frozenset({"failed", "error"})

EXIT = {"DONE (passed)": 0, "DONE (failed)": 1, "RUNNING": 10, "HUNG": 11, "KILLED BY RESTART": 12, "DIED": 13}
NOTHING_UNSETTLED = 3
NO_RUN = 2

#: The gate ``scripts/lane_needed.py`` answers for each lane's name in ``scripts/test.sh``.
GATES = {"fast": "fast", "no-ui": "fast", "ui": "fast", "nanowell": "nanowell-e2e",
         "nanowell-features": "nanowell-features", "remote": "remote"}


def results_dir() -> Path:
    return Path(os.environ.get("ALLWELL_TEST_RESULTS_DIR")
                or Path(os.environ.get("TMPDIR") or "/tmp") / "allwell-test-reports")


@dataclass
class Run:
    path: Path
    header: dict = field(default_factory=dict)
    collected: int | None = None
    outcomes: dict = field(default_factory=dict)       # node id -> its last outcome in this run
    finished: int | None = None                        # the exit status, once the run ended

    @property
    def lane(self) -> str:
        return self.header.get("lane", "")

    @property
    def commit(self) -> str:
        return self.header.get("commit", "")

    @property
    def dirty(self) -> bool:
        return self.header.get("dirty", "0") == "1"

    @property
    def started(self) -> float:
        try:
            return calendar.timegm(time.strptime(self.header.get("started", ""), "%Y-%m-%dT%H:%M:%SZ"))
        except ValueError:
            return self.path.stat().st_mtime

    @property
    def pid(self) -> int | None:
        try:
            return int(self.header.get("pid", ""))
        except ValueError:
            return None

    def collected_ids(self) -> list[str] | None:
        ids = self.path.with_suffix(".collected")
        return ids.read_text(encoding="utf-8").splitlines() if ids.exists() else None


def read_run(path: Path) -> Run:
    run = Run(path)
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        if line.startswith("# collected "):
            run.collected = int(line.split()[2])
        elif line.startswith("# finished exitstatus="):
            run.finished = int(line.split("=", 1)[1])
        elif line.startswith("# "):
            for word in line[2:].split():
                if "=" in word:
                    key, value = word.split("=", 1)
                    run.header.setdefault(key, value)
        elif "\t" in line:
            outcome, node = line.split("\t", 1)
            run.outcomes[node] = outcome
    return run


def runs(lane: str | None = None, directory: Path | None = None) -> list[Run]:
    """Every recorded run (of *lane*), oldest first."""
    found = [read_run(p) for p in (directory or results_dir()).glob("*.results")]
    found = [r for r in found if lane is None or r.lane == lane]
    return sorted(found, key=lambda r: (r.started, r.path.name))


def boot_time() -> float | None:
    """When this machine (container) last started, from ``/proc/uptime``; ``None`` where there is no ``/proc``."""
    try:
        return time.time() - float(Path("/proc/uptime").read_text().split()[0])
    except (OSError, ValueError, IndexError):
        return None


def pid_alive(pid: int | None, since: float, booted: float | None) -> bool:
    """Whether the run's process is still this run: alive, and not a pid reused after a restart."""
    if pid is None or (booted is not None and booted > since):
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    cmdline = Path(f"/proc/{pid}/cmdline")
    if cmdline.exists():
        return b"pytest" in cmdline.read_bytes()
    return True


def verdict(run: Run, *, now: float, booted: float | None, alive: bool, hung_after_s: float) -> str:
    last = run.path.stat().st_mtime
    if run.finished is not None:
        failed = any(o in FAILED for o in run.outcomes.values())
        return "DONE (failed)" if failed or run.finished not in (0, 5) else "DONE (passed)"
    if alive:
        return "HUNG" if now - last > hung_after_s else "RUNNING"
    if booted is not None and booted > last:
        return "KILLED BY RESTART"
    return "DIED"


def settled_at(commit: str, lane: str | None, directory: Path | None = None) -> tuple[dict, set]:
    """Across every clean run of *lane* at *commit*: each test's latest outcome, and every test any run collected."""
    latest: dict = {}
    collected: set = set()
    for run in runs(lane, directory):
        if run.commit != commit or run.dirty:
            continue
        latest.update(run.outcomes)
        collected.update(run.collected_ids() or ())
    return latest, collected


def _last_memory(run: Run) -> str:
    mem = run.path.with_suffix(".mem")
    if not mem.exists():
        return "no samples"
    lines = mem.read_text(encoding="utf-8", errors="replace").splitlines()
    return lines[-1] if lines else "no samples"


def _ago(seconds: float) -> str:
    seconds = max(0, int(seconds))
    return f"{seconds // 60} min {seconds % 60} s ago" if seconds >= 60 else f"{seconds} s ago"


def status(lane: str | None, hung_after_min: float, directory: Path | None = None) -> int:
    found = runs(lane, directory)
    if not found:
        print(f"no recorded run{f' of the {lane} lane' if lane else ''} in {directory or results_dir()}")
        return NO_RUN
    run = found[-1]
    now, booted = time.time(), boot_time()
    alive = pid_alive(run.pid, run.started, booted)
    word = verdict(run, now=now, booted=booted, alive=alive, hung_after_s=hung_after_min * 60)
    counts: dict = {}
    for outcome in run.outcomes.values():
        counts[outcome] = counts.get(outcome, 0) + 1
    reported = len(run.outcomes)
    of = f" of {run.collected:,} ({100 * reported // max(1, run.collected)}%)" if run.collected else " (not collected yet)"
    print(f"run:        {run.lane} lane at {run.commit}{' with uncommitted changes' if run.dirty else ''}, "
          f"started {time.strftime('%H:%M:%S', time.gmtime(run.started))} UTC, pid {run.pid} "
          f"{'alive' if alive else 'gone'}")
    print(f"progress:   {reported:,}{of} reported — "
          + (", ".join(f"{n:,} {o}" for o, n in sorted(counts.items())) or "nothing yet"))
    for node, outcome in run.outcomes.items():
        if outcome in FAILED:
            print(f"{outcome}:     {node}")
    print(f"last result: {_ago(now - run.path.stat().st_mtime)}")
    if booted is not None:
        print(f"container:  up {_ago(now - booted).replace(' ago', '')}")
    print(f"memory:     {_last_memory(run)}")
    latest, collected = settled_at(run.commit, run.lane, directory)
    if not run.dirty and len([r for r in found if r.commit == run.commit and not r.dirty]) > 1:
        passed = sum(1 for o in latest.values() if o in SETTLED)
        print(f"at {run.commit}: {passed:,} of {len(collected):,} settled across every run of this lane")
    print(f"results:    {run.path}")
    print(f"verdict:    {word}")
    return EXIT[word]


def _head() -> str:
    return subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=REPO, capture_output=True, text=True,
                          check=True).stdout.strip()


def _reached_since(lane: str, commit: str) -> list[str] | None:
    """The test files the changes since *commit* can reach in *lane*'s gate; ``None`` for all of them."""
    gate = GATES.get(lane)
    if gate is None:
        return None
    done = subprocess.run([sys.executable, "scripts/lane_needed.py", gate, "--base", commit, "--files"], cwd=REPO,
                          capture_output=True, text=True)
    if done.returncode == 3:
        return []
    if done.returncode != 0:
        return None
    files = [line.strip() for line in done.stdout.splitlines() if line.strip()]
    return None if files == ["ALL"] else files


def unsettled(lane: str, directory: Path | None = None, head: str | None = None) -> tuple[int, list[str]]:
    """``(exit code, files)`` for ``--unsettled``: files is ``["ALL"]`` when the whole lane must run."""
    head = head or _head()
    clean = [r for r in runs(lane, directory) if not r.dirty and r.collected_ids() is not None]
    if not clean:
        return NO_RUN, []
    at_head = [r for r in clean if r.commit == head]
    base = head if at_head else clean[-1].commit
    latest, collected = settled_at(base, lane, directory)
    left = {node for node in collected | set(latest) if latest.get(node) not in SETTLED}
    files = {node.split("::", 1)[0] for node in left}
    if base != head:
        reached = _reached_since(lane, base)
        if reached is None:
            return 0, ["ALL"]
        files.update(reached)
    if not files:
        return NOTHING_UNSETTLED, []
    return 0, sorted(files)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n", 1)[0])
    parser.add_argument("--lane", default=None, help="the lane's name in scripts/test.sh (fast, nanowell-features, …)")
    parser.add_argument("--hung-after", type=float, default=10.0, metavar="MIN",
                        help="minutes without a result after which a live run is called HUNG (default 10)")
    parser.add_argument("--unsettled", action="store_true",
                        help="print the test files still to run for the current commit")
    args = parser.parse_args(argv)
    if args.unsettled:
        if not args.lane:
            parser.error("--unsettled needs --lane")
        code, files = unsettled(args.lane)
        if code == NO_RUN:
            print(f"no run of the {args.lane} lane got as far as collecting its tests: nothing to resume from",
                  file=sys.stderr)
        for f in files:
            print(f)
        return code
    return status(args.lane, args.hung_after)


if __name__ == "__main__":
    sys.exit(main())
