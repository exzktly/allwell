"""The Bar Plots page's orchestration: :func:`redraw_bars`, and what the page's controls do.

``redraw_bars`` reads the state, refreshes the controls and dispatches to ``_grouped_bars`` or ``_per_cell_draw``,
which hand the values to ``renderer`` to draw.
"""

from __future__ import annotations

from review.domain.cutoffs import on_cutoff_for_column
from review.core.empty_state_copy import NO_DATASET_MESSAGE
from review.core.multi_pickers import refresh_face, set_ticks
from review.core.plot_orchestrator import refresh_order_lists
from review.core.plot_style import apply_ax_style, forget_renderer_marks, mark_time_rescale
from review.core.ui_helpers import multiselect_button_text, set_combo_values as _set_combo_values
from review.core.weak_baseline_mark import note_weak_baselines
from review.data.metric_labels import (
    spread_label, timepoint_title,
)
from review.domain.batch_models import ReplicateSet
from review.core.fold_change_scopes import plots_held
from review.domain.plot_members import plot_replicate_sets
from review.domain.time_rescale import format_scaled as _rescale_tp
from review.domain.time_rescale import rescale_for as _time_rescale_for
from review.domain.viewer_state import parse_rc
from review.features.barplot import _observations as _nw_bars
from review.features.barplot import _per_cell_mode as pcm
from review.features.barplot import renderer as _draw
from review.features.barplot._bar_panels import threshold_words
from review.features.barplot._grouped_bars import draw_grouped_bar_mode, style_bar_figure
from review.features.barplot._per_cell_draw import (
    decline_relative_for_cells,
    draw_per_cell_bar_mode,
    per_cell_mode_name,
)
from review.features.barplot.collect import resolve_bar_timepoints


def ordered_bar_keys(ctx) -> list:
    """Return ordered bar keys for current mode, respecting custom drag order."""
    active_rsets = plot_replicate_sets(ctx)
    if active_rsets:
        keys = [r.name for r in active_rsets]
    elif ctx.state.selection.selections:
        # Group mode (replicate sets / groups defined) but every group hidden →
        # no bars. Don't fall back to ``selected_wells`` here: in group mode the
        # plate is passive and clicks toggle group visibility, so selected_wells
        # is stale — falling back resurrected every well after "Deselect all".
        keys = []
    else:
        keys = sorted(
            (lbl for lbl in ctx.state.selection.selected_wells if lbl in ctx.state.dataset.well_paths),
            key=lambda lbl: parse_rc(lbl),
        )
    if ctx.state.plot.bar_order is None:
        return keys
    ordered = [k for k in ctx.state.plot.bar_order if k in keys]
    seen = set(ordered)
    ordered.extend(k for k in keys if k not in seen)
    return ordered


# ── Drag-and-drop reordering ─────────────────────────────────────────────────
#
# The five handlers live in ``barplot/_drag_reorder.py``; ``barplot/tab_view.py``
# wires them from there.


def update_bar_tp_menu(ctx) -> None:
    """
    Populate the timepoint menu with the union of all timepoints
    present across all loaded wells.

    Maintains two pieces of state in sync:
      * ``ctx.state.bar.tp_selections`` — the multi-select dict
        backing the popup checkbox menu (BarPlotState).
      * ``ctx.runtime.barplot.tp_cb`` — a hidden combo holding the first checked tp
        string so legacy callers (export, view-state, plot orchestrator)
        that read ``currentText()`` continue to work.
    """
    bar_state = ctx.state.bar

    if not ctx.state.dataset.well_paths:
        bar_state.tp_selections = {}
        if ctx.runtime.barplot.tp_cb is not None:
            _set_combo_values(ctx.runtime.barplot.tp_cb, ["—"])
            ctx.runtime.barplot.tp_cb.setCurrentText("—")
        update_bar_tp_selection_display(ctx)
        return

    # The canonical list plus the 0.0 a schema with no timepoint field resolves
    # to. The pair was spelled here, and Response Curves asked a third source
    # knowing neither — so ``timepoint_sync`` now answers this for both tabs.
    from review.core.timepoint_sync import plottable_timepoints
    sorted_tps = plottable_timepoints(ctx)
    tp_strs = [f"{t:.4g}" for t in sorted_tps]

    cur = ctx.runtime.barplot.tp_cb.currentText() if (ctx.runtime.barplot.tp_cb is not None) else ""

    # Preserve any existing selections; default-check the previously
    # selected single tp on first build, falling back to the first tp.
    new_selections: dict[str, bool] = {}
    existing = bar_state.tp_selections
    any_existing_on = any(existing.values()) if existing else False
    for s in tp_strs:
        if existing and s in existing:
            new_selections[s] = bool(existing[s])
        else:
            new_selections[s] = False
    if not any_existing_on:
        if cur in new_selections:
            new_selections[cur] = True
        elif tp_strs:
            new_selections[tp_strs[0]] = True
    bar_state.tp_selections = new_selections

    if ctx.runtime.barplot.tp_cb is not None:
        _set_combo_values(ctx.runtime.barplot.tp_cb, tp_strs)
        first_on = next((s for s in tp_strs if new_selections.get(s)), None)
        if first_on is not None:
            ctx.runtime.barplot.tp_cb.setCurrentText(first_on)
        elif tp_strs:
            ctx.runtime.barplot.tp_cb.setCurrentText(tp_strs[0])
        else:
            ctx.runtime.barplot.tp_cb.setCurrentText("—")
    update_bar_tp_selection_display(ctx)


def rep_sets_active(ctx) -> list[ReplicateSet]:
    """One ReplicateSet per visible (non-hidden) selection with ≥1 loaded
    well — these are exactly the traces drawn on the plots.

    A8 teardown: takes ``ctx`` — delegates to the pure domain enumerator over
    ``ctx.state`` (no god-object)."""
    return plot_replicate_sets(ctx)



# ``toggle_fov_replicates`` moved to ``review.core.plot_toggles`` (A8
# enabler E3): it drives an app-global control shared by the plot tabs and the
# batch-export inline row, so it lives in core where any feature can call it
# through ctx. Its bar-renderer / bar-layout wiring is reached there via
# core.lazy proxies to keep core feature-import-free.


def set_bar_group_mode(ctx, mode) -> None:
    """Cluster the bar-tab x axis by *mode* (``"well"`` or ``"timepoint"``) and redraw; nothing when it already is."""
    if mode not in ("well", "timepoint") or ctx.state.plot.bar_group_mode == mode:
        return
    ctx.state.plot.toggle_bar_group_mode()
    refresh_bar_layout_btn_state(ctx)
    redraw_bars(ctx)


def set_bar_pool_replicates(ctx, pooled: bool) -> None:
    """Whether replicate-set wells collapse to a single column; nothing when it already is so."""
    if bool(ctx.state.plot.bar_pool_replicates) == bool(pooled):
        return
    ctx.state.plot.toggle_bar_pool_replicates()
    refresh_bar_layout_btn_state(ctx)
    redraw_bars(ctx)


def update_bar_tp_selection_display(ctx) -> None:
    """Refresh the "Timepoints: …" readout painted on the picker button itself."""
    btn = ctx.runtime.barplot.tp_button
    if btn is None:
        return
    refresh_face(btn, multiselect_button_text("Timepoints", ctx.state.bar.tp_selections))


def sync_hidden_bar_tp_combo(ctx) -> None:
    """Mirror the first checked tp into the hidden ``_bar_tp_cb`` combo.

    Legacy callers (export/service.py, core/view_state_controller.py,
    batch_export/bar_panel.py, core/plot_orchestrator.py) still read
    ``_bar_tp_cb.currentText()``. Keep the combo's items as the full
    sorted tp list (set by ``update_bar_tp_menu``) and snap its current
    text to the first checked tp here.
    """
    sels = ctx.state.bar.tp_selections
    if ctx.runtime.barplot.tp_cb is None or not sels:
        return
    for tp_str in sorted(sels.keys(), key=float):
        if sels[tp_str]:
            ctx.runtime.barplot.tp_cb.setCurrentText(tp_str)
            return


def apply_bar_timepoints(ctx, chosen) -> None:
    """A Timepoints change: ticks, legacy combo and face, one repaint (All and None arrive once, not per timepoint)."""
    set_ticks(ctx.state.bar.tp_selections, chosen)
    sync_hidden_bar_tp_combo(ctx)
    update_bar_tp_selection_display(ctx)
    redraw_bars(ctx)


def open_bar_timepoint_selector(ctx) -> None:
    """Show the bar tab's timepoints as a multi-select page of the inspector.

    The bar plot can show bars / violins / beeswarms over several timepoints
    at once. The page applies as a box is ticked; All and None repaint once.
    Lives in the controller rather than the tab builder so all bar-tab
    behaviour stays in one module (§5.5).
    """
    from review.core.inspector_pages import open_multi_select

    sels = ctx.state.bar.tp_selections
    order = sorted(sels.keys(), key=float)

    def _apply(chosen: list) -> None:
        apply_bar_timepoints(ctx, chosen)

    open_multi_select(ctx, ctx.runtime.barplot.tp_button, key="bar/timepoints",
                      title="Timepoints", items=order,
                      checked=[tp for tp in order if sels[tp]], on_change=_apply,
                      empty_text="No timepoints in this dataset.")


def refresh_controls(ctx) -> None:
    """Re-read every control of the page from the state, through the binder (``controls.py``)."""
    pcm.sync_controls(ctx)


def refresh_bar_layout_btn_state(ctx) -> None:
    """Repaint the page's readouts and controls from the state.

    The *Group by* segmented control, the *Pool replicates* switch (greyed, with its reason, unless a replicate set is
    active), *Show*, *Bins*, the significance pair and *Reset order* are specs kept on the state by one binder; this is
    the refresh every redraw, restore and toggle goes through. Pooling governs bars *and* violin/beeswarm: on collapses
    each set into one column (its cells pooled for the per-cell views), off keeps one column per well.

    The band's pooling sentence names the switch, so it is repainted here rather than in the toggle
    (``group_by_controller._unpooled_clause``)."""
    from review.core.group_by_controller import refresh_grouping_readouts
    refresh_grouping_readouts(ctx)
    refresh_controls(ctx)


#: Written onto an otherwise-empty figure so an *exported* copy states its own
#: shortfall. Never read on screen: the shared EmptyState placeholder is in front
#: of this canvas whenever it is drawn.
EMPTY_SELECTION_EXPORT_NOTE = "No wells selected — nothing to plot."


def draw_bar_empty_state(ctx, ax_mean, ax_frac, message: str, *, ax_n=None,
                         message_on_first_only: bool = False) -> None:
    _draw.draw_empty_state(ax_mean, ax_frac, message, ax_n=ax_n, message_on_first_only=message_on_first_only)
    ctx.runtime.barplot.canvas.draw_idle()


def redraw_bars(ctx) -> None:
    """Top-level bar plot redraw (drives the Bar Plots tab)."""
    if plots_held(ctx):  # a load draws the visible tab once, at its end (core/plot_hold.py)
        return
    if not ctx.widgets.has("_ax_bar_mean"):
        return
    ax_mean = ctx.widgets.get_or_none("_ax_bar_mean")
    ax_frac = ctx.widgets.get_or_none("_ax_bar_frac")
    ax_n = ctx.widgets.get_or_none("_ax_bar_n")
    for _ax in (ax_mean, ax_frac, ax_n):
        if _ax is not None:
            _ax.cla()
            forget_renderer_marks(_ax)

    use_sem = ctx.state.plot.use_sem
    band_lbl = spread_label(use_sem)
    # The ON cutoff follows the value column: shapes keep every cell, spot
    # counts read ThreshCountOn, intensities read ThreshFracOn.
    threshold = on_cutoff_for_column(
        ctx, ctx.state.channel.active_val_col,
        channel=ctx.state.channel.active_channel)
    from review.core.channel_state_controller import on_cut_not_set
    from review.core.threshold_note import blank_for_unset_cut
    # A cutoff nobody set that cuts nothing draws a 1.0 / N panel for every well;
    # it is replaced by a sentence saying so, after the panels are drawn.
    cut_not_set = on_cut_not_set(ctx, ctx.state.channel.active_val_col,
                                 channel=ctx.state.channel.active_channel)

    active_rsets = plot_replicate_sets(ctx)
    # Keep the Display-popover toggles (notably "Pool Replicates", hidden until
    # replicate sets exist) in sync on every redraw — covers the case where the
    # user just created a replicate set, which otherwise never refreshed the
    # button's visibility.
    refresh_bar_layout_btn_state(ctx)
    refresh_order_lists(ctx, ctx.runtime.barplot.fig)

    _ch = ctx.state.channel.active_channel.upper()
    from review.data.metric_labels import (
        METRIC_KEY_TO_LABEL as _MLB,
        fraction_title,
        events_per_fov_title, events_total_title,
    )
    from review.domain import fold_change as _fc
    _metric_label = _MLB.get(ctx.state.channel.active_metric, "Mean Intensity")
    _metric_key = ctx.state.channel.active_metric
    _thr_q = threshold_words(ctx)
    _fc_suffix = _fc.fold_change_suffix_for(ctx, "bar")
    apply_ax_style(ax_mean,
                   f"{_ch} {_metric_label}{_thr_q} ± {band_lbl}{_fc_suffix}",
                   f"{_ch} {_metric_label}{_fc_suffix}")
    apply_ax_style(ax_frac, f"{fraction_title(_metric_key)}{_fc_suffix}", "Fraction" + _fc_suffix)
    if ax_n is not None:
        fov_active = ctx.state.plot.use_fov_replicates
        if fov_active:
            apply_ax_style(
                ax_n,
                f"{events_per_fov_title(_metric_key, band_lbl)}{_fc_suffix}",
                "N(above)/FOV",
            )
        else:
            apply_ax_style(
                ax_n, f"{events_total_title(_metric_key)}{_fc_suffix}",
                "N(above)",
            )
    # Under a fold change the panel is left to autoscale.
    if not _fc.fold_change_state(ctx).active:
        _draw.clamp_fraction_axis(ax_frac)
    mark_time_rescale(ax_mean, ax_frac, ax_n,
                      rescale=_time_rescale_for(ctx.state.plot))

    if not ctx.state.dataset.well_paths:
        draw_bar_empty_state(ctx, ax_mean, ax_frac, NO_DATASET_MESSAGE, ax_n=ax_n)
        return
    from review.core.selection_controller import has_plottable_selection
    # One answer to "is there anything to draw?", in core, next to the state
    # it reads: the four renderers each spelled the condition out and could
    # therefore disagree with the placeholder drawn over them.
    if not has_plottable_selection(ctx):
        # One line, where this used to paint the same sentence onto all three
        # panels. On screen it is invisible — the tab's shared placeholder covers
        # this canvas and says it properly — but the figure is what Export,
        # Save figure, Copy and Save-to-gallery write, and those carry no
        # placeholder with them. A blank rectangle in the gallery is degraded
        # output that does not say so, which is the rule this branch is about.
        draw_bar_empty_state(ctx, ax_mean, ax_frac, EMPTY_SELECTION_EXPORT_NOTE,
                             ax_n=ax_n, message_on_first_only=True)
        return

    tp_list = resolve_bar_timepoints(ctx)
    if not tp_list:
        draw_bar_empty_state(ctx, ax_mean, ax_frac, "Select a timepoint above", ax_n=ax_n)
        return
    target_ts = [t for t, _ in tp_list]
    # The panel titles ("t = … h") are read off the same figure as the tick
    # labels, so they follow the rescale factor too — the selection keys these
    # come from stay in the hours the pipeline parsed.
    _tp_rescale = _time_rescale_for(ctx.state.plot)
    tp_strs = [_rescale_tp(t, _tp_rescale) for t in target_ts]
    tp_str_combined = ", ".join(tp_strs)

    if _nw_bars.draw(ctx, ax_mean, ax_frac, ax_n, target_ts, timepoint_title(target_ts, tp_str_combined)):
        style_bar_figure(ctx)
        return
    if draw_per_cell_bar_mode(
        ctx,
        ax_mean=ax_mean,
        ax_frac=ax_frac,
        ax_n=ax_n,
        active_rsets=active_rsets,
        target_ts=target_ts,
        tp_str=tp_str_combined,
        threshold=threshold,
    ):
        # The seventh way the brackets go missing, and the only one
        # ``draw_significance_brackets`` cannot report on, because the per-cell
        # path returns here without ever calling it. Violin, Beeswarm and
        # Properties → Statistics → "Show: All points" all route through
        # ``draw_per_cell_bar_mode``, and none of them draws a bar: there is no
        # bar top for a bracket to sit on and no bar for a compared group to
        # resolve to. So the comparison is withheld — correctly — and, like
        # every other withheld comparison, it says so rather than leaving the
        # user to notice the asterisks are gone.
        #
        # "All points" is the one that reads as a bug rather than a mode: it is
        # a Properties-sidebar setting rather than a visible mode switch, so the
        # asterisks disappear from what still looks like the same plot.
        if ctx.state.plot.show_significance:
            _draw.say_no_significance(ax_mean,
                f"{per_cell_mode_name(ctx)} draws each column's cells rather "
                f"than one bar, and the brackets need bars to sit on.")
        decline_relative_for_cells(ctx, ax_mean)
        if cut_not_set:
            blank_for_unset_cut(ax_frac, ax_n)
        from review.core.observation_band import stamp_cells_footer
        stamp_cells_footer(ctx, ctx.runtime.barplot.fig)
        note_weak_baselines(ctx.runtime.barplot.fig)
        style_bar_figure(ctx)
        return
    draw_grouped_bar_mode(
        ctx,
        ax_mean=ax_mean,
        ax_frac=ax_frac,
        ax_n=ax_n,
        active_rsets=active_rsets,
        target_ts=target_ts,
        tp_str=tp_str_combined,
        threshold=threshold,
        band_lbl=band_lbl,
        use_sem=use_sem,
    )
    if cut_not_set:
        blank_for_unset_cut(ax_frac, ax_n)
    from review.core.observation_band import stamp_cells_footer
    stamp_cells_footer(ctx, ctx.runtime.barplot.fig)
    note_weak_baselines(ctx.runtime.barplot.fig)
    style_bar_figure(ctx)
