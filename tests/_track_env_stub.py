"""A stand-in for the Python chosen for local tracking: a shell script that runs a small program under this Python.

``make_python`` writes it with a plan (what to print, how long to sleep, what exit status to give) for each of the four
things it is asked: ``who`` (the ``-c`` snippet), ``check``, ``fetch`` and ``selftest``. Every call is recorded in
``calls.jsonl`` beside it, and every pid it starts in ``pids``. POSIX only.
"""

from __future__ import annotations

import json
import os
import signal
import sys
import time
from pathlib import Path

WHO = {"python": "3.10.14", "machine": "arm64", "platform": "linux"}
CHECK = {
    "format": 1, "python": "3.10.14",
    "versions": {"numpy": "1.26.4", "pandas": "2.2.3", "tifffile": "2023.9.26", "torch": "2.4.1",
                 "trackastra": "0.5.3", "motile": "0.4.0"},
    "missing": [], "broken": {}, "weights": {"general_2d": True, "ctc": True}, "self_test": "passed",
}

_PROGRAM = r'''
import json, os, stat, subprocess, sys, time
here = os.path.dirname(os.path.abspath(__file__))
plan = json.load(open(os.path.join(here, "plan.json")))
args = sys.argv[1:]
step = {"-c": "who"}.get(args[0]) or {"pipeline.tracking_check": "check", "--fetch_weights": "fetch",
                                      "--self_test": "selftest"}[args[-1]]
with open(os.path.join(here, "calls.jsonl"), "a") as out:
    out.write(json.dumps({"step": step, "args": args, "cwd": os.getcwd(), "env": dict(os.environ),
                          "stdin_is_null": os.path.samestat(os.fstat(0), os.stat(os.devnull))}) + "\n")
do = plan.get(step, {})
sys.stdout.reconfigure(line_buffering=True)

def remember(pid):
    with open(os.path.join(here, "pids"), "a") as out:
        out.write("%d\n" % pid)

remember(os.getpid())
for line in do.get("print", []):
    print(line)
if do.get("stderr"):
    print(do["stderr"], file=sys.stderr, flush=True)
if do.get("grandchild"):
    code = "import time; time.sleep(60)"
    if do["grandchild"] == "stubborn":
        code = "import signal; signal.signal(signal.SIGTERM, signal.SIG_IGN); print('deaf', flush=True); " + code
    child = subprocess.Popen([sys.executable, "-S", "-c", code], stdout=sys.stdout if do["grandchild"] != "stubborn" else subprocess.PIPE)
    if do["grandchild"] == "stubborn":
        child.stdout.readline()
    remember(child.pid)
    print("started", flush=True)
time.sleep(do.get("sleep", 0))
sys.exit(do.get("code", 0))
'''


def answer(obj: dict, **changes) -> str:
    return json.dumps({**obj, **changes})


def make_python(folder: Path, *, who: dict | None = None, check: dict | None = None, fetch: dict | None = None,
                selftest: dict | None = None) -> str:
    """Write the stand-in into *folder* and return its path. A step left out answers as a healthy Python does."""
    folder.mkdir(parents=True, exist_ok=True)
    plan = {
        "who": who if who is not None else {"print": [answer(WHO)]},
        "check": check if check is not None else {"print": [answer(CHECK)]},
        "fetch": fetch or {}, "selftest": selftest or {},
    }
    (folder / "plan.json").write_text(json.dumps(plan))
    (folder / "program.py").write_text(_PROGRAM)
    python = folder / "python"
    python.write_text(f'#!/bin/sh\nexec "{sys.executable}" -S "{folder / "program.py"}" "$@"\n')
    python.chmod(0o755)
    return str(python)


def checked(folder: Path, **changes) -> str:
    """A stand-in whose package check answers :data:`CHECK` with *changes*."""
    return make_python(folder, check={"print": [answer(CHECK, **changes)]})


def calls(folder: Path) -> list[dict]:
    path = folder / "calls.jsonl"
    return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []


def pids(folder: Path) -> list[int]:
    path = folder / "pids"
    return [int(line) for line in path.read_text().split()] if path.exists() else []


def alive(pid: int) -> bool:
    """Whether *pid* is running; a zombie nobody has reaped yet is not."""
    try:
        state = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[0]
    except OSError:
        try:
            os.kill(pid, 0)
        except OSError:
            return False
        return True
    return state not in ("Z", "X")


def gone(pid: int, within: float = 3.0) -> bool:
    deadline = time.monotonic() + within
    while alive(pid):
        if time.monotonic() > deadline:
            return False
        time.sleep(0.02)
    return True


def end_all(root: Path) -> None:
    """Kill whatever a stand-in under *root* started and left, so a failing test leaves no process behind."""
    for path in root.rglob("pids"):
        for pid in pids(path.parent):
            if alive(pid):
                os.kill(pid, signal.SIGKILL)
