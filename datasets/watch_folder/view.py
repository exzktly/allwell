"""Qt builder for the Watch folder page.

A folder picker, the quiet period, whether the folder must change before the
countdown starts, an optional give-up time, a **Start watching** / **Add to queue**
row and a one-line live status — the countdown a person checks on — above the
usual raw log.

Pure view: it owns widgets and emits intent (``runRequested``,
``queueRequested``); the worker wiring lives in
:mod:`~datasets.watch_folder.controller`.
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QLabel, QWidget

from datasets.core.log_panel import LogPanelMixin
from datasets.core.tool_page import foot_row, tool_page
from datasets.watch_folder.controls import CARD, FOLDER_CARD, SPECS, WatchFolderStore
from datasets.watch_folder.state import WatchFolderState
from datasets.watch_folder.watch_folder_compute import WatchStatus
from ui.controls.binding import Binder
from ui.controls.build import render_form
from widgets.card import Card
from widgets.form_grid import FormGrid

#: Shown under the folder field when the folder is not there yet. Muted, not
#: red: watching a folder the acquisition software will create is a normal
#: thing to set up.
NOT_YET_NOTE = "This folder does not exist yet — the watch waits for it to appear."


class WatchFolderPage(LogPanelMixin, QWidget):
    """The Watch folder feature body."""

    runRequested = Signal()
    queueRequested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._running = False
        self._build_ui()

    def _build_ui(self) -> None:
        scroll, outer = tool_page(
            self, "Watch Folder",
            "Wait for a folder to finish receiving files, then let the jobs "
            "queued after this one run.",
            more="Put it first in a chain — a watch, then "
            "a conversion, then an Analyze run — so an acquisition is processed as soon as "
            "the microscope stops writing it.")

        # Every control is rendered from a spec (``datasets.watch_folder.controls``) and kept on the state by one binder.
        self._state = WatchFolderState()
        self._binder = Binder(WatchFolderStore(self._state))
        folder_card, folder_grid = self._form_card(FOLDER_CARD, outer)
        settled_card, settled_grid = self._form_card(CARD, outer)
        bound = render_form(folder_grid, [s for s in SPECS if s.place.section == FOLDER_CARD], self._binder)
        bound.update(render_form(settled_grid, [s for s in SPECS if s.place.section == CARD], self._binder))
        self._folder_field = bound["watch_folder"].widget
        self._quiet_spin = bound["watch_quiet_minutes"].widget
        self._quiet_spin.setObjectName("WatchQuietMinutes")
        self._require_change_cb = bound["watch_require_change"].widget
        self._give_up_spin = bound["watch_give_up_hours"].widget
        self._give_up_spin.setObjectName("WatchGiveUpHours")
        # The field owns what a path is (pending, refused); the state follows it, whoever set it.
        self._folder_field.stateChanged.connect(lambda: setattr(self._state, "folder", self._folder_field.path()))
        self._folder_field.changed.connect(self._on_inputs_changed)

        # The foot row (datasets/core/tool_page.py): why it cannot run yet, Add to queue, the primary last.
        self._action_row = foot_row(
            self, "Start watching", on_run=self.runRequested, on_queue=self.queueRequested,
            queue_tip="Add this watch to the Job Queue, to run ahead of the jobs that should wait for the folder.")
        outer.addWidget(self._action_row)
        self._binder.refresh()

        self.build_log_header(outer, "Status")
        self._status_label = QLabel("", self)
        self._status_label.setObjectName("WatchStatus")
        self._status_label.setWordWrap(True)
        self._status_label.setVisible(False)
        outer.addWidget(self._status_label)
        self.build_log_tail(outer, placeholder="Log will appear here.")
        outer.addStretch(1)

    # ── public API used by the controller ──────────────────────────────
    def folder_path(self) -> str:
        return self._state.folder

    def set_folder_path(self, path: str) -> None:
        self._folder_field.set_path(path)
        self._on_inputs_changed()

    def quiet_minutes(self) -> float:
        return self._state.quiet_minutes

    def set_quiet_minutes(self, minutes: float) -> None:
        self._binder.write("watch.quiet_minutes", minutes)

    def require_change(self) -> bool:
        return self._state.require_change

    def set_require_change(self, on: bool) -> None:
        self._binder.write("watch.require_change", bool(on))

    def give_up_hours(self) -> float:
        return self._state.give_up_hours

    def set_give_up_hours(self, hours: float) -> None:
        self._binder.write("watch.give_up_hours", hours)

    def show_status(self, status: WatchStatus) -> None:
        self.set_status_text(status.sentence())

    def set_status_text(self, text: str, *, failed: bool = False) -> None:
        """The outcome under the button: words, and the failure tone when it is one — no ✓ / ✗ in front."""
        from ui import text_roles
        self._status_label.setText(text)
        self._status_label.setVisible(bool(text))
        text_roles.set_role(self._status_label, text_roles.HELP, tone=text_roles.FAILURE if failed else None)

    def status_text(self) -> str:
        return self._status_label.text()

    def set_running(self, running: bool) -> None:
        self._running = running
        self._run_btn.setText("Watching…" if running else "Start watching")
        self._folder_field.setLocked(running)
        self._state.running = running
        self._binder.refresh()
        self._on_inputs_changed()

    # ── internals ────────────────────────────────────────────────────────────
    def _form_card(self, title: str, outer):
        card = Card(title, self)
        grid = FormGrid(card)
        card.body().addWidget(grid)
        outer.addWidget(card)
        return card, grid

    def _inputs_ready(self) -> bool:
        return self._folder_field.is_valid()

    def _on_inputs_changed(self) -> None:
        ready = self._inputs_ready()
        self._run_btn.setEnabled(ready and not self._running)
        self._queue_btn.setEnabled(ready and not self._running)
        path = self.folder_path()
        if path and ready and not Path(path).exists():
            self._folder_field.show_note(NOT_YET_NOTE)
