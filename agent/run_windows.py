"""The window that shows the person how work an agent started is going: the plate of the work's own page, well by well.

The job writes each event the page would draw to :data:`EVENTS` in its folder (``Job.event``). The window is a process of its
own (``agent/job_window.py``: ``python allwell_agent.py --show-run <the job's folder>``) that reads them. So it goes on when the agent or its
client has gone, closing it stops nothing, and one opened late draws the work from its beginning.

An analysis, a conversion and a change of datasets have one (:data:`SHOWN`), whatever began them: ``start_run`` and ``start_conversion`` open it at
once, and a job that has had none, as those of a recipe or a watch, opens it when its plate is known (``Job.show``). ``job_status`` opens it again.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

from agent.protocol import Refused
from util.aw_safe import swallowed
from util.json_write import try_write_json_atomic
from util.process_identity import process_started, still_running
from util.state_dir import STATE_DIR_ENV, gui_state_dir

#: What starts the window, after the worker's own command and before the job's folder.
FLAG = "--show-run"
EVENTS = "events.jsonl"
#: In the job's folder: the process of its window.
WINDOW = "window.json"

OPENED, OPEN_ALREADY = "opened on the person's screen", "open already on the person's screen, perhaps behind other windows"
NO_SCREEN, NOT_OPENED = "none: this computer has no screen to show it on", "none: it could not be opened"

#: The kinds of job with a plate to show.
SHOWN = ("run", "conversion", "dataset-change")
#: Set for the jobs a worker starts: it draws offscreen itself, and they inherit that.
_SCREEN_ENV = "ALLWELL_AGENT_SCREEN"

_opened: list[subprocess.Popen] = []


def has_a_screen() -> bool:
    if os.environ.get("QT_QPA_PLATFORM", "").startswith(("offscreen", "minimal")):
        return False
    return not sys.platform.startswith("linux") or bool(os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"))


#: Asked when this is imported: the worker draws offscreen itself, and says so in its environment from then on.
SCREEN = has_a_screen() or os.environ.get(_SCREEN_ENV) == "1"


def tell_the_jobs() -> None:
    """Let the processes this one starts know of the person's screen."""
    if SCREEN:
        os.environ[_SCREEN_ENV] = "1"


def _command(folder: Path) -> list[str]:
    if getattr(sys, "frozen", False):
        return [sys.executable, "--run-agent-worker", FLAG, str(folder)]
    return [sys.executable, str(Path(__file__).resolve().parent.parent / "allwell_agent.py"), FLAG, str(folder)]


def open_first(folder: Path) -> None:
    """Open the window of the job in *folder*, for the job itself, unless it has had one: the person may have closed it."""
    if SCREEN and not (folder / WINDOW).exists():
        open_for(folder.name)


def open_for(job_id: str) -> str:
    """Open the window of a job, unless it is open. In words, what came of it: the work goes on without one."""
    from agent import jobs

    folder = jobs.jobs_dir() / job_id
    asked = jobs.asked(job_id)
    if asked["kind"] not in SHOWN:
        raise Refused("Only an analysis, a conversion and a change of datasets have a window. job_status without show_window says how this "
                      "job is going.")
    if not SCREEN:
        return NO_SCREEN
    before = jobs.read(folder / WINDOW)
    if before and still_running(before["pid"], before["started"]):
        return OPEN_ALREADY
    kwargs: dict = {}
    if os.name == "posix":
        kwargs["start_new_session"] = True
    else:
        kwargs["creationflags"] = (getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0) | getattr(subprocess, "CREATE_NO_WINDOW", 0))
    env = {name: value for name, value in os.environ.items() if name != "QT_QPA_PLATFORM"}
    # Where this job is: the app's own folder is another, when the app opens the window from its MCP window.
    env[STATE_DIR_ENV] = str(gui_state_dir())
    _opened[:] = [p for p in _opened if p.poll() is None]
    try:
        _opened.append(subprocess.Popen(_command(folder), env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                        stderr=subprocess.DEVNULL, **kwargs))
    except OSError:
        swallowed("opening a job's window")
        return NOT_OPENED
    # Noted here, before the window can do it itself: the job may ask for one meanwhile.
    pid = _opened[-1].pid
    try_write_json_atomic(folder / WINDOW, {"pid": pid, "started": process_started(pid)}, what="a job's window", durable=False)
    return OPENED
