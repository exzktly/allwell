"""The window of an agent's job, whatever its kind: what it is, how far it is, how it ended. The kinds fill in the plate.

``analyze/run_window.py`` draws an analysis and ``datasets/job_window.py`` a conversion or a change of datasets, each with the dashboard its own
page has. This reads the job's folder (``agent/run_windows.py`` says what is in it) and writes nothing there but which process it is. It has
no way to stop the work: closing it is only closing it.
"""

from __future__ import annotations

import json
import os
import time
from pathlib import Path

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QWidget

from agent import jobs, run_windows
from core.safe import swallow
from ui import buttons, dialog_chrome, text_roles
from util.json_write import try_write_json_atomic
from util.process_identity import process_started
from widgets.plate_progress import PlateProgress

POLL_MS = 400
#: How long one look may draw before the window gets a turn: one that is opened late has a whole run to catch up with.
_BUDGET_S = 0.05
#: How often a job that says nothing is asked after, and an ended one whether another has gone on from it.
_ALIVE_EVERY_S = 5.0


class JobWindow(QWidget):
    #: What the work is called where it is said that closing the window does not stop it.
    WORK = "work"

    def __init__(self, folder: Path, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._folder = folder
        self._events = folder / run_windows.EVENTS
        self._read_to = 0
        self._waiting: list[str] = []
        self._looked = 0.0
        self._begun = False
        self.ended = False
        self._event_at = time.time()
        title = (jobs.read(folder / "job.json") or {}).get("title", "All-Well at work")
        self.setWindowTitle(f"All-Well: {title}")
        self._column = dialog_chrome.frame(self, title)
        self._dashboard = self.make_dashboard()
        self._column.addWidget(self._dashboard, 1)
        self.note = text_roles.help_text("", self)
        self.note.setVisible(False)
        self._column.addWidget(self.note)
        self._column.addWidget(text_roles.help_text(
            f"Closing this window does not stop the {self.WORK}. To stop it, ask the agent that started it.", self))
        close = buttons.default("Close", self)
        close.clicked.connect(self.close)
        self._column.addWidget(dialog_chrome.footer(self, None, close))
        dialog_chrome.size_within_screen(self, 860, 520)
        self._timer = QTimer(self)
        self._timer.setInterval(POLL_MS)
        self._timer.timeout.connect(self.look)
        self._timer.start()
        self.look()

    # ── what a kind of work fills in ────────────────────────────────────────

    def make_dashboard(self) -> PlateProgress:
        """The dashboard of the work's own page, before the work has begun."""
        raise NotImplementedError

    def draw(self, kind: str, what: object) -> None:
        """Draw one event of the work. One that names the plate sets ``_begun``."""
        raise NotImplementedError

    def draw_end(self, state: str, result: dict) -> None:
        """Say how it ended, for one that did its work: all of it, or less."""
        raise NotImplementedError

    def settle(self) -> None:
        """What is to be put right when the work is over, however it ended."""

    # ── reading ─────────────────────────────────────────────────────────────

    def look(self) -> None:
        """Draw what has happened since the last look, and whether the work has ended."""
        with swallow("reading a job's events"):
            self._read()
        until = time.monotonic() + _BUDGET_S
        while self._waiting and time.monotonic() < until:
            with swallow("drawing an event of a job"):
                at, kind, what = json.loads(self._waiting.pop(0))
                self._event_at = float(at)
                self.draw(kind, what)
        self._event_at = time.time()
        if self._waiting:
            QTimer.singleShot(0, self, self.look)
        elif self.ended:
            with swallow("looking for the job that went on from this one"):
                self._make_room()
        else:
            with swallow("asking how a job is going"):
                self._ask_the_job()

    def _read(self) -> None:
        if not self._events.exists():
            return
        with open(self._events, "rb") as events:
            events.seek(self._read_to)
            new = events.read()
        whole = new.rfind(b"\n") + 1            # a line that is still being written waits for its end
        self._read_to += whole
        self._waiting += new[:whole].decode("utf-8", "replace").splitlines()

    def stage(self) -> str:
        """What the job says that it is doing."""
        return (jobs.read(self._folder / "progress.json") or {}).get("stage") or ""

    def _ask_the_job(self) -> None:
        end = jobs.read(self._folder / "result.json")
        if end is not None:
            # Its last events were written before its end was: they are read before it is drawn.
            self._read()
            if not self._waiting:
                self._end(end)
            return
        if not self._begun:
            self._dashboard.set_headline(f"{self.stage().rstrip('.')}…" if self.stage() else "Waiting for its turn…")
        if time.monotonic() - self._looked >= _ALIVE_EVERY_S:
            self._looked = time.monotonic()
            if jobs.state(self._folder.name) == jobs.DIED:
                self._end({"state": jobs.DIED, "error": f"The {self.WORK}'s process ended without saying how it went."})

    def _end(self, end: dict) -> None:
        self.ended = True
        self.settle()
        self._dashboard.set_status("")
        self._dashboard.set_eta("")
        state, result = end["state"], end.get("result") or {}
        if state == jobs.STOPPED:
            self._dashboard.set_cancelled("Stopped")
        elif state in (jobs.FAILED, jobs.DIED):
            self._dashboard.set_failed(f"The {self.WORK} failed")
        elif state == jobs.SUSPENDED:
            self._dashboard.set_headline("Suspended")
        else:
            self.draw_end(state, result)
        why = end.get("error") or result.get("shortfall") or ""
        self.note.setText(why if isinstance(why, str) else "Something is missing from what was made. The agent can say what.")
        self.note.setVisible(bool(why))
        # One that is whole goes when a job that waited for it has a window of its own, so that a recipe leaves one and not ten.
        self._makes_room = state == jobs.DONE and not why
        self._timer.setInterval(int(_ALIVE_EVERY_S * 1000))

    def _make_room(self) -> None:
        if not self._makes_room:
            self._timer.stop()
            return
        for job_id in jobs.every():
            folder = jobs.jobs_dir() / job_id
            if (folder / run_windows.WINDOW).exists() and self._folder.name in (jobs.read(folder / "job.json") or {}).get("after", ()):
                self.close()
                return


def _window_of(folder: Path, kind: str) -> JobWindow:
    if kind == "run":
        from analyze.run_window import RunWindow

        return RunWindow(folder)
    from datasets.job_window import DatasetsWindow

    return DatasetsWindow(folder)


def show(folder: Path) -> int:
    """Show the window of the job in *folder* until the person closes it."""
    asked = jobs.read(folder / "job.json")
    if not run_windows.has_a_screen() or asked is None or asked["kind"] not in run_windows.SHOWN:
        return 3
    from ui.approval_window import start_app

    try_write_json_atomic(folder / run_windows.WINDOW, {"pid": os.getpid(), "started": process_started(os.getpid())}, what="a job's window",
                          durable=False)
    app = start_app()
    window = _window_of(folder, asked["kind"])
    window.show()
    window.raise_()
    return app.exec()
