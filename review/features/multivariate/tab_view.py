"""Multivariate (higher-dimensional analysis) tab builder.

Assembles the tab's controls (mode tabs, dynamic feature picker, per-mode option
groups and the timepoint filter — specs in ``controls.py`` kept on the state by one
binder — and export/copy/save) and the matplotlib ``PlotCard``, then wires them to
the ``controller`` functions. Threads the frozen ``ViewerContext`` throughout —
feature state via ``ctx.state``, live objects via ``ctx.runtime.multivariate``, and
figure/canvas/widget handles via ``ctx.widgets`` (the registry stamps ``app._mv_*``
so legacy readers keep resolving), exactly like ``barplot/tab_view.py``.
"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QTabBar, QVBoxLayout, QWidget

from core.weak_slot import weak_ctx_slot
from review.core.band_fixed_actions import finish_band
from review.core.cell_lasso_view import make_lasso_button
from review.core.cell_picking import wire_cell_picking
from review.core import inspector_panels
from review.core.inspector_panels import make_spec_panel
from review.core.ui_helpers import (
    apply_plot_card_decorators, build_plot_save_menu, make_plot_area, make_style_button, no_selection_reason,
    wrap_with_empty_state,
)
from review.features.export.service import export_cell_data_from
from review.features.multivariate import controller as mv_ctrl
from review.features.multivariate import controls
from review.features.multivariate import state as mv_state
from review.features.multivariate.cell_scope_compute import cell_scope
from review.features.multivariate.feature_picker_view import features_summary
from ui.controls.binding import Binder
from ui.controls.build import ColumnRows, render_band, render_rows
from widgets.control_band import ControlBand

_FIG_W, _FIG_H, _DPI = 7.6, 6.6, 100

_MODE_ORDER = (
    (mv_state.MODE_CORRELATION, "Correlation"),
    (mv_state.MODE_DIMRED, "Dimension reduction"),
    (mv_state.MODE_CLUSTERING, "Clustering"),
    (mv_state.MODE_FACET, "Faceting"),
)

# Pixel geometry for this module's controls. Named rather than written
# inline so the number is stated once and a reader can see what it sizes
# (ARCHITECTURE §8: never hardcode a pixel size at a call site).
_KSPIN_MIN_W = 64


def build_multivariate_tab(ctx, parent: QWidget) -> None:
    from widgets.plot_card import PlotCard

    st = ctx.state.feature_slice("multivariate")
    # A8 burn-down: widget handles go through the WidgetRegistry
    # (``ctx.widgets``), which stamps ``app._mv_*`` so legacy readers resolve.
    reg = ctx.widgets

    layout = parent.layout()
    if layout is None:
        layout = QVBoxLayout(parent)
        parent.setLayout(layout)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(0)

    # The Properties sidebar needs a dock to slide out of, exactly as the other
    # plot tabs have. Without one this tab had no Properties button at all, and
    # its figure was the only one in the pane that could not be styled.
    plot_area, layout = make_plot_area(parent)
    parent = plot_area

    # ── the control band ────────────────────────────────────────────────────
    # One row where there were two: mode / features / standardize on the first
    # and the per-mode option groups plus the timepoint filter on the second.
    # Only one mode's option group is ever visible, and the band's flow skips a
    # hidden group, so the scope zone carries the mode's own controls and no
    # more.
    band = ControlBand(parent)

    # The four modes are views of the page, so they are its tabs, in the page-tab strip beside the window's
    # selector as the Nanowells views are — not a segmented control on the band (#1385 review row F11a, the user's
    # choice). One page, one state (``st.mode``): a tab click only writes the mode.
    mode_bar = _build_mode_tabs(ctx, st.mode)

    # The controls written as specs (``controls.SPECS``), rendered into their homes below and kept on the state by
    # one binder (``controller.refresh_controls``).
    store = controls.MultivariateStore(ctx)
    binder = reg.register("_mv_binder", Binder(store))

    def placed(home, section=""):
        return [s for s in controls.SPECS if s.place.home == home and (not section or s.place.section == section)]

    # Standardize and the column picker are specs, so the Features page is built for the inspector each time the row
    # opens and deleted when it leaves. Standardize changes the numbers the matrix is built from, so it is a Data
    # choice: with the columns it standardizes, not on Display and not on the band (which keeps the mode on one row;
    # #1375).
    def _build_features(panel, lay) -> None:
        built = render_rows(ColumnRows(panel, lay), placed("data", "Features"), binder, registry=reg)
        built["features"].widget.setObjectName("MvFeatureList")        # this opening's, not a deleted one's
        binder.refresh()

    feat_btn = make_spec_panel("Features", band, _build_features, ctx=ctx, tab="data",
                               summary=lambda: features_summary(ctx))
    feat_btn.setToolTip("Choose which per-cell feature columns form the matrix")
    binder.after_refresh(lambda: inspector_panels.refresh(feat_btn))
    reg.register("_mv_features_btn", feat_btn)
    band.add_action(feat_btn)

    export_btn, export_menu, _export_data_act = build_plot_save_menu(
        ctx, band,
        card_key="_mv_card",
        data_label="Save plot data…",
        data_cb=lambda: mv_ctrl.mv_export_csv(ctx),
        data_tooltip="The feature matrix as analysed",
        cells_cb=lambda: export_cell_data_from(
            ctx, cell_scope,
            unavailable="Tick at least one feature column first."),
    )
    band.add_action(export_btn)
    band.add_action(make_style_button(ctx, band, "multivariate"))
    # The row ends in the tab group Data · Appearance · Detail · Share on every page; a slot this page
    # does not use is a disabled button, never a gap.
    finish_band(band)

    # ── per-mode option groups + the timepoint filter ───────────────────────
    # Each mode's controls are shown only in that mode (the specs' ``visible``); the Timepoint filter is shared by all
    # four.
    render_band(band, placed("band"), binder, registry=reg)
    # The cluster count sits in a crowded row; reserve room for two digits + the up/down arrows, or the value clips.
    binder.widget("cluster_count").setMinimumWidth(_KSPIN_MIN_W)
    layout.addWidget(band)

    def _follow_mode() -> None:
        """The mode tab shows the mode the state holds (a restored view writes the state, then refreshes)."""
        index = next((i for i, (key, _l) in enumerate(_MODE_ORDER) if key == st.mode), 0)
        if mode_bar.currentIndex() != index:
            blocked = mode_bar.blockSignals(True)
            try:
                mode_bar.setCurrentIndex(index)
            finally:
                mode_bar.blockSignals(blocked)

    binder.after_refresh(_follow_mode)

    # ── the figure ───────────────────────────────────────────────────────────
    card = PlotCard(parent, figsize=(_FIG_W, _FIG_H), constrained=False,
                    header=False)
    card.setFigureTitle("")
    reg.register("_mv_card", card)
    reg.register("_mv_fig", card.figure)
    reg.register("_mv_canvas", card.canvas)
    # Lasso cells draws on this figure, so it is a tool under it rather than a band button (the user's decision,
    # #1375).
    card.toolbar.add_group(make_lasso_button(ctx, card.toolbar, "_mv_canvas", source="lasso · Multivariate"))
    # A click on a projected cell focuses it; the focused cell is ringed.
    wire_cell_picking(ctx, card.canvas, lambda: card.figure)
    apply_plot_card_decorators(ctx, card, "Multivariate")
    card.plotThemeChanged.connect(lambda _m: mv_ctrl.mv_recompute(ctx))
    # No ``text=`` override: this was the one site wording the no-dataset state
    # differently from the other eleven, and the point of the shared placeholder
    # is that the same state reads the same everywhere.
    #
    # The selection gate is what separates two causes that were previously
    # indistinguishable here — with four wells selected and no feature columns
    # this tab showed the *identical* "Select one or more feature columns" line
    # it showed with no wells at all. Now: no wells gets the placeholder, and
    # that message means what it says.
    layout.addWidget(wrap_with_empty_state(
        ctx.window, card, icon="scatter-chart",
        reason=no_selection_reason(
            hint="Click wells on the plate at the left, "
                 "then pick columns under Features.",
        ),
    ), 1)

    mv_ctrl.mv_refresh_inputs(ctx)


def _build_mode_tabs(ctx, mode: str):
    """The page's four modes as its tabs (``_mv_mode_bar``), styled and mounted as every page's view tabs are."""
    from review.core.app_shell_view import register_page_tabs

    bar = QTabBar()
    bar.setObjectName("PlottingSubTabs")
    bar.setExpanding(False)
    bar.setElideMode(Qt.ElideNone)
    bar.setUsesScrollButtons(True)
    bar.setDrawBase(False)
    for i, (key, label) in enumerate(_MODE_ORDER):
        bar.addTab(label)
        bar.setTabData(i, key)
    bar.setCurrentIndex(next((i for i, (key, _l) in enumerate(_MODE_ORDER) if key == mode), 0))
    # The bar has no parent until the shell mounts it, so its connection names the context weakly (``core.weak_slot``).
    bar.currentChanged.connect(weak_ctx_slot(
        ctx, lambda live, idx: mv_ctrl.mv_set_mode(live, _MODE_ORDER[idx][0]) if 0 <= idx < len(_MODE_ORDER) else None))
    ctx.widgets.register("_mv_mode_bar", bar)
    register_page_tabs(ctx.window, "Multivariate", bar)
    return bar
