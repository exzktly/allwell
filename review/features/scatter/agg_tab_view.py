"""Scatter Plot: Aggregate tab builder (Qt port) — single scatter in a v2 PlotCard."""

from __future__ import annotations

from review.core.multi_pickers import plain_picker
from review.core.ui_helpers import multiselect_button_text

from PySide6.QtWidgets import (
    QComboBox, QVBoxLayout,
    QWidget,
)

from review.features.scatter import controls as scatter_controls
from review.features.scatter._axes_page import AxesPage
from review.core.ui_helpers import (
    build_plot_save_menu, make_plot_area,
    make_style_button, plotting_band_slot)
from review.features.scatter.controller import redraw_scatter_agg_orchestrate
from review.features.scatter.tp_selector_view import open_timepoint_selector
from review.features.scatter.controller import update_tp_selection_display
from review.features.export.service import (
    export_cell_data_from, export_scatter_agg_data)
from review.features.scatter.cell_scope_compute import agg_cell_scope


#: The aggregate page's four axis specs, in the order its Axes page lists them.
_AGG_AXIS_IDS = ("agg_ch_x", "agg_metric_x", "agg_ch_y", "agg_metric_y", "agg_nw_x", "agg_nw_y", "agg_nw_subset",
                 "agg_nw_baseline")


def build_scatter_agg_tab(ctx, parent: QWidget) -> None:
    from widgets.plot_card import PlotCard

    # A8 burn-down: widget handles go through the WidgetRegistry (``ctx.widgets``),
    # which also stamps ``app._<name>`` so legacy ``app._scatter_agg_*`` readers
    # keep resolving. Non-widget state (tp selections) and behaviour calls still
    # reach the app — a later layer.
    reg = ctx.widgets

    layout = parent.layout()
    if layout is None:
        layout = QVBoxLayout(parent)
        parent.setLayout(layout)
    layout.setContentsMargins(0, 0, 0, 0)

    plot_area, layout = make_plot_area(parent)
    parent = plot_area

    ctrl = plotting_band_slot(ctx, "Scatter Plot", "aggregate")
    axes = AxesPage(ctx, ctrl)

    # Per-axis channel + property selectors mirror the cells scatter tab: specs (``controls.SPECS``) on the Axes page,
    # kept on ``ScatterState`` (``agg_ch_x`` …) by the page's binder. The canonical (channel, metric) pair drives column
    # resolution and aggregation downstream; the legacy hidden ``_scatter_agg_stat_x/y_cb`` combos stay as compatibility
    # shims, synced from it (``controller.sync_scatter_agg_stat_combos``) for the exporters that still read them.
    from PySide6.QtWidgets import QComboBox as _QComboBox
    from review.core import inspector_panels
    from ui.controls.build import render_rows

    binder = scatter_controls.binder_for(ctx)
    axis_bound = render_rows(axes, [s for s in scatter_controls.SPECS if s.id in _AGG_AXIS_IDS], binder, registry=reg)
    for spec_id, bound in axis_bound.items():
        if "nw_" in spec_id:
            if spec_id.endswith(("_x", "_y")):
                bound.widget.setFitsWidest(True)                          # one width whatever metric is chosen
            continue
        bound.widget.setSizeAdjustPolicy(_QComboBox.AdjustToContents)   # widest entry, refitted when repopulated
    binder.after_refresh(lambda: inspector_panels.refresh(axes.button))
    # Under Observations: Nanowells the four give way to the X / Y nanowell-metric pair (well medians), Subset and
    # Baseline (also specs).
    axes.finish()
    ctrl.add_scope("", axes.button)

    # Legacy stat combos — hidden, kept in sync for back-compat. Export
    # / save-figure code still reads from these by name (+ ``_var`` aliases).
    stat_x_cb = reg.register("_scatter_agg_stat_x_cb", QComboBox(ctrl))
    stat_x_cb.hide()
    reg.register("_scatter_agg_stat_x_var", stat_x_cb)
    stat_y_cb = reg.register("_scatter_agg_stat_y_cb", QComboBox(ctrl))
    stat_y_cb.hide()
    reg.register("_scatter_agg_stat_y_var", stat_y_cb)

    # Self-describing — the button's own text carries the "Timepoints: …
    # selected" readout (see update_tp_selection_display), so it needs no
    # separate caption or count label beside it.
    agg_tp_button = plain_picker(
        ctx, binder, next(s for s in scatter_controls.SPECS if s.id == "agg_timepoints"), None,
        lambda: multiselect_button_text("Timepoints", ctx.runtime.scatter.agg_tp_selections or {}),
        lambda: _open_timepoint_selector(ctx))
    ctrl.add_scope("", agg_tp_button)
    ctx.runtime.scatter.agg_tp_selections = {}
    # Stash the aggregate tp-selection summary refresher so view_state restore can
    # repaint the button's readout without importing this feature module.
    ctx.runtime.scatter.agg_tp_display_refresh = update_tp_selection_display

    # The aggregate points' error bars (SEM/SD) are a Data choice — they change the numbers drawn — so they are
    # the Statistics row (``review/core/statistics_panel.py``), as on the Bar and Line tabs. Nothing is left for
    # Display on this view, so its Display slot is the disabled placeholder.
    from review.core.statistics_panel import make_statistics_panel
    _stats_btn, _stats_panel, _stats_lay = make_statistics_panel(ctx, ctrl, with_fov=False)
    ctrl.add_action(_stats_btn)

    # Export / copy / save collapse into one "Export ▾" menu (mirrors the
    # per-cell scatter tab).
    _export_btn, _export_menu, _export_data_act = build_plot_save_menu(
        ctx, ctrl,
        card_key="_scatter_agg_card",
        data_label="Save plot data…",
        data_cb=lambda: export_scatter_agg_data(ctx),
        cells_cb=lambda: export_cell_data_from(
            ctx, agg_cell_scope,
            unavailable="Pick both axes and a timepoint first."),
    )
    ctrl.add_action(_export_btn)
    ctrl.add_action(make_style_button(ctx, ctrl, "scatter_agg"))
    # The row ends in the tab group Data · Appearance · Detail · Share on every page; a slot this page
    # does not use is a disabled button, never a gap.
    from review.core.band_fixed_actions import finish_band
    finish_band(ctrl)

    card = PlotCard(parent, figsize=(8, 6), constrained=False, header=False)
    from review.core.ui_helpers import apply_plot_card_decorators
    apply_plot_card_decorators(ctx, card, "Scatter Plot")
    card.setFigureTitle("")
    reg.register("_scatter_agg_card", card)
    fig = reg.register("_scatter_agg_fig", card.figure)
    reg.register("_ax_scatter_agg", fig.add_subplot(1, 1, 1))
    # top/bottom leave room for the (single-line) axes title and the x-axis
    # label — at top=0.95 / bottom=0.12 the large title clipped at the figure's
    # top edge and the x-label clipped at the bottom.
    fig.subplots_adjust(hspace=0.3, top=0.90, bottom=0.15, left=0.12, right=0.97)
    reg.register("_scatter_agg_canvas", card.canvas)
    # Error band now lives in the "Display ▾" popover on the control row above.
    card.plotThemeChanged.connect(lambda _m: redraw_scatter_agg_orchestrate(ctx))
    from review.core.ui_helpers import no_selection_reason, wrap_with_empty_state
    layout.addWidget(wrap_with_empty_state(
        ctx.window, card, icon="scatter-chart",
        reason=no_selection_reason(),
    ), 1)


def _open_timepoint_selector(ctx) -> None:
    """Pop up the aggregate scatter's multi-timepoint picker."""
    open_timepoint_selector(
        ctx,
        selections=lambda: ctx.runtime.scatter.agg_tp_selections,
        button_name="_scatter_agg_tp_button",
        refresh_display=update_tp_selection_display,
        redraw=redraw_scatter_agg_orchestrate,
    )
