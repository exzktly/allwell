"""Whose turn it is among an agent's jobs, and in what order they stand: the agent's own job queue.

The Job Queue page's rule, applied to jobs that are processes of their own: one job at a time in each lane, and none beside
or ahead of another that writes where it reads or writes (``services/job_lanes.py``). A job may begin when every job it
follows has ended whole and nothing of that stands in its way. One that follows a job which failed, was stopped or ended
short never begins: it ends as failed, and says which job that was.

Nobody hands out turns. Each waiting process works out for itself whether it may begin, under one file lock, so that two of
them cannot find the same place free. So no part of this has to be kept running, and a job that is killed holds up nobody.

The person's own Job Queue is another thing: a file in the app's folder that an open window keeps in memory, writes whole
and runs. It is read here to be told of (:func:`persons_queue`) and never written.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

from agent import jobs
from agent.protocol import Refused
from pipeline.file_lock import exclusive_file_lock
from services.job_lanes import LOCAL, WATCH, conflicts
from util.json_write import write_json_atomic

if TYPE_CHECKING:
    from agent.job_process import Job

#: How often a waiting job looks again.
LOOK_EVERY_S = 1.0
#: Ended jobs a list names.
MOST_ENDED = 20
_LOCK = "turns.lock"


@dataclass
class _Queued:
    """A live job, as far as turns are concerned."""

    id: str
    title: str
    after: list[str]
    lane: str
    folders: tuple[set[str], set[str]]
    order: float
    began: bool
    leaving: bool

    @property
    def called(self) -> str:
        return f"{self.id} ({self.title})"


def _place(folder: Path, begun: dict) -> float:
    return (jobs.read(folder / "order.json") or {}).get("order", begun["created"])


def _live() -> list[_Queued]:
    """Every job that has not ended: those that have begun, then the others as they stand."""
    found = []
    for job_id in jobs.every():
        folder = jobs.jobs_dir() / job_id
        begun, state = jobs.read(folder / "job.json"), jobs.state(job_id)
        if begun is None or state not in jobs.LIVE:
            continue
        found.append(_Queued(
            job_id, begun["title"], begun["after"], begun["lane"], (set(begun["reads"]), {begun["writes"]} - {None}),
            _place(folder, begun), (folder / "began.json").exists(), state == jobs.STOPPING))
    return sorted(found, key=lambda q: (not q.began, q.order, q.id))


# ── may it begin ────────────────────────────────────────────────────────────

def refuse_unless_whole(job_id: str) -> None:
    """Refuse to go on from *job_id*, a job that has ended, unless it did all it was asked to."""
    ended = jobs.status(job_id)
    if ended["state"] != jobs.DONE:
        raise Refused(f"Job {job_id} ({ended['title']}) did not finish: it is \"{ended['state']}\". What was to follow it is "
                      f"not done. {ended['error'] or ''}".strip())
    if (ended["result"] or {}).get("shortfall"):
        raise Refused(f"Job {job_id} ({ended['title']}) ended short of what it was asked for, so what was to follow it is not "
                      "done by itself. Show the person what is missing (job_status). If they want to go on with it as it is, "
                      f"plan the next step with the folder's path, {(ended['result'] or {}).get('dataset') or ended['folder']}.")


def _held_by_a_job(mine: _Queued, live: list[_Queued]) -> str | None:
    """The job *mine* cannot begin beside or before, whatever its lane."""
    here = {q.id: q for q in live}
    for job_id in mine.after:
        if job_id in here:
            return f"{here[job_id].called} to end: it makes the dataset this one takes"
        refuse_unless_whole(job_id)
    for other in live:
        if other.id != mine.id and (other.began or other.order < mine.order) and conflicts(mine.folders, other.folders):
            return f"{other.called} to end: both use the same folder"
    return None


def _blocked(job: _Queued, live: list[_Queued]) -> bool:
    try:
        return _held_by_a_job(job, live) is not None
    except Refused:
        return True         # it is about to end by itself


def waits_for(job_id: str) -> str | None:
    """What *job_id* still waits for, or ``None`` when it may begin. Refuses when it never can."""
    live = _live()
    mine = next(q for q in live if q.id == job_id)
    held = _held_by_a_job(mine, live)
    if held or mine.lane == WATCH:
        return held
    lane = [q for q in live if q.lane == mine.lane and q.id != job_id]
    for other in lane:
        if other.began:
            return f"{other.called} to end: one job at a time runs {'on a remote host' if mine.lane == 'remote' else 'here'}"
    for other in lane:
        if (other.order, other.id) < (mine.order, mine.id) and not other.leaving and not _blocked(other, live):
            return f"{other.called}, which is next"
    return None


def would_wait_for(reads: set[str], writes: set[str]) -> str | None:
    """A job that one on this computer with these folders would have to wait for if it were begun now, or ``None``."""
    return next((q.called for q in _live() if q.lane == LOCAL or conflicts((reads, writes), q.folders)), None)


def wait(job_id: str, job: Job) -> None:
    """Return when it is this job's turn, having taken it. Raises when it was stopped first, or never can begin."""
    from agent.job_process import Stopped

    folder = jobs.jobs_dir() / job_id
    said = None
    while True:
        if job.stop_asked():
            raise Stopped("It was stopped while it waited, and nothing was done.")
        with exclusive_file_lock(jobs.jobs_dir() / _LOCK):
            why = waits_for(job_id)
            if why is None:
                write_json_atomic(folder / "began.json", {"at": jobs.now()})
                return
        if why != said:
            said = why
            job.progress(stage=f"Waiting for {why}.")
            job.flush()
        time.sleep(LOOK_EVERY_S)


# ── the list, and its order ─────────────────────────────────────────────────

def _told(job_id: str) -> dict:
    status = jobs.status(job_id)
    stage = (status["progress"] or {}).get("stage")
    return {"job_id": job_id, "kind": status["kind"], "title": status["title"], "state": status["state"],
            "folder": status["folder"], "started_at": status["started_at"], "ended_at": status["ended_at"],
            "after": status["after"], "stage": stage if status["state"] in jobs.LIVE else None, "error": status["error"]}


def listed() -> dict:
    """An agent's jobs, those that have not ended in the order they stand, with the recipes that wait for the person after
    them, and the person's own queue."""
    from agent import recipe_runs

    live = [q.id for q in _live()]
    ended = [job_id for job_id in jobs.every() if job_id not in live]
    return {"jobs": [*map(_told, live), *recipe_runs.waiting()], "ended": [_told(job_id) for job_id in ended[:MOST_ENDED]],
            "persons_queue": persons_queue()}


def move(job_id: str, before: str | None) -> dict:
    """Put a job that waits ahead of *before*, another that waits, or last."""
    jobs.asked(job_id)
    with exclusive_file_lock(jobs.jobs_dir() / _LOCK):
        waiting = [q for q in _live() if not q.began and not q.leaving]
        ids = [q.id for q in waiting]
        for name in (job_id, *([before] if before is not None else [])):
            if name not in ids:
                jobs.asked(name)
                raise Refused(f"Job {name} does not wait any more, so it has no place in the queue.", ids)
        if before == job_id:
            raise Refused("A job cannot be put before itself.")
        rest = [q for q in waiting if q.id != job_id]
        at = len(rest) if before is None else next(i for i, q in enumerate(rest) if q.id == before)
        ahead, behind = rest[:at], rest[at:]
        for q in behind:
            if q.id in jobs.ancestors(job_id):
                raise Refused(f"Job {job_id} follows {q.called}, so it cannot stand ahead of it.")
        for q in ahead:
            if job_id in jobs.ancestors(q.id):
                raise Refused(f"Job {q.called} follows {job_id}, so {job_id} cannot stand behind it.")
        # A place between two neighbours. At an end there is one neighbour, and any distance from it does.
        low = ahead[-1].order if ahead else behind[0].order - 2 if behind else 0.0
        high = behind[0].order if behind else low + 2
        write_json_atomic(jobs.jobs_dir() / job_id / "order.json", {"order": (low + high) / 2})
    return listed()


# ── the person's own queue ──────────────────────────────────────────────────

PERSONS_QUEUE = ("These jobs are the person's, in All-Well's own Job Queue. All-Well runs them while a window of it is open and "
                 "the person has started the queue; nothing here can start, change or remove them. States are as the window "
                 "last saved them. If one should go first or go away, ask the person to do that on the Job Queue page.")


#: What :func:`persons_jobs` raises for a queue file it cannot make sense of.
UNREADABLE = (OSError, ValueError, KeyError, TypeError, AttributeError)


def persons_jobs() -> list:
    """The jobs of the person's queue, as its file has them; raises one of :data:`UNREADABLE`."""
    import json

    from agent.persons_files import app_folder
    from services.job_queue import JobSpec, queue_path

    path = queue_path(app_folder())
    if not path.is_file():
        return []
    return [JobSpec.from_json(entry) for entry in json.loads(path.read_text(encoding="utf-8")).get("jobs") or []]


def persons_queue() -> dict:
    """The person's queue as its file has it. Not read through ``load_queue``, which takes a running job for one a crash left."""
    from services.job_kinds import KIND_LABEL
    from services.job_lanes import folders

    try:
        found = persons_jobs()
    except UNREADABLE as exc:
        return {"jobs": [], "note": f"The person's own Job Queue could not be read ({type(exc).__name__}), so what is in it is "
                                    "not known."}
    told = []
    for job in found:
        reads, writes = folders(job.kind, job.spec)
        told.append({"title": job.label or KIND_LABEL.get(job.kind, job.kind), "kind": KIND_LABEL.get(job.kind, job.kind),
                     "state": job.state, "message": job.message, "reads": sorted(reads), "writes": sorted(writes)})
    return {"jobs": told, "note": PERSONS_QUEUE if told else "The person's own Job Queue is empty."}


def persons_job_at(reads: set[str], writes: set[str]) -> str | None:
    """A job of the person's own queue that is running, by what a window last saved, and uses these folders."""
    from services.job_queue import JobState

    return next((job["title"] for job in persons_queue()["jobs"] if job["state"] == JobState.RUNNING
                 and conflicts((reads, writes), (set(job["reads"]), set(job["writes"])))), None)
