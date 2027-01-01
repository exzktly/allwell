"""The process one job runs in: ``python -m agent.job_process <the job's folder>``, started by ``agent.jobs`` alone. In the
packaged app it is the app itself with ``agent.jobs.FROZEN_SENTINEL``, through ``all_well_launcher.py``.

It says who it is, waits for its turn (``agent/turns.py``), does what ``job.json`` asks, and leaves ``result.json``. A kind
of job is a function here and a line in :data:`KINDS`. The function takes the job's instructions and a :class:`Job` to
report through, returns its result, and raises :class:`Stopped` when it ended because it was asked to, or one of its kinds
when it did less than its work.
"""

from __future__ import annotations

import json
import os
import sys
import threading
import time
import traceback
from collections.abc import Callable
from pathlib import Path

from agent import jobs, run_windows, turns
from agent.protocol import Refused
from util.aw_safe import swallow
from util.json_write import try_write_json_atomic, write_json_atomic
from util.process_identity import process_started

#: The most often progress is written and the stop file looked for. Both are asked once per image, from several threads.
_EVERY_S = 0.5


class Stopped(Exception):
    """The job ended because somebody asked it to. *result* is what there is of its work, when that is worth stating."""

    state = jobs.STOPPED

    def __init__(self, message: str = "", result: dict | None = None) -> None:
        super().__init__(message)
        self.result = result


class Short(Stopped):
    """The job went to its end and made less than it was asked for: the message says of what, *result* what there is."""

    state = jobs.PARTIAL


class Failed(Stopped):
    """The job could not do its work, for a reason that is no defect, and *result* says what there is all the same."""

    state = jobs.FAILED


class Suspended(Stopped):
    """The job was asked to leave its work in order for another time. *what_next* says how to go on with this one."""

    state = jobs.SUSPENDED

    def __init__(self, message: str = "", result: dict | None = None, what_next: str = "") -> None:
        super().__init__(message, result)
        self.what_next = what_next


class Job:
    """What a running job says about itself, and what it is told."""

    def __init__(self, folder: Path) -> None:
        self._folder = folder
        self._lock = threading.Lock()
        self._progress: dict = {}
        self._written = 0.0
        self._unwritten = False
        self._looked = 0.0
        self._stop = False

    def log(self, line: str) -> None:
        print(line.rstrip("\n"), flush=True)
        self._catch_up()

    def stop_asked(self) -> bool:
        self._catch_up()
        if not self._stop and time.monotonic() - self._looked >= _EVERY_S:
            self._looked = time.monotonic()
            self._stop = (self._folder / "stop").exists()
        return self._stop

    def suspend_asked(self) -> bool:
        """Whether it should end with its work in order, to go on later (``agent.jobs.suspend``)."""
        return (self._folder / "suspend").exists()

    def progress(self, **what) -> None:
        """Change what the status shows: ``done``, ``total`` and ``unit``, and whatever else tells of the work.

        A change within half a second of the last written is written by whatever the job does next after that: another
        change, a line of its log, a look at whether it should stop, or its end."""
        with self._lock:
            self._progress.update(what)
            self._unwritten = True
        self._catch_up()

    def event(self, kind: str, what: object = None) -> None:
        """Write down an event of the work, for a window that shows it as it goes (``agent/run_windows.py``)."""
        with swallow("noting an event of a job"), self._lock, open(self._folder / run_windows.EVENTS, "a", encoding="utf-8") as out:
            out.write(json.dumps([round(time.time(), 1), kind, what], default=str) + "\n")

    def show(self, kind: str, what: object) -> None:
        """The first event of the work, once its plate is known, and the window that draws it."""
        self.event(kind, what)
        with swallow("opening a job's window"):
            run_windows.open_first(self._folder)

    def _catch_up(self) -> None:
        with self._lock:
            if self._unwritten and time.monotonic() - self._written >= _EVERY_S:
                self._write()

    def flush(self) -> None:
        with self._lock:
            if self._progress:
                self._write()

    def _write(self) -> None:
        self._written, self._unwritten = time.monotonic(), False
        # Work is not given up because its progress could not be noted.
        try_write_json_atomic(self._folder / "progress.json", {**self._progress, "at": jobs.now()}, what="job progress",
                              durable=False)


def _convert(instructions: dict, job: Job) -> dict:
    # heavy: would load numpy, tifffile
    from datasets.agent_conversion import run

    return run(instructions, job)


def _change_dataset(instructions: dict, job: Job) -> dict:
    # heavy: would load numpy, pandas, tifffile
    from datasets.agent_change import run

    return run(instructions, job)


def _run_pipeline(instructions: dict, job: Job) -> dict:
    # heavy: would load PySide6, numpy, tifffile
    from analyze.agent_run import run

    return run(instructions, job)


def _watch(instructions: dict, job: Job) -> dict:
    # cycle: job_process -> watches -> job_process
    from agent.watches import run

    return run(instructions, job)


def _make_sample(instructions: dict, job: Job) -> dict:
    # heavy: would load numpy, tifffile
    from datasets.agent_sample import run

    return run(instructions, job)


def _try_segmentation(instructions: dict, job: Job) -> dict:
    # heavy: would load numpy
    from agent.tries import run

    return run(instructions, job)


def _keep_node(instructions: dict, job: Job) -> dict:
    # heavy: would load PySide6, numpy, tifffile
    from analyze.agent_node import keep

    return keep(instructions, job)


def _test_connection(instructions: dict, job: Job) -> dict:
    # heavy: would load PySide6, numpy, tifffile
    from analyze.agent_connection import run

    return run(instructions, job)


def _delete_storage(instructions: dict, job: Job) -> dict:
    # heavy: would load PySide6, numpy, tifffile
    from analyze.agent_storage import run

    return run(instructions, job)


KINDS: dict[str, Callable[[dict, Job], dict]] = {
    "conversion": _convert,
    "dataset-change": _change_dataset,
    "run": _run_pipeline,
    "watch": _watch,
    "sample": _make_sample,
    "segmentation-try": _try_segmentation,
    "node": _keep_node,
    "connection-test": _test_connection,
    "storage-delete": _delete_storage,
}


def main(folder: Path, kinds: dict[str, Callable[[dict, Job], dict]] = KINDS) -> int:
    """Do the job in *folder* and record how it ended there. The exit code: 0 once that is recorded, 1 without a job."""
    try:
        asked = jobs.read(folder / "job.json")
    except (OSError, ValueError):       # a file where the folder should be, or one that is no JSON
        asked = None
    if not isinstance(asked, dict) or "kind" not in asked:      # before anything is written, which would make the folder
        print(f"There is no job in {folder}. All-Well starts this for each job of its own.", file=sys.stderr)
        return 1
    write_json_atomic(folder / "process.json", {"pid": os.getpid(), "started": process_started(os.getpid())})
    job = Job(folder)
    end: dict = {}
    try:
        turns.wait(folder.name, job)
        end = {"state": jobs.DONE, "result": kinds[asked["kind"]](asked["instructions"], job)}
    except Stopped as exc:
        end = {"state": exc.state, "result": exc.result, "error": str(exc) or None}
        if what_next := getattr(exc, "what_next", ""):
            end["what_next"] = what_next
    except Refused as exc:
        end = {"state": jobs.FAILED, "error": str(exc)}
    except Exception as exc:
        traceback.print_exc()
        end = {"state": jobs.FAILED, "error": f"{type(exc).__name__}: {exc}"}
    job.flush()
    write_json_atomic(folder / "result.json", {**end, "ended_at": jobs.now()})
    return 0


if __name__ == "__main__":
    # Through the module's own name: run with -m this file is ``__main__``, and the Stopped a kind of job raises is
    # ``agent.job_process``'s, which would be another class here and be taken for a defect.
    from agent import job_process
    from util.frozen_io import speak_utf8

    speak_utf8()
    sys.exit(job_process.main(Path(sys.argv[1])))
