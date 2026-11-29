"""Heat Map tab builder.

User-defined R×C grid colored by a chosen metric for one timepoint, with a
slider to scrub through time and click-to-select wells.
"""

from __future__ import annotations

from review.core.channel_state_controller import on_plot_channel_selected



from PySide6.QtWidgets import (
    QComboBox, QInputDialog, QLabel,
    QVBoxLayout, QWidget,
)

from review.core.inspector_panels import make_popover_button
from review.core.ui_helpers import (
    build_plot_save_menu,
    make_plot_area,
    make_style_button,
    plotting_band_slot,
)
from review.core.channel_state_controller import refresh_metric_combo_for_channel
from review.features.export.service import (
    export_cell_data_from, export_heatmap_data)
from review.features.heatmap.cell_scope_compute import cell_scope
from review.features.heatmap.labels_view import build_labels_row, label_text, rename_label
from review.features.heatmap.layout_view import build_heatmap_layout_editor
from review.core.channel_state_controller import refresh_heatmap_aggregation_options
from core.safe import swallowed

# Pixel geometry for this module's controls. Named rather than written
# inline so the number is stated once and a reader can see what it sizes
# (ARCHITECTURE §8: never hardcode a pixel size at a call site).
_CHAN_CB_MIN_W = 220
_CMAP_CB_MAX_W = 220


_CMAP_OPTIONS = ["viridis", "magma", "coolwarm", "RdYlBu_r", "Greys"]



def build_heatmap_tab(ctx, parent: QWidget) -> None:
    # Defer matplotlib + heatmap_controller imports until the tab actually
    # builds. heatmap_controller pulls in matplotlib.patches and numpy at
    # module load, so importing it lazily keeps utility entry points like
    # ``refresh_heatmap_timepoints`` cheap.
    from review.features.heatmap.controller import heatmap_empty_reason
    # A8 burn-down: widget handles go through the WidgetRegistry (``ctx.widgets``),
    # which also stamps ``app._<name>`` so legacy ``app._heatmap_*`` readers in the
    # heatmap controller keep resolving. Non-widget state (scale mode / flags /
    # caches) and behaviour calls still reach the app — a later layer.
    reg = ctx.widgets

    layout = parent.layout()
    if layout is None:
        layout = QVBoxLayout(parent)
        parent.setLayout(layout)
    layout.setContentsMargins(0, 0, 0, 0)

    plot_area, layout = make_plot_area(parent)
    parent = plot_area

    # ── The control band ────────────────────────────────────────────────────
    # One row, the same one every Review tab uses. This tab used to spend three
    # rows and a separator on its controls: channel/aggregation, then
    # colour-map/scale/vmin/vmax/transpose/rep-set/log, then a full-width
    # timepoint slider. The colouring controls are appearance, not scope, so
    # they are the Appearance tab; the rep-set average changes each cell's number,
    # so it is the Data tab's Statistics row. What is left fits one row at every
    # width. The grid-layout editor is a panel in the plot's right dock, opened
    # by the band's Layout toggle (``layout_view.py``), so the band stays the
    # one row every other tab has.
    band = plotting_band_slot(ctx, "Heat Map")

    # Channel combo hidden — the Plotting band's channel combo is the only
    # visible channel control. See line_graphs_tab_view.py for rationale.
    chan_cb = reg.register("_chan_cb_heatmap", QComboBox(parent))
    chan_cb.addItems(["GFP"])
    chan_cb.setMinimumWidth(_CHAN_CB_MIN_W)
    chan_cb.currentIndexChanged.connect(
        lambda _i, _src=chan_cb: on_plot_channel_selected(ctx, _src)
    )
    chan_cb.hide()

    # The controls written as specs (``controls.SPECS``), rendered into their homes below and kept on the state by one
    # binder (``controller.refresh_controls``). The Plotting band's Property combo is the single source of truth for
    # which CSV column drives the heatmap — the per-tab Property combo that used to live here was confusing — so only
    # the Aggregation stays local. The Timepoint is a band control like every other Review page's: the shared focus
    # timepoint, which this page and Distribution agree on.
    from review.features.heatmap import controls
    from ui.controls.binding import Binder
    from ui.controls.build import ColumnRows, render_band, render_rows

    specs = controls.SPECS
    binder = reg.register("_heatmap_binder", Binder(controls.HeatmapStore(ctx)))

    def placed(home, section=""):
        return [s for s in specs if s.place.home == home and (not section or s.place.section == section)]

    render_band(band, placed("band"), binder, registry=reg)

    # ── Display popover: everything about how the grid is drawn ─────────────
    # These change the figure's appearance rather than what it is showing, and
    # they are set once and left. One click is the right price for the row.
    # Not only colour any more: the per-cell ``±`` and the sample-map tick
    # labels are appearance by the same test and live here too.
    display_btn, disp, disp_l = make_popover_button("Display", band, ctx=ctx, root=True)
    display_btn.setToolTip(
        "Color map, scale, transpose, log scale, per-cell error and tick labels")

    disp_l.addWidget(QLabel("Color map", disp))
    # v2: LutSelector (gradient strip + name + searchable popover + reverse-LUT
    # button) in place of the legacy QComboBox of mpl colormap names.
    from widgets.lut_selector import LutSelector
    cmap_cb = reg.register("_heatmap_cmap_cb", LutSelector(disp))
    from review.core.inspector_pages import wire_lut_selector
    wire_lut_selector(ctx, cmap_cb, key="heatmap/colour_map")
    # Seed with the first option (matches the legacy default).
    _initial_cmap = _CMAP_OPTIONS[0] if _CMAP_OPTIONS else "viridis"
    _initial_rev = _initial_cmap.endswith("_r")
    cmap_cb.setLut(_initial_cmap[:-2] if _initial_rev else _initial_cmap,
                   reversed=_initial_rev)
    cmap_cb.setMaximumWidth(_CMAP_CB_MAX_W)
    cmap_cb.lutChanged.connect(lambda *_a: _on_cmap_changed(ctx))
    disp_l.addWidget(cmap_cb)

    render_rows(ColumnRows(disp, disp_l), placed("appearance"), binder, registry=reg)

    # Statistics, on the Data tab: the replicate-set average changes the number each cell of the grid holds, and
    # the error statistic and its replicate unit decide the ``±`` that Show ± error prints — all three change
    # what is computed, not how it is drawn (``review/core/statistics_panel.py``). The page's own two controls
    # (Aggregation, then Rep-set avg) sit above the shared toggles.
    from review.core.statistics_panel import make_statistics_panel
    stats_btn, stats_panel, stats_l = make_statistics_panel(
        ctx, band, tooltip="How each cell's number is computed: a replicate set's average in place of its wells', "
                           "and the statistic (SEM or SD) and replicate unit of the ± that Show ± error prints")
    own_stats = QWidget(stats_panel)
    own_l = QVBoxLayout(own_stats)
    own_l.setContentsMargins(0, 0, 0, 0)
    own_l.setSpacing(stats_l.spacing())
    render_rows(ColumnRows(own_stats, own_l), placed("data", "Statistics"), binder, registry=reg)
    stats_l.insertWidget(0, own_stats)

    # The Layout toggle first in the action zone, so Display / Save /
    # Properties stay flush to the right edge where every other tab has them.
    disp_l.addWidget(build_labels_row(ctx, disp))

    band.add_action(build_heatmap_layout_editor(ctx, band))
    band.add_action(stats_btn)
    band.add_action(display_btn)

    export_btn, export_menu, _export_data_act = build_plot_save_menu(
        ctx, band,
        card_key="_heatmap_card",
        data_label="Save plot data…",
        data_cb=lambda: export_heatmap_data(ctx),
        cells_cb=lambda: export_cell_data_from(
            ctx, cell_scope,
            unavailable="Draw the heat map first — the export follows the grid on screen."),
    )
    band.add_action(export_btn)

    band.add_action(make_style_button(ctx, band, "heatmap"))

    # The row ends in the tab group Data · Appearance · Detail · Share on every page; a slot this page

    # does not use is a disabled button, never a gap.

    from review.core.band_fixed_actions import finish_band

    finish_band(band)


    # ── Figure (in a v2 PlotCard — card chrome + MplToolbar) ────────────────
    from widgets.plot_card import PlotCard
    card = PlotCard(parent, figsize=(8.0, 6.0), constrained=False, header=False)
    from review.core.ui_helpers import apply_plot_card_decorators
    apply_plot_card_decorators(ctx, card, "Heat Map")
    # No card header. It was built, given a plot-type switcher duplicating the
    # tab bar directly above it, and then hidden — chrome that cost a widget
    # tree and showed nothing.
    card.setFigureTitle("")
    reg.register("_heatmap_card", card)
    fig = reg.register("_heatmap_fig", card.figure)
    ax = reg.register("_heatmap_ax", fig.add_subplot(1, 1, 1))
    # Reserve top margin for the (sometimes long) title so it doesn't get
    # cropped — the default ``top=0.9`` clipped titles like
    # "MCHERRY Mean Intensity — Mean above threshold — t = 12 h".
    # The right margin holds the colour bar's numbers and its label beside the bar: at 0.94 a two-line label ran
    # 4 px past the figure's right edge at a desk with the inspector open.
    fig.subplots_adjust(top=0.88, bottom=0.10, left=0.10, right=0.91)
    # Reserve a persistent colorbar axes via make_axes_locatable so each
    # redraw can refill it in place. Letting fig.colorbar(im, ax=ax)
    # allocate a fresh axes every redraw was the cause of the heatmap
    # plot shrinking and drifting left on every refresh — matplotlib does
    # not restore the original ax position when the colorbar is removed.
    from mpl_toolkits.axes_grid1 import make_axes_locatable
    divider = make_axes_locatable(ax)
    reg.register("_heatmap_cax", divider.append_axes("right", size="4%", pad=0.08))
    canvas = reg.register("_heatmap_canvas", card.canvas)
    # No shared band controls on the card. The heat map does report a spread —
    # ``Display ▾ → Show ± error`` prints each cell's, across the same
    # replicates and under the same SD/SEM choice the bar and line plots use —
    # but it draws no *band*, and both settings that govern it are app-wide and
    # already reachable from this tab's Properties → Statistics. Duplicating
    # them on the card would put two controls for one setting on one screen.
    card.setControlsWidget(None)
    # NOTE: don't trigger a redraw on theme change — heatmap_controller doesn't
    # use plot_style.apply_ax_style (it has its own inline ax styling), so a
    # redraw would wipe the widget-side theme styling that setPlotTheme already
    # applied. Let PlotCard.setPlotTheme's apply_axes_style walk stand.
    # Deliberately *not* gated on the plate selection. This page draws whatever
    # its layout holds and reads the selection only to outline cells, so gating
    # it that way would hide a fully populated saved heat map the moment the
    # user cleared the plate. What it can genuinely have nothing to show for is
    # an empty layout — see ``heatmap_empty_reason``.
    from review.core.ui_helpers import wrap_with_empty_state
    layout.addWidget(wrap_with_empty_state(
        ctx.window, card, icon="layout-grid",
        reason=heatmap_empty_reason,
    ), 1)

    # ── Mouse hooks ─────────────────────────────────────────────────────────
    # Unified press handler: label-drag first, then double-click rename, then
    # normal cell selection.  A single connection keeps ordering deterministic.
    canvas.mpl_connect("button_press_event",
                       lambda evt: _on_canvas_press(ctx, evt))
    canvas.mpl_connect("motion_notify_event",
                       lambda evt: _on_canvas_motion(ctx, evt))
    canvas.mpl_connect("button_release_event",
                       lambda evt: _on_canvas_release(ctx, evt))

    refresh_heatmap_timepoints(ctx)
    binder.refresh()

    # Push any settings loaded from heatmap_layouts.json into the widgets.
    try:
        from review.persistence.heatmap_layouts import apply_persisted_settings
        apply_persisted_settings(ctx)
    except Exception:
        swallowed()  # was: pass (silent except)

    # Refresh the global Property combo + heatmap aggregation enable
    # state so the heatmap's first render reflects the canonical
    # ``_active_metric`` (ratio channels disable the global combo and
    # collapse it to ``Calculated Val``; non-MFI properties grey out
    # threshold-based aggregations).
    # A8: these took app-method hasattr guards that were always False
    # (ReviewApp has no _refresh_metric_combo_for_channel /
    # _refresh_heatmap_aggregation_options methods — bound nowhere), so this
    # first-render Property-combo + aggregation sync silently never ran. Both
    # core fns now take ctx and self-guard on a missing combo, so call them
    # directly (still swallow-wrapped) to realise the documented intent.
    try:
        refresh_metric_combo_for_channel(ctx)
        refresh_heatmap_aggregation_options(ctx)
    except Exception:
        swallowed()  # was: pass (silent except)
    # Bust any caches that might hold a stale "no values" result from
    # before the tab was fully built (data load timing can leave the
    # global colormap range cache populated with NaNs, which produced
    # empty cells until the user wiggled the channel).
    ctx.runtime.heatmap.global_range_cache = None
    from review.core.selection_controller import invalidate_stats_cache
    invalidate_stats_cache(ctx)
    _redraw(ctx)


# ── helpers attached or referenced from runtime_app ─────────────────────────

def refresh_heatmap_timepoints(ctx, *, redraw: bool = True) -> None:
    """The timepoints of a newly loaded dataset: the page's timepoint list is re-read from the plate, and its controls
    re-read from the state (``controller.refresh_controls``), the Timepoint among them. The timepoint shown is the one
    nearest the shared focus timepoint (N5) when one is set, so opening Heat Map after picking a timepoint on
    Distribution lands on the same point; else the first."""
    # A8-teardown T3: modern infrastructure — the binder via ``ctx.widgets``, the timepoint values via the heatmap
    # slice, focus via the ctx leaves. The onward ``_redraw`` is the one render handoff residual (the heatmap render
    # tree still takes ``app`` — a later one-feature pass).
    if not ctx.widgets.has("_heatmap_binder"):
        return
    try:
        from review.features.scatter.controller import get_all_timepoints
        tps = list(get_all_timepoints(ctx))
    except Exception:
        tps = []
    ctx.state.heatmap.tp_values = tps
    from review.features.heatmap.controller import refresh_controls
    refresh_controls(ctx)
    # ``redraw=False`` from the tab's own activation, which draws right after.
    if redraw:
        _redraw(ctx)


def _on_cmap_changed(ctx) -> None:
    cb = ctx.widgets.get_or_none("_heatmap_cmap_cb")
    if cb is not None:
        if hasattr(cb, "lut"):
            name = cb.lut() or ""
            if hasattr(cb, "isReversed") and cb.isReversed():
                name = f"{name}_r"
        else:
            name = str(cb.currentText() or "")
        ctx.state.heatmap.cmap_name = name
    from review.features.heatmap.controller import persist_settings
    persist_settings(ctx)
    _redraw(ctx)


def _on_label_double_click(ctx, evt) -> None:
    """Edit a row/col tick label inline when double-clicked."""
    if not getattr(evt, "dblclick", False):
        return
    ax = ctx.widgets.get_or_none("_heatmap_ax")
    if ax is None:
        return
    # Collect tick labels to hit-test against pixel positions.
    canvas = ctx.widgets.get_or_none("_heatmap_canvas")
    if canvas is None:
        return
    renderer = canvas.get_renderer()
    target = None  # ("row", index) or ("col", index)
    for i, lbl in enumerate(ax.get_xticklabels()):
        try:
            bb = lbl.get_window_extent(renderer=renderer)
        except Exception:
            swallowed()  # silent except
            continue
        if bb.contains(evt.x, evt.y):
            target = ("col", i)
            break
    if target is None:
        for i, lbl in enumerate(ax.get_yticklabels()):
            try:
                bb = lbl.get_window_extent(renderer=renderer)
            except Exception:
                swallowed()  # silent except
                continue
            if bb.contains(evt.x, evt.y):
                target = ("row", i)
                break
    if target is None:
        return
    kind, idx = target
    prompt = f"Row {idx + 1} label:" if kind == "row" else f"Column {idx + 1} label:"
    new_text, ok = QInputDialog.getText(
        ctx.window,
        "Edit label", prompt, text=label_text(ctx, kind, idx),
    )
    if not ok:
        return
    rename_label(ctx, kind, idx, new_text)


def _on_canvas_press(ctx, evt) -> None:
    from review.features.heatmap.controller import on_heatmap_label_drag_press, on_heatmap_click
    # Label drag takes priority; double-click rename is next; cell select last.
    if on_heatmap_label_drag_press(ctx, evt):
        return
    if getattr(evt, "dblclick", False):
        _on_label_double_click(ctx, evt)
        return
    on_heatmap_click(ctx, evt)


def _on_canvas_motion(ctx, evt) -> None:
    # Motion over the grid drives the label-drag highlight and nothing else.
    # Hovering a cell deliberately writes no readout: the control band is a row
    # of persistent controls, and a per-cell well/value string appearing in it
    # resized the row and pushed the threshold control out of reach.
    from review.features.heatmap.controller import on_heatmap_label_drag_motion
    on_heatmap_label_drag_motion(ctx, evt)


def _on_canvas_release(ctx, evt) -> None:
    from review.features.heatmap.controller import on_heatmap_label_drag_release
    on_heatmap_label_drag_release(ctx, evt)


def _redraw(ctx) -> None:
    from review.features.heatmap.controller import redraw_heatmap
    redraw_heatmap(ctx)
