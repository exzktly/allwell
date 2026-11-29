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

from PySide6.QtCore import QSignalBlocker, Signal
from PySide6.QtWidgets import QLabel, QWidget

from datasets.core.log_panel import LogPanelMixin
from datasets.core.tool_page import cards, foot_row, tool_page
from datasets.watch_folder.controls import CARD, GIVE_UP_TIP, QUIET_TIP, SPECS, WatchFolderStore
from datasets.watch_folder.state import DECIMALS, GIVE_UP_RANGE, QUIET_RANGE, WatchFolderState
from datasets.watch_folder.watch_folder_compute import WatchStatus
from ui.controls.binding import Binder
from ui.controls.build import render_form
from widgets.card import Card
from widgets.form_grid import FormGrid
from widgets.path_field import PathField, folder_picker
from widgets.spin_box import DoubleSpinBox

#: Shown under the folder field when the folder is not there yet. Muted, not
#: red: watching a folder the acquisition software will create is a normal
#: thing to set up.
NOT_YET_NOTE = "This folder does not exist yet — the watch waits for it to appear."


def _folder_problem(path: Path) -> str:
    """A red hint only for a path that can never be watched."""
    if path.exists() and not path.is_dir():
        return "This is a file, not a folder."
    return ""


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
            "queued after this one run. Put it first in a chain — a watch, then "
            "a conversion, then an Analyze run — so an acquisition is processed as soon as "
            "the microscope stops writing it.")

        self._folder_field = PathField(
            "Folder to watch", pick=folder_picker("Select a folder to watch"),
            validator=_folder_problem)
        self._folder_field.changed.connect(self._on_inputs_changed)
        outer.addWidget(self._folder_field)

        # The settled card: one form grid, its check box rendered from a spec and kept on the state by the binder;
        # the two decimal boxes are hand-built (``datasets.watch_folder.controls``'s docstring says why).
        self._state = WatchFolderState()
        self._binder = Binder(WatchFolderStore(self._state))
        self._settled_card = Card(CARD, self)
        grid = FormGrid(self._settled_card)
        self._settled_card.body().addWidget(grid)
        self._quiet_spin = DoubleSpinBox(self)
        self._quiet_spin.setObjectName("WatchQuietMinutes")
        self._quiet_spin.setDecimals(DECIMALS)
        self._quiet_spin.setRange(*QUIET_RANGE)
        self._quiet_spin.setSingleStep(1.0)
        self._quiet_spin.setToolTip(QUIET_TIP)
        self._quiet_spin.valueChanged.connect(lambda v: self._on_spin("watch.quiet_minutes", v))
        grid.add_row("Settled after no change for (minutes)", self._quiet_spin)
        bound = render_form(grid, SPECS, self._binder)
        self._require_change_cb = bound["watch_require_change"].widget
        self._give_up_spin = DoubleSpinBox(self)
        self._give_up_spin.setObjectName("WatchGiveUpHours")
        self._give_up_spin.setDecimals(DECIMALS)
        self._give_up_spin.setRange(*GIVE_UP_RANGE)
        self._give_up_spin.setSingleStep(1.0)
        self._give_up_spin.setToolTip(GIVE_UP_TIP)
        self._give_up_spin.valueChanged.connect(lambda v: self._on_spin("watch.give_up_hours", v))
        grid.add_row("Give up after (hours, 0 = never)", self._give_up_spin)
        outer.addWidget(self._settled_card)
        self._binder.after_refresh(self._show_spins)

        # The foot row (datasets/core/tool_page.py): why it cannot run yet, Add to queue, the primary last.
        self._action_row = foot_row(
            self, "Start watching", on_run=self.runRequested, on_queue=self.queueRequested,
            queue_tip="Add this watch to the Job Queue, to run ahead of the jobs that should wait for the folder.")
        outer.addWidget(self._action_row)
        # The folder in its card, as the design language's tool page has it (datasets/core/tool_page.py).
        cards(outer, ("Folder", 1, 1))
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
        return self._folder_field.path()

    def set_folder_path(self, path: str) -> None:
        self._folder_field.set_path(path)
        self._on_inputs_changed()

    def quiet_minutes(self) -> float:
        return self._state.quiet_minutes

    def set_quiet_minutes(self, minutes: float) -> None:
        self._state.set_quiet_minutes(minutes)
        self._binder.refresh()

    def require_change(self) -> bool:
        return self._state.require_change

    def set_require_change(self, on: bool) -> None:
        self._state.require_change = bool(on)
        self._binder.refresh()

    def give_up_hours(self) -> float:
        return self._state.give_up_hours

    def set_give_up_hours(self, hours: float) -> None:
        self._state.set_give_up_hours(hours)
        self._binder.refresh()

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
    def _on_spin(self, path: str, value: float) -> None:
        """A person changed a decimal box: write the state, as the binder does for a spec's control."""
        if self._binder.refreshing:
            return
        self._binder.store.write(path, value)
        self._binder.refresh()

    def _show_spins(self) -> None:
        """The two hand-built boxes show the state (the binder refreshes only what it rendered)."""
        for spin, value in ((self._quiet_spin, self._state.quiet_minutes),
                            (self._give_up_spin, self._state.give_up_hours)):
            blocker = QSignalBlocker(spin)
            try:
                if spin.value() != value:
                    spin.setValue(value)
                spin.setEnabled(not self._state.running)
            finally:
                blocker.unblock()

    def _inputs_ready(self) -> bool:
        return self._folder_field.is_valid()

    def _on_inputs_changed(self) -> None:
        ready = self._inputs_ready()
        self._run_btn.setEnabled(ready and not self._running)
        self._queue_btn.setEnabled(ready and not self._running)
        path = self.folder_path()
        if path and ready and not Path(path).exists():
            self._folder_field.show_note(NOT_YET_NOTE)
