"""The MCP window's behaviour: connecting Claude Desktop, and what the person lets an agent use, do and remember.

What it shows is on disk and written by others too — Claude Desktop its settings, the agent its jobs and notes, Manage Remotes the
connections — so it is read again whenever the window is shown, and the jobs every few seconds while it is. Anything that starts a program,
waits or may stand on a slow disk runs off the GUI thread. Nothing here gives an agent a way in: no request of its reaches this window.
"""

from __future__ import annotations

import sys
from collections.abc import Callable
from dataclasses import replace
from datetime import datetime
from pathlib import Path

import shiboken6
from PySide6.QtCore import QObject, Qt, QTimer
from PySide6.QtWidgets import QApplication, QFileDialog, QMessageBox, QWidget

from agent import connecting, from_the_app, preferences
from agent.protocol import Refused
from core.worker_bridge import run_off_thread
from ui.mcp_window.state import McpState
from ui.mcp_window.view import McpWindow
from services.remote_config import left_out_refusal, left_out_remotes, load_remotes, opening_remote, write_remote

JOBS_EVERY_MS = 5_000
PACKAGED = ("This is the packaged All-Well. Connect it with its extension: in Claude Desktop, Settings, Extensions, install All-Well's .mcpb "
            "file. The folders are chosen there.")
QUIT_CLAUDE = ("Claude Desktop seems to be open. It would write over the change, so quit it from its icon near the clock (in the menu bar on a "
               "Mac): closing its window is not enough.\n\nIf only Claude Code is open, go on.")
CERTIFICATE = ("“Invalid peer certificate” or “CERTIFICATE_VERIFY_FAILED” means that your network puts a certificate of its own in the way, as many "
               "workplaces do. Ask your IT department for that certificate.\n\nOr connect once without the check, only on a network you trust: the "
               "download then does not make sure who is at the other end. Quit Claude Desktop, and run this in the terminal you start All-Well from. "
               "It skips the check for that one run. After it, this window shows the connection.")
OPEN_AGAIN = "Now open Claude Desktop. If it was open, quit it completely first."


def the_apps_python() -> str:
    """The Python that runs this app. ``pythonw`` has no output to read, and the one beside it does."""
    running = Path(sys.executable)
    beside = running.with_name("python.exe")
    return str(beside if running.name.lower() == "pythonw.exe" and beside.is_file() else running)


class McpController(QObject):
    """Owns the window and its state."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.state = McpState(cannot_connect=PACKAGED if getattr(sys, "frozen", False) else "")
        self.window = McpWindow(self.state, {
            "connect": self.connect_claude, "certificate": self.about_the_certificate, "check": self.check, "disconnect": self.disconnect_claude,
            "add_folder": self.add_folder, "remove_folder": self.remove_folder,
            "show_job": self.show_job, "stop_job": self.stop_job,
            "save_note": self.save_note, "new_note": self.new_note, "delete_note": self.delete_note}, self._written, parent)
        self.window.picked.connect(self._picked)
        self.window.shown.connect(self._on_shown)
        self.window.hidden.connect(self._on_hidden)
        #: The calls that are under way, held so that they can deliver.
        self._calls: dict[str, object] = {}
        self._timer = QTimer(self)
        self._timer.setInterval(JOBS_EVERY_MS)
        self._timer.timeout.connect(self.read_jobs)
        self._show_connection()
        self._show_jobs()

    def open(self) -> None:
        """Show the window, or bring it to the front."""
        self.window.show()
        self.window.raise_()
        self.window.activateWindow()

    def _gone(self) -> bool:
        """Whether Qt has deleted the window: an answer then arrives for widgets that are no more."""
        return not shiboken6.isValid(self.window)

    # ── reading ─────────────────────────────────────────────────────────────
    def _on_shown(self) -> None:
        self.read_all()
        self._timer.start()

    def _on_hidden(self) -> None:
        self._timer.stop()

    def read_all(self) -> None:
        self.read_preferences()
        self.read_notes()
        self.read_connection()
        self.read_jobs()

    def _off_thread(self, name: str, work: Callable, done: Callable, failed: Callable[[str], None], on_line=None) -> None:
        """Run *work* on a thread, once at a time for each *name*. With *on_line*, *work* is given what sends it a line."""
        if name in self._calls or self._gone():
            return

        def end(then: Callable) -> Callable:
            def deliver(what) -> None:
                self._calls.pop(name, None)
                if not self._gone():
                    then(what)
            return deliver

        told = {} if on_line is None else {"on_stage": lambda line: None if self._gone() else on_line(line)}
        run = work if on_line is None else (lambda reporter: work(reporter.stage))
        self._calls[name] = run_off_thread(run, on_done=end(done), on_failed=end(failed), **told)

    # ── the connection ──────────────────────────────────────────────────────
    def read_connection(self) -> None:
        def show(found: connecting.Standing) -> None:
            state = self.state
            state.connected, state.problems = bool(found.files), found.problems
            if found.files:
                state.folders = list(found.folders)
            state.folder = state.folder if state.folder in state.folders else ""
            self._show_connection()

        def failed(why: str) -> None:
            self.state.problems = (f"Claude Desktop's settings could not be read: {why}",)
            self._show_connection()

        self._off_thread("standing", connecting.standing, show, failed)

    def _show_connection(self) -> None:
        state = self.state
        if state.doing:
            text, failed = f"{state.doing}…", False
        elif state.problems:
            text, failed = "\n".join(state.problems), True
        elif state.connected:
            text, failed = "Connected. Ask Claude Desktop: which All-Well tools do you have?", False
        else:
            text, failed = state.cannot_connect or "Not connected. Add the folders Claude may use, then connect.", False
        self.window.say(self.window.status, text, failed=failed)
        chosen = state.folders.index(state.folder) if state.folder in state.folders else -1
        self.window.fill(self.window.folders, state.folders, chosen, "No folder yet")
        self.window.binder.refresh()

    def _change_claude(self, doing: str, work: Callable[[Callable[[str], None]], None], after: str) -> None:
        """Have *work* change Claude Desktop's settings, once the person has quit it: it writes them from memory while it runs."""
        self.state.doing = doing
        self._show_connection()

        def ended(problem: str = "") -> None:
            self.state.doing = ""
            self.window.append_log(f"Failed: {problem}" if problem else f"Done: {after}")
            self.state.problems = (problem,) if problem else ()
            self._show_connection()
            if not problem:
                self.read_connection()

        def asked(is_open: bool) -> None:
            if is_open and not self._go_on():
                self.state.doing = ""
                self.window.append_log("Nothing was changed.")
                self._show_connection()
                return
            self._off_thread("claude", work, lambda _none: ended(), ended, on_line=self.window.append_log)

        self._off_thread("claude", connecting.desktop_is_open, asked, ended)

    def _go_on(self) -> bool:
        return QMessageBox.question(self.window, "Claude is still open", QUIT_CLAUDE, QMessageBox.Ok | QMessageBox.Cancel,
                                    QMessageBox.Ok) == QMessageBox.Ok

    def connect_claude(self) -> None:
        args = connecting.arguments(["--app-python", the_apps_python(), "--allow", *self.state.folders])
        self.window.clear_log()
        self._change_claude("Connecting", lambda tell: connecting.connect(args, tell, wait=lambda _tell: None), f"connected. {OPEN_AGAIN}")

    def about_the_certificate(self) -> None:
        """How to connect where the network's own certificate stops the download. It is told and not offered as a button: a person decides it, for
        one run, in a terminal."""
        command = connecting.unchecked_command(self.state.folders)
        box = QMessageBox(self.window)
        box.setIcon(QMessageBox.Information)
        box.setWindowTitle("If the download stops with a certificate error")
        box.setTextFormat(Qt.PlainText)
        box.setText("Your network's own certificate may be in the way.")
        box.setInformativeText(f"{CERTIFICATE}\n\n{command}")
        box.setTextInteractionFlags(Qt.TextSelectableByMouse)
        copy = box.addButton("Copy command", QMessageBox.ActionRole)
        box.setDefaultButton(box.addButton(QMessageBox.Close))
        box.exec()
        if box.clickedButton() is copy:
            QApplication.clipboard().setText(command)

    def disconnect_claude(self) -> None:
        self.window.clear_log()
        self._change_claude("Disconnecting", lambda tell: connecting.connect(connecting.arguments(["--remove"]), tell), f"disconnected. {OPEN_AGAIN}")

    def check(self) -> None:
        def ended(problem: str = "") -> None:
            self.state.doing = ""
            if problem:
                self.window.append_log(f"Failed: {problem}")
            self._show_connection()

        self.window.clear_log()
        self.state.doing = "Checking"
        self._show_connection()
        self._off_thread("claude", connecting.check, lambda works: ended("" if works else "All-Well does not start for Claude Desktop: the lines "
                                                                         "above say why."), ended, on_line=self.window.append_log)

    # ── folders ─────────────────────────────────────────────────────────────
    def add_folder(self) -> None:
        given = QFileDialog.getExistingDirectory(self.window, "Choose a folder Claude may use", self.state.folder or "")
        if not given:
            return
        folder = str(Path(given).resolve())
        if folder not in self.state.folders:
            self._allow([*self.state.folders, folder])

    def remove_folder(self) -> None:
        self._allow([folder for folder in self.state.folders if folder != self.state.folder])

    def _allow(self, folders: list[str]) -> None:
        if not self.state.connected:
            self.state.folders, self.state.folder = folders, ""
            self._show_connection()
            return
        self._change_claude("Changing the folders", lambda tell: connecting.allow_only(folders, tell), f"the folders were changed. {OPEN_AGAIN}")

    # ── what it may do, and where its runs go ───────────────────────────────
    def read_preferences(self) -> None:
        state = self.state
        problem = ""
        try:
            with preferences.in_the_agents_folder():
                held = preferences.held()
            state.may, state.run_on = held.may, held.run_on or ""
        except preferences.Unreadable as exc:
            state.may = None
            problem = f"{exc}. Until you choose again, Claude can only look."
        left_out = {}
        try:
            hosts = load_remotes()
            left_out = {name: left_out_refusal(name) for name in left_out_remotes()}
        except (OSError, ValueError) as exc:
            hosts = {}
            problem = problem or f"The saved connections could not be read: {exc}"
        state.connections, state.left_out = list(hosts), left_out
        place = state.run_on or opening_remote(state.connections)
        problem = problem or left_out.get(place, "")          # where a run would go, and why none starts there
        host = hosts.get(place or "")
        from services.remote_hold import can_request
        state.can_keep_node = host is not None and can_request(host)[0]
        state.keep_node = host is not None and host.keep_node
        self.window.say(self.window.may_problem, problem, failed=True)
        self.window.binder.refresh()

    def _written(self, path: str, value) -> None:
        """A person's choice in the window. *value* is in the state already."""
        try:
            if path in ("mcp.may", "mcp.run_on") and self.state.may is not None:
                with preferences.in_the_agents_folder():
                    preferences.save(preferences.Preferences(may=self.state.may, run_on=self.state.run_on or None))
            elif path == "mcp.keep_node":
                hosts = load_remotes()
                write_remote(replace(hosts[self.state.run_on or next(iter(hosts))], keep_node=bool(value)))
            else:
                return
        except (OSError, ValueError, KeyError, StopIteration) as exc:
            QMessageBox.warning(self.window, "Not saved", f"The choice could not be saved: {exc}")
        self.read_preferences()

    # ── lists ───────────────────────────────────────────────────────────────
    def _picked(self, which: str, row: int) -> None:
        state = self.state
        if which == "folder":
            state.folder = state.folders[row] if 0 <= row < len(state.folders) else ""
            self.window.binder.refresh()
        elif which == "job":
            state.job = state.jobs[row] if 0 <= row < len(state.jobs) else None
            self._show_jobs()
        elif 0 <= row < len(state.notes):
            note = state.notes[row]
            state.note, state.note_topic, state.note_text = note["id"], note["topic"], note["note"]
            self._show_notes()

    # ── jobs ────────────────────────────────────────────────────────────────
    def read_jobs(self) -> None:
        def show(found: list[from_the_app.AgentJob]) -> None:
            self.state.jobs = found
            self.state.job = next((job for job in found if self.state.job and job.job_id == self.state.job.job_id), None)
            self._show_jobs()

        self._off_thread("jobs", from_the_app.every_job, show, lambda why: self.window.say(
            self.window.job_details, f"The jobs could not be read: {why}", failed=True))

    def _show_jobs(self) -> None:
        jobs, job = self.state.jobs, self.state.job
        self.window.fill(self.window.jobs, [f"{j.title} — {j.state}" for j in jobs], jobs.index(job) if job in jobs else -1, "No jobs yet")
        if job is None:
            text = ""
        else:
            text = f"Started {_when(job.started_at)}" + (f", ended {_when(job.ended_at)}" if job.ended_at else "") + (f"\n{job.folder}" if job.folder else "")
        self.window.say(self.window.job_details, text)
        self.window.binder.refresh()

    def show_job(self) -> None:
        job = self.state.job
        self._off_thread("window", lambda: from_the_app.show(job), lambda said: self.window.say(self.window.job_details, f"Progress window: {said}."),
                         lambda why: self.window.say(self.window.job_details, why, failed=True))

    def stop_job(self) -> None:
        job = self.state.job
        if QMessageBox.question(self.window, "Stop this job", f"Stop “{job.title}”?\n\nWhat it has finished stays. What it is working on now is lost.",
                                QMessageBox.Yes | QMessageBox.Cancel, QMessageBox.Cancel) != QMessageBox.Yes:
            return
        self.state.stopping = job.job_id
        self.window.binder.refresh()

        def ended(problem: str = "") -> None:
            self.state.stopping = ""
            self.window.binder.refresh()
            if problem:
                self.window.say(self.window.job_details, f"It could not be stopped: {problem}", failed=True)
            else:
                self.read_jobs()

        self._off_thread("stop", lambda: from_the_app.stop(job), lambda _state: ended(), ended)

    # ── lab notes ───────────────────────────────────────────────────────────
    def read_notes(self) -> None:
        state = self.state
        try:
            state.notes, state.notes_problem = from_the_app.notes(), ""
        except Refused as exc:
            state.notes, state.notes_problem = [], str(exc)
        if state.note and state.note not in [note["id"] for note in state.notes]:
            state.note, state.note_text = "", ""
        self._show_notes()

    def _show_notes(self, said: str = "", *, failed: bool = False) -> None:
        state = self.state
        ids = [note["id"] for note in state.notes]
        self.window.fill(self.window.notes, [f"{note['topic'].capitalize()}: {note['note']}" for note in state.notes],
                       ids.index(state.note) if state.note in ids else -1, "No notes yet")
        self.window.say(self.window.note_status, said or state.notes_problem, failed=failed or bool(state.notes_problem))
        self.window.binder.refresh()

    def _change_notes(self, change: Callable[[], object], said: str) -> None:
        try:
            change()
        except Refused as exc:
            self._show_notes(str(exc), failed=True)
            return
        self.state.note, self.state.note_text = "", ""
        self.read_notes()
        self._show_notes(said)

    def save_note(self) -> None:
        state = self.state
        self._change_notes(lambda: from_the_app.save_note(state.note_topic, state.note_text, state.note or None), "Saved.")

    def new_note(self) -> None:
        self.state.note, self.state.note_text = "", ""
        self._show_notes()

    def delete_note(self) -> None:
        self._change_notes(lambda: from_the_app.remove_note(self.state.note), "Deleted.")


def _when(stamp: str) -> str:
    """A job's time, which is kept in UTC, by this computer's clock."""
    return f"{datetime.fromisoformat(stamp).astimezone():%Y-%m-%d %H:%M}"
