"""The window the Remotes dialog's **Test** button opens.

Runs a :class:`services.scheduler_probe.ProbeRun` on a worker thread, streams
what the launch prints, and ends with what the job found on its node: which
node, how many of its CPUs the job got, the GPUs and whether Torch can use
them, and Cellpose. Closing the window ends the ssh session, which hands back
an allocation the job is still waiting for or holding.

Not modal: a queue wait can take minutes, and the rest of the app should stay
usable while it does.
"""

from __future__ import annotations

import threading
import time

from PySide6.QtCore import QObject, QTimer, Signal
from PySide6.QtWidgets import (
    QDialog,
    QPlainTextEdit,
    QWidget,
)

from analyze.dialog_controls import SCHEDULER_CLOSE, DialogStore, SchedulerTestState
from core.safe import swallowed
from services.remote_srun_retry import ALLOCATION_GRANTED
from services.scheduler_probe import ProbeResult, ProbeRun, summarize
from ui import dialog_chrome, text_roles
from ui.controls.binding import Binder
from ui.controls.build import render_actions
from widgets.result_text import ResultText
from widgets.card import Card


class _Bridge(QObject):
    """The worker thread's way back onto the GUI thread (queued signals)."""

    line = Signal(str)
    done = Signal(object)


class SchedulerTestDialog(QDialog):
    def __init__(self, parent: QWidget | None, probe: ProbeRun, host_name: str) -> None:
        super().__init__(parent)
        self.setWindowTitle(f"Test scheduler — {host_name}")
        dialog_chrome.size_within_screen(self, 720, 460)
        self._probe = probe
        self._started = time.monotonic()
        self._granted = False
        self._finished = False

        layout = dialog_chrome.frame(self, "Test scheduler", detail=host_name)
        layout.addWidget(text_roles.help_text(
            "The job goes through the same launch as a run — the scheduler "
            "command, the conda environment, the node — and only looks at "
            "where it landed. A node that has to start can take several "
            "minutes.", self))
        card = Card(parent=self)
        self._status_lbl = text_roles.section_heading("Sending the test job…", card)
        card.body().addWidget(self._status_lbl)
        self._log = QPlainTextEdit(card)
        self._log.setReadOnly(True)
        card.body().addWidget(self._log, 1)
        # Scrolls rather than grows: a summary of a dozen sentences pushed the window past the screen.
        self._summary_lbl = ResultText(card)
        card.body().addWidget(self._summary_lbl, 1)
        layout.addWidget(card, 1)
        # reject, not close: shown as a page of the host form, this is a child
        # widget, and closing a child widget ends nothing (``done`` below).
        self._state = SchedulerTestState()
        self._binder = Binder(DialogStore(self._state, "scheduler", {"close": self.reject}))
        (self._close_btn,) = render_actions([SCHEDULER_CLOSE], self._binder)
        layout.addWidget(dialog_chrome.footer(self, None, self._close_btn))
        self._binder.refresh()          # after the button is in its row: a shown parentless widget is a window

        self._bridge = _Bridge(self)
        self._bridge.line.connect(self._on_line)
        self._bridge.done.connect(self._on_done)
        self._clock = QTimer(self)
        self._clock.setInterval(1000)
        self._clock.timeout.connect(self._tick)
        self._clock.start()
        threading.Thread(target=self._work, daemon=True).start()

    # ── worker thread ─────────────────────────────────────────────────────
    def _work(self) -> None:
        try:
            result = self._probe.run(self._bridge.line.emit)
        except Exception as exc:
            swallowed("running the scheduler test")
            result = ProbeResult(returncode=None, output=[f"{exc}\n"])
        self._bridge.done.emit(result)

    # ── GUI thread ────────────────────────────────────────────────────────
    def _tick(self) -> None:
        secs = int(time.monotonic() - self._started)
        what = ("Running on the node" if self._granted
                else "Waiting for the scheduler to grant a node")
        self._status_lbl.setText(f"{what}… {secs // 60}:{secs % 60:02d}")

    def _on_line(self, line: str) -> None:
        if ALLOCATION_GRANTED in line:
            self._granted = True
        self._log.appendPlainText(line.rstrip("\n"))

    def _on_done(self, result: ProbeResult) -> None:
        self._finished = True
        self._clock.stop()
        passed, sentences = summarize(result)
        self._status_lbl.setText("Test passed" if passed
                                 else "Test finished — see below")
        self._summary_lbl.setText("\n".join(sentences))
        self._state.finished = True
        self._binder.refresh()          # the one button now reads Close

    def done(self, code: int) -> None:  # Qt override
        """However the test ends — Cancel, Close, or the window's own close,
        which Qt turns into ``reject`` — a test still running is cancelled."""
        if not self._finished:
            self._finished = True
            self._probe.cancel()
        self._clock.stop()
        super().done(code)
