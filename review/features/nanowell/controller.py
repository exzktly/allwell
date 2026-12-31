"""Orchestration for the Nanowells data: load a dataset's tables, resolve replicate groups, export (D6, D8).

The page (Section V) calls these; nothing here draws. The compute modules beside it are pure; this module
is where the dataset on disk and the app's Sample Definitions come in.
"""

from __future__ import annotations

import logging
import math
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import TYPE_CHECKING, NamedTuple

import numpy as np
import pandas as pd

if TYPE_CHECKING:
    from review.core.ui_helpers import EmptyReason

from domain.nanowell_roster import mixed_rules_note
from review.features.nanowell import cell_gate_compute as cg
from review.features.nanowell import size_class_compute as scc
from review.features.nanowell.summary_compute import timepoint_phrase, timepoint_short, well_statistic
from review.core.group_names import _untaken, _with_well, named_groups, well_names  # noqa: F401 — moved to review/core; callers import them from here
from review.core.figure_toolbar import toolbar_owns
from review.domain import nanowell_rim_focus as rfc
from review.domain.size_classes import SizeClassRule, classify_rows
from review.features.nanowell.collect import NanowellSchemeError, load_nanowell_data
from review.features.nanowell import views_compute as vc
from review.features.nanowell.distribution_compute import (
    METRICS, PER_NANOWELL, TIME, VOLUME_ONLY, WELLS, distribution_model, is_volume, match_channel, metric_column,
    metric_label, volume_of,
)
from review.features.nanowell import full_montage_compute as fmc
from review.features.nanowell import z_bar_compute as zbc
from review.domain.z_view import ZView, is_look_only
from review.features.nanowell.array_compute import array_scene, field_sites, one_to_one
from review.features.nanowell import array_hover_compute as ahc
from review.features.nanowell import extremes_compute as ec
from review.features.nanowell import moving_compute as mvc
from review.features.nanowell import distribution_style_compute as dsc
from review.features.nanowell.decorate_compute import Decoration, decoration_for
from review.features.nanowell import _anchor_queue as aq
from review.features.nanowell import _phone as nw_phone
from review.features.nanowell import _qc_controller as qcc
from review.features.nanowell import _window_controller as wnc
from review.features.nanowell import _rare_controller as rc
from review.features.nanowell import _identity_controller as idc
from review.features.nanowell.identity_compute import identity_note, marks_legend, timepoint_marks
from review.features.nanowell import subset_compute as ss
from review.features.nanowell import statistics_compute as sc
from review.features.nanowell._statistics_render import render_statistics
from review.features.nanowell.crop_grid_compute import (
    POPOUT_GRIDS, POPOUT_MAX_COLS, clamp_rows, first_row_page, save_name, shown_channels,
)
from review.features.nanowell.crop_cache_compute import CropCache, TimepointCropCache
from review.features.nanowell.image_compute import Crop, crops_for_sites, read_montage, site_crops
from review.features.nanowell.renderer import (
    ArrayDrawn, render_array, render_crop_grid, render_crop_strip, render_distribution, render_extremes, render_message,
    redraw_selection_rings, render_position, render_site_detail, render_trajectories, stamp_subset,
)
from review.features.nanowell.state import (
    IDENTITY_COLOURS, IDENTITY_MODES, IMAGES, LAYER_SWITCHES, RARE_DIRECTIONS, ArrayLayers, COLOURINGS, POSITIONS,
)
from review.features.nanowell.series_compute import (crop_metric_lines, long_format, metric_kinds, rim_focus_text,
                                                     site_metrics, site_series)
from review.features.nanowell.zoom_compute import (  # noqa: F401 — the band and its tests read them here
    BUTTON_STEP, WHEEL_STEP, ZOOM_IN_LIMIT, ZOOM_OUT_LIMIT, held_factor, notches,
)

log = logging.getLogger("review")


def load_into(state, data_dir) -> None:
    """Read *data_dir*'s nanowell tables into *state* and compute the metrics at the state's baseline.

    A dataset with no ``nanowells/`` leaves ``state.data`` as ``None``; a scheme this version does not read
    leaves it ``None`` with the reason in ``state.load_error``.

    The counts are the **run's own**: there is no ``ctx`` here, so Cell Gating cannot be read and is not applied,
    and ``state.gate`` stays ``None`` — so the long-format export's ``cell_gating`` is empty and its ``n_cells``
    equals ``n_cells_run``.
    The page never loads through this (``ensure_loaded`` does, with the gate); it is a seam for tests that
    need the tables without a window. A caller that draws or exports for a person goes through ``ensure_loaded``.
    """
    state.reset_data()
    if not data_dir:
        return
    try:
        data = load_nanowell_data(Path(data_dir))
    except NanowellSchemeError as exc:
        state.load_error = str(exc)
        return
    if data is None:
        return
    for problem in data.problems:
        log.warning("Nanowells: %s", problem)
    state.data = data
    zbc.open_on(state)
    state.metrics = site_metrics(data, state.baseline, focus=state.rim_focus_rule())
    state.loaded_for = (str(data_dir), state.baseline)     # what the page's own load records (roll-up review X16)
    state.focus_for = state.rim_focus_rule().key()
    state.loaded_wells, state.parts_for = frozenset(data.available), str(data_dir)   # every well was read


def set_baseline(state, baseline: str) -> None:
    """Change the baseline and recompute every metric that depends on it — ungated, like :func:`load_into`, whose
    test seam this is; the page changes its baseline through ``set_page_baseline`` and ``ensure_loaded``."""
    state.baseline = baseline
    if state.data is not None:
        state.metrics = site_metrics(state.data, baseline, focus=state.rim_focus_rule())
        if state.loaded_for is not None:
            state.loaded_for = (state.loaded_for[0], baseline)
            state.focus_for = state.rim_focus_rule().key()


def replicate_groups(ctx, wells) -> dict:
    """``group name -> wells`` from Sample Definitions' replicate sets, as every plot tab resolves them.

    Wells in no set stand as their own group, so a plate with no definitions compares well against well.
    Only wells with nanowell data are kept; a set left with none is dropped.

    **Each group is keyed by what the figures call it** — :func:`named_groups`: a set by
    ``replicate_display_label``, a well standing alone by its label (:func:`well_names`) — because the key is what
    the ticks, the panel titles, the *vs* combo and the Statistics samples print.
    """
    from review.domain.plot_members import plot_replicate_sets

    have = set(wells)
    sets = []
    for rset in plot_replicate_sets(ctx) or []:
        members = [w for w in rset.wells if w in have]
        if members:
            sets.append((rset, members))
    placed = {w for _rset, members in sets for w in members}
    return named_groups(ctx, sets, sorted(have - placed))


def _page_names(ctx, view: str, well: str) -> dict:
    """The *names* :func:`draw_view` is given: the drawn wells' (:func:`well_names`), and on the Array view the
    shown well's caption (:func:`well_caption`), which is a one-well title."""
    names = well_names(ctx, page_wells(ctx))
    if view == "array" and well:
        names[well] = well_caption(ctx, well)
    return names


def well_caption(ctx, well: str) -> str:
    """What a one-well view and the *Well* combo call *well*: its label with the well beside it, ``Vehicle (B03)``.

    Always both, unlike :func:`well_names`: the Array, Identity and Extremes views are about one physical well, and
    the combo is how one is picked, so the well is the point; the label says which condition it is.
    """
    return _with_well(well_names(ctx, [well])[well], well)


def export_long_csv(state, path, wells=None, subset: ss.Subset | None = None) -> int:
    """Write every site, timepoint and metric as a long-format CSV (tracker D8); returns the rows written. With
    *wells*, only theirs: the page reads only the wells it draws, so what else is loaded is whichever wells
    happened to be selected before.

    ``n_cells`` and ``brightness_<channel>`` are the page's, after Home's Cell Gating (``cell_gate_compute``), so the
    file records the gate beside them: ``n_cells_run`` is the run's own count, ``cells_left_out`` how many cells the
    gate took out of it, and ``cell_gating`` the figure's sentence about the gate (``""`` when it left nothing out),
    as Batch Export's summary carries it in its ``note``. ``size_classes`` names what the ``size_1`` / ``size_2``
    columns counted (``SizeClassRule.text``), since those columns are named by position.

    Written to a temporary name and moved into place, so a failed write never leaves half a table under the
    name a person will open.
    """
    if state.metrics is None or state.data is None:
        raise ValueError("There are no nanowell tables loaded to export.")
    metrics = state.metrics if wells is None else state.metrics[state.metrics["well"].isin(list(wells))]
    table = long_format(metrics, state.data.channels)
    gate = getattr(state, "gate", None)
    at = table.columns.get_loc("n_cells") + 1
    run = metrics["n_cells"] if "n_cells" in metrics.columns else pd.Series(np.nan, index=metrics.index)
    table.insert(at, "n_cells_run", pd.to_numeric(run, errors="coerce").to_numpy())
    table.insert(at + 1, "cells_left_out", cg.left_out_counts(metrics, gate).astype("Int64").to_numpy())
    table["cell_gating"] = cg.note(gate)
    # Which class ``size_1`` and ``size_2`` are, with their ranges: the columns are named by position, so the file
    # must say what each position held when it was written ("not set" while the classes are incomplete).
    sizes = getattr(gate, "sizes", None)
    table["size_classes"] = sizes.text() if sizes is not None else "not set"
    table.insert(table.columns.get_loc("time_h") + 1, "time_source", state.data.time_source or "")
    table.insert(table.columns.get_loc("baseline_timepoint"), "baseline", state.baseline)
    # Every row is kept, and flagged: a file filtered to the page's Subset would lose rows a reader may want back,
    # and could not say which subset made it.
    # *subset* is the page's with its scatter gates read (``page_subset``); a caller without the app has none to read.
    subset = state.subset if subset is None else subset
    table["in_subset"] = ss.inside(metrics, subset, state.data).to_numpy()
    table["subset"] = subset.label()
    table["subset_baseline"] = state.baseline
    path = Path(path)
    tmp = path.with_name(path.name + ".part")
    table.to_csv(tmp, index=False)
    tmp.replace(path)
    return len(table)


# ── the page ─────────────────────────────────────────────────────────────────
# Everything below takes the ViewerContext. Widgets resolve through ``ctx.widgets`` and are absent until the
# page is first shown (it builds lazily), so every entry point is self-guarding.

#: The page's views that draw *Colour by* / *Split by* / *Then by* (``decorate_compute``), and so the views the
#: page's Decorate button shows on. Only Distribution: it is the one view whose dots and groups are the figure.
#: Statistics compares the same groups but draws a table of tests; Trajectories, Position and the one-well views
#: draw wells or nanowells, never a group with a value. A button shown there would write the state, redraw, and
#: change nothing on screen (CLAUDE.md §7.6) — the reason the plotting band gates its own button by tab.
DECORATED_VIEWS = frozenset({"distribution"})

#: How near, in screen pixels, a click must land to a dot to select it.
CLICK_RADIUS_PX = 6.0


def _state(ctx):
    return ctx.state.feature_slice("nanowell")


def active_wells(ctx) -> list[str]:
    """The wells the page draws, decided by ``plot_group_well_lists`` — the one rule every plotting tab uses, so a
    group-by variable, hidden sets and the solo-well toggles give this page the same wells as the others. Never
    every loaded well as a fallback: an empty selection is a stated empty state, not an arbitrary well."""
    from review.data.data_loading import plot_group_well_lists

    st = _state(ctx)
    if st is not None and st.given_groups is not None:
        return sorted({w for wells in st.given_groups.values() for w in wells})
    return sorted({w for _name, wells, _rset in plot_group_well_lists(ctx, fallback_to_all=False) for w in wells})


def unread_wells(ctx) -> list[str]:
    """The wells the page draws that have a nanowell table it has not read yet (none before the first load)."""
    st = _state(ctx)
    if st is None or st.data is None:
        return []
    available = set(st.data.available)
    return [w for w in active_wells(ctx) if w in available and w not in st.loaded_wells]


def tableless_wells(ctx) -> list[str]:
    """The wells the page draws that have no usable nanowell table: none in the folder, or one that was read and
    left out (``data.problems`` says why). A well whose table is still being read is not one of them."""
    st = _state(ctx)
    if st is None or st.data is None:
        return []
    have, available = set(st.data.wells), set(st.data.available)
    return [w for w in active_wells(ctx) if w not in have and (w not in available or w in st.loaded_wells)]


def page_groups(ctx) -> dict:
    """``group -> wells`` for the page: replicate sets over the active wells only (gap G9 of the plan)."""
    st = _state(ctx)
    excluded = set(st.excluded_wells) if st is not None else set()
    loaded = set(st.data.wells) if st is not None and st.data is not None else None
    have = [w for w in active_wells(ctx) if (loaded is None or w in loaded) and w not in excluded]
    if st is not None and st.given_groups is not None:
        kept = {name: [w for w in wells if w in set(have)] for name, wells in st.given_groups.items()}
        return {name: wells for name, wells in kept.items() if wells}
    return replicate_groups(ctx, have) if have else {}


def timepoint_names(st) -> dict:
    """``timepoint -> how the band names it`` (``5 h``, or its label when its time is unknown), for column headers."""
    times = st.data.times_h if st is not None and st.data is not None else {}
    return {str(tp): timepoint_short(str(tp), times.get(tp)) for tp in (st.data.timepoints() if st.data else [])}


def hidden_groups(ctx) -> dict:
    """``group name -> wells`` for the groups hidden on the plate that hold a well this page could draw: the
    replicate sets (or a variable's values) the user switched off, named as :func:`page_groups` names a group, so a
    sentence can say which group the page is missing and which wells bring it back. A click on a group's well in
    the plate toggles it, so a click meant to choose a group can hide it; the page says so rather than going blank."""
    from review.domain.plot_members import plot_replicate_sets, plot_replicate_sets_loaded

    st = _state(ctx)
    if st is None or st.data is None or st.given_groups is not None:
        return {}
    usable = set(st.data.available) - set(st.excluded_wells)
    shown = {tuple(r.wells) for r in plot_replicate_sets(ctx) or []}
    sets = [(r, [w for w in r.wells if w in usable]) for r in plot_replicate_sets_loaded(ctx) or []
            if tuple(r.wells) not in shown]
    return named_groups(ctx, [(r, members) for r, members in sets if members], [])


def hidden_sentence(hidden: dict) -> str:
    """How to bring back the *hidden* groups (:func:`hidden_groups`), each named with its wells."""
    named = "; ".join(f"{name} ({', '.join(wells)})" for name, wells in hidden.items())
    return (f"Hidden on the plate: {named}. A click on a well of a group toggles the whole group: click one of its "
            "wells to show it again, or All under the plate to show every group.")


def excluded_note(ctx) -> str:
    """The sentence every figure on the page carries while wells are excluded from it: which, and where to bring
    them back — a figure drawn short of a selected well says so (CLAUDE.md §7)."""
    st = _state(ctx)
    if st is None or not st.excluded_wells:
        return ""
    selected = set(active_wells(ctx))
    shown = [w for w in st.excluded_wells if w in selected] or list(st.excluded_wells)
    return f"Excluded on this page: {', '.join(shown)} (restore from Excluded on the band)."


def set_well_excluded(ctx, well: str, excluded: bool) -> None:
    """Leave *well* out of every figure on the page (or bring it back); kept with the page's settings. The rest of
    Review is untouched: this is the page's choice of wells, not the dataset's inclusion."""
    st = _state(ctx)
    if st is None or not well:
        return
    wells = [w for w in st.excluded_wells if w != well] + ([well] if excluded else [])
    if sorted(wells) == sorted(st.excluded_wells):
        return
    st.excluded_wells = sorted(wells)
    _save_soon(ctx)
    _call(ctx, "_nw_refresh_controls")
    redraw(ctx)


def restore_every_well(ctx) -> None:
    """Bring back every well excluded on the page."""
    st = _state(ctx)
    if st is None or not st.excluded_wells:
        return
    st.excluded_wells = []
    _save_soon(ctx)
    _call(ctx, "_nw_refresh_controls")
    redraw(ctx)


def _empty(title: str, hint: str):
    from review.core.ui_helpers import EmptyReason

    return EmptyReason(title, hint)


def _reading_reason(st) -> EmptyReason:
    """The placeholder while the tables load: the words, and a progress bar counting the wells read so far.

    Until the worker has counted anything the bar has no known end (``(0, 0)``). The load has two passes over
    the wells — their nanowell tables, then their cells for Cell Gating's counts — and the hint names the one
    running, since the bar starts again for the second and the second can take as long as the first.
    """
    from review.core.ui_helpers import EmptyReason

    stage, done, total = st.load_progress or ("tables", 0, 0)
    if total <= 0:
        hint, progress = "The figure appears when they are loaded.", (0, 0)
    elif stage == "gating":
        hint, progress = f"Counting the gated cells: {done} of {total} wells.", (done, total)
    else:
        hint, progress = f"Reading the tables: {done} of {total} wells.", (done, total)
    return EmptyReason("Reading the nanowell tables…", hint, busy=True, progress=progress)


def nanowell_empty_reason(ctx) -> EmptyReason | None:
    """Why the page has nothing to draw, or ``None`` — each state of the interface plan's §4 by name."""
    st = _state(ctx)
    if st is None:
        return None
    if not ctx.state.dataset.data_dir:
        return _empty("No dataset loaded.", "Open a dataset analysed in nanowell mode.")
    if st.view == "qc":
        return None                                      # it reads the plate's records itself and says what it found
    if st.load_error:
        return _empty("This dataset's nanowell tables cannot be read.", st.load_error)
    if st.data is None:
        if st.computing or st.loaded_for is None:
            return _reading_reason(st)
        return _empty("This dataset has no nanowell tables.",
                      "Nanowell tables are written by a run with Analyze ▸ Nanowells switched on "
                      "(nanowells/<well>.csv beside the per-well CSVs).")
    available = st.data.available
    if not available:
        return _empty("No well's nanowell table could be used.", " ".join(st.data.problems))
    from review.core.selection_controller import has_plottable_selection

    if not has_plottable_selection(ctx) or not page_groups(ctx):
        chosen = [w for w in active_wells(ctx) if w in set(available)]
        if chosen and (st.computing or load_queued(ctx)):
            return _reading_reason(st)
        if chosen and set(chosen) <= set(st.excluded_wells):
            return _empty("Every selected well is excluded on this page.",
                          f"Excluded: {', '.join(chosen)}. Restore them from Excluded on the band, or select "
                          "other wells on the plate.")
        if chosen:
            return _empty("None of the selected wells' nanowell tables could be used.",
                          " ".join(st.data.problems))
        hidden = hidden_groups(ctx)
        if hidden:
            return _empty("Every group is hidden on the plate." if len(hidden) > 1 else "The group is hidden on the plate.",
                          hidden_sentence(hidden))
        return _empty("No nanowell wells selected.",
                      "Click wells with nanowell tables on the plate at the left: "
                      + ", ".join(available[:12]) + ("…" if len(available) > 12 else "") + ".")
    return None


def _refresh_empty(ctx) -> None:
    from core.safe import swallow
    from review.core.ui_helpers import refresh_empty_state_pages

    with swallow("refresh the Nanowells page's empty state"):
        refresh_empty_state_pages(ctx.window)
    from review.core import inspector_service

    inspector_service.sync_hint(ctx)        # whether there is a nanowell to click may have changed


def offers_pick(ctx) -> bool:
    """Whether there are nanowells to click, for the Detail tab's hint: a dataset is loaded and the page draws."""
    return bool(ctx.state.dataset.data_dir) and nanowell_empty_reason(ctx) is None
    from review.core import inspector_service

    inspector_service.sync_hint(ctx)        # whether there is a nanowell to click may have changed


def offers_pick(ctx) -> bool:
    """Whether there are nanowells to click, for the Detail tab's hint: a dataset is loaded and the page draws."""
    return bool(ctx.state.dataset.data_dir) and nanowell_empty_reason(ctx) is None
    from review.core import inspector_service

    inspector_service.sync_hint(ctx)        # whether there is a nanowell to click may have changed


def offers_pick(ctx) -> bool:
    """Whether there are nanowells to click, for the Detail tab's hint: the tables are loaded and usable, whatever the
    view (QC draws without them), or are being read."""
    reason = nanowell_empty_reason(ctx)
    if reason is not None:
        return reason.busy
    st = _state(ctx)
    if st is None or st.load_error:
        return False
    if st.data is None:
        return st.computing or st.loaded_for is None
    return bool(st.data.available)


def _page_alive(ctx) -> bool:
    """Whether the page's canvas still exists as a Qt object — a worker's result can arrive after it is gone."""
    import shiboken6

    canvas = ctx.widgets.get_or_none("_nw_canvas")
    return canvas is not None and shiboken6.isValid(canvas)


def _page_deleted(ctx) -> bool:
    """Whether the page was built and has since been deleted (the window closed, or a test's widgets reaped).

    A worker's result — a recompute, a tile read, the QC layer's update — can arrive after that, and refreshing the
    band or redrawing then reaches into deleted Qt widgets and raises. Unlike :func:`_page_alive` this is ``False``
    for a page that was never built (no canvas registered), so a caller with no page still runs the rest of its work.
    """
    import shiboken6

    canvas = ctx.widgets.get_or_none("_nw_canvas")
    return canvas is not None and not shiboken6.isValid(canvas)


def _call(ctx, name: str) -> None:
    """Call the page's view callback *name*, if the page registered one and still exists."""
    fn = ctx.widgets.get_or_none(name)
    if callable(fn) and not _page_deleted(ctx):
        fn()


def _metrics_of(data, baseline: str, gate=None, focus=None, ungated=None) -> pd.DataFrame | None:
    """The metrics of *data*, ``None`` with no data; with no well read yet (nothing selected) an empty table, so
    the page counts as loaded and says what to select rather than reading on.

    *ungated* is the tally counted without the scatter-gate layer (``gate_tally(scatter_gates=False)``), given when a
    gate is drawn on nanowell metrics: the metrics it gives are kept beside the page's own
    (``subset_compute.with_gate_values``), so a *Subset* condition on that gate judges each nanowell on the values
    Cell Gating judged its cells on."""
    if data is None:
        return None
    if not len(data.sites):
        return pd.DataFrame(columns=["well", "timepoint", "nw_q", "nw_r", "state"])
    metrics = site_metrics(data, baseline, gate, focus)
    if ungated is not None:
        columns = [c for c in metric_kinds(data.channels, is_volume(data)) if c != "occupancy_class"]
        metrics = ss.with_gate_values(metrics, site_metrics(data, baseline, ungated, focus), columns)
    return metrics


def gate_version(ctx) -> tuple:
    """What the tally (:func:`gate_tally`) was counted for: the version of which cells the analysis includes
    (``StatsCacheState.population_version``), and the size-class rule its kept cells are counted by
    (``SizeClassRule.key``).

    Every gating, curation or QC edit moves the version. So do group and well-label edits, which go through the same
    ``invalidate_stats_cache``; that costs the page one re-tally from the row cache, no table read (measured, tracker
    L14). Kept rather than narrowed: telling the edits apart means classifying every caller of that shared
    invalidation, and one gating edit misfiled would leave the page's counts stale and drawn as current.

    The rule is part of the key in its own right, not only through the version its QC edit moves: the per-class
    counts are an output of the tally, so equal keys must mean equal classes whatever route changed the rule."""
    return int(getattr(ctx.state.stats_cache, "population_version", 0)), size_rule(ctx).key()


def size_rule(ctx) -> SizeClassRule:
    """Cell Gating's size classes (``QCParams.size_classes``), or a blank rule in a build without the QC layer."""
    params = _qc_params(ctx)
    rule = getattr(params, "size_classes", None)
    return rule if isinstance(rule, SizeClassRule) else SizeClassRule()


def _cell_label(ctx, well: str, data) -> str | None:
    """The row cache's label for the per-cell CSV holding *well*'s cells: the well's own name, else the label
    registered for the CSV the nanowell tables found its cells in (``NanowellData.cell_tables``)."""
    paths = ctx.state.dataset.well_paths
    if well in paths:
        return well
    table = (getattr(data, "cell_tables", None) or {}).get(well)
    if table is None:
        return None
    wanted = Path(table).resolve()
    return next((label for label, path in paths.items() if Path(path).resolve() == wanted), None)


def gate_tally(ctx, data, on_well=None, *, scatter_gates: bool = True,
               sizes: SizeClassRule | None = None) -> cg.GateTally | None:
    """The cells Home's Cell Gating leaves out of *data*'s wells (``cell_gate_compute``), read from the row
    cache with the inclusion every other figure uses. Safe on a worker: the row cache is read there by the
    gating pass too. ``None`` with no data. *on_well(done, total)*, when given, is called before the first well
    and after each one, so the page can show how far the pass has got.

    ``scatter_gates=False`` leaves the scatter-gate layer (``Gate_Pass``) out as well: the counts the scatter
    gates themselves are evaluated against when a gate is drawn on a nanowell metric. Counting them after that
    layer would make a cell's inclusion depend on a count its own inclusion changes
    (``review/data/observations.nanowell_gate_values``).

    *sizes* is the size-class rule each nanowell's kept cells are counted by (``size_class_compute``); ``None`` reads
    the one in force (:func:`size_rule`). A caller on a worker passes the rule it read on the GUI thread, with the
    version it stamps."""
    from review.data.data_loading import df_included_mask, get_rows
    from review.data.population_gate import POPULATION_COLUMN

    sizes = size_rule(ctx) if sizes is None else sizes

    if data is None or not len(data.sites):
        return None
    fields = _excluded_fields(ctx, data)
    per_well, unread = [], []
    total = len(data.wells)
    if on_well is not None:
        on_well(0, total)
    for k, well in enumerate(data.wells, start=1):
        if on_well is not None and k > 1:
            on_well(k - 1, total)                        # the well before this one is done (the loop `continue`s)
        label = _cell_label(ctx, well, data)
        if label is None:
            counted = pd.to_numeric(data.sites.loc[data.sites["well"] == well, "n_cells"], errors="coerce")
            if counted.gt(0).any():                      # a well with no cell at all has nothing to gate
                unread.append(well)
            continue
        try:
            frame = get_rows(ctx, label)
        except Exception as exc:                         # a well that cannot be read keeps the run's counts
            log.warning("Nanowells: the cells of %s could not be read for Cell Gating (%s); its counts are the "
                        "run's own", well, exc)
            unread.append(well)
            continue
        if frame is not None and len(frame):
            # The field layers are applied by field (`cell_gate_compute.exclude_fields`), never to the counts. The
            # nanowell focus layer is left out too: the cells it leaves out are those of a nanowell-timepoint this
            # page already draws as an ``out_of_focus`` gap, so counting them again here would only make the note
            # say Cell Gating left them out, which it did not.
            # The Population layer (one size class, chosen for the cell plots) is left out too: a nanowell's count,
            # its brightness and its per-class counts are of every kept cell, and the page offers each class's
            # count, ratio and fold changes as metrics of their own (``size_class_compute``). Counting the classes
            # over a count that had already lost one class would refuse every size metric as "classes exceed the
            # count", and a count that silently meant "T cells" would read as every cell's.
            skipped = (*cg.FIELD_LAYERS, rfc.NW_FOCUS_PASS_COLUMN, POPULATION_COLUMN,
                       *(() if scatter_gates else ("Gate_Pass",)))
            per_well.append((well, frame, df_included_mask(frame, except_layers=skipped).to_numpy()))
    if on_well is not None:
        on_well(total, total)
    return cg.tally(per_well, unread, fields, sizes, volume_column=str(getattr(data, "volume_column", "") or "") or None)


def _excluded_fields(ctx, data) -> frozenset:
    """The tiles the field layers leave out of *data*'s wells (``cell_gate_compute.excluded_fields``), read from
    the same state those layers project from: QC triage's exclusions, the run's flagged fields while their
    exclusion is on, and the FOVs chosen on Cell Gating; never in a well whose FOV labels are untrusted."""
    from review.data import field_exclusions, field_quality_cache, fov_selection

    flagged = field_quality_cache.flagged_fields(ctx)[0] if field_quality_cache.exclusion_is_on(ctx) else ()
    return cg.excluded_fields(data.sites, excluded=field_exclusions.excluded_fields(ctx), flagged=flagged,
                              chosen_fovs=fov_selection.selected_fovs(ctx),
                              untrusted=field_quality_cache.untrusted_wells(ctx))


def ensure_loaded(ctx, *, force: bool = False) -> None:
    """Load the dataset's tables and compute the metrics on a worker, unless they are current.

    Each request is numbered; a result that arrives after a newer request was made is dropped, so a slow
    load for one baseline can never replace the figure for the baseline chosen after it.
    """
    from core.worker_bridge import run_off_thread

    st = _state(ctx)
    if st is None or st.given_groups is not None:        # an asked-for page reads its own tables (``_agent_page``)
        return
    sync_focus_rule(ctx, st)
    data_dir = ctx.state.dataset.data_dir
    # Only the wells the page draws are read: a plate's other tables wait until they are selected, and a well
    # read once is kept (``st.well_parts``), so selecting it again reads nothing.
    wanted = frozenset(active_wells(ctx))
    if st.parts_for != str(data_dir or ""):
        st.well_parts, st.parts_for, st.loaded_wells = {}, str(data_dir or ""), frozenset()
    wells = wanted | st.loaded_wells
    key = (str(data_dir or ""), st.baseline)
    version = (gate_version(ctx), st.rim_focus_rule().key())
    if not force and st.computing and st.pending_for == (key, wells, version):
        return                                           # this very request is already running
    if (not force and st.loaded_for == key and wanted <= st.loaded_wells
            and (st.gated_for, st.focus_for) == version):
        if st.computing:
            # The current data is what is wanted again (a baseline changed and changed back): whatever is
            # running is for another key and now stale, so it must not land when it finishes.
            st.request += 1
            st.computing, st.pending_for = False, None
            _call(ctx, "_nw_show_computing")
        return
    st.request += 1
    request, baseline, focus, sizes = st.request, st.baseline, st.rim_focus_rule(), size_rule(ctx)
    # A gate drawn on nanowell metrics is judged on counts without the scatter-gate layer; the subset's gate
    # conditions read the same (``_metrics_of``). Decided here, on the GUI thread, from the gates as they are now.
    nanowell_gated = bool(ss.nanowell_gates(getattr(ctx.state.cell_gating, "scatter_gates", None) or []))
    epoch = st.parts_epoch                               # the tables' generation this load reads
    st.computing, st.pending_for, st.load_progress = True, (key, wells, version), None
    same_wells = wanted <= st.loaded_wells and st.loaded_for is not None and st.loaded_for[0] == key[0]
    previous = st.data if same_wells else None
    parts = dict(st.well_parts)                          # the worker's own copy: it adds the wells it reads

    def job(reporter):
        # Each phase counts its wells through the bridge's queued signal, so the page's placeholder can draw a
        # progress bar rather than one unchanging sentence for the whole of a long read (``on_progress`` below).
        def counter(stage):
            def report(done_count, total):
                reporter.stage(stage)                    # the same thread's signals arrive in the order sent
                reporter.progress(done_count, total)
            return report

        # The cells Home's Cell Gating leaves out are tallied here too, at the version asked for: an edit made
        # while this runs moves the version, and the next draw asks again (``redraw``).
        if previous is not None:
            gate = gate_tally(ctx, previous, on_well=counter("gating"), sizes=sizes)
            ungated = gate_tally(ctx, previous, scatter_gates=False, sizes=sizes) if nanowell_gated else None
            return previous, _metrics_of(previous, baseline, gate, focus, ungated), "", parts, gate
        try:
            data = (load_nanowell_data(Path(data_dir), wells=sorted(wells), parts=parts, on_well=counter("tables"))
                    if data_dir else None)
        except NanowellSchemeError as exc:
            return None, None, str(exc), parts, None
        gate = gate_tally(ctx, data, on_well=counter("gating"), sizes=sizes)
        ungated = gate_tally(ctx, data, scatter_gates=False, sizes=sizes) if nanowell_gated else None
        return data, _metrics_of(data, baseline, gate, focus, ungated), "", parts, gate

    stage_now = ["tables"]

    def on_stage(stage: str):
        stage_now[0] = stage

    def on_progress(done_count: int, total: int):
        # Delivered on the GUI thread, in order, ahead of ``done``. A stale request's count is dropped like its
        # result, and so is anything once the page has gone.
        if request != st.request or not st.computing or _page_deleted(ctx):
            return
        st.load_progress = (stage_now[0], int(done_count), int(total))
        _refresh_empty(ctx)

    def done(result):
        data, metrics, error, read, gate = result
        if st.parts_for == key[0] and st.parts_epoch == epoch:
            # The wells read are kept whichever request read them: a part is the well's files as read, valid for
            # every baseline and gate, so a superseded load's reads spare the next load reading them again. Merged
            # rather than replaced, so a part another load (or the overlay's read) added meanwhile is kept too. Not
            # across a reload of the same folder (``parts_epoch``): those reads are of the files before it.
            st.well_parts = {**read, **st.well_parts}
        if request != st.request:
            return                                       # a newer request has been made; this one is stale
        st.data, st.metrics, st.load_error = data, metrics, error
        zbc.open_on(st)                                  # a whole-volume run opens on a plane, not on an As measured it lacks
        st.gate, (st.gated_for, st.focus_for) = gate, version
        st.loaded_for, st.computing, st.load_progress = key, False, None
        if st.parts_for == key[0]:
            st.loaded_wells = wells
        for problem in (data.problems if data is not None else []):
            log.warning("Nanowells: %s", problem)
        _apply_pending_anchor(ctx)
        _call(ctx, "_nw_refresh_controls")
        redraw(ctx)

    def failed(message):
        if request != st.request:
            return
        st.reset_data()
        st.computing, st.load_error, st.loaded_for = False, f"Loading failed: {message}", key
        st.load_progress = None
        st.gated_for, st.focus_for = version             # failed at this version: a redraw must not retry it
        _call(ctx, "_nw_refresh_controls")
        redraw(ctx)

    st.bridge = run_off_thread(job, on_done=done, on_failed=failed, on_stage=on_stage,
                               on_progress=on_progress)
    _call(ctx, "_nw_show_computing")
    _refresh_empty(ctx)


def redraw(ctx) -> None:
    """Draw the current view from the computed metrics; never computes.

    A draw that fails marks the page's figure not current (``review.core.plot_failure``) instead of leaving the
    drawing from before; most callers reach this inside a ``swallow``, which would otherwise log it and nothing more."""
    try:
        _redraw(ctx)
        rc.fit_canvas_height(ctx)          # the rare page's canvas as tall as it needs; every other view, no minimum
    except Exception as exc:
        log.exception("Nanowells: the page could not be drawn")
        from review.core.plot_failure import show_redraw_failed
        show_redraw_failed(ctx, ("Nanowells",), exc)
    settle_ask(ctx, drawn=False)           # a view or a failure that drew no detail settles it too


def _redraw(ctx) -> None:
    st = _state(ctx)
    fig, canvas = ctx.widgets.get_or_none("_nw_fig"), ctx.widgets.get_or_none("_nw_canvas")
    if st is None or fig is None or canvas is None or _page_deleted(ctx):
        return
    sync_focus_rule(ctx, st)
    stale_gate = st.loaded_for is not None and st.gated_for != gate_version(ctx)
    stale_focus = st.loaded_for is not None and st.focus_for != st.rim_focus_rule().key()
    if st.loaded_for is not None and (st.loaded_for[1] != st.baseline or stale_gate or stale_focus) \
            and not st.computing:
        # The baseline or the rim focus rule changed without a load (a reset, a restore), or Cell Gating changed
        # which cells count: what is on hand was computed for something else, so fetch the right metrics rather
        # than draw fold changes against the wrong baseline, counts that hold cells the gate has left out, or
        # counts from nanowells the rule now leaves out.
        ensure_loaded(ctx)
    elif unread_wells(ctx) and not st.computing and not load_queued(ctx):
        # The page draws a well whose table it has not read. The selection hook queues that read, but the drawn wells
        # also change by routes that reach only this redraw (a replicate set shown, a group-by, a restored view), and
        # a well left unread here was then reported as one whose table "could not be used".
        queue_load(ctx)
    _call(ctx, "_nw_refresh_controls")
    _call(ctx, "_nw_show_computing")
    _refresh_empty(ctx)
    # Which Properties controls the view offers (``plot_style.mark_style_view``, ``_style_facets.py``) — stamped on
    # every path below, the QC view's and an empty page's included, so an open panel follows the view chosen.
    from review.core.plot_style import mark_style_view

    mark_style_view(ctx, fig, st.view)
    # The width this draw is made for: every view breaks its captions to the figure's width, so a canvas that
    # settles narrower afterwards has to be drawn again (``on_canvas_resized``).
    fig._aw_nw_drawn_width = round(fig.get_figwidth(), 2)
    card = ctx.widgets.get_or_none("_nw_card")
    if card is not None and card.isHidden():
        # Phone layout gives the site detail the page while a nanowell is selected (``tab_view.show_detail``), and the
        # figure is hidden behind it at no size at all — drawn there, the swarm layout divided by a zero width. Only
        # the detail is drawn; when the selection is cleared that shows the figure again, which is drawn then, at
        # its size (``show_detail`` queues the redraw).
        redraw_detail(ctx)
        return
    if st.view == "qc" and nanowell_empty_reason(ctx) is None:
        idc.leave(ctx, st)
        qcc.draw(ctx, st, fig, canvas)                   # the whole plate's records: no selection or metrics needed
        return
    if st.metrics is None or nanowell_empty_reason(ctx) is not None:
        idc.leave(ctx, st)
        return
    # The page's views share one figure; each keeps its own Properties settings, so a range typed for Distribution
    # never reaches the Array map or the Trajectories' hours (``plot_style.set_pref_scope``).
    from review.core.plot_style import set_pref_scope

    set_pref_scope(ctx, fig, "" if st.view == "distribution" else st.view)
    if st.loaded_for is not None and (st.loaded_for[1] != st.baseline or stale_focus):
        return                                           # the right metrics are on their way
    metric, channel, note = resolve_metric(st.view, st.metric, page_channel_name(ctx), st.data.channels,
                                        is_volume(st.data))
    note = " ".join(filter(None, [note, excluded_note(ctx), cg.note(st.gate),
                                  rfc.note(st.metrics, st.rim_focus_rule(), page_wells(ctx))]))
    well = page_well(ctx)
    st.extreme_axes = {}
    if st.view == "identity":
        _draw_identity_page(ctx, st, fig, canvas, well=well, note=note)
        return
    idc.leave(ctx, st)
    if st.view == "extremes":
        _draw_extremes(ctx, st, fig, canvas, metric=metric, channel=channel, well=well, note=note)
        return
    tableless = tableless_wells(ctx)
    array = {}
    if st.view == "array":
        timepoint = page_timepoint(ctx, well)
        if st.region_for != (well, st.layers.positions):         # another well, or the other frame: fit it
            st.region, st.region_for = None, (well, st.layers.positions)
        image, image_note = _array_image(ctx, st, well, timepoint)
        array = {"layers": drawn_layers(st), "image": image, "image_note": image_note, "region": st.region,
                 "look_only": zbc.looking(st)}
        hidden = OVERLAYS_HIDDEN_NOTE if st.overlays_hidden else ""
        note = " ".join(filter(None, [hidden, st.array_message, note]))
    groups = page_groups(ctx)
    st.hits, model = draw_view(
        fig, st.view, st.metrics, st.data, groups=groups, metric=metric, channel=channel,
        axis=st.axis, timepoint=shown_timepoint(ctx)[1] if st.view == "position" else st.timepoint,
        control=st.control, baseline=st.baseline, cohort=st.cohort, moving=st.moving,
        baseline_moving=st.baseline_moving, moving_centred=st.moving_centred, well=well,
        well_timepoint=page_timepoint(ctx, well), note=note, tableless=tableless,
        selected=[tuple(s) for s in st.selected_sites],
        responding_above=st.thresholds.get(metric_column(metric, channel)),
        subset=page_subset(ctx, st), subset_label=page_subset_label(st), stats_unit=st.stats_unit, stats_test=st.stats_test, stats_cache=_stats_cache(st),
        rare=rc.hook(ctx, st), hidden=hidden_groups(ctx), gate=st.gate, decoration=decoration_for(ctx, groups) if st.view in DECORATED_VIEWS else None,
        names=_page_names(ctx, st.view, well), swarm_spacing=swarm_spacing_of(ctx),
        dist_style=st.dist_style, violin_smooth=st.violin_smooth, hist_bins=st.hist_bins,
        hist_log=_y_log_drawn(ctx, fig), footer_out=True, **array)
    if st.view == "statistics":
        rc.after_draw(ctx, st, model)                    # nothing to click; a rare result's flagged nanowells kept
    elif isinstance(model, ArrayDrawn) or st.view == "array":
        if not _after_array_draw(ctx, st, model, well):
            return                                       # drawn again, at the region the Nanowell box asked for
    elif model is not None:
        st.model = model
        wnc.after_draw(ctx, st, model)
    from review.core.plot_style import apply_export_style_to_current

    apply_export_style_to_current(ctx, fig, canvas)
    canvas.draw_idle()
    redraw_detail(ctx)


def _after_array_draw(ctx, st, model, well: str) -> bool:
    """Keep what the Array view drew and follow it up: the Resolve walk's hint, the tiles it wants read, the zoom
    readout. ``False`` when it was drawn again instead, zoomed onto the nanowell the *Nanowell* box asked for
    (:func:`_centre_array_goto`) — that draw has done all of this, and the caller stops."""
    st.drawn = model
    _call(ctx, "_nw_z_refresh")                          # the bar and its chip follow the picture just drawn
    if st.array_goto is not None and _centre_array_goto(st, model):
        _redraw(ctx)
        return False
    aq.ring_target(ctx, model, well, page_timepoint(ctx, well))     # the Resolve walk's hint, when walking
    if model is not None and model.rendered is not None:
        _want_tiles(ctx, {(tile, None) for tile in model.rendered.unread} | set(model.rendered.wants))
    _call(ctx, "_nw_refresh_zoom")
    return True


def _draw_identity_page(ctx, st, fig, canvas, *, well: str, note: str = "") -> None:
    """The Identity view on the page: through :func:`draw_view`, with the sidecar, montages and Blink frames the page
    holds (``_identity_controller.page_inputs``); the Blink timer follows what was drawn."""
    from review.core.plot_style import apply_export_style_to_current

    timepoint = idc.page_timepoint(st, well)
    st.hits, st.drawn = None, None                       # nothing to click and nothing to zoom
    _hits, drawn = draw_view(fig, "identity", st.metrics, st.data, groups=page_groups(ctx), metric=st.metric,
                             channel=None, axis=st.axis, timepoint=timepoint, control=st.control,
                             baseline=st.baseline, cohort=st.cohort, well=well, well_timepoint=timepoint,
                             note=note, identity=idc.page_inputs(ctx, st, well, timepoint, _fetch))
    idc.after_draw(ctx, st, drawn)
    apply_export_style_to_current(ctx, fig, canvas)
    canvas.draw_idle()
    redraw_detail(ctx)


_CHANNEL_METRICS = ("brightness", "signal", "brightness_fc", "signal_fc")


def resolve_metric(view: str, metric: str, active_channel, channels,
                   volume: bool = False) -> tuple[str, str | None, str]:
    """The metric drawn, the shared channel spelled as the data spells it, and a note when the chosen metric
    cannot be drawn: a channel metric with no site intensities for the shared channel, a metric with one
    value per nanowell on Trajectories, which draws values over time, or a metric only a whole-volume run measures
    on a dataset that is not one (*volume* False: a choice kept from another dataset). The page and Batch Export
    both ask."""
    channel = match_channel(active_channel, channels)
    if metric in VOLUME_ONLY and not volume:
        return "n", None, (f"{METRICS[metric][0]} is measured only in a whole-volume run, so {METRICS['n'][0]} is "
                           f"shown.")
    if view == "trajectories" and metric in PER_NANOWELL:
        return "n", None, (f"{METRICS[metric][0]} has one value per nanowell, not one per timepoint, so "
                           f"Trajectories shows Cell count.")
    if view == "extremes" and metric in PER_NANOWELL:
        return ec.FALLBACK, None, (f"{METRICS[metric][0]} has one value per nanowell, so no fold change over time: "
                                   f"the nanowells are ranked by {METRICS[ec.FALLBACK][0].lower()}.")
    if metric in _CHANNEL_METRICS and channel is None:
        drawn = ec.FALLBACK if view == "extremes" else "n"
        return drawn, None, (f"{metric.replace('_', ' ')} needs a channel with site intensities; the channel "
                             f"({active_channel or 'none chosen'}) has none, so {METRICS[drawn][0]} is shown.")
    if view == "extremes":
        return ec.fold_change_metric(metric)[0], channel, ""
    return metric, channel, ""


def page_channel_name(ctx) -> str:
    """The channel the page's Cell fluorescence and Nanowell fluorescence are for, as the user named it: the page's own *Channel*
    choice when it is set; else the app's shared channel selector when the tables carry that channel; else the
    tables' first fluorescence channel. The shared selector lives on the Plotting band, which this page does not
    show, so a shared channel the tables lack (the phase channel, a ratio) must not leave every fluorescence metric
    greyed with no control on the page to change it. The callers resolve the name with :func:`match_channel`."""
    st = _state(ctx)
    shared = ctx.state.channel.active_channel or ""
    if st is None:
        return shared
    if st.channel:
        return st.channel
    channels = list(st.data.channels) if st.data is not None else []
    if match_channel(shared, channels) is None and channels:
        return channels[0]
    return shared


def page_channel(ctx) -> str | None:
    """The page's channel spelled as the data spells it, or ``None`` when the data has no site intensities for it."""
    st = _state(ctx)
    if st is None or st.data is None:
        return None
    return match_channel(page_channel_name(ctx), st.data.channels)


def z_sentence(data, channel: str) -> str:
    """What the page's images are of along Z (``z_view.nanowell_z_sentence``), ``""`` for a dataset with no Z
    handling, so a 2-D dataset's sentences and footers are unchanged. The wells counted are every well of the plate that has a
    table (``data.available``), not the page's current selection (``data.wells``), so a number matches the plate."""
    from review.domain.z_view import nanowell_z_sentence

    return nanowell_z_sentence(getattr(data, "z_block", None), channel, getattr(data, "z_record", None),
                               wells=getattr(data, "available", None) or getattr(data, "wells", None))


#: What a figure cut at a plane the run did not measure says when some of its panels are the run's montage instead.
MONTAGE_PANEL_NOT_CHOSEN = "Panels from the run's montage are the plane the wells were located on, not the one chosen."


def _montage_panel_held(shown) -> bool:
    """Whether any of the crops a figure shows (``site -> {timepoint: Crop}``, exactly the sites it draws) is the run's
    montage: a nanowell no tile owns, or whose owner tile could not be read at the chosen plane. The stores hold other
    wells' crops too, so only what the figure draws may be asked."""
    return any(crop.source == "montage" for by_tp in shown.values() for crop in (by_tp or {}).values())


def crop_z_sentence(st, channel: str, shown: dict) -> str:
    """:func:`z_sentence`, and — when the page holds a plane or projection the run did not measure on — the chip's words
    for it (``z_bar_compute.chip_of_view``), for the figures drawn from crops: the Extremes montage and the Distribution
    window's pop-out are cut at that plane, and the Z bar that chose it is offered on the Array view only. A panel that fell
    back to the run's montage (:func:`image_compute._cut_well`) is not at that plane, so while one is held the sentence says so
    (:data:`MONTAGE_PANEL_NOT_CHOSEN`) rather than leaving the chip's plane to read as the whole figure's."""
    said = z_sentence(st.data, channel)
    look_only = is_look_only(st.z_view)
    chip = zbc.chip_of_view(st, channel) if look_only else ""
    fell_back = MONTAGE_PANEL_NOT_CHOSEN if look_only and _montage_panel_held(shown) else ""
    return " ".join(filter(None, [said, f"{chip}." if chip else "", fell_back]))


def page_image_channel(st) -> str:
    """The channel the page's pictures are of: ``""`` for the phase image, or one of the run's fluorescence channels
    spelled as the data spells it. A saved choice the dataset does not have falls back to phase."""
    if st is None or st.data is None or not st.image_channel:
        return ""
    return match_channel(st.image_channel, getattr(st.data, "image_channels", ())) or ""


def display_key(st) -> str:
    """The name the page keeps its image channel's **Display range** under (``NanowellState.display_ranges``): the
    fluorescence channel, or the run's phase token for the phase image."""
    return channel_display_key(st, page_image_channel(st))


def channel_display_key(st, channel: str) -> str:
    """:func:`display_key` for any of the run's image channels (``""``: phase) — the pop-out draws several."""
    if channel:
        return channel.lower()
    phase = (getattr(st.data, "phase_token", "") or "") if st is not None and st.data is not None else ""
    return phase.lower() or "phase"


def display_range(ctx) -> tuple[float, float] | None:
    """The **Display range** ``(low, high)`` the page's pictures of its image channel are drawn with, in the raw
    image's units; ``None`` when unset, and each picture then takes its own percentile scale (Auto)."""
    st = _state(ctx)
    return None if st is None else st.display_ranges.get(display_key(st))


def set_display_range(ctx, low, high) -> None:
    """Draw the page's image channel between *low* and *high*, or — either ``None`` — back to Auto.

    The range is the page's own (``NanowellState.display_ranges``) and kept with its settings: it holds for every
    render of the channel — the crop strip, the pop-out, the Extremes montage and the Array view's full resolution —
    until it is changed here again. Other image viewers keep their own ranges and never change it. A range whose
    high is not above its low is refused rather than drawn black."""
    st = _state(ctx)
    if st is None:
        return
    key = display_key(st)
    if low is None or high is None:
        st.display_ranges.pop(key, None)
    elif float(high) > float(low):
        st.display_ranges[key] = (float(low), float(high))
    else:
        return
    _save_soon(ctx)
    _call(ctx, "_nw_refresh_controls")
    redraw(ctx)


def swarm_spacing_of(ctx) -> float:
    """Properties → Beeswarm → Point spacing, as a multiple of a dot's size; 0.0 is Auto.

    The one reading of ``PlotState.swarm_spacing`` for the page and Batch Export's Nanowells mode, so a batch
    figure is laid out at the spacing the page shows."""
    plot = getattr(getattr(ctx, "state", None), "plot", None)
    value = float(getattr(plot, "swarm_spacing", 0.0) or 0.0)
    return value if value > 0 else 0.0


class DistributionDrawing(NamedTuple):
    """How the Distribution view draws its wells: the page's **Show**, **Smoothing** and **Bins**."""
    style: str
    smooth: int
    bins: int


def _y_log_drawn(ctx, fig) -> bool:
    """Whether the style pass will put this figure's value axis on a log scale, so a histogram's bins can be spaced
    for it (``plot_style.y_axis_is_log``, the pass's own predicate, on the first panel)."""
    from review.core.plot_style import figure_prefs, y_axis_is_log

    return y_axis_is_log(figure_prefs(ctx, fig), 1)


def distribution_style_of(ctx) -> DistributionDrawing:
    """The page's **Show**, **Smoothing** and **Bins** (``NanowellState.dist_style`` / ``violin_smooth`` /
    ``hist_bins``), for Batch Export's Nanowells mode, so a batch Distribution figure draws dots, violins or
    histograms as the page does."""
    st = _state(ctx)
    if st is None:
        return DistributionDrawing(dsc.AUTO, dsc.SMOOTH_DEFAULT, dsc.BINS_DEFAULT)
    return DistributionDrawing(dsc.style_or_default(st.dist_style), dsc.clamp_smooth(st.violin_smooth),
                               dsc.clamp_bins(st.hist_bins))


def set_hist_bins(ctx, bins) -> None:
    """The histogram's **Bins**."""
    _set(ctx, "hist_bins", dsc.clamp_bins(bins))


def set_dist_style(ctx, style: str) -> None:
    """The Distribution view's **Show**: Auto, Beeswarm, Violin or Histogram (``distribution_style_compute.STYLES``)."""
    if style in dsc.STYLE_KEYS:
        _set(ctx, "dist_style", style)


def set_violin_smooth(ctx, smooth) -> None:
    """The violins' **Smoothing**, as a percentage of the automatic bandwidth."""
    _set(ctx, "violin_smooth", dsc.clamp_smooth(smooth))


def draw_view(fig, view: str, metrics, data, *, subset_label: str = "", **kwargs) -> tuple[object, object]:
    """Draw *view* (Distribution, Array, Trajectories, Position, Identity or Statistics) into *fig*: ``(hit map,
    model)``.

    **The one composition of each view**, called by the page and by Batch Export's Nanowells mode (tracker I4),
    so a saved batch figure is the page's figure for the same choices — the notes, the exclusions and the
    empty states included — and fixing one fixes both. *groups* is ``group -> wells``; *timepoint* is the
    timepoint Position and *Along x: Wells* compare at; *well* and *well_timepoint* are what the Array view shows,
    with *layers* (the lattice map when none are given — a batch figure), *image* under it and *region* where it
    looks (:func:`draw_array`); its model is the ``renderer.ArrayDrawn``.
    The hit map is ``None`` for views with nothing to click. *responding_above* is the user's cut for *metric*
    (tracker I9), which the Distribution view states the fraction responding at. *subset* is the page's
    *Subset* (``subset_compute``): every view but the Array draws only the nanowells inside it, saying how many it
    left out; the Array view draws them all and dims the rest. *moving* is the moving average's window in
    timepoints (``moving_compute``; 0 is off), which Distribution, Trajectories and Statistics apply and the other
    views, each of one timepoint or one value per nanowell, do not. *baseline_moving* is the baseline's own window
    for a fold change, used only with *moving* on and never with the Earliest baseline
    (``moving_compute.baseline_window_for`` decides, here, so the page and Batch Export cannot differ).
    *moving_centred* centres the moving average's window on each timepoint instead of ending it there.

    The Identity view draws *well* at *well_timepoint* against the well's reference timepoint
    (``_identity_controller.draw_identity``), with *identity* the page's inputs to it — its mode, the sidecar and
    montages it holds — or, without them, the distance map from the sidecar on disk; its model is the
    ``_identity_render.IdentityDrawn``. It has no metric, so the metric, Subset and grouping are not used.

    *swarm_spacing* is Properties → Beeswarm → Point spacing (``PlotState.swarm_spacing``, read by
    :func:`swarm_spacing_of`): how far apart the Distribution view's dots are laid out, as a multiple of a dot's
    size, with 0 meaning Auto — edge to edge, the spacing the view has always used. *dist_style* and *violin_smooth*
    are the page's **Show** and **Smoothing** (``distribution_style_compute``): dots, violins, or Auto (dots up to
    four wells a column) or histograms, and the violins' bandwidth as a percentage of the automatic one. *hist_bins*
    is the page's **Bins**, and *hist_log* spaces the bins for a log value axis.

    The Statistics view tests the samples the Distribution view draws *Along x: Wells* at *timepoint*
    (:func:`statistics_result`): the wells' nanowells (*stats_unit* ``nanowells``) or the groups' well medians
    (``wells``), by *stats_test*, every pair or each against *control*. Its model is the
    ``statistics_compute.StatisticsResult``; *stats_cache*, a dict the caller keeps, spares re-running the tests
    when nothing they depend on changed.

    *gate* (``cell_gate_compute.GateTally``, the one *metrics* were computed with) keeps the Array view's Cells
    layer to the cells the counts hold. *sizes* is the size-class rule the metrics' classes were counted by — the
    gate's own when it is given — which names the classes in every label and, for a size metric, the footer's
    sentence on the ranges and the cells in neither (``size_class_compute.note``).

    *decoration* is *Colour by* / *Split by* / *Then by* resolved over *groups* (``decorate_compute.decoration_for``);
    only the Distribution view draws it (:data:`DECORATED_VIEWS`). ``None`` draws the figure undecorated, which is
    what Batch Export's Nanowells mode passes.

    *names* is ``well -> what the figure calls it`` (:func:`well_names`) wherever a view names a well standing
    alone: a Trajectories panel, a Position line, the Array title, a Statistics sample of the ``nanowells`` unit.
    A well missing from it prints itself. The groups are already keyed by their names
    (:func:`named_groups`).

    *subset_label* (``subset_compute.figure_label``) is written at the figure's top left after the view is drawn
    (``renderer.stamp_subset``), its size classes named by the user's labels as the footer's are (:func:`_named`), naming the saved subset the figure is of — every view but Identity, which uses no
    Subset. On the same line, a figure drawn from moving averages says so (:func:`moving_tag`), with or without a
    subset. The rest of the keywords are :func:`_compose_view`'s.
    """
    stamp = "" if view == "identity" else " · ".join(filter(None, [
        _named(subset_label, _sizes_of(kwargs.get("gate"), kwargs.get("sizes"))), moving_tag(view, **kwargs)]))
    # Known before the view is drawn, so a view whose text starts at the very top leaves the label its line.
    drawn = _compose_view(fig, view, metrics, data, stamped=stamp, **kwargs)
    stamp_subset(fig, stamp)
    return drawn


#: The views whose values are moving averages while the moving average is on (``_compose_view``).
MOVING_VIEWS = ("distribution", "trajectories", "statistics")


def moving_tag(view: str, *, metric: str = "", channel=None, moving: int = 0, baseline_moving: int = 0,
               moving_centred: bool = False, baseline: str = "", **_rest) -> str:
    """What *view*'s figure says on its subset line when it is drawn from moving averages
    (``moving_compute.figure_tag``); ``""`` for a view or metric (one value per nanowell) the window does not apply to.
    Every Statistics test, the Rare responders test included (``_rare_controller.windowed``), tests the averaged
    values, so each carries it."""
    if view not in MOVING_VIEWS or metric in PER_NANOWELL:
        return ""
    return mvc.figure_tag(moving, metric_column(metric, channel) if metric in METRICS else "", baseline,
                          baseline_moving, moving_centred)


def _compose_view(fig, view: str, metrics, data, *, groups: dict, metric: str, channel: str | None, axis: str,
                  timepoint: str, control: str, baseline: str, cohort: bool, well: str, well_timepoint: str,
                  note: str = "", tableless=(), selected=(), responding_above: float | None = None, moving: int = 0,
                  baseline_moving: int = 0, moving_centred: bool = False, layers: ArrayLayers | None = None, image=None, image_note: str = "",
                  region=None, subset: ss.Subset = ss.Subset(), identity: dict | None = None,
                  stats_unit: str = sc.NANOWELLS, stats_test: str = "welch",
                  stats_cache: dict | None = None, rare: dict | None = None, hidden: dict | None = None, gate=None,
                  decoration: Decoration | None = None, names: dict | None = None,
                  swarm_spacing: float = 0.0, footer_out: bool = False, sizes=None, dist_style: str = "auto",
                  violin_smooth: int = 100, hist_bins: int = 30, hist_log: bool = False,
                  stamped: str = "", look_only: bool = False) -> tuple[object, object]:
    """The composition :func:`draw_view` stamps; see it for every keyword. *stamped* is the label that will be written
    at the figure's top left afterwards (``renderer.stamp_subset``), ``""`` for none; the Rare responders page leaves
    room for every line it wraps to."""
    names = names or {}
    if view == "identity":
        return None, idc.draw_identity(fig, data, well=well, timepoint=well_timepoint, note=note, **(identity or {}))
    wells = [w for members in groups.values() for w in members]
    sizes = _sizes_of(gate, sizes)
    note = _with_size_note(note, metrics, wells, metric, sizes)
    all_metrics = metrics
    metrics, filtered = ss.apply(metrics, subset, baseline, [well] if view == "array" else wells, data)
    if view != "array" and filtered is not None and filtered.kept == 0:
        render_message(fig, _named(ss.empty_text(filtered), sizes), gid="nw-start-empty")
        return None, None
    # Wells whose rosters two versions decided differently count their rim differently; the figure says so (X35a-R4).
    mixed = mixed_rules_note({w: data.roster_rules.get(w) for w in wells if w in getattr(data, "roster_rules", {})})
    note = " ".join(filter(None, [note, f"{mixed}." if mixed else ""]))
    # A well analysed again when a timepoint was added holds rewritten earlier rows; the figure says so (X35a-R8).
    again = sorted(w for w in set(wells) if w in getattr(data, "reanalysed", {}))
    if again:
        note = " ".join(filter(None, [note, f"{', '.join(again)}: analysed again over every timepoint when a timepoint "
                                            "was added, so their earlier timepoints' numbers were rewritten."]))
    # Whether each address names one nanowell over time is checked per timepoint; a figure over wells not all
    # confirmed says so, and names the contradicted timepoints it left out (NANOWELL_IDENTITY_TRACKER C3).
    note = " ".join(filter(None, [note, identity_note(data, [well] if view == "array" else wells)]))
    if view == "array":
        dimmed = frozenset() if filtered is None else filtered.outside_sites
        if filtered is not None:
            note = " ".join(filter(None, [f"{filtered.total - filtered.kept:,} outside {filtered.label()}, drawn "
                                          "dimmed.", note]))
        drawn = draw_array(fig, all_metrics, data, well=well, timepoint=well_timepoint, metric=metric,
                           channel=channel, layers=layers, image=image, image_note=image_note, region=region,
                           selected=selected, note=note, dimmed=dimmed, gate=gate, name=names.get(well, ""),
                           sizes=sizes, look_only=look_only)
        return (drawn.hits if drawn is not None else None), drawn
    if filtered is not None:
        note = " ".join(filter(None, [_named(ss.note(filtered), sizes), note]))
    baseline_moving = mvc.baseline_window_for(moving, baseline_moving, baseline, moving_centred)
    if view == "trajectories":
        marks = {w: timepoint_marks(data, w) for w in wells}
        column = metric_column(metric, channel)
        panels = vc.trajectory_panels(metrics, wells, column, cohort=cohort, marks=marks, moving=moving,
                                      baseline_moving=baseline_moving, moving_centred=moving_centred)
        for panel in panels:
            panel.name = names.get(panel.well, "")
        empty = _moving_left_nothing(metrics, wells, column, moving, baseline_moving, panels, moving_centred)
        if empty:
            render_message(fig, empty, gid="nw-moving-empty")
            return None, None
        render_trajectories(fig, panels, selected=selected,
                            cohort=cohort, label=_label(metric, channel, data, sizes), time_source=data.time_source,
                            note=" ".join(filter(None, [mvc.describe(moving, column, baseline_moving,
                                                                     moving_centred), note])))
        return None, None
    if view == "position":
        series, missing = vc.position_series(metrics, wells, timepoint, metric_column(metric, channel),
                                             kinds={w: vc.lattice_kind(data, w, timepoint) for w in wells})
        # A well the Subset emptied is named in the filter's note, not as one without addresses.
        missing = [w for w in missing if filtered is None or filtered.per_well.get(w, 1) > 0]
        if missing:
            note = " ".join(filter(None, [note, f"No addressed nanowells at {timepoint}, so not drawn: "
                                                f"{', '.join(missing)}."]))
        for line in series:
            line.name = names.get(line.well, "")
        render_position(fig, series, label=_label(metric, channel, data, sizes),
                        timepoint=timepoint_phrase(timepoint, (data.times_h or {}).get(timepoint)), note=note)
        return None, None
    if view == "statistics":
        return None, _compose_statistics(
            fig, metrics, data, groups=groups, metric=metric, channel=channel, timepoint=timepoint, control=control,
            baseline=baseline, cohort=cohort, moving=moving, baseline_moving=baseline_moving,
            moving_centred=moving_centred, sizes=sizes, names=names, tableless=tableless, note=note,
            stats_unit=stats_unit, stats_test=stats_test, stats_cache=stats_cache, rare=rare, hidden=hidden,
            stamped=stamped)
    model = distribution_model(metrics, metric, channels=data.channels, backgrounds=data.fluor_backgrounds, channel=channel, axis=axis, groups=groups,
                               timepoint=timepoint, control=control, time_source=data.time_source,
                               baseline=baseline, cohort=cohort, responding_above=responding_above,
                               moving=moving, baseline_moving=baseline_moving, moving_centred=moving_centred,
                               decoration=decoration,
                               sizes=sizes, volume=volume_of(data))
    model.starting = subset.start_bounds()
    z_note = z_sentence(data, channel)
    if z_note:
        model.notes.append(z_note)                       # how to read the figure: which plane each image was read at
    if model.axis == TIME:
        model.identity_marks = {(w, tp): v for w in wells for tp, v in timepoint_marks(data, w).items()}
        legend = marks_legend(model.identity_marks.values())
        if legend:
            model.alerts.append(legend)                  # the key to marks on the figure: never folded away
    if tableless:
        model.alerts.insert(0, f"Selected without a nanowell table, so not drawn and not in any group's statistic: "
                               f"{', '.join(tableless)}.")
    if note:
        model.alerts.insert(0, note)
    if model.empty:
        render_message(fig, model.empty, gid="nw-moving-empty")
        return None, model
    return render_distribution(fig, model, selected=selected, spacing=swarm_spacing, footer_out=footer_out,
                               style=dist_style, smooth=violin_smooth, bins=hist_bins, log=hist_log), model


def _compose_statistics(fig, metrics, data, *, groups: dict, metric: str, channel, timepoint: str, control: str,
                        baseline: str, cohort: bool, moving: int, baseline_moving: int, moving_centred: bool, sizes,
                        names: dict, tableless, note: str, stats_unit: str, stats_test: str, stats_cache, rare,
                        hidden: dict | None = None, stamped: str = "") -> object | None:
    """The Statistics view: the samples compared by *stats_test* — or, for the Rare responders test, the groups
    against the control group by the rare-responder analysis (``_rare_controller.compose``, *rare* carrying the
    page's store of results and its worker request). Returns the result drawn. *hidden* is the groups hidden on the
    plate (:func:`hidden_groups`): a control chosen under *vs* that is not drawn is named, with how to show it again,
    rather than the test silently comparing every pair."""
    if tableless:
        note = " ".join(filter(None, [f"Selected without a nanowell table, so not compared: "
                                      f"{', '.join(tableless)}.", note]))
    if sc.test_spec(stats_test)["kind"] == "rare":
        # The moving average as every other test takes it; a metric with one value per nanowell has none.
        averaged = metric not in PER_NANOWELL
        return rc.compose(fig, metrics, groups, control=control, timepoint=timepoint, note=note, hidden=hidden,
                          moving=moving if averaged else 0, baseline_moving=baseline_moving if averaged else 0,
                          moving_centred=moving_centred, cohort=cohort, unit_set=stats_unit != sc.WELLS, stamped=stamped,
                          column=metric_column(metric, channel), value_label=_label(metric, channel, data, sizes),
                          z_note=z_sentence(data, channel),
                          **(rare or {"store": None, "request": None}))
    # The moving average too: the samples are the dots Distribution draws Along x: Wells (tracker M9).
    model = distribution_model(metrics, metric, channels=data.channels, backgrounds=data.fluor_backgrounds,
                               channel=channel, axis=WELLS, groups=groups, timepoint=timepoint,
                               time_source=data.time_source, baseline=baseline, cohort=cohort, moving=moving,
                               baseline_moving=baseline_moving, moving_centred=moving_centred, sizes=sizes,
                               volume=volume_of(data))
    if model.empty:            # the window left nothing to compare: say why, as Distribution does, not "n = 0"
        render_message(fig, model.empty, gid="nw-moving-empty")
        return None
    model.well_names = dict(names)
    result = statistics_result(model, groups, unit=stats_unit, test=stats_test, control=control, cache=stats_cache)
    render_statistics(fig, result, note=" ".join(filter(None, [control_not_drawn(result, control, hidden), note])))
    return result


def control_not_drawn(result, control: str, hidden: dict | None) -> str:
    """The sentence a Statistics result carries when the *control* chosen under *vs* is not among its samples, so
    every pair was compared instead — naming where it went when it is hidden on the plate; ``""`` otherwise."""
    if not control or result.control == control or result.undefined:
        return ""
    where = next((name for name, wells in (hidden or {}).items() if control == name or control in wells), "")
    if where:
        return (f"vs {control} is not drawn: {'it is' if where == control else f'its group {where} is'} hidden on the "
                f"plate, so every pair is compared instead. {hidden_sentence({where: hidden[where]})}")
    return f"vs {control} is not drawn, so every pair is compared instead: select it, or choose another under vs."


def _moving_left_nothing(metrics, wells, column, moving, baseline_moving, panels, centred=False) -> str:
    """Trajectories' sentence in place of an empty figure when the moving average left no line to draw, or ``""``
    (``moving_compute.nothing_left_text``)."""
    if not mvc.is_on(moving) or any(p.lines for p in panels):
        return ""
    rows = metrics[metrics["well"].isin(list(wells))]
    if column not in rows:
        return ""
    said = mvc.baseline_nothing_left_text(rows, column, baseline_moving, centred=centred)
    if said:
        return said
    rows, _reasons = mvc.rebase(rows, column, pd.Series("", index=rows.index, dtype=object), baseline_moving,
                                centred)
    return mvc.nothing_left_text(rows, column, moving, baseline_window=baseline_moving, centred=centred)


#: The Distribution model's notes the Statistics view carries: what changes which values were compared (the fixed
#: cohort, the moving average) and how the times were read. The rest describe the beeswarm (packing, the joined
#: line, the fraction responding) and say nothing about a test.
_STATS_NOTES = ("Fixed cohort", "Moving average", "Times are")


def statistics_result(model, groups: dict, *, unit: str, test: str, control: str = "",
                      cache: dict | None = None) -> sc.StatisticsResult:
    """The Statistics view's result for a Distribution *model* drawn *Along x: Wells*: its samples of *unit*
    (``statistics_compute.samples_from_model``) compared by *test*.

    *cache*, when given, holds the last result under everything it was computed from and everything it reports —
    each sample's name, wells, values, roster and exclusions by reason, the notes it carries, the unit, test,
    control, metric, label and timepoint — and that result is returned when they all match, so a redraw for a theme
    or a resize does not run the tests and the bootstrap again. Any change to what the report says (a Subset, the
    cohort, the moving average, the baseline, an excluded well) changes the key, including one that leaves every
    value as it was: ticking the cohort over nanowells that all have a value changes the report's note only."""
    samples = sc.samples_from_model(model, groups, unit)
    notes = [n for n in [*model.alerts, *model.notes] if n.startswith(_STATS_NOTES)]
    key = (unit, test, control, model.column, model.label, model.timepoint,
           timepoint_phrase(model.timepoint, model.timepoint_h), tuple(notes),
           tuple((s.name, s.label, s.wells, s.values.tobytes(), s.n_roster, tuple(sorted(s.excluded.items())),
                  s.without_value) for s in samples))
    if cache is not None and cache.get("key") == key:
        return cache["result"]
    result = sc.compare(samples, test, control=control, unit=unit, label=model.label, timepoint=model.timepoint,
                        statistic=well_statistic(model.column), timepoint_h=model.timepoint_h)
    result.notes = notes
    if cache is not None:
        cache.clear()
        cache.update(key=key, result=result)
    return result


def _stats_cache(st) -> dict:
    if not isinstance(st.stats_cache, dict):
        st.stats_cache = {}
    return st.stats_cache


def _sizes_of(gate, sizes):
    """The size-class rule a figure names its classes by: *sizes* when given (Batch Export, which holds no tally),
    else the one *gate* (the ``GateTally`` the metrics came from) was counted under."""
    return sizes if sizes is not None else getattr(gate, "sizes", None)


def _with_size_note(note: str, metrics, wells, metric: str, sizes) -> str:
    """*note* with, for a size metric, the sentence on the ranges and the cells in neither
    (``size_class_compute.note``) over the drawn wells."""
    if metric not in scc.ALL_COLUMNS or metrics is None or "well" not in metrics.columns:
        return note
    return " ".join(filter(None, [note, scc.note(metrics[metrics["well"].isin(wells)], sizes, metric)]))


def _named(text: str, sizes) -> str:
    """*text* with the size classes' placeholder names replaced by the user's labels (``SizeClassRule.name``): a
    Subset condition on a size metric writes its field's generic name, and a figure must say "T cells count"."""
    return sizes.name(text) if sizes is not None and text else text


def _label(metric: str, channel: str | None, data=None, sizes=None) -> str:
    """*metric*'s axis label, naming what the shown wells' fluorescence was measured above (``background_compute``)
    and the size classes by the user's labels (*sizes*, a ``SizeClassRule``)."""
    return metric_label(metric, channel, list(getattr(data, "fluor_backgrounds", {}).values()), sizes,
                        volume_of(data))


def page_wells(ctx) -> list[str]:
    """The wells the page draws, in group order: the wells the Array view can show."""
    return [w for members in page_groups(ctx).values() for w in members]


def page_well(ctx) -> str:
    """The one well the Array view shows: the page's choice if it is drawn, else the first."""
    st = _state(ctx)
    wells = page_wells(ctx)
    return st.well if st is not None and st.well in wells else (wells[0] if wells else "")


#: The views that draw one well, :func:`page_well`; the others (Distribution, Trajectories, Position, Statistics)
#: draw every well of :func:`page_groups`. A site's metrics come from that site's rows alone
#: (``series_compute.site_metrics``), so reading a well's tables changes only the figures that draw that well.
SINGLE_WELL_VIEWS = frozenset({"array", "identity", "extremes"})


def _page_groups_once_loaded(ctx) -> dict:
    """What :func:`page_groups` will be once the running load lands: the same rule, over the active wells that have
    a table or may still turn out to have one (listed in the folder, not read yet), rather than over the wells read
    so far. A well with no table, or one excluded on the page, is in neither."""
    st = _state(ctx)
    if st is None or st.data is None:
        return {}
    have, listed, excluded = set(st.data.wells), set(st.data.available), set(st.excluded_wells)
    wells = [w for w in active_wells(ctx) if w not in excluded
             and (w in have or (w in listed and w not in st.loaded_wells))]
    return replicate_groups(ctx, wells) if wells else {}


def _page_well_of(st, groups: dict) -> str:
    """:func:`page_well`'s rule over *groups*: the page's choice if it is drawn, else the first drawn well."""
    drawn = [w for members in groups.values() for w in members]
    return st.well if st.well in drawn else (drawn[0] if drawn else "")


def computing_shown(ctx) -> bool:
    """Whether the page covers its figure with the *Computing…* scrim: a load is running and its result can change
    what the current view draws.

    A load for another baseline, gate version or rim focus rule changes every drawn well's numbers, so it covers
    every view. A load that only reads wells added to the selection changes only the figures that will draw one of
    them: on a single-well view, when the well shown is about to change; on the others, when the drawn wells or
    their grouping are. An added well with no nanowell table, or excluded on the page, changes neither, and the
    figure stays live while it is read."""
    st = _state(ctx)
    if st is None or not st.computing or st.metrics is None:
        return False
    if st.pending_for is None or st.loaded_for is None:
        return True
    key, _wells, version = st.pending_for
    if key != st.loaded_for or version != (st.gated_for, st.focus_for):
        return True
    now, then = page_groups(ctx), _page_groups_once_loaded(ctx)
    if st.view in SINGLE_WELL_VIEWS:
        well = _page_well_of(st, now)
        return not well or _page_well_of(st, then) != well
    return {g: list(m) for g, m in now.items()} != {g: list(m) for g, m in then.items()}


def page_timepoint(ctx, well: str) -> str:
    """The timepoint the Array view shows: the page's choice if the well has it, else its first."""
    st = _state(ctx)
    tps = st.data.timepoints(well) if st is not None and st.data is not None else []
    return st.timepoint if st.timepoint in tps else (tps[0] if tps else "")


def shown_timepoint(ctx) -> tuple[list, str]:
    """The timepoints the page's timepoint control offers for the current view, in order, and the one drawn.

    The Array view shows one well, so it offers that well's timepoints and starts at its first
    (the seeding); Position and *Along x: Wells* compare wells at one timepoint, so they offer every
    timepoint and start at the latest (U13). One ``timepoint`` on the state serves all of them, so a choice
    made on one view carries to the next wherever that timepoint exists.
    """
    st = _state(ctx)
    if st is None or st.data is None:
        return [], ""
    if st.view == "array":
        well = page_well(ctx)
        return list(st.data.timepoints(well)), page_timepoint(ctx, well)
    if st.view == "identity":
        # One well's timepoint against its reference: its first not confirmed unless one is chosen.
        well = page_well(ctx)
        return list(st.data.timepoints(well)), idc.page_timepoint(st, well)
    if st.view == "extremes":
        # One well's nanowells, ranked at one of its timepoints: its latest unless one is chosen (as U13).
        tps = list(st.data.timepoints(page_well(ctx)))
        return tps, st.timepoint if st.timepoint in tps else (tps[-1] if tps else "")
    tps = list(st.data.timepoints())
    if (st.view == "distribution" and st.axis == "wells") or st.view == "statistics":
        # The figure draws the drawn wells' timepoints, so the combo offers those and names the one drawn — not
        # the dataset's latest, which the drawn wells may not have (roll-up review X17).
        have = {tp for wells in page_groups(ctx).values() for well in wells for tp in st.data.timepoints(well)}
        tps = [tp for tp in tps if tp in have] or tps
    return tps, st.timepoint if st.timepoint in tps else (tps[-1] if tps else "")


# ── the Array view ───────────────────────────────────────────────────────────
def batch_array_layers() -> ArrayLayers:
    """The layers a figure drawn without the page's own is drawn with — a Batch Export figure: the lattice map,
    with no image, since the image layers read a montage or the raw tiles per acquisition."""
    return ArrayLayers.preset("map")


def draw_array(fig, metrics, data, *, well: str, timepoint: str, metric: str, channel: str | None,
               layers: ArrayLayers | None = None, image=None, image_note: str = "", region=None, selected=(),
               note: str = "", dimmed=frozenset(), gate=None, name: str = "", sizes=None,
               look_only: bool = False) -> ArrayDrawn | None:
    """**The one composition of the Array view**, for the page and for Batch Export (through :func:`draw_view`).

    *layers* says what is drawn (the lattice map when none are given); *image* is the run montage or the tile
    store the caller holds for the well frame, *image_note* what it says about it (still reading, or why there is
    none). ``None`` when there is nothing at all to draw, and the figure then says why. *look_only* says the image is a
    plane or a projection the run did not locate the wells on (the page's Z bar): the nanowells stay where they were
    registered and their hover values are marked as the run's (``renderer.render_array``).
    """
    sizes = getattr(gate, "sizes", None) if sizes is None else sizes      # names the size classes in the label
    layers = layers or batch_array_layers()
    if not well:
        render_message(fig, "Select a well with a nanowell table.", gid="nw-array-missing")
        return None
    scene = array_scene(metrics, data, well, timepoint, metric_column(metric, channel), positions=layers.positions,
                        anchors=layers.anchor, cells=layers.cells, gate=gate)
    scene.name = name                                   # what the title calls the well (``well_name``)
    # With its hours, as the Timepoint control names it: the label alone ("t_c") read as a different timepoint.
    scene.when = timepoint_phrase(timepoint, (data.times_h or {}).get(timepoint))
    if scene.frame == "well" and image is not None and hasattr(image, "source"):
        # A plate placed from a scan pattern records no tile size; the tile store read it from the first image.
        width, height = image.source.tile_size_um
        scene.tiles = [t if t.width_um and t.height_um else replace(t, width_um=width, height_um=height)
                       for t in scene.tiles]
    in_well = scene.frame == "well"
    if not len(scene.sites) and not (in_well and ((layers.tiles and scene.tiles) or image is not None)):
        says = f"{well} at {scene.when} has {scene.no_places}, so there is nothing to draw."
        if in_well and layers.image != "off" and image_note:
            says += f" {image_note}"
        if not in_well and (layers.image != "off" or layers.tiles or layers.anchor):
            says += (" The image, the tiles and the anchor are in the well frame, not on the lattice: switch "
                     "Positions to Measured to draw them.")
        render_message(fig, says, gid="nw-array-missing")
        return None
    return render_array(fig, scene, layers, label=_label(metric, channel, data, sizes), image=image, image_note=image_note,
                        selected=selected, region=region, note=note, dimmed=dimmed, look_only=look_only)


def _array_image(ctx, st, well: str, timepoint: str) -> tuple[object, str]:
    """``(image, what to say about it)`` for the Array view's image layer at (*well*, *timepoint*): the run's
    montage, read on a worker once; or the raw tiles, held in a store whose tiles are read as the view asks."""
    kind = st.layers.image if not st.layers.lattice() else "off"
    channel = page_image_channel(st)
    if kind != "tiles" or st.tile_key != (well, timepoint, channel, st.z_view):
        st.release_tiles()                               # another well, timepoint, channel or plane, or no tiles: let them go
    if kind == "off":
        return None, ""
    if kind == "montage":
        # The run kept a phase montage only: said on the figure, so a fluorescence choice is never shown phase
        # pixels without a word (CLAUDE.md §7).
        phase_only = (f"The run montage is the phase image; choose Full resolution to see {channel}."
                      if channel else
                      "The run montage is an 8-bit picture, drawn as the run saved it; the Display range applies to "
                      "Full resolution." if display_range(ctx) is not None else "")
        if (well, timepoint) in st.montages:
            montage, why = st.montages[(well, timepoint)]
            return montage, " ".join(filter(None, [phase_only, "" if montage is not None else why]))
        # The montage is a PNG of up to 4096 px in a zip: read it on a worker, and draw it when it arrives.
        data = st.data
        _fetch(ctx, "montages", (well, timepoint), lambda: read_montage(data, well, timepoint),
               failed=lambda message: (None, f"The montage could not be read: {message}"))
        return None, " ".join(filter(None, [phase_only, "Reading the montage…"]))
    if st.tile_key is None:
        st.tile_key = (well, timepoint, channel, st.z_view)
        source, st.tile_why = fmc.montage_source(st.data, well, timepoint, channel)
        st.tile_store = fmc.TileStore(source, st.z_view, data=st.data) if source is not None else None
        if source is not None:
            _load_tiles(ctx, [t.tile for t in source.tiles], level=None)
    store = st.tile_store
    if store is None:
        return None, st.tile_why
    store.display = display_range(ctx)
    source, failed = store.source, dict(store.failed)
    total, read = len(source.tiles), store.loaded()
    said = [f"Full resolution, {channel or 'phase'}, from the raw tiles in {source.archive.name}"
            + (f", on the display range {store.display[0]:.4g} to {store.display[1]:.4g}."
               if store.display is not None else ".")]
    z_said = z_sentence(st.data, channel)
    if z_said:
        said.append(z_said)
    if zbc.looking(st):
        said.append(f"{zbc.chip(st, channel)}.")           # the picture says it is a look, in the figure the page saves too
    if read + len(failed) < total:
        said.append(f"Reading tiles: {read} of {total}…")
    placed = {str(t.get("tile")) for t in ((st.data.grids.get(well) or {}).get(timepoint) or {}).get("tiles") or []}
    unfound = sorted(placed - {t.tile for t in source.tiles})
    if unfound:
        said.append(f"{len(unfound)} tile(s) have no image in {source.archive.name} and are not drawn: "
                    f"{', '.join(unfound)}.")
    if failed:
        said.append(f"{len(failed)} tile(s) could not be read and are not drawn: "
                    + "; ".join(f"{tile} ({why})" for tile, why in sorted(failed.items())))
    return store, " ".join(said)


def _want_tiles(ctx, wanted) -> None:
    """Read what the view asked for, once: a read already on its way is not sent again."""
    st = _state(ctx)
    by_level: dict = {}
    for tile, level in set(wanted) - st.tile_pending:
        by_level.setdefault(level, []).append(tile)
    for level, names in by_level.items():
        _load_tiles(ctx, sorted(names), level=level)


def _load_tiles(ctx, names, *, level) -> None:
    """Read *names* into the tile store on a worker — their coarse levels, and *level* when it is finer — and
    draw again when they arrive. A store moved away from since (another well, timepoint or dataset) is cancelled
    at its next tile, and its result delivers to nothing."""
    st = _state(ctx)
    store = st.tile_store
    if store is None:
        return
    keys = {(name, level) for name in names}
    st.tile_pending |= keys
    total = len(names)

    def job(reporter):
        for k, name in enumerate(names, 1):
            store.load([name], level=level)
            reporter.progress(k, total)
        return names

    def done(_names) -> None:
        if st.tile_store is store:
            st.tile_pending -= keys
            redraw(ctx)

    def failed(message) -> None:
        log.warning("Nanowells: tiles of %s could not be read: %s", store.source.well, message)
        if st.tile_store is store:
            st.tile_pending -= keys
            st.tile_why = f"Some tiles could not be read: {message}"
            redraw(ctx)

    def progress(done_count, of) -> None:
        # The first read of a whole well says how far it has got, a tenth at a time.
        if level is None and st.tile_store is store and done_count < of and done_count % max(of // 10, 1) == 0:
            redraw(ctx)

    st.tile_bridges = st.tile_bridges[-8:] + [_reader(st)(job, on_done=done, on_failed=failed, on_progress=progress)]


# ── the Array view's layers ──────────────────────────────────────────────────
#: Said on the figure while the *Overlays* button hides the coloured layers, so a view with no nanowells drawn
#: cannot be mistaken for a timepoint that has none (CLAUDE.md §7: degraded output must say so).
OVERLAYS_HIDDEN_NOTE = "Overlays hidden — press Overlays to show the nanowells, tiles, anchor and cells again."


def drawn_layers(st) -> ArrayLayers:
    """The layers the Array view draws: the ones switched on, less the coloured overlays while *Overlays* hides
    them."""
    return st.layers.without_overlays() if st.overlays_hidden else st.layers


def set_overlays(ctx, shown: bool) -> None:
    """*Overlays*: take every coloured layer off the Array view at once, or put back exactly the ones that were on."""
    st = _state(ctx)
    if st is None or st.overlays_hidden == (not shown):
        return
    st.overlays_hidden = not shown
    if st.overlays_hidden:
        st.anchor_mode = False                       # an anchor click with the anchor not drawn would land unseen
    _call(ctx, "_nw_refresh_controls")
    redraw(ctx)


def set_layer(ctx, name: str, value) -> None:
    """Turn one of the Array view's layers on or off, or choose its image, positions or colouring."""
    set_layers(ctx, {name: value})


def set_layers(ctx, changes: dict) -> None:
    """Set several of the Array view's layers as one change — *All* / *None* on the Layers page — with one save, one
    refresh of the page's controls and one redraw, and nothing at all when no layer changes. Each entry is checked as
    :func:`set_layer` checks it, and one it refuses is left out."""
    st = _state(ctx)
    if st is None:
        return
    allowed = {"image": IMAGES, "positions": POSITIONS, "colour": COLOURINGS}
    changed = False
    for name, value in changes.items():
        if (name in allowed and value not in allowed[name]) or (
                name not in allowed and name not in LAYER_SWITCHES) or getattr(st.layers, name) == value:
            continue
        setattr(st.layers, name, value if name in allowed else bool(value))
        if name == "positions" or (name == "anchor" and not value):
            st.anchor_mode = False
        changed = True
    if not changed:
        return
    _save_soon(ctx)
    _call(ctx, "_nw_refresh_controls")
    redraw(ctx)


def apply_array_preset(ctx, name: str) -> None:
    """Set every layer at once to one of the views the Array view replaced (``ArrayLayers.preset``)."""
    st = _state(ctx)
    if st is None or name not in ArrayLayers.PRESETS:
        return
    # The footer's Notes switch is how much the reader wants to read, not part of what a preset draws: kept.
    st.layers = replace(ArrayLayers.preset(name), notes=st.layers.notes)
    st.region, st.anchor_mode = None, False
    _save_soon(ctx)
    _call(ctx, "_nw_refresh_controls")
    redraw(ctx)


def array_fit(ctx) -> None:
    """Show everything drawn."""
    st = _state(ctx)
    if st is not None:
        st.region = None
        redraw(ctx)


def array_um_per_px(ctx) -> float | None:
    """The image's own pixel size, for *1:1*: the raw tiles' or the run montage's; ``None`` without an image."""
    st = _state(ctx)
    drawn = st.drawn if st is not None else None
    if drawn is None or drawn.frame != "well":
        return None
    if st.layers.image == "tiles" and st.tile_store is not None:
        return st.tile_store.source.pixel_size_um
    montage = st.montages.get((page_well(ctx), page_timepoint(ctx, page_well(ctx))), (None, ""))[0]
    return montage.um_per_px if st.layers.image == "montage" and montage is not None else None


def array_one_to_one(ctx) -> None:
    """One image pixel per figure pixel, about the centre of the view."""
    st, um = _state(ctx), array_um_per_px(ctx)
    if um is None or st.drawn is None:
        return
    st.region = one_to_one(st.drawn.region, *st.drawn.size_px, um)
    redraw(ctx)


#: A press that moves less than this many pixels before it is released is a click, not a drag.
CLICK_SLOP_PX = 4


def array_zoom_factor(drawn) -> float | None:
    """How far the Array view is zoomed against *Fit* (1 is fitted, 2 shows half the width); ``None`` with
    nothing drawn."""
    if drawn is None or drawn.fit is None or drawn.region is None:
        return None
    width = drawn.region[2] - drawn.region[0]
    return (drawn.fit[2] - drawn.fit[0]) / width if width > 0 else None


def _zoom_to(ctx, st, factor: float, at_um) -> None:
    """Zoom the drawn view by *factor* (under 1 zooms in) about *at_um*, within the zoom limits, and draw it."""
    drawn = st.drawn
    # A view already past a limit (a refit to a new axes shape can put it there) is not stepped further past it;
    # otherwise the step is shortened to land on the limit (``zoom_compute.held_factor``).
    factor = held_factor(array_zoom_factor(drawn), factor)
    if factor == 1.0:
        return
    st.region = fmc.zoom_region(drawn.region, factor, at_um)
    redraw(ctx)


#: A double-clicked nanowell fills the view's shorter side with this much room around it (1 is edge to edge).
FOCUS_MARGIN = 1.25


def nanowell_at(drawn, x_um: float, y_um: float, slop_um: float) -> int | None:
    """The index of the nanowell under the well-frame point, in *drawn*'s scene: the one whose disc holds it, or
    the nearest within *slop_um* of its rim; ``None`` on empty space. Found whether or not the nanowells are drawn,
    so a double-click works with the overlays hidden."""
    sites = getattr(drawn, "sites", None)
    if sites is None or not len(sites.x):
        return None
    gap = np.hypot(np.asarray(sites.x) - x_um, np.asarray(sites.y) - y_um) - np.asarray(sites.radius)
    k = int(np.argmin(gap))
    return k if gap[k] <= slop_um else None


def focus_nanowell_at(ctx, event) -> None:
    """A double-click on the Array view: centre the nanowell under it, zoom until it fills the view, and select it
    so its site detail opens. On empty space it does nothing."""
    st = _state(ctx)
    drawn = st.drawn if st is not None else None
    if drawn is None or drawn.region is None or event.inaxes is not drawn.ax or event.xdata is None:
        return
    slop = CLICK_RADIUS_PX * (drawn.region[2] - drawn.region[0]) / max(drawn.size_px[0], 1)
    k = nanowell_at(drawn, event.xdata, event.ydata, slop)
    if k is None:
        return
    sites = drawn.sites
    _centre_array_on(st, sites, k)
    site = sites.sites[k]
    if site[1] is not None and site[2] is not None:
        _select(ctx, site)                                       # redraws, at the new region
    else:
        redraw(ctx)                                              # an unaddressed nanowell cannot be selected


def _centre_array_on(st, sites, k: int) -> None:
    """Zoom the Array view onto nanowell *k* of *sites* (``ArraySites``): centred, filling the view."""
    x, y, half = float(sites.x[k]), float(sites.y[k]), float(sites.radius[k]) * FOCUS_MARGIN
    st.region = (x - half, y - half, x + half, y + half)        # widened to the axes' shape when drawn


def _centre_array_goto(st, drawn) -> bool:
    """Zoom onto the nanowell the *Nanowell* box asked for (``st.array_goto``) once *drawn* holds it; whether the
    region moved, so the caller draws it again there. The request is spent either way: an address the well's scene
    does not hold leaves the view as it is."""
    target, st.array_goto = st.array_goto, None
    sites = getattr(drawn, "sites", None)
    if target is None or sites is None:
        return False
    for k, site in enumerate(sites.sites):
        if tuple(site) == tuple(target):
            _centre_array_on(st, sites, k)
            return True
    return False


def on_canvas_resized(ctx) -> None:
    """The page's canvas settled at a new size: redraw the Array view if its axes no longer have the size its region
    was fitted to, the Identity view's Diagnostics if its figure is no longer the size it was laid out for
    (``_identity_controller.needs_relayout``), and any other view whose figure is no longer the width its captions
    were broken for. Without it the view kept the old fit — a resize squashed every nanowell into an oval, and a draw
    made while the canvas was still being laid out (a few pixels tall) showed one flattened row of the array.

    A canvas no longer on screen is left alone. The re-fit fires a moment after the resize, and by then the page may
    have been closed: a redraw there queues matplotlib's deferred draw, which then runs on a canvas already deleted
    (``RuntimeError: Internal C++ object (FigureCanvasQTAgg) already deleted``). A hidden canvas has nothing to re-fit
    for; showing it again resizes it, which re-fits it then."""
    st = _state(ctx)
    canvas = ctx.widgets.get_or_none("_nw_canvas")
    if st is None or canvas is None or not canvas.isVisible():
        return
    if st.view == "identity":                          # Diagnostics is laid out for the figure's size: lay it out again
        if idc.needs_relayout(st.identity_drawn, ctx.widgets.get_or_none("_nw_fig")):
            redraw(ctx)
        return
    fig = ctx.widgets.get_or_none("_nw_fig")
    if st.view == "statistics" and rc.needs_relayout(fig):
        redraw(ctx)                                    # the rare page grew its canvas, or the window changed width
        return
    drawn = st.drawn
    if st.view != "array" or drawn is None or drawn.ax is None or drawn.ax.figure is None:
        # Every other view writes captions broken to the figure's width (``renderer._wrapped_to_figure``,
        # ``_statistics_render``). A figure drawn while the page was wider — before Controls docked beside it on
        # an unfolded phone, before a side panel opened — keeps lines broken for that width, which then run off
        # the canvas. Only the width counts: a height change breaks no line, and the rare page changes its own.
        made_for = getattr(fig, "_aw_nw_drawn_width", None)
        if fig is not None and made_for is not None and made_for != round(fig.get_figwidth(), 2):
            redraw(ctx)
        return
    box = drawn.ax.get_window_extent()
    if (max(int(round(box.width)), 1), max(int(round(box.height)), 1)) != tuple(drawn.size_px):
        redraw(ctx)


def array_zoom(ctx, factor: float) -> None:
    """*−* / *+*: zoom the Array view by *factor* about the centre of what it shows."""
    st = _state(ctx)
    drawn = st.drawn if st is not None and st.view == "array" else None
    if drawn is None or drawn.region is None:
        return
    x0, y0, x1, y1 = drawn.region
    _zoom_to(ctx, st, factor, ((x0 + x1) / 2, (y0 + y1) / 2))


def _array_press(st, event) -> None:
    drawn = st.drawn
    if drawn is None or event.button != 1 or event.inaxes is not drawn.ax:
        return
    ax = drawn.ax
    st.press = (event.x, event.y, ax.get_xlim(), ax.get_ylim(), ax.transData.inverted().frozen())


def set_identity_colour(ctx, colour: str) -> None:
    """Choose what the Identity view's Distance map colours by (``state.IDENTITY_COLOURS``); kept with the page's
    settings."""
    st = _state(ctx)
    if st is None or colour not in IDENTITY_COLOURS or st.identity_colour == colour:
        return
    st.identity_colour = colour
    _save_soon(ctx)
    _call(ctx, "_nw_refresh_controls")
    redraw(ctx)


def set_identity_focus(ctx, text: str) -> None:
    """Go to the nanowell *text* names on the Identity view (``q,r`` or a ring label; ``""``: none,
    ``identity_focus_compute``): forget the kept zoom so the redraw centres on it, and mark it on every mode."""
    st = _state(ctx)
    text = (text or "").strip()
    if st is None or (text == st.identity_focus and not text):
        return
    st.identity_focus = text
    st.identity_zoom, st.identity_zoom_for = {}, None
    _call(ctx, "_nw_refresh_controls")
    redraw(ctx)


def set_identity_mode(ctx, mode: str) -> None:
    """Choose what the Identity view shows (``state.IDENTITY_MODES``); kept with the page's settings."""
    st = _state(ctx)
    if st is None or mode not in IDENTITY_MODES or st.identity_mode == mode:
        return
    st.identity_mode = mode
    _save_soon(ctx)
    _call(ctx, "_nw_refresh_controls")
    redraw(ctx)


def on_motion(ctx, event) -> None:
    """A drag on the Array view pans it; the pixels follow at once and the image is drawn again on release. On the
    Identity view a drag pans the panel pressed, and on *Side by side* the pointer lights the address under it."""
    st = _state(ctx)
    if st is not None and st.view == "qc":
        qcc.on_motion(ctx, event)
        return
    if st is not None and st.view == "identity":
        idc.on_motion(ctx, event)
        return
    if st is not None and st.view == "distribution":
        wnc.on_motion(ctx, st, event)
        return
    if st is not None and st.press is None and st.view == "array":
        _array_hover(ctx, st, event)
        return
    if st is None or st.press is None or st.view != "array" or st.drawn is None or event.x is None:
        return
    _array_hover(ctx, st, None)                          # a drag hides the card: it would trail the pan
    x, y, xlim, ylim, inverse = st.press
    (px, py), (cx, cy) = inverse.transform((x, y)), inverse.transform((event.x, event.y))
    st.drawn.ax.set_xlim(xlim[0] + px - cx, xlim[1] + px - cx)
    st.drawn.ax.set_ylim(ylim[0] + py - cy, ylim[1] + py - cy)
    canvas = ctx.widgets.get_or_none("_nw_canvas")
    if canvas is not None:
        canvas.draw_idle()


def _array_hover(ctx, st, event) -> None:
    """The card for the nanowell under the pointer on the Array view, as a tooltip (``array_hover_compute``): its
    address, state, the shown value or why it has none, counts, fluorescence, fold changes, rim focus, identity and
    place — once the pointer has rested on the nanowell for a second (``_nw_hover_tip``, a
    ``widgets.delayed_tooltip.DelayedToolTip``). Hidden off the nanowells, while dragging (*event* ``None``), and off
    the array's axes."""
    tip = ctx.widgets.get_or_none("_nw_hover_tip")
    if tip is None:
        return
    drawn = st.drawn
    scene = getattr(drawn, "scene", None)
    k = None
    if event is not None and scene is not None and event.inaxes is drawn.ax and event.xdata is not None:
        k = ahc.site_at(scene.sites, event.xdata, event.ydata)
    if k is None:
        tip.clear()
        return
    if drawn.rows is None:
        drawn.rows = ahc.rows_by_address(st.metrics, scene.well, scene.timepoint)
    site = scene.sites.sites[k]
    row = ahc.row_for(drawn.rows, site, scene.sites.x[k], scene.sites.y[k])
    text = ahc.hover_text(row, site, timepoint=scene.timepoint,
                          value=scene.sites.values[k], label=drawn.label,
                          why=scene.why.get((site[1], site[2]), ""), channels=list(st.data.channels),
                          rule=st.rim_focus_rule(), name=scene.name, state=str(scene.sites.state[k]),
                          sizes=getattr(getattr(st, "gate", None), "sizes", None),
                          prefix=ahc.MEASURED_PREFIX if drawn.look_only else "")
    tip.point((scene.well, scene.timepoint, tuple(site)), text)


def on_release(ctx, event) -> None:
    """The end of a press on the Array view: a drag keeps where it panned to; a click sets the anchor (with *Set
    anchor* on) or selects the nanowell under it, as on the Distribution figure. Nothing while the toolbar's Pan or
    Zoom owns the press (:func:`toolbar_owns`)."""
    if toolbar_owns(event):
        return
    st = _state(ctx)
    if st is not None and st.view == "identity":
        idc.on_release(ctx, event)
        return
    if st is not None and st.view == "distribution":
        wnc.on_release(ctx, st, event)
        return
    press = st.press if st is not None else None
    if press is None:
        return
    st.press = None
    if st.view != "array" or st.drawn is None or event.button != 1:
        return
    x, y, _xlim, _ylim, inverse = press
    ex, ey = (x, y) if event.x is None else (event.x, event.y)
    if abs(ex - x) + abs(ey - y) > CLICK_SLOP_PX:
        (x0, x1), (y1, y0) = st.drawn.ax.get_xlim(), st.drawn.ax.get_ylim()
        st.region = (x0, y0, x1, y1)
        redraw(ctx)
        return
    if st.anchor_mode and st.drawn.frame == "well":
        set_anchor_at(ctx, *inverse.transform((x, y)))
        return
    _select(ctx, st.hits.nearest(st.drawn.ax, x, y, CLICK_RADIUS_PX) if st.hits is not None else None)


def on_scroll(ctx, event) -> None:
    """The wheel zooms the Array view about the pointer — or about the view's centre when the pointer is on the
    figure but off the image (the colour bar, the footer). Over VNC from a phone a two-finger swipe arrives as the
    wheel, at wherever the remote pointer was last left, which is often not over the image."""
    st = _state(ctx)
    if st is not None and st.view == "identity":
        idc.on_scroll(ctx, event)                # every Identity sub-view zooms its own panels
        return
    scrub = ctx.widgets.get_or_none("_nw_z_scrub")
    if st is not None and st.view == "array" and callable(scrub) and scrub(event):
        return                                   # Shift + wheel steps a plane; the plain wheel zooms
    drawn = st.drawn if st is not None and st.view == "array" else None
    steps = notches(event)
    if drawn is None or drawn.region is None or not steps:
        return
    if event.inaxes is drawn.ax and event.xdata is not None:
        at = (event.xdata, event.ydata)
    else:
        x0, y0, x1, y1 = drawn.region
        at = ((x0 + x1) / 2, (y0 + y1) / 2)
    _zoom_to(ctx, st, WHEEL_STEP ** steps, at)


# ── the anchor ───────────────────────────────────────────────────────────────
def anchor_controls(ctx) -> tuple[bool, bool, bool]:
    """Whether *Set anchor*, *Clear anchor* and *Re-run anchored wells…* can do anything now: an anchor is set only
    in the well frame, with the anchor layer on, where it can change the result (``ANCHORABLE``)."""
    st = _state(ctx)
    if st is None or st.data is None or st.view != "array":
        return False, False, False
    well = page_well(ctx)
    timepoint = page_timepoint(ctx, well)
    status = ((st.data.grids.get(well) or {}).get(timepoint) or {}).get("status")
    can = (bool(well) and drawn_layers(st).anchor and not st.layers.lattice() and fmc.anchors_file(st.data) is not None
           and status in fmc.ANCHORABLE)
    anchor, _problem = fmc.read_well_anchor(st.data, well, timepoint) if can else (None, "")
    return can, can and anchor is not None, bool(fmc.wells_to_rerun(st.data))


def anchor_unavailable_reason(ctx) -> str | None:
    """Why *Set anchor* is greyed, as its tooltip says it — the first clause of :func:`anchor_controls`'s
    predicate that fails — or ``None`` when an anchor can be set here."""
    st = _state(ctx)
    if st is None or st.data is None or st.view != "array" or not page_well(ctx):
        return "No well is drawn."
    if st.layers.lattice():
        return "Choose Positions ▸ Measured: an anchor is set in the well frame."
    if not drawn_layers(st).anchor:
        return "Turn on Layers ▸ Anchor and Show overlays."
    if fmc.anchors_file(st.data) is None:
        return "This dataset has no in/ folder to save an anchor beside."
    well = page_well(ctx)
    status = ((st.data.grids.get(well) or {}).get(page_timepoint(ctx, well)) or {}).get("status")
    if status not in fmc.ANCHORABLE:
        return ("An anchor cannot change this timepoint: the run found no lattice to address "
                f"({status or 'no status'}).")
    return None


def set_anchor_mode(ctx, on: bool) -> None:
    """*Set anchor*: while on, a click on the Array view anchors the well there; a drag still pans."""
    st = _state(ctx)
    if st is not None:
        st.anchor_mode = bool(on) and anchor_controls(ctx)[0]
        _call(ctx, "_nw_refresh_controls")


def open_for_anchor(ctx, well: str, timepoint: str, *, zoom: float | None = None, arm: bool = True,
                    at: tuple | None = None) -> bool:
    """The ``nanowell.open_anchor`` service: show *well* at *timepoint* on the Array view, ready for *Set anchor*.

    QC Triage and Home's health card offer it for a timepoint the run left unaddressed. The well is added to the
    plate selection (never replacing it) so the page draws it; the view, well and timepoint are chosen; the anchor
    layer is turned on in the well frame with the overlays shown, since an anchor is set only there; and the page
    is brought forward. *Set anchor* itself waits for the well's tables (:func:`_apply_pending_anchor`), because
    whether the timepoint can take an anchor is read from its grid record. With *zoom* the view opens that many
    times *Fit* about the centre of the whole-well montage (``full_montage_compute.CentreZoom``) rather than
    fitted: the anchor queue's way in; with *at* as well (a well-frame point) about that point instead — where the
    *Resolve* walk's hint says the square is. Returns whether the page was shown."""
    st = _state(ctx)
    notebook = getattr(ctx.window, "_notebook", None)
    if st is None or notebook is None or not well:
        return False
    selected = set(ctx.state.selection.selected_wells)
    if well not in selected:
        from review.core.selection_controller import set_selected_wells
        set_selected_wells(ctx, selected | {well})
    st.view, st.well, st.timepoint = "array", well, timepoint or ""
    if not st.layers.anchor or st.layers.lattice():
        st.layers = replace(st.layers, anchor=True, positions="measured" if st.layers.lattice() else
                            st.layers.positions)
    st.overlays_hidden, st.region, st.array_message = False, None, ""
    st.anchor_pending = (well, timepoint or "")
    st.anchor_zoom = fmc.CentreZoom(float(zoom), tuple(at) if at is not None else None) if zoom else None
    st.anchor_arm = bool(arm)
    _save_soon(ctx)
    if not notebook.setCurrentByName("Nanowells"):
        st.anchor_pending = st.anchor_zoom = None
        return False
    if ctx.widgets.get_or_none("_nw_canvas") is not None:
        ensure_loaded(ctx)
        _apply_pending_anchor(ctx)
        _call(ctx, "_nw_refresh_controls")
        redraw(ctx)
    return True


def _apply_pending_anchor(ctx) -> None:
    """Turn *Set anchor* on for the timepoint :func:`open_for_anchor` was asked for, once its tables are loaded.

    When the shown timepoint cannot take an anchor (its grid status is not one an anchor changes, the anchors file
    has no place, the well is not drawn), the figure says why rather than leaving the button silently off."""
    st = _state(ctx)
    if st is None or st.anchor_pending is None or st.data is None or st.computing:
        return
    well, timepoint = st.anchor_pending
    zoom, st.anchor_pending, st.anchor_zoom = st.anchor_zoom, None, None
    if page_well(ctx) != well:
        st.array_message = (f"{well} is not among the wells this page draws (a hidden set or a group-by variable "
                            "may leave it out), so its anchor cannot be set here.")
        return
    if zoom:
        # Set only now that the page draws this well: a draw before its tables landed showed another well, and the
        # change of well refits the view. ``region_for`` is stamped so the next draw keeps it.
        region = zoom if isinstance(zoom, fmc.CentreZoom) else fmc.CentreZoom(float(zoom))
        st.region, st.region_for = region, (well, st.layers.positions)
    if not st.anchor_arm:
        st.anchor_mode = False                           # opened to look at: a click must not drop an anchor
        return
    if anchor_controls(ctx)[0]:
        st.anchor_mode = True
        return
    status = ((st.data.grids.get(well) or {}).get(page_timepoint(ctx, well)) or {}).get("status") or "no status"
    st.array_message = (f"{well} at {page_timepoint(ctx, well)} is {status.replace('_', ' ')}: an anchor set by hand "
                        "cannot change that, so Set anchor is off.")


def _anchor_change(ctx, change, failure: str) -> tuple[str, str] | None:
    """Apply *change* to the shown well and timepoint's anchor; the ``(well, timepoint)`` changed, or ``None`` when
    nothing was (no anchors file, or it could not be written — said on the figure)."""
    from util.nanowell_anchors import AnchorsFileError

    st = _state(ctx)
    path = fmc.anchors_file(st.data) if st is not None and st.data is not None else None
    if path is None:
        return None
    well = page_well(ctx)
    timepoint = page_timepoint(ctx, well)
    changed = None
    try:
        change(path, well, timepoint)
        st.array_message, changed = "", (well, timepoint)
    except (AnchorsFileError, OSError) as exc:
        st.array_message = f"{failure}: {exc}"
    _call(ctx, "_nw_refresh_controls")
    redraw(ctx)
    return changed


def set_anchor_at(ctx, x_um: float, y_um: float, made_by: str | None = None) -> None:
    """Anchor the shown well at the shown timepoint at the well-frame point clicked (``in/nanowell_anchors.json``):
    the run snaps it to the nearest nanowell, so it need only land on the central square. *made_by* marks an agent's."""
    from util.nanowell_anchors import set_anchor

    changed = _anchor_change(ctx, lambda path, well, tp: set_anchor(path, well, tp, (float(x_um), float(y_um)), made_by),
                             "The anchor could not be saved")
    if changed is not None:
        aq.anchor_set(ctx, *changed)                 # the Resolve walk, when walking, moves on to the next


def clear_anchor(ctx) -> None:
    from util.nanowell_anchors import clear_anchor as clear

    _anchor_change(ctx, clear, "The anchor could not be removed")


def rerun_anchored(ctx) -> bool:
    """Open Analyze on this dataset limited to the wells whose anchors changed since their last run
    (:func:`full_montage_compute.wells_to_rerun`), each forced so every timepoint is located again with its anchor
    (Incremental off: every well is forced anyway, and a remote nanowell run refuses it). A well anchored in an
    earlier round whose anchors that round's run already used is not run again."""
    from review.core.analyze_handoff import open_in_analyze

    st = _state(ctx)
    wells = fmc.wells_to_rerun(st.data) if st is not None and st.data is not None else []
    if wells and open_in_analyze(ctx, force_wells=wells, only_wells=wells, incremental=False):
        return True
    if st is not None:
        text = "Analyze could not be opened on this dataset from here."
        if st.view == "qc":
            st.qc_message = text
        else:
            st.array_message = text
        redraw(ctx)
    return False


# ── the Extremes view ───────────────────────────────────────────────────────
def _draw_extremes(ctx, st, fig, canvas, *, metric: str, channel: str | None, well: str, note: str) -> None:
    """The Extremes view on the page (:func:`compose_extremes`)."""
    from review.core.plot_style import apply_export_style_to_current

    st.hits, st.drawn = None, None                       # no dots to hit and nothing to zoom: rows are clicked
    compose_extremes(ctx, st, fig, st.metrics, page_subset(ctx, st), page_subset_label(st), metric=metric, channel=channel,
                     well=well, note=note)
    apply_export_style_to_current(ctx, fig, canvas)
    canvas.draw_idle()
    redraw_detail(ctx)


def compose_extremes(ctx, st, fig, metrics, subset: ss.Subset, subset_label: str, *, metric: str, channel: str | None,
                     well: str, note: str) -> ec.ExtremesModel | None:
    """*well*'s *N* largest and *N* smallest fold changes at the page's timepoint, each a row of crops over
    every timepoint (``extremes_compute``, ``renderer.render_extremes``), drawn into *fig* from *metrics*; the model, or
    ``None`` when *subset* keeps no nanowell. The crops of the nanowells not yet cut
    are read on a worker, all in one pass, into ``st.crops`` — the store the site detail reads, so a row clicked
    opens its detail with nothing more to cut."""
    timepoint = shown_timepoint(ctx)[1]
    column = metric_column(metric, channel)
    metrics, filtered = ss.apply(metrics, subset, st.baseline, [well], st.data)
    sizes = getattr(st.gate, "sizes", None)
    if filtered is not None and filtered.kept == 0:
        render_message(fig, _named(ss.empty_text(filtered), sizes), gid="nw-start-empty")
        stamp_subset(fig, _named(subset_label, sizes))
        return None
    if filtered is not None:
        note = " ".join(filter(None, [_named(ss.note(filtered), sizes), note]))
    model = ec.extremes(metrics, well, timepoint, column, st.extremes_n, st.data.channels)
    model.name = well_caption(ctx, well)
    missing = tuple(sorted(site for site in model.sites() if site not in st.crops))
    image_channel = page_image_channel(st)
    if missing:
        data, every, view = st.data, st.metrics, st.z_view

        def deliver(found) -> None:
            st.crops.update(found)

        _fetch(ctx, "extreme_crops", missing,
               lambda: crops_for_sites(data, every, missing, channel=image_channel, view=view),
               failed=lambda message: {site: {"": Crop(None, "", f"The crops could not be cut: {message}")}
                                       for site in missing},
               deliver=deliver)
    shown = {site: gated_crops(st, site, st.crops[site]) for site in model.sites() if site in st.crops}
    st.extreme_axes = render_extremes(fig, model, shown,
                                      label=_label(metric, channel, st.data),
                                      note=" ".join(filter(None, [note, crop_z_sentence(st, image_channel, shown)])),
                                      cells=st.crop_cells, image_channel=image_channel, numbers=st.crop_metrics,
                                      display_range=display_range(ctx),
                                      timepoints=extremes_columns(model.timepoints, model.timepoint, st.extremes_tps),
                                      metrics=crop_metrics(st, model.sites(), channel), tp_names=timepoint_names(st))
    stamp_subset(fig, _named(subset_label, sizes))
    return model


def extremes_columns(timepoints, ranked: str, chosen) -> list:
    """The timepoints the Extremes montage shows, in the well's order: those *chosen* (every one when none is), and
    always the ranking timepoint *ranked*, which orders the rows."""
    chosen = set(chosen or ())
    return [tp for tp in timepoints if not chosen or tp in chosen or tp == ranked]


def crop_metrics(st, sites, channel, *, focus: bool = False) -> dict:
    """``site -> {timepoint: [caption lines]}``: each nanowell's computed measurements at each timepoint, for the
    captions under its crops (``series_compute.crop_metric_lines``), its count split by the page's size classes when
    Cell Gating sets them; with *focus*, its rim focus as a share of the
    well's sharpest at the end (``series_compute.rim_focus_text``) — the pop-out's, where a crop has the room."""
    out: dict = {}
    if st.metrics is None:
        return out
    sizes = getattr(getattr(st, "gate", None), "sizes", None)
    for site in sites:
        well, q, r = site
        frame = site_series(st.metrics, well, q, r)
        out[tuple(site)] = {str(row["timepoint"]): crop_metric_lines(row, channel, sizes)
                            + ([text] if focus and (text := rim_focus_text(row)) else [])
                            for row in frame.to_dict("records")}
    return out


def set_extremes_timepoints(ctx, timepoints) -> None:
    """Show these timepoints as the Extremes montage's columns (every one when empty)."""
    st = _state(ctx)
    if st is None:
        return
    st.extremes_tps = [str(tp) for tp in timepoints]
    _save_soon(ctx)
    redraw(ctx)


def crops_site(st) -> tuple | None:
    """The nanowell whose crops the detail's strip and the pop-out show: the first selected one with a series, the
    one the site detail leads with (:func:`redraw_detail`); ``None`` when no selected nanowell has one."""
    if st is None or st.metrics is None:
        return None
    for well, q, r in st.selected_sites:
        if len(site_series(st.metrics, well, q, r)):
            return (well, q, r)
    return None


def pop_out_crops(ctx) -> None:
    """**Pop out**: open (or bring forward) the window that shows the selected nanowell's crops at every timepoint,
    large, and draw it. The window follows the selection until it is closed; the page's own view is untouched. The
    button belongs to the selected nanowell's detail, so the window opens on that nanowell even when it was last left
    showing the Distribution window."""
    show_selected_in_popout(ctx)
    _save_soon(ctx)
    _call(ctx, "_nw_open_popout")
    draw_popout(ctx)


def go_to_site_in_blink(ctx) -> None:
    """**Go to nanowell**: show the nanowell whose crops are shown (:func:`crops_site`) on the Identity view's Blink,
    in its well, zoomed onto it (``identity_focus_compute``) — at the page's timepoint when the well has it, else the
    one the view opens on."""
    st = _state(ctx)
    site = crops_site(st)
    if site is None:
        ctx.notify.set_status("Select a nanowell first: Go to nanowell shows the selected one on Identity ▸ Blink.")
        return
    well, q, r = site
    st.view, st.well, st.identity_mode = "identity", well, "blink"
    st.identity_focus = f"{int(q)},{int(r)}"
    st.identity_zoom, st.identity_zoom_for = {}, None
    _save_soon(ctx)
    _call(ctx, "_nw_refresh_controls")
    redraw(ctx)


def draw_popout(ctx) -> None:
    """Draw the pop-out window's crops, when it is open: the first selected nanowell over the timepoints chosen, in
    the page's image channel and each channel added beside it, on the grid chosen
    (``renderer.render_crop_grid``) — or a sentence saying a nanowell has to be selected."""
    st = _state(ctx)
    window = ctx.widgets.get_or_none("_nw_popout")
    fig, canvas = ctx.widgets.get_or_none("_nw_popout_fig"), ctx.widgets.get_or_none("_nw_popout_canvas")
    if st is None or window is None or fig is None or canvas is None or not window.isVisible():
        return
    if st.popout_source in ("window", "responders"):
        (wnc.draw_window_popout if st.popout_source == "window" else rc.draw_flagged_popout)(ctx, st, fig)
        canvas.draw_idle()
        return
    st.popout_hits, st.popout_tiles = {}, []
    site = crops_site(st)
    if site is None:
        render_message(fig, "Select a nanowell on the plot to see its crops here.", gid="nw-popout-empty")
    elif st.popout_tps_none:
        render_message(fig, NO_TIMEPOINTS_SAID, gid="nw-popout-no-timepoints")
    else:
        image_channel = page_image_channel(st)
        if site not in st.crops:
            data, metrics, view = st.data, st.metrics, st.z_view
            _fetch(ctx, "crops", site, lambda: site_crops(data, metrics, site, channel=image_channel, view=view),
                   failed=lambda message: {"": Crop(None, "", f"The crops could not be cut: {message}")})
        render_crop_grid(fig, gated_crops(st, site, st.crops.get(site)), site, cells=st.crop_cells,
                         metrics=(crop_metrics(st, [site], page_channel(ctx), focus=True).get(site)
                                  if st.crop_metrics else None),
                         image_channel=image_channel, display_range=display_range(ctx), labels=st.popout_labels,
                         more=_popout_more(ctx, st, site), timepoints=st.popout_tps, grid=st.popout_grid,
                         cols=st.popout_cols,
                         tp_names={tp: timepoint_phrase(tp, h) for tp, h in (st.data.times_h or {}).items()})
    canvas.draw_idle()


#: How many nanowell-and-channel crop sets the pop-out keeps of the channels added beside the page's own.
POPOUT_CROPS_KEPT = 24


def popout_channels(st) -> list:
    """The channels the pop-out draws: the page's image channel, then each one added beside it that the dataset has
    (``crop_grid_compute.shown_channels``)."""
    available = [""] + list(getattr(st.data, "image_channels", None) or []) if st is not None and st.data else [""]
    return shown_channels(page_image_channel(st), st.popout_channels if st is not None else [], available)


def _popout_more(ctx, st, site) -> list:
    """``(channel, crops or None, display_range)`` for each channel the pop-out draws beside the page's image
    channel; a channel's crops not yet cut are read on a worker, and ``None`` until they arrive."""
    out = []
    data, metrics, view = st.data, st.metrics, st.z_view
    for channel in popout_channels(st)[1:]:
        key = (tuple(site), channel)
        if key not in st.popout_crops:
            _fetch(ctx, "popout_crops", key,
                   lambda channel=channel: site_crops(data, metrics, site, channel=channel, view=view),
                   failed=lambda message: {"": Crop(None, "", f"The crops could not be cut: {message}")})
        out.append((channel, gated_crops(st, site, st.popout_crops.get(key)),
                    st.display_ranges.get(channel_display_key(st, channel))))
    return out


#: What the pop-out says, in place of a figure, under **Timepoints: None**.
NO_TIMEPOINTS_SAID = "No timepoint is chosen: tick one in Timepoints, or choose All."


def set_popout_timepoints(ctx, timepoints) -> None:
    """Show these timepoints in the pop-out (every one when empty) — **All**, or a tick in **Timepoints**."""
    _set_popout(ctx, popout_tps=[str(tp) for tp in timepoints], popout_tps_none=False)


def set_popout_no_timepoints(ctx) -> None:
    """**None** in **Timepoints**: show no timepoint, and say so, until one is ticked or **All** chosen."""
    _set_popout(ctx, popout_tps=[], popout_tps_none=True)


def set_popout_channels(ctx, channels) -> None:
    """Draw these channels in the pop-out beside the page's image channel, a row each (``""``: phase)."""
    _set_popout(ctx, popout_channels=[str(c) for c in channels])


def set_popout_grid(ctx, grid: str, cols: int = 0) -> None:
    """The pop-out grid's shape (``crop_grid_compute.POPOUT_GRIDS``) and, for ``"columns"``, its width."""
    if grid not in POPOUT_GRIDS:
        grid = "auto"
    cols = max(1, min(POPOUT_MAX_COLS, int(cols))) if grid == "columns" else 0
    _set_popout(ctx, popout_grid=grid, popout_cols=cols)


def set_popout_rows(ctx, rows: int) -> None:
    """**Grid** while the pop-out shows many nanowells: how many rows a page holds
    (``crop_grid_compute.POPOUT_ROW_CHOICES``). The page moves to the one that holds the row at the top of the page on
    screen, so the pager's **Page N of M** is recounted around what the user was looking at."""
    st = _state(ctx)
    if st is None:
        return
    rows = clamp_rows(rows)
    _set_popout(ctx, popout_rows=rows, window_page=first_row_page(st.window_page, st.popout_rows, rows))


def _set_popout(ctx, **values) -> None:
    st = _state(ctx)
    if st is None or all(getattr(st, name) == value for name, value in values.items()):
        return
    for name, value in values.items():
        setattr(st, name, value)
    _save_soon(ctx)
    _call(ctx, "_nw_popout_refresh")
    _call(ctx, "_nw_popout_window_refresh")
    draw_popout(ctx)


def save_popout_figure(ctx) -> None:
    """**Save figure…** in the pop-out: its figure, under a name that says which nanowell and channels it shows."""
    st = _state(ctx)
    fig = ctx.widgets.get_or_none("_nw_popout_fig")
    if st is None or fig is None:
        return
    if st.popout_source in ("window", "responders"):
        ctx.figures.save(fig, f"distribution_window_rows_{st.metric}" if st.popout_source == "window"
                         else "rare_responders_flagged")
        return
    site = crops_site(st)
    if site is None:
        ctx.notify.set_status("Select a nanowell first: the pop-out saves the selected nanowell over time.")
        return
    ctx.figures.save(fig, save_name(site, popout_channels(st)))


def refit_crop_strip(ctx) -> None:
    """Lay the crop strip out again for its new size — in phone layout only, where its columns follow its shape."""
    st = _state(ctx)
    if not nw_phone.on_phone() or st is None or not st.selected_sites or _page_deleted(ctx):
        return
    redraw_detail(ctx)


def redraw_detail(ctx) -> None:
    """Draw the site detail for the selected nanowells — their series, and the first one's crops in the strip under
    the **Pop out** button — or hide it when none is selected; and the pop-out window, which follows the selection."""
    st = _state(ctx)
    fig, canvas = ctx.widgets.get_or_none("_nw_detail_fig"), ctx.widgets.get_or_none("_nw_detail_canvas")
    show = ctx.widgets.get_or_none("_nw_show_detail")
    if st is None or fig is None or canvas is None or _page_deleted(ctx):
        return
    series = []
    if st.metrics is not None:
        for well, q, r in st.selected_sites:
            frame = site_series(st.metrics, well, q, r)
            if len(frame):
                series.append(((well, q, r), frame))
    if callable(show):
        show(bool(series))
    settle_ask(ctx, drawn=bool(series))
    draw_popout(ctx)
    if not series:
        return
    channel = page_channel(ctx)
    image_channel = page_image_channel(st)
    first = tuple(series[0][0])
    crops = gated_crops(st, first, st.crops.get(first))
    if crops is None:
        data, metrics, view = st.data, st.metrics, st.z_view
        _fetch(ctx, "crops", first, lambda: site_crops(data, metrics, first, channel=image_channel, view=view),
               failed=lambda message: {"": Crop(None, "", f"The crops could not be cut: {message}")})
    render_site_detail(fig, series, channel=channel, time_source=st.data.time_source,
                       backgrounds=[st.data.fluor_backgrounds.get(w) for w in {s[0] for s, _f in series}
                                    if w in st.data.fluor_backgrounds],
                       outside=_outside_badges(st, [site for site, _frame in series], page_subset(ctx, st)))
    canvas.draw_idle()
    strip_fig, strip_canvas = ctx.widgets.get_or_none("_nw_strip_fig"), ctx.widgets.get_or_none("_nw_strip_canvas")
    if strip_fig is not None and strip_canvas is not None:
        render_crop_strip(strip_fig, crops, first, cells=st.crop_cells, image_channel=image_channel,
                          display_range=display_range(ctx), cols=nw_phone.strip_columns_for(strip_fig, crops))
        strip_canvas.draw_idle()


def open_detail(ctx) -> None:
    """Open the inspector on the site detail for a nanowell picked on the page itself (:func:`settle_ask`'s table)."""
    st = _state(ctx)
    st.site_asked = None                                 # the same nanowell asked for by a link, opened now
    if st.view == "qc":
        redraw_detail(ctx)                               # the one view whose redraw draws no detail
    if st.metrics is not None and any(len(site_series(st.metrics, *site)) for site in st.selected_sites):
        _call(ctx, "_nw_open_detail")                    # else what the detail holds is another nanowell's


def settle_ask(ctx, *, drawn: bool) -> None:
    """Open the inspector on the nanowell Scatter's link asked for (``st.site_asked``), or forget it, or go on waiting.
    Run whenever the page or its detail is redrawn; *drawn*: the detail was just drawn for the selected nanowell.

    ======================================  ==============================  ===========================================
    Ask                                     Moment                          Outcome
    ======================================  ==============================  ===========================================
    A click, *Go to*                        at once                         opens on Detail, its pane served; the ask
                                                                            waiting, if any, is forgotten
    A click in the window's list, the       at once                         opens nothing: the list stays, and the
    well not read                                                           detail replaces it if the well is read
    *Go to*, its well not read              at once                         refused on the status line; it does not wait
    Scatter's link                          its well is being read          waits
    Scatter's link                          its detail is drawn             opens if Nanowells is the page served, else
                                                                            forgotten
    Scatter's link                          read, no detail (never          forgotten
                                            measured, QC, a failed load)
    Scatter's link, still waiting           page left, the nanowell or its  forgotten
                                            well deselected or excluded,
                                            another asked for, a dataset
                                            loaded
    ======================================  ==============================  ===========================================

    The wells asked about are the selected ones, not :func:`page_wells`, which lacks a well still being read. A page
    left and come back to is ``tab_view._Page`` (hidden) and :func:`nw_on_activate` (Split View's other pane)."""
    st = _state(ctx)
    if st is None or st.site_asked is None:
        return
    well = st.site_asked[0]
    wanted = ([list(st.site_asked)] == st.selected_sites and well not in st.excluded_wells
              and well in active_wells(ctx))
    if wanted and not drawn and (st.computing or load_queued(ctx)):
        return
    st.site_asked = None
    if wanted and drawn:
        from review.core import inspector_service

        if inspector_service.serves(ctx, ctx.widgets.get_or_none("_nw_card")):
            _call(ctx, "_nw_open_detail")


def gated_crops(st, site, crops):
    """*site*'s crops (``timepoint -> Crop``) with the dots the counts do not hold left out: the cells Cell Gating
    leaves out and those of a field the field layers exclude (``cell_gate_compute.hidden_cells``, the rule the
    Array view's Cells layer follows), each crop counting what it left out for the caption. Applied when drawn, not
    when cut, so crops cut before a gating edit follow it. A crop without its cells' rows is drawn as it is."""
    if not crops or st.gate is None or st.metrics is None:
        return crops

    well = str(site[0])
    metrics = st.metrics[st.metrics["well"] == well]
    rule = getattr(st.gate, "sizes", None)
    out = {}
    for tp, crop in crops.items():
        rows = getattr(crop, "cell_rows", None)
        if crop is None or crop.cells is None or rows is None or not len(rows):
            out[tp] = crop
            continue
        hide, gated, in_fields = cg.hidden_cells(rows, st.gate, well, tp,
                                                 field_sites(metrics[metrics["timepoint"] == tp]))
        outlines = (None if crop.outlines is None
                    else [o for o, hidden in zip(crop.outlines, hide) if not hidden])
        kept = rows[~hide].reset_index(drop=True)
        # The classes the counts were made under (the tally's own rule), so an outline's colour and the nanowell's
        # class counts beside it cannot disagree.
        classes = classify_rows(kept, rule) if isinstance(rule, SizeClassRule) else None
        out[tp] = replace(crop, cells=crop.cells[~hide], cell_rows=kept, gated=gated, in_fields=in_fields,
                          outlines=outlines, size_class=classes,
                          size_labels=rule.labels if classes is not None else ())
    return out


def _outside_badges(st, sites, subset: ss.Subset) -> dict:
    """``site -> sentence`` for each of *sites* the *Subset* (*subset*, :func:`page_subset`) leaves out of the
    page's figures."""
    if not subset.is_active():
        return {}
    out = {}
    for site in sites:
        said = ss.site_badge(site_series(st.metrics, *site), subset, st.data)
        if said:
            out[tuple(site)] = said
    return out


#: Montages kept read: a montage is up to 4096 px square, so the slider's recent steps only.
MONTAGES_KEPT = 6


#: The reads that cut crops, which are of the page's image channel.
_CROP_KINDS = ("crops", "extreme_crops", "window_crops")


def _crop_identity(st, kind: str) -> tuple | None:
    """What a read of *kind* is of, when it cuts crops: ``(image channel, plane view)``; ``None`` for a read that is of
    neither (a montage). The pop-out's extra channels are keyed by channel, so only the plane is theirs."""
    if kind in _CROP_KINDS:
        return page_image_channel(st), st.z_view
    return (None, st.z_view) if kind == "popout_crops" else None


def _drop_crops(st, *, popout: bool = False) -> None:
    """Forget every crop cut so far and stop waiting on the reads that would have cut them: the page's image channel or
    plane changed, and a crop is of one. *popout* also drops the pop-out's extra channels' crops (keyed by channel, so
    a channel change leaves them; a plane change does not)."""
    kinds = _CROP_KINDS + (("popout_crops",) if popout else ())
    st.crops = CropCache()
    st.window_crops = TimepointCropCache()
    if popout:
        st.popout_crops = {}
    st.fetching = {tag for tag in st.fetching if tag[0] not in kinds}


def _reader(st):
    """How the page's pictures are read: on a worker, or at once for an asked-for page (``_agent_page``), which is drawn
    once and has nobody to draw it again when a read arrives."""
    if st.given_groups is not None:
        return _read_at_once
    from core.worker_bridge import run_off_thread

    return run_off_thread


def _read_at_once(job, *, on_done, on_failed, on_progress=None) -> None:
    try:
        value = job() if on_progress is None else job(SimpleNamespace(progress=on_progress))
    except Exception as exc:  # what ``run_off_thread`` hands to *on_failed* in the same words
        on_failed(str(exc))
    else:
        on_done(value)


def _fetch(ctx, kind: str, key, job, *, failed, deliver=None) -> None:
    """Read ``st.<kind>[key]`` on a worker, once, and redraw when it arrives.

    A failed read stores ``failed(message)`` — a value that says why — so the figure states the failure and
    the read is not relaunched on every redraw. A result for a dataset loaded since is dropped without
    touching the new dataset's bookkeeping. With *deliver*, the value is handed to it instead of stored under
    *key* (a read of many nanowells' crops at once puts each into ``st.crops``).
    """
    st = _state(ctx)
    # Crops are of one channel and one plane: the tag carries both, and crops cut for a channel or plane since left are
    # dropped, never stored under the one chosen now (:func:`set_image_channel` and :func:`set_z_view` empty the store).
    identity = _crop_identity(st, kind)
    tag = (kind, key, identity)
    if tag in st.fetching:
        return
    st.fetching.add(tag)
    data, holder = st.data, []

    def finish(value) -> None:
        # The bridge has delivered, so it is let go whatever happens to the value.
        if holder and holder[0] in st.fetch_bridges:
            st.fetch_bridges.remove(holder[0])
        if st.data is not data:
            return
        st.fetching.discard(tag)
        if _crop_identity(st, kind) != identity:
            return
        if st.given_groups is None and not _page_alive(ctx):
            # The page was deleted while the read ran (the window closed): there is nothing to redraw, and
            # redrawing would reach into deleted Qt widgets.
            return
        if deliver is not None:
            deliver(value)
        else:
            store = getattr(st, kind)
            store[key] = value
            while kind == "montages" and len(store) > MONTAGES_KEPT:
                store.pop(next(iter(store)))
        if kind == "popout_crops":
            while len(st.popout_crops) > POPOUT_CROPS_KEPT:
                st.popout_crops.pop(next(iter(st.popout_crops)))
        {"crops": redraw_detail, "popout_crops": draw_popout, "window_crops": draw_popout}.get(kind, redraw)(ctx)

    def on_failed(message) -> None:
        log.warning("Nanowells: %s for %s could not be read: %s", kind, key, message)
        finish(failed(message))

    bridge = _reader(st)(job, on_done=finish, on_failed=on_failed)
    holder.append(bridge)
    st.fetch_bridges.append(bridge)


def on_click(ctx, event) -> None:
    """A press on the figure. On the Array view and the Distribution figure a press starts a drag or a click, which
    :func:`on_release` tells apart: a click on the Distribution figure selects the nanowell under it (one at a time), or
    clears the selection on empty space, and a drag draws a window (``_window_controller``). The plate selection is
    never touched. While the card's toolbar has Pan or Zoom on, a press is the toolbar's, and the page does nothing
    with it (:func:`toolbar_owns`)."""
    if toolbar_owns(event):
        return
    st = _state(ctx)
    if st is not None and st.view == "qc":
        qcc.on_click(ctx, event)
        return
    if st is not None and st.view == "identity":
        idc.on_press(ctx, event)                 # a pan, or a double-click back to the whole view
        return
    if st is not None and st.view == "extremes":
        if event.button == 1:
            _select(ctx, st.extreme_axes.get(event.inaxes))
        return
    if st is not None and st.view == "array":
        if event.dblclick and event.button == 1 and not st.anchor_mode:
            focus_nanowell_at(ctx, event)
            return
        _array_press(st, event)
        return
    if st is not None and st.view == "distribution":
        wnc.on_press(ctx, st, event)             # a click or a window, which the release tells apart
        return
    if st is None or event.inaxes is None or event.button != 1:
        return
    # A view that draws no clickable nanowells (Trajectories, Position) has no hit map: every click there is on empty
    # space, and clears the selection as an empty-space click does on every other view. Returning here left a
    # selection, and the site detail it opens, with no way to clear it from the figure.
    site = st.hits.nearest(event.inaxes, event.x, event.y, CLICK_RADIUS_PX) if st.hits is not None else None
    _select(ctx, site)


def _select(ctx, site, *, in_popout: bool = False) -> None:
    """Select *site* alone (``None``: empty space, which clears the selection).

    One nanowell at a time, whatever keys are held: a Shift or ⌘ / Ctrl click used to add a nanowell to the site
    detail, up to six overlaid in one colour each, and that was never asked for.

    A nanowell clicked on a plot is the one the person wants to see, so the pop-out turns to it
    (:func:`show_selected_in_popout`) rather than going on showing the Distribution window's rows or hex composite.
    A click *inside* the pop-out (*in_popout*) leaves its **Show** alone: that click picks a nanowell out of the
    window being browsed, which must stay on screen."""
    st = _state(ctx)
    if site is None and not st.selected_sites:
        return                                   # empty space with nothing selected: nothing changes, nothing redrawn
    st.selected_sites = [] if site is None else [[str(site[0]), int(site[1]), int(site[2])]]
    if site is not None and not in_popout:
        show_selected_in_popout(ctx)
    selection_changed(ctx)
    if site is not None:
        open_detail(ctx)


def show_selected_in_popout(ctx) -> None:
    """Point the pop-out's **Show** at the selected nanowell (``popout_source = "selected"``) and bring its controls
    in line; nothing when it already is. The caller saves and redraws, as a selection change does."""
    st = _state(ctx)
    if st is None or st.popout_source == "selected":
        return
    st.popout_source = "selected"
    _call(ctx, "_nw_popout_refresh")
    _call(ctx, "_nw_popout_window_refresh")


def clear_selection(ctx) -> None:
    """Clear the nanowells selected for the site detail, which empties the Detail tab — its **Clear selection**."""
    st = _state(ctx)
    if st is None or not st.selected_sites:
        return
    st.selected_sites = []
    selection_changed(ctx)


def selection_changed(ctx) -> None:
    """The nanowells selected for the site detail changed: save, and redraw both figures — on the Distribution view
    only the rings that mark the selection, when the figure on screen is current (:func:`_move_selection_rings`)."""
    _save_soon(ctx)
    if not _move_selection_rings(ctx):
        redraw(ctx)


def _move_selection_rings(ctx) -> bool:
    """Re-ring the selected nanowells on the Distribution figure as drawn and redraw the site detail; ``False``
    (nothing done) when the figure cannot be trusted to be current, so the caller redraws it whole.

    The selection changes nothing else on that figure (``renderer.render_distribution`` reads it for the rings
    alone), and every other change to what it shows goes through :func:`redraw`. So the drawn figure is current
    unless the last redraw stopped short of drawing it: the page or its card hidden (phone layout hides the figure
    behind the detail), another view drawn since (the figure was cleared, so the hit map's axes are gone from it),
    a load running, or the metrics on hand stale for the baseline, rim focus rule, Cell Gating or the drawn wells —
    the cases where :func:`redraw` fetches before it draws. Each of those falls back to the full redraw."""
    from review.core.plot_style import apply_export_style_to_current

    st = _state(ctx)
    fig, canvas = ctx.widgets.get_or_none("_nw_fig"), ctx.widgets.get_or_none("_nw_canvas")
    card = ctx.widgets.get_or_none("_nw_card")
    if (st is None or st.view != "distribution" or st.hits is None or not st.hits.entries or st.computing
            or fig is None or canvas is None or card is None or card.isHidden() or not canvas.isVisible()
            or _page_deleted(ctx)):
        return False
    if any(entry[0] not in fig.axes for entry in st.hits.entries):
        return False
    if (st.metrics is None or st.loaded_for is None or st.loaded_for[1] != st.baseline
            or st.gated_for != gate_version(ctx) or st.focus_for != focus_rule(ctx).key() or unread_wells(ctx)):
        return False
    redraw_selection_rings(st.hits, [tuple(s) for s in st.selected_sites])
    apply_export_style_to_current(ctx, fig, canvas)
    canvas.draw_idle()
    redraw_detail(ctx)
    return True


#: The Saved Cells page's handle in the widget registry (``saved_cells/controller.PAGE_KEY``), refreshed by name so
#: this feature needs nothing of that one's.
SAVED_CELLS_PAGE_KEY = "_saved_cells_page"


def _saved_cells_changed(ctx) -> None:
    """The Saved Cells page lists the saved subsets and which is in use (``_saved_subsets``); re-read it while it is
    on screen. A hidden page is re-read when it is next shown (its ``on_activate``), so a Subset edited condition by
    condition does not recount every gate that page lists on each edit."""
    from core.safe import swallow

    with swallow("refresh the Saved Cells page's subsets"):
        page = ctx.widgets.get_or_none(SAVED_CELLS_PAGE_KEY)
        refresh = getattr(page, "refresh", None)
        if callable(refresh) and page.isVisible():
            refresh()


def _save_soon(ctx) -> None:
    from core.safe import swallow

    with swallow("schedule the Nanowells page's save"):
        ctx.persistence.schedule_save("nanowell")


# ── lifecycle hooks and setters ──────────────────────────────────────────────
def _load_config(ctx) -> None:
    """Put this dataset's saved page choices on the state, once per dataset (D9): a dataset without a saved
    block gets the defaults, so nothing of the previous dataset's well, timepoint or nanowells carries over."""
    from core.safe import swallow

    st = _state(ctx)
    data_dir = str(ctx.state.dataset.data_dir or "")
    if st is None or st.config_for == data_dir:
        return
    st.config_for = data_dir
    with swallow("load the Nanowells page's saved choices"):
        ctx.persistence.load("nanowell")


def nw_on_activate(ctx) -> None:
    _load_config(ctx)
    if ctx.widgets.get_or_none("_nw_canvas") is None:
        return
    _state(ctx).site_asked = None                # asked for before the page was left: Split View's focus moved and came back
    ensure_loaded(ctx)
    _apply_pending_anchor(ctx)                   # the tables were already loaded: no load will land to apply it
    _call(ctx, "_nw_refresh_controls")
    redraw(ctx)


def nw_on_dataset_loaded(ctx) -> None:
    """A new dataset: drop the old tables; load again when the page is next shown (or now, if it is)."""
    st = _state(ctx)
    if st is None:
        return
    st.request += 1                                      # any load still running is for the old dataset
    st.reset_data()
    st.site_asked = None
    st.computing = False
    st.hits = None
    st.config_for = None
    _load_config(ctx)
    visible = ctx.widgets.get_or_none("_nw_page_visible")
    if ctx.widgets.get_or_none("_nw_canvas") is not None and callable(visible) and visible():
        ensure_loaded(ctx)
        redraw(ctx)


def nw_on_selection_changed(ctx) -> None:
    """Redraw for the new selection at once, from the wells already read, and read the wells it adds once the
    selection has settled (:func:`queue_load`): a run of clicks on the plate starts one load, not one per click."""
    if ctx.widgets.get_or_none("_nw_canvas") is not None:
        visible = ctx.widgets.get_or_none("_nw_page_visible")
        if callable(visible) and visible():
            queue_load(ctx)                      # a well selected now is read soon; a hidden page reads on show
        _call(ctx, "_nw_refresh_controls")
        redraw(ctx)


def queue_load(ctx) -> None:
    """Ask for :func:`ensure_loaded` once the selection has been still for the page's debounce interval
    (``tab_view.LOAD_DEBOUNCE_MS``); each call restarts the wait. Without the page's timer, load now."""
    timer = ctx.widgets.get_or_none("_nw_load_timer")
    if timer is None:
        ensure_loaded(ctx)
        return
    timer.start()
    _refresh_empty(ctx)


def load_queued(ctx) -> bool:
    """Whether a load asked for by :func:`queue_load` is still waiting for the selection to settle."""
    import shiboken6

    timer = ctx.widgets.get_or_none("_nw_load_timer")
    return timer is not None and shiboken6.isValid(timer) and timer.isActive()


def run_queued_load(ctx) -> None:
    """Start the load :func:`queue_load` asked for now, if one is waiting (the timer's own timeout, and a test
    that does not want to wait)."""
    timer = ctx.widgets.get_or_none("_nw_load_timer")
    if timer is not None:
        timer.stop()
    visible = ctx.widgets.get_or_none("_nw_page_visible")
    if _page_deleted(ctx) or not (callable(visible) and visible()):
        return                                   # a page hidden meanwhile reads on its next show
    ensure_loaded(ctx)
    _refresh_empty(ctx)


def nw_on_qc_params_changed(ctx) -> None:
    """Follow a change to the QC parameters made anywhere — Cell Gating's panel or this page's own band — once the
    QC layer has re-projected every verdict (``qc.controller._after_qc_params_applied`` calls it as the
    ``nanowell.follow_qc_params`` service).

    The QC parameters carry two things this page draws from: the nanowell focus rule and, through Cell Gating, which
    cells count. While the page is on screen — beside Cell Gating in Split View is the case that needs it — the
    redraw sees that its metrics were computed for another rule or gate and fetches the right ones
    (:func:`redraw`'s staleness check), and the band's *Rim focus* box is refilled from the parameters. A hidden
    page only refills its controls: showing it runs the same check (:func:`nw_on_activate`), so nothing is computed
    for a page nobody is looking at."""
    if ctx.widgets.get_or_none("_nw_canvas") is None or _page_deleted(ctx):
        return
    visible = ctx.widgets.get_or_none("_nw_page_visible")
    if callable(visible) and visible():
        redraw(ctx)
    else:
        _call(ctx, "_nw_refresh_controls")


def nw_on_channel_changed(ctx) -> None:
    nw_on_selection_changed(ctx)


def set_view(ctx, view: str) -> None:
    """Show *view*. Choosing another view than the one the *Resolve* walk's timepoint is on ends the walk there: its
    keys, its band group and its guide card are shown only on that view, so a walk left running elsewhere would go
    on with nothing on screen to drive it."""
    st = _state(ctx)
    walking = aq.current_view(ctx)
    if st is not None and walking is not None and view != walking:
        aq.stop(ctx, land_on=view)
        return
    _set(ctx, "view", view)


def set_starting_cells(ctx, lo, hi) -> None:
    """Make the *Subset* the Starting cells filter of *lo* to *hi* cells at the baseline (``None`` for no bound on
    that side) — the Subset control's presets. Bounds that are not whole numbers ≥ 0, or a minimum above the
    maximum, change nothing: the controls are put back to the subset that is set."""
    try:
        subset = ss.Subset.starting(lo, hi)
    except ValueError:
        _call(ctx, "_nw_refresh_controls")
        return
    set_subset(ctx, subset)


def set_subset(ctx, subset, *, release_boxes: bool = True) -> bool:
    """Make *subset* the page's *Subset* and redraw; ``False`` (and nothing changed) when it is not one — a range
    whose lower bound is above its upper, a tile condition with no tile chosen. A Distribution window the new Subset
    no longer holds has its box drawn again (``_window_controller.release_gate_boxes``), unless *release_boxes* is
    false: the window controller's own changes, which place the boxes themselves."""
    st = _state(ctx)
    if st is None:
        return False
    try:
        subset = subset.validated()
    except ValueError:
        _call(ctx, "_nw_refresh_controls")
        return False
    if st.subset == subset:
        _call(ctx, "_nw_refresh_controls")
        return True
    st.subset = subset
    released = wnc.release_gate_boxes(st) if release_boxes else []
    _save_soon(ctx)
    _call(ctx, "_nw_refresh_controls")
    _saved_cells_changed(ctx)
    redraw(ctx)
    if released:
        _call(ctx, "_nw_window_refresh")
        _call(ctx, "_nw_status_refresh")
    return True


def save_subset(ctx, name: str) -> str:
    """Keep the page's *Subset* under *name* in this dataset (replacing one of that name); ``""`` when kept, else
    why not, said and nothing changed: no conditions, a name that is not one, too many saved."""
    st = _state(ctx)
    if st is None:
        return "No dataset is open."
    try:
        st.saved_subsets = ss.with_saved(st.saved_subsets, name, st.subset)
    except ValueError as exc:
        return f"Not saved: {exc}."
    _save_soon(ctx)
    _call(ctx, "_nw_refresh_controls")
    _saved_cells_changed(ctx)
    return ""


def apply_saved_subset(ctx, name: str) -> bool:
    """Make the subset saved as *name* the page's *Subset*; ``False`` when no subset is saved under it."""
    st = _state(ctx)
    subset = st.saved_subsets.get(name) if st is not None else None
    if subset is None:
        _call(ctx, "_nw_refresh_controls")
        return False
    return set_subset(ctx, subset)


def rename_saved_subset(ctx, old: str, new: str) -> str:
    """Call the subset saved as *old* *new*; ``""`` when renamed, else why not (nothing changed)."""
    st = _state(ctx)
    if st is None:
        return "No dataset is open."
    try:
        st.saved_subsets = ss.renamed(st.saved_subsets, old, new)
    except ValueError as exc:
        return f"Not renamed: {exc}."
    _save_soon(ctx)
    _call(ctx, "_nw_refresh_controls")
    _saved_cells_changed(ctx)
    return ""


def delete_saved_subset(ctx, name: str) -> None:
    """Forget the subset saved as *name*. The page's *Subset* stays as it is: deleting a name removes nothing from
    the figure."""
    st = _state(ctx)
    if st is None or name not in st.saved_subsets:
        return
    st.saved_subsets = {k: v for k, v in st.saved_subsets.items() if k != name}
    _save_soon(ctx)
    _call(ctx, "_nw_refresh_controls")
    _saved_cells_changed(ctx)


def page_subset(ctx, st) -> ss.Subset:
    """The page's *Subset* with every scatter-gate condition's box read from the gates as they stand now
    (``subset_compute.bind_gates``): what every figure, badge and saved file evaluates. Read at each use, so a gate
    edited on the Scatter Plot moves the subset at the page's next draw."""
    return ss.bind_gates(st.subset, ctx.state.cell_gating.scatter_gates or [])


def page_subset_label(st) -> str:
    """What the page's figures write at their top left about its *Subset* (``subset_compute.figure_label``): the
    name it is saved under, else its conditions, else nothing. Read from the page's own Subset rather than
    :func:`page_subset`'s, because a saved subset is kept with its gate conditions unbound."""
    return ss.figure_label(st.subset, st.saved_subsets)


def subset_gates(ctx) -> list[str]:
    """The names of the scatter gates a Subset condition can test: those drawn on two nanowell metrics."""
    return [name for name, _box in ss.nanowell_gates(ctx.state.cell_gating.scatter_gates or [])]


def subset_tiles(ctx) -> list[str]:
    """The imaging fields (tiles) the page's wells' nanowells were cut from, for the Subset editor's tile choice."""
    st = _state(ctx)
    if st is None or st.metrics is None or "owner" not in st.metrics:
        return []
    rows = st.metrics[st.metrics["well"].isin(page_wells(ctx))]
    return sorted({str(v) for v in rows["owner"].dropna() if str(v)})


def set_crop_cells(ctx, on: bool) -> None:
    """Draw the counted cells on every crop the page shows (the strip, the pop-out, the Extremes montage), or not."""
    st = _state(ctx)
    if st is None or st.crop_cells == bool(on):
        return
    st.crop_cells = bool(on)
    _save_soon(ctx)
    redraw(ctx)


def set_channel(ctx, channel: str) -> None:
    """The fluorescence channel the page's Cell fluorescence and Nanowell fluorescence are drawn for."""
    _set(ctx, "channel", channel or "")


def set_image_channel(ctx, channel: str) -> None:
    """The channel every picture on the page is of (``""``: phase). The crops cut so far, the reads in flight and the
    full-resolution tiles are of the old channel, so they are let go and cut again."""
    st = _state(ctx)
    if st is None or st.image_channel == (channel or ""):
        return
    st.image_channel = channel or ""
    _drop_crops(st)
    st.release_tiles()
    _save_soon(ctx)
    _call(ctx, "_nw_refresh_controls")
    redraw(ctx)


def set_z_view(ctx, view: ZView) -> None:
    """The Z bar's choice: which plane of each raw tile the full-resolution layer and the crops draw. The tiles and crops read
    so far are of the old plane, so they are let go and read again at the new one (``TileStore`` is built for one view; the
    crop stores are of one plane). Nothing else on the page changes: the counts, metrics, tables and every position
    (registered tiles, nanowells, the overlay) are the run's, whatever is shown."""
    st = _state(ctx)
    if st is None or st.z_view == view:
        return
    st.z_view = view
    _drop_crops(st, popout=True)                         # the crops are of the plane too: cut again at the new one
    st.release_tiles()
    redraw(ctx)


def set_popout_labels(ctx, on: bool) -> None:
    """Write the pop-out's timepoint over each crop and its caption, or leave the crops bare."""
    st = _state(ctx)
    if st is None or st.popout_labels == bool(on):
        return
    st.popout_labels = bool(on)
    _save_soon(ctx)
    draw_popout(ctx)


def set_crop_metrics(ctx, on: bool) -> None:
    """Write the numbers on the Extremes montage's crops (each one's fold change and metrics line) and under the
    pop-out's, or leave them bare."""
    st = _state(ctx)
    if st is None or st.crop_metrics == bool(on):
        return
    st.crop_metrics = bool(on)
    _save_soon(ctx)
    redraw(ctx)


def set_extremes_n(ctx, count: int) -> None:
    """How many nanowells each of the Extremes view's two blocks shows."""
    _set(ctx, "extremes_n", ec.clamp_n(count))


def set_stats_unit(ctx, unit: str) -> None:
    """Compare wells (their nanowells the values) or groups (their wells' medians the values) on Statistics."""
    if unit in sc.UNITS:
        _set(ctx, "stats_unit", unit)


def set_stats_test(ctx, test: str) -> None:
    """The test the Statistics view runs (``statistics_compute.TESTS``). Choosing the Rare responders test with no
    control chosen preselects a group named as a control (``_rare_controller.guess_control``) and says so on the
    figure, rather than opening on a sentence asking for one."""
    if test not in sc.TEST_KEYS:
        return
    st = _state(ctx)
    if st is not None and not st.control and sc.test_spec(test)["kind"] == "rare":
        guess = rc.guess_control(list(page_groups(ctx)))
        if guess:
            st.control, st.control_guessed = guess, guess
            _call(ctx, "_nw_refresh_controls")
    _set(ctx, "stats_test", test)


def set_rare_direction(ctx, direction: str) -> None:
    """Which tail of the Metric the Rare responders test looks in (``NanowellState.rare_direction``)."""
    if direction in RARE_DIRECTIONS:
        _set(ctx, "rare_direction", direction)


def set_rare_strata(ctx, variable: str) -> None:
    """The sample variable that stratifies the Rare responders test (``NanowellState.rare_strata``: a variable id or
    ``rare_strata_compute.OFF``)."""
    if isinstance(variable, str):
        _set(ctx, "rare_strata", variable)


def set_cohort(ctx, on: bool) -> None:
    _set(ctx, "cohort", bool(on))


def set_moving(ctx, window: int) -> None:
    """The moving average's window in timepoints; 0 (or 1) turns it off. Centred, an even window is taken one
    down (``moving_compute.clamp_window``)."""
    st = _state(ctx)
    _set(ctx, "moving", mvc.clamp_window(window, bool(getattr(st, "moving_centred", False))))


def set_moving_centred(ctx, centred: bool) -> None:
    """Centre the moving average's window on each timepoint (``True``) or end it there (``False``). An even
    window has no middle, so turning centring on takes it one down and says so."""
    st = _state(ctx)
    if st is None:
        return
    centred = bool(centred)
    window = mvc.clamp_window(st.moving, centred)
    if window != st.moving:
        st.moving = window
        ctx.notify.set_status((f"A centred window needs an odd number of timepoints: the moving average is now over "
                      f"{window} timepoints." if window else
                      "A centred window needs at least 3 timepoints: the moving average is off."))
    base = mvc.clamp_window(st.baseline_moving, centred)        # the baseline's window takes the same kind
    if base != st.baseline_moving:
        st.baseline_moving = base
        ctx.notify.set_status(f"The baseline average is centred too, so it is now over {base} timepoints." if base
                              else "The baseline average is centred too, and needs at least 3: it is off.")
    _set(ctx, "moving_centred", centred)


def set_baseline_moving(ctx, window: int) -> None:
    """The baseline's own window for a fold change, in timepoints; 0 (or 1) keeps the baseline one measured value.
    Used only while the moving average is on (``moving_compute.baseline_window_for``). Centred with it, so odd while
    the moving average is centred."""
    st = _state(ctx)
    centred = bool(getattr(st, "moving_centred", False))
    clamped = mvc.clamp_window(window, centred)
    if centred and clamped != mvc.clamp_window(window):
        ctx.notify.set_status(f"A centred window needs an odd number of timepoints: the baseline average is now over "
                              f"{clamped} timepoints." if clamped else
                              "A centred window needs at least 3 timepoints: the baseline average is off.")
    _set(ctx, "baseline_moving", clamped)


def set_metric(ctx, metric: str) -> None:
    _set(ctx, "metric", metric)


def set_axis(ctx, axis: str) -> None:
    _set(ctx, "axis", axis)


def set_well(ctx, well: str) -> None:
    _set(ctx, "well", well or "")


def set_timepoint(ctx, timepoint: str) -> None:
    _set(ctx, "timepoint", timepoint or "")


def set_control(ctx, control: str) -> None:
    st = _state(ctx)
    if st is not None and (control or "") != st.control_guessed:
        st.control_guessed = ""                         # the user's own choice: no longer a guess
    _set(ctx, "control", control or "")


def drawn_metric_column(ctx) -> str | None:
    """The metrics column the page's metric resolves to now (the shared channel applied), or ``None`` before a
    dataset with nanowells is loaded. The "responding above" cut is kept per column (tracker I9)."""
    st = _state(ctx)
    if st is None or st.data is None:
        return None
    metric, channel, _note = resolve_metric(st.view, st.metric, page_channel_name(ctx), st.data.channels,
                                        is_volume(st.data))
    return metric_column(metric, channel)


def parse_threshold(text: str) -> float | None:
    """A typed cut as a finite number, or ``None`` for an empty field or anything that is not one."""
    try:
        value = float(str(text).strip())
    except ValueError:
        return None
    return value if math.isfinite(value) else None


def set_responding_above(ctx, text: str) -> None:
    """Set the cut for the metric the page draws, or clear it with an empty field (tracker I9). Text that is not
    a number changes nothing: the field is put back to the cut that is set."""
    st = _state(ctx)
    column = drawn_metric_column(ctx)
    if st is None or column is None:
        return
    value = parse_threshold(text)
    if (value is None and str(text).strip()) or st.thresholds.get(column) == value:
        _call(ctx, "_nw_refresh_controls")
        return
    if value is None:
        st.thresholds.pop(column, None)
    else:
        st.thresholds[column] = value
    _save_soon(ctx)
    _call(ctx, "_nw_refresh_controls")
    redraw(ctx)


def set_page_baseline(ctx, baseline: str) -> None:
    st = _state(ctx)
    if st is None or baseline == st.baseline:
        return
    st.baseline = baseline
    _save_soon(ctx)
    ensure_loaded(ctx)
    redraw(ctx)


def _qc_params(ctx):
    """The dataset's QC parameters (``QCParams``), through the QC layer's own accessor so they are seeded from
    the run on first read; ``None`` in a build without the QC layer."""
    return ctx.features.query("qc.get_params", ctx, default=None)


def focus_rule(ctx) -> rfc.RimFocusRule:
    """The rim focus rule in force: the QC layer's (``QCParams.nanowell_focus_rule``), so the page leaves out
    exactly the nanowell-timepoints whose cells the ``NW_Focus_Pass`` layer leaves out of every other tab."""
    params = _qc_params(ctx)
    return params.nanowell_focus_rule() if params is not None else rfc.RimFocusRule()


def sync_focus_rule(ctx, st) -> None:
    """Copy the rule in force onto the page's state, where the metrics and their staleness check read it."""
    st.focus_rule = focus_rule(ctx)


def set_rim_focus(ctx, *, on: bool | None = None, fraction: float | None = None) -> None:
    """Turn the nanowell focus rule on or off, or change its fraction — the band's mirror of the Cell Gating
    panel's switch. It changes the QC parameters through the one route a QC edit takes (every verdict layer
    re-projected behind a progress popup, then the save and the redraw), so the cells of an out-of-focus
    nanowell leave every tab when its nanowell leaves this page. A fraction out of range
    (``review.domain.nanowell_rim_focus.clamp_fraction``) is refused with the range named, and nothing changes."""
    st = _state(ctx)
    params = _qc_params(ctx)
    if st is None or params is None:
        return
    if fraction is not None:
        accepted = rfc.clamp_fraction(fraction)
        if accepted is None:
            ctx.notify.set_status(f"Rim focus: give a fraction from {rfc.MIN_FRACTION:g} to {rfc.MAX_FRACTION:g}.")
            _call(ctx, "_nw_refresh_controls")
            return
        fraction = accepted
    changes = {}
    if on is not None and bool(on) != params.exclude_soft_nanowells:
        changes["exclude_soft_nanowells"] = bool(on)
    if fraction is not None and fraction != params.nanowell_focus_fraction:
        changes["nanowell_focus_fraction"] = fraction
    if not changes:
        return

    def done(_counts) -> None:
        from core.safe import swallow

        with swallow("Nanowells: repaint the Cell Gating panel after a focus change"):
            ctx.features.call("qc.refresh_gate_widgets", ctx.window)
        ensure_loaded(ctx)
        redraw(ctx)

    ctx.features.call("qc.set_params_with_progress", ctx, params.with_updates(**changes), on_done=done)
    sync_focus_rule(ctx, st)
    _call(ctx, "_nw_refresh_controls")


def _set(ctx, name: str, value) -> None:
    st = _state(ctx)
    if st is None or getattr(st, name) == value:
        return
    setattr(st, name, value)
    _save_soon(ctx)
    _call(ctx, "_nw_refresh_controls")
    redraw(ctx)


def export_page_csv(ctx) -> None:
    """*Save nanowell data…*: every nanowell, timepoint and metric of the wells the page draws, long format
    (D8)."""
    from review.core.csv_export import ask_save_csv

    st = _state(ctx)
    if st is None or st.metrics is None:
        ctx.notify.set_status("There are no nanowell tables loaded to save.")
        return
    stale_gate = st.gated_for != gate_version(ctx)
    if (st.computing or st.loaded_for is None or st.loaded_for[1] != st.baseline
            or st.focus_for != focus_rule(ctx).key() or stale_gate):
        # The metrics on hand were computed for another baseline or rim focus rule (roll-up review X12), or before a
        # gating, curation or QC edit moved which cells count (cell population audit P9): written now, the file
        # would carry counts the page no longer draws, under the current settings' labels. A stale gate also starts
        # the recompute.
        if stale_gate and not st.computing:
            ensure_loaded(ctx)
        ctx.notify.set_status(f"The nanowell metrics for baseline {st.baseline!r} are still being computed; "
                              "save again once the page has drawn them.")
        return
    wells = page_wells(ctx)
    if not wells:
        ctx.notify.set_status("Select wells with nanowell tables first: the file holds the wells the page draws.")
        return
    path = ask_save_csv(ctx, "Save nanowell data", "nanowell_metrics.csv")
    if not path:
        return
    try:
        rows = export_long_csv(st, path, wells, page_subset(ctx, st))
    except OSError as exc:
        log.warning("Nanowell export to %s failed: %s", path, exc)
        ctx.notify.set_status(f"Could not write {path}: {exc}")
        return
    ctx.notify.set_status(f"Wrote {rows:,} rows → {path}")
