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
from review.features.barplot.controller import (
    open_bar_timepoint_selector,
    set_bar_group_mode,
    toggle_bar_pool_replicates,
)
from review.features.barplot import _per_cell_mode as _pcm
from review.features.barplot._drag_reorder import (
    bar_reset_order,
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

# The Bar Plots figure: three stacked subplots (mean / fraction / n).
_FIG_W, _FIG_H, _DPI = 6.2, 11.0, 100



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

    from widgets.segmented_control import SegmentedControl as _SegmentedControl
    from widgets.toggle_switch import ToggleSwitch as _ToggleSwitch

    def _popover_row(label: str, widget) -> QWidget:
        row = QWidget(bar_ctrl)
        lay = QHBoxLayout(row)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(QLabel(label, row))
        lay.addWidget(widget)
        lay.addStretch(1)
        return row

    # Grouping: cluster the bars by well or by timepoint. Two choices of one setting, so a segmented control
    # labelled with the two nouns (ARCHITECTURE.md §8, *Choosing a control*), not a button that names its state.
    group_mode_btn = reg.register("_bar_group_mode_btn", _SegmentedControl(bar_ctrl))
    group_mode_btn.addSegment(text="Well", data="well")
    group_mode_btn.addSegment(text="Timepoint", data="timepoint")
    group_mode_btn.setCurrentByData(str(ctx.state.plot.bar_group_mode or "well"))
    group_mode_btn.setToolTip(
        "Cluster the bars by well/group vs by timepoint.")
    group_mode_btn.currentChanged.connect(
        lambda _i: set_bar_group_mode(ctx, group_mode_btn.currentData())
    )
    _disp_lay.addWidget(_popover_row("Group by", group_mode_btn))

    # Replicate pooling: collapse rset wells into one column or expand them. A switch, since it redraws at
    # once; enabled only while replicate sets are active.
    pool_reps_btn = reg.register("_bar_pool_reps_btn", _ToggleSwitch("Pool replicates", bar_ctrl))
    pool_reps_btn.setToolTip(
        "Collapse each replicate set's wells into one pooled column "
        "(off = one column per well).")
    pool_reps_btn.clicked.connect(
        lambda _=False: toggle_bar_pool_replicates(ctx)
    )
    # Always present on the Statistics page, above the shared error-band toggles; enable-gated on active
    # replicate sets by refresh_bar_layout_btn_state. It changes what each column's number is — one pooled
    # value per set instead of one per well — so it is a Data choice, not a Display one.
    _stats_lay.insertWidget(0, pool_reps_btn)
    _stats_lay.insertWidget(1, build_hline_separator(_stats_panel))

    # Show: how each column's cells are drawn — one selector rather than a toggle per mode, so the modes can never
    # both be on and the popover says which is (``_per_cell_mode``). Smooth tunes the violin, Bins the histogram;
    # each is usable only under its own mode, and ``_per_cell_mode.sync_controls`` keeps all three on the state.
    from widgets.spin_box import SpinBox as _SpinBox
    from widgets.styled_slider import StyledSlider as _StyledSlider
    from review.domain.column_histogram import BINS_MAX, BINS_MIN
    show_seg = reg.register("_bar_show_seg", _SegmentedControl(bar_ctrl))
    for key, label in _pcm.MODES:
        show_seg.addSegment(text=label, data=key)
    show_seg.setToolTip(
        "How each column is drawn.\n\n"
        "Bars: the column's mean (or median) with its spread.\n"
        "Beeswarm: every cell as a dot.\n"
        "Violin: a smoothed density of the column's cells; Smooth sets how smooth.\n"
        "Histogram: the column's cells binned, mirrored about the column. Every column's bars sum to 1 and all "
        "columns share one set of bins and one width scale, so widths compare across columns; Bins sets the count.")
    show_seg.currentChanged.connect(lambda idx: _pcm.set_per_cell_mode(ctx, _pcm.MODES[idx][0], redraw_bars))
    _disp_lay.addWidget(_popover_row("Show", show_seg))

    violin_slider = reg.register("_violin_slider", _StyledSlider(Qt.Horizontal, bar_ctrl))
    violin_slider.setRange(5, 200)
    violin_slider.setValue(100)
    violin_slider.setFixedWidth(theme.Metrics.num_field_w_lg)
    violin_slider.setToolTip(
        "Violin kernel bandwidth — higher is smoother. "
        "Active only when Show is Violin.")
    violin_slider.valueChanged.connect(
        lambda _v: (redraw_bars(ctx) if ctx.state.bar.violin else None)
    )
    _disp_lay.addWidget(_popover_row("Smooth", violin_slider))

    hist_bins_spin = reg.register("_hist_bins_spin", _SpinBox(bar_ctrl))
    hist_bins_spin.setRange(BINS_MIN, BINS_MAX)
    hist_bins_spin.setToolTip(
        "How many bins the histogram splits the figure's range into. A count metric bins on whole numbers, one bin "
        "per value when the range fits. Active only when Show is Histogram.")
    hist_bins_spin.valueChanged.connect(lambda value: _pcm.set_hist_bins(ctx, value, redraw_bars))
    _disp_lay.addWidget(_popover_row("Bins", hist_bins_spin))
    # Seeded from the state, not left at the constructors' defaults: the tab builds lazily, routinely after a
    # restore has already chosen a mode (the reason the Significance button below is seeded too).
    _pcm.sync_controls(ctx)

    # Significance brackets (N7): draw the Statistics tab's pairwise results onto
    # the Mean panel. Toggle stages PlotState.show_significance and redraws. It stays on Display, unlike the
    # pooling and error-band choices on the Statistics row: the tests are run on the Statistics tab, and this
    # only annotates the figure with their results, changing no number the bars stand for. A switch named for what
    # is true when it is on (ARCHITECTURE.md §8, *Choosing a control*), seeded from the state: the tab body builds lazily, routinely after a restore.
    sig_btn = reg.register("_bar_significance_btn", _ToggleSwitch("Show significance", bar_ctrl))
    sig_btn.setChecked(bool(ctx.state.plot.show_significance))
    sig_btn.setToolTip(
        "Draw significance brackets between group bars from the Statistics tab's "
        "pairwise tests. Run a test in Statistics first; brackets appear for the "
        "compared groups that match the current bars (grouped / pooled mode).")

    # What each bracket says. Beside the toggle that draws them rather than in
    # the Properties sidebar with the value labels: this is the one surface in
    # the app that draws a bracket, and the question "stars or the number?"
    # only arises once the brackets are on — which is the control directly
    # above it.
    from PySide6.QtWidgets import QComboBox as _QComboBox

    from widgets.labelled_field import LabelledField as _LabelledField
    from review.domain.significance import (
        SIGNIFICANCE_LABEL_MODE_NAMES, SIGNIFICANCE_LABEL_MODES,
    )
    # Its label above the box (ARCHITECTURE.md §8, *The page skeleton*), not painted inside it.
    sig_label_cb = reg.register("_bar_significance_label_cb", _QComboBox(bar_ctrl))
    for _mode in SIGNIFICANCE_LABEL_MODES:
        sig_label_cb.addItem(SIGNIFICANCE_LABEL_MODE_NAMES[_mode], _mode)
    _cur = str(ctx.state.plot.significance_label_mode or "stars")
    sig_label_cb.setCurrentIndex(
        max(0, sig_label_cb.findData(_cur)))
    sig_label_cb.setToolTip(
        "What the text over each significance bracket says — the asterisk "
        "ladder, the p-value itself, or both. A p-value that the Statistics "
        "tab adjusted for multiple comparisons is printed as 'p_BH', the same "
        "name that tab's report gives it.")

    def _on_significance_label_mode(_i=0):
        _cb = ctx.widgets.get_or_none("_bar_significance_label_cb")
        ctx.state.plot.significance_label_mode = str(_cb.currentData() or "stars")
        # Nothing to redraw when no bracket is on the figure — the mode only
        # decides what a bracket says, and the toggle below re-reads it.
        if ctx.state.plot.show_significance:
            redraw_bars(ctx)
    sig_label_cb.currentIndexChanged.connect(_on_significance_label_mode)
    # Usable only while the brackets are drawn, matching how the Smooth slider
    # above follows Violin: a live control that changes nothing on screen reads
    # as broken.
    sig_label_cb.setEnabled(bool(ctx.state.plot.show_significance))

    def _toggle_bar_significance(_=False):
        _sig = ctx.widgets.get_or_none("_bar_significance_btn")
        on = bool(_sig.isChecked())
        ctx.state.plot.show_significance = on
        _lbl = ctx.widgets.get_or_none("_bar_significance_label_cb")
        if _lbl is not None:
            _lbl.setEnabled(on)
        redraw_bars(ctx)
    sig_btn.clicked.connect(_toggle_bar_significance)
    _disp_lay.addWidget(sig_btn)
    _disp_lay.addWidget(_LabelledField("Bracket label", sig_label_cb))

    # ── the band's action zone, flush right ─────────────────────────────────
    bar_ctrl.add_action(_stats_btn)
    bar_ctrl.add_action(_disp_btn)

    # A command, enabled while there is a dragged order to reset (``_drag_reorder``).
    # On the Display page with the other ways the bars are laid out, not the band (#1375): the band
    # keeps what is plotted on one row.
    reset_order_btn = reg.register("_bar_reset_order_btn", buttons.quiet("Reset order", _disp_panel))
    reset_order_btn.setEnabled(ctx.state.plot.bar_order is not None)
    reset_order_btn.clicked.connect(lambda _=False: bar_reset_order(ctx))
    _disp_lay.addWidget(reset_order_btn)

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

    # Drag-to-reorder bars
    ctx.runtime.barplot.drag_state = {"active": False, "src_idx": -1, "cur_idx": -1}
    canvas.mpl_connect("button_press_event", partial(on_bar_drag_press, ctx))
    canvas.mpl_connect(
        "motion_notify_event",
        partial(on_bar_drag_motion, ctx, accent_color=theme.Colors.accent),
    )
    canvas.mpl_connect("button_release_event", partial(on_bar_drag_release, ctx))
