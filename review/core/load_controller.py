"""Data-load/path lifecycle helpers for ReviewApp."""

from __future__ import annotations

# Names used only in annotations. Under ``from __future__ import
# annotations`` these are never evaluated, so importing them for real would
# add startup cost and, for several of these, an import cycle.
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Callable
    from PySide6.QtWidgets import QProgressDialog

import csv
import logging
import time
from contextlib import contextmanager
from pathlib import Path
from typing import NamedTuple

from PySide6.QtWidgets import QMessageBox
from domain.unfinished_dataset import unfinished_note
from review.core.channel_state_controller import recalculate_threshold, refresh_ratio_panel, set_ratio_metrics
from review.core.selection_controller import refresh_inclusion_controls
from review.core.ui_helpers import (
    clear_notes_editors as _clear_notes_editors,
    refresh_empty_state_pages,
    refresh_plot_empty_states,
    show_progress as _show_progress,
    step_progress as _step_progress,
)
from core.safe import swallow, swallowed
from core.worker_bridge import stop_runtime_callable
from util.csv_gz import GZ_READ_ERRORS, csv_stem, glob_csvs, open_csv_text
from startup import boot_diag
from review.data.curation import apply_curation_to_cache
from review.data.field_exclusions import apply_field_exclusions_to_cache
from review.domain.dataset_name import dataset_display_name
from review.domain.gating_state import CUTOFF_BANKS
from review.domain.viewer_state import mistyped_blocks, pipeline_info_is_unreadable
from review.persistence import _doc, keep_copy, losses
from review.core import idle_memory, plot_hold, view_failed_load as failed_load
from review.domain.state_defaults import restore_slice_defaults
from review.persistence.cell_gating import unusable_entries
from review.core.view_state_controller import default_replicate_unit, say_gaps, view_losses
from review.data.dataset_layout import resolve as resolve_layout
from review.data.image_discovery import make_default_fov_tp_extractor
from util import zip_append
from core import app_settings as core_app_settings
from review.core.recent_datasets import record_open
from review.data.parquet_cache import prune
from review.core.split_view import exit_split, sync_split_toggle_button
from review.core.load_progress import LoadProgress
from review.data import data_loading
from review.data.image_repository import ImageRepository
from review.data.saved_cells_gate import apply_saved_cells_gate_to_cache
from review.core.group_by_controller import refresh_group_by_combo
from review.core.app_shell_view import refresh_dataset_button
from review.core.tab_controller import on_tab_change

_logger = logging.getLogger("review")


# ── "Opening dataset…" responsiveness guard ─────────────────────────────────
# Opening a dataset reads pipeline_info.json, globs the directory, sniffs every
# CSV header, then loads each well CSV — all synchronous on the GUI thread. Over
# a slow network share the pre-load phase (sniffing, before any progress) can
# block for minutes with no repaint, so Windows flags the window "Not
# Responding". These helpers show a visible modal "Opening dataset…" dialog and
# pump the event loop as each file is touched, so the window stays alive and the
# user sees live progress instead of a frozen UI.

def _make_opening_dialog(ctx, text: str) -> QProgressDialog | None:
    app = ctx.window  # transitional bridge (A3)
    try:
        from PySide6.QtCore import Qt
        from PySide6.QtWidgets import QApplication, QProgressDialog

        dlg = QProgressDialog(text, None, 0, 0, app)  # 0,0 = busy spinner; no Cancel
        dlg.setCancelButton(None)
        dlg.setWindowTitle("Opening dataset")
        dlg.setWindowModality(Qt.WindowModal)
        dlg.setMinimumDuration(0)
        dlg.setAutoClose(False)
        dlg.setAutoReset(False)
        dlg.setValue(0)
        dlg.show()
        # Same opt-out as every other pump in this module: nothing the user
        # clicks during a dataset open should be dispatched, and this one runs
        # after ``begin_load`` has already emptied the caches.
        from PySide6.QtCore import QEventLoop
        QApplication.processEvents(QEventLoop.ExcludeUserInputEvents)
        app._opening_dialog = dlg
        return dlg
    except Exception:
        swallowed()  # never let the progress UI block a load (e.g. headless)
        return None


def _opening_set_phase(ctx, text: str, *, value=None, maximum=None) -> None:
    """Update the opening dialog's label / progress and pump the event loop so
    the window repaints (and Windows doesn't mark it 'Not Responding').

    ``ExcludeUserInputEvents``, for the reason ``ui_helpers._pump`` gives: this
    is called once per CSV from ``load_directory``'s loop, immediately after the
    progress helpers that already opt out, and a bare ``processEvents()`` here
    dispatched the clicks they had just refused — so the opt-out only ever held
    on the one route that has no opening dialog. Repainting is the whole point
    of the call and is unaffected; only input dispatch is withheld, and the
    dialog carries no Cancel button (``setCancelButton(None)``) for it to make
    unreachable.
    """
    app = ctx.window  # transitional bridge (A3)
    dlg = getattr(app, "_opening_dialog", None)
    if dlg is None:
        return
    try:
        from PySide6.QtCore import QEventLoop
        from PySide6.QtWidgets import QApplication
        if maximum is not None:
            dlg.setMaximum(int(maximum))
        dlg.setLabelText(text)
        if value is not None:
            dlg.setValue(int(value))
        QApplication.processEvents(QEventLoop.ExcludeUserInputEvents)
    except Exception:
        swallowed()


def _close_opening_dialog(ctx) -> None:
    app = ctx.window  # transitional bridge (A3)
    dlg = app.__dict__.pop("_opening_dialog", None)
    if dlg is not None:
        try:
            dlg.close()
            dlg.deleteLater()
        except Exception:
            swallowed()


@contextmanager
def _announce_opening(ctx, folder: Path):
    """Have every page say *folder* is being opened, for the length of the block.

    The opening dialog pumps the event loop on every file, so the window is
    repainted throughout a load — and without this, what it repainted was
    whatever the pages said before it began: "no dataset" on a first open
    (Home's placeholder offering to open one), the previous plate on a switch.
    Re-entrant, because ``load_path`` wraps ``load_directory`` and Home's Reload
    calls ``load_directory`` alone: the outermost block owns the marker.

    Cleared and re-resolved on the way out however the load ended, so a load
    that returns early (no CSVs) or raises puts each page back on whatever
    its own state now calls for rather than leaving it "opening" for good.
    """
    dataset = getattr(getattr(ctx, "state", None), "dataset", None)
    if dataset is None or dataset.opening is not None:
        yield
        return
    dataset.opening = Path(folder)
    _record_open(dataset, incoming=dataset.opening)
    with swallow("show the opening placeholder"):
        refresh_empty_state_pages(ctx.window)
    try:
        yield
    finally:
        dataset.opening = None
        _record_open(dataset)
        with swallow("resolve the placeholders after a load"):
            refresh_empty_state_pages(ctx.window)


def _record_open(dataset, incoming: Path | None = None) -> None:
    """Tell other processes which dataset this window has: both during a load, which saves the old one as it reads the new,
    and after it the one that is open, which for a load that found nothing is still the old one."""
    if dataset.window_record is None:
        return

    dataset.window_record.holds(dataset.data_dir, resolve_layout(incoming).out_dir if incoming is not None else None)


def _resolve_fov_tp_extractor(extractor, pipeline_info: dict) -> Callable | None:
    """Return *extractor* unchanged when read_pipeline_info gave us one;
    otherwise build a separator-aware 5-field fallback from
    ``pipeline_info["separator"]`` (matching the dataset's filename
    convention rather than the hardcoded ``_`` legacy regex)."""
    if extractor is not None:
        return extractor
    sep = ""
    if isinstance(pipeline_info, dict):
        sep = str(pipeline_info.get("separator", "")).strip()
    if not sep:
        return None
    return make_default_fov_tp_extractor(sep)


class _Incoming(NamedTuple):
    """What the folder being opened says about itself. The state takes it only once the dataset being left has been saved
    (:func:`_take_on`): that save reads the Z setting and the channels of its own run."""

    in_dir: Path | None
    fov_tp_extractor: Callable | None
    pipeline_info: dict
    smfish_channels: set[str]


def _read_incoming(read: Callable, out_dir: Path, in_dir: Path | None) -> _Incoming:
    extractor, _fluor_tokens, smfish_tokens, info = read(out_dir)
    return _Incoming(in_dir, _resolve_fov_tp_extractor(extractor, info), info, smfish_tokens)


def _take_on(ctx, incoming: _Incoming) -> None:
    ds = ctx.state.dataset
    ds.in_dir, ds.fov_tp_extractor, ds.pipeline_info = incoming.in_dir, incoming.fov_tp_extractor, incoming.pipeline_info
    ctx.state.channel.smfish_channels = incoming.smfish_channels


def load_path(ctx, path: Path) -> None:
    app = ctx.window  # transitional bridge (A3)
    if not path.is_dir():
        QMessageBox.critical(app, "Not a directory", f"Expected a directory:\n{path}")
        return
    _recover_in_place_append(path)
    with _announce_opening(ctx, path):
        _load_path_announced(ctx, app, path)
    _remember_if_it_loaded(ctx, path)
    _prune_frame_cache(ctx, path)


def _load_path_announced(ctx, app, path: Path) -> None:
    # Visible "Opening dataset…" guard so a slow-network open never looks frozen.
    _make_opening_dialog(ctx, "Opening dataset…")
    try:
        layout = resolve_layout(path)
        in_dir, out_dir = layout.in_dir, layout.out_dir
        if layout.opened_root:
            logger = logging.getLogger("review")
            logger.info("Detected in/out layout: in=%s  out=%s", in_dir, out_dir)
            logger.info("Fluor images from: %s  |  masks/overlays from: %s", in_dir, out_dir)
            _opening_set_phase(ctx, "Reading dataset info…")
            app._load_directory(out_dir, label=f"{path.name}/out", incoming=_read_incoming(app._read_pipeline_info, out_dir, in_dir))
        else:
            # ``out/`` opened directly still has its ``in/`` beside it (``dataset_layout``).
            if in_dir is not None:
                logging.getLogger("review").info("Detected in/ beside the opened out/: in=%s", in_dir)
            _opening_set_phase(ctx, "Reading dataset info…")
            app._load_directory(path, incoming=_read_incoming(app._read_pipeline_info, path, in_dir))
    finally:
        _close_opening_dialog(ctx)


def _recover_in_place_append(path: Path) -> None:
    """Undo an in-place append (Concatenate) a crash left unfinished, before any archive is read.

    Opening the dataset is the moment its archives are first read, and an
    append interrupted mid-member leaves an archive with no central directory
    at all. The undo restores each one byte for byte from its journal
    (:mod:`util.zip_append`); what it did, or why it left a still-running
    append alone, is logged at WARNING so it reaches the log drawer. A failure
    is logged rather than raised: the load goes on and reports whatever it
    cannot read in its own words.

    It runs on the GUI thread, deliberately (tracker M14-R18). The load around
    it is synchronous on this thread and reads every well's measurements, far
    more than an undo, which reads each journalled archive's member headers and
    a few kilobytes of tail; with no journal present it is one directory
    listing. Moving it to a worker would let the load read archives the undo is
    still rewriting. The Concatenate page's own undo, which a user starts by
    hand and may repeat, does run on a worker.
    """
    # An ``in/`` with no ``out/`` beside it is still an input folder an append may have been writing.
    in_dir = resolve_layout(path).in_dir or (path / "in" if (path / "in").is_dir() else None)
    if in_dir is None:
        return
    logger = logging.getLogger("review")
    with swallow(f"undoing an unfinished in-place append in {in_dir}", level=logging.WARNING):
        result = zip_append.recover(in_dir)
        for line in result.lines:
            logger.warning("Recovery (%s): %s", path.name, line)
        if result.blocked:
            logger.warning(result.blocked)


def _remember_if_it_loaded(ctx, path: Path) -> None:
    """Add *path* to the recent-datasets list, if the load actually found wells.

    **On success only, and success means wells.** A folder that opened without
    raising and yielded nothing readable — the wrong directory, an ``out/`` the
    pipeline never wrote to — is not a dataset the user wants offered back to
    them on the next launch, and offering it would make the list a record of
    the user's mistakes rather than of their work. ``well_paths`` is the test
    because it is what every other part of Review treats as "there is a dataset
    here".

    The path stored is the one Review was *pointed at*, not the ``out`` half it
    may have descended into, so reopening from the list takes the same branch
    through :func:`load_path` that the original open took. The name stored is
    ``dataset_display_name``'s answer for the folder actually loaded, which is
    the one that knows to say the root's name rather than the literal "out".

    Failing to remember must never cost the user the dataset they just opened,
    which is already loaded and on screen by the time this runs — so a settings
    backend that will not write is logged and dropped.
    """
    dataset = ctx.state.dataset
    layout = resolve_layout(path)
    asked = layout.out_dir if layout.opened_root else path
    # A folder with no wells leaves the dataset that was open, with its wells: that one is not what *path* holds.
    if not dataset.well_paths or dataset.data_dir != asked:
        return

    loaded = dataset.data_dir
    # ``app_settings()`` and not ``ctx.window._qsettings()``: ``ctx.window`` is
    # the review widget and ``_qsettings`` belongs to the main window that
    # contains it, with no forwarding — so that spelling read as absent in the
    # shipped app and this list never wrote a thing.
    try:
        record_open(core_app_settings.app_settings(), path, dataset_display_name(loaded),
                    time.time())
    except Exception:
        # Loud, because the two ways this can fail — an unreachable settings
        # backend and an empty history — render identically to the user, and a
        # DEBUG line is how the whole feature stayed silently dead once before.
        logging.getLogger("review").warning(
            "%s was loaded but could not be added to the recent-datasets "
            "list; the list will not offer it next launch.", path,
            exc_info=True)


def _prune_frame_cache(ctx, path: Path) -> None:
    """Reclaim Parquet cache files the open dataset can no longer address.

    One listdir, on a path already open, at the one moment the set of wells is
    known to be current: a cache entry whose CSV has been renamed or deleted can
    never be read or overwritten again, so nothing else would reclaim it.

    Its own function rather than a few lines inside the recents recorder, which
    is where it first landed — a reader deleting the recents call would have
    silently disabled cache reclamation with it, and the recorder returns early
    for a folder that yielded no wells, which has nothing to do with whether
    this dataset has stale cache files.
    """
    prune(Path(ctx.state.dataset.data_dir or path))


def _reset_gating_state(ctx) -> None:
    """Clear the previous dataset's scatter-gate / cell-gating / per-cell
    override state on a dataset swap.

    The persistence loaders (``cell_gating.load_from_pipeline_info``,
    ``cell_overrides.load_from_data_dir``) early-return when the new dataset has
    no sidecar, leaving this state in place — where it silently filters the new
    dataset's cells / redefines fraction-on (audit X1). Reset it to the "no
    gating" defaults before hydration; the new dataset's own sidecar (if any)
    repopulates it afterwards.

    Epic-cellgating: the scatter-gate geometry + use-flags + per-layer gate
    selections are typed state on ``ctx.state.cell_gating``, reset here in
    lock-step with the R6 gate values.
    """
    app = ctx.window  # transitional bridge (A3)
    cg = app._app_state.cell_gating
    cg.scatter_gates = []
    cg.own_gates_aside = []
    cg.use_scatter_gates = False
    cg.use_scatter_thresh = False
    cg.gating_choices = None
    cg.thresh_choices = None
    cg.fov_selection = None
    # The previous dataset's pass; the new one's projector must apply nothing
    # until a pass runs on it.
    cg.applied_gating = None
    cg.sidecar_seen = None
    cg.unsaved = False
    cg.sidecar_present = False
    cg.starting_cutoffs = True
    cg.notice_after_pass = None
    cg.load_notice = None
    cg.pass_pending = False
    cg.restore_notice = None
    # The gate *values* leak the same way as the scatter-gate config: the
    # cell_gating loader merges them in additively and early-returns for a
    # dataset with no gating block, so a stale fluor gate / ThreshFracOn would
    # silently filter the new dataset's cells. Clear the typed slice; no widget
    # sync is needed — recalculate_threshold (later in the load) rebuilds the
    # Cell-Gating rows to their defaults before re-applying any persisted values,
    # and the gating accessors read this slice, not the edits.
    cg.fluor_gates.clear()
    for bank in CUTOFF_BANKS:
        getattr(cg, bank.values_attr).clear()
    cg.own_cutoffs.clear()
    ctx.runtime.review.included_overrides = {}
    # Through ``feature_slice``, like every other feature slice this function
    # touches: attribute access raises for a build with Heat Map profiled out,
    # and this line runs on *every* dataset open, so it would take the whole
    # app down rather than degrade one tab.
    _heatmap = app._app_state.feature_slice("heatmap")
    if _heatmap is not None:
        _heatmap.active_layout_name = None


def _reset_sample_definitions_state(ctx) -> None:
    """Clear the previous dataset's sample-definition selection state on a swap.

    ``selections`` / ``current_selection_id`` / ``notes_text`` are only
    overwritten by the sample-definitions hydrator when the new dataset has a
    block; ``active_solo_wells`` is never reset. Left in place, they'd carry the
    previous dataset's replicate sets / groups / notes into the new one (audit
    X1 pattern, mirroring :func:`_reset_gating_state`). ``well_labels`` is reset
    in ``DatasetState.begin_load``; ``plot_groups`` is reset in the load block;
    ratio metrics, heat-map layouts and the Multivariate configuration are reset
    by their own hydrators, which clear when the new dataset has no section
    rather than returning — the channel-combo cascade a ratio change triggers
    must not run here, on the not-yet-loaded dataset.
    """
    sel = ctx.state.selection
    sel.selections = []
    sel.current_selection_id = None
    # Set for a file whose groups could not be brought up to date, which says nothing about the next one: left on, no
    # group of any dataset opened after it was saved.
    sel.v2_writes_disabled = False
    sel.blocks_read = {}
    sel.active_solo_wells.clear()
    sel.notes_text = ""
    # Sync every Notes editor so none keeps showing the previous dataset's text
    # (the hydrator re-fills them only when the new dataset has notes). Mirrors
    # the clear in ``reset_scopes._clear_sample_definitions``; no-op for an
    # editor that has not been built.
    _clear_notes_editors(ctx)


def _reset_curation_state(ctx) -> None:
    """Drop the previous dataset's QC thresholds and saved cells before the new one's rows are read.

    Their loaders replace them, but one that fails leaves them as they were, and the projectors that run on every
    opened well would then filter the new dataset by the old one's choices. The other curation layers are cleared by
    ``DatasetState.begin_load`` and :func:`_reset_gating_state`.
    """
    ctx.state.qc.params = None
    ctx.state.qc.focus_cut_reset_from = None
    saved = ctx.state.cell_sets
    saved.sets, saved.stale, saved.exclude = [], {}, None
    saved.highlight = saved.missing_highlight = saved.browsing = None


def _report_incomplete_wells(ctx) -> str:
    """Announce wells whose results cover fewer FOV-groups than their input. Returns the status line's sentence.

    The pipeline records this per well in ``pipeline_info.json``'s
    ``run_report`` block (``pipeline/run_report.py``). It exists because a well
    whose FOV-groups partly failed still writes a CSV and an ``<well>_out.zip``
    built from the groups that survived — output that is, on disk, identical in
    shape to a well that processed cleanly. Every per-field number for such a
    well then describes whatever fields happened to make it through, and the
    first symptom a user sees is an error bar that isn't there.

    So: say it at load, by name, before any plot is drawn from it.
    """
    report = (ctx.state.dataset.pipeline_info or {}).get("run_report") or {}
    wells = report.get("wells") or {}
    listed = [w for w in (report.get("incomplete_wells") or [])
              if w in ctx.state.dataset.well_paths]

    def _count(w: str, key: str) -> int:
        return int((wells.get(w) or {}).get(key) or 0)

    # A nanowell well is counted in timepoints and its record carries ``groups_reached``: the timepoints the run gave
    # a verdict. Split per well: ``total - reached`` are groups the run never reached (failed), and
    # ``reached - covered`` are timepoints it reached but did not address (``unaddressed``, ``no_lattice``), a
    # finding that re-running the well cannot change and that QC Triage shows. A record without ``groups_reached``
    # has only failed groups, ``total - covered``.
    def _failed(w: str) -> int:
        reached = _count(w, "groups_reached") if "groups_reached" in (wells.get(w) or {}) else _count(w, "groups_covered")
        return max(0, _count(w, "groups_total") - reached)

    def _unaddressed(w: str) -> int:
        if "groups_reached" not in (wells.get(w) or {}):
            return 0
        return max(0, min(_count(w, "groups_reached"), _count(w, "groups_total")) - _count(w, "groups_covered"))

    incomplete = [w for w in listed if _failed(w) > 0]
    unaddressed = [w for w in listed if _unaddressed(w) > 0]
    if not incomplete and not unaddressed:
        return ""
    messages: list[str] = []
    if incomplete:
        missing = sum(_failed(w) for w in incomplete)
        shown = ", ".join(incomplete[:6]) + ("…" if len(incomplete) > 6 else "")
        msg = (f"{len(incomplete)} well(s) are incomplete ({shown}) — {missing} "
               "FOV-group(s) missing from their results")
        logging.getLogger("review").warning(
            "%s. Per-field statistics for these wells describe only the fields that "
            "were processed. Details: %s",
            msg,
            "; ".join(
                f"{w}: {_count(w, 'groups_total') - _failed(w)}/{_count(w, 'groups_total')} FOV-groups"
                for w in incomplete[:6]
            ),
        )
        messages.append(msg)
    if unaddressed:
        msg = f"{sum(_unaddressed(w) for w in unaddressed)} timepoint(s) not addressed — see QC Triage"
        logging.getLogger("review").warning(
            "%s. Wells: %s", msg, "; ".join(f"{w}: {_unaddressed(w)}" for w in unaddressed[:6]))
        messages.append(msg)
    # One toast holding both lines, as the load's other toasts join it (``NotificationService.one_toast``).
    ctx.notify.toast("\n".join(messages), kind="warn", msec=9000)
    line = "; ".join(messages) + (" — see the log." if incomplete else "")
    ctx.notify.set_status(line)
    return line


class _Gap(NamedTuple):
    """One thing the dataset has saved that this load did not bring back, and the wells it is missing for when it came
    back for the others."""

    what: str
    wells: tuple[str, ...] = ()
    #: The same in a few words, for a toast; empty when *what* is short already.
    brief: str = ""

    def text(self, shown: int | None, *, brief: bool = False) -> str:
        """In words, naming at most *shown* wells (``None``: every one)."""
        what = brief and self.brief or self.what
        if not self.wells:
            return what
        more = "…" if shown is not None and len(self.wells) > shown else ""
        return f"{what} for {', '.join(self.wells[:shown])}{more}"


def _load_gap_text(gaps: list[_Gap], *, shown: int | None = 6) -> str:
    """The one line that says what a load did not bring back; ``""`` when nothing is missing."""
    if not gaps:
        return ""
    return f"Loaded with {len(gaps)} item(s) missing: {'; '.join(gap.text(shown) for gap in gaps)}"


#: The longest report the status line is given whole; a longer one is cut there as it is in the toast.
_STATUS_CHARS = 160


def _brief_gap_text(gaps: list[_Gap], *, shown: int = 6) -> str:
    """:func:`_load_gap_text` for a toast, which is gone in seconds: each item in a few words and at most *shown* of them.
    Says where the rest is when it left something out."""
    if not gaps:
        return ""
    more = "…" if len(gaps) > shown else ""
    text = (f"Loaded with {len(gaps)} item(s) missing: "
            f"{'; '.join(gap.text(shown, brief=True) for gap in gaps[:shown])}{more}")
    return text if text == _load_gap_text(gaps, shown=None) else f"{text} — see the log."


def _status_gap_text(gaps: list[_Gap]) -> str:
    """The report as the status line shows it: in full when it is short enough, else as the toast says it."""
    text = _load_gap_text(gaps)
    return text if len(text) <= _STATUS_CHARS else _brief_gap_text(gaps)


#: What ``persistence.json`` holds, as the load's report names it.
_IN_THE_DOC = ("field exclusions, triage decisions, QC thresholds, crop region, ratios, saved selections, "
               "Saved Plots, layouts, page settings and the saved view")
#: The same of ``pipeline_info.json``.
_IN_THE_RUN_RECORD = ("the run's record, gates, ON cutoffs, the fields of view in use, sample definitions and sample "
                      "variables")
_NOT_SAVED = "changes to what it holds will not be saved"


def _persistence_doc_gaps(ctx) -> list[_Gap]:
    """``persistence.json`` as one missing item, when none of it can be read; otherwise its sections that cannot.

    An unread document's sections then all look absent to their loaders, exactly like a plate nobody has ever configured, and the natural
    next move is to define all of it again. *Degraded*: the file cannot be parsed, and the next save keeps a copy of
    it first. *Foreign*: another build's ``schema_version``, so this session writes nothing to it and an edit made
    now is lost when the window closes.
    """
    _doc.read(ctx.state)
    ds = ctx.state.dataset
    if ds.persistence_doc_foreign:
        return [_Gap(f"everything in persistence.json ({_IN_THE_DOC}), which was written by a different version of "
                     "All-Well and is left untouched, so changes to these made now will not be saved",
                     brief=f"persistence.json, from a different version ({_NOT_SAVED})")]
    if ds.persistence_doc_degraded:
        return [_Gap(f"everything in persistence.json ({_IN_THE_DOC}), which could not be read and will be kept beside "
                     "a new one", brief="persistence.json")]
    return [_Gap(name) for name in _doc.unread_sections(ctx.state) + losses.in_document(ctx.state, view_losses)]


def _run_record_gaps(ctx) -> list[_Gap]:
    """``pipeline_info.json`` as one missing item, when none of it can be read; every save into it refuses then
    (``_io.update_json_atomic``), so it stays as it is. When it can, the blocks of the wrong type in it, which each
    reader takes as absent, and the saved rows that cannot be used."""
    rows = losses.in_pipeline_info(ctx.state)
    if not pipeline_info_is_unreadable(ctx.state.dataset.data_dir):
        saved, record = mistyped_blocks(ctx.state.dataset.data_dir)
        return [_Gap(name) for name in saved + unusable_entries(ctx.state.dataset.data_dir) + rows] + (
            [_Gap(f"pipeline_info.json entries {', '.join(record)}")] if record else [])
    return [_Gap(f"everything in pipeline_info.json ({_IN_THE_RUN_RECORD}), which could not be read and is left "
                 "untouched, so changes to these made now will not be saved",
                 brief=f"pipeline_info.json ({_NOT_SAVED})")]


def _report_unfinished_dataset(ctx) -> str:
    """Say that a Datasets tool has not finished writing the dataset that was loaded. Returns the note, ``""`` if none.

    Its wells look like a whole small plate, so nothing Review shows would otherwise tell that some are missing."""
    folder = ctx.state.dataset.data_dir
    note = unfinished_note(Path(folder).parent) if folder and Path(folder).name.lower() == "out" else ""
    if note:
        logging.getLogger("review").warning("%s", note)
        ctx.notify.set_status(note)
        ctx.notify.toast(note, kind="warn", msec=12000)
    return note


def _report_unusable_fov_labels(ctx) -> str:
    """Announce wells whose FOV labels don't identify their fields of view. Returns the status line's sentence.

    Every per-field number the app produces — the bar and line error bars, the
    events-per-field panel, the Statistics tab's ``n`` — groups on the CSV's
    ``fov`` column. When a well's filenames didn't match the schema that column
    arrives as a single repeated placeholder, and the pooled result is
    indistinguishable from a genuine single-field well. The aggregation now
    reports those statistics as undefined instead of guessing, but silence about
    *why* is what let the original problem look like a plotting glitch, so this
    says it once, by name, in the status line, a toast, and the log.

    Rows are loaded lazily, so this reads the verdicts recorded by ``get_rows``
    for the wells whose frames the load pass already built.
    """
    verdicts = getattr(ctx.state.dataset, "fov_integrity", None) or {}
    bad = sorted(w for w, v in verdicts.items() if not getattr(v, "trusted", True))
    if not bad:
        return ""
    shown = ", ".join(bad[:6]) + ("…" if len(bad) > 6 else "")
    msg = (f"{len(bad)} well(s) have unusable FOV labels ({shown}) — per-field "
           "statistics are undefined for them")
    logging.getLogger("review").warning(
        "%s. Reasons: %s", msg,
        "; ".join(f"{w}: {verdicts[w].reason}" for w in bad[:6]),
    )
    ctx.notify.set_status(msg + ".")
    ctx.notify.toast(msg, kind="warn", msec=9000)
    return msg + "."


def load_directory(ctx, d: Path, label=None, incoming: _Incoming | None = None) -> None:
    """Load the per-well CSVs in *d*, holding every plot until the load can draw them once.

    See ``review/core/plot_hold.py``: the hold is lifted before ``dataset_loaded``
    is emitted, or handed to the Cell Gating pass the load started, and lifted
    here in any case if the load ends some other way (an early return, a raise).
    """
    # Who asked, on disk before anything is read: a Windows session crashed just after a 38-well load that nobody at
    # the window had started, and the log named the wells it read but not what opened the dataset.
    boot_diag.boot(f"dataset load: opening {d} (asked by {boot_diag.caller_chain(skip_files=(Path(__file__).name, 'runtime_app.py', 'lazy.py'))})")
    plot_hold.hold(ctx, plot_hold.HOLD_LOADING)
    try:
        with _announce_opening(ctx, d):
            _load_directory_held(ctx, d, label, incoming)
    finally:
        if plot_hold.held_for(ctx) == plot_hold.HOLD_LOADING:
            plot_hold.release(ctx)
        # The load's status line (``load_progress``) stops listening however
        # the load ended.
        dataset = getattr(getattr(ctx, "state", None), "dataset", None)
        if dataset is not None:
            dataset.read_listener = None
            if dataset.after_load is not None:
                with swallow("name the loaded dataset on the window"):
                    dataset.after_load()


def _load_directory_held(ctx, d: Path, label=None, incoming: _Incoming | None = None) -> None:
    app = ctx.window  # transitional bridge (A3)
    _opening_set_phase(ctx, "Scanning folder…")
    # ``.csv`` and ``.csv.gz`` side by side: a finished well's CSV is gzipped, an
    # older or still-running dataset's is not, and one folder can hold both.
    csvs_all = [p for p in glob_csvs(d) if not p.name.startswith(".")]
    # Sniffing opens every CSV header (a network read each) — drive it as a
    # progress loop that pumps the event loop so the window stays responsive
    # instead of silently hanging before the load even starts.
    csvs = []
    n_all = len(csvs_all)
    _opening_set_phase(ctx, f"Scanning {n_all} file(s)…", value=0, maximum=n_all or 1)
    for i, p in enumerate(csvs_all, 1):
        if _looks_like_well_measurement_csv(p):
            csvs.append(p)
        _opening_set_phase(ctx, f"Scanning {i}/{n_all}…", value=i)
    skipped = [p for p in csvs_all if p not in csvs]
    if skipped:
        logging.getLogger("review").info(
            "Skipping %d non-measurement CSV(s): %s",
            len(skipped),
            ", ".join(p.name for p in skipped[:8]) + ("…" if len(skipped) > 8 else ""),
        )
    if not csvs:
        _close_opening_dialog(ctx)  # don't stack a warning behind the modal guard
        if csvs_all:
            QMessageBox.warning(
                app,
                "No compatible CSVs",
                "CSV files were found, but none looked like well-measurement input files.\n"
                "Please select the analysis output folder containing per-well CSVs.",
            )
        else:
            QMessageBox.warning(app, "No CSVs", f"No .csv or .csv.gz files found in:\n{d}")
        return
    # Leave Split View before swapping datasets: the load restores view-state
    # (which navigates the notebook) and runs a full redraw, both of which assume
    # the normal single-notebook layout — the detached split panes break it.
    # Guarded so the feature stays one-line removable (``_split_active`` is never
    # set when split_view isn't installed).
    if ctx.runtime.split.active:
        exit_split(ctx)
        sync_split_toggle_button(ctx, False)
    # An export running on its worker thread stops, and has reported, before any of the outgoing dataset's state is
    # touched: it must not commit, or file Saved Plots records, for a dataset that is no longer the open one.
    stop_runtime_callable(ctx.runtime, "batch_export", "stop_run")
    _stop_the_outgoing_gating_pass(ctx)
    # Save the outgoing dataset's state before swapping data dirs, so reopening
    # it later restores what the user left — and so that no debounced write is
    # still queued when the data directory changes underneath it. A pending
    # ``schedule_save`` timer that survives the swap fires against the *new*
    # dataset's directory and writes the previous dataset's ratios, layouts or
    # curation into it.
    left = _save_the_outgoing_dataset(ctx)
    if incoming is not None:
        _take_on(ctx, incoming)
    # DatasetState resets the per-dataset caches (data dir, well paths, row
    # cache, persistence doc) for the switch to the new data directory.
    app._app_state.dataset.begin_load(d)
    n = len(csvs)
    # ``allow_user_input=False`` on both pumps below: this loop empties the
    # caches first and refills them one CSV at a time, so a click dispatched
    # between two files reaches the sidebar, commit and tab handlers while the
    # dataset is half-built. The repaint is still wanted — a plate of CSVs on a
    # network share takes long enough that a frozen window reads as a hang.
    try:
        _clear_the_last_dataset(ctx, app)
        _show_progress(ctx, n, f"Loading {n} CSV file(s)…", allow_user_input=False)
        _opening_set_phase(ctx, f"Loading {n} well CSV(s)…", value=0, maximum=n)
        _open_wells(ctx, app, csvs)
        app._hide_progress()
        # From here the load reads wells for its own purposes, not one per CSV, so
        # the CSV count is finished while much of the work is still ahead. Each
        # phase names itself, and counts the wells it reads from disk.
        # Everything the load has to say in a toast goes in one: two would cover each other.
        with ctx.notify.one_toast():
            with LoadProgress(ctx, n) as progress:
                display, gating_started, gaps = _restore_loaded_dataset(ctx, app, d, label, progress, left)
            loaded, notes = _say_loaded(ctx, app, n, display, gating_started)
            if gaps:
                # After the load's last status line, which would otherwise replace it.
                say_gaps(ctx, _status_gap_text(gaps), logged=_load_gap_text(gaps, shown=None),
                         toast=_brief_gap_text(gaps))
            left = _with_kept(app._app_state.dataset, left)
            line = _after(_status_gap_text(gaps), left, *notes)
            _say_left(ctx, left, line)
            if notes:
                # Each note wrote the line over the one before: all of them together, in one.
                ctx.notify.set_status(line)
                ctx.notify.status_owner = None
        label = getattr(app, "_status_lbl", None)
        if label is not None and label.text() != loaded:
            app._app_state.dataset.reported_for = d
            if ctx.state.cell_gating.pass_pending:
                ctx.state.cell_gating.load_notice = label.text()
    except Exception:
        # The status line must not go on naming a phase that will never end.
        logging.getLogger("review").exception("Loading %s failed", d)
        app._hide_progress()
        failed = f"Could not finish loading {label or d} — see the log."
        app._set_status(failed)
        app._app_state.dataset.reported_for = d
        _say_left(ctx, left, _after(failed, left))
        if ctx.state.cell_gating.pass_pending:
            ctx.state.cell_gating.load_notice = _after(failed, left)
        # The load may have reset the plot state before it failed; the controls have to show what it holds now.
        # Until this dataset's saved view is in, the replicate unit is still the closed dataset's, which is no
        # preference to carry to another; after that it is this dataset's own. Either way the saved view is kept: a
        # later save writes only what is set from here (``core/view_failed_load.py``).
        with swallow("refresh the controls after a load that failed"):
            if not app._app_state.dataset.view_restored:
                default_replicate_unit(ctx)
            refresh_inclusion_controls(ctx)
        with swallow("reset the heat map settings that were not read"):
            _reset_unread_heat_map(ctx)
        with swallow("keep the saved view of the dataset that did not finish loading"):
            failed_load.hold(ctx)
        with swallow("note what the load had not read"):
            keep_copy.note_unread_by_a_failed_load(ctx.state)
        raise


def _clear_the_last_dataset(ctx, app) -> None:
    """Drop what the screen and the state hold of the dataset being left, before the new one's is read."""
    # Everything a save writes goes first, before anything here that could fail: a load that stops must not leave the last
    # dataset's corrections or settings to be saved into this one.
    # Clear the prior dataset's gate / override / cell-gating state before the
    # new dataset hydrates (audit X1 — stops cross-dataset gate leakage).
    _reset_gating_state(ctx)
    # Same X1 pattern for the sample-definition selection state (replicate sets /
    # groups / notes / solo wells): the hydrator early-returns for a dataset with
    # no sample_definitions block, so clear before it runs.
    _reset_sample_definitions_state(ctx)
    # And for the curation the new dataset may fail to read: nothing of the old one may go on filtering its rows.
    _reset_curation_state(ctx)
    app._app_state.selection.selected_wells.clear()
    app._app_state.selection.last_sel = None
    app._app_state.selection.prev_sel = set()
    app._app_state.selection.plot_groups = []
    # Per-dataset state that names wells, timepoints or intensities of the
    # plate being closed. Each slice owns the list of what that means for it;
    # ``view_state.restore`` puts back whatever the *new* dataset saved, and it
    # early-returns when the new plate has no saved block — which is why these
    # have to be cleared here rather than merely overwritten there.
    app._app_state.plot.reset_for_new_dataset()
    app._app_state.export_prefs.reset_for_new_dataset()
    app._app_state.image_view.reset_for_new_dataset()
    _clear_saved_settings(ctx)
    # Let this dataset speak for itself about a missing ``area_px``. The
    # warning is deduplicated per entry point so it is one line rather than one
    # per redraw, and a set never cleared makes the *second* dataset a session
    # opens the silent one — which is the one whose empty plots are harder to
    # explain, because the first dataset's warning has scrolled away.
    data_loading.reset_missing_area_warnings()
    # Drop every Image Table cache that describes the previous dataset — decoded
    # images, last render, prefetch markers, the hover readout's MFI index, the
    # pooled Auto LUT — through the slice's own list, so a cache added to it
    # cannot be left out here. They are keyed by well/channel/variant, not by
    # data dir, and a reload keeps those names for different numbers. Bumps the
    # slice's generation too, which is what stops a lookup queued before this
    # swap from landing after it. Skipped when Image Browser is disabled (no
    # image_table slice).
    _image_table = app._app_state.feature_slice("image_table")
    if _image_table is not None:
        _image_table.clear_caches()
        # Cleared per load, set True by view_state_io.apply_image_table when it
        # restores a saved grid for this load — tells the on_dataset_loaded reset
        # hook below (registry._loaded_image_table) not to clobber a selection
        # that was just correctly restored (view_state.restore() runs, and can
        # force-build + apply this tab, earlier in this same load).
        ctx.runtime.image_table.restored_this_load = False
    # Gate on the review_image slice, not hasattr(method): runtime_app defines
    # _invalidate_review_image_frame_cache unconditionally (a lazy shim), so the
    # hasattr is always true — the slice is the real "Image Browser present" test.
    if app._app_state.feature_slice("review_image") is not None and hasattr(
        app, "_invalidate_review_image_frame_cache"
    ):
        app._invalidate_review_image_frame_cache()
    # Drop the image caches on a dataset swap: every cached ZipFile handle, so
    # the new dataset's per-well zips aren't read through a previous dataset's
    # handle (or, worse, one pointing at a since-deleted file), and the app-wide
    # decoded-array LRU, whose pixels belong to the previous dataset. One call
    # for both, so neither can be dropped without the other.
    try:
        ImageRepository.invalidate()
    except Exception:
        swallowed()  # was: pass (silent except)
    # Signal any in-flight smFISH "Apply to All" worker to abort so
    # it doesn't overwrite the *new* dataset's CSVs with counts
    # computed against the previous dataset.
    smfish_cancel = ctx.runtime.smfish.cancel_event
    if smfish_cancel is not None:
        try:
            smfish_cancel.set()
        except Exception:
            swallowed()  # was: pass (silent except)


def _clear_saved_settings(ctx) -> None:
    """The last dataset's ratios, heat-map layouts, Batch Export groups and page settings. Its heat-map display settings
    go only if the load stops before reading this one's (:func:`_reset_unread_heat_map`)."""
    ctx.state.channel.set_ratio_metrics([])
    ctx.runtime.heatmap.layouts = []
    ctx.runtime.batch_export.export_groups_doc = {}
    for panel in ((ctx.runtime.batch_export.inline_state or {}).get("panels") or {}).values():
        with swallow("drop the last dataset's Batch Export groups"):
            panel._reload_persisted_groups()
    multivariate = ctx.state.feature_slice("multivariate")
    if multivariate is not None:
        restore_slice_defaults(multivariate, "multivariate")
        ctx.runtime.multivariate.config_loaded = False      # the page reads its section when it is next shown
    nanowell = ctx.state.feature_slice("nanowell")
    if nanowell is not None:
        nanowell.apply_config({})
        nanowell.config_for = None                          # likewise


def _reset_unread_heat_map(ctx) -> None:
    """After a load that stopped before the heat-map settings were read: its defaults, not the last dataset's.

    A load that finishes leaves them, so a dataset that saved none keeps the ones on screen."""
    heatmap = ctx.state.feature_slice("heatmap")
    if heatmap is not None and "heatmap_layouts" not in ctx.state.dataset.layers_read:
        restore_slice_defaults(heatmap, "heatmap")
        ctx.features.call("heatmap.sync_widgets", ctx)


def _save_the_outgoing_dataset(ctx) -> str:
    """Save the open dataset before another takes its place. Returns what the load then has to say about it."""
    dataset = ctx.state.dataset
    if dataset.data_dir is None:
        return ""
    dataset.persistence_doc_leaving = True
    try:
        try:
            ctx.persistence.save("view_state")
        except Exception:
            logging.getLogger("review").exception("view_state save on switch failed")
        try:
            ctx.persistence.flush_all()
        except Exception:
            logging.getLogger("review").exception(
                "pending autosave flush on dataset switch failed")
    finally:
        dataset.persistence_doc_leaving = False
    said = " — ".join(dataset.kept_notices)
    dataset.kept_notices.clear()
    return said


def _after(*notes: str | None) -> str:
    """One status line holding the *notes* that say something, in the order given."""
    return " — ".join(note for note in notes if note)


def _with_kept(dataset, notice: str) -> str:
    """*notice*, then what this load has to say about the curation files it kept (``persistence/keep_copy.py``)."""
    return _after(notice, " — ".join(dataset.kept_notices))


def _say_left(ctx, notice: str, line: str) -> None:
    """Say what was not saved to the dataset the load left; *line* is the status line, with what it already said."""
    if not notice:
        return
    logging.getLogger("review").warning("%s", notice)
    with swallow("reporting a refused save of the outgoing dataset"):
        # The window's toast writes the status line as well, so the line is written after it.
        ctx.notify.toast(notice, kind="error", msec=12000)
        ctx.notify.set_status(line)
        ctx.notify.status_owner = None


def _stop_the_outgoing_gating_pass(ctx) -> None:
    """Cancel the pass of the dataset being closed, before anything it reads or writes is the new one's.

    It names the wells it was started on and reads each frame, and records its gates, through the live state: left
    running, it would gate the arriving dataset's wells by the closed one's gates. Its queued signals are dropped too
    (``cell_gating.controller._while_in_charge``), so its status lines do not replace this load's."""
    worker = ctx.runtime.cell_gating.worker
    if worker is not None:
        worker.cancel()


@contextmanager
def _saved_layer(name: str, unread: list[_Gap]):
    """Keep one saved layer's failure from costing the others, and record that it did not come back."""
    try:
        yield
    except Exception:
        unread.append(_Gap(name))
        logging.getLogger("review").warning("loading %s failed", name, exc_info=True)


def _read_layer(ctx, persistence, domain: str, name: str, unread: list[_Gap]) -> None:
    """Load *domain*; record *name* when what is saved for it is there and cannot be read (its loader says ``False``), or
    what of it cannot: a part its loader names, or how many of its records (``_doc.Dropped``), or a list of both."""
    try:
        said = persistence.load(domain)
    except Exception:
        keep_copy.note_layer(ctx.state, domain)
        raise
    if said is not None and said is not True:
        # Before anything can save over it: what was not read is kept beside the new file then.
        keep_copy.note_layer(ctx.state, domain)
    if said is False:
        unread.append(_Gap(name))
        return
    for part in said if isinstance(said, list) else [said]:
        if isinstance(part, str):
            unread.append(_Gap(part))
        elif isinstance(part, _doc.Dropped):
            unread.append(_Gap(part.text(name)))


def _note_wells(name: str, failed: list[str] | None, unread: list[_Gap]) -> None:
    """Record the wells a layer could not be applied to."""
    if failed:
        unread.append(_Gap(name, tuple(sorted(map(str, failed)))))


def _load_curation_layers(ctx, app) -> list[_Gap]:
    """Hydrate every saved layer that decides which cells are counted, each on its own.

    Returns what did not come back: the layers that could not be read or applied, and the wells a layer could not be
    applied to.
    """
    unread: list[_Gap] = []
    # Per-cell Segmentation-tab overrides (cell_overrides.json), projected onto row['Included'] before any controller
    # queries cached rows, so all downstream stats honour user curation. Safe no-op when no patch file exists.
    with _saved_layer("cell overrides", unread):
        _read_layer(ctx, app._persistence, "cell_overrides", "cell overrides", unread)
        apply_curation_to_cache(ctx)
    # Saved cells, and the set excluded from analysis, before any row is read.
    with _saved_layer("saved cells", unread):
        _read_layer(ctx, app._persistence, "cell_sets", "saved cells", unread)
        apply_saved_cells_gate_to_cache(ctx)
    # Fields excluded by hand from QC triage are curation too, and are hydrated with it for the same reason: before any
    # controller reads a row. The projector re-runs on every frame ``get_rows`` loads later.
    with _saved_layer("field exclusions", unread):
        _read_layer(ctx, app._persistence, "field_exclusions", "field exclusions", unread)
        _note_wells("field exclusions", apply_field_exclusions_to_cache(ctx), unread)
    with _saved_layer("triage decisions", unread):
        _read_layer(ctx, app._persistence, "triage_decisions", "triage decisions", unread)
    # QC-layer thresholds (qc_params.json, else seeded from pipeline_info), with the QC_Pass verdict projected onto any
    # already-cached rows. Safe no-op when neither file exists.
    with _saved_layer("QC thresholds", unread):
        _read_layer(ctx, app._persistence, "qc_params", "QC thresholds", unread)
        # Both halves of recompute_qc_all (not bare apply_qc_to_cache): project QC_Pass AND invalidate the
        # stats/aggregation cache + bump override_version, so the post-load redraw reflects the just-hydrated thresholds.
        # Bare apply only writes the column, leaving any cache built earlier in the load sequence stale. The second half
        # is told of no failed well: this load's own report names them.
        failed = ctx.features.query("qc.reproject_verdicts", ctx, default=[])
        ctx.features.call("qc.finish_recompute", ctx, [])
        _note_wells("QC thresholds", failed, unread)
    # Sync the Cell Gating QC gate row if it has been built.
    with swallow("refresh the QC gate widgets"):
        ctx.features.call("qc.refresh_gate_widgets", app)
    # The crop region and the frames it is scoped to (persistence.json::crop_region), with Crop_Pass projected onto
    # any already-cached rows. Safe no-op when unset.
    with _saved_layer("crop region", unread):
        _read_layer(ctx, app._persistence, "crop_region", "crop region", unread)
        _note_wells("crop region", ctx.features.query("crop.project_cache", ctx, default=[]), unread)
    return unread


def _load_section(persistence, domain: str, gaps: list[_Gap]) -> None:
    """Load *domain*; one whose loader raises is named among *gaps*. The registry notes it, so it is copied before it is
    saved over."""
    try:
        persistence.load(domain)
    except Exception:
        _logger.exception("Loading %s failed", domain)
        gaps.append(_Gap(_doc.SECTION_TYPES[domain][1]))


def _restore_loaded_dataset(ctx, app, d: Path, label, progress, left: str) -> tuple[str, bool, list[_Gap]]:
    """Everything a load does once its wells are open, each phase named on *progress*.

    Returns the dataset's display name, whether a gating pass was started, and what the dataset has saved that did not
    come back.
    """
    progress.phase("Restoring saved analysis")
    gaps = _persistence_doc_gaps(ctx) + _run_record_gaps(ctx)
    app._rebuild_all_timepoints_cache()
    app._rebuild_all_fovs_cache()
    build_tok_to_label(ctx)
    # Apply any sample_definitions persisted inside pipeline_info.json before
    # we prune groups against the loaded well set, so saved replicate-set and
    # group state is hydrated and then validated by the same pruning pass that
    # cleans stale wells.
    if hasattr(app, "_load_sample_definitions_from_pipeline_info"):
        try:
            app._load_sample_definitions_from_pipeline_info()
        except Exception:
            _logger.exception("Loading the sample definitions failed")
            keep_copy.note_block(ctx.state, "sample_definitions")
            gaps.append(_Gap("sample definitions"))
    # The plate's annotation axes. Unconditional, and its loader assigns even
    # when the new dataset has no block: a plot grouped by `Dose` would
    # otherwise keep drawing the previous plate's doses over this plate's
    # numbers, with the page's own masthead naming the new dataset. Before the
    # export groups and the draw order, which name their values.
    app._persistence.load("sample_variables")
    _load_section(app._persistence, "plot_groups", gaps)
    _load_section(app._persistence, "export_groups", gaps)
    if hasattr(app, "_plot_groups_refresh"):
        try:
            app._plot_groups_refresh()
        except Exception:
            swallowed()
    unread = _load_curation_layers(ctx, app)
    # Hydrate user-defined line-plot draw order (line_order.json).
    _load_section(app._persistence, "line_order", gaps)
    app._refresh_sidebar_map()
    _preview = app._app_state.feature_slice("preview")
    if _preview is not None and _preview.selected_well not in app._app_state.dataset.well_paths:
        _preview.selected_well = None
    if hasattr(app, "_sidebar_preview_plate"):
        app._refresh_preview_picker()
    ctx.features.call("labels.grid_refresh", ctx)
    # Refresh Home's definition tabs so any newly loaded labels / groups
    # appear without requiring a tab switch.
    if hasattr(app, "_groups_centre_refresh"):
        try:
            app._groups_centre_refresh()
        except Exception:
            swallowed()  # was: pass (silent except)
    # Auto-load any persisted ratio definitions and heatmap layouts that live
    # in the same data directory. Both calls are safe no-ops when no file
    # exists; errors are logged and swallowed.
    #
    # Reset ratio metrics first: ``ratios.load_from_data_dir`` early-returns when
    # the new dataset has no ``ratios`` section, which would leave the previous
    # dataset's ratio channels defined (and computing wrong per-cell values).
    # Done here (not in the early reset block) because ``set_ratio_metrics`` runs
    # a channel-combo cascade that must see the loaded dataset — the same call the
    # ratios hydrator makes below, and ``recalculate_threshold`` rebuilds the
    # combos afterward.
    progress.phase("Restoring ratio metrics and sample variables")
    set_ratio_metrics(ctx, [])
    app._persistence.load("ratios")
    # The band's Group by combo lists the sample variables, and is hidden when
    # a plate declares none. Refreshed here rather than on first use because the band is built
    # once at startup and a stale combo would offer the previous plate's
    # variables against this plate's wells.
    with swallow("refresh the Group by control for the new dataset"):
        refresh_group_by_combo(ctx)
    # And the tab itself. Replacing the state is only half of it: the plate
    # keeps the previous dataset's colours, rings and sentence until something
    # repaints it, so a plate of one well showed four ringed wells from the
    # plate before — with stale value chips still connected. Through the
    # feature service seam, so core names no feature.
    with swallow("refresh the Variables tab for the new dataset"):
        ctx.features.call("variables.refresh", ctx)
    # Eagerly hydrate Cell Gating thresholds from ``pipeline_info.json`` so the
    # very first plot draw (line / bar / batch export) has the user's
    # per-channel and per-ratio ThreshFracOn values available. The Cell Gating
    # sub-tab is otherwise built lazily on first visit, which would leave the
    # threshold lookup falling back to its 50.0 default — silently filtering
    # every cell out of a ratio-based plot until the user clicks anything that
    # triggers the sub-tab build. ``_load_gating_from_pipeline_info`` force-
    # builds the sub-tab when needed and writes the saved values into the
    # ThreshFracOn / FluorGating edits in one pass.
    if hasattr(app, "_load_gating_from_pipeline_info"):
        try:
            app._load_gating_from_pipeline_info()
        except Exception:
            logging.getLogger("review").exception(
                "Eager Cell Gating load from pipeline_info failed"
            )
            keep_copy.note_block(ctx.state, "cell_gating")
            gaps.append(_Gap("gates and ON cutoffs"))
    # Hydrate saved smFISH thresholds so the spinbox shows the value
    # that matches the spot counts already baked into the per-well CSVs.
    # The smFISH tab is built lazily, so this primarily populates the
    # in-memory cache (app._smfish_thresholds_saved); the spinbox itself
    # is restored when the tab populates its channel combo.
    app._persistence.load("heatmap_layouts")
    # Hydrate view-state (active tab, selected wells, channel, fold-change
    # scopes, per-tab combos) — must come after the cross-cutting state
    # (channels, wells, ratios, heatmap layouts) is loaded so validation
    # against the active dataset's options can drop stale values cleanly.
    view_gaps: list[str] = []
    try:
        view_gaps = list(app._persistence.load("view_state") or ())
        app._app_state.dataset.view_restored = True
        if view_gaps:
            keep_copy.note_section(ctx.state, "view_state", "saved view")
    except Exception:
        logging.getLogger("review").exception("view_state load failed")
        gaps.append(_Gap("saved view"))
    if hasattr(app, "_heatmap_layout_table"):
        try:
            ctx.features.call("heatmap.refresh_layout_panel", ctx)
        except Exception:
            swallowed()  # was: pass (silent except)
    display = label or str(d)
    app._dir_label.setText(display)
    refresh_dataset_button(app)
    progress.phase("Restoring channels and gates")
    recalculate_threshold(ctx)
    # The Ratios table was filled with the ratios above, when the channel list was still the last dataset's: a row whose
    # channel was not on it showed the first one instead, and Apply would have saved that.
    refresh_ratio_panel(ctx)
    # Cell Gating's CDFs and optimizer lists are left owed: every call the load
    # made rebuilt the tab's controls without reading, and the reading is done
    # when the Cell Gating tab is shown (``home.controller.pay_cell_gating_if_shown``)
    # — a first-frame read of every well for figures only that tab draws.
    # Apply any non-default gating thresholds that were just hydrated from
    # pipeline_info.json. Running the worker once here (rather than from
    # _recalculate_threshold, which fires on every channel/metric switch)
    # keeps Included flags consistent with the loaded thresholds.
    gaps += [_Gap(name) for name in view_gaps] + unread
    gating_started = _kick_off_gating_owing(ctx, gaps, left)
    # Re-sync the smFISH tab so its cached well→zip map, channel list, and
    # extractor reflect the freshly loaded dataset. Without this, a dataset
    # reload (e.g., after Analyze pipeline completes) leaves the tab pointing
    # at the previous dataset's zips and shows no images until the user
    # re-selects a well. (Stays a direct call — a tab-specific resync, not a
    # redraw; it moves onto the bus when the smFISH tab is relocated.)
    # Feature-owned post-load refresh, fanned out from the registry so core
    # names no feature and imports none that a build profile excluded. Each
    # feature's ``on_dataset_loaded`` hook owns its ordering + guards internally.
    progress.phase("Preparing tabs")
    for _descriptor in app._features.with_hook("on_dataset_loaded"):
        try:
            _descriptor.on_dataset_loaded(ctx)
        except Exception:
            logging.getLogger("review").exception(
                "on_dataset_loaded hook for %r failed", _descriptor.name)
    # Announce on the bus. RedrawCoordinator subscribes dataset_loaded and runs
    # the post-load plot redraw — the emit is the redraw trigger. A load that
    # started a gating pass hands the hold to it instead, so the plate is drawn
    # once, gated, when the pass ends (``plot_hold.release_after_gating``); the
    # emit's redraw then only marks every plot owed, and the placeholders say why.
    progress.phase("Drawing plots")
    _hand_plots_to_gating_or_release(ctx, app, gating_started)
    app._event_bus.dataset_loaded.emit(app._app_state.dataset)
    # Sync the band's ThreshFracOn quick-edit once everything has settled (the
    # gating edits are now hydrated and the active channel is final), so the box
    # shows the loaded threshold instead of its 50.0 default.
    refresh = getattr(app, "_refresh_thresh_frac_quick_edit", None)
    if callable(refresh):
        refresh()
    # Re-run the active tab's activation. Sidebar visibility + per-tab population
    # is owned by on_tab_change -> the active leaf's on_activate; but a same-tab
    # (re)load emits no notebook currentChanged (setCurrentByName is a no-op on
    # the current page), so the active tab would otherwise keep its pre-load,
    # empty sidebar until the user switched tabs — the reported Image Table
    # "wells/channels don't load until I switch tabs / drag" bug. on_tab_change
    # reads the current leaf itself and every on_activate is idempotent, so this
    # cleanly repopulates whichever tab is active. Guarded so a refresh failure
    # never breaks the (critical) load path.
    progress.phase("Refreshing the current tab")
    try:
        on_tab_change(ctx)
    except Exception:
        logging.getLogger("review").exception(
            "post-load active-tab refresh failed")
    # Whether the Plotting band offers Observations: Cells | Nanowells depends on the dataset just loaded.
    # heavy: would load matplotlib, matplotlib.backends
    from review.core.observation_band import refresh_current
    refresh_current(ctx)
    return display, gating_started, gaps


def _hand_plots_to_gating_or_release(ctx, app, gating_started: bool) -> None:
    """End the load's plot hold: hand it to a running gating pass, or lift it.

    See ``review/core/plot_hold.py``. Asked again rather than taken from
    *gating_started* alone: the status line repaints between phases, which
    delivers queued signals, so a short pass can already have finished — and a
    hold handed to a pass that has ended would never be lifted.
    """
    worker = getattr(getattr(getattr(ctx, "runtime", None), "cell_gating", None), "worker", None)
    if gating_started and worker is not None and worker.isRunning():
        plot_hold.hold(ctx, plot_hold.HOLD_GATING)
        refresh_empty_state_pages(app)
    else:
        plot_hold.release(ctx)


def _say_loaded(ctx, app, n: int, display: str, gating_started: bool) -> tuple[str, list[str]]:
    """The load's last status line, then anything it has to report. Returns that first line, which is what stands when
    there is nothing to report, and the sentences reported, the most serious first: wells missing, then fields missing,
    then statistics that are undefined. Each report writes the line itself, so the caller writes them together.

    Said last, so "Loaded" is not on screen while the phases before it still
    run. A load that started a gating pass says so: the plots wait for it, and
    its own progress counts the wells as it gates them.
    """
    worker = getattr(getattr(getattr(ctx, "runtime", None), "cell_gating", None), "worker", None)
    still_gating = gating_started and worker is not None and worker.isRunning()
    line = f"Loaded {n} well(s) — {display}" + (" — applying cell gating…" if still_gating else "")
    app._set_status(line)
    incomplete = _report_incomplete_wells(ctx)
    unusable = _report_unusable_fov_labels(ctx)
    unfinished = _report_unfinished_dataset(ctx)
    # The caches this load filled are given back if the app then sits in the
    # background (review/core/idle_memory.py).
    idle_memory.install(ctx)
    return line, [note for note in (unfinished, incomplete, unusable) if note]


def _open_wells(ctx, app, csvs) -> None:
    """Register every well of an opening dataset, reading rows while they fit.

    Rows are read while the plate fits the row-cache budget and not after: once
    a load has had to evict a well, reading more would only evict more. A plate
    that fits therefore opens exactly as it always did, every well held; one that
    does not opens with the wells that fit and a summary of every well
    (``review/data/well_summary.py``), which is all the open itself needs. The
    rest are read when a view asks for them.
    """
    n = len(csvs)
    loading_rows = True
    for i, p in enumerate(csvs, 1):
        tok = app._extract_well_token(csv_stem(p.name))
        key = tok if tok else csv_stem(p.name)
        # On disk before the read, so a load that never comes back names the file it was reading.
        boot_diag.boot(f"dataset load: reading {p.name} ({i}/{n})")
        # The repository's open is the same load a lazy read reaches on a cache
        # miss: it registers the path, reads the CSV, runs every registered
        # projector and records the FOV verdict. This pass used to do those four
        # things itself, which is how the eager and lazy paths came to disagree
        # about which layers a cached frame carries.
        ctx.state.repo.open_well(key, p, load_rows=loading_rows)
        if loading_rows and getattr(ctx.state.dataset.cache, "evictions", 0):
            loading_rows = False
            logging.getLogger("review").info(
                "Opened the first %d of %d wells into memory; the rest are summarised and read when a view "
                "needs them (%s).", i, n, ctx.state.dataset.cache.describe())
        _step_progress(ctx, i, f"Loading {i}/{n}: {p.name}",
                       allow_user_input=False)
        _opening_set_phase(ctx, f"Loading {i}/{n}: {p.name}", value=i)


def _kick_off_gating_owing(ctx, gaps: list[_Gap], left: str) -> bool:
    """Start the load's gating pass, leaving it the message about *gaps*, and *left*, to post when it ends.

    The pass writes its own status lines over the load's. The message is left before the pass starts, because a short
    one can end while the load is still going, and is taken back when no pass was started. A pass still pending when
    the load ends is given the load's last line instead (``_load_directory_held``), which holds anything else it said.
    """
    cg = ctx.state.cell_gating
    cg.load_notice = _after(_status_gap_text(gaps), _with_kept(ctx.state.dataset, left)) or None
    before = getattr(getattr(getattr(ctx, "runtime", None), "cell_gating", None), "worker", None)
    started = _kick_off_gating_after_load(ctx)
    if getattr(getattr(getattr(ctx, "runtime", None), "cell_gating", None), "worker", None) is before:
        cg.load_notice = None
    return started


def _kick_off_gating_after_load(ctx) -> bool:
    """Start the Cell Gating pass when the loaded gates need one. ``True`` when it started."""
    app = ctx.window  # transitional bridge (A3)
    if not hasattr(app, "_cell_gating_fluor_gate_edits"):
        return False
    # Cell-area gating is retired (now QC-owned); only a non-default
    # fluorescence gate needs the gating worker kicked off here. Values come
    # from the typed slice (R6), synced from the edits / persistence load.
    has_non_default_gate = any(
        float(val) > 0.0
        for val in app._app_state.cell_gating.fluor_gates.values()
    )
    # Scatter-gate inclusion / thresholding modes also need the pass so
    # Gate_Pass / Gate_On are computed from the persisted gates on load (neither
    # has a per-channel edit to inspect).
    use_scatter = app._app_state.cell_gating.use_scatter_gates
    use_thresh = app._app_state.cell_gating.use_scatter_thresh
    if has_non_default_gate or use_scatter or use_thresh:
        ctx.features.call("cell_gating.start_worker", ctx)
        worker = getattr(getattr(getattr(ctx, "runtime", None), "cell_gating", None), "worker", None)
        return worker is not None and worker.isRunning()
    # No worker, so nothing else repaints the tab's "Included for analysis"
    # line and its funnel — and this is the commonest path, since a dataset
    # whose gates are all at their defaults takes it. Without the refresh the
    # label keeps the *previous* dataset's counts after a plate swap: a real
    # number, for the wrong plate, with nothing to distinguish it from the
    # right one. ``cell_gating_refresh_included_count`` recomputes from the row
    # cache and no-ops when the label has not been built yet.
    ctx.features.call("cell_gating.refresh_included_count", ctx)
    return False


def _looks_like_well_measurement_csv(path: Path) -> bool:
    """Guard loader input: accept only per-well measurement CSV schemas."""
    try:
        with open_csv_text(path) as fh:
            reader = csv.reader(fh)
            header = next(reader, [])
    except (OSError, *GZ_READ_ERRORS, StopIteration):
        return False
    if not header:
        return False
    cols = [str(c).strip().lower() for c in header]
    has_timepoint = any(c in {"timepoint_hours", "timepoint"} for c in cols)
    has_measure_col = any(
        c.endswith("_mean_intensity") or c.endswith("_smfish_count")
        for c in cols
    )
    return has_timepoint and has_measure_col


def build_tok_to_label(ctx) -> None:
    app = ctx.window  # transitional bridge (A3)
    app._app_state.dataset.tok_to_label = {tok: csv_stem(p.name) for tok, p in app._app_state.dataset.well_paths.items()}


def load_path_shim(ctx, path):
    app = ctx.window  # transitional bridge (A3)
    # Drain any pending deferred tab builds so post-load redraw paths
    # (e.g., the bar redraw in _recalculate_threshold call sites) hit
    # fully-constructed tabs instead of unbuilt placeholders.
    app._drain_pending_centre_builders()
    load_path(ctx, path)
    refresh_plot_empty_states(app)
