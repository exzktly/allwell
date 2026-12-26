#!/usr/bin/env python3
"""Break each statement this branch adds, one at a time, and name the ones no test notices.

    python scripts/diff_mutants.py [paths …] [--base origin/main] [--max 40] [--timeout 120] [--jobs 3]

A test that passes on broken code tests nothing, and first reviews kept finding such tests by hand, one build round
each. This finds them before a row is reported. For every statement the branch adds to a Python file outside
``tests/`` (against where it left ``--base``, uncommitted and untracked work included) it makes one mutant:

* the condition of an ``if`` or ``while`` is negated;
* the value of a ``return`` becomes ``None``;
* any other simple statement is deleted (replaced by ``pass``).

It runs the fast-lane test files that a change to that statement's own definition can reach (``scripts/lane_needed.py``'s
rule, without the whole-tree guards it runs on every change), through ``scripts/test.sh`` so the container's test gate
applies, and stops at the first failure. Everything happens in temporary worktrees holding a snapshot of this one: no
file here is touched. Stopped by Ctrl-C or ``kill``, it ends the test runs it started and removes the worktrees.

Output, one line each: ``SURVIVED path:line`` for a mutant every test passed on, or that no test reaches; ``UNDECIDED``
for one whose tests did not end within ``--timeout`` seconds (waiting for the gate is not counted) or that reaches every
test in the lane. A statement whose mutant survives needs a test, or a sentence saying why its loss changes nothing.
``--max`` bounds the run: past it, an evenly spread sample is tried and the number left out is printed.

Exit 0: every mutant tried was killed (or there were none). 1: at least one survived. 2: the tests fail before
anything is broken, so nothing was measured. 3: none survived, but some were undecided or left out.

Not seen here: tests outside the fast lane (the gated lanes and the full-app files), and equivalent mutants, which no
test can kill. Imports, docstrings, definitions, ``pass``, and the headers of ``for``, ``with`` and ``try`` make none.
"""
from __future__ import annotations

import argparse
import ast
import contextlib
import os
import re
import signal
import subprocess
import sys
import tempfile
import threading
import time
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from queue import Queue

REPO = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(REPO / "scripts"), str(REPO)]
import lane_needed  # noqa: E402
from services.subprocess_kill import own_process_group_kwargs  # noqa: E402

#: Set when the run is stopped: every test run in progress ends itself, and no other starts.
_stop = threading.Event()

_NO_MUTANT = (ast.Import, ast.ImportFrom, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Pass, ast.Global,
              ast.Nonlocal, ast.For, ast.AsyncFor, ast.With, ast.AsyncWith, ast.Try, ast.Match)


@dataclass(frozen=True)
class Mutant:
    path: str
    line: int
    what: str          # what was done to the statement, for the report
    source: str        # the whole file with it done


def _git(root: Path, *args: str, env: dict | None = None) -> str:
    return subprocess.run(["git", *args], cwd=root, capture_output=True, text=True, encoding="utf-8", check=True,
                          env={**os.environ, **(env or {})}).stdout


def snapshot(root: Path) -> str:
    """A commit holding *root*'s files as they are now, made through an index of its own: nothing here moves."""
    with tempfile.TemporaryDirectory() as tmp:
        env = {"GIT_INDEX_FILE": f"{tmp}/index", "GIT_AUTHOR_NAME": "mutants", "GIT_AUTHOR_EMAIL": "mutants@localhost",
               "GIT_COMMITTER_NAME": "mutants", "GIT_COMMITTER_EMAIL": "mutants@localhost"}
        _git(root, "read-tree", "HEAD", env=env)
        _git(root, "add", "-A", env=env)
        tree = _git(root, "write-tree", env=env).strip()
        return _git(root, "commit-tree", tree, "-p", "HEAD", "-m", "snapshot for diff_mutants", env=env).strip()


def added_lines(root: Path, base: str, commit: str) -> dict[str, set[int]]:
    """``{path: its added line numbers}`` for each Python file outside ``tests/`` in *commit* against its merge base
    with *base*."""
    start = _git(root, "merge-base", base, commit).strip()
    added: dict[str, set[int]] = {}
    path = None
    for line in _git(root, "diff", "-U0", "--no-renames", "--no-ext-diff", start, commit, "--", "*.py").splitlines():
        if line.startswith("+++ "):
            path = line[6:] if line.startswith("+++ b/") and not line.startswith("+++ b/tests/") else None
        elif path and (hunk := re.match(r"@@ -\S+ \+(\d+)(?:,(\d+))? @@", line)):
            first, count = int(hunk[1]), int(hunk[2] or 1)
            added.setdefault(path, set()).update(range(first, first + count))
    return added


def _replaced(source: str, node: ast.AST, text: str) -> str:
    """*source* with *node*'s own characters replaced by *text*; ``ast`` counts columns in UTF-8 bytes."""
    lines = source.encode().splitlines(keepends=True)
    start = sum(map(len, lines[:node.lineno - 1])) + node.col_offset
    end = sum(map(len, lines[:node.end_lineno - 1])) + node.end_col_offset
    whole = b"".join(lines)
    return (whole[:start] + text.encode() + whole[end:]).decode()


def mutants_of(path: str, source: str, added: set[int]) -> list[Mutant]:
    """One mutant for each statement of *source* that starts on, or whose header spans, an *added* line."""
    out: list[Mutant] = []

    def visit(body: list[ast.stmt]) -> None:
        for index, node in enumerate(body):
            docstring = index == 0 and isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant)
            main_guard = isinstance(node, ast.If) and "__main__" in (ast.get_source_segment(source, node.test) or "")
            header = node.test if isinstance(node, (ast.If, ast.While)) else node
            if main_guard:
                continue
            if not docstring and not isinstance(node, _NO_MUTANT) \
                    and not added.isdisjoint(range(node.lineno, header.end_lineno + 1)):
                if isinstance(node, (ast.If, ast.While)):
                    # Parenthesised together: a condition may span lines that only the statement's own brackets join.
                    text = f"(not ({ast.unparse(node.test)}))"
                    out.append(Mutant(path, node.lineno, "condition negated", _replaced(source, node.test, text)))
                elif not isinstance(node, ast.Return):
                    out.append(Mutant(path, node.lineno, "statement deleted", _replaced(source, node, "pass")))
                elif node.value is not None and not (isinstance(node.value, ast.Constant) and node.value.value is None):
                    out.append(Mutant(path, node.lineno, "return value replaced by None",
                                      _replaced(source, node, "return None")))
            for name in ("body", "orelse", "finalbody"):
                visit(getattr(node, name, []))
            for part in [*getattr(node, "handlers", []), *getattr(node, "cases", [])]:
                visit(part.body)

    visit(ast.parse(source).body)
    return out


def spread(items: list, limit: int) -> list:
    """At most *limit* of *items*, evenly spaced, so a capped run still tries every part of the change."""
    return items if len(items) <= limit else [items[i * len(items) // limit] for i in range(limit)]


class Reach:
    """The fast-lane test files a mutant can reach, by ``scripts/lane_needed.py``'s own rule."""

    def __init__(self, root: Path, paths: list[str]):
        gates = lane_needed.GATES
        gates[lane_needed.FAST] = ((lane_needed._fast_roster(root),), gates[lane_needed.FAST][1])
        self.root = root
        self.rosters = lane_needed.roster_files(lane_needed.FAST)
        self.named = lane_needed.namers(lane_needed.FAST, lane_needed._tracked_files(root), root)
        files = lane_needed._python_files(root)
        self.tree = lane_needed.Tree(root, lane_needed._relevant_files(lane_needed.FAST, files, root))
        self.sources = {path: (root / path).read_text(encoding="utf-8") for path in paths}

    def tests(self, mutant: Mutant) -> list[str] | None:
        """Sorted test files; ``None`` when it reaches something every test receives."""
        names = lane_needed.affected_names(self.sources[mutant.path], mutant.source)
        found = lane_needed.reach_all(lane_needed.FAST, {mutant.path: names}, self.tree, self.named)
        if lane_needed.ALL in found:
            return None
        return sorted(set(found) | (set(self.named.get(mutant.path, {})) & self.rosters))


def run_tests(tree: Path, tests: list[str], timeout: float | None, workers: int = 1) -> str:
    """``passed``, ``failed`` or ``timed out``, from ``scripts/test.sh`` over *tests* in the worktree *tree*. The clock
    starts once the run is past the gate."""
    out = tree.parent / f"{tree.name}-out"
    out.mkdir(exist_ok=True)
    report, log = out / "report.xml", out / "log.txt"
    report.unlink(missing_ok=True)
    env = {**os.environ, "ALLWELL_TEST_WORKERS": str(workers), "ALLWELL_TEST_REPORT": str(report),
           "ALLWELL_TEST_RESULTS_DIR": str(out)}
    with open(log, "w", encoding="utf-8") as handle:
        proc = subprocess.Popen(["bash", "scripts/test.sh", *tests, "-x"], cwd=tree, env=env, stdout=handle,
                                stderr=subprocess.STDOUT, **own_process_group_kwargs())
        began = None
        try:
            while proc.poll() is None:
                if began is None and "JUnit report ->" in log.read_text(encoding="utf-8"):     # printed past the gate
                    began = time.monotonic()
                late = timeout is not None and began is not None and time.monotonic() - began > timeout
                if late or _stop.is_set():
                    _stop_group(proc)
                    return "timed out"
                time.sleep(0.1)
        except BaseException:
            # Ctrl-C or a kill reaches the main thread as SystemExit from the signal handler, mid-sleep: the run is in a
            # process group of its own, which the terminal's SIGINT never reaches, so it is stopped here before the
            # worktrees it writes into are removed (WEEKLY_REVIEW_DEC26_TRACKER.md H1)
            _stop_group(proc)
            raise
    # The report decides, not the exit status: Qt can crash at exit after a green run (CLAUDE.md §2). A run that wrote
    # no report broke before its tests could say anything, which is a broken import noticed.
    try:
        suites = list(ET.parse(report).getroot().iter("testsuite"))
    except (OSError, ET.ParseError):
        return "failed"
    return "failed" if any(int(s.get(k, 0)) for s in suites for k in ("failures", "errors")) else "passed"


def _stop_group(proc: subprocess.Popen) -> None:
    """End the test run *proc* and everything it started: SIGTERM to its process group, SIGKILL after ten seconds."""
    if proc.poll() is not None:
        return
    with contextlib.suppress(ProcessLookupError):
        os.killpg(proc.pid, 15)
    try:
        proc.wait(10)
    except subprocess.TimeoutExpired:
        with contextlib.suppress(ProcessLookupError):
            os.killpg(proc.pid, 9)
        proc.wait()


def main(argv: list[str] | None = None, root: Path = REPO) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("paths", nargs="*", help="only these files (default: every file the branch changes)")
    parser.add_argument("--base", default=os.environ.get("ALLWELL_SCOPE_BASE") or "origin/main")
    parser.add_argument("--max", type=int, default=40, help="the most mutants to try (default 40)")
    parser.add_argument("--timeout", type=float, default=120, help="seconds of testing per mutant (default 120)")
    parser.add_argument("--jobs", type=int, default=3, help="mutants tried at once (default 3)")
    args = parser.parse_args(argv)
    for signum in (signal.SIGINT, signal.SIGTERM):        # a shell's background job starts with SIGINT ignored
        signal.signal(signum, lambda number, _frame: sys.exit(128 + number))
    commit = snapshot(root)
    added = {p: lines for p, lines in added_lines(root, args.base, commit).items() if not args.paths or p in args.paths}
    every = [m for p, lines in sorted(added.items())
             for m in mutants_of(p, (root / p).read_text(encoding="utf-8"), lines)]
    chosen = spread(every, args.max)
    if not chosen:
        print("no added statement to break")
        return 0
    reach = Reach(root, sorted(added))
    tests = {m: reach.tests(m) for m in chosen}
    union = sorted({t for found in tests.values() for t in found or []})
    print(f"{len(chosen)} mutants of {len(every)} added statements, over {len(union)} test files", flush=True)
    results: dict[Mutant, str] = {}
    trees: Queue = Queue()
    with tempfile.TemporaryDirectory(prefix="allwell-mutants-") as tmp:
        made = [Path(tmp) / str(n) for n in range(max(1, min(args.jobs, len(chosen))))]
        try:
            for tree in made:
                _git(root, "worktree", "add", "-q", "--detach", str(tree), commit)
                trees.put(tree)
            if union and run_tests(made[0], union, None, len(made)) != "passed":
                print("the tests fail with nothing broken, so no mutant can be judged:")
                print((Path(tmp) / "0-out" / "log.txt").read_text(encoding="utf-8")[-3000:])
                return 2

            def judge(mutant: Mutant) -> str:
                if _stop.is_set():
                    return "UNDECIDED (stopped)"
                if tests[mutant] is None:
                    return "UNDECIDED (it reaches every test in the lane)"
                if not tests[mutant]:
                    return "SURVIVED (no fast-lane test reaches it)"
                tree = trees.get()
                file = tree / mutant.path
                try:
                    file.write_text(mutant.source, encoding="utf-8")
                    got = run_tests(tree, tests[mutant], args.timeout)
                finally:
                    file.write_text(reach.sources[mutant.path], encoding="utf-8")
                    trees.put(tree)
                return {"passed": f"SURVIVED ({len(tests[mutant])} test files passed)", "failed": "killed",
                        "timed out": f"UNDECIDED (its tests ran past {args.timeout:g} s)"}[got]

            with ThreadPoolExecutor(len(made)) as pool:
                try:
                    for mutant, result in zip(chosen, pool.map(judge, chosen)):
                        results[mutant] = result
                        if result != "killed":
                            word, _, why = result.partition(" ")
                            print(f"{word} {mutant.path}:{mutant.line} {mutant.what} {why}", flush=True)
                except BaseException:
                    _stop.set()          # or leaving the pool would wait for every mutant still queued
                    raise
        finally:
            _stop.set()
            for tree in made:
                subprocess.run(["git", "worktree", "remove", "--force", str(tree)], cwd=root, capture_output=True)
    count = {word: sum(r.startswith(word) for r in results.values()) for word in ("killed", "SURVIVED", "UNDECIDED")}
    left = len(every) - len(chosen)
    print(f"{count['killed']} killed, {count['SURVIVED']} survived, {count['UNDECIDED']} undecided"
          + (f"; {left} more statements were not tried (--max {args.max})" if left else ""))
    return 1 if count["SURVIVED"] else 3 if count["UNDECIDED"] or left else 0


if __name__ == "__main__":
    raise SystemExit(main())
