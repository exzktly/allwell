"""Bar Plots tab builder (Qt port) — the 3-stacked-subplot figure in a v2 PlotCard."""

from __future__ import annotations

from review.core.channel_state_controller import (
    on_metric_selected, on_plot_channel_selected,
)


from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox, QFrame, QHBoxLayout, QLabel, QScrollArea, QVBoxLayout, QWidget,
)

from review.core.ui_helpers import (
    build_plot_save_menu,
    install_canvas_wheel_scroll,
    make_plot_area,
    make_style_button,
    plotting_band_slot,
)
from widgets.separator import build_hline_separator
from review.features.barplot import controls
from review.features.barplot.controller import open_bar_timepoint_selector
from review.features.barplot import _per_cell_mode as _pcm
from review.features.barplot._drag_reorder import (
    on_bar_drag_motion,
    on_bar_drag_press,
    on_bar_drag_release,
)
from review.features.barplot.renderer import BAR_FIGURE_MARGINS, redraw_bars
from review.features.barplot.ratio_baseline_view import build_relative_to_row
from functools import partial
from review.features.export.service import (
    export_bar_plot_data, export_cell_data_from)
from review.features.barplot.cell_scope_compute import cell_scope
from ui import theme
from ui import buttons
from ui.controls.build import ColumnRows, render_rows

# The Bar Plots figure: three stacked subplots (mean / fraction / n).
_FIG_W, _FIG_H, _DPI = 6.2, 11.0, 100


class _FrontRows(ColumnRows):
    """``ColumnRows`` that puts its rows at the top of a panel that already holds the shared controls."""

    def __init__(self, parent, layout, *, at: int = 0) -> None:
        super().__init__(parent, layout)
        self._at = at

    def add_row(self, caption, *widgets):
        row = super().add_row(caption, *widgets)
        self._layout.removeWidget(row)
        self._layout.insertWidget(self._at, row)
        self._at += 1
        return row



def build_bar_plots_tab(ctx, parent: QWidget) -> None:
    from widgets.plot_card import PlotCard

    layout = parent.layout()
    if layout is None:
        layout = QVBoxLayout(parent)
        parent.setLayout(layout)
    layout.setContentsMargins(0, 0, 0, 0)

    # A8 burn-down: Qt widget handles go through the WidgetRegistry (``ctx.widgets``),
    # which stamps ``app._<name>`` so legacy ``app._bar_*`` / ``app._chan_cb_bar``
    # readers in the barplot controller keep resolving. Non-widget state (swarm /
    # violin flags, drag state) and behaviour calls still reach the app.
    reg = ctx.widgets

    plot_area, outer_layout = make_plot_area(parent)
    parent = plot_area

    bar_right = QWidget(parent)
    right_l = QVBoxLayout(bar_right)
    right_l.setContentsMargins(0, 0, 0, 0)
    outer_layout.addWidget(bar_right, 1)

    # ── controls bar ─────────────────────────────────────────────────────────
    bar_ctrl = plotting_band_slot(ctx, "Bar Plots")

    # Channel combo hidden — Plotting's band combo is the only visible
    # channel control. See line_graphs_tab_view.py for rationale.
    chan_cb = reg.register("_chan_cb_bar", QComboBox(parent))
    chan_cb.addItems(["GFP"])
    chan_cb.currentIndexChanged.connect(
        lambda _i, _src=chan_cb: on_plot_channel_selected(ctx, _src)
    )
    chan_cb.hide()

    # Hidden per-tab metric combo — back-compat shim only. The global
    # Plotting band's ``_plotting_metric_cb`` is the single visible
    # source of truth for the active intensity property.
    from review.data.metric_labels import METRIC_ORDER as _METRIC_ORDER
    metric_frame = reg.register("_metric_selector_frame_bar", QWidget(bar_ctrl))
    mf_l = QHBoxLayout(metric_frame)
    mf_l.setContentsMargins(0, 0, 0, 0)
    mf_l.addWidget(QLabel("Property", metric_frame))
    metric_cb = reg.register("_metric_cb_bar", QComboBox(metric_frame))
    metric_cb.addItems(_METRIC_ORDER)
    metric_cb.currentIndexChanged.connect(lambda _i: on_metric_selected(ctx))
    mf_l.addWidget(metric_cb)
    metric_frame.hide()

    # Fold-change normalization collapses into a popover button (C1) so it no
    # longer needs its own row; the stretch pushes the action buttons right.
    from review.core.fold_change_controls_view import install_fold_change_controls
    from review.core import inspector_panels
    from review.core.inspector_panels import make_popover_button
    _fc_btn, _fc_panel, _fc_lay = make_popover_button("Fold change", bar_ctrl, ctx=ctx, tab="data")
    _fc_btn.setToolTip("Fold-change normalization (vs a control well/set or a baseline timepoint)")
    install_fold_change_controls(ctx, _fc_panel, _fc_lay, scope="bar")
    # The Bar tab's own second stage, below the shared controls; refreshed
    # each time the page is shown so a variable defined since is offered.
    _rel_row = build_relative_to_row(ctx, _fc_panel, _fc_lay)
    inspector_panels.on_open(_fc_btn, _rel_row._aw_refresh)
    bar_ctrl.add_action(_fc_btn)

    # Multi-timepoint picker — mirrors the scatter plot's
    # ``_open_timepoint_selector`` popup so the bar plot can show bars/
    # violins/beeswarms over multiple timepoints simultaneously. Shares the
    # band's scope zone with the other selectors; the flow wraps them onto a new
    # line only when the pane is too narrow.
    # Self-describing — the button's own text carries the "Timepoints: …
    # selected" readout (see ``update_bar_tp_selection_display``), so it needs
    # no separate caption or count label beside it.
    tp_button = reg.register("_bar_tp_button", buttons.default("Timepoints: none"))
    tp_button.setProperty("variant", "default")
    tp_button.clicked.connect(
        lambda _=False: open_bar_timepoint_selector(ctx)
    )
    bar_ctrl.add_scope("", tp_button)
    # Hidden legacy single-tp combo — kept so export / save-figure code that
    # reads ``_bar_tp_cb.currentText()`` (export/service.py, view_state.py,
    # batch_export/bar_panel.py, plot_orchestrator.py) sees the first
    # selected tp string. Same shim the scatter tab uses for
    # ``_scatter_tp_cb``. The authoritative multi-select state lives on
    # ``BarPlotState.tp_selections`` (review/features/barplot/state.py).
    bar_tp_cb = reg.register("_bar_tp_cb", QComboBox(bar_ctrl))
    bar_tp_cb.addItems(["—"])
    bar_tp_cb.hide()
    reg.register("_bar_tp_var", bar_tp_cb)   # legacy alias → same widget

    # C1: the display toggles + error band collapse into a "Display ▾" popover so
    # the bar control area stays a single compact row. ``_disp_lay`` is the popover
    # body; the widgets are added there instead of inline (addWidget reparents them).
    _disp_btn, _disp_panel, _disp_lay = make_popover_button("Display", bar_ctrl, ctx=ctx, root=True)
    _disp_btn.setToolTip("How the bars are shown: grouping, how each column is drawn (bars, beeswarm, violin, "
                         "histogram) and significance brackets")
    # Statistics, on the Data tab: what changes the numbers the columns stand for — pooling a replicate set's
    # wells, the error band's statistic and the replicate unit its spread is taken over
    # (``review/core/statistics_panel.py``). Display keeps only how those numbers are drawn.
    from review.core.statistics_panel import make_statistics_panel
    _stats_btn, _stats_panel, _stats_lay = make_statistics_panel(
        ctx, bar_ctrl, tooltip="How the columns' numbers are computed: pooling a replicate set's wells, the error "
                               "band's statistic (SEM or SD) and whether its spread is taken per well or per FOV")

    # The page's controls are specs (``controls.SPECS``), rendered into their homes here and kept on the state by one
    # binder (``controller.refresh_controls``); the Smooth slider and the timepoint picker are hand-built.
    from widgets.styled_slider import StyledSlider as _StyledSlider

    binder = controls.binder_for(ctx)
    display_rows = ColumnRows(_disp_panel, _disp_lay)

    # Grouping, then how each column's cells are drawn (Show; Smooth tunes the violin, Bins the histogram, each usable
    # only under its own mode — ``_per_cell_mode.sync_controls`` keeps them on the state), then significance.
    render_rows(display_rows, controls.placed("appearance", "Display", ("group_mode", "show")), binder, registry=reg)
    violin_slider = reg.register("_violin_slider", _StyledSlider(Qt.Horizontal, bar_ctrl))
    violin_slider.setRange(_pcm.SMOOTH_MIN, _pcm.SMOOTH_MAX)
    violin_slider.setValue(ctx.state.bar.violin_smooth)
    violin_slider.setFixedWidth(theme.Metrics.num_field_w_lg)
    violin_slider.setToolTip(
        "Violin kernel bandwidth — higher is smoother. "
        "Active only when Show is Violin.")
    violin_slider.valueChanged.connect(lambda value: _pcm.set_violin_smooth(ctx, value, redraw_bars))
    display_rows.add_row("Smooth", violin_slider)
    render_rows(display_rows, controls.placed("appearance", "Display", ("bins", "significance", "significance_label")),
                binder, registry=reg)

    # Pooling changes what each column's number is, so it is the Statistics page's first row, above the shared
    # error-band toggles (greyed, with its reason, unless a replicate set is active).
    render_rows(_FrontRows(_stats_panel, _stats_lay, at=0), controls.placed("data", "Statistics"), binder, registry=reg)
    _stats_lay.insertWidget(1, build_hline_separator(_stats_panel))

    # ── the band's action zone, flush right ─────────────────────────────────
    bar_ctrl.add_action(_stats_btn)
    bar_ctrl.add_action(_disp_btn)

    # Reset order is a spec too (a command, greyed with its reason while the bars are in their default order). On the
    # Display page with the other ways the bars are laid out, not the band (#1375): the band keeps what is plotted on
    # one row.
    render_rows(display_rows, controls.placed("appearance", "Display", ("reset_order",)), binder, registry=reg)

    export_btn, export_menu, _export_data_act = build_plot_save_menu(
        ctx, bar_ctrl,
        card_key="_bar_card",
        data_label="Save plot data…",
        data_cb=lambda: export_bar_plot_data(ctx),
        cells_cb=lambda: export_cell_data_from(
            ctx, cell_scope),
    )
    bar_ctrl.add_action(export_btn)
    bar_ctrl.add_action(make_style_button(ctx, bar_ctrl, "bar"))
    # The row ends in the tab group Data · Appearance · Detail · Share on every page; a slot this page
    # does not use is a disabled button, never a gap.
    from review.core.band_fixed_actions import finish_band
    finish_band(bar_ctrl)

    # ── the figure, in a v2 PlotCard (card chrome + MplToolbar) ──────────────
    card = PlotCard(bar_right, figsize=(_FIG_W, _FIG_H), constrained=False,
                    header=False)
    from review.core.ui_helpers import apply_plot_card_decorators
    apply_plot_card_decorators(ctx, card, "Bar Plots")
    card.setFigureTitle("")
    reg.register("_bar_card", card)
    fig = reg.register("_bar_fig", card.figure)
    reg.register("_ax_bar_mean", fig.add_subplot(3, 1, 1))
    reg.register("_ax_bar_frac", fig.add_subplot(3, 1, 2))
    reg.register("_ax_bar_n", fig.add_subplot(3, 1, 3))
    fig.subplots_adjust(**BAR_FIGURE_MARGINS)
    canvas = reg.register("_bar_canvas", card.canvas)
    canvas.setMinimumHeight(int(_FIG_H * _DPI))
    # The canvas' pin plus the card's own chrome, measured rather than a
    # literal: this used to add a hardcoded 110 counting "header / controls /
    # toolbar rows", and the card no longer builds a header.
    card.pinFigureHeight(int(_FIG_H * _DPI))

    # Error band now lives in the "Display ▾" popover above (C1); no card row.
    card.plotThemeChanged.connect(lambda _m: redraw_bars(ctx))
    # Per-panel copy (hover a subplot → small copy icon) echoes to the status bar.
    card.panelCopied.connect(ctx.notify.set_status)

    scroll_canvas = reg.register("_bar_scroll_canvas", QScrollArea(bar_right))
    scroll_canvas.setWidgetResizable(True)
    scroll_canvas.setFrameShape(QFrame.NoFrame)
    scroll_canvas.setWidget(card)
    install_canvas_wheel_scroll(canvas, scroll_canvas)
    # Gated on the plate selection as well as the dataset: without a reason this
    # page painted the same two-line message onto each of its three panels. The
    # hint names them, because those panel titles are the only thing on screen
    # that says what the page will produce.
    from review.core.ui_helpers import no_selection_reason, wrap_with_empty_state
    right_l.addWidget(wrap_with_empty_state(
        ctx.window, scroll_canvas, icon="bar-chart-horizontal",
        reason=no_selection_reason(
            hint="Three panels: mean intensity, fraction above threshold, and N. "
                 "Click wells on the plate at the left.",
        ),
    ), 1)

    # Seeded from the state, not left at the constructors' defaults: the tab builds lazily, routinely after a restore
    # has already chosen a mode, a grouping or a significance setting.
    _pcm.sync_controls(ctx)

    # Drag-to-reorder bars
    ctx.runtime.barplot.drag_state = {"active": False, "src_idx": -1, "cur_idx": -1}
    canvas.mpl_connect("button_press_event", partial(on_bar_drag_press, ctx))
    canvas.mpl_connect(
        "motion_notify_event",
        partial(on_bar_drag_motion, ctx, accent_color=theme.Colors.accent),
    )
    canvas.mpl_connect("button_release_event", partial(on_bar_drag_release, ctx))
