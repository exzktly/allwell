"""Pass or fail a CI test step from its JUnit report rather than pytest's exit code.

PySide6 (offscreen QPA) can raise SIGSEGV in its Qt teardown at interpreter
exit, after every test has passed, which exits the process with code 139. Both
CI test jobs therefore run ``scripts/test.sh ... || true`` and gate here: a test
failure or error, or a mid-run crash that leaves no report, fails the job; only
the post-success teardown segfault is tolerated. pytest writes the report at
session end, before the atexit teardown that segfaults, so a clean run always
produces it.

    python scripts/junit_gate.py .pytest-report.xml [--fail-on-skip] [--min-tests N]

``--fail-on-skip`` also fails when any test was skipped (naming each with its reason), and ``--min-tests N`` when fewer
than N tests ran: for a job whose whole point is that its tests ran (the slow lane's ``real-linker`` job).
"""

from __future__ import annotations

import sys
import xml.etree.ElementTree as ET
from pathlib import Path


def main(argv: list[str]) -> int:
    argv = list(argv)
    fail_on_skip = "--fail-on-skip" in argv
    if fail_on_skip:
        argv.remove("--fail-on-skip")
    min_tests = 0
    if "--min-tests" in argv:
        at = argv.index("--min-tests")
        try:
            min_tests = int(argv[at + 1])
        except (IndexError, ValueError):
            print("usage: junit_gate.py <report.xml> [--fail-on-skip] [--min-tests N]  (--min-tests needs a whole number)")
            return 2
        del argv[at:at + 2]
    report = Path(argv[1] if len(argv) > 1 else ".pytest-report.xml")
    if not report.exists():
        print("No pytest report written — pytest crashed before finishing.")
        return 1
    root = ET.parse(report).getroot()
    suites = root.findall("testsuite") or ([root] if root.tag == "testsuite" else [])
    tests = sum(int(s.get("tests", 0)) for s in suites)
    failures = sum(int(s.get("failures", 0)) for s in suites)
    errors = sum(int(s.get("errors", 0)) for s in suites)
    print(f"pytest report: tests={tests} failures={failures} errors={errors}")
    skipped = [f"{c.get('classname')}::{c.get('name')}: {s.get('message')}"
               for c in root.iter("testcase") for s in c.findall("skipped")]
    if fail_on_skip and skipped:
        print(f"{len(skipped)} skipped, and this job counts a skip as a failure:", *skipped, sep="\n  ")
        return 1
    if tests < min_tests:
        print(f"only {tests} tests ran; this job requires at least {min_tests}")
        return 1
    return 1 if (tests == 0 or failures or errors) else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
