"""The agent's jobs and notes as the app's MCP window reads and changes them, from outside the agent's own processes.

The agent's records are in a folder of its own inside the app's (``allwell_agent.py``). On Windows there can be a second one: Claude
Desktop, as it is installed today, is a packaged app, and Windows puts the new files its programs make under ``AppData\\Local`` in a private
copy of the package's, where only they see them at the usual place. So jobs are looked for in both, and the notes are read and written
where the agent has them: a note written beside its private copy would never reach it.

The preferences need none of this. The app alone writes them, and a packaged program sees what is at the usual place.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from agent import jobs, lab_notes, run_windows
from agent.protocol import LabNotes, SaveLabNote
from util.state_dir import AGENT_SUBDIR, APP_DIRNAME, STATE_DIR_ENV, gui_state_dir, state_dir_is


@dataclass(frozen=True)
class AgentJob:
    """One job as the window lists it."""

    job_id: str
    kind: str
    title: str
    state: str
    folder: str | None
    started_at: str
    ended_at: str | None
    #: The agent folder its record is in.
    home: Path

    @property
    def live(self) -> bool:
        return self.state in jobs.LIVE

    @property
    def has_a_window(self) -> bool:
        return self.kind in run_windows.SHOWN


def homes() -> list[Path]:
    """The folders the agent may keep its records in, the usual one first. Only folders that are there."""
    found = [gui_state_dir() / AGENT_SUBDIR]
    local = os.environ.get("LOCALAPPDATA")
    if local and not os.environ.get(STATE_DIR_ENV, "").strip():
        found += sorted((Path(local) / "Packages").glob(f"*Claude*/LocalCache/Local/{APP_DIRNAME}/{AGENT_SUBDIR}"))
    return [folder for folder in found if folder.is_dir()]


def every_job() -> list[AgentJob]:
    """Every job on record, newest first."""
    found: dict[str, AgentJob] = {}
    for home in homes():
        with state_dir_is(home):
            for job in jobs.listing()["jobs"]:
                found.setdefault(job["job_id"], AgentJob(**job, home=home))
    return sorted(found.values(), key=lambda job: job.started_at, reverse=True)


def stop(job: AgentJob) -> str:
    """Ask *job* to stop and answer its state then. Waits up to ``jobs.STOP_WAIT_S``."""
    with state_dir_is(job.home):
        return jobs.stop(job.job_id)["state"]


def show(job: AgentJob) -> str:
    """Open the window that shows how *job* is going. In words, what came of it."""
    with state_dir_is(job.home):
        return run_windows.open_for(job.job_id)


def _where_the_notes_are() -> Path:
    usual = gui_state_dir() / AGENT_SUBDIR
    private = [home for home in homes() if home != usual and (home / lab_notes.NAME).is_file()]
    return private[0] if private else usual


def notes() -> list[dict]:
    """The lab notes. ``Refused`` when their file cannot be read."""
    with state_dir_is(_where_the_notes_are()):
        return lab_notes.read(LabNotes())["notes"]


def save_note(topic: str, text: str, replaces: str | None = None) -> dict:
    with state_dir_is(_where_the_notes_are()):
        return lab_notes.save(SaveLabNote(note=text, topic=topic, replaces=replaces))["saved"]


def remove_note(note_id: str) -> None:
    with state_dir_is(_where_the_notes_are()):
        lab_notes.save(SaveLabNote(remove=note_id))
