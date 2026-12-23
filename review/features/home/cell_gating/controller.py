"""Cell Gating behaviour: the gating workers, the threshold optimizers, the
scatter-gate plumbing, and the handlers the persistence layer re-fires.

Everything here is orchestration over ``ctx`` — it reads and writes the typed
``ctx.state.cell_gating`` slice, drives the two ``QThread`` workers, and pushes
results at the widgets the tab built. It imports the drawing layers
(:mod:`renderer`, :mod:`opt_curve_view`) and the pure math
(:mod:`gating_compute`); it never imports :mod:`tab_view`, which imports *it*.

Public surface (unchanged by the module split — these are the names the core
controllers, the feature registry, and the persistence layer call):

* :func:`cell_gating_load_cell_areas` — repopulate cell-area + per-channel
  fluorescence CDFs from the currently-selected wells.
* :func:`cell_gating_load_threshold_frac_on` — push the typed slice's
  ThreshFracOn values onto the line-edits.
* :func:`cell_gating_get_fluor_gate(ctx, channel)` /
  :func:`cell_gating_get_thresh_frac_on(ctx, channel)` — read the current
  threshold for *channel* from the typed ``CellGatingState`` slice (R6); the
  line-edits are the input surface, not the source of truth.
* :func:`cell_gating_on_gating_change` /
  :func:`cell_gating_on_threshold_frac_on_change` — re-fired by the persistence
  layer when defaults are restored.
* :func:`cell_gating_start_gating_worker` — kick off the background
  ``GatingWorker`` after a programmatic load.
"""

from __future__ import annotations

import copy
import logging
import time
from dataclasses import dataclass
from functools import partial

import numpy as np
import pandas as pd

from PySide6.QtCore import QThread, Signal
from PySide6.QtWidgets import QLabel, QLineEdit

from core import debug_flags as _debug_flags
from review.core.channel_state_controller import (
    count_cutoff_tip,
    get_all_fluor_gates,
    ratio_label_for,
    refresh_thresh_frac_quick_edit,
    seg_channel_token_of,
)
from review.core.plot_orchestrator import redraw_app
from ui.controls.spec import Option
from core.safe import swallow, swallowed
from core.weak_slot import weak_ctx_slot
from review.core.selection_controller import invalidate_stats_cache, invalidate_threshold_results
from review.data.curation import apply_curation_to_cache
from review.data.data_loading import get_rows, held_wells_note, resolve_value_series
from review.data.plate_scan import per_well
from review.domain.gating_state import (
    COUNT_BANK, COUNT_CUTOFF_BANKS, CUTOFF_BANKS, FRAC_BANK, SPOTS3D_BANK, CutoffBank, bank_counts_voxels, cutoff_bank, default_thresh_frac_on,
    fluor_gate_for, resolve_gate_key,
)
from review.data.dataset_dims import dataset_is_volume
from review.domain.metric_registry import channel_supports_metric, metric_column_exists_here
from review.domain.plot_members import plot_replicate_sets
from review.domain.viewer_state import parse_rc
from review.features.home.cell_gating.gating_compute import (
    _cell_gating_first_frame_rows,
    _cell_gating_valid_rows,
    VALIDITY_COLUMNS,
    _distinct_timepoints,
    _earliest_timepoint,
    _gate_geom_sig,
    _optimize_thresh_frac_on_between_wells,
    _timepoint_label,
    _valid_values_for_channel,
    apply_fluor_gating,
    format_inclusion_counts,
    gate_table_banks,
    gate_table_headers,
    format_inclusion_funnel,
    format_optimizer_result as _format_opt_result,
    inclusion_counts,
    inclusion_funnel,
)
from review.features.home.cell_gating.opt_curve_view import (
    _cell_gating_show_opt_curve_popup,
)
from review.features.home.cell_gating.fov_view import refresh_fov_selection_widgets
from review.data.fov_selection import available_fovs, normalise_selection, selected_fovs
from review.features.home.cell_gating.renderer import _cell_gating_plot_cdf
from review.features.home.cell_gating.threshold_table_view import ThresholdTable
from widgets.squeeze_label import SqueezeWrapLabel
from ui import metrics
from ui.text_roles import show_not_applicable

# Pixel geometry for this module's controls. Named rather than written
# inline so the number is stated once and a reader can see what it sizes
# (ARCHITECTURE §8: never hardcode a pixel size at a call site).
#: The gate and cutoff fields hold this many digits' width.
_GATE_EDIT_CHARS = 8
_THRESH_EDIT_CHARS = 8

# Plain import: the curation projector lives in the data layer, so re-asserting
# the user's per-cell edits after a gating pass no longer reaches across into
# Image Browser and no longer needs the lazy hop that kept both deletable.

logger = logging.getLogger("review.gating_worker")


def gating_pass_config(ctx) -> dict:
    """What a gating pass applies, as ``apply_fluor_gating``'s keyword arguments."""
    return {
        # Cell-area gating is retired here — it now lives in the QC layer
        # (QC_Pass at the df_included_mask chokepoint). This pass gates on
        # fluorescence only; QC composes with its Included result downstream.
        "fluor_gates": get_all_fluor_gates(ctx),
        # "Use scatter gates" mode replaces the per-channel FluorGating: the
        # filtering gate selected on the Cell Gating tab — a single named gate,
        # or the union of all gates — defines the Included population instead of
        # the intensity floors.
        "use_scatter": bool(ctx.state.cell_gating.use_scatter_gates),
        # Copies of the gate dicts, not the dicts: the Scatter tab edits a gate's
        # corners in place on every drag event, and a configuration that shared
        # them would re-gate a reloaded well with a box the pass never applied.
        "gating_gates": copy.deepcopy(cell_gating_selected_scatter_gates(ctx, "gating")),
        # Thresholding has its OWN gate selection (independent of the gating
        # layer): cells inside its gate(s) define the "on" population for
        # fraction-on (Gate_On column).
        "use_thresh": bool(ctx.state.cell_gating.use_scatter_thresh),
        "thresh_gates": copy.deepcopy(cell_gating_selected_scatter_gates(ctx, "thresh")),
        "ratios": ctx.state.channel.ratio_index or {},
    }


def nanowell_values_for(ctx) -> pd.DataFrame | None:
    """The nanowell rows the gates a pass applies read (``observations.nanowell_gate_values``), or ``None`` when no
    such gate is drawn on a nanowell metric. GUI thread only: whoever starts a :class:`GatingWorker` hands it these
    (``worker.nanowell_values``) before it runs."""
    from review.data.observations import nanowell_gate_values

    cg = ctx.state.cell_gating
    gates = [*(cell_gating_selected_scatter_gates(ctx, "gating") if cg.use_scatter_gates else []),
             *(cell_gating_selected_scatter_gates(ctx, "thresh") if cg.use_scatter_thresh else [])]
    try:
        return nanowell_gate_values(ctx, gates)
    except Exception:
        # A gate that cannot be read against its nanowells includes no cell, which the summary's count shows;
        # the rest of the pass still runs.
        swallowed()
        return None


class GatingWorker(QThread):
    """Apply cell-gating thresholds to every cached well row off the GUI thread.

    Emits ``progress`` after each well is processed so the status bar advances
    incrementally (1/N → 2/N → …). On clean completion, invalidates the stats
    cache and emits ``finished_ok``.

    The cancellation flag is checked between wells; setting it via
    ``cancel()`` aborts cleanly without touching the stats cache.
    """

    progress = Signal(int, int)  # (current, total)
    finished_ok = Signal()
    failed = Signal(str)         # emitted with the error message on any crash

    def __init__(self, ctx, parent: object | None = None) -> None:
        super().__init__(parent)
        self._ctx = ctx
        self._cancelled = False
        #: The nanowell rows a gate on a nanowell metric reads, set by whoever starts the pass, on the GUI thread:
        #: the Nanowells feature computes them and its memo is not for a worker (``nanowell_values_for``).
        self.nanowell_values = None
        #: Set once the pass has stopped writing to the cached frames and is
        #: about to report its end — the moment a GUI-thread reader of those
        #: frames may go ahead (``_gating_pass_writing``), even though the
        #: thread itself is still unwinding.
        self.ended = False
        #: Why the pass failed, or ``""``. Kept beside the ``failed`` signal for a caller that asks once the pass is
        #: over and may have connected too late to hear it (``allwell_agent.py``).
        self.error = ""

    def cancel(self) -> None:
        self._cancelled = True

    def run(self) -> None:
        # A raise in _run_inner previously killed the QThread with no signal:
        # finished_ok never fired, the UI stayed stuck, and the exception
        # vanished into sys.excepthook (audit E7). Route it through ``failed``
        # so the caller can release the UI and report it.
        try:
            self._run_inner()
        except Exception as exc:
            logger.exception("gating worker failed")
            self.error = str(exc) or type(exc).__name__
            self.ended = True
            self.failed.emit(str(exc))

    def _run_inner(self) -> None:
        debug = _debug_flags.cell_gating_debug_enabled()
        config = gating_pass_config(self._ctx)
        config["nanowell_values"] = self.nanowell_values
        fluor_gates = config["fluor_gates"]
        # Recorded before the first well is written, so a well evicted and
        # re-read at any point during or after this pass is gated the same way
        # by the projector (``gating_compute.apply_gating_to_cache``). Not by a
        # pass already cancelled — its replacement has recorded, or is about to
        # record, the configuration in force — and asserted again when the pass
        # completes, which settles the one interleaving the check cannot: a
        # cancel landing between it and the assignment.
        if self._cancelled:
            return
        self._ctx.state.cell_gating.applied_gating = config
        labels = list(self._ctx.state.dataset.well_paths)
        total = len(labels)

        if debug:
            logger.info(
                "GatingWorker start: wells=%d fluor_gates=%s",
                total, fluor_gates,
            )

        included_total = 0
        excluded_total = 0

        for idx, label in enumerate(labels):
            if self._cancelled:
                if debug:
                    logger.info(
                        "GatingWorker cancelled at well %d/%d (%s)",
                        idx, total, label,
                    )
                # Cancelling does not un-write the wells already gated. Their
                # frames carry new inclusion columns and the version counter has
                # already moved, but the stats cache was only ever cleared on the
                # success path below — so a cancelled scan used to leave group
                # statistics computed from the pre-gating rows. Clear them here
                # too: a half-applied gating is still an applied gating.
                invalidate_stats_cache(self._ctx)
                return

            # Only the wells the row cache holds are gated here. A well it does
            # not hold is not read at all: the gating projector applies the
            # configuration recorded above to the next read of that well, so a
            # frame gated now would only be evicted unread, and the count the
            # pass would take from it is used by nothing but the debug log. It
            # used to be read whole for that, then narrowly; it is now skipped,
            # with ``rows_version`` still bumped so nothing remembered of it is
            # served.
            repo = getattr(self._ctx.state, "repo", None)
            df = repo.rows_or_none(label) if repo is not None else None
            if df is None:
                self._ctx.state.dataset.note_rows_changed()
                self.progress.emit(idx + 1, total)
                continue
            row_count = len(df)
            # Per-well gating math lives in cell_gating_compute.apply_fluor_gating
            # (audit A3) — it writes Included / Gate_Pass / Gate_On and returns
            # the included count. Pure (df + gate config in), so it's unit-tested
            # without a GUI fixture.
            well_included = apply_fluor_gating(df, **config)

            # This well's inclusion columns just changed, so any memoized
            # aggregation of it must decline. Bumped per well rather than once
            # at the end: the scan yields to the GUI thread between wells, so a
            # redraw can land mid-scan and must not be served a stale entry for
            # a well already rewritten.
            self._ctx.state.dataset.note_rows_changed()

            included_total += well_included
            excluded_total += row_count - well_included

            if debug:
                logger.info(
                    "GatingWorker progress %d/%d well=%s rows=%d included=%d",
                    idx + 1, total, label, row_count, well_included,
                )

            self.progress.emit(idx + 1, total)
            # Yield to the GUI thread so the progress bar can repaint and the
            # cancel button stays responsive between wells.
            time.sleep(0.01)

        if not self._cancelled:
            # See the recording above: a cancelled predecessor can have written
            # its configuration after this pass recorded its own.
            self._ctx.state.cell_gating.applied_gating = config
            # Re-apply user overrides on top of the gating-computed Included
            # so per-cell curation in the Segmentation tab is not clobbered by
            # threshold-based recomputes.
            try:
                apply_curation_to_cache(self._ctx)
            except Exception:
                swallowed()  # was: pass (silent except)
            # CRITICAL: Only invalidate stats cache, NOT _refresh_review_csv_rows.
            # That call deep-copies every cached row across every well and
            # blows up memory by orders of magnitude.
            invalidate_stats_cache(self._ctx)
            if debug:
                logger.info(
                    "GatingWorker finished: wells=%d included=%d excluded=%d",
                    total, included_total, excluded_total,
                )
            self.ended = True
            self.finished_ok.emit()


# ── public API ────────────────────────────────────────────────────────────

def _first_frame_values(df, channels, ratios) -> tuple | None:
    """One well's first-frame cell areas, positive channel values and ratios, or ``None``.

    Respects every inclusion layer except the fluorescence decision
    (``_cell_gating_valid_mask``) — these CDFs are what that gate is set from.
    """
    if df is None or df.empty:
        return None
    frame_df, _ = _cell_gating_first_frame_rows(df)
    if frame_df is None or frame_df.empty:
        return None
    frame_df = _cell_gating_valid_rows(frame_df)
    if frame_df.empty:
        return None
    areas = np.empty(0)
    if "area_px" in frame_df.columns:
        area = pd.to_numeric(frame_df["area_px"], errors="coerce").to_numpy()
        areas = area[np.isfinite(area) & (area > 0)]
    fluor: dict = {}
    for channel in channels:
        val_col = f"{channel}_mean_intensity"
        if val_col not in frame_df.columns:
            continue
        v = pd.to_numeric(frame_df[val_col], errors="coerce").to_numpy()
        positive = v[np.isfinite(v) & (v > 0)]
        if positive.size:
            fluor[channel] = positive
    ratio_vals: dict = {}
    for rm in ratios:
        num_col = rm.numerator_col()
        den_col = rm.denominator_col()
        if num_col not in frame_df.columns or den_col not in frame_df.columns:
            continue
        # The one ratio rule (``RatioMetric``: the denominator is clamped to
        # epsilon, not shifted by it), so the curve a cutoff is read from holds
        # the values the cutoff is then applied to.
        ratio = resolve_value_series(frame_df, rm.key(), {rm.key(): rm}).to_numpy(dtype=float)
        keep = np.isfinite(ratio) & (ratio > 0)
        if keep.any():
            ratio_vals[rm.display_label()] = ratio[keep]
    return areas, fluor, ratio_vals


#: The verdict columns ``_cell_gating_valid_mask`` reads. The projectors write
#: them onto a narrow read when their layer is on; asked for by name too, so a
#: file that carries them itself keeps them in the narrow frame.
_VALIDITY_COLUMNS = VALIDITY_COLUMNS


def _first_frame_columns(channels, ratios) -> set[str]:
    """The columns :func:`_first_frame_values` reads, besides the identity and verdict ones."""
    cols = {"area_px", *(f"{channel}_mean_intensity" for channel in channels), *_VALIDITY_COLUMNS}
    for rm in ratios:
        cols.update((rm.numerator_col(), rm.denominator_col()))
    return cols


def _owed_to_the_load(ctx) -> bool:
    """Whether a dataset is loading, so the reading is left to the load's end.

    A load calls :func:`cell_gating_load_cell_areas` before its inputs are final:
    from ``set_ratio_metrics`` once with no ratios and again with the loaded
    ones, from the channel switch that second call can make
    (``update_channel_selector`` → ``set_active_channel`` →
    ``recalculate_threshold``), from the tab's first build, and from the load's
    own ``recalculate_threshold``. Each call's values were superseded by the
    next, and ``set_ratio_metrics`` clears the statistics cache the per-well
    memo lives in, so each read the plate again (tracker R2). So while the plots
    are held for a load (``plot_hold.HOLD_LOADING``) a call rebuilds the
    controls and owes the reading. The load does not pay it: the reading is
    done once, when the Cell Gating tab is next shown — by which time the
    channels, ratios and gates are final — or when a gating pass that was
    running at that moment ends (:func:`cell_gating_read_owed_cell_areas`).
    """
    from review.core import plot_hold
    return plot_hold.held_for(ctx) == plot_hold.HOLD_LOADING


def cell_gating_load_cell_areas(ctx) -> None:
    """Repopulate cell-area + per-channel fluorescence CDFs from selected wells.

    During a load only the controls are rebuilt and the reading is owed (see
    :func:`_owed_to_the_load`). Each well is read narrowly — the first frame's
    columns and the verdicts' inputs — and its first-frame values remembered
    (``plate_scan``), so a repeat with the same rows, verdicts, channels and
    ratios reads nothing.
    """
    if not ctx.runtime.cell_gating.fluor_gate_edits is not None:
        return  # tab not built yet
    if _owed_to_the_load(ctx):
        ctx.runtime.cell_gating.cell_areas = []
        ctx.runtime.cell_gating.fluor_data = {}
        ctx.runtime.cell_gating.ratio_data = {}
        ctx.runtime.cell_gating.areas_owed = True
        _cell_gating_build_channel_controls(ctx)
        _cell_gating_refresh_optimizer_controls(ctx, read=False)
        ctx.runtime.cell_gating.status_label.setText("Reading cells once the dataset has loaded…")
        return
    ctx.runtime.cell_gating.areas_owed = False
    labels = _read_first_frames(ctx)
    _cell_gating_build_channel_controls(ctx)
    _cell_gating_refresh_optimizer_controls(ctx)
    _show_cell_areas(ctx, labels)


def _gating_pass_writing(ctx) -> bool:
    """Whether a gating pass is still rewriting the cached frames on its thread.

    ``GatingWorker`` adds and rewrites ``Included`` / ``Gate_Pass`` / ``Gate_On``
    on the row cache's frames — the same objects ``_read_first_frames`` filters
    — and pandas does not make that safe to do from two threads at once.
    """
    worker = getattr(getattr(getattr(ctx, "runtime", None), "cell_gating", None), "worker", None)
    try:
        return bool(worker is not None and worker.isRunning() and not getattr(worker, "ended", False))
    except RuntimeError:          # the C++ thread object is already gone
        return False


def cell_gating_read_owed_cell_areas(ctx) -> None:
    """Do the reading a load's calls to :func:`cell_gating_load_cell_areas` owed.

    Called when the Cell Gating tab is shown (``home.controller.
    pay_cell_gating_if_shown``, from Home's activation and its sub-tab change)
    and when a gating pass ends (``_cell_gating_on_finished`` /
    ``_cell_gating_on_failed``, through the same predicate). The controls were
    rebuilt by the owing calls and the saved gates mirrored onto them since, so
    only the reading is done here — the CDFs, the optimizer's timepoint and
    baseline lists and its Min/Max fit — and the edits are left alone. A no-op
    when nothing is owed, and deferred (still owed) while a gating pass is
    writing the frames it would read: the pass's end pays it.
    """
    rt = getattr(getattr(ctx, "runtime", None), "cell_gating", None)
    if rt is None or not rt.areas_owed or rt.fluor_gate_edits is None:
        return
    if _gating_pass_writing(ctx):
        rt.status_label.setText("Reading cells once cell gating has finished…")
        return
    rt.areas_owed = False
    plan = _first_frames_plan(ctx)

    def finish(collected) -> None:
        if collected is not None:
            _fill_first_frames(ctx, collected)
        _cell_gating_refresh_opt_timepoints(ctx)
        _cell_gating_refresh_opt_fc_controls(ctx)
        _cell_gating_autofill_opt_range(ctx)
        _show_cell_areas(ctx, plan.labels)

    def failed(message: str) -> None:
        rt.areas_owed = True
        rt.status_label.setText(f"Could not read the wells' cells: {message}")

    # A well neither remembered nor held is read from disk — from a network
    # share or a slow drive, long enough to freeze the window — so that reading
    # goes to a worker (``review.core.background_read``) and the status line
    # says what it is waiting for. A plate already in memory is read here.
    from review.core import background_read
    from review.data.plate_scan import remembered
    held_or_known = set(plan.labels) - set(background_read.wells_not_held(ctx, plan.labels))
    pending = [label for label in plan.labels
               if label not in held_or_known and not remembered(ctx, FIRST_FRAME_KIND, label, plan.params)]
    if pending and background_read.start(ctx, FIRST_FRAMES_READ_KEY, lambda: _collect_first_frames(ctx, plan),
                                         on_done=finish, on_failed=failed):
        rt.status_label.setText(f"Reading cells from {len(pending)} well{'s' if len(pending) != 1 else ''}…")
        return
    background_read.cancel(ctx, FIRST_FRAMES_READ_KEY)
    _read_first_frames(ctx)
    finish(None)


def _pay_owed_reading_if_shown(ctx) -> None:
    """After a pass: the reading the tab deferred while the pass ran, if it is in front."""
    try:
        ctx.features.call("home.pay_cell_gating_if_shown", ctx)
    except Exception:
        swallowed("cell gating: paying the owed reading after a pass")


#: ``plate_scan``'s kind for one well's first-frame values.
FIRST_FRAME_KIND = "cell_gating_first_frame"
#: The first-frame reading's key in ``review.core.background_read``.
FIRST_FRAMES_READ_KEY = "cell_gating_first_frames"


@dataclass(frozen=True)
class _FirstFramesPlan:
    """What :func:`_collect_first_frames` reads, settled on the window's thread before it runs."""

    labels: list
    channels: tuple
    ratios: list
    params: tuple
    columns: set


def _first_frames_plan(ctx) -> _FirstFramesPlan:
    ratios = list(ctx.state.channel.ratio_metrics or [])
    channels = tuple(ctx.state.channel.fluor_channels)
    params = (channels, tuple((rm.display_label(), rm.numerator_col(), rm.denominator_col(),
                               float(rm.epsilon or 0.0)) for rm in ratios))
    return _FirstFramesPlan(_cell_gating_source_wells(ctx), channels, ratios, params,
                            _first_frame_columns(channels, ratios))


def _collect_first_frames(ctx, plan: _FirstFramesPlan) -> tuple:
    """``(areas, fluor, ratios)`` over the plan's wells, from wells alone — no widget, so safe on a worker."""
    areas_out: list = []
    fluor_out: dict = {}
    ratio_out: dict = {}
    for label in plan.labels:
        # Remembered per well (``plate_scan``) until its rows or verdicts change,
        # and read narrowly: what is kept is one frame's values per well — the
        # first frame's cells — never the rows.
        found = per_well(ctx, FIRST_FRAME_KIND, label, plan.params,
                         lambda df: _first_frame_values(df, plan.channels, plan.ratios), columns=plan.columns)
        if found is None:
            continue
        areas, fluor, ratio_vals = found
        areas_out.extend(float(a) for a in areas)
        for channel, values in fluor.items():
            fluor_out.setdefault(channel, []).extend(float(x) for x in values)
        for name, values in ratio_vals.items():
            ratio_out.setdefault(name, []).extend(float(x) for x in values)
    return areas_out, fluor_out, ratio_out


def _fill_first_frames(ctx, collected) -> None:
    rt = ctx.runtime.cell_gating
    rt.cell_areas, rt.fluor_data, rt.ratio_data = collected


def _read_first_frames(ctx) -> list[str]:
    """Fill the CDF arrays from each source well's first frame, here and now; return the wells."""
    plan = _first_frames_plan(ctx)
    _fill_first_frames(ctx, _collect_first_frames(ctx, plan))
    return plan.labels


def _show_cell_areas(ctx, labels: list[str]) -> None:
    """Draw the CDFs just read and say where they came from."""
    if ctx.runtime.cell_gating.cell_areas:
        ctx.runtime.cell_gating.axes_stack = []
        _cell_gating_plot_cdf(ctx)
        # Name what was actually used. ``_cell_gating_wells`` falls back to every
        # loaded well when nothing is selected, and this line called them
        # "selected well(s)" regardless — so a plate with a cleared selection
        # read "Loaded 24 cells from 4 selected well(s)" with nothing selected,
        # attributing a choice to the user that the fallback had made for them.
        scoped = bool([
            label for label in ctx.state.selection.selected_wells
            if label in ctx.state.dataset.well_paths
        ])
        where = (f"{len(labels)} selected well(s)" if scoped
                 else f"all {len(labels)} wells (no wells selected)")
        ctx.runtime.cell_gating.status_label.setText(
            f"Loaded {len(ctx.runtime.cell_gating.cell_areas)} cells from "
            f"{where}, first frame of first FOV"
        )
    else:
        ctx.runtime.cell_gating.status_label.setText("No cell data found")


def _load_threshold_edits(ctx, bank: CutoffBank) -> None:
    """Push the typed slice's values of one cutoff *bank* onto its line-edits (R6).

    Only the channels a bank has an edit for are seeded — the count banks exist for the channels carrying their column, a
    3-D spot cutoff only in a whole-volume dataset — so a stored cutoff for a channel without one simply has no widget to
    seed; the slice stays the source of truth either way.

    Every edit is written, a channel the slice holds no value for with the value it starts at. The edits outlive a
    dataset, and committing any one of them reads all of them back (:func:`_cell_gating_sync_gate_state`): one left as it
    was would put the previous dataset's cutoff into this one, and then into its file.
    """
    values = getattr(ctx.state.cell_gating, bank.values_attr)
    for channel, edit in (getattr(ctx.runtime.cell_gating, bank.edits_attr, None) or {}).items():
        value = values.get(channel)
        edit.setText(str(bank.default(channel, seg_channel_token_of(ctx)) if value is None else value))


def cell_gating_load_threshold_frac_on(ctx) -> None:
    """Push the typed slice's ThreshFracOn values onto the line-edits (R6)."""
    _load_threshold_edits(ctx, FRAC_BANK)


def cell_gating_load_threshold_count_on(ctx) -> None:
    """Push the typed slice's ThreshCountOn values onto the line-edits."""
    _load_threshold_edits(ctx, COUNT_BANK)


def cell_gating_load_threshold_spots3d_on(ctx) -> None:
    """Push the typed slice's ThreshSpots3DOn values onto the line-edits."""
    _load_threshold_edits(ctx, SPOTS3D_BANK)


def cell_gating_apply_persisted_state(ctx) -> None:
    """Mirror the typed ``CellGatingState`` slice onto the Cell Gating tab's live
    widgets after a sidecar load.

    Persistence writes the loaded gate values + scatter-gate config to
    ``ctx.state.cell_gating`` (the source of truth) and then calls this so the
    tab's input surface reflects it: the FluorGating / ThreshFracOn line-edits,
    the two scatter-gate checkboxes, and the gate-filter buttons / FluorGating
    greyout / summary label. No-op for any widget not built yet — persistence
    never touches widgets itself, keeping it ``ctx``-native (this is the feature
    seam it delegates the mirror to).
    """
    # Every edit, a channel with no gate included, for the reason in ``_load_threshold_edits``.
    for channel, edit in (ctx.runtime.cell_gating.fluor_gate_edits or {}).items():
        edit.setText(str(ctx.state.cell_gating.fluor_gates.get(channel, 0.0)))
    for bank in CUTOFF_BANKS:
        _load_threshold_edits(ctx, bank)
    for attr, flag in (
        ("use_scatter_gates_cb", ctx.state.cell_gating.use_scatter_gates),
        ("use_scatter_thresh_cb", ctx.state.cell_gating.use_scatter_thresh),
    ):
        cb = getattr(ctx.runtime.cell_gating, attr, None)
        if cb is not None:
            blocked = cb.blockSignals(True)
            try:
                cb.setChecked(flag)
                if not flag and cb.isChecked() and cb.group() is not None:
                    # One of an exclusive pair is switched off only by choosing the other.
                    for other in cb.group().buttons():
                        other.setChecked(other is not cb)
            finally:
                cb.blockSignals(blocked)
    _cell_gating_refresh_gate_filter(ctx)
    _cell_gating_apply_scatter_gate_mode(ctx)
    _cell_gating_refresh_gate_summary(ctx)
    refresh_fov_selection_widgets(ctx)


def _cell_gating_sync_gate_state(ctx) -> None:
    """Parse every gate edit into the typed ``CellGatingState`` slice (R6).

    The line-edits are the input surface; the typed slice is the source of
    truth the accessors / persistence / plots read. Both ``editingFinished``
    handlers call this after their validate-all pass, and every programmatic
    ``setText`` path either routes through those handlers or (persistence
    load) writes the slice directly — so slice and widgets cannot diverge.

    Unparsable text leaves that key's last-committed value in place. (The old
    widget-reading accessors returned the 0.0 / 50.0 *defaults* for garbage
    text even though the change handlers refused to act on it — i.e. a stray
    keystroke could silently disable a gate for any concurrent redraw. Keeping
    the last-committed value is the strictly safer semantic.)
    """
    st = ctx.state.cell_gating
    for channel, edit in (ctx.runtime.cell_gating.fluor_gate_edits or {}).items():
        try:
            st.fluor_gates[channel] = float(edit.text())
        except ValueError:
            swallowed(f"cell gating: keep last FluorGating for {channel!r} (non-numeric)")
    for bank in CUTOFF_BANKS:
        values = getattr(st, bank.values_attr)
        for channel, edit in (getattr(ctx.runtime.cell_gating, bank.edits_attr, None) or {}).items():
            try:
                values[channel] = float(edit.text())
            except ValueError:
                swallowed(f"cell gating: keep last {bank.label} for {channel!r} (non-numeric)")


def _cell_gating_resolve_key(ctx, channel: str) -> str:
    """Map a channel arg onto the key used for the Cell Gating rows.

    Real fluor channels (``"gfp"``, ``"mcherry"``) are stored under their
    bare name. Ratios are stored under their full key (``"ratio:<name>"``).
    Callers can pass either the bare ratio name (``ctx.state.channel.active_channel``
    after a ratio switch) or the full ``ratio:`` key — resolve to whichever
    form actually exists in the typed slice so the user's edit is honoured.

    Matching is case-insensitive. The rows are keyed by the normalised channel
    token (``"gfp"``), but several callers hand over the channel as their
    dropdown *displays* it — the scatter tab derives ``ch_x_base`` from the
    upper-cased axis label, for one. A case-sensitive lookup missed, returned
    the default (0.0 = gate off), and the Cell Gating tab's fluorescence gate
    silently did nothing on those plots.

    The rule itself is :func:`domain.gating_state.resolve_gate_key`, which takes
    the slice rather than the context — it is pure state arithmetic, and keeping
    it in the domain is what lets ``core/`` resolve a gate key without importing
    this tab. This is the tab-side name for it."""
    return resolve_gate_key(ctx.state.cell_gating, channel)


def cell_gating_get_fluor_gate(ctx, channel: str) -> float:
    """FluorGating threshold for *channel* from the typed slice (0.0 = off).

    The tab-side name for :func:`domain.gating_state.fluor_gate_for`."""
    return fluor_gate_for(ctx.state.cell_gating, channel)


def cell_gating_get_thresh_frac_on(ctx, channel: str) -> float:
    """ThreshFracOn cutoff for *channel* from the typed slice.

    A channel with no stored cutoff falls back to its default — 50.0 for a
    readout channel, 0.0 for the nuclear/segmentation channel (see
    ``review.domain.gating_state.default_thresh_frac_on``)."""
    key = _cell_gating_resolve_key(ctx, channel)
    val = ctx.state.cell_gating.thresh_frac_on.get(key)
    if val is None:
        return default_thresh_frac_on(channel, seg_channel_token_of(ctx))
    return float(val)


def cell_gating_on_gating_change(ctx) -> None:
    try:
        for edit in ctx.runtime.cell_gating.fluor_gate_edits.values():
            float(edit.text())
    except ValueError:
        return

    _cell_gating_sync_gate_state(ctx)
    ctx.runtime.cell_gating.axes_stack = []
    _cell_gating_plot_cdf(ctx)
    if _cell_gating_persist_params(ctx):
        return          # refused: the edit was not kept, so there is nothing to apply
    cell_gating_regate_with_progress(ctx)


def cell_gating_on_use_scatter_gates_change(ctx) -> None:
    """Toggle scatter-gate inclusion: persist, restyle, and recompute Included.

    Mirrors :func:`cell_gating_on_gating_change` — reads the checkbox into the
    flag, greys the now-inactive FluorGating edits, saves the cell_gating block,
    and kicks the background gating pass so every plot/stat/export picks up the
    new population through the ``Included`` chokepoint.
    """
    cb = ctx.runtime.cell_gating.use_scatter_gates_cb
    ctx.state.cell_gating.use_scatter_gates = bool(cb.isChecked()) if cb is not None else False
    _cell_gating_apply_scatter_gate_mode(ctx)
    _cell_gating_refresh_gate_filter(ctx)  # enable/disable this layer's Gates button
    _cell_gating_refresh_gate_summary(ctx)
    if _cell_gating_persist_params(ctx):
        return          # refused: the edit was not kept, so there is nothing to apply
    ctx.runtime.cell_gating.last_gate_sig = _scatter_gate_signature(ctx)
    cell_gating_regate_with_progress(ctx)


def cell_gating_on_use_scatter_thresh_change(ctx) -> None:
    """Toggle scatter-gate thresholding (fraction-on by gate).

    Independent of the gating/inclusion toggle: it only changes how fraction-on
    is computed (Gate_On column vs the ThreshFracOn cutoff). Persist the flag and
    re-run the gating pass so the Gate_On column + the stats cache refresh.
    """
    cb = ctx.runtime.cell_gating.use_scatter_thresh_cb
    ctx.state.cell_gating.use_scatter_thresh = bool(cb.isChecked()) if cb is not None else False
    _cell_gating_apply_scatter_gate_mode(ctx)
    _cell_gating_refresh_gate_filter(ctx)  # enable/disable this layer's Gates button
    _cell_gating_refresh_gate_summary(ctx)
    if _cell_gating_persist_params(ctx):
        return          # refused: the edit was not kept, so there is nothing to apply
    ctx.runtime.cell_gating.last_gate_sig = _scatter_gate_signature(ctx)
    cell_gating_regate_with_progress(ctx)


# The gating (inclusion) and thresholding (fraction-on) layers each keep their
# own gate selection so they can be configured separately.
_GATE_MODES = ("gating", "thresh")
_GATE_CHOICES_ATTR = {
    "gating": "gating_choices",
    "thresh": "thresh_choices",
}
_GATE_BUTTON_ATTR = {
    "gating": "gating_gate_btn",
    "thresh": "thresh_gate_btn",
}
# The "scatter gates" radio of each layer's source pair, and the hint shown
# beneath it while no gate exists to pick. Stamped by the tab builder; absent
# until the tab is built, so every reader guards for None.
_GATE_RADIO_ATTR = {
    "gating": "gating_source_radio",
    "thresh": "thresh_source_radio",
}
_GATE_HINT_ATTR = {
    "gating": "gating_no_gates_hint",
    "thresh": "thresh_no_gates_hint",
}
_GATE_MODE_ACTIVE_ATTR = {
    "gating": "use_scatter_gates",
    "thresh": "use_scatter_thresh",
}


def cell_gating_selected_scatter_gates(ctx, mode: str = "gating") -> list:
    """Gates selected for *mode* ("gating" / "thresh"), as a union.

    Each layer's selection is a set of gate names; ``None`` means "all gates"
    (the default, which also auto-includes gates drawn later). An explicit
    (possibly empty) set selects exactly those names."""
    gates = ctx.state.cell_gating.scatter_gates or []
    choices = getattr(ctx.state.cell_gating, _GATE_CHOICES_ATTR[mode], None)
    if choices is None:
        return list(gates)
    chosen = set(choices)
    return [g for g in gates if str(g.get("name") or "") in chosen]


def _cell_gating_gate_names(ctx) -> list:
    return [str(g.get("name") or "")
            for g in (ctx.state.cell_gating.scatter_gates or [])
            if str(g.get("name") or "")]


def _cell_gating_set_gate_choices(ctx, mode: str, choices) -> None:
    """Commit *mode*'s selection (``None`` = all), then persist + recompute.

    Collapses a full explicit set back to ``None`` so newly drawn gates keep
    being auto-included while the user is effectively at "all"."""
    if choices is not None and set(choices) == set(_cell_gating_gate_names(ctx)):
        choices = None
    setattr(ctx.state.cell_gating, _GATE_CHOICES_ATTR[mode],
            None if choices is None else set(choices))
    _cell_gating_refresh_gate_filter(ctx)
    _cell_gating_refresh_gate_summary(ctx)
    if _cell_gating_persist_params(ctx):
        return          # refused: the edit was not kept, so there is nothing to apply
    if _cell_gating_scatter_mode_on(ctx):
        ctx.runtime.cell_gating.last_gate_sig = _scatter_gate_signature(ctx)
        cell_gating_regate_with_progress(ctx)


def _cell_gating_gate_button_text(ctx, mode: str) -> str:
    names = _cell_gating_gate_names(ctx)
    if not names:
        return "No gates"
    choices = getattr(ctx.state.cell_gating, _GATE_CHOICES_ATTR[mode], None)
    if choices is None:
        return "All gates"
    chosen = [n for n in names if n in set(choices)]
    if not chosen:
        return "None"
    if len(chosen) == 1:
        return chosen[0]
    return f"{len(chosen)} of {len(names)} gates"


def _cell_gating_refresh_gate_filter(ctx) -> None:
    """Sync both Gates buttons (text + enabled) to the current gates, pruning any
    explicitly-selected names that no longer exist (in each layer's set).

    Also drives each layer's "scatter gates" radio and its "no gates drawn yet"
    hint. Gates are drawn on a *different* tab, so whether that option is
    selectable can change while this tab sits open — deciding it once at build
    time would leave the option permanently dead for anyone who opened Cell
    Gating before drawing their first gate.
    """
    names = set(_cell_gating_gate_names(ctx))
    for mode in _GATE_MODES:
        choices = getattr(ctx.state.cell_gating, _GATE_CHOICES_ATTR[mode], None)
        if choices is not None:
            pruned = set(choices) & names
            setattr(ctx.state.cell_gating, _GATE_CHOICES_ATTR[mode],
                    None if (pruned == names and names) else pruned)
        btn = getattr(ctx.runtime.cell_gating, _GATE_BUTTON_ATTR[mode], None)
        if btn is not None:
            btn.setText(_cell_gating_gate_button_text(ctx, mode))
            # Each Gates button is only relevant when its own layer is active.
            btn.setEnabled(bool(getattr(ctx.state.cell_gating, _GATE_MODE_ACTIVE_ATTR[mode], False)))
        radio = getattr(ctx.runtime.cell_gating, _GATE_RADIO_ATTR[mode], None)
        if radio is not None:
            radio.setEnabled(bool(names))
        hint = getattr(ctx.runtime.cell_gating, _GATE_HINT_ATTR[mode], None)
        if hint is not None:
            hint.setVisible(not names)


def cell_gating_refresh_included_count(ctx, *, pending: bool = False,
                                       failed: bool = False) -> None:
    """Repaint the tab's "Included for analysis" line from the row cache.

    Counted over the held frames, which on a plate larger than the row-cache
    budget are not every well; the line then says how many it covers
    (``data_loading.held_wells_note``).

    Recomputed rather than fed from ``GatingWorker``'s own tally, for two
    reasons. The worker does not always run — a dataset whose gates are all at
    their defaults skips the pass entirely on load (see
    ``load_controller._kick_off_gating_after_load``), which would leave a
    worker-fed label blank on the commonest path. And its tally counts the
    gating layer alone, which cannot be put on one line with a QC number
    without the two failing to reconcile. Reading ``df_included_mask`` gives the
    population every plot and export actually uses.

    The walk is four vectorised comparisons per cached well — cheaper than the
    ``qc_excluded_count`` pass this tab already runs on every debounced QC
    keystroke. No-ops until the label exists.
    """
    lbl = ctx.runtime.cell_gating.included_count
    if lbl is None:
        return
    frames = list((ctx.state.dataset.cache or {}).values())
    included, total, qc_failed = inclusion_counts(frames)
    ctx.runtime.cell_gating.last_counts = (included, total, qc_failed)
    text = format_inclusion_counts(included, total, qc_failed, pending=pending, failed=failed)
    lbl.setText(text + held_wells_note(ctx) if text else text)

    # The same population, broken down by the layer that removed each cell. One
    # aggregate number says a gate did something; it cannot say which gate.
    funnel = ctx.runtime.cell_gating.funnel_label
    if funnel is not None:
        funnel.setText(format_inclusion_funnel(inclusion_funnel(frames)))
    # The FOV picker's status names the wells its selection could not reach,
    # which changes as wells load — and this runs on every load and re-gate.
    refresh_fov_selection_widgets(ctx)


def _cell_gating_scatter_mode_on(ctx) -> bool:
    """True when either scatter-gate layer (gating or thresholding) is active —
    both consume the selected gate, so the dropdown is relevant for either."""
    return bool(bool(ctx.state.cell_gating.use_scatter_gates)
                or bool(ctx.state.cell_gating.use_scatter_thresh))


def _scatter_gate_signature(ctx):
    """A hashable snapshot of what drives the gating pass — the per-layer gate
    selections (geometry + axis cols) and the two mode flags, so toggling a
    mode or changing either selection re-runs.

    Used to skip a redundant gating pass when re-entering the tab with nothing
    changed — see :func:`cell_gating_sync_scatter_gates`."""
    return (
        bool(bool(ctx.state.cell_gating.use_scatter_gates)),
        bool(bool(ctx.state.cell_gating.use_scatter_thresh)),
        _gate_geom_sig(cell_gating_selected_scatter_gates(ctx, "gating")),
        _gate_geom_sig(cell_gating_selected_scatter_gates(ctx, "thresh")),
    )


def cell_gating_sync_scatter_gates(ctx) -> None:
    """Re-sync the Cell Gating tab to the scatter gates.

    Called immediately whenever a gate is drawn / edited / cleared on the Scatter
    Plot tab (via ``_scatter_gates_changed_cb``) and on tab (re)activation as a
    backstop. Refresh the summary label always; when scatter-gate inclusion is on
    and the gate set changed since the last pass (signature-guarded so repeat
    calls are cheap), re-run the gating worker so every other plot/stat/export
    reflects the new gates. Recomputing on every change is safe for the per-cell
    scatter, which keeps the full cloud by default and — through
    ``collect.scatter_points_gated`` — suppresses its opt-in gate filter while a
    gate is being drawn or edge-dragged, so the gated cluster's own points never
    vanish from under the box being drawn.
    """
    if not ctx.runtime.cell_gating.use_scatter_gates_cb is not None:
        return  # tab not built yet
    _cell_gating_refresh_gate_filter(ctx)
    _cell_gating_apply_scatter_gate_mode(ctx)
    _cell_gating_refresh_gate_summary(ctx)
    if not _cell_gating_scatter_mode_on(ctx):
        return
    sig = _scatter_gate_signature(ctx)
    if sig != ctx.runtime.cell_gating.last_gate_sig:
        ctx.runtime.cell_gating.last_gate_sig = sig
        cell_gating_start_gating_worker(ctx)


def _cell_gating_apply_scatter_gate_mode(ctx) -> None:
    """Grey out the edits each scatter-gate mode replaces, so an editable field
    never misleads:

    * scatter-gate *inclusion* on → the FluorGating edits no longer drive
      Included, so disable them;
    * scatter-gate *thresholding* (fraction-on) on → the gate(s) define the "on"
      population instead of the per-channel ThreshFracOn cut, so disable those.

    (Each layer's Gates button is enabled per-layer in
    _cell_gating_refresh_gate_filter.)"""
    gating_on = bool(bool(ctx.state.cell_gating.use_scatter_gates))
    for edit in (ctx.runtime.cell_gating.fluor_gate_edits or {}).values():
        edit.setEnabled(not gating_on)
    thresh_on = bool(bool(ctx.state.cell_gating.use_scatter_thresh))
    for edit in (ctx.runtime.cell_gating.thresh_frac_edits or {}).values():
        edit.setEnabled(not thresh_on)


def _gate_target_phrase(ctx, mode: str) -> str:
    """Short description of *mode*'s selected gates for the summary line."""
    gates = cell_gating_selected_scatter_gates(ctx, mode)
    if not gates:
        return "no gates selected"
    if getattr(ctx.state.cell_gating, _GATE_CHOICES_ATTR[mode], None) is None:
        return f"all {len(gates)} gate(s)"
    if len(gates) == 1:
        return f"gate “{gates[0].get('name')}”"
    return "gates " + ", ".join(str(g.get("name")) for g in gates)


def _cell_gating_refresh_gate_summary(ctx) -> None:
    """Update the gate summary label describing each active layer's selection.
    Refreshed on build, toggle, gate change, and load."""
    lbl = ctx.runtime.cell_gating.gate_summary
    if lbl is None:
        return
    if not _cell_gating_scatter_mode_on(ctx):
        lbl.setText("")
        return
    if not (ctx.state.cell_gating.scatter_gates or []):
        lbl.setText(
            "No scatter gates drawn yet — draw one on the Scatter Plot tab."
        )
        return
    parts = []
    if bool(ctx.state.cell_gating.use_scatter_gates):
        parts.append(f"Inclusion: {_gate_target_phrase(ctx, 'gating')}")
    if bool(ctx.state.cell_gating.use_scatter_thresh):
        parts.append(f"Fraction-on: {_gate_target_phrase(ctx, 'thresh')}")
    lbl.setText("  •  ".join(parts))


def cell_gating_on_threshold_frac_on_change(ctx) -> None:
    try:
        for edit in ctx.runtime.cell_gating.thresh_frac_edits.values():
            float(edit.text())
        _cell_gating_sync_gate_state(ctx)
        _cell_gating_persist_params(ctx)
        # The cutoff changes which counted cells are "on", never which cells
        # count: every well's population is kept, so the redraw reads nothing.
        invalidate_threshold_results(ctx)
        # Redraw this tab's own CDFs too. They carry the ON-cutoff line now,
        # and ``cell_gating_on_gating_change`` — the FluorGating sibling ten
        # lines of code away — has always redrawn them for its own line. Without
        # this the cutoff the user just typed stayed where the old one was, on
        # the very panel they are looking at to choose it.
        ctx.runtime.cell_gating.axes_stack = []
        _cell_gating_plot_cdf(ctx)
        # ``_redraw`` only fans out to the default-scope plots (line /
        # distribution / heat map). Bar and scatter redraw via the fold-change
        # scope registry, so also emit ``plot_options_changed`` — otherwise a
        # ThreshFracOn edit leaves the Bar Plots tab stale.
        redraw_app(ctx)
        ctx.bus.plot_options_changed.emit(ctx.state.plot)
        # Mirror the new value onto Plotting's band quick-edit so it reflects
        # the set threshold (e.g. after auto-threshold or a Cell Gating edit)
        # instead of showing its 50.0 default. Now ctx-native (D-thresh); it
        # no-ops per-stepper for any quick-edit not yet built.
        refresh_thresh_frac_quick_edit(ctx)
    except ValueError:
        swallowed("cell gating: non-numeric ThreshFracOn edit ignored")


def _on_count_cutoff_change(ctx, bank: CutoffBank) -> None:
    """A count bank's edit committed — same fan-out as its intensity sibling.

    Only the count metrics read these cutoffs, but which metric a plot is drawing is not knowable from here, so the
    redraw is unconditional exactly as it is for ThreshFracOn.
    """
    try:
        for edit in getattr(ctx.runtime.cell_gating, bank.edits_attr).values():
            float(edit.text())
        _cell_gating_sync_gate_state(ctx)
        _cell_gating_persist_params(ctx)
        invalidate_threshold_results(ctx)  # see the ThreshFracOn handler above
        redraw_app(ctx)
        ctx.bus.plot_options_changed.emit(ctx.state.plot)
        refresh_thresh_frac_quick_edit(ctx)
    except ValueError:
        swallowed(f"cell gating: non-numeric {bank.label} edit ignored")


def cell_gating_on_threshold_count_on_change(ctx) -> None:
    """ThreshCountOn edit committed (see :func:`_on_count_cutoff_change`)."""
    _on_count_cutoff_change(ctx, COUNT_BANK)


def cell_gating_on_threshold_spots3d_on_change(ctx) -> None:
    """ThreshSpots3DOn edit committed: the 3-D spot count's own cutoff (see :func:`_on_count_cutoff_change`)."""
    _on_count_cutoff_change(ctx, SPOTS3D_BANK)


#: Each threshold column: its edits on the runtime, its values on the slice. The ON-cutoff columns are the banks
#: (:data:`review.domain.gating_state.CUTOFF_BANKS`); the intensity floor is the one column that is no cutoff.
_THRESHOLD_COLUMNS = {"fluor": ("fluor_gate_edits", "fluor_gates"),
                      **{bank.kind: (bank.edits_attr, bank.values_attr) for bank in CUTOFF_BANKS}}


def _threshold_edits_changed(ctx, kind: str) -> bool:
    """Whether any box in *kind*'s column now says something the slice does not.

    False too when a box is unparseable: each column's handler refuses to act on
    text that is not a number, so there is nothing to apply.
    """
    edits_attr, values_attr = _THRESHOLD_COLUMNS[kind]
    edits = getattr(ctx.runtime.cell_gating, edits_attr, None) or {}
    values = getattr(ctx.state.cell_gating, values_attr)
    changed = False
    for channel, edit in edits.items():
        try:
            typed = float(edit.text())
        except ValueError:
            return False
        stored = values.get(channel)
        if stored is None or float(stored) != typed:
            changed = True
    return changed


def _on_threshold_edit_finished(ctx, kind: str) -> None:
    """A threshold box lost focus or took Enter: apply it, behind the popup.

    ``editingFinished`` fires on every focus change, edited or not, and each
    application now opens a progress popup — so a box left as it was applies
    nothing, as the QC bounds beside it already do. The check lives here, on the
    widget's route, and not in the handlers: persistence re-fires those after
    writing restored values into the slice *and* the boxes, where the two agree
    and the application must still run.

    An intensity floor re-runs the gating pass, which reports per well
    (:func:`cell_gating_on_gating_change` → :func:`cell_gating_regate_with_progress`).
    An ON cutoff rewrites no frame — it changes which counted cells are ON, not
    which cells count — so nothing of it can go to another thread; the popup
    stands over the GUI-thread redraw it causes, so every edit on the panel
    reads the same way, and two waiting cutoff edits collapse to one.
    """
    newly_set = kind == "frac" and _note_cutoffs_set(ctx)
    if not (_threshold_edits_changed(ctx, kind) or newly_set):
        return
    if kind == "fluor":
        cell_gating_on_gating_change(ctx)
        return
    from review.core import progress_jobs

    service = cutoff_bank(kind).changed_service
    progress_jobs.run_in_background(
        ctx, title="Applying the ON cutoff",
        text="Redrawing the plots with the new cutoff…",
        work=lambda _report: None, on_done=lambda _result: ctx.features.call(service, ctx),
        key=f"cell_gating.cutoff.{kind}",
    )


def _note_cutoffs_set(ctx) -> bool:
    """Record every ON cutoff box that a person typed in, or pressed Enter in, as holding their own cutoff. ``True`` when one
    was not theirs before.

    A box that was only passed through is not counted, nor one the app wrote: ``isModified`` is false until a key is
    pressed in it, ``setText`` clears it, and Enter sets it (:func:`_build_threshold_grid`). So a person who wants the very
    number the channel starts at confirms it with Enter, and the file then has it (``build_gating_block``).
    """
    edits, own = ctx.runtime.cell_gating.thresh_frac_edits or {}, ctx.state.cell_gating.own_cutoffs
    try:
        for edit in edits.values():
            float(edit.text())
    except ValueError:
        return False            # nothing is applied while a box holds no number
    before = set(own)
    own |= {channel for channel, edit in edits.items() if edit.isModified()}
    return own != before


def cell_gating_start_gating_worker(ctx, *, before_start=None) -> GatingWorker:
    """Start a gating pass on its ``QThread``; return the worker.

    *before_start(worker)*, when given, is called once the worker is wired and
    before its thread starts — the only safe moment to connect to it, because a
    pass over a handful of held wells can emit everything it ever will before a
    connection made after ``start()`` exists.

    The pass's progress goes to the status-bar bar. This is the route for a pass
    nobody on the Cell Gating panel asked for — the one a load starts, the one a
    gate drawn on the Scatter Plot tab starts; an edit on the panel goes through
    :func:`cell_gating_regate_with_progress`, which runs this behind a popup.
    """
    # If a previous worker is still running, cancel it before starting
    # a new pass so threshold edits don't pile up.
    prev = ctx.runtime.cell_gating.worker
    if prev is not None and prev.isRunning():
        prev.cancel()
        # Bounded, and on the GUI thread. ``cancel()`` is what makes the restart
        # safe — a cancelled worker disowns whatever it computed — so the wait is
        # only a courtesy to let the thread unwind at its next checkpoint. An
        # unbounded ``wait()`` here froze the window for as long as the previous
        # pass took to finish reading a well, which on a network mount is not a
        # bounded amount of time.
        prev.wait(50)

    worker = GatingWorker(ctx)
    worker.nanowell_values = nanowell_values_for(ctx)
    # The worker is kept on the context, so its connections name the context weakly (``core.weak_slot``).
    worker.progress.connect(weak_ctx_slot(ctx, _cell_gating_on_progress))
    worker.finished_ok.connect(weak_ctx_slot(ctx, _cell_gating_on_finished))
    worker.failed.connect(weak_ctx_slot(ctx, _cell_gating_on_failed))
    ctx.runtime.cell_gating.worker = worker
    bar = ctx.widgets.get_or_none("_progress_bar")
    if bar is not None:
        bar.setRange(0, max(1, len(ctx.state.dataset.well_paths)))
        bar.setValue(0)
        bar.show()
    # Mark the counts in-flight. A cancelled pass emits no terminal signal, but
    # every cancel above is immediately followed by this restart, so the marker
    # is always re-armed and never strands the label on a stale number.
    cell_gating_refresh_included_count(ctx, pending=True)
    if before_start is not None:
        before_start(worker)
    # Every pass registers the "outside pass is writing" blocker before its
    # thread starts, not only once the panel has been built: it is how the
    # panel's jobs wait for this pass, and how ``progress_jobs.frames_busy``
    # tells the Image Table's hover lookup not to copy a frame mid-rewrite.
    if getattr(getattr(ctx, "runtime", None), "jobs", None) is not None:
        _hold_jobs_for_outside_passes(ctx)
    worker.start()
    return worker


def _outside_pass_writing(ctx) -> bool:
    """A gating pass the runner did not start is still writing the frames."""
    runner = ctx.runtime.jobs.runner
    current = runner.current if runner is not None else None
    if current is not None and current.job.key == "cell_gating.pass":
        return False   # the runner's own pass
    return _gating_pass_writing(ctx)


def _hold_jobs_for_outside_passes(ctx) -> None:
    """Make the panel's jobs wait for a load's or the Scatter tab's gating pass.

    Those passes run on their own ``QThread`` outside the runner, and a panel job
    started beside one would put a second thread on the same frames.
    """
    from review.core import progress_jobs
    rt = ctx.runtime.cell_gating
    if rt.jobs_blocker is None:
        rt.jobs_blocker = lambda: _outside_pass_writing(ctx)
    progress_jobs.add_blocker(ctx, rt.jobs_blocker)


def cell_gating_regate_with_progress(ctx) -> None:
    """Re-run the gating pass for an edit on the panel, behind a progress popup.

    The pass is :class:`GatingWorker`, unchanged — it already runs off the GUI
    thread and reports per well — and its end is unchanged too:
    ``_cell_gating_on_finished`` (queued before the thread's own ``finished``)
    redraws and repaints the counts while the popup is still up, and the
    thread's ``finished`` then closes it. ``finished`` rather than
    ``finished_ok`` because it is the one signal every end of the thread emits —
    a clean pass, a failed one, and a pass cancelled by a restart from outside
    the panel — so the popup cannot outlive its pass.

    Not cancellable: a pass stopped part-way leaves some wells gated by the new
    settings and the rest by the old, under controls that show the new. Queued
    behind any job already running (``review.core.progress_jobs``), so it never
    rewrites the frames at the same time as a QC re-projection, and two passes
    waiting collapse to one: each reads the settings in force when it starts.
    """
    from review.core import progress_jobs

    _hold_jobs_for_outside_passes(ctx)

    def _start(handle) -> None:
        def _hook_up(worker) -> None:
            worker.progress.connect(handle.progress)
            worker.finished.connect(handle.finish)

        cell_gating_start_gating_worker(ctx, before_start=_hook_up)

    progress_jobs.submit(
        ctx, title="Applying cell gating",
        text="Re-gating every loaded well with the new settings…",
        start=_start, key="cell_gating.pass",
    )


class _AutoThresholdWorker(QThread):
    """Run :func:`review.auto_threshold.compute_auto_thresholds` on a
    background thread so the GUI stays responsive while images load.

    Emits one ``progress(str)`` per logged status line plus a final
    ``done(dict)`` with the computed ``{channel: threshold}`` map (empty
    if nothing was sampled). On failure, ``failed(str)`` carries the
    exception message; ``done`` is still emitted with ``{}`` so callers
    can re-enable the trigger button.
    """

    progress = Signal(str)
    done = Signal(object)        # Dict[str, float]
    failed = Signal(str)

    def __init__(self, ctx, out_dir, channels, *, well_labels=None,
                 in_dir=None, parent=None) -> None:
        super().__init__(parent)
        self._ctx = ctx
        self._out_dir = out_dir
        self._channels = list(channels)
        self._well_labels = list(well_labels) if well_labels else []
        self._in_dir = in_dir
        self._cancelled = False

    def cancel(self) -> None:
        """Ask the pass to stop and disown whatever it produces.

        ``compute_auto_thresholds`` is one long call, so this cannot interrupt
        it mid-well; what it can do is stop the *result* being applied. Without
        it, restarting the pass only waited 50 ms for the previous worker and
        then started another, so two live threads could both reach ``done`` and
        the later-finishing one — not the later-started one — decided the
        thresholds. At teardown it kept a thread alive writing into a pane that
        was going away.
        """
        self._cancelled = True

    @property
    def cancelled(self) -> bool:
        return self._cancelled

    def run(self) -> None:  # QThread override
        # Stream traceback into the log drawer too — the previous "fail
        # silently with just an exception message" behaviour made it
        # impossible to tell *why* the button hung up.
        import logging as _logging
        import traceback as _tb
        _log = _logging.getLogger("review.data.auto_threshold")
        try:
            from review.data.auto_threshold import compute_auto_thresholds
            from review.data.mask_source import edit_frame_mask
            from review.data.dataset_dims import source_planes
            ctx = self._ctx
            result = compute_auto_thresholds(
                self._out_dir,
                fluor_channels=self._channels,
                progress=lambda msg: self.progress.emit(str(msg)),
                well_labels=self._well_labels or None,
                in_dir=self._in_dir,
                # An explicit predicate, not an exception raised from the
                # progress callback: ``_emit`` wraps that callback in
                # ``except Exception``, so a cancel signalled that way is
                # swallowed and the scan runs to completion regardless.
                should_cancel=lambda: self._cancelled,
                # The cells sampled are the edited ones (tracker row M6). Reads files and the
                # dataset's plain fields only, never a widget, so it is safe on this thread.
                mask_edit=lambda well, fov, tp, labels: edit_frame_mask(ctx, well, fov, tp, labels),
                # The planes the dataset's files hold, which name the pages of an input frame with no record of its own.
                kept=source_planes(ctx)[0],
            )

        except Exception as exc:
            _log.error(
                "Auto-threshold worker failed: %s\n%s",
                exc, _tb.format_exc(),
            )
            # A cancelled worker owns none of this. The restart path starts a
            # second pass immediately, and ``_on_failed`` / ``_on_done`` re-enable
            # the button, reset its label and post "no thresholds were updated" —
            # so a cancelled worker that then raises would report the *new* pass
            # as finished and failed while it is still running. The cancel check
            # therefore has to cover the failure path, not just the success one.
            if not self._cancelled:
                self.failed.emit(str(exc))
                self.done.emit({})
            return
        if self._cancelled:
            return
        self.done.emit(result or {})


def set_auto_threshold_busy(ctx, busy: bool) -> None:
    """Say whether an Auto-threshold pass is running: the page's button reads "Auto-thresholding…" and is greyed while
    it is (a spec over ``CellGatingStore.auto_busy``). A no-op while the page is unbuilt."""
    binder = ctx.widgets.get_or_none("_cell_gating_binder")
    if binder is None or binder.store.auto_busy == bool(busy):
        return
    binder.store.auto_busy = bool(busy)
    binder.refresh()


def cell_gating_auto_threshold(ctx) -> None:
    """Kick off the Auto-threshold pass for every loaded fluorescence channel.

    Mirrors what the ``process_microscopy`` pipeline runs as its final
    step: per-cell mean + matched random background pixel pooled across
    every well's first/middle/last timepoint, then Otsu. The result lands
    in ``ctx.runtime.cell_gating.thresh_frac_edits`` (the **ThreshFracOn** column,
    i.e. the fraction-on cut used by downstream plots) and is persisted
    to ``pipeline_info.json::cell_gating.thresh_frac_on`` so the next load
    picks the new defaults up. The per-cell ``FluorGating`` inclusion
    thresholds are never touched by this pass.

    Status streams to the log drawer via the standard logging API (the
    ``logging.Handler`` installed by ``allwell._attach_log_ring_buffer``
    captures every record).
    """
    if not ctx.runtime.cell_gating.fluor_gate_edits is not None:
        return
    out_dir = ctx.state.dataset.data_dir
    if not out_dir:
        try:
            ctx.notify.set_status(
                "Auto-threshold: load a dataset first."
            )
        except Exception:
            swallowed()  # was: pass (silent except)
        return
    channels = [str(ch).strip().lower() for ch in (ctx.state.channel.fluor_channels or []) if str(ch).strip()]
    if not channels:
        try:
            ctx.notify.set_status(
                "Auto-threshold: no fluorescence channels detected in the loaded dataset."
            )
        except Exception:
            swallowed()  # was: pass (silent except)
        return
    # Stop any previous worker still running.
    prev = ctx.runtime.cell_gating.auto_worker
    if prev is not None and prev.isRunning():
        try:
            # Cancel, then wait only briefly. The cancel is what makes the
            # restart safe: the old pass stops at its next well boundary and,
            # whatever it computed, ``run`` refuses to emit ``done`` once
            # cancelled — so the later-*started* pass decides the thresholds
            # rather than the later-*finishing* one. Blocking the GUI thread
            # for the full stop instead would freeze the window for as long as
            # the current well takes to read.
            prev.cancel()
            prev.wait(50)
        except Exception:
            swallowed()  # was: pass (silent except)
    set_auto_threshold_busy(ctx, True)

    def _on_progress(ctx, msg: str) -> None:
        try:
            ctx.notify.set_status(msg)
        except Exception:
            swallowed()  # was: pass (silent except)

    def _on_done(ctx, result) -> None:
        set_auto_threshold_busy(ctx, False)
        if not isinstance(result, dict) or not result:
            try:
                ctx.notify.set_status(
                    "Auto-threshold finished — no thresholds were updated."
                )
            except Exception:
                swallowed()  # was: pass (silent except)
            return
        edits = ctx.runtime.cell_gating.thresh_frac_edits or {}
        written: list[str] = []
        for ch, thr in result.items():
            edit = edits.get(ch)
            if edit is None:
                continue
            try:
                edit.setText(f"{float(thr):.2f}")
                ctx.state.cell_gating.own_cutoffs.add(ch)
                written.append(f"{ch.upper()}={float(thr):.2f}")
            except Exception:
                swallowed()  # silent except
                continue
        # Persist + re-render the CDF + kick the gating worker exactly as
        # the user typing a new ThreshFracOn would.
        try:
            cell_gating_on_threshold_frac_on_change(ctx)
        except Exception:
            swallowed()  # was: pass (silent except)
        try:
            ctx.notify.set_status(
                "Auto-threshold updated " + ", ".join(written) if written
                else "Auto-threshold finished — no ThreshFracOn edits were touched."
            )
        except Exception:
            swallowed()  # was: pass (silent except)

    def _on_failed(ctx, msg: str) -> None:
        import logging as _logging
        _logging.getLogger("review.data.auto_threshold").error(
            "Auto-threshold failed: %s", msg,
        )
        try:
            ctx.notify.set_status(f"Auto-threshold failed: {msg}")
        except Exception:
            swallowed()  # was: pass (silent except)

    well_labels = list(ctx.state.dataset.well_paths or {})
    in_dir = ctx.state.dataset.in_dir
    import logging as _logging
    _logging.getLogger("review.data.auto_threshold").info(
        "Auto-threshold: starting — data_dir=%s in_dir=%s wells=%d channels=%s",
        out_dir, in_dir, len(well_labels), ",".join(channels),
    )

    # Behind a progress popup (``review.core.progress_jobs``), queued after any
    # panel job still rewriting the frames. Cancellable, because a cancelled
    # pass disowns its thresholds (``_AutoThresholdWorker.cancel``) and so
    # changes nothing; the worker's ``finished`` closes the popup on every end,
    # and a cancelled one puts the button back, since ``_on_done`` never runs.
    from review.core import progress_jobs

    def _on_finish(handle) -> None:
        # ``_on_done`` puts the button back on every end that reaches it; a
        # cancelled pass, or one whose thread never started, does not.
        set_auto_threshold_busy(ctx, False)
        if handle.cancelled:
            with swallow("auto-threshold cancelled status"):
                ctx.notify.set_status(
                    "Auto-threshold cancelled — no thresholds were changed.")

    _hold_jobs_for_outside_passes(ctx)

    def _start(handle) -> None:
        handle.on_finish = lambda: _on_finish(handle)
        worker = _AutoThresholdWorker(
            ctx, out_dir, channels,
            well_labels=well_labels, in_dir=in_dir,
        )
        # The worker is kept on the context, so what it signals names the context weakly (``core.weak_slot``).
        worker.progress.connect(weak_ctx_slot(ctx, _on_progress))
        worker.progress.connect(handle.stage)
        worker.done.connect(weak_ctx_slot(ctx, _on_done))
        worker.failed.connect(weak_ctx_slot(ctx, _on_failed))
        worker.finished.connect(handle.finish)
        handle.on_cancel = worker.cancel
        ctx.runtime.cell_gating.auto_worker = worker
        worker.start()

    progress_jobs.submit(
        ctx, title="Auto-threshold",
        text=f"Sampling cells and background in {len(well_labels)} well(s)…",
        start=_start, cancellable=True, key="cell_gating.auto",
    )


def _cell_gating_opt_fc_settings(ctx) -> dict:
    """Read the optimizer's fold-change combos — on the GUI thread, once.

    Split from :func:`_cell_gating_opt_fc_inputs` so the part that reads wells
    can run on the optimizer's thread without touching a widget.
    """
    state = _opt_state(ctx)
    return {
        "ctrl_label": str(state.read("opt.fc_control") or "").strip() if state is not None else "",
        "baseline": state.read("opt.fc_baseline") if state is not None else None,
        "op_ctrl": (state.read("opt.op_ctrl") if state is not None else "ratio") or "ratio",
        "op_t0": (state.read("opt.op_t0") if state is not None else "ratio") or "ratio",
        "order": (state.read("opt.order") if state is not None else "ctrl_first") or "ctrl_first",
    }


def _opt_state(ctx):
    """The optimizer window's state (``optimizer_view``): what its pickers hold and the options they list."""
    return ctx.widgets.get_or_none("_cell_gating_opt_state")


def _opt_apply(ctx) -> None:
    """Show the optimizer window's state on its widgets, and the Optimize button's reason."""
    binder = ctx.widgets.get_or_none("_cell_gating_opt_binder")
    if binder is not None:
        binder.refresh()


def _cell_gating_opt_fc_inputs(ctx, settings, *, channel_key, well_a, well_b, timepoint, ratios):
    """Resolve the optimizer's fold-change config into optimizer kwargs + a note.

    *settings* is :func:`_cell_gating_opt_fc_settings` — the optimizer-local FC
    combos (independent of the plot tabs), read on the GUI thread. This resolves
    the chosen control label into a pooled control population at the scan
    timepoint, and each well's baseline-timepoint population; it reads wells and
    no widget, so it runs on the optimizer's thread. Returns ``(kwargs, note)``
    where *kwargs* feeds ``_optimize_thresh_frac_on_between_wells`` /
    ``_scan_fc_fractions`` (empty ⇒ raw fraction-on) and *note* is a status
    suffix describing the active normalisation.
    """
    from review.domain.fold_change import resolve_control_wells

    ctrl_label = settings["ctrl_label"]
    baseline_data = settings["baseline"]
    kwargs: dict = {
        "op_ctrl": settings["op_ctrl"],
        "op_t0": settings["op_t0"],
        "order": settings["order"],
    }
    notes: list = []

    # vs control — pool the resolved control wells' valid values at this scan tp.
    if ctrl_label and ctrl_label != "—":
        ctrl_wells = resolve_control_wells(ctx, ctrl_label)
        chunks = [
            _valid_values_for_channel(get_rows(ctx, w), channel_key, ratios, timepoint)
            for w in ctrl_wells if w in (ctx.state.dataset.well_paths or {})
        ]
        chunks = [c for c in chunks if c.size]
        if chunks:
            kwargs["ctrl_values"] = np.concatenate(chunks)
            notes.append(f"vs {ctrl_label}")

    # vs baseline timepoint — each well's own population at the baseline tp.
    if baseline_data is not None:
        def _base_vals(well):
            df = get_rows(ctx, well)
            tp = _earliest_timepoint(df) if baseline_data == _OPT_FC_T0_TOKEN else baseline_data
            if tp is None:
                return np.array([], dtype=float)
            return _valid_values_for_channel(df, channel_key, ratios, tp)
        kwargs["base_values_a"] = _base_vals(well_a)
        kwargs["base_values_b"] = _base_vals(well_b)
        notes.append("vs t0" if baseline_data == _OPT_FC_T0_TOKEN
                     else f"vs {_timepoint_label(baseline_data)}")

    note = f" (fold change {', '.join(notes)})" if notes else ""
    return kwargs, note


def cell_gating_optimize_thresh_frac_on(ctx) -> None:
    """Scan a threshold range and apply the best two-well ThreshFracOn cut."""
    label = ctx.runtime.cell_gating.opt_result_label

    def _status(msg: str) -> None:
        if label is not None:
            label.setText(msg)
        try:
            ctx.notify.set_status(msg)
        except Exception:
            swallowed()

    try:
        state = _opt_state(ctx)
        channel_key = str(state.read("opt.channel") or "").strip()
        well_a = str(state.read("opt.well_a") or "").strip()
        well_b = str(state.read("opt.well_b") or "").strip()
        if not channel_key:
            _status("Optimize ThreshFracOn: choose a channel first.")
            return
        if not well_a or not well_b:
            _status("Optimize ThreshFracOn: choose two wells first.")
            return
        if well_a == well_b:
            _status("Optimize ThreshFracOn: choose two different wells.")
            return
        lo = float(state.read("opt.min"))
        hi = float(state.read("opt.max"))
        steps = int(float(state.read("opt.steps")))
        weight = float(state.read("opt.weight"))
        timepoint = state.read("opt.timepoint")
    except ValueError:
        _status("Optimize ThreshFracOn: “Min”, “Max”, “Max points” and “Spec. weight” "
                "must be numeric.")
        return
    except Exception as exc:
        _status(f"Optimize ThreshFracOn: controls are not ready ({exc}).")
        return
    # Max points is a CEILING on the candidate grid, which the data itself sets
    # (one cut between each pair of neighbouring cell values). A tiny ceiling
    # subsamples that grid down to a handful of cuts and the best of those is
    # then whichever happened to be sampled, which is a useless answer — so the
    # floor stays, with a message that states what the field now means.
    if steps < 10:
        _status(
            "Optimize ThreshFracOn: “Max points” must be at least 10 — it caps "
            "how many of the thresholds the data offers get scanned, and a cap "
            "that small leaves nothing to choose between."
        )
        return
    if not (weight > 0):
        _status(
            "Optimize ThreshFracOn: “Spec. weight” must be greater than 0 — it "
            "is what a cell counted ON in “Well B” costs relative to a cell "
            "missed in “Well A”. Use 1 to weigh the two alike."
        )
        return

    ratios = getattr(ctx.state.channel, "ratio_index", None) or {}
    try:
        fc_settings = _cell_gating_opt_fc_settings(ctx)
    except Exception as exc:
        _status(f"Optimize ThreshFracOn: fold-change inputs not ready ({exc}).")
        return

    # Reading the two wells (and any control wells) and scanning the candidate
    # cuts is the slow part, and it touches no widget, so it runs on a thread
    # behind a progress popup (``review.core.progress_jobs``). Cancellable: the
    # threshold is applied only once the scan has returned, so a cancelled scan
    # changes nothing. The scan itself is one call and cannot be interrupted; a
    # cancel disowns its answer and the popup says it is stopping until it
    # returns.
    def _work(report) -> tuple | None:
        report.stage(f"Reading {well_a} and {well_b}…")
        try:
            fc_kwargs, fc_note = _cell_gating_opt_fc_inputs(
                ctx, fc_settings, channel_key=channel_key, well_a=well_a,
                well_b=well_b, timepoint=timepoint, ratios=ratios,
            )
        except Exception as exc:
            return ("refused", f"Optimize ThreshFracOn: fold-change inputs not ready ({exc}).")
        rows_a = get_rows(ctx, well_a)
        rows_b = get_rows(ctx, well_b)
        if report.cancelled:
            return None
        report.stage(f"Scanning {channel_key} thresholds between {well_a} and {well_b}…")
        try:
            result = _optimize_thresh_frac_on_between_wells(
                rows_a,
                rows_b,
                channel_key=channel_key,
                min_threshold=lo,
                max_threshold=hi,
                steps=steps,
                ratios=ratios,
                timepoint=timepoint,
                weight=weight,
                **fc_kwargs,
            )
        except ValueError as exc:
            # The scan's own refusals already say what is wrong with the data;
            # the range is added here because it is the part the user can change
            # from this window, and the scan does not know it came from two
            # fields.
            return ("refused", f"Optimize ThreshFracOn ({channel_key}, {well_a} vs {well_b} "
                               f"across [{lo:g}, {hi:g}]): {exc}")
        return ("found", (result, fc_kwargs, fc_note))

    def _done(outcome) -> None:
        if outcome is None:
            return
        kind, payload = outcome
        if kind == "refused":
            _status(payload)
            return
        result, fc_kwargs, fc_note = payload
        _apply_optimized_threshold(
            ctx, _status, channel_key=channel_key, well_a=well_a, well_b=well_b,
            timepoint=timepoint, lo=lo, hi=hi, steps=steps, result=result,
            fc_kwargs=fc_kwargs, fc_note=fc_note,
        )

    def _failed(message: str) -> None:
        _status(f"Optimize ThreshFracOn failed: {message}")

    from review.core import progress_jobs
    progress_jobs.run_in_background(
        ctx, title="Optimize ThreshFracOn",
        text=f"Reading {well_a} and {well_b}…",
        work=_work, on_done=_done, on_failed=_failed, cancellable=True,
        key="cell_gating.optimize",
    )


def _apply_optimized_threshold(ctx, _status, *, channel_key, well_a, well_b,
                               timepoint, lo, hi, steps, result, fc_kwargs,
                               fc_note) -> None:
    """Write the optimizer's answer into its ThreshFracOn box, apply it, and show
    the validation curve — the GUI-thread end of the optimizer's job."""
    tp_note = ("" if timepoint is None else f" at {_timepoint_label(timepoint)}") + fc_note
    edit = (ctx.runtime.cell_gating.thresh_frac_edits or {}).get(channel_key)
    if edit is None:
        _status(f"Optimize ThreshFracOn: no ThreshFracOn field for {channel_key}.")
        return
    edit.setText(f"{result.threshold:.6g}")
    ctx.state.cell_gating.own_cutoffs.add(channel_key)
    cell_gating_on_threshold_frac_on_change(ctx)
    _status(f"Optimized {channel_key}{tp_note}: "
            f"{_format_opt_result(result, well_a, well_b)}")
    # Validation popup: show fraction-on(A), fraction-on(B), and |Δ| as
    # functions of the scanned threshold, with the chosen threshold marked.
    # Lets the user eyeball whether argmax landed where they'd expect, vs.
    # what the full diff curve actually looks like.
    try:
        _cell_gating_show_opt_curve_popup(
            ctx,
            channel_key=channel_key,
            well_a=well_a,
            well_b=well_b,
            timepoint=timepoint,
            lo=lo,
            hi=hi,
            steps=steps,
            result=result,
            fc_kwargs=fc_kwargs,
        )
    except Exception:
        # Swallowed because the threshold has already been applied and a failed
        # validation graph must not undo that. It is logged under a name a test
        # can read, because a popup that never draws looks exactly like a popup
        # nobody opened: every line the supported-objective re-derivation added
        # to ``opt_curve_view`` sits behind this handler.
        swallowed("cell gating: optimizer curve popup failed")


# ── internal helpers ──────────────────────────────────────────────────────


def _cell_gating_build_channel_controls(ctx) -> None:
    """Rebuild both per-channel threshold tables — one per decision.

    The inclusion floor and the fraction-on cutoff are per-channel numbers of
    the same shape, which is a poor reason to put them in one table: one decides
    whether a cell is in the dataset at all, the other only how the cells that
    are in it get counted. A single table needs a heading that names neither,
    and the tab already had that failure in its original form (both columns
    under the ThreshFracOn header). Each column therefore lives under the
    section that owns the decision it feeds.

    Two symptoms make the split concrete rather than tidy-minded. The columns
    grey out independently — ``_cell_gating_apply_scatter_gate_mode`` disables
    whichever layer a scatter gate has replaced — so a shared table spends much
    of its life half-dead under a neutral heading. And the two are rarely edited
    together: the inclusion floors usually stay at their defaults while the ON
    cutoffs are auto-thresholded and optimised.
    """
    rt = ctx.runtime.cell_gating
    # ``getattr`` rather than attribute access: either host is absent until the
    # tab has been built, and a caller may drive this with only one of them.
    _build_threshold_grid(ctx, getattr(rt, "inner", None), kind="include")
    _build_threshold_grid(ctx, getattr(rt, "thresh_inner", None), kind="on")


def _build_threshold_grid(ctx, host, *, kind: str) -> None:
    """Fill *host* with a ``Channel | <bound>`` table for one decision.

    ``kind`` is ``"include"`` (the FluorGating inclusion floor) or ``"on"`` (the
    ThreshFracOn fraction-on cutoff). The edit widgets are created once and
    cached per channel, so a rebuild re-parents the existing fields rather than
    dropping the user's unsaved keystrokes.
    """
    if host is None:
        return
    inner_layout = host.layout()
    while inner_layout.count():
        item = inner_layout.takeAt(0)
        w = item.widget()
        if w is not None:
            w.setParent(None)
            if w not in _threshold_edit_widgets(ctx):
                w.deleteLater()

    channels = list(ctx.state.channel.fluor_channels)
    # Ratios show up as virtual channels in the plot dropdowns; surface
    # them here too so the user can give each ratio a FluorGating /
    # ThreshFracOn entry. They're keyed by ``ratio.key()`` (e.g.
    # ``ratio:gfp_over_mcherry``) in the edits dicts, distinct from the
    # plain fluor channel keys.
    ratios = list(ctx.state.channel.ratio_metrics or [])
    row_specs: list[tuple[str, str]] = [(ch, ch.upper() + " channel") for ch in channels]
    for r in ratios:
        try:
            label = ratio_label_for(ctx, r)
        except Exception:
            label = r.name
        row_specs.append((r.key(), f"{label} (ratio):"))

    _drop_edits_without_a_row(ctx, kind, {channel for channel, _ in row_specs})

    if not row_specs:
        lbl = QLabel("No channels loaded", host)
        lbl.setProperty("textRole", "help")
        inner_layout.addWidget(lbl)
        return

    include = kind == "include"
    volume = dataset_is_volume(ctx)
    headers = gate_table_headers(kind, volume=volume)

    table = ThresholdTable(host)
    table.setColumnStretch(len(headers) + 1, 1)

    # The column header names its layer and the measurement it is made against —
    # per-cell MFI, whatever Property the plotting tabs are showing. That caveat
    # used to be a three-line paragraph at the top of the tab, far from either
    # field it qualifies.
    head = QLabel("Channel", table)
    head.setProperty("textRole", "help")
    table.addWidget(head, 0, 0)
    for col, (text, tip) in enumerate(headers, start=1):
        head = QLabel(text, table)
        head.setProperty("textRole", "help")
        head.setToolTip(tip)
        # Wrapped, so a column header gives way to the page's width instead of
        # fixing the table (and so the tab) wider than a narrow viewport.
        head.setWordWrap(True)
        table.addWidget(head, 0, col)

    seg_tok = seg_channel_token_of(ctx)
    for r, (channel, row_label) in enumerate(row_specs, start=1):
        # One line where the page has room, wrapping at its words where it has
        # not (the old fixed 160 px column held the table wider than a phone).
        ch_lbl = SqueezeWrapLabel(row_label, table)
        table.addWidget(ch_lbl, r, 0)

        # R6: the typed slice is the source of truth — seed the slice with the
        # historical defaults for new rows, and seed the edit's text FROM the
        # slice (so values persisted/loaded before this row was built appear).
        gate_state = ctx.state.cell_gating
        if include:
            edits = ctx.runtime.cell_gating.fluor_gate_edits
            if channel not in edits:
                edit = QLineEdit(str(gate_state.fluor_gates.setdefault(channel, 0.0)), table)
                metrics.hold_chars_width(edit, _GATE_EDIT_CHARS)
                edit.editingFinished.connect(
                    lambda _c=ctx: _on_threshold_edit_finished(_c, "fluor"))
                edits[channel] = edit
        else:
            edits = ctx.runtime.cell_gating.thresh_frac_edits
            if channel not in edits:
                # Seed the slice with this channel's default — 50.0 for a
                # readout channel, 0.0 for the nuclear/segmentation one, which
                # has no meaningful ON/OFF brightness cut.
                seeded = gate_state.thresh_frac_on.setdefault(
                    channel, default_thresh_frac_on(channel, seg_tok))
                edit = QLineEdit(str(seeded), table)
                metrics.hold_chars_width(edit, _THRESH_EDIT_CHARS)
                # Enter confirms the number that is there. Qt says it before ``editingFinished``.
                edit.returnPressed.connect(partial(edit.setModified, True))
                edit.editingFinished.connect(
                    lambda _c=ctx: _on_threshold_edit_finished(_c, "frac"))
                edits[channel] = edit
        edits[channel].setParent(table)
        table.addWidget(edits[channel], r, 1)

        if not include:
            # The count metrics are cut against their own tally, not a
            # brightness, so each carries a separate cutoff — and only the
            # channels that actually have its column get the field. The others
            # show an em-dash: "this channel has no such metric" is a different
            # fact from "a cutoff I have not set", and an empty cell in a column
            # of editable cells reads as the second. The 3-D spot count's column
            # exists in a whole-volume dataset only.
            # The grid column of each is its place among the headers (``gate_table_headers`` walks the same banks), so a
            # further bank gets its column by being a row.
            for column, bank in enumerate(gate_table_banks(kind, volume=volume), start=2):
                _add_count_cutoff_cell(ctx, table, r, column, channel, bank, gate_state)

    inner_layout.addWidget(table)


#: The words of one count bank's cell: the edit's tooltip, and what the em-dash says.
_COUNT_CELL_TEXT = {
    "count": ("A cell is ON when its spot count is above this. -1 counts every cell, including the ones carrying no spots.",
             "This channel has no smFISH count column, so there is no count cutoff to set."),
    "spots3d": ("A cell is ON when its 3-D spot count (connected spots, each counted once) is above this. -1 counts every "
                "cell, including the ones carrying no spots.",
                "This channel has no 3-D spot count column, so there is no 3-D spot cutoff to set. Apply global threshold on "
                "the smFISH page writes it."),
}


def _add_count_cutoff_cell(ctx, table, row: int, column: int, channel: str, bank: CutoffBank, gate_state) -> None:
    """One count bank's cutoff box of a Cell Gating row: an edit for a channel whose CSVs carry the bank's column
    (``<channel>_smfish_count`` or ``<channel>_smfish_spots3d``), an em-dash for any other."""
    tip, absent_tip = _COUNT_CELL_TEXT[bank.kind]
    if bank_counts_voxels(bank, dataset_is_volume(ctx)):
        # In a whole-volume dataset ThreshCountOn cuts a cell's voxels, which the Plotting band's quick-edit says in this
        # tooltip; a box naming "spot count" beside it would call one cutoff by two names.
        tip = count_cutoff_tip(bank, True)
    edits = getattr(ctx.runtime.cell_gating, bank.edits_attr)
    if channel_supports_metric(bank.metric_key, channel, ctx.state.channel):
        if channel not in edits:
            seeded = getattr(gate_state, bank.values_attr).setdefault(channel, bank.default(channel, ""))
            edit = QLineEdit(str(seeded), table)
            metrics.hold_chars_width(edit, _THRESH_EDIT_CHARS)
            edit.editingFinished.connect(lambda _c=ctx, _k=bank.kind: _on_threshold_edit_finished(_c, _k))
            edits[channel] = edit
        # Every build, not only the first: a cached edit meets a different dataset (2-D, then whole-volume) with its old words.
        edits[channel].setToolTip(tip)
        edits[channel].setParent(table)
        table.addWidget(edits[channel], row, column)
        return
    absent = QLabel(table)
    absent.setProperty("textRole", "help")
    show_not_applicable(absent)
    absent.setToolTip(absent_tip)
    table.addWidget(absent, row, column)


def _drop_edits_without_a_row(ctx, kind: str, row_keys: set) -> None:
    """Forget every cached edit of *kind*'s table that the new table has no row for.

    The cached edits are children of the table being replaced, and that table is
    deleted. Each edit the new table has a row for is re-parented out of it in
    time; an edit for a channel that has left (a dataset with a different channel
    set, a removed ratio, a channel that no longer carries an smFISH count) would
    die with the old table while staying in its map — and every handler that
    walks the map, ``cell_gating_on_threshold_frac_on_change`` first among them,
    would then raise "Internal C++ object already deleted" on the user's next
    edit. Its value is not lost: the typed slice holds it, and a returning
    channel's new edit is seeded from there.
    """
    rt = ctx.runtime.cell_gating
    if kind == "include":
        maps = [(rt.fluor_gate_edits, row_keys)]
    else:
        maps = [(rt.thresh_frac_edits, row_keys)]
        for bank in COUNT_CUTOFF_BANKS:
            keep = ({ch for ch in row_keys if channel_supports_metric(bank.metric_key, ch, ctx.state.channel)}
                    if metric_column_exists_here(bank.metric_key, dataset_is_volume(ctx)) else set())
            maps.append((getattr(rt, bank.edits_attr), keep))
    for edits, keep in maps:
        for channel in [ch for ch in (edits or {}) if ch not in keep]:
            edits.pop(channel).deleteLater()


def _threshold_edit_widgets(ctx) -> set:
    """Every cached threshold edit, so a rebuild re-parents rather than deletes
    them — a deleted field takes the user's unsaved keystrokes with it."""
    rt = ctx.runtime.cell_gating
    return set((rt.fluor_gate_edits or {}).values()).union(
        *(set((getattr(rt, bank.edits_attr) or {}).values()) for bank in CUTOFF_BANKS))


def _cell_gating_optimizer_channel_specs(ctx) -> list[tuple[str, str]]:
    specs: list[tuple[str, str]] = [
        (ch, ch.upper()) for ch in list(ctx.state.channel.fluor_channels)
    ]
    for ratio in list(ctx.state.channel.ratio_metrics or []):
        try:
            label = ratio_label_for(ctx, ratio)
        except Exception:
            label = ratio.name
        specs.append((ratio.key(), f"{label} (ratio)"))
    return specs


def _cell_gating_refresh_optimizer_controls(ctx, *, read: bool = True) -> None:
    """Refresh optimizer channel/well dropdowns after data or ratios change.

    ``read=False`` lists the channels and wells only, leaving the timepoint and
    baseline lists and the Min/Max fit — the parts that read wells — to a later
    call (a refresh during a load, :func:`_owed_to_the_load`).
    """
    state = _opt_state(ctx)
    if state is None:
        return
    # The window's own changes are set on ``state.values`` (a person's choice is ``state.write``, which re-derives).
    channels = _cell_gating_optimizer_channel_specs(ctx)
    state.context["channel_options"] = [Option(key, label) for key, label in channels]
    keys = [key for key, _label in channels]
    prev = state.read("opt.channel")
    state.values["opt.channel"] = prev if prev in keys else (keys[0] if keys else None)

    wells = sorted(list(ctx.state.dataset.well_paths or {}), key=parse_rc)
    state.context["well_options"] = [Option(w, w) for w in wells]
    for path in ("opt.well_a", "opt.well_b"):
        prev = state.read(path)
        state.values[path] = prev if prev in wells else (wells[0] if wells else "")
    if len(wells) > 1 and state.read("opt.well_b") == state.read("opt.well_a"):
        state.values["opt.well_b"] = wells[1]
    _opt_apply(ctx)                               # Optimize is on when a channel and two wells are listed

    if not read:
        return
    _cell_gating_refresh_opt_timepoints(ctx)
    _cell_gating_refresh_opt_fc_controls(ctx)
    _cell_gating_autofill_opt_range(ctx)


def _cell_gating_on_opt_scope_changed(ctx) -> None:
    """React to a channel/well change: re-list timepoints, then re-fit the range."""
    _cell_gating_refresh_opt_timepoints(ctx)
    _cell_gating_refresh_opt_fc_controls(ctx)
    _cell_gating_autofill_opt_range(ctx)


_OPT_FC_T0_TOKEN = "__t0__"


def _cell_gating_refresh_opt_fc_controls(ctx) -> None:
    """Populate the optimizer's fold-change Control + Baseline combos.

    Control candidates mirror the plot tabs' Control combo (well tokens +
    replicate-set names, with the ``" (well)"`` collision suffix) via
    ``core.fold_change_controls_view._all_member_labels``. Baseline offers "—",
    "t0 (first timepoint)", and the explicit timepoints shared by wells A/B.
    Selections are preserved across refreshes; this state is local to the
    optimizer and never touches ``ctx.state.plot.fc_*``.
    """
    from review.core.fold_change_controls_view import _all_member_labels

    state = _opt_state(ctx)
    if state is None:
        return
    items = ["—", *_all_member_labels(ctx)]
    state.context["control_options"] = [Option(label, label) for label in items]
    prev = state.read("opt.fc_control")
    state.values["opt.fc_control"] = prev if prev in items else "—"

    tps = _opt_wells_timepoints(ctx, state)
    state.context["baseline_options"] = [Option(None, "—"), Option(_OPT_FC_T0_TOKEN, "t0 (first timepoint)"),
                                         *[Option(tp, _timepoint_label(tp)) for tp in tps]]
    values = [o.value for o in state.context["baseline_options"]]
    prev = state.read("opt.fc_baseline")
    state.values["opt.fc_baseline"] = prev if prev in values else None
    _opt_apply(ctx)


def _opt_wells_timepoints(ctx, state) -> list:
    """The distinct timepoints of the two wells the optimizer has chosen, in order."""
    seen: set = set()
    tps: list = []
    for path in ("opt.well_a", "opt.well_b"):
        label = str(state.read(path) or "").strip()
        if not label or label not in (ctx.state.dataset.well_paths or {}):
            continue
        for tp in _well_timepoints(ctx, label):
            if tp not in seen:
                seen.add(tp)
                tps.append(tp)
    tps.sort(key=lambda t: (0, t[1]) if t[0] == "hours" else (1, str(t[1])))
    return tps


def _well_timepoints(ctx, label: str) -> list:
    """*label*'s distinct timepoints, from a narrow read, remembered per well (``plate_scan``).

    The identity columns every narrow read carries hold both timepoint spellings
    ``_distinct_timepoints`` reads, so nothing else is asked for.
    """
    return per_well(ctx, "cell_gating_timepoints", label, (), _distinct_timepoints,
                    columns=_VALIDITY_COLUMNS) or []


def _well_value_extent(ctx, label: str, channel_key: str, ratios, timepoint) -> tuple | None:
    """``(min, max)`` of *label*'s valid values for *channel_key*, or ``None`` when it has none.

    The optimizer's Min/Max fit pools two wells and takes two numbers from the
    pool, which the two wells' own extents answer exactly. Read narrowly — the
    value's inputs, the identity columns and the verdicts' — and remembered per
    well until its rows change; a ratio the index does not know reads the whole
    frame, as ``value_inputs`` asks.
    """
    from review.data.narrow_rows import value_inputs
    from review.domain.ratio_models import is_ratio_key

    val_col = channel_key if is_ratio_key(channel_key) else f"{channel_key}_mean_intensity"
    want = value_inputs(val_col, ratios)
    ratio = (ratios or {}).get(channel_key) if is_ratio_key(channel_key) else None
    params = (channel_key, timepoint,
              tuple(sorted(ratio.to_dict().items())) if ratio is not None else None)

    def _extent(df) -> tuple[float, float] | None:
        values = _valid_values_for_channel(df, channel_key, ratios, timepoint)
        if values.size == 0:
            return None
        return float(np.nanmin(values)), float(np.nanmax(values))

    return per_well(ctx, "cell_gating_value_extent", label, params, _extent,
                    columns=None if want is None else want | _VALIDITY_COLUMNS)


def _cell_gating_refresh_opt_timepoints(ctx) -> None:
    """Populate the optimizer timepoint dropdown from the two selected wells."""
    state = _opt_state(ctx)
    if state is None:
        return
    tps = _opt_wells_timepoints(ctx, state)
    state.context["timepoint_options"] = [Option(None, "All timepoints"),
                                          *[Option(tp, _timepoint_label(tp)) for tp in tps]]
    prev = state.read("opt.timepoint")
    state.values["opt.timepoint"] = prev if prev in [o.value for o in state.context["timepoint_options"]] else None
    _opt_apply(ctx)


def _cell_gating_autofill_opt_range(ctx) -> None:
    """Fit Min/Max to the selected channel's data range over the two wells.

    Pools the included finite values from Well A and Well B (at the chosen
    timepoint) and writes their min/max into the Min/Max edits, so the scan spans
    where fraction-on actually changes rather than the hardcoded 0–100 default.
    """
    state = _opt_state(ctx)
    if state is None:
        return
    channel_key = str(state.read("opt.channel") or "").strip()
    well_a = str(state.read("opt.well_a") or "").strip()
    well_b = str(state.read("opt.well_b") or "").strip()
    valid = ctx.state.dataset.well_paths or {}
    if not channel_key or well_a not in valid or well_b not in valid:
        return
    timepoint = state.read("opt.timepoint")
    ratios = getattr(ctx.state.channel, "ratio_index", None) or {}
    try:
        extents = [e for e in (_well_value_extent(ctx, well, channel_key, ratios, timepoint)
                               for well in (well_a, well_b)) if e is not None]
    except Exception:
        swallowed("cell gating: optimizer range autofill failed")
        return
    if not extents:
        return
    lo = min(e[0] for e in extents)
    hi = max(e[1] for e in extents)
    if not (np.isfinite(lo) and np.isfinite(hi)):
        return
    if hi <= lo:
        hi = lo + 1.0
    state.values["opt.min"] = f"{lo:.6g}"
    state.values["opt.max"] = f"{hi:.6g}"
    _opt_apply(ctx)


def _cell_gating_source_wells(ctx) -> list[str]:
    active_rsets = plot_replicate_sets(ctx)

    if active_rsets:
        seen: set[str] = set()
        ordered: list[str] = []
        for rset in active_rsets:
            for well in rset.wells:
                if well in ctx.state.dataset.well_paths and well not in seen:
                    seen.add(well)
                    ordered.append(well)
        return sorted(ordered, key=parse_rc)

    selected = [
        label for label in ctx.state.selection.selected_wells
        if label in ctx.state.dataset.well_paths
    ]
    # Fall back to every loaded well so the CDFs render on the first open
    # after a data load (before the user has made an explicit selection).
    # Once they pick wells in the sidebar, that selection scopes the plot.
    if not selected:
        selected = list(ctx.state.dataset.well_paths)
    return sorted(selected, key=parse_rc)


def _cell_gating_on_progress(ctx, current: int, total: int) -> None:
    bar = ctx.widgets.get_or_none("_progress_bar")
    if bar is None:
        return
    # The bar alone does not say what it is counting, and after a load it is the
    # only thing moving for as long as the pass takes. While the load that started
    # the pass is still running, its own status line (``core/load_progress.py``)
    # owns the bar and the text; the pass speaks once that has finished.
    if getattr(ctx.state.dataset, "read_listener", None) is not None:
        return
    if bar.maximum() != total:
        bar.setRange(0, total)
    bar.setValue(current)
    bar.setVisible(True)
    ctx.notify.set_status(f"Applying cell gating — well {current} of {total}")


def cell_gating_recompute_now(ctx) -> bool:
    """Run the gating pass **synchronously**, on the calling thread.

    The normal path is a ``QThread`` whose completion is delivered by a queued
    signal, which is right for a user editing a threshold and wrong for a caller
    that must read the result before it returns. The Saved Plots export is that
    caller: it replays a saved plot's gating and captures the figure a line
    later, and with the async path that capture reads the *previous* pass's
    ``Included`` flags — so the figure is drawn under a gating that is neither
    the plot's nor the user's, and nothing on it says so.

    Any worker already in flight is cancelled first, so the pass this runs is the
    one whose result survives. Returns False when the recompute could not run, so
    a caller that depends on it can decline rather than capture the wrong thing.

    A cancelled worker emits nothing, so when the pass it replaces is the one a
    load handed the plot hold to (``plot_hold.HOLD_GATING``), nothing else would
    ever lift that hold and every redraw after it would be a silent no-op. This
    pass therefore ends the hold itself, whether it succeeds or fails — the same
    two ends ``_cell_gating_on_finished`` / ``_cell_gating_on_failed`` give the
    asynchronous pass.
    """
    from review.core import plot_hold
    owns_the_hold = plot_hold.held_for(ctx) == plot_hold.HOLD_GATING
    try:
        return _recompute_now_on_this_thread(ctx)
    finally:
        if owns_the_hold:
            plot_hold.release_after_gating(ctx)


def _recompute_now_on_this_thread(ctx) -> bool:
    """The body of :func:`cell_gating_recompute_now`: cancel, gate, invalidate."""
    prev = ctx.runtime.cell_gating.worker
    if prev is not None and prev.isRunning():
        prev.cancel()
        # A literal, deliberately: ``test_state_lifecycle`` proves this bound is
        # small by reading it out of the syntax tree, and a named constant is an
        # ``ast.Name`` it cannot evaluate. Same 50 ms and same reasoning as the
        # restart in ``cell_gating_start_gating_worker`` — ``cancel()`` is the
        # mechanism, the wait is a courtesy to let the thread reach a checkpoint.
        prev.wait(50)
    worker = GatingWorker(ctx)
    worker.nanowell_values = nanowell_values_for(ctx)
    try:
        worker._run_inner()
    except Exception:
        logger.exception("gating: synchronous recompute failed")
        return False
    # The same three things ``_cell_gating_on_finished`` does, minus the progress
    # bar it never showed: the pass has rewritten Included / Gate_Pass / Gate_On
    # on every cached frame, so any statistic computed from them is stale.
    invalidate_stats_cache(ctx)
    cell_gating_refresh_included_count(ctx)
    return True


def _post_notice_owed_after_pass(ctx) -> None:
    """Show the message a refused save left, after the pass that just ended (``CellGatingState.notice_after_pass``).

    Kept, not consumed: every pass ends with its own status line, and a later pass (another control, a load) would
    otherwise wipe it. A save that lands, or a dataset reset, clears it."""
    notice = ctx.state.cell_gating.notice_after_pass
    if notice:
        ctx.notify.set_status(notice)


def _cell_gating_on_finished(ctx) -> None:
    bar = ctx.widgets.get_or_none("_progress_bar")
    if bar is not None:
        bar.setValue(0)
        bar.hide()
    # The pass just rewrote Included / Gate_Pass / Gate_On on every cached row
    # frame, so any group statistic computed from them is stale by definition.
    # Belt to the cache key's braces: the key folds in the gate state, but it
    # cannot know about a rewrite that leaves the key's inputs untouched (a QC
    # or crop layer moving underneath, say), and a stale aggregate is invisible
    # — the plot simply redraws the old numbers.
    invalidate_stats_cache(ctx)
    cell_gating_refresh_included_count(ctx)
    if getattr(ctx.state.dataset, "read_listener", None) is None:   # not mid-load
        ctx.notify.set_status("Cell gating applied.")
    _post_notice_owed_after_pass(ctx)
    # A pass the load started holds every plot (``core/plot_hold.py``): lifting
    # that hold draws the whole plate once. Any other pass redraws as before.
    from review.core.plot_hold import release_after_gating
    if not release_after_gating(ctx):
        redraw_app(ctx)
    _pay_owed_reading_if_shown(ctx)


def _cell_gating_on_failed(ctx, msg: str) -> None:
    # Release the UI (hide the progress bar) and surface the error instead of
    # leaving the status bar stuck mid-pass (audit E7).
    bar = ctx.widgets.get_or_none("_progress_bar")
    if bar is not None:
        bar.setValue(0)
        bar.hide()
    logger.error("Cell gating failed: %s", msg)
    # A failed pass still ends the load's hold, or the plots would wait for ever.
    # They draw the rows as they stand, and the included count below says the
    # gates were never applied.
    from review.core.plot_hold import release_after_gating
    release_after_gating(ctx)
    _pay_owed_reading_if_shown(ctx)
    # Mark the counts as describing settings that were never applied, rather
    # than leaving a confident-looking number behind a failed pass.
    cell_gating_refresh_included_count(ctx, failed=True)
    try:
        ctx.notify.set_status(f"Cell gating failed: {msg}")
    except Exception:
        logger.exception("failed to display gating-error status")
    _post_notice_owed_after_pass(ctx)


def _cell_gating_persist_params(ctx) -> bool:
    """Save current gating values into pipeline_info.json (no-op when at defaults).

    Returns True when the save was **refused** because the sidecar's block changed under Review: the slice then holds
    the saved values again, and a caller must not go on to apply the edit it was saving (re-gating, redrawing).
    """
    from review.persistence.cell_gating import save_to_pipeline_info
    try:
        return bool(save_to_pipeline_info(ctx))
    except Exception:
        logger.exception("Failed to save gating params to pipeline_info.json")
        return False


def apply_fov_selection_with_progress(ctx, selection) -> None:
    """Make *selection* the fields of view every calculation uses, behind a progress popup.

    The one write path for the Cell Gating FOV picker (``fov_view`` calls it
    through the ``on_apply`` the tab builder hands it). ``None``, or every field
    the dataset has, means all of them, and a selection equal to the live one
    does nothing. Otherwise the selection is saved at once. The re-projection of every verdict layer and
    the re-read of the CDFs' first frames — the two parts that walk every well —
    run on a thread; the inclusion readout, the CDF figure and the redraw follow
    on the GUI thread once they have finished. Not cancellable, for the reason
    :func:`cell_gating_regate_with_progress` gives.
    """
    from review.core import progress_jobs

    new = normalise_selection(selection, available_fovs(ctx))
    if new == selected_fovs(ctx):
        return
    ctx.state.cell_gating.fov_selection = new
    if _cell_gating_persist_params(ctx):
        return          # refused: the sidecar's selection replaced this one, so there is nothing to apply

    def _work(report):
        report.stage("Re-applying the inclusion layers to every loaded well…")
        failed = ctx.features.query("qc.reproject_verdicts", ctx,
                                    progress=report.progress, default=[])
        labels = None
        if ctx.runtime.cell_gating.fluor_gate_edits is not None and not _owed_to_the_load(ctx):
            report.stage("Reading the first kept field of each well for the CDFs…")
            labels = _read_first_frames(ctx)
        return failed, labels

    def _done(result) -> None:
        failed, labels = result
        with swallow("finish the re-projection after an FOV selection change"):
            ctx.features.call("qc.finish_recompute", ctx, failed)
        refresh_fov_selection_widgets(ctx)
        with swallow("redraw the Cell Gating CDFs after an FOV selection change"):
            if labels is not None:
                ctx.runtime.cell_gating.areas_owed = False
                _cell_gating_build_channel_controls(ctx)
                _cell_gating_refresh_optimizer_controls(ctx)
                _show_cell_areas(ctx, labels)
            else:
                cell_gating_load_cell_areas(ctx)
        with swallow("redraw after an FOV selection change"):
            redraw_app(ctx)

    def _failed(message: str) -> None:
        logger.error("FOV selection could not be applied: %s", message)
        with swallow("finish after a failed FOV selection change"):
            ctx.features.call("qc.finish_recompute", ctx, [])
        refresh_fov_selection_widgets(ctx)
        with swallow("FOV selection failure status"):
            ctx.notify.set_status(f"Fields of view could not be applied: {message}")

    progress_jobs.run_in_background(
        ctx, title="Applying the fields of view",
        text="Re-applying the inclusion layers to every loaded well…",
        work=_work, on_done=_done, on_failed=_failed, key="cell_gating.fov",
    )


def cell_gating_replot_cdfs(ctx) -> None:
    """Draw this tab's CDFs again from what it holds — after an edit that changes only what is marked on them (the
    size classes shaded on the cell-area curve), never what they plot. A tab never built has nothing to draw."""
    if ctx.runtime.cell_gating.figure is None:
        return
    ctx.runtime.cell_gating.axes_stack = []
    _cell_gating_plot_cdf(ctx)
