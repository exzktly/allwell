"""Small real jobs for the tests of ``agent/jobs.py`` and ``agent/turns.py``: real processes running the real loop, with
one of the kinds below in place of a conversion. They are named to it through a stand-in for the module's ``KINDS``."""

from __future__ import annotations

import os
import subprocess
import sys
import time

import pytest

from agent import jobs
from tests._repo_scan import REPO_ROOT

CHILD = """
import sys, time, subprocess
from pathlib import Path
from agent import job_process as J
from agent.protocol import Refused
def quick(i, job):
    print("printed", flush=True); job.log("logged\\n"); job.progress(done=1, total=3, unit="wells"); job.progress(done=3)
    return {"double": i["n"] * 2}
def polite(i, job):
    job.progress(done=1, total=9)
    while not job.stop_asked(): time.sleep(.02)
    raise J.Stopped
def deaf(i, job):
    child = subprocess.Popen(["sleep", "60"]); print("child", child.pid, flush=True); time.sleep(60)
def refuses(i, job): raise Refused("No room left.")
def breaks(i, job): raise KeyError("gfp")
def short(i, job): raise J.Short("2 of 3 wells.", {"wells": 2})
def lacks(i, job): return {"shortfall": "B02 is missing.", "dataset": "/made"}
def failed(i, job): raise J.Failed("The disk is full.", {"wells": 1})
def suspends(i, job):
    while not job.suspend_asked(): time.sleep(.02)
    raise J.Suspended("In order.", {"wells": 1}, "Go on like this.")
J.main(Path(sys.argv[1]), {k: globals()[k] for k in ("quick", "polite", "deaf", "refuses", "breaks", "short", "lacks", "failed", "suspends")})
"""


@pytest.fixture(autouse=True)
def own_jobs(tmp_path, monkeypatch):
    """State in this test's folder, short waits, and no process left behind."""
    monkeypatch.setenv("ALLWELL_STATE_DIR", str(tmp_path / "state"))
    monkeypatch.setattr(jobs, "STOP_WAIT_S", 1.0)
    launched = []

    def launch(folder):
        with open(folder / "log.txt", "ab") as log:
            p = subprocess.Popen([sys.executable, "-c", CHILD, str(folder)], cwd=REPO_ROOT, stdout=log, stderr=log,
                                 stdin=subprocess.DEVNULL, start_new_session=True)
        launched.append(p)
        jobs._started.append(p)
        return p

    monkeypatch.setattr(jobs, "_launch", launch)
    yield launched
    for p in launched:
        if p.poll() is None:
            os.killpg(p.pid, 9)
        p.wait()
    jobs._started.clear()


def start(kind, writes, *, how=None, **instructions):
    """Begin a job of the *kind*. *how* is what else ``jobs.start`` is given."""
    return jobs.start(kind, instructions, title=f"A {kind} one", writes=writes, if_it_stops="Start it again.", **(how or {}))


def until_ended(job_id, limit_s=30):
    deadline = time.monotonic() + limit_s
    while jobs.state(job_id) in jobs.LIVE:
        assert time.monotonic() < deadline, jobs.status(job_id)
        time.sleep(0.02)
    return jobs.status(job_id)
