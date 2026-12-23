#!/usr/bin/env python3
"""Print how long a run ``scripts/test.sh`` is about to start is likely to take, from the runs it has recorded.

    python scripts/run_estimate.py --lane fast --workers 2 [--files-from LIST] [-- <pytest arguments>]

A recorded run (``tests/_results_log.py``) holds its start, worker count and number of tests, and its ``.results``
file was last written when it ended, so each finished run gives a cost in worker-seconds per test. The estimate is
the median cost of this lane's newest runs, at this worker count when any exist and scaled from other counts when
none does, times the number of tests about to run: the tests of the files listed or named (counted from recorded
``.collected`` files), else the most any recent run of the lane collected. ``-k`` and ``-m`` filters are not
counted. It reads only the head and tail of each record, so it stays well under a second, and it never fails a run:
every outcome is a line on stderr and exit status 0.
"""
from __future__ import annotations

import argparse
import calendar
import os
import re
import statistics
import sys
import time
from collections import Counter
from pathlib import Path

LONG_S = 45 * 60
_RUNS_USED = 10       # finished runs the cost is taken from
_RUNS_SCANNED = 40    # newest records of the lane looked at
_LISTS_READ = 20      # .collected files read to count the tests of named files
_NAME = re.compile(r"^(?P<lane>.+)-(?:[0-9a-f]+|none)-(?P<when>\d{8}T\d{6}Z)\.results$")


def results_dir() -> Path:
    return Path(os.environ.get("ALLWELL_TEST_RESULTS_DIR")
                or Path(os.environ.get("TMPDIR") or "/tmp") / "allwell-test-reports")


def records(directory: Path) -> list[tuple[str, str, Path]]:
    """``(when, lane, path)`` of every recorded run, newest first."""
    try:
        names = os.listdir(directory)
    except OSError:
        return []
    found = [(m["when"], m["lane"], directory / name) for name in names if (m := _NAME.match(name))]
    return sorted(found, reverse=True)


def read_ends(path: Path) -> tuple[dict, int | None, int | None, float]:
    """A record's header, collected count, exit status (``None`` while unfinished) and last write time."""
    with open(path, "rb") as handle:
        head = handle.read(4096).decode("utf-8", "replace")
        size = handle.seek(0, os.SEEK_END)
        handle.seek(max(0, size - 200))
        tail = handle.read().decode("utf-8", "replace")
    header = dict(re.findall(r"(\w+)=(\S+)", head.split("\n", 1)[0]))
    collected = re.search(r"^# collected (\d+)$", head, re.M)
    finished = re.search(r"^# finished exitstatus=(\d+)$", tail, re.M)
    return (header, int(collected[1]) if collected else None,
            int(finished[1]) if finished else None, path.stat().st_mtime)


def tests_in(files: list[str], found: list[tuple[str, str, Path]]) -> float | None:
    """How many tests *files* (paths, or ``path::test`` ids) hold, from the newest ``.collected`` lists; a file no
    list holds counts as the average of those that are. ``None`` when no list holds any of them."""
    wanted = {f for f in files if "::" not in f}
    counts: dict[str, int] = {}
    read = 0
    for _when, _lane, path in found:
        if not wanted - counts.keys() or read >= _LISTS_READ:
            break
        try:
            ids = path.with_suffix(".collected").read_text(encoding="utf-8").splitlines()
        except OSError:
            continue
        read += 1
        for file, n in Counter(i.split("::", 1)[0] for i in ids).items():
            if file in wanted:
                counts.setdefault(file, n)
    single = len(files) - len(wanted)
    if wanted and not counts:
        return None
    average = sum(counts.values()) / len(counts) if counts else 0
    return single + sum(counts.get(f, average) for f in wanted)


def estimate(lane: str, workers: int, files: list[str] | None, directory: Path) -> list[str]:
    """The lines to print for a run of *lane* on *workers* workers; *files* ``None`` means the whole lane."""
    found = records(directory)
    costs: list[tuple[int, float]] = []       # (workers, worker-seconds per test)
    whole = 0
    for _when, _lane, path in [r for r in found if r[1] == lane][:_RUNS_SCANNED]:
        try:
            header, collected, status, ended = read_ends(path)
            whole = max(whole, collected or 0)
            used = int(header["workers"])
            took = ended - calendar.timegm(time.strptime(header["started"], "%Y-%m-%dT%H:%M:%SZ"))
        except (OSError, KeyError, ValueError):
            continue
        if status in (0, 1) and collected and used > 0 and took > 0:
            costs.append((used, took * used / collected))
    same = [c for c in costs if c[0] == workers][:_RUNS_USED]
    taken = same or costs[:_RUNS_USED]
    tests = None if not taken else whole if files is None else tests_in(files, found)
    if not tests:
        return ["no recorded runs to estimate from"]
    seconds = statistics.median(cost for _, cost in taken) * tests / workers
    runs = f"{len(taken)} recorded run{'s' if len(taken) > 1 else ''} of this lane"
    at = f"{workers} worker{'s' if workers > 1 else ''}"
    basis = f"from {runs} at {at}" if same else f"from {runs} at other worker counts, scaled to {at}"
    lines = [f"Expected about {max(1, round(seconds / 60))} min ({basis})"]
    if seconds > LONG_S:
        lines.append("That is over 45 minutes: name fewer test files, or use more workers (ALLWELL_TEST_WORKERS).")
    return lines


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--lane", required=True)
    parser.add_argument("--workers", type=int, default=1)
    parser.add_argument("--files-from", help="a file listing the selected test files, one per line")
    parser.add_argument("rest", nargs="*", help="the pytest arguments, for any test files they name")
    args = parser.parse_args(argv)
    try:
        if args.files_from:
            files = Path(args.files_from).read_text(encoding="utf-8").split()
        else:
            files = [a for a in args.rest if not a.startswith("-") and (a.startswith("tests/") or ".py" in a)] or None
        lines = estimate(args.lane, max(1, args.workers), files, results_dir())
    except Exception as exc:  # noqa: BLE001 — an estimate must never stop a run
        lines = [f"no estimate ({type(exc).__name__}: {exc})"]
    for line in lines:
        print(f"scripts/test.sh: {line}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
