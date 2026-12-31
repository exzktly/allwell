"""The worker lifecycle every Datasets tool controller shares.

The Datasets tool controllers each declared the same ``jobFinished`` signal and
the same three methods for owning a background worker: ``stop``, ``is_busy``,
and a ``shutdown`` that races the worker to a halt before the app tears down.
The bodies were identical bar two things — which method asks the worker to stop, and which label
a swallowed teardown error is logged under — so they lived as six copies of one
decision, which is the shape §6b describes the log furniture having before
``LogPanelMixin``.

**What is shared and what is not.** The wiring of the four signals every run worker has, the emit of
``jobFinished`` and the failed-run report are one body each; the queue request and a queued start are one body each on
:class:`QueueingToolController`, with the differing value (``_queue_kind``) as a class attribute; a tool whose page
shows a failure elsewhere, or starts a queued job differently, overrides the method. ``_on_run``, ``_on_succeeded`` and ``_on_finished`` look like siblings and are not: measured
across the tools by hashing each one's normalised body, ``_on_finished`` differs tool to tool (what it re-reads before
it emits), and ``_on_succeeded``'s signature diverges outright (Validate's takes a ``DatasetReport``). The three
copy-into-a-destination tools also share a run-and-confirm-restart cluster (:class:`DestinationToolController`).
"""

from __future__ import annotations

import logging

from PySide6.QtCore import QObject, Signal
from PySide6.QtWidgets import QWidget

from datasets.core.cancellation import is_cancelled
from datasets.core.tool_page import RevealOnRun
from util.aw_safe import swallowed

_logger = logging.getLogger("review")


class DatasetToolController(QObject):
    """Base for a Datasets tool controller that owns one background worker.

    A subclass keeps a ``self._worker`` (``None`` when idle) and sets
    :attr:`_shutdown_label`. One that cannot be stopped by Qt's interruption
    flag overrides :meth:`_request_worker_stop`.
    """

    #: QueueableController hook: ``(ok, message, dest_root — "" for none)``.
    jobFinished = Signal(bool, object, str)
    #: Emitted as a run starts, with that run as a queue spec. The Job Queue
    #: takes in a run started on this page (``QueueBridge._on_run_started``)
    #: so jobs queued after it wait for it; it ignores the runs it started.
    runStarted = Signal(dict)

    #: Named in the DEBUG breadcrumb if the teardown race raises.
    _shutdown_label = "datasets tool"

    def _request_worker_stop(self, worker) -> None:
        """Ask *worker* to stop. Qt's cooperative flag, unless overridden.

        ``import_loose`` overrides this, and the reason is worth stating where
        the default lives: its worker spends the run blocked inside a
        subprocess's stdout read loop and never polls
        ``isInterruptionRequested()``, so the flag alone is a no-op there and
        the tracked child process would outlive the app.
        """
        worker.requestInterruption()

    def _teardown(self) -> None:
        """Extra work a tool needs done on app close, before its worker is stopped.

        A no-op here, and overridden by a tool whose *page* owns background
        work of its own — Convert CZI reads a plate off the UI thread to draw
        its plate map, and a scan landing after the widgets have gone is a
        queued call into a deleted widget. It exists as a hook rather than as
        an overridden ``shutdown`` because the whole point of this base is that
        the lifecycle has one implementation:
        ``test_datasets_controller_lifecycle`` fails a controller that restates
        ``shutdown``, ``stop`` or ``is_busy``, and it is right to.

        Called before the early return below, since a tool can have nothing to
        stop and still have something to tear down.
        """

    def _run_plate(self) -> tuple[QWidget | None, QWidget | None]:
        """The plate this tool draws a run's dials on, and the panel holding it, if any.

        A run scrolls it into view as it starts. On a phone no tool's page shows Run and its plate at once, so the
        dials filled where nobody could see them. ``(None, None)`` for a tool whose run has no plate.
        """
        return self.page.dashboard.plate(), self.page.dashboard

    def _start_worker(self, worker) -> None:
        """Start *worker* as this tool's run, and say so.

        Every run goes through here rather than calling ``worker.start()``
        directly, so none can start without the queue hearing of it —
        ``tests/test_queue_adopts_a_page_run.py`` fails a controller that
        starts a run worker any other way.
        """
        self._worker = worker
        worker.start()
        plate, panel = self._run_plate()
        if plate is not None:
            RevealOnRun(plate, panel)
        try:
            spec = self.collect_spec()
        except Exception:
            # The run is going either way; only its queue row is lost.
            swallowed("collect_spec for runStarted", logger=_logger)
            return
        self.runStarted.emit(spec)

    def _wire_worker(self, worker) -> None:
        """Connect the four signals every tool's run worker has; a tool connects its progress signals itself."""
        worker.logLine.connect(self.page.append_log)
        worker.succeeded.connect(self._on_succeeded)
        worker.failed.connect(self._on_failed)
        worker.finished.connect(self._on_finished)

    def _emit_job_finished(self, ok: bool, message: str, dest_root: str) -> None:
        """Emit :attr:`jobFinished`. A slot that raises does not stop the caller."""
        try:
            self.jobFinished.emit(ok, message, dest_root)
        except Exception:
            swallowed(f"{self._shutdown_label} jobFinished", logger=_logger)

    def _on_failed(self, message: str) -> None:
        """The failed run of a tool whose page has a dashboard; a tool that shows it elsewhere overrides this."""
        self.page.append_log(f"✗ {message}")
        if is_cancelled(message):
            self.page.dashboard.set_cancelled(message)
        else:
            self.page.dashboard.set_failed(message)
        self._last_result = (False, message, "")

    def stop(self) -> None:
        """QueueableController hook: cancel the run in flight, if any."""
        if self._worker is not None and self._worker.isRunning():
            self._request_worker_stop(self._worker)

    def is_busy(self) -> bool:
        """QueueableController hook: whether a run is already in flight.

        Checked by ``QueueBridge.show_job`` before it repopulates a page from a
        clicked queued row, since ``show_job()`` writes fields directly —
        bypassing ``set_running``'s field locks, which only block user clicks —
        and a running tool may be actively painting progress onto the very
        widgets those fields feed.
        """
        return self._worker is not None and self._worker.isRunning()

    def shutdown(self) -> None:
        """Stop a running worker before teardown (called on app close).

        The ``RuntimeError`` guard is for the worker's C++ object having already
        gone; there is nothing left to stop in that case, and a traceback on the
        way out of the app helps nobody — but it still leaves a breadcrumb
        rather than passing silently (§15).

        A worker still running when the two seconds are up is **not** waited on
        further. Quitting is the user asking for their machine back, and the
        jobs this owns — a plate copy, a merge across a network mount — will not
        finish inside any deadline worth holding a quit for. But it is said out
        loud, because of what happens next: ``AllWellApp.closeEvent`` goes
        straight on to tear down the Review pane and then the window, so a
        worker that outlives this call is emitting into a widget tree being
        deleted. That is the shape that ends in a native crash with no Python
        traceback, and this line is the only thing that will name it in the
        boot log afterwards.
        """
        self._teardown()
        worker = self._worker
        if worker is None or not worker.isRunning():
            return
        try:
            self._request_worker_stop(worker)
            if not worker.wait(2000):
                _logger.warning(
                    "%s worker did not stop within 2s; quitting anyway — if the "
                    "app crashes on exit, this is the thread that was still "
                    "running.", self._shutdown_label,
                )
        except RuntimeError:
            swallowed(f"{self._shutdown_label} worker shutdown")


class QueueingToolController(DatasetToolController):
    """A tool the Job Queue can run.

    A subclass defines ``show_job(spec)``, ``collect_spec()`` and ``_launch()``, and keeps the queue's ``add`` call in
    ``self._on_add_to_queue``. A tool with no queued form (Sample Data) stays on :class:`DatasetToolController`, which
    offers none of this.
    """

    #: The Job Queue's name for this tool's jobs.
    _queue_kind = ""

    def _on_queue_requested(self) -> None:
        if self._on_add_to_queue is not None:
            self._on_add_to_queue(self._queue_kind, self.collect_spec())

    def start_from_queue(self, spec: dict) -> None:
        """Run a queued job. A queued run is unattended, so nothing here asks a question: a destination holding an
        interrupted attempt is rebuilt, and an in-place run goes ahead without its confirmation."""
        self.show_job(spec)
        self._launch()


class DestinationToolController(QueueingToolController):
    """A tool that copies a dataset into a destination folder the user names.

    Subset, Merge Plates and Concatenate share more than the worker lifecycle:
    each has a Run button that must first ask about resuming into a folder
    holding an interrupted attempt, and an "Open in Review" button that hands
    the finished folder back to the shell. Those four members were identical
    across the three, bar one docstring.

    A subclass provides :meth:`_destination_has_marker` — the predicate bound to
    its *own* in-progress marker, since a folder carrying another tool's
    leftovers is not a resume — and keeps ``self.page`` and
    ``self._on_open_in_review``.
    """

    @staticmethod
    def _destination_has_marker(dest) -> bool:  # pragma: no cover - overridden
        raise NotImplementedError

    def set_pending_inputs(self, pending: dict, projection: dict | None = None) -> None:
        """Show inputs that are queued jobs' outputs not written yet (``QueueBridge.show_pending``). *projection* is
        unused here: a page that builds nothing from the input's contents has no use for it."""
        self.page.set_pending_inputs(pending)

    def _on_run(self) -> None:
        dest_path = self.page.destination_path()
        if dest_path and self._destination_is_restart(dest_path) and not self._confirm_restart(dest_path):
            return
        self._launch()

    def _destination_is_restart(self, dest_path: str) -> bool:
        """True if *dest_path* holds this tool's own unfinished attempt."""
        from pathlib import Path

        from datasets.core.dataset_paths import DatasetPaths

        root = Path(dest_path)
        return self._destination_has_marker(
            DatasetPaths(root=root, in_dir=root / "in", out_dir=root / "out"))

    def _confirm_restart(self, dest_path: str) -> bool:
        """Destructive-clear confirmation before resuming into a destination
        that holds leftovers from an interrupted attempt — the content is
        rebuilt from scratch rather than added to, so the user has to say so
        (see each tool's ``destination_has_marker`` / ``apply.clear_destination``)."""
        from PySide6.QtWidgets import QMessageBox

        answer = QMessageBox.question(
            self.page,
            "Resume interrupted run?",
            "The destination already has partial output from an earlier "
            f"attempt that didn't finish:\n\n{dest_path}\n\n"
            "Continuing will delete that partial content and rebuild it from "
            "scratch. Continue?",
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        )
        return answer == QMessageBox.Yes

    def _on_open_in_review_requested(self, dest_root: str) -> None:
        if self._on_open_in_review is not None:
            self._on_open_in_review(dest_root)
