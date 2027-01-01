"""The panel's side of a run: starting it, showing its progress, cancelling it, and reporting how it ended.

:class:`BatchRunMixin` is what ``BatchExportPanel`` runs every mode's export through. A mode's ``_run_batch`` builds
its jobs and its per-job function and calls :meth:`_run_batch_jobs`; the loop itself — the reads, the drawing, the
staging, the commit — runs on a worker thread (``_run.ExportRun``), and this mixin is the half that has to stay on the
GUI thread because it touches widgets:

* :meth:`_run_batch_jobs` locks the Write to row, shows the progress bar and the **Cancel export** button, and starts
  the run — or, if an export is already running anywhere in the window, refuses and says which one;
* :meth:`_begin_run` (called *by the worker*, on this thread) reads the Axes fields, chooses the staging folder and
  opens the destination spool, because those read widgets;
* :meth:`_on_run_progress` moves the bar and the sentence as the worker reports each figure;
* :meth:`_finish_run` reports how the run ended — exported, skipped, failed or cancelled — files the gallery records
  (the Saved Plots store is shared state its own page reads, so the thread that owns it fills it), and puts the
  controls back.

What the worker is allowed to call lives in ``_run.RunControl``; nothing here is reachable from it except through
``RunControl.gui``.
"""

from __future__ import annotations

import copy
import logging
import os
import tempfile
from contextlib import contextmanager, nullcontext
from pathlib import Path

from PySide6.QtWidgets import QMessageBox, QScrollArea

from core.process import write_owner
from review.features.batch_export._destinations import DestinationSpool  # noqa: F401 — the type of ``_spool``
from review.domain import thread_scoped
from review.data.population_store import RunPopulationStore
from review.features.batch_export._run_settings import (
    cells_counted, cells_counted_changes, copy_run_settings, run_settings_shown)
from review.features.batch_export._run import EndedRun, ExportRun, RunOutcome
from review.features.batch_export.service import commit_staged_export, discard_staging, new_staging_dir
from ui import text_roles
from util.state_dir import gui_temp_dir
from review.features.batch_export import _axes_block
from review.features.batch_export import _output

_logger = logging.getLogger("review")

#: Nothing, after a run: the bar's own setting for "leave the value alone".
_UNCHANGED = -1

#: Set (to anything but ``0``) to run the same worker body on the calling thread, which is how the suite's tests of a
#: mode's output drive ``_run_batch()`` and read the files straight after, and a way to take the thread out when
#: debugging a figure. The tests of the threading itself clear it.
INLINE_ENV = "ALLWELL_EXPORT_INLINE"


def _inline() -> bool:
    return os.environ.get(INLINE_ENV, "0") not in ("", "0")


ALREADY_RUNNING = ("An export is already running ({what}). Wait for it to finish, or cancel it there, before "
                   "starting another.")
CANCELLING = "Cancelling — the export stops before its next figure."
CANCELLED = ("Cancelled after {figures} figure(s) drawn ({step} of {total} export steps finished). Nothing was kept: "
             "an export is all-or-nothing, so {where} is as it was.")
CANCELLED_DATASET = ("Cancelled after {figures} figure(s) drawn: the open dataset changed during the export. Nothing was kept, "
                     "and no figure of one dataset was filed under the other.")
PREPARING = "Preparing the export…"
FAILED = "Export failed: {why}. Nothing was written. See the log."


@contextmanager
def _both(first, second):
    with first, second:
        yield


def _summarise_notes(notes) -> str:
    """One clause for a run's own shortfalls, however many there were.

    Counted rather than listed: forty groups that could not write a per-cell
    file would push everything else off a status line, and each note is already
    in the log with its group's name. The first is quoted so the sentence says
    what *kind* of problem it was rather than only how many.
    """
    notes = list(notes or [])
    if not notes:
        return ""
    if len(notes) == 1:
        return notes[0]
    return f"{notes[0]} (and {len(notes) - 1} more — see the log)"


def _scroll_into_view(widget) -> None:
    """Bring *widget* into view in the scroll area it sits in. Export is in the page title and the progress line at
    the foot of the Output card, which on a short or stacked page is below the fold when a run starts."""
    parent_of = getattr(widget, "parentWidget", None)
    g = parent_of() if callable(parent_of) else None
    while g is not None and not isinstance(g, QScrollArea):
        g = g.parentWidget()
    if g is not None:
        g.ensureWidgetVisible(widget)


class BatchRunMixin:
    """Starts, follows, cancels and reports a run. Mixed into ``BatchExportPanel``; reads the panel's state."""

    #: Set by a caller with no event loop: a run is over when ``_run_batch`` returns, and :attr:`ended` says how it went.
    run_here = False
    ended: EndedRun | None = None
    #: Set by a caller that wants to know what a run would be: ``_run_batch`` makes every check it makes before a run,
    #: puts the jobs in :attr:`planned` and starts nothing.
    plan_only = False
    planned: list | None = None
    #: Set by a caller that files the gallery's records itself: handed each figure's capture once the run has committed,
    #: while the captures are still on the disk.
    take_captures = None
    #: Set by a caller whose figures are not described by the plotting tab's view: ``(name of the group) -> str`` is then
    #: what the deck and the captures say of a figure, in place of that view's settings.
    describe = None

    # ── starting ─────────────────────────────────────────────────────────────────────────────────────────
    def _active_run(self):
        """The export running anywhere in the window, or ``None``."""
        run = self._ctx.runtime.batch_export.active_run
        return run if run is not None and run.running else None

    def _another_run_is_active(self) -> bool:
        """Refuse a start while an export is running, and say which one. Called by every mode's pre-flight."""
        active = self._active_run()
        if active is None:
            return False
        what = active.status or "starting"
        text = ALREADY_RUNNING.format(what=what)
        self._prog_lbl.setText(text)
        text_roles.set_role(self._prog_lbl, text_roles.BODY, tone=text_roles.FAILURE)
        self._ctx.notify.set_status(f"Batch export: {text}")
        return True

    def _run_batch_jobs(
        self, *, jobs: list, progress_text_fn, run_job_fn,
        success_text: str, status_text: str, out_dir: Path | None, prepare_fn=None, on_all_skipped=None,
    ) -> None:
        """Run each job into a staging dir off the GUI thread, committing atomically on full success.

        ``run_job_fn(job, write_dir)`` must write all of a job's files under ``write_dir`` (never straight into
        ``out_dir``) and runs on the worker thread, so it reaches no widget. Only when every job succeeds are the
        staged files moved into ``out_dir`` + a manifest written (audit X3); any error discards the staging so a
        failed re-run leaves the previous complete export intact, and so does a cancel.

        ``out_dir=None`` means "the folder is chosen once the run has been prepared" (``prepare_fn`` may refuse the
        run, and a refused run must not have made the folder). ``prepare_fn(ctl)`` runs on the worker first and
        returns ``None`` or a ``_run.Refusal``.
        """
        if self._another_run_is_active():
            return
        if self.plan_only:
            self.planned = list(jobs)
            return
        self._success_text, self._status_text = success_text, status_text
        self._run_out_dir = out_dir
        self._run_dataset = self._ctx.state.dataset.data_dir
        self._run_staging = None
        # The style every figure of the run is drawn with, read once here: the Style preset is locked for the run, but
        # the source plot's Properties are not, and a figure drawn after an edit there would differ from the ones before.
        self._run_style = copy.deepcopy(self._batch_style())
        # Everything else a figure is drawn from, read once here too: the shared state, and this panel's Control row.
        self._run_settings_held = copy_run_settings(self._ctx)
        self._run_control = self._control_setting()
        self._run_unresolved: dict[str, list[str]] = {}
        self._run_cells_at_start, self._run_cells_changed = cells_counted(self._ctx), []
        # Locked at once, before any worker exists: the Write to row, Export, and Cancel's own enabling follow it.
        _output.set_destination_row_enabled(self, False)
        self._prog_bar.setVisible(True)
        self._prog_bar.setMaximum(max(len(jobs), 1))
        self._prog_bar.setValue(0)
        self._prog_lbl.setText(PREPARING)
        text_roles.set_role(self._prog_lbl, text_roles.BODY)
        run = ExportRun(
            jobs=jobs, progress_text=progress_text_fn, run_job=run_job_fn, prepare=prepare_fn,
            begin=lambda: self._begin_run(len(jobs)), commit=self._commit_run, discard=self._discard_run,
            finish=self._finish_run, on_progress=self._on_run_progress, inline=self.run_here or _inline(),
            on_all_skipped=on_all_skipped, scope=self._run_stores,
            same_dataset=lambda: self._ctx.state.dataset.data_dir == self._run_dataset)
        self._export_run = run
        self._run_ctl = run.control
        runtime = self._ctx.runtime.batch_export
        runtime.active_run = run
        runtime.stop_run = self._stop_run_and_wait
        run.start()

    def _figure_style(self) -> dict:
        """The style a figure is drawn with: the run's, read once when it started (``_run_style``), and the panel's own
        live one (:meth:`_batch_style`) for a figure drawn outside a run."""
        held = getattr(self, "_run_style", None)
        return held if held is not None else self._batch_style()

    def _note_cells_changed(self) -> None:
        """Add to the run's list what of the cells counted differs now from its start: after each figure, so a change
        that was undone again before the run ended is still said."""
        if self._run_cells_at_start is None:
            return
        self._run_cells_changed += [name for name in cells_counted_changes(self._ctx, self._run_cells_at_start)
                                    if name not in self._run_cells_changed]

    def _run_stores(self):
        """Entered on the worker around the whole run: statistics stores the run alone sees.

        Everything the run computes goes into them, and the window's stores receive nothing from it, so an edit made in
        the window while the run draws (QC, crop, a gate) can never be followed by the store of an answer the worker
        read before it (``review.core.stats_cache_state``). A state whose ``stats_cache`` is ``None``, or a store
        that cannot be scoped to a thread, has nothing to isolate.

        The settings the run was started with are shown to it here too (``_run_settings``).
        """
        store = self._ctx.state.stats_cache
        stores = nullcontext()
        if store is not None and thread_scoped.supports(store):
            stores = thread_scoped.scoped_store(store, cache={}, populations=RunPopulationStore(store.populations))
        return _both(run_settings_shown(self._run_settings_held), stores)

    def _begin_run(self, n_jobs: int) -> Path | None:
        """The run's start, on the GUI thread (the worker asks for it): everything that reads a widget.

        Returns the staging folder, or ``None`` when the run cannot start (the output folder could not be made).
        """
        out_dir = self._run_out_dir if self._run_out_dir is not None else self._resolve_out_dir()
        if out_dir is None:
            return None
        self._run_out_dir = out_dir
        # Persist the export-group definitions now — the ONLY place they hit disk, so interactive well clicks never
        # rewrite persistence.json in the (possibly iCloud-synced) data dir. Never let a persistence hiccup abort
        # the export the user asked for.
        try:
            self._save_export_groups_now()
        except Exception:
            _logger.exception("Batch export: persisting export groups failed")
        _scroll_into_view(self._prog_bar)
        # Fixed before the first job, and before the staging directory is chosen from it. Everything downstream —
        # ``_out_path``, the spool, the commit, the headline — reads this one answer. See ``_destinations``.
        self._run_dests = _output.ticked_destinations(self)
        # A gallery-only run stages nowhere near the user's folder: it never commits, and ``new_staging_dir``
        # creates ``out_dir`` to hold its temp directory — so a run that writes nothing to disk was still leaving an
        # empty folder of the user's making behind it. Every other run stages inside ``out_dir``, which is what
        # keeps the commit's ``os.replace`` calls on one filesystem.
        if _output.wants_disk_output(self):
            staging = new_staging_dir(out_dir)
        else:
            staging = Path(tempfile.mkdtemp(prefix="allwell_batch_nodisk_", dir=str(gui_temp_dir())))
            # Name the owner, so the storage button's cache clear leaves a running export's staging alone
            # (``core.local_storage``).
            write_owner(staging)
        self._run_staging = staging
        # The extra destinations, read once before the first job (see ``_new_destination_spool``) and cleared when
        # the run ends — so a figure written outside a run, or by the next run, cannot reach this run's spool.
        spool = self._spool = self._new_destination_spool()
        # Read here rather than in each mode's ``_run_batch``, so a mode gets the axes controls by declaring its
        # panels rather than by remembering to snapshot them — and so the read happens once, before the first job,
        # for every mode at the same point in the run.
        self._run_axes = _axes_block.snapshot_axes(self)
        self._run_notes = []
        self._run_figures = []
        # Staged beside whatever it will be copied into: the output folder for a run that writes there, and the
        # dataset folder for a gallery-only run, whose records go to that folder's ``saved_plots/`` and which must
        # leave ``out_dir`` untouched.
        spool.begin(out_dir if _output.wants_disk_output(self) else (self._ctx.state.dataset.data_dir or staging))
        return staging

    # ── on the worker ────────────────────────────────────────────────────────────────────────────────────
    def _commit_run(self, staging: Path) -> None:
        """After the last job, when nothing failed: the deck, then the atomic commit. Runs on the worker."""
        spool = self._spool
        # The deck is an output file of this run, so it is staged with the figures and committed under the same
        # manifest: a run that fails after the deck is built leaves no deck behind either.
        if spool.to_deck:
            self._run_ctl.report("Building PowerPoint deck\u2026")
        spool.write_deck(staging)
        self._note_cells_changed()
        if _output.wants_disk_output(self):
            changed = self._run_cells_changed
            commit_staged_export(staging, self._run_out_dir,
                                 manifest_extra={"cells_counted_changed_during_run": changed} if changed else None)
            spool.note_stale_deck(self._run_out_dir)
        else:
            # A gallery-only run: the staging directory is empty by design, and committing it would create the
            # output folder and leave a manifest in it describing no files — an audit record of an export that
            # produced nothing on disk. The run still succeeded, which is what ``committed`` gates, so the gallery
            # is still filled.
            discard_staging(staging)

    def _discard_run(self, staging: Path) -> None:
        """A run that will not commit: remove what it staged, and the captures meant for the gallery. Worker."""
        discard_staging(staging)
        spool = self._spool
        if spool is not None:
            spool.discard()

    # ── progress and cancel ──────────────────────────────────────────────────────────────────────────────
    def _on_run_progress(self, value: int, maximum: int, text: str) -> None:
        if maximum != _UNCHANGED:
            self._prog_bar.setMaximum(max(maximum, 1))
        if value != _UNCHANGED:
            self._prog_bar.setValue(value)
        if text:
            self._prog_lbl.setText(text)

    def _stop_run_and_wait(self) -> None:
        """A dataset load or the window closing (``ctx.runtime.batch_export.stop_run``): say so, then stop and wait.

        The wait is for the figure in hand (the run stops after every figure), and the label says why the window is
        waiting before it does: painted now, since the event loop does not run again until the run has stopped.
        """
        run = self.__dict__.get("_export_run")
        if run is None:
            return
        if run.running:
            self._prog_lbl.setText(CANCELLING)
            text_roles.set_role(self._prog_lbl, text_roles.BODY)
            self._prog_lbl.repaint()
        run.cancel_and_wait()

    def _cancel_run(self) -> None:
        """The Cancel export button: stop before the next figure, keep nothing."""
        run = self.__dict__.get("_export_run")
        if run is None or not run.running:
            return
        run.cancel()
        self._prog_lbl.setText(CANCELLING)
        text_roles.set_role(self._prog_lbl, text_roles.BODY)

    # ── how it ended ─────────────────────────────────────────────────────────────────────────────────────
    def _finish_run(self, outcome: RunOutcome) -> None:
        """Report the run and put the controls back. On the GUI thread, once, however the run ended."""
        spool = self._spool
        out_dir = self._run_out_dir
        where = _output.where_it_went(self, out_dir) if out_dir is not None and spool is not None else None
        place = "the output folder" if _output.wants_disk_output(self) else "Saved Plots"
        try:
            # The gallery is filled only by a run that committed, and only while the dataset it was run on is still
            # the open one: the records go to the open dataset's ``saved_plots/``. Filling it as each figure was
            # rendered would leave the gallery holding the first K figures of a run whose output directory was rolled
            # back — half a run, presented as a run.
            if (outcome.committed and spool is not None
                    and self._ctx.state.dataset.data_dir == self._run_dataset):
                if spool.to_gallery:
                    self._prog_lbl.setText("Filing figures in Saved Plots\u2026")
                if self.take_captures is not None and spool.to_gallery:
                    self.take_captures(spool.captures())
                else:
                    spool.file_in_gallery(self._ctx)
        finally:
            if spool is not None:
                spool.discard()
            self._spool = None
            self._run_axes = None
            run_notes = list(self._run_notes or [])
            self._run_notes = None
            figures = list(getattr(self, "_run_figures", None) or [])
            self._run_figures = None
            self.ended = EndedRun(outcome, [*filter(None, [spool.shortfall() if spool is not None else ""]), *run_notes],
                                  figures, dict(self._run_unresolved))
            self._run_dests = None
            self._run_style = None
            self._run_settings_held = None
            self._run_control = None
            # Said of a run that wrote nothing too (every group with no data). A committed run has its list already,
            # the one its manifest holds, and the message says that one.
            if not outcome.committed:
                self._note_cells_changed()
            self._run_cells_at_start = None
            self._run_ctl = None
            self._export_run = None
            runtime = self._ctx.runtime.batch_export
            runtime.active_run = None
            runtime.stop_run = None
            _output.set_destination_row_enabled(self, True)
            self._prog_bar.setVisible(False)
        if outcome.aborted:
            self._prog_lbl.setText("")
            return
        if outcome.refusal is not None:
            self._prog_lbl.setText("")
            QMessageBox.warning(self, outcome.refusal.title, outcome.refusal.text)
            return
        if outcome.failure:
            why = outcome.failure.strip().splitlines()[-1]
            self._prog_lbl.setText(FAILED.format(why=why))
            text_roles.set_role(self._prog_lbl, text_roles.BODY, tone=text_roles.FAILURE)
            self._ctx.notify.set_status(f"Batch export failed: {why}")
            return
        if outcome.cancelled and outcome.cancel_reason == "dataset":
            self._prog_lbl.setText(CANCELLED_DATASET.format(figures=outcome.figures))
            text_roles.set_role(self._prog_lbl, text_roles.BODY, tone=text_roles.FAILURE)
            self._ctx.notify.set_status("Batch export cancelled — the dataset changed; nothing was written")
            return
        if outcome.cancelled:
            self._prog_lbl.setText(CANCELLED.format(step=outcome.step, total=outcome.total,
                                                    figures=outcome.figures, where=place))
            text_roles.set_role(self._prog_lbl, text_roles.BODY)
            self._ctx.notify.set_status("Batch export cancelled — nothing was written")
            return
        self._report_finished(outcome, spool, where, run_notes)

    def _report_finished(self, outcome: RunOutcome, spool, where, run_notes: list) -> None:
        """The sentence for a run that ran to its end: exported, exported with skips, or errored."""

        errors, skipped, n_jobs = outcome.errors, outcome.skipped, outcome.total
        for note in skipped:
            # Logged before the error branch returns: a run that hit both a skip and a real failure used to report
            # only the failure, so the groups that produced nothing went unmentioned in the one place the user is
            # told to look.
            _logger.info("Batch export: %s", note)
        # What the extra destinations produced, and what they could not. Reported on every path out, including the
        # failure ones: a run that ended in errors still wrote whatever the destinations managed, and a deck two
        # slides short of the groups it names is exactly the shortfall a user cannot see from the deck.
        dest_note = spool.summary()
        unresolved = len(self._run_unresolved)
        control_note = f" · control not found for {unresolved} group(s)" if unresolved else ""
        missing = [f"{name}: control not found ({', '.join(refs)})" for name, refs in self._run_unresolved.items()]
        cells_note = ""
        if self._run_cells_changed:
            cells_note = f" · the cells counted changed while it ran ({', '.join(self._run_cells_changed)})"
        dest_short = " · ".join(part for part in (spool.shortfall(), _summarise_notes([*run_notes, *missing])) if part)
        if errors:
            note = (f" · {len(skipped)} with no data" if skipped else "")
            self._prog_lbl.setText(f"Done with {len(errors)} error(s){note}{control_note}. See log.")
            text_roles.set_role(self._prog_lbl, text_roles.BODY, tone=text_roles.FAILURE)
            for err in errors:
                _logger.error("Batch export error: %s", err)
            if dest_short:
                self._ctx.notify.set_status(f"Batch export: {dest_short}")
            return
        # A skipped group is not a failure, but it is also not a success to be counted silently: the headline used
        # to report the number of groups *submitted*, so a run where half of them produced nothing looked identical
        # to one where they all did.
        tail = " · ".join(part for part in (dest_note, dest_short) if part)
        tail = f" · {tail}" if tail else ""
        if skipped:
            done = n_jobs - len(skipped)
            self._prog_lbl.setText(
                f"Exported {done} group(s){where.short} · {len(skipped)} with no data{control_note}{cells_note}")
            text_roles.set_role(self._prog_lbl, text_roles.BODY)
            self._ctx.notify.set_status(
                f"{self._status_text}{where.long} · {len(skipped)} group(s) had no data{tail}{cells_note}")
            return
        self._prog_lbl.setText(f"{self._success_text}{where.short}{control_note}{cells_note}")
        text_roles.set_role(self._prog_lbl, text_roles.BODY)
        self._ctx.notify.set_status(f"{self._status_text}{where.long}{tail}{cells_note}")
