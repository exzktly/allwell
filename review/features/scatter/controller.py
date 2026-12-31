"""Scatter plot rendering for multi-well fluorescence analysis.

The pure data-gathering half (``collect_scatter_data`` / ``collect_scatter_agg_data``
/ ``get_all_timepoints``) lives in :mod:`review.features.scatter.collect`
and is re-exported here for backwards compatibility; this module owns the
matplotlib rendering, click handling, and combo wiring.
"""

from __future__ import annotations

from review.core.multi_pickers import refresh_face
import logging

_logger = logging.getLogger(__name__)

from review.core.ui_helpers import set_combo_values as _set_combo_values
from review.core.ui_helpers import multiselect_button_text
from review.core.selection_controller import has_plottable_selection
from review.core.channel_state_controller import (
    col_for_scatter_axis, get_fluor_gate,
)
from review.domain.ratio_models import is_ratio_key
from pipeline.shape_features import is_shape_column
from core.safe import swallowed
from review.core.plot_style import apply_export_style_to_current, figure_prefs, style_legend
from review.core.cell_focus import focus_cell
from review.domain.fold_change_scopes import plots_held
from review.features.scatter._cell_rings import paint_focus_ring, store_interaction_points
from review.features.scatter.collect import (  # re-export
    collect_scatter_agg_data,
    collect_scatter_data,
    gate_filter_title_suffix,
    gates_for_axes,
    get_all_timepoints,
    scatter_points_gated,
)
from review.features.scatter._messages import agg_empty_message, clear_cut_status
from review.features.scatter.gating import (
    paint_gates,
    refresh_gate_selector,
    render_scatter_points,
)

from review.core.plot_annotations import value_label_settings
from review.domain.metric_registry import COLUMN_METRIC_CHANNELS
from review.data.metric_labels import (
    COLUMN_METRIC_STAT_PREFIX, EVENTS_LABEL, FRACTION_LABEL, METRIC_LABEL_TO_KEY, SYNTHETIC_METRIC_LABEL_TO_KEY,
)
from review.features.scatter._annotations import (
    annotate_agg_points,
    draw_scatter_agg_legends,
    note_sampled,
    note_value_labels_unavailable,
    whiskers_or_none,  # re-exported: Batch Export and a test reach it here
)
from review.features.scatter._pooled import SCATTER_MAX_POINTS
from review.features.scatter._layout import (
    _render_scatter_faceted, _scatter_col_label, _setup_scatter_axes, _style_scatter_ax, scatter_log_suffix,
)
from review.features.scatter import _axes, _observations
from ui import theme
from review.domain.time_rescale import rescale_for
from review.features.scatter._hours import hours, note


#: Written onto an otherwise-empty figure so an *exported* copy states its
#: own shortfall; the on-screen placeholder covers this canvas.
EMPTY_SELECTION_EXPORT_NOTE = "No wells selected — nothing to plot."

#: Agg-scatter Property labels that map to a synthetic aggregation key rather
#: than a metric-intensity column (mirrors ``ReviewApp._SCATTER_AGG_METRIC_EXTRA``).
SCATTER_AGG_METRIC_EXTRA = dict(SYNTHETIC_METRIC_LABEL_TO_KEY)


def cells_to_draw(ctx, col_x: str, col_y: str, tps_list: list[float], *, well_colors, fluor_gate_x: float,
                  fluor_gate_y: float) -> dict:
    """Each group's cells as the per-cell figure draws them: inside the gates when those are on, sampled past the cap."""
    return collect_scatter_data(
        ctx, col_x, col_y, tps_list, well_colors=well_colors, fluor_gate_x=fluor_gate_x, fluor_gate_y=fluor_gate_y,
        gates=gates_for_axes(ctx, col_x, col_y) if scatter_points_gated(ctx) else None, max_points=SCATTER_MAX_POINTS)


def redraw_scatter(
    ctx,
    col_x: str,
    col_y: str,
    timepoints_h,
    *,
    well_colors: list[str],
    fluor_gate_x: float = 0.0,
    fluor_gate_y: float = 0.0,
) -> None:
    """Redraw scatter plot with new data.

    ``timepoints_h`` is either a single float (legacy single-tp call) or a
    list — every cell at any of the supplied timepoints is plotted.

    Args:
        ctx: ViewerContext with typed state, widgets, and runtime
        col_x: X-axis column name (e.g., "gfp_mean_intensity" or "gfp_smfish_count")
        col_y: Y-axis column name (e.g., "mcherry_mean_intensity" or "mcherry_smfish_count")
        timepoints_h: One timepoint or a list of timepoints in hours
        well_colors: List of colors for groups/wells
        fluor_gate_x: FluorGating threshold for X channel; cells below are excluded
        fluor_gate_y: FluorGating threshold for Y channel; cells below are excluded
    """
    ax_scatter = ctx.widgets.get_or_none("_ax_scatter")
    scatter_fig = ctx.widgets.get_or_none("_scatter_fig")
    scatter_canvas = ctx.widgets.get_or_none("_scatter_canvas")
    # Lazy-build guard. The Scatter tab is built on demand; if a redraw
    # is fanned out before the tab body exists, no-op rather than
    # AttributeError-ing.
    if ax_scatter is None or scatter_fig is None or scatter_canvas is None:
        return

    # Collapse any prior "Separate axes" panels back to the single overlay axis.
    if len(getattr(scatter_fig, "axes", []) or []) > 1:
        _setup_scatter_axes(ctx, 1)
        ax_scatter = ctx.widgets.get_or_none("_ax_scatter")

    # Clear existing plot
    ax_scatter.clear()
    # Honour Screen / Publication mode — the scatter axes used to default
    # to matplotlib's white background, so dark-mode users saw a glaring
    # white block. Shared with the faceted + aggregate paths (audit A16).
    _bg, _title_fg, _muted_fg, _grid, _spine = _style_scatter_ax(ctx, ax_scatter)

    if not has_plottable_selection(ctx):
        # The words are the tab's shared placeholder; the axes are cleared above,
        # so the figure behind it holds nothing an export could misrepresent.
        ctx.runtime.scatter.interaction_cache = {"points": []}
        ax_scatter.set_axis_off()
        # Invisible on screen behind the shared placeholder; the only thing that
        # speaks in an exported copy of this figure.
        ax_scatter.text(0.5, 0.5, EMPTY_SELECTION_EXPORT_NOTE,
                        transform=ax_scatter.transAxes, ha="center", va="center",
                        color=_muted_fg, fontsize=theme.PlotType.emph)
        scatter_canvas.draw()
        return

    # Normalise the timepoint argument so single-float legacy callers
    # keep working alongside the new multi-tp picker.
    if isinstance(timepoints_h, (int, float)):
        tps_list = [float(timepoints_h)]
    else:
        tps_list = [float(t) for t in (timepoints_h or [])]

    # Collect scatter data
    scatter_data = cells_to_draw(ctx, col_x, col_y, tps_list, well_colors=well_colors,
                                 fluor_gate_x=fluor_gate_x, fluor_gate_y=fluor_gate_y)

    # Stack one group per panel (>1 group) when Layout (``ScatterState.layout``) is "Separate axes", or whenever
    # "Color by time" is on: overlaid time-coloured clouds are noise, so each well gets a panel.
    color_by_tp = bool(ctx.state.scatter.color_by_tp)
    _separate = str(getattr(ctx.state.scatter, "layout", "Overlay") or "").startswith("Separate")
    if len(scatter_data) > 1 and (color_by_tp or _separate):
        _render_scatter_faceted(ctx, scatter_data, col_x, col_y, tps_list)
        return

    # ``render_scatter_points`` owns the solid / density / color-by-time branch,
    # returning the click-interaction points and the legend handles. Density mode and
    # log state are this figure's own Properties settings, re-read each redraw.
    prefs = figure_prefs(ctx, scatter_fig)
    density_on = bool(prefs.get("scatter_density", False))
    interaction_points, legend_handles = render_scatter_points(
        ctx, ax_scatter, scatter_data,
        density_on=density_on,
        x_log=bool(prefs.get("scatter_x_log", True)),
        y_log=bool(prefs.get("scatter_y_log", True)),
        marker_size=float(prefs.get("marker_size", 5.0) or 5.0),
        color_by_tp=color_by_tp,
    )

    # Format axes — the same readable label the faceted layout uses.
    _col_label = _scatter_col_label

    ax_scatter.set_xlabel(_col_label(col_x) + scatter_log_suffix(prefs, "x"))
    ax_scatter.set_ylabel(_col_label(col_y) + scatter_log_suffix(prefs, "y"))
    rescale = rescale_for(ctx.state.plot)
    if not tps_list:
        tp_tag = ""
    elif len(tps_list) == 1:
        tp_tag = f" ({hours(tps_list[0], rescale)}{note(rescale, ', ')})"
    else:
        tp_tag = f" ({hours(min(tps_list), rescale)}–{hours(max(tps_list), rescale)}, {len(tps_list)} tps{note(rescale)})"
    ax_scatter.set_title(
        f"Scatter: {_col_label(col_x)} vs {_col_label(col_y)}{tp_tag}"
        f"{gate_filter_title_suffix(ctx)}",
        color=_title_fg,
    )
    ax_scatter.grid(True, alpha=0.3, color=_grid)
    if scatter_data:
        # Transparent frame keeps the legend off the plot background. Density and
        # color-by-time supply explicit handles; plain solid mode uses labels.
        if legend_handles:
            _leg = ax_scatter.legend(
                handles=legend_handles, loc='best', fontsize=theme.PlotType.small,
                framealpha=0.0, facecolor="none",
            )
        else:
            _leg = ax_scatter.legend(loc='best', fontsize=theme.PlotType.small, framealpha=0.0, facecolor="none")
        style_legend(_leg, ax_scatter)

    # Draw stored rectangular gates + their percentage labels on top of the
    # points. Gate coords are data-space, so they track log scale / limits.
    paint_gates(ctx, [(ax_scatter, scatter_data, tps_list, _muted_fg, True)], cols=(col_x, col_y))

    # The value-label overlay is global and this view has no statistic to
    # state — one point here is one cell. Saying so on the figure is the
    # difference between a documented exception and an overlay that reads as
    # broken; see ``_annotations`` for why it is a figure note and not a
    # status-bar message.
    note_value_labels_unavailable(value_label_settings(ctx), ax_scatter)
    note_sampled(scatter_data, ax_scatter)

    # Redraw canvas
    store_interaction_points(ctx, {
        "points": interaction_points,
        # Overlay is a single panel: pair the points with the one axis so the
        # click/hover handlers share one panel-resolution path with the
        # "Separate axes" layout (see _layout._render_scatter_faceted).
        "axes_points": [(ax_scatter, interaction_points)],
        # Single-tp callers used ``timepoint_h``; preserve that key when
        # exactly one tp was passed so downstream consumers (export CSV,
        # click metadata) don't need to know about the new list shape.
        "timepoint_h": tps_list[0] if len(tps_list) == 1 else None,
        "timepoints_h": tps_list,
        "col_x": col_x,
        "col_y": col_y,
    })
    # Re-apply Export Style sidebar prefs so axis limits / log scale /
    # font sizes survive a redraw — matches bar/heatmap/distribution.
    try:
        apply_export_style_to_current(ctx, scatter_fig, scatter_canvas)
    except Exception:  # pragma: no cover
        swallowed()  # was: pass (silent except)
    # ax.clear() at the top of this redraw voids any live RectangleSelector;
    # rebuild it against the fresh axes when gate-draw mode is armed.
    refresh_gate_selector(ctx)
    _observations.stamp_cells_footer(ctx, scatter_fig)
    scatter_canvas.draw()


def redraw_scatter_agg(
    ctx,
    stat_x: str,
    stat_y: str,
    timepoints_h: list[float],
    *,
    well_colors: list[str],
) -> None:
    """Redraw aggregate scatter plot with statistics for multiple timepoints.

    Args:
        ctx: ViewerContext with typed state, widgets, and runtime
        stat_x: X-axis statistic (e.g., "Mean Fluorescence GFP")
        stat_y: Y-axis statistic (e.g., "Fraction On GFP")
        timepoints_h: List of timepoints in hours
        well_colors: List of colors for replicates/wells
    """
    ax_agg = ctx.widgets.get_or_none("_ax_scatter_agg")
    agg_fig = ctx.widgets.get_or_none("_scatter_agg_fig")
    agg_canvas = ctx.widgets.get_or_none("_scatter_agg_canvas")
    # Lazy-build guard — Scatter Aggregate is a sub-tab of the Scatter
    # tab, built on first activation.
    if ax_agg is None or agg_fig is None or agg_canvas is None:
        return


    # Clear existing plot
    ax_agg.clear()
    # Shared axis theming (audit A16); the aggregate figure tracks the theme bg.
    _bg, _title_fg, _muted_fg, _grid, _spine = _style_scatter_ax(
        ctx, ax_agg, fig=agg_fig)

    if not has_plottable_selection(ctx):
        # Words on the shared placeholder; axes cleared above (see the per-cell
        # branch) so nothing stale can be exported from behind it.
        ax_agg.set_axis_off()
        ax_agg.text(0.5, 0.5, EMPTY_SELECTION_EXPORT_NOTE,
                    transform=ax_agg.transAxes, ha="center", va="center",
                    color=_muted_fg, fontsize=theme.PlotType.emph)
        agg_canvas.draw()
        return

    # ``cut_sink`` comes back naming an axis whose cells were all cut, so an
    # empty plot can say which of two very different reasons it is empty for.
    cut_sink: dict = {}
    scatter_data = collect_scatter_agg_data(
        ctx,
        stat_x,
        stat_y,
        timepoints_h,
        well_colors=well_colors,
        cut_sink=cut_sink,
    )

    if not scatter_data:
        # Reached with a selection in hand that still produced no points — a
        # timepoint nothing matched, or a cutoff that excluded every cell. The
        # no-selection half of what this used to say is the tab's shared
        # placeholder now; the two that remain are told apart rather than
        # merged, since the user acts on them differently. ``cut_sink`` says
        # which happened and the message names the channel and cutoff.
        ax_agg.text(
            0.5, 0.5,
            agg_empty_message(ctx, cut_sink),
            ha='center', va='center',
            transform=ax_agg.transAxes,
            fontsize=theme.PlotType.emph,
            color=_muted_fg,
        )
    else:
        # Plot each replicate/well-timepoint as a separate error-bar series.
        # ``label='_nolegend_'`` keeps every point OUT of the auto-legend — the
        # legend is built explicitly below as two compact keys (well marker +
        # timepoint colour) instead of one row per well×timepoint.
        for label, data in scatter_data.items():
            # Skip xerr / yerr entirely when there's nothing to show.
            # ``capsize=5`` draws a "_" / "|" cap marker at every point
            # even when the bar length is zero, producing a cross at
            # the centre of every marker that reads as a phantom error
            # bar. Passing None hides both the bar and its caps.
            x_err_seq = data.get('x_err') or []
            y_err_seq = data.get('y_err') or []
            xerr = whiskers_or_none(x_err_seq)
            yerr = whiskers_or_none(y_err_seq)
            container = ax_agg.errorbar(
                data['x'],
                data['y'],
                xerr=xerr,
                yerr=yerr,
                label='_nolegend_',
                color=data['color'],
                marker=data.get('marker', 'o'),
                markersize=8,
                linestyle='none',
                capsize=5,
                capthick=1.5,
                alpha=0.7,
            )
            # Tag the data line so the export-style hook can't add a
            # connecting line between aggregate points, and can't overwrite the
            # marker shape either: shape *is* the well/group identity here, and
            # the legend below is keyed on it. Without the second tag every
            # point took the Marker-style pref's shape (default "o", which is
            # also the first well's) while the legend kept showing one distinct
            # shape per well.
            try:
                container.lines[0]._scatter_only_artist = True
                container.lines[0]._aw_marker_is_data = True
            except Exception:
                swallowed()  # was: pass (silent except)

        # Format axes
        ax_agg.set_xlabel(stat_x)
        ax_agg.set_ylabel(stat_y)
        rescale = rescale_for(ctx.state.plot)
        tp_range = " to ".join(hours(t, rescale) for t in (min(timepoints_h), max(timepoints_h))) if timepoints_h else ""
        ax_agg.set_title(
            f"Per-well aggregate ({tp_range}{note(rescale)})" if tp_range else "Per-well aggregate",
            color=_title_fg,
        )
        ax_agg.grid(True, alpha=0.3, color=_grid)
        draw_scatter_agg_legends(ax_agg, scatter_data, _title_fg, rescale)
        # Every point here is a mean ± spread on both axes, which is exactly
        # what the Properties → Overlays switch states. Drawn after the axis
        # formatting so the headroom it adds is measured against the limits
        # the points settled on, and before ``apply_export_style_to_current``
        # so a y-limit the user pinned still wins.
        annotate_agg_points(value_label_settings(ctx), ax_agg, scatter_data)

    # Redraw canvas
    try:
        apply_export_style_to_current(ctx, agg_fig, agg_canvas)
    except Exception:  # pragma: no cover
        swallowed()  # was: pass (silent except)
    agg_canvas.draw()


def redraw_scatter_orchestrate(ctx) -> None:
    """Redraw the scatter plot with current selections.

    Mirrors redraw_scatter_agg_orchestrate's empty-state handling: no
    timepoints available -> "No timepoints available." placeholder;
    none selected -> "Please select timepoints to plot."
    """
    if (binder := ctx.widgets.get_or_none("_scatter_binder")) is not None:
        binder.refresh()        # the page's spec controls (``controls.SPECS``) follow every state change
    _redraw_cells(ctx)
    from review.core import inspector_service
    inspector_service.sync_hint(ctx)      # what there is to click, and what the plot marks, may have changed


def plot_marks_cells(ctx) -> bool:
    """Whether the Scatter Plot shows points that are cells: not in One per well mode, where a point is a well, nor under
    Observations: Nanowells, where it opens the Nanowells page, nor with no point drawn."""
    from review.core.observation_band import effective_observations
    from review.domain.observation import NANOWELLS

    return (bool(ctx.state.dataset.data_dir) and (ctx.state.scatter.mode or "cells") == "cells"
            and effective_observations(ctx, "Scatter Plot") != NANOWELLS
            and bool((ctx.runtime.scatter.interaction_cache or {}).get("points")))


def _redraw_cells(ctx) -> None:
    if _observations.drew_nanowells(ctx, "cells"):
        return
    # Scatter Plot: Cells tab body is built lazily -- bail out if the
    # user triggers a redraw before that builder has run.
    if ctx.widgets.get_or_none("_scatter_canvas") is None:
        return
    ch_x_entry = _axes.axis_channel(ctx, "x")
    ch_y_entry = _axes.axis_channel(ctx, "y")

    ax_scatter = ctx.widgets.get_or_none("_ax_scatter")
    scatter_canvas = ctx.widgets.get_or_none("_scatter_canvas")
    tp_selections = ctx.runtime.scatter.tp_selections
    if not tp_selections:
        ctx.runtime.scatter.interaction_cache = {"points": []}
        if ax_scatter is not None:
            ax_scatter.clear()
            ax_scatter.text(
                0.5, 0.5, "No timepoints available.",
                ha='center', va='center',
                transform=ax_scatter.transAxes,
                fontsize=theme.PlotType.emph, color='gray',
            )
            if scatter_canvas is not None:
                scatter_canvas.draw()
        return

    tps_h: list = []
    for tp_str, on in tp_selections.items():
        if not on:
            continue
        try:
            tps_h.append(float(tp_str))
        except (TypeError, ValueError):
            continue
    if not tps_h:
        ctx.runtime.scatter.interaction_cache = {"points": []}
        if ax_scatter is not None:
            ax_scatter.clear()
            ax_scatter.text(
                0.5, 0.5, "Please select timepoints to plot.",
                ha='center', va='center',
                transform=ax_scatter.transAxes,
                fontsize=theme.PlotType.emph, color='gray',
            )
            if scatter_canvas is not None:
                scatter_canvas.draw()
        return

    # Mirror the first selected tp into the legacy combo so the
    # save-figure / export-CSV paths that still read it see a value.
    tp_cb = ctx.widgets.get_or_none("_scatter_tp_cb")
    if tp_cb is not None:
        first_str = f"{tps_h[0]:.1f}"
        if tp_cb.findText(first_str) >= 0:
            blocked = tp_cb.blockSignals(True)
            try:
                tp_cb.setCurrentText(first_str)
            finally:
                tp_cb.blockSignals(blocked)

    ch_x_base = ch_x_entry.split(" ")[0]
    ch_y_base = ch_y_entry.split(" ")[0]

    fluor_gate_x = get_fluor_gate(ctx, ch_x_base)
    fluor_gate_y = get_fluor_gate(ctx, ch_y_base)

    metric_x = scatter_axis_metric_key(ctx, "x")
    metric_y = scatter_axis_metric_key(ctx, "y")
    col_x = _observations.cell_axis_column(ctx, ch_x_entry) or col_for_scatter_axis(ctx, ch_x_entry, metric_x)
    col_y = _observations.cell_axis_column(ctx, ch_y_entry) or col_for_scatter_axis(ctx, ch_y_entry, metric_y)

    from review.domain.plate_layout import WELL_COLORS
    redraw_scatter(
        ctx,
        col_x,
        col_y,
        tps_h,
        well_colors=WELL_COLORS,
        fluor_gate_x=fluor_gate_x,
        fluor_gate_y=fluor_gate_y,
    )
    apply_export_style_to_current(ctx, ctx.widgets.get_or_none("_scatter_fig"),
                                  ctx.widgets.get_or_none("_scatter_canvas"))


def redraw_scatter_agg_orchestrate(ctx) -> None:
    """Redraw the aggregate scatter plot with current selections."""
    if ctx.widgets.get_or_none("_scatter_agg_canvas") is None:
        return                  # the aggregate page is not built yet
    if (binder := ctx.widgets.get_or_none("_scatter_binder")) is not None:
        binder.refresh()        # the Wells page's axis pickers (``controls.SPECS``) follow every state change
    if _observations.drew_nanowells(ctx, "aggregate"):
        return
    clear_cut_status(ctx)   # before every exit below, not only the drawn one
    ax_agg = ctx.widgets.get_or_none("_ax_scatter_agg")
    agg_canvas = ctx.widgets.get_or_none("_scatter_agg_canvas")
    # Outside the ``try`` below: a failure to compose the statistics is a defect to raise, not a figure to leave.
    stat_x, stat_y = scatter_agg_stats(ctx)
    try:
        agg_tp_selections = ctx.runtime.scatter.agg_tp_selections
        if not agg_tp_selections:
            ax_agg.clear()
            ax_agg.text(
                0.5, 0.5,
                "No timepoints available.",
                ha='center', va='center',
                transform=ax_agg.transAxes,
                fontsize=theme.PlotType.emph,
                color='gray'
            )
            agg_canvas.draw()
            return

        selected_timepoints = []
        for tp_str, selected in agg_tp_selections.items():
            if selected:
                try:
                    selected_timepoints.append(float(tp_str))
                except ValueError:
                    pass

        if not selected_timepoints:
            ax_agg.clear()
            ax_agg.text(
                0.5, 0.5,
                "Please select timepoints to plot.",
                ha='center', va='center',
                transform=ax_agg.transAxes,
                fontsize=theme.PlotType.emph,
                color='gray'
            )
            agg_canvas.draw()
            return

    except (ValueError, AttributeError):
        return

    from review.domain.plate_layout import WELL_COLORS
    redraw_scatter_agg(
        ctx,
        stat_x,
        stat_y,
        selected_timepoints,
        well_colors=WELL_COLORS,
    )
    apply_export_style_to_current(ctx, ctx.widgets.get_or_none("_scatter_agg_fig"),
                                  ctx.widgets.get_or_none("_scatter_agg_canvas"))


def on_scatter_axis_change(ctx, axis: str) -> None:
    """Cells-scatter axis (channel) change: reshape its Property combo + redraw."""
    refresh_scatter_metric_for_axis(ctx, axis)
    redraw_scatter_orchestrate(ctx)


def on_scatter_agg_axis_change(ctx, axis: str) -> None:
    """Agg-scatter axis (channel) change: reshape its Property combo + redraw."""
    refresh_scatter_agg_metric_for_axis(ctx, axis)
    redraw_scatter_agg_orchestrate(ctx)


def update_scatter_menus(ctx) -> None:
    """Populate scatter plot dropdowns with available channels and timepoints."""
    # The Channel lists (the per-cell scatter's with shape features and a nanowell's own metrics, the aggregate's with
    # fluorescence and ratios only) are ``_axes.channel_options``; a stored choice that is gone falls back to the page's
    # default for the axis (``_axes.axis_channel``), written back here so the state says what is shown.
    _axes.reconcile(ctx, agg=False)

    # Update timepoint dropdown for cells scatter
    timepoints = list(ctx.state.dataset.all_timepoints_cache) or get_all_timepoints(ctx)
    tp_strs = [f"{tp:.1f}" for tp in timepoints] if timepoints else ["0"]
    tp_cb = ctx.widgets.get_or_none("_scatter_tp_cb")
    _set_combo_values(tp_cb, tp_strs)

    tp_var = ctx.widgets.get_or_none("_scatter_tp_var")
    if tp_strs and tp_var.currentText() not in tp_strs:
        tp_var.setCurrentText(tp_strs[0])

    # Repopulate the multi-tp picker. PRESERVE the user's per-timepoint checks
    # across refreshes: the available timepoints are dataset-wide and don't
    # change when wells are added/removed, so a selection refresh (e.g. adding a
    # well to the plot) must not reset the timepoint filter. New timepoints
    # default to checked; ones no longer present are dropped; a fresh dataset
    # (no prior selections) lands in the "everything visible" state.
    prior_tp = ctx.runtime.scatter.tp_selections or {}
    ctx.runtime.scatter.tp_selections = {
        tp_str: bool(prior_tp.get(tp_str, True)) for tp_str in tp_strs
    }
    update_scatter_tp_selection_display(ctx)

    # Aggregate scatter — the same, over its own list.
    _axes.reconcile(ctx, agg=True)
    if (binder := ctx.widgets.get_or_none("_scatter_binder")) is not None:
        binder.refresh()

    # Update timepoint selections for aggregate scatter — preserve the user's
    # checks across refreshes (same rationale as the per-cell picker above): a
    # well add/remove must not reset the timepoint filter. New tps default
    # checked; missing ones dropped; a fresh dataset checks all.
    prior_agg_tp = ctx.runtime.scatter.agg_tp_selections or {}
    ctx.runtime.scatter.agg_tp_selections = {
        tp_str: bool(prior_agg_tp.get(tp_str, True)) for tp_str in tp_strs
    }

    update_tp_selection_display(ctx)



def scatter_agg_stats(ctx) -> tuple[str, str]:
    """The aggregate scatter's x and y statistics as the stat strings the aggregation and the exporter read
    (``"Mean Fluorescence GFP"``), composed from each axis's (channel, metric) state on the Axes page."""
    return tuple(compose_scatter_agg_stat(ctx, _axes.axis_channel(ctx, axis, True),
                                          _axes.axis_metric_label(ctx, axis, True))
                 for axis in ("x", "y"))


def col_for_scatter_entry(ctx, entry: str) -> str:
    """Legacy single-string entry → column resolver (kept for stats/export back-compat).

    "gfp" -> "gfp_mean_intensity"
    "gfp (spots)" -> "gfp_smfish_count"
    "GFP/MCHERRY" (a ratio dropdown label) -> "ratio:GFP/MCHERRY"
    """
    mapped_key = ctx.state.channel.label_to_channel_key.get(entry)
    if mapped_key and is_ratio_key(mapped_key):
        return mapped_key
    if mapped_key and is_shape_column(mapped_key):
        return mapped_key
    if entry.endswith(" (spots)"):
        ch = entry[:-8]  # Remove " (spots)"
        return f"{ch.lower()}_smfish_count"
    else:
        metric = ctx.state.channel.active_metric or "mean_intensity"
        if metric in COLUMN_METRIC_CHANNELS:
            # The scatter dropdown uses the " (spots)" suffix for smfish;
            # fall back to mean intensity for the plain channel entry.
            metric = "mean_intensity"
        return f"{entry.lower()}_{metric}"



def compose_scatter_agg_stat(ctx, channel_entry: str, metric_label: str) -> str:
    """Build the legacy stat-string from a (channel, metric) pair.

    Mirrors ``parse_statistic`` in scatter_controller: keeps the same
    prefix vocabulary so older callers and the savefile naming still
    recognise the result.
    """
    ratio_key = ctx.state.channel.label_to_channel_key.get(channel_entry)
    if ratio_key and is_ratio_key(ratio_key):
        return f"Mean Ratio {channel_entry}"
    ch_upper = (channel_entry or "").upper()
    if metric_label == FRACTION_LABEL:
        return f"Fraction On {ch_upper}"
    if metric_label == EVENTS_LABEL:
        return f"Events On {ch_upper}"
    # A metric with a column of its own composes its own prefix (parenthesis-free: see ``COLUMN_METRIC_STAT_PREFIX``), which
    # ``parse_statistic`` reads back to the same column.
    prefix = COLUMN_METRIC_STAT_PREFIX.get(METRIC_LABEL_TO_KEY.get(metric_label, ""))
    if prefix:
        return f"{prefix} {ch_upper}"
    # All intensity flavours map to the per-cell mean of values above
    # threshold via _aggregate_group; surface a metric-aware suffix so
    # axes/titles reflect the selected property.
    return f"Mean Fluorescence {ch_upper} ({metric_label})"



def refresh_scatter_agg_metric_for_axis(ctx, axis: str) -> None:
    """Re-read the agg-scatter Property list for the selected channel (the page's binder; ``_axes.metric_options``)."""
    if (binder := ctx.widgets.get_or_none("_scatter_binder")) is not None:
        binder.refresh()



def scatter_axis_metric_key(ctx, axis: str, *, agg: bool = False) -> str:
    """Return the metric key for axis ``x``/``y`` on the active scatter tab."""
    return _axes.axis_metric_key(ctx, axis, agg)


def scatter_axis_channel(ctx, axis: str, *, agg: bool = False) -> str:
    """The Channel entry in force for axis ``x``/``y`` on the active scatter tab."""
    return _axes.axis_channel(ctx, axis, agg)



def update_scatter_tp_selection_display(ctx) -> None:
    """Update the per-cell scatter picker button's "Timepoints: …" readout.

    Mirrors update_tp_selection_display so the two pickers behave identically.
    """
    tp_button = ctx.widgets.get_or_none("_scatter_tp_button")
    if tp_button is not None:
        refresh_face(tp_button, multiselect_button_text(
            "Timepoints", ctx.runtime.scatter.tp_selections or {}))



def refresh_scatter_metric_for_axis(ctx, axis: str) -> None:
    """Re-read the cells-scatter Property list for the selected channel (the page's binder)."""
    if (binder := ctx.widgets.get_or_none("_scatter_binder")) is not None:
        binder.refresh()



def update_tp_selection_display(ctx) -> None:
    """Update the aggregate scatter picker button's "Timepoints: …" readout."""
    tp_button = ctx.widgets.get_or_none("_scatter_agg_tp_button")
    if tp_button is not None:
        refresh_face(tp_button, multiselect_button_text(
            "Timepoints", ctx.runtime.scatter.agg_tp_selections or {}))


#: The sentence for a cell the Scatter did not draw (``scatter.show_cell``). The cell is still focused.
NOT_PLOTTED = "This cell is not plotted in Scatter: it is filtered out, or its well is not selected."
#: The sentence for a cell whose id is not a number (``scatter.show_cell``): nothing is focused and nothing ringed.
NO_CELL_ID = "This cell's id is not a number, so Scatter cannot find it."
#: Said while every plot is held (a load or a gating pass, ``plot_hold``): the cell is ringed when the plot is drawn.
PLOT_HELD = "The Scatter Plot is waiting for the data to load; the cell is ringed once it is drawn."
#: Said when *Show in Scatter Plot* found the plot drawing one point per well and switched it to one per cell.
SWITCHED_TO_CELLS = "Scatter now draws one point per cell, so the cell can be ringed."


def show_cell(ctx, well: str, fov, tp, nucleus_id) -> str:
    """Service ``scatter.show_cell``, the inspector's *Show in Scatter Plot*: focus the cell, show it on the Scatter and ring it; ``""`` when it is on the plot, else the sentence saying it is not."""
    if focus_cell(ctx, well, fov, tp, nucleus_id) is None:
        return NO_CELL_ID
    outer = getattr(ctx.window, "_notebook", None)
    if outer is not None:
        outer.setCurrentByName("Plotting")
    plotting = getattr(ctx.window, "_plotting_notebook", None)
    if plotting is not None:
        plotting.setCurrentByName("Scatter Plot")
    switched = ctx.state.scatter.mode == "aggregate" and ctx.runtime.scatter.set_mode is not None
    if switched:
        ctx.runtime.scatter.set_mode("cells")                   # an aggregate plot has no cells to ring: said, never silent
    if plots_held(ctx):
        # Held through a load or a gating pass: nothing is drawn yet, so whether the cell is on the plot is not known. The
        # hold's own redraw rings it (the focus is set); saying "not plotted" now would be a guess.
        return f"{SWITCHED_TO_CELLS} {PLOT_HELD}" if switched else PLOT_HELD
    redraw_scatter_orchestrate(ctx)
    if paint_focus_ring(ctx):
        if switched:
            ctx.notify.set_status(SWITCHED_TO_CELLS)
        return ""
    return f"{SWITCHED_TO_CELLS} {NOT_PLOTTED}" if switched else NOT_PLOTTED
