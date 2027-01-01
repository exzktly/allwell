"""One Batch Export run, on a worker thread: its loop, its cancel, and its way back to the window.

A loop on the GUI thread freezes the window for the length of every figure and, for a group of two hundred side-view
figures, for minutes, whatever it pumps between jobs. This module is the loop off that thread, for every mode alike: the panel hands :class:`ExportRun` its jobs and the callbacks that touch
widgets, and the run does everything else — the data reads, the drawing, the CSVs, the staging, the deck and the
atomic commit — on a daemon thread.

**What stays on the GUI thread, and why** — everything that is a widget or shared Qt state, reached by the worker only
through :meth:`RunControl.gui`:

* the start (``begin``): persisting the groups, reading the Axes fields, showing the progress bar, choosing and
  creating the staging folder;
* the end (``finish``): the sentence the run reports, the gallery records (the Saved Plots store is shared state its
  own page reads, so it is filled by the thread that owns it) and putting the controls back;
* the few reads inside a figure that need a widget — the gallery capture's view-state snapshot.

**Progress and the result travel by queued signals** (``_Bridge``), never by a callback or ``QTimer.singleShot`` from
the worker, which has no event loop and so drops the call silently (CLAUDE.md §5).

**Cancel is cooperative and lands between figures**: :meth:`RunControl.checkpoint` raises :class:`ExportCancelled`
(a ``BaseException``, so a job's own ``except Exception`` cannot swallow it) before the next figure is drawn. It is
asked between jobs, after every figure is written (``BatchExportPanel._save_figure``, so a mode whose one job draws
a hundred figures stops after the one in hand) and between the wells of a per-cell file. The run
then discards its staging folder, which is all that a run that is not committed ever wrote, so a cancelled export
leaves **no file** in the output folder — the same all-or-nothing rule a failed one follows. A cancel that finds the
worker waiting on a GUI call undoes what that call made exactly once, whether it was still queued, running or just
ended (:class:`_GuiCall`), so a cancel during ``begin`` leaves no staging folder behind either.

**A dataset load or the window closing cancels and waits** (:meth:`ExportRun.cancel_and_wait`, reached through
``ctx.runtime.batch_export.stop_run``): the worker has stopped, and the run has reported, before the load replaces a
byte of state, so nothing is written for a dataset that is no longer open.

The shared state a figure's draw swaps (``review.domain.thread_scoped``) is visible to the worker alone, so the window
the user is still using never sees an export's group in place of their own selections; and the run's ``scope`` (the
panel gives it the statistics stores of its own, ``review.core.stats_cache_state``) is entered on the worker around the
whole run, so nothing the worker computes is stored where the window reads. A GUI call carries the worker's thread-scoped state with it unless
it is made with ``adopt=False`` — ``begin`` and a question to the user are, because a dialog's nested event loop runs
the window's own handlers, which must see the window's stores.
"""

from __future__ import annotations

import logging
import threading
import traceback
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from PySide6.QtCore import QObject, Qt, Signal, Slot

from review.domain import thread_scoped

_logger = logging.getLogger("review")

#: How often a worker waiting on the GUI thread re-checks that it has not been cancelled.
_POLL_S = 0.05
#: The longest a dataset load or the window closing waits for a worker to reach its next figure.
_JOIN_S = 300.0


class ExportCancelled(BaseException):
    """Raised on the worker at a checkpoint once the run was cancelled.

    A ``BaseException`` so that a job's ``except Exception`` — every mode has one around its figure — turns it into
    neither a figure error nor, worse, a swallowed cancel that lets the next figure draw.

    ``reason`` is ``"user"`` for the Cancel button (and a load or close that stops the run) and ``"dataset"`` when the
    run noticed, at a checkpoint, that the open dataset is no longer the one it started on.
    """

    def __init__(self, reason: str = "user") -> None:
        super().__init__(reason)
        self.reason = reason


#: What a ``prepare`` returns to stop the run without saying anything: the user was asked and answered no.
ABORT = object()


@dataclass
class Refusal:
    """A reason a run cannot start, found while preparing it; the window shows it as a dialog."""

    title: str
    text: str


@dataclass
class RunOutcome:
    """What the worker hands back to the window."""

    errors: list[str] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)
    #: The run committed: its files are in the output folder (or, for a gallery-only run, it succeeded).
    committed: bool = False
    cancelled: bool = False
    #: Why it was cancelled: ``"user"`` or ``"dataset"`` (the open dataset changed under the run).
    cancel_reason: str = ""
    #: The reason a preparation refused the run, shown as a dialog.
    refusal: Refusal | None = None
    #: The traceback of anything the run did not expect. A failed run discards its staging like an errored one.
    failure: str = ""
    #: The step the loop had reached, and how many there were.
    step: int = 0
    total: int = 0
    #: Figures drawn so far (a figure counts once it is written, whether or not the run later commits).
    figures: int = 0
    #: The run never began (the folder could not be made, say): nothing to report, only to put back.
    aborted: bool = False


@dataclass
class EndedRun:
    """A run that is over, for a caller that has no progress line to read (``agent.batch_export``)."""

    outcome: RunOutcome
    #: What the run could not do beside its figures: a per-cell file not written, a slide or a record that is missing.
    notes: list[str]
    #: ``(export group, title, file name or "")`` of each figure drawn, in order. They are kept only if the run committed.
    figures: list[tuple[str, str, str]]


class _Bridge(QObject):
    """The queued signals a worker reaches the window through. Built on, and lives on, the GUI thread."""

    progress = Signal(int, int, str)
    gui_call = Signal(object)
    finished = Signal(object)

    def __init__(self, run: ExportRun) -> None:
        super().__init__()
        self._run = run
        # Queued, and onto this object's own slots: a plain callable would be run on whichever thread emitted.
        self.progress.connect(self._progress, Qt.QueuedConnection)
        self.gui_call.connect(self._gui_call, Qt.QueuedConnection)
        self.finished.connect(self._finished, Qt.QueuedConnection)

    # ``_run`` is ``None`` once the run has reported (``ExportRun._deliver``): a signal still queued then is about a run
    # that is over, and is dropped. A GUI call is still run, so the worker waiting on it is answered.
    @Slot(int, int, str)
    def _progress(self, value: int, maximum: int, text: str) -> None:
        if self._run is not None:
            self._run._on_progress_signal(value, maximum, text)

    @Slot(object)
    def _gui_call(self, call) -> None:
        call.run()

    @Slot(object)
    def _finished(self, outcome) -> None:
        if self._run is not None:
            self._run._deliver(outcome)


class _GuiCall:
    """One call the worker asked the GUI thread to make, and the answer on its way back.

    A cancel can reach the worker before the GUI thread has started the call, while it is running, or after it has
    ended, and what the call made is undone in each case exactly once. ``started``, ``orphaned`` and ``done`` are
    decided under one lock, so the two threads agree which case it is:

    * not started — the worker abandons it, and it never runs;
    * running — the worker stops waiting (a GUI thread inside the call may itself be waiting for the worker: a dialog's
      event loop in which a dataset load joins the run) and marks it orphaned, and the GUI thread hands what the call
      returned to ``undo`` when it ends. ``begin`` creates the staging folder, and without this a cancel during it
      left that folder in the output folder of a run that said nothing was kept;
    * ended — the worker takes the result itself (:class:`_CancelledDuringCall`) and undoes it with the run.
    """

    __slots__ = ("fn", "layers", "undo", "done", "result", "error", "abandoned", "started", "orphaned", "lock")

    def __init__(self, fn: Callable, layers, undo: Callable | None = None) -> None:
        self.fn = fn
        #: The worker's thread-scoped layers to show the call, or ``None`` for a call made as the window's own.
        self.layers = layers
        #: ``(result) -> None``, run on the GUI thread when the call ends after the worker stopped waiting for it.
        self.undo = undo
        self.done = threading.Event()
        self.result = None
        self.error: BaseException | None = None
        #: The worker stopped waiting (it was cancelled) before the call started, so the call must not run.
        self.abandoned = False
        self.started = False
        #: The worker stopped waiting while the call ran: what it returns is the GUI thread's to undo.
        self.orphaned = False
        self.lock = threading.Lock()

    def give_up(self) -> object | None:
        """On the worker, once cancelled: stop waiting. Returns what the call returned when it had already ended (the
        worker's to undo), else ``None`` (it never runs, or the GUI thread undoes it when it ends)."""
        with self.lock:
            if not self.started:
                self.abandoned = True
                return None
            if self.done.is_set():
                return self.result if self.error is None else None
            self.orphaned = True
            return None

    def run(self) -> None:
        with self.lock:
            if self.abandoned:
                return
            self.started = True
        try:
            if self.layers is None:
                self.result = self.fn()
            else:
                # What the worker was drawing — its group and column — is what the call must see, not the user's.
                with thread_scoped.adopted(self.layers):
                    self.result = self.fn()
        except BaseException as exc:  # noqa: BLE001 - handed back to the worker, which re-raises it
            self.error = exc
        finally:
            with self.lock:
                self.done.set()
                orphaned = self.orphaned
            if orphaned and self.undo is not None and self.error is None and self.result is not None:
                try:
                    self.undo(self.result)
                except Exception:
                    _logger.exception("Batch export: could not undo what a cancelled run's window call made")


class _CancelledDuringCall(ExportCancelled):
    """The cancel, seen while the worker waited on a GUI call; ``result`` is what that call returned if it had already
    ended (the staging folder a ``begin`` made), for the run to undo, else ``None``."""

    def __init__(self, result) -> None:
        super().__init__()
        self.result = result


class RunControl:
    """What a job on the worker is handed: progress, a cancel point, and the way to the GUI thread. No widgets."""

    def __init__(self, run: ExportRun) -> None:
        self._run = run
        #: Figures drawn so far; a ``_save_figure`` ticks it.
        self.figures = 0
        self._units: int | None = None
        self._done_units = 0

    @property
    def cancelled(self) -> bool:
        return self._run._cancel.is_set()

    def checkpoint(self) -> None:
        """Stop here if the run was cancelled. Call between figures, never inside one."""
        if self._run._cancel.is_set():
            raise ExportCancelled()
        same = self._run._same_dataset
        if same is not None and not same():
            # The dataset the run started on is no longer the open one: every read from here would come from the
            # other dataset and be filed under the first one's names. Stop, and say why.
            self._run._cancel.set()
            raise ExportCancelled("dataset")

    def figure_drawn(self) -> None:
        self.figures += 1

    def use_units(self, total: int) -> None:
        """Count progress in *total* figures rather than in jobs (a mode whose one job is hundreds of figures)."""
        self._units = max(int(total), 1)
        self._done_units = 0
        self._run._emit(0, self._units, "")

    def tick(self, text: str) -> None:
        """One figure of a unit-counted run is about to be drawn: say which, and where the bar is."""
        self.checkpoint()
        if self._units is None:
            self._run._emit(None, None, text)
            return
        self._run._emit(self._done_units, self._units, text)
        self._done_units += 1

    def report(self, text: str) -> None:
        """Say what the run is doing, without moving the bar."""
        self._run._emit(None, None, text)

    def gui(self, fn: Callable, *, adopt: bool = True):
        """Run *fn* on the GUI thread and return what it returns, raising what it raised.

        Waits for the window, but only until the run is cancelled: a worker blocked on a GUI thread that is itself
        waiting for the worker (a dataset load joining it) would otherwise never come back. A call that has already
        started when the cancel comes is waited for, and the cancel is raised once it has ended.

        *adopt* shows the call the worker's thread-scoped state (its group, its column and the run's own statistics
        stores) — what a read made on the worker's behalf must see. Pass ``False`` for a call that only asks the user
        or reads widgets: one that opens a dialog runs a nested event loop, and every window handler that runs inside
        it would otherwise see the run's stores in place of the window's (an edit's invalidation would clear the run's
        cache and leave the window's stale).
        """
        return self._run._call_gui(fn, adopt=adopt)


class ExportRun:
    """One run: starts on the GUI thread, works on a daemon thread, reports back on the GUI thread.

    Built and started by the panel (:meth:`BatchExportPanel._run_batch_jobs`); the panel supplies the callbacks, all
    of which have this contract:

    * ``prepare(ctl)`` — optional, on the worker, before anything is staged: the reads a mode must make before it
      knows whether it can run at all (the Nanowells tables, the side-view field listing). Returns ``None`` to go on
      or a :class:`Refusal`; may call ``ctl.gui`` to ask the user something.
    * ``begin()`` — on the GUI thread: stage the run and return its staging folder (``None`` abandons it).
    * ``run_job(job, staging)`` — on the worker, per job: the mode's own job function, unchanged.
    * ``commit(staging)`` — on the worker, after the last job when nothing failed: the deck and the atomic commit.
    * ``discard(staging)`` — on the worker: remove what an uncommitted run staged.
    * ``finish(outcome)`` — on the GUI thread, once: report and put the controls back.
    """

    def __init__(self, *, jobs: list, progress_text: Callable, run_job: Callable, prepare: Callable | None,
                 begin: Callable, commit: Callable, discard: Callable, finish: Callable,
                 on_progress: Callable, inline: bool = False, same_dataset: Callable | None = None,
                 on_all_skipped: Callable | None = None, scope: Callable | None = None) -> None:
        #: ``() -> context manager``, entered on the worker around the whole run (``prepare`` to the commit).
        self._scope = scope
        #: ``() -> str | None``, on the worker, after a run in which every job was skipped (nothing was committed): a
        #: mode's chance to write what is still worth keeping; a returned sentence is reported as an error.
        self._on_all_skipped = on_all_skipped
        self.jobs = jobs
        #: ``() -> bool``: is the open dataset still the one the run started on? Asked at every checkpoint.
        self._same_dataset = same_dataset
        self._progress_text = progress_text
        self._run_job = run_job
        self._prepare = prepare
        self._begin = begin
        self._commit = commit
        self._discard = discard
        self._finish = finish
        self._on_progress = on_progress
        self._inline = inline
        self._cancel = threading.Event()
        self._thread: threading.Thread | None = None
        self._delivered = False
        self.outcome: RunOutcome | None = None
        self.control = RunControl(self)
        self.thread_ident: int | None = None
        #: What the run is on right now, for the sentence that refuses a second start.
        self.status = ""
        self._bridge = _Bridge(self)

    # ── the GUI thread ───────────────────────────────────────────────────────────────────────────────────
    def start(self) -> None:
        """Begin. Returns at once; the outcome arrives through ``finish``. Inline (tests only) runs it all here."""
        if self._inline:
            self.thread_ident = threading.get_ident()
            self._deliver(self._scoped_body())
            return
        self._thread = threading.Thread(target=self._work, name="batch-export-run", daemon=True)
        self._thread.start()

    @property
    def running(self) -> bool:
        return not self._delivered

    def cancel(self) -> None:
        """Ask the run to stop before its next figure. Returns at once."""
        self._cancel.set()

    def cancel_and_wait(self) -> None:
        """Stop the run and wait until it has: nothing is written after this returns, and ``finish`` has run.

        For a dataset load and for closing the window, which must not leave a thread writing for a dataset that is
        no longer open (or into a window that is gone).
        """
        self._cancel.set()
        thread = self._thread
        if thread is not None and thread is not threading.current_thread():
            thread.join(_JOIN_S)
            if thread.is_alive():
                _logger.warning("Batch export: the run had not stopped %d s after it was cancelled", int(_JOIN_S))
                return
        if self.outcome is not None:
            self._deliver(self.outcome)

    def _on_progress_signal(self, value: int, maximum: int, text: str) -> None:
        if not self._delivered:
            self._on_progress(value, maximum, text)

    def _deliver(self, outcome: RunOutcome) -> None:
        """Hand the outcome to ``finish`` exactly once, however it got here (the signal, or a cancel that waited)."""
        if self._delivered:
            return
        self._delivered = True
        try:
            self._finish(outcome)
        finally:
            # The bridge and this run refer to each other. Left to the garbage collector, the QObject would be freed on
            # whichever thread happens to collect, perhaps the next run's worker; deleted here it goes on the GUI
            # thread, from its own event loop, after any signal still queued for it.
            bridge, self._bridge = self._bridge, None
            if bridge is not None:
                bridge._run = None
                bridge.deleteLater()

    # ── the worker ───────────────────────────────────────────────────────────────────────────────────────
    def _emit(self, value: int | None, maximum: int | None, text: str) -> None:
        if text:
            self.status = text
        if self._inline:
            self._on_progress(-1 if value is None else value, -1 if maximum is None else maximum, text)
            return
        self._bridge.progress.emit(-1 if value is None else int(value), -1 if maximum is None else int(maximum), text)

    def _call_gui(self, fn: Callable, *, adopt: bool = True, undo: Callable | None = None):
        if self._inline or threading.current_thread() is threading.main_thread():
            return fn()
        call = _GuiCall(fn, thread_scoped.snapshot() if adopt else None, undo)
        self._bridge.gui_call.emit(call)
        while not call.done.wait(_POLL_S):
            if self._cancel.is_set():
                raise _CancelledDuringCall(call.give_up())
        if call.error is not None:
            raise call.error
        return call.result

    def _work(self) -> None:
        self.thread_ident = threading.get_ident()
        outcome = self._scoped_body()
        self.outcome = outcome
        self._bridge.finished.emit(outcome)

    def _scoped_body(self) -> RunOutcome:
        """The whole run, on whichever thread called it, inside the run's ``scope``. Never raises: whatever happens
        becomes the outcome."""
        if self._scope is None:
            return self._body()
        try:
            with self._scope():
                return self._body()
        except BaseException:  # noqa: BLE001 - entering or leaving the scope failed: reported like any other failure
            failure = traceback.format_exc()
            _logger.error("Batch export: the run failed:\n%s", failure)
            return RunOutcome(total=len(self.jobs), failure=failure, figures=self.control.figures)

    def _body(self) -> RunOutcome:
        """The run's steps: prepare, begin, every job, then commit or discard. Never raises."""
        out = RunOutcome(total=len(self.jobs))
        ctl = self.control
        staging: Path | None = None
        try:
            if self._prepare is not None:
                refusal = self._prepare(ctl)
                if refusal is ABORT:
                    out.aborted = True
                    return out
                if refusal is not None:
                    out.refusal = refusal
                    return out
            ctl.checkpoint()
            try:
                # Not adopted: ``begin`` reads widgets and may show a dialog (the folder could not be made), and the
                # run's statistics stores must not be what the window sees while that dialog's event loop runs.
                staging = self._call_gui(self._begin, adopt=False, undo=self._safely_discard)
            except _CancelledDuringCall as stop:
                # Cancelled as ``begin`` ended: the staging folder it made is the discard's below. (Cancelled while it
                # ran, the GUI thread discards it when it ends: ``undo``.)
                staging = stop.result if isinstance(stop.result, Path) else None
                raise
            if staging is None:
                out.aborted = True
                return out
            n = len(self.jobs)
            for step, job in enumerate(self.jobs, 1):
                ctl.checkpoint()
                out.step = step - 1
                self._emit(step - 1 if ctl._units is None else None, n if ctl._units is None else None,
                           self._progress_text(job, step, n))
                err = self._run_job(job, staging)
                if err is not None and getattr(err, "is_skip", False):
                    out.skipped.append(str(err))
                elif err:
                    out.errors.append(err)
                out.step = step
            ctl.checkpoint()
            if out.errors or len(out.skipped) == n:
                # Nothing was written when every group was skipped, and committing then replaces the previous run's
                # manifest with ``{"files": [], "count": 0}`` while that run's files stay on disk — an audit record
                # contradicting the directory it describes.
                self._discard(staging)
                if not out.errors and self._on_all_skipped is not None:
                    note = self._on_all_skipped()
                    if note:
                        out.errors.append(note)
            else:
                # The last point at which a cancel can still stop the run: the commit below moves files into the
                # output folder, and a cancel that arrives during it is honoured at its end (the run is then
                # complete, which is a fact worth reporting as it is).
                ctl.checkpoint()
                self._commit(staging)
                out.committed = True
        except ExportCancelled as stop:
            out.cancelled = True
            out.cancel_reason = stop.reason
            self._safely_discard(staging)
        except BaseException:  # noqa: BLE001 - the worker's last stop; reported, never re-raised off the GUI thread
            out.failure = traceback.format_exc()
            _logger.error("Batch export: the run failed:\n%s", out.failure)
            self._safely_discard(staging)
        finally:
            out.figures = ctl.figures
        return out

    def _safely_discard(self, staging) -> None:
        if staging is None:
            return
        try:
            self._discard(staging)
        except Exception:
            _logger.exception("Batch export: could not remove the staging folder %s", staging)
