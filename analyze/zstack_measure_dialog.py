"""The window Manage remote servers' **Z-stack measurements…** button opens.

Ticks choose which of the four measurements of ``pipeline/zstack_measure.py`` to run on the selected server; **Run**
sends the script and launches it the way a run is launched (:class:`services.zstack_measure.MeasureRun`: as a step
of the host's granted node when it has one, else through the scheduler), on a worker thread, and the log streams
what it prints. When it ends the window lists, case by case, whether it ran, how long it took and what it held, and **Copy results** / **Save results…** hand over the whole record as JSON. Closing
the window while a run is going ends the ssh session, which hands the scheduler's node back (a granted node is
kept, and only the run's claim on it is given up).

Not modal: the cases take minutes, and a node that has to start takes longer.
"""

from __future__ import annotations

import threading
import time

from PySide6.QtCore import QObject, QTimer, Signal
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QFileDialog,
    QPlainTextEdit,
    QWidget,
)

from analyze import dialog_controls as dc
from core.safe import swallow, swallowed
from services.remote_config import RemoteHost
from services.zstack_measure import MEASUREMENTS, MeasureResult, MeasureRun, report_json, summarize
from ui import dialog_chrome, text_roles
from ui.controls.binding import Binder
from ui.controls.build import render_check_list, render_foot
from widgets.result_text import ResultText
from widgets.card import Card

HELP = ("Each measurement answers a question the Z-stack work depends on and that needs this server's GPU. They run "
        "through the same launch as a run: the scheduler command, the Cellpose environment, the node. The first "
        "run downloads a public test stack (104 MB) to the server; where it cannot, rendered stacks are used and "
        "the results say so.")


class _Bridge(QObject):
    """The worker thread's way back onto the GUI thread (queued signals)."""

    line = Signal(str)
    done = Signal(object)


class ZStackMeasureDialog(QDialog):
    def __init__(self, parent: QWidget | None, host: RemoteHost) -> None:
        super().__init__(parent)
        self._host = host
        self._host_name = host.name or host.ssh_alias
        self._run: MeasureRun | None = None
        self._result: MeasureResult | None = None
        self._which: list[str] = []
        self._started = 0.0
        self.setWindowTitle(f"Z-stack measurements — {self._host_name}")
        dialog_chrome.size_within_screen(self, 760, 620)

        self._state = dc.ZMeasureState()
        self._binder = Binder(dc.DialogStore(self._state, "zmeasure", {
            "run": self._on_run, "copy": self._on_copy, "save": self._on_save, "close": self.reject}))
        layout = dialog_chrome.frame(self, "Z-stack measurements", detail=self._host_name)
        layout.addWidget(text_roles.help_text(HELP, self))

        choose = Card("Measurements", self)
        checks, _bound = render_check_list(choose, [*dc.ZMEASURE_CHECKS, dc.ZMEASURE_QUICK], self._binder)
        choose.body().addWidget(checks)
        layout.addWidget(choose)

        card = Card(parent=self)
        self._status_lbl = text_roles.section_heading("Not run yet.", card)
        card.body().addWidget(self._status_lbl)
        self._log = QPlainTextEdit(card)
        self._log.setReadOnly(True)
        card.body().addWidget(self._log, 1)
        # Scrolls rather than grows: a summary of a dozen sentences pushed the window past the screen.
        self._summary_lbl = ResultText(card)
        card.body().addWidget(self._summary_lbl, 1)
        layout.addWidget(card, 1)

        foot, bound = render_foot(self, [dc.ZMEASURE_COPY, dc.ZMEASURE_SAVE, dc.ZMEASURE_CLOSE, dc.ZMEASURE_RUN],
                                  self._binder)
        self._run_btn = bound["zmeasure_run"].widget
        layout.addWidget(foot)
        self._binder.refresh()

        self._bridge = _Bridge(self)
        self._bridge.line.connect(self._on_line)
        self._bridge.done.connect(self._on_done)
        self._clock = QTimer(self)
        self._clock.setInterval(1000)
        self._clock.timeout.connect(self._tick)

    # ── Run ───────────────────────────────────────────────────────────────
    def chosen(self) -> list[str]:
        return [name for name in MEASUREMENTS if getattr(self._state, name)]

    def _on_run(self) -> None:
        self._which = self.chosen()
        try:
            self._run = MeasureRun(self._host, self._which, quick=self._state.quick, granted_node=True)
        except ValueError as exc:               # a scheduler command a run would refuse, said as the run says it
            self._status_lbl.setText("Could not start")
            self._summary_lbl.setText(str(exc))
            return
        self._result = None
        self._log.clear()
        self._summary_lbl.setText("")
        self._state.running, self._state.has_result = True, False
        self._binder.refresh()
        self._started = time.monotonic()
        self._tick()
        self._clock.start()
        threading.Thread(target=self._work, args=(self._run,), daemon=True).start()

    # ── worker thread ─────────────────────────────────────────────────────
    def _work(self, run: MeasureRun) -> None:
        try:
            result = run.run(self._bridge.line.emit)
        except Exception as exc:
            swallowed("running the Z-stack measurements")
            result = MeasureResult(error=f"The measurements could not be launched: {exc}")
        self._bridge.done.emit(result)

    # ── GUI thread ────────────────────────────────────────────────────────
    def _tick(self) -> None:
        secs = int(time.monotonic() - self._started)
        node = " (granted node)" if self._run is not None and self._run.on_granted_node else ""
        self._status_lbl.setText(f"Running on {self._host_name}{node}… {secs // 60}:{secs % 60:02d}")

    def _on_line(self, line: str) -> None:
        self._log.appendPlainText(line.rstrip("\n"))

    def _on_done(self, result: MeasureResult) -> None:
        self._clock.stop()
        self._result = result
        finished, sentences = summarize(result)
        self._status_lbl.setText("Measurements finished" if finished else "Measurements did not finish — see below")
        self._summary_lbl.setText("\n".join(sentences))
        self._state.running, self._state.has_result = False, True
        self._binder.refresh()

    def report(self) -> str:
        """The result as JSON text, or ``""`` before any run has ended."""
        return report_json(self._result, self._host_name, self._which) if self._result is not None else ""

    def _on_copy(self) -> None:
        QApplication.clipboard().setText(self.report())

    def _on_save(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, "Save the measurement results",
                                              f"zstack_measurements_{self._host_name}.json", "JSON files (*.json)")
        if not path:
            return
        with swallow("saving the Z-stack measurement results"):
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(self.report())

    def done(self, code: int) -> None:  # Qt override
        """However the window ends — Cancel, Close, or its own close — a run still going is cancelled."""
        if self._state.running and self._run is not None:
            self._run.cancel()
        self._clock.stop()
        super().done(code)
