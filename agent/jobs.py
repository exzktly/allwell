"""Long work that outlives the request that began it: start it, ask how it is going, stop it.

A job is a process of its own (``agent/job_process.py``) in a session of its own. The MCP server ends a worker by killing
its whole process group, and it does so whenever a request takes too long or the person closes their client, so work left
inside the worker would be lost with it. Everything known about a job is a file in its folder, ``jobs/<job id>/`` in the
worker's state folder, so a worker started later answers for it as well as the one that began it:

==================  ==========================================================================================
``job.json``        what was asked: kind, title, the folder it writes, its instructions; written before it starts
``process.json``    the process doing it, by id and start time; its own first act
``began.json``      present once its turn had come and it began its work (``agent/turns.py``)
``order.json``      its place among those that wait, once somebody moved it
``progress.json``   how far it is, rewritten as it goes
``log.txt``         everything it printed
``stop``            present once somebody asked it to stop
``result.json``     how it ended; its last act
==================  ==========================================================================================

No state is stored. :func:`status` works it out from those files and from whether the process is there, so a job that was
killed is ``died`` however it was killed, and nothing has to be running to say so. The job writes every file but
``job.json`` and ``stop``; the exception is the result of one killed on request, which cannot write its own.

A job that has to wait, for another whose dataset it takes or for its turn, waits in its own process: ``agent/turns.py``
says when it may begin. Nothing here knows what a job does. ``job_process.KINDS`` does.
"""

from __future__ import annotations

import json
import os
import re
import secrets
import signal
import subprocess
import sys
import time
from collections.abc import Iterable
from datetime import datetime, timezone
from pathlib import Path

from agent.protocol import Refused
from services.job_lanes import LOCAL
from util.aw_safe import swallow
from util.json_write import write_json_atomic
from util.process_identity import still_running
from util.safe_delete import safe_rmtree
from util.state_dir import gui_state_dir

REPO = Path(__file__).resolve().parents[1]
JOBS_SUBDIR = "jobs"
#: The launcher's word for a job's process, in the packaged app.
FROZEN_SENTINEL = "--run-agent-job"

STARTING, WAITING, RUNNING, STOPPING = "starting", "waiting", "running", "stopping"
DONE, FAILED, STOPPED, DIED = "done", "failed", "stopped", "died"
#: It went to its end and what it made is short of what it was asked for. Never said as done.
PARTIAL = "partial"
#: It was asked to leave its work in order for another time, and did.
SUSPENDED = "suspended"
LIVE = frozenset({STARTING, WAITING, RUNNING, STOPPING})

#: How long a job may take to write its first file before its silence means it never ran.
START_LIMIT_S = 60.0
#: How long :func:`stop` waits for a job to end by itself.
STOP_WAIT_S = 20.0
LOG_LINES = 20
#: Ended jobs kept; the oldest go when another starts.
KEEP = 50
#: The same of brief ones (:func:`start`), counted on their own: many small questions must not push a run off the record.
KEEP_BRIEF = 5
_POLL_S = 0.05
#: The end of a log is read, not all of it.
_LOG_TAIL_BYTES = 16_384

#: The job processes this worker started. Asked now and then, because one that has ended stays listed by the system until
#: whoever started it has.
_started: list[subprocess.Popen] = []


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def jobs_dir() -> Path:
    return gui_state_dir() / JOBS_SUBDIR


def read(path: Path) -> dict | None:
    """The object in *path*, or ``None`` while it is not there. They are replaced whole, so never half of one."""
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None


def every() -> list[str]:
    """Every job id, newest first."""
    found = [p.parent for p in jobs_dir().glob("*/job.json")]
    return [p.name for p in sorted(found, key=lambda p: (_created(p), p.name), reverse=True)]


def _created(folder: Path) -> float:
    return (read(folder / "job.json") or {}).get("created", 0.0)


def _find(job_id: str) -> Path:
    # Compared with the folders there are and never joined to a path first: an id is what somebody typed.
    known = every()
    if job_id not in known:
        raise Refused(f"There is no job {job_id!r}.", known)
    return jobs_dir() / job_id


# ── starting ────────────────────────────────────────────────────────────────

def new_id(kind: str) -> str:
    return f"{re.sub('[^a-z0-9]+', '-', kind.lower())}-{datetime.now():%Y%m%d-%H%M%S}-{secrets.token_hex(3)}"


def refuse_if_started(job_id: str) -> None:
    """For a plan that fixed its job's id. Asked before the plan is checked again, since its own work changes what it reads."""
    if (jobs_dir() / job_id).exists():
        raise Refused(f"This was started before, as job {job_id}. Look at it with job_status. To do it again, plan it again.",
                      [job_id])


def start(kind: str, instructions: dict, *, title: str, writes: Path | None, if_it_stops: str, reads: Iterable[Path] = (),
          lane: str = LOCAL, after: Iterable[str] = (), makes: dict | None = None, app_job: dict | None = None,
          job_id: str | None = None, brief: bool = False) -> dict:
    """Begin a job and answer its :func:`status`, once its process works or has said what it waits for.

    *writes* is the folder it changes, or ``None`` for one that only looks: one job at a time may write in a folder, above
    it or below it. *reads* and *lane* decide with it whose turn it is. *after* are the jobs whose datasets this one takes,
    so they and it may name one folder. *if_it_stops* is what the caller can do about one that ends early, said in its status when it has. *makes* is
    the dataset the work will leave, for one planned to follow it (``agent/links.py``), and *app_job* the same work as the
    app's own Job Queue would write it down, for a recipe. An id given as *job_id* starts at most one job, ever.
    *brief* is for one whose end nobody looks up later, so that few of them are kept.
    """
    _forget_old()
    after = list(after)
    job_id = job_id or new_id(kind)
    folder = jobs_dir() / job_id
    try:
        folder.mkdir(parents=True)
    except FileExistsError:
        refuse_if_started(job_id)
        raise
    write_json_atomic(folder / "job.json", {
        "kind": kind, "title": title, "writes": str(writes) if writes else None, "reads": [str(p) for p in reads],
        "lane": lane, "after": after,
        "if_it_stops": if_it_stops, "created": time.time(), "started_at": now(), "instructions": instructions,
        "makes": makes, "app_job": app_job, "brief": brief})
    # Looked for after this one is on record, not before: of two workers starting at once, each then sees the other.
    other = _writing_near(writes, besides={job_id, *ancestors(job_id)}) if writes else None
    if other:
        safe_rmtree(folder, inside=jobs_dir())
        raise Refused(f"Job {other} is already writing to that folder. Follow it with job_status, or stop it with "
                      "stop_job.", [other])
    process = _launch(folder)
    deadline = time.monotonic() + START_LIMIT_S
    while (not any((folder / name).exists() for name in ("began.json", "progress.json", "result.json"))
           and process.poll() is None and time.monotonic() < deadline):
        time.sleep(_POLL_S)
    return status(job_id)


def job_command(folder: Path) -> list[str]:
    """What runs a job. In the packaged app ``sys.executable`` is the app and no Python, and ``-m`` would open its window."""
    if getattr(sys, "frozen", False):
        return [sys.executable, FROZEN_SENTINEL, str(folder)]
    return [sys.executable, "-u", "-m", "agent.job_process", str(folder)]


def _launch(folder: Path) -> subprocess.Popen:
    """The job's process: outside this worker's group, holding none of its pipes, its output in the job's log."""
    kwargs: dict = {}
    if os.name == "posix":
        kwargs["start_new_session"] = True
    else:
        kwargs["creationflags"] = (getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
                                   | getattr(subprocess, "CREATE_NO_WINDOW", 0))
    with open(folder / "log.txt", "ab") as log:
        process = subprocess.Popen(job_command(folder), cwd=REPO,
                                   stdin=subprocess.DEVNULL, stdout=log, stderr=log, **kwargs)
    _started.append(process)
    return process


def asked(job_id: str) -> dict:
    """What a job was begun with: ``job.json``."""
    return read(_find(job_id) / "job.json")


def ancestors(job_id: str) -> set[str]:
    """Every job *job_id* waits for, and every one those wait for."""
    found: set[str] = set()
    look = [job_id]
    while look:
        begun = read(jobs_dir() / look.pop() / "job.json") or {}
        new = set(begun.get("after", ())) - found
        found |= new
        look += new
    return found


def _writing_near(folder: Path, besides: set, states: frozenset = LIVE) -> str | None:
    """A job in one of *states* that writes in *folder*, above it or below it."""
    for job_id in every():
        if job_id in besides:
            continue
        other = read(jobs_dir() / job_id / "job.json")
        if other is None or other["writes"] is None:
            continue        # another worker's, taken back just now for the reason this one is looking; or one that only looks
        theirs = Path(other["writes"])
        if (theirs == folder or theirs in folder.parents or folder in theirs.parents) and state(job_id) in states:
            return job_id
    return None


def writing_in(folder: Path, *, waiting: bool = True) -> str | None:
    """The job that writes in *folder*, if one does. *waiting*: or will, when its turn comes."""
    return _writing_near(folder, set(), LIVE if waiting else LIVE - {WAITING})


def _forget_old() -> None:
    known = every()
    live = {job_id for job_id in known if state(job_id) in LIVE}
    from agent import recipe_runs

    # One that waits still has to read how these ended, and so has a recipe that waits for the person.
    followed = set().union(*map(ancestors, live)) | recipe_runs.kept_jobs()
    ended = [job_id for job_id in known if job_id not in live | followed]
    brief = [job_id for job_id in ended if (read(jobs_dir() / job_id / "job.json") or {}).get("brief")]
    for job_id in [*[j for j in ended if j not in brief][KEEP:], *brief[KEEP_BRIEF:]]:
        with swallow("forgetting an old job"):       # another worker may be at it too
            safe_rmtree(jobs_dir() / job_id, inside=jobs_dir())


# ── how it is going ─────────────────────────────────────────────────────────

def _is_there(folder: Path) -> bool:
    process = read(folder / "process.json")
    if process is None:
        return time.time() - _created(folder) < START_LIMIT_S
    return still_running(process["pid"], process["started"])


def state(job_id: str) -> str:
    folder = jobs_dir() / job_id
    for process in list(_started):
        if process.poll() is not None:
            _started.remove(process)
    there = _is_there(folder)
    # Read after the process was looked for. The other way round, one that ended in between has written its result too
    # late to be seen and is already gone, and work that succeeded is reported as having died.
    result = read(folder / "result.json")
    if result is not None:
        return result["state"]
    if not there:
        return DIED
    if (folder / "stop").exists():
        return STOPPING
    if (folder / "began.json").exists():
        return RUNNING
    return WAITING if (folder / "process.json").exists() else STARTING


def folder_of(begun: dict) -> str | None:
    """The folder a job is about: the one it writes in, or reads. ``None`` for one that keeps a node, which has none."""
    return begun["writes"] or next(iter(begun["reads"]), None)


def listing() -> dict:
    """Every job on record, newest first, for a caller that has lost its id: a job outlives the session that began it."""
    found = []
    for job_id in every():
        begun = read(jobs_dir() / job_id / "job.json")
        if begun is not None:           # another worker may be forgetting it just now
            ended = read(jobs_dir() / job_id / "result.json") or {}
            found.append({"job_id": job_id, "kind": begun["kind"], "title": begun["title"], "state": state(job_id),
                          "folder": folder_of(begun), "started_at": begun["started_at"], "ended_at": ended.get("ended_at")})
    return {"jobs": found}


def status(job_id: str) -> dict:
    """Everything a caller can be told about a job. ``result`` is there once it is done, and for a run
    also when it ended early, with what there is; ``error`` says why it did not do all of it."""
    folder = _find(job_id)
    found = state(job_id)
    begun, ended = read(folder / "job.json"), read(folder / "result.json") or {}
    answer = {
        "job_id": job_id, "kind": begun["kind"], "title": begun["title"], "state": found,
        "folder": folder_of(begun),
        "after": begun.get("after", []),
        "started_at": begun["started_at"], "ended_at": ended.get("ended_at"),
        "progress": read(folder / "progress.json"), "log": _last_lines(folder / "log.txt"),
        "log_file": str(folder / "log.txt"), "result": ended.get("result"), "error": ended.get("error")}
    if found == DIED:
        answer["error"] = ("Its process is gone and left no result: it was killed, it crashed, or the computer was "
                           "restarted. Nothing says that the work was finished.")
    if found in (PARTIAL, FAILED, STOPPED, SUSPENDED, DIED):
        answer["what_next"] = ended.get("what_next") or begun["if_it_stops"]
    return answer


def _last_lines(path: Path) -> list[str]:
    try:
        with open(path, "rb") as log:
            log.seek(max(0, path.stat().st_size - _LOG_TAIL_BYTES))
            lines = log.read().decode("utf-8", "replace").splitlines()
    except FileNotFoundError:
        return []
    return [line[:500] for line in lines if line.strip()][-LOG_LINES:]


# ── stopping ────────────────────────────────────────────────────────────────

def stop(job_id: str, force: bool = False) -> dict:
    """Ask a job to stop, wait a while for it, and answer its :func:`status`. With *force*, then kill it if it is there.

    Asked first even then: a job that stops by itself leaves its work in order.
    """
    folder = _find(job_id)
    if state(job_id) not in LIVE:
        return status(job_id)
    (folder / "stop").touch()
    if not _ended_within(job_id, STOP_WAIT_S) and force:
        _kill(folder)
        if _ended_within(job_id, STOP_WAIT_S) and read(folder / "result.json") is None:
            write_json_atomic(folder / "result.json", {
                "state": STOPPED, "ended_at": now(), "error": "It did not stop when asked, so its process was ended."})
    return status(job_id)


#: What only an analysis can do: every other kind of work has no half-way state All-Well knows how to go on from.
CAN_BE_SUSPENDED = "run"


def suspend(job_id: str) -> dict:
    """Ask an analysis to finish the images it is measuring and end there, and answer its :func:`status`, soon."""
    folder = _find(job_id)
    begun, found = asked(job_id), state(job_id)
    if found not in LIVE:
        raise Refused(f"Job {job_id} is not running any more: it is \"{found}\". There is nothing to suspend.")
    if begun["kind"] != CAN_BE_SUSPENDED:
        raise Refused(f"Job {job_id} ({begun['title']}) cannot be suspended: only an analysis run can, as in All-Well. "
                      "stop_job ends it, if the person wants that.")
    if found in (STARTING, WAITING):
        raise Refused(f"Job {job_id} has not begun, so there is nothing to suspend. stop_job takes it out of the queue; "
                      "move_job puts another ahead of it.")
    if found == STOPPING:
        raise Refused(f"Job {job_id} is already stopping. Wait for it with job_status.")
    if os.name == "nt" and begun["lane"] == LOCAL:
        raise Refused("On Windows a run on this computer cannot be wound down: suspending it would lose the images it is measuring, as "
                      "stopping it does. If the person wants it ended all the same, use stop_job. plan_resume goes on with it later "
                      "and keeps the finished wells.")
    (folder / "suspend").touch()
    followers = [other for other in every() if job_id in ancestors(other) and state(other) in LIVE]
    _ended_within(job_id, STOP_WAIT_S)
    return {**status(job_id), "jobs_that_follow_it": followers}


def _ended_within(job_id: str, limit_s: float) -> bool:
    deadline = time.monotonic() + limit_s
    while state(job_id) in LIVE:
        if time.monotonic() > deadline:
            return False
        time.sleep(_POLL_S)
    return True


def _kill(folder: Path) -> None:
    process = read(folder / "process.json")
    # Looked at once more, right before: the number may be another program's by now.
    if process is None or not still_running(process["pid"], process["started"]):
        return
    try:
        if os.name == "posix":
            # The job leads a group of its own, so what it started goes too.
            os.killpg(process["pid"], signal.SIGKILL)
        else:
            os.kill(process["pid"], signal.SIGTERM)
    except ProcessLookupError:
        return      # it ended in between
