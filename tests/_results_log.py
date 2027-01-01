"""A pytest plugin that records every test's outcome the moment it lands, in a file that outlives the run.

A run that is killed — its container restarted, a worker wedged until someone stopped it, the session's machine
replaced — writes no JUnit report and no summary, and pytest's progress dots name no test. Each time that happened
here, everything the run had already settled was lost with it: the next run started over, the one failure the dots
had shown was never named, and nobody could tell whether the run itself had brought the container down. A rule in
CLAUDE.md said to pass ``-v`` and keep a memory log; it was broken three times in one afternoon, because a rule that
has to be remembered at the moment of starting a run is forgotten exactly then. So ``scripts/test.sh`` loads this
plugin on every run instead, and nothing has to be remembered.

``scripts/test.sh`` names the run (``ALLWELL_TEST_RESULTS=<dir>/<lane>-<commit>-<time>``) and this plugin writes,
beside that stem:

* ``<stem>.results`` — a header (``# lane=… commit=… dirty=… started=… pid=…``), then one line per test as it is
  reported, ``<outcome>\\t<node id>``, flushed and synced line by line; ``# collected N`` once the tests are known,
  and ``# finished exitstatus=N`` when the session ends. A file with no ``finished`` line is a run that never ended.
* ``<stem>.collected`` — the node ids the run was to run, one per line, so what it never reported can be named
  (``scripts/lane_status.py --unsettled``).

Under xdist the controller receives every worker's reports and writes them, so a crashed worker's tests are recorded
up to the crash. A test's outcome is its call's, or its setup's or teardown's when that phase failed (an error);
a test skipped in setup is ``skipped``.

``scripts/lane_status.py`` reads these files: a check-in runs it rather than reading progress off a log by eye.
"""

from __future__ import annotations

import os
import sys
import time
from pathlib import Path

#: The environment variable naming the run's stem (a path without suffix); unset, the plugin writes nothing.
STEM_ENV = "ALLWELL_TEST_RESULTS"


class _Recorder:
    def __init__(self, stem: Path) -> None:
        self.stem = stem
        stem.parent.mkdir(parents=True, exist_ok=True)
        self.results = open(stem.with_suffix(".results"), "a", encoding="utf-8")   # noqa: SIM115 — held for the run
        self.collected_written = False

    def line(self, text: str) -> None:
        self.results.write(text + "\n")
        self.results.flush()
        try:
            os.fsync(self.results.fileno())
        except OSError:
            pass                               # a filesystem with no fsync: flushed is the best it offers

    def collected(self, ids) -> None:
        if self.collected_written:
            return
        self.collected_written = True
        ids = list(ids)
        self.stem.with_suffix(".collected").write_text("".join(f"{i}\n" for i in ids), encoding="utf-8")
        self.line(f"# collected {len(ids)}")


def _recorder(config) -> _Recorder | None:
    return getattr(config, "_allwell_results", None)


def pytest_configure(config) -> None:
    stem = os.environ.get(STEM_ENV)
    # Only the process that drives the run writes: an xdist worker's reports reach the controller, which records them.
    if not stem or hasattr(config, "workerinput"):
        return
    rec = _Recorder(Path(stem))
    config._allwell_results = rec
    head = os.environ.get("ALLWELL_TEST_RESULTS_HEAD", "").strip()
    started = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    rec.line(" ".join(part for part in ("#", head, f"started={started}", f"pid={os.getpid()}") if part))
    _RUN["rec"] = rec
    if os.environ.get("CLAUDE_CODE_REMOTE"):
        # On stderr, as the run starts: pytest's own header is not printed under -q, which scripts/test.sh passes.
        lane = next((part[5:] for part in head.split() if part.startswith("lane=")), "<name>")
        sys.stderr.write(f"scripts/test.sh: {CLOUD_REMINDER.format(lane=lane)}\n")
        sys.stderr.flush()


#: Said at the top of a run in a cloud session (``CLAUDE_CODE_REMOTE``), where the person or agent starting it reads.
CLOUD_REMINDER = ("cloud session: its container is reclaimed when the session goes idle, and this run with it. Keep "
                  "the session active: watch the run with 'python scripts/lane_status.py --watch --every 25 --lane {lane}' "
                  "under the Monitor tool in this turn; finish a killed run with ALLWELL_RESUME=1 scripts/test.sh.")


def pytest_collection_finish(session) -> None:
    rec = _recorder(session.config)
    if rec is not None and not hasattr(session.config, "workerinput") and session.items:
        rec.collected(item.nodeid for item in session.items)


def pytest_xdist_node_collection_finished(node, ids) -> None:
    rec = _recorder(node.config)
    if rec is not None:
        rec.collected(ids)                     # every worker collects the same tests: the first to answer is kept


def pytest_runtest_logreport(report) -> None:
    rec = _RUN.get("rec")
    if rec is None:
        return
    if report.when == "call":
        outcome = "xfailed" if hasattr(report, "wasxfail") and report.skipped else (
            "xpassed" if hasattr(report, "wasxfail") and report.passed else report.outcome)
    elif report.failed:
        outcome = "error"                      # setup or teardown raised
    elif report.when == "setup" and report.skipped:
        outcome = "skipped"
    else:
        return
    rec.line(f"{outcome}\t{report.nodeid}")


def pytest_sessionfinish(session, exitstatus) -> None:
    rec = _recorder(session.config)
    if rec is not None:
        rec.line(f"# finished exitstatus={int(exitstatus)}")
        rec.results.close()
        _RUN.pop("rec", None)


#: The run's recorder, for the report hook, which is handed no config.
_RUN: dict = {}
