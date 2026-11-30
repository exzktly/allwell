"""Distribution Analysis tab builder.

Per-cell histogram / KDE / violin views of the active value column at a
chosen timepoint, grouped per replicate set or per well — in a v2 PlotCard.
"""

from __future__ import annotations

from review.core.channel_state_controller import on_plot_channel_selected


from PySide6.QtWidgets import (
    QComboBox, QVBoxLayout, QWidget,
)

from review.core.ui_helpers import (
    build_plot_save_menu, make_plot_area, make_style_button, plotting_band_slot)
from review.features.export.service import (
    export_cell_data_from, export_distribution_data)
from review.features.distribution.cell_scope_compute import cell_scope
from review.features.distribution import controls
from review.features.distribution.controller import LEFT_MARGIN, refresh_timepoints


def build_distribution_tab(ctx, parent: QWidget) -> None:
    from widgets.plot_card import PlotCard

    # A8 burn-down: widget handles go through the WidgetRegistry (``ctx.widgets``),
    # which also stamps ``app._<name>`` so legacy ``app._distribution_*`` readers
    # keep resolving. Non-widget state (bins / log flags) and behaviour calls
    # still reach the app — a later layer.
    reg = ctx.widgets

    layout = parent.layout()
    if layout is None:
        layout = QVBoxLayout(parent)
        parent.setLayout(layout)
    layout.setContentsMargins(0, 0, 0, 0)

    plot_area, layout = make_plot_area(parent)
    parent = plot_area

    ctrl = plotting_band_slot(ctx, "Distribution")

    # Channel combo hidden — Plotting's band combo is the only visible
    # channel control. See line_graphs_tab_view.py for rationale.
    chan_cb = reg.register("_chan_cb_distribution", QComboBox(parent))
    chan_cb.addItems(["GFP"])
    chan_cb.currentIndexChanged.connect(
        lambda _i, _src=chan_cb: on_plot_channel_selected(ctx, _src)
    )
    chan_cb.hide()

    # The controls written as specs (``controls.SPECS``), rendered into their homes here and kept on the state by one
    # binder (``controller.refresh_controls``).
    from review.core.inspector_panels import make_popover_button, make_spec_panel, refresh as _refresh_row
    from ui.controls.binding import Binder
    from ui.controls.build import ColumnRows, render_band, render_form, render_rows
    from widgets.form_grid import FormGrid

    specs = controls.SPECS
    binder = reg.register("_distribution_binder", Binder(controls.DistributionStore(ctx)))

    def placed(home, section=""):
        return [s for s in specs if s.place.home == home and (not section or s.place.section == section)]

    band = render_band(ctrl, placed("band"), binder, registry=reg)
    reg.register("_distribution_tp_var", band["timepoint"].widget)   # legacy alias → same widget

    # How the distribution is drawn — Mode, Bins, Layout, the log axes — is on the page's Appearance page, not the band
    # (the user's decision, #1375): the band keeps what is plotted on one row.
    display_btn, display_panel, display_lay = make_popover_button("Display", ctrl, ctx=ctx, root=True)
    display_btn.setToolTip("How the distribution is drawn: mode, bins, layout, log axes")
    reg.register("_distribution_display_btn", display_btn)
    display_form = FormGrid(display_panel)
    display_lay.addWidget(display_form)
    drawn = render_form(display_form, placed("appearance", "Display"), binder, registry=reg)
    reg.register("_distribution_mode_var", drawn["mode"].widget)       # legacy aliases → same widgets
    reg.register("_distribution_layout_var", drawn["layout"].widget)
    render_rows(ColumnRows(display_panel, display_lay), placed("appearance", "Axes"), binder, registry=reg)

    # With replicate sets on the plate, a well click shows its whole set and the figure pools the set's wells into one
    # series; off, each of those wells is drawn as its own series. Pooling changes the numbers drawn, so it is a Data
    # row, "Replicates: Pooled ›", not a Display option (#1375).
    # Its panel is specs only, so it is built for the inspector each time it opens and deleted when it leaves
    # (``inspector_panels.make_spec_panel``); the binder keeps the controls on the state wherever they are rendered.
    reps_specs = placed("data", "Replicates")

    def build_reps(panel, lay):
        render_rows(ColumnRows(panel, lay), reps_specs, binder, registry=reg)
        binder.refresh()

    reps_btn = make_spec_panel("Replicates", ctrl, build_reps, ctx=ctx, tab="data",
                               summary=lambda: controls.pool_summary(ctx))
    reps_btn.setToolTip("Draw each replicate set as one pooled series, or each of its wells as its own")
    reg.register("_distribution_replicates_btn", reps_btn)
    binder.after_refresh(lambda: _refresh_row(reps_btn))
    ctrl.add_scope("", reps_btn)
    display_lay.addStretch(1)
    ctrl.add_action(display_btn)

    export_btn, export_menu, _export_data_act = build_plot_save_menu(
        ctx, ctrl,
        card_key="_distribution_card",
        data_label="Save plot data…",
        data_cb=lambda: export_distribution_data(ctx),
        cells_cb=lambda: export_cell_data_from(
            ctx, cell_scope),
    )
    ctrl.add_action(export_btn)
    ctrl.add_action(make_style_button(ctx, ctrl, "distribution"))
    # The row ends in the tab group Data · Appearance · Detail · Share on every page; a slot this page
    # does not use is a disabled button, never a gap.
    from review.core.band_fixed_actions import finish_band
    finish_band(ctrl)

    card = PlotCard(parent, figsize=(7.2, 5.4), constrained=False, header=False)
    from review.core.ui_helpers import apply_plot_card_decorators
    apply_plot_card_decorators(ctx, card, "Distribution")
    card.setFigureTitle("")
    reg.register("_distribution_card", card)
    fig = reg.register("_distribution_fig", card.figure)
    reg.register("_distribution_ax", fig.add_subplot(1, 1, 1))
    fig.subplots_adjust(top=0.93, bottom=0.12, left=LEFT_MARGIN, right=0.97)
    reg.register("_distribution_canvas", card.canvas)
    # NOTE: no shared SEM/SD band control here. The card's controls row stays
    # hidden because this tab draws per-group histograms / KDEs / violins and
    # never reduces to a mean, so there is no spread for a band to describe --
    # nothing in redraw_distribution reads PlotState.use_sem. The button is
    # app-global (core/plot_toggles.toggle_sem writes the flag every other plot
    # path reads), so offering it here changed Bar / Line / Scatter-aggregate /
    # Batch Export while the figure under it stayed identical.
    # NOTE: don't trigger a redraw on theme change — the distribution renderer
    # doesn't use plot_style.apply_ax_style, so ax.clear() would wipe the
    # widget-side theme styling that setPlotTheme already applied. Let
    # PlotCard.setPlotTheme's own apply_axes_style walk handle spines / grid /
    # ticks / title / labels for the existing axes.
    from review.core.ui_helpers import no_selection_reason, wrap_with_empty_state
    layout.addWidget(wrap_with_empty_state(
        ctx.window, card, icon="line-chart",
        reason=no_selection_reason(),
    ), 1)

    refresh_timepoints(ctx)     # the plate's timepoints, once, and every control from the state


def refresh_distribution_timepoints(ctx) -> None:
    """The timepoints of a newly loaded dataset: the page's controls re-read from the state, its Timepoint list
    among them (``controller.refresh_timepoints``)."""
    refresh_timepoints(ctx)
