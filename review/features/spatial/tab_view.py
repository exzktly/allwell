"""Spatial-analysis tab builder.

Assembles the tab's controls (level, viz, metric, timepoint, colony and summary
choices — specs in ``controls.py`` kept on the state by one binder — and
export/copy/save) and the matplotlib ``PlotCard``. Widget handles go through
``ctx.widgets`` (which stamps ``app._sp_*`` so legacy readers resolve). Controller and renderer signatures take the ``ViewerContext``
directly — no unwrap and no lambda reach-throughs.
"""

from __future__ import annotations

from PySide6.QtWidgets import QWidget

from review.core.band_fixed_actions import finish_band
from review.core.cell_lasso_view import make_lasso_button
from review.core.cell_picking import wire_cell_picking
from review.core.inspector_panels import make_popover_button
from review.core.ui_helpers import (
    apply_plot_card_decorators, build_plot_save_menu, make_plot_area, make_style_button, wrap_with_empty_state,
)
from review.features.export.service import export_cell_data_from
from review.features.spatial import controller as sp_ctrl
from review.features.spatial import controls
from review.features.spatial.cell_scope_compute import cell_scope
from review.features.spatial.renderer import grid_is_stale, render_spatial
from ui.controls.binding import Binder
from ui.controls.build import ColumnRows, render_band, render_rows
from widgets.control_band import ControlBand
from widgets.icons import make_icon
from widgets.spin_box import DoubleSpinBox

_FIG_W, _FIG_H = 7.6, 6.6


#: Milliseconds a resize must settle before the page checks its grid of wells.
_REGRID_MS = 250


def build_spatial_tab(ctx, parent: QWidget) -> None:
    from widgets.plot_card import PlotCard

    st = ctx.state.feature_slice("spatial")
    reg = ctx.widgets

    # The tab body builds inside the plot area (left of the Properties dock).
    # There is one control row: the shared band. This tab used to spend two —
    # level/viz/metric/timepoint on the first, colony-detection and summary
    # parameters on the second — but the parameter groups are shown only when
    # the current (level, viz) actually consumes them, and the band's flow skips
    # a hidden group, so at any one setting the row carries a handful of live
    # controls and wraps only when the pane is genuinely too narrow.
    plot_area, layout = make_plot_area(parent)
    parent = plot_area
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(0)

    band = ControlBand(parent)

    store = controls.SpatialStore(ctx)
    binder = reg.register("_sp_binder", Binder(store))
    specs = {spec.id: spec for spec in controls.SPECS}

    def band_specs(*ids):
        return [specs[i] for i in ids]

    render_band(band, band_specs("level", "viz", "metric", "timepoint"), binder, registry=reg)

    # On the page's Display page, not the band (the user's decision, #1375): the per-frame levels
    # recompute on every change, so the button matters only at Summary level, and the band keeps the data choices
    # on one row.
    display_btn, display_panel, display_lay = make_popover_button("Display", band, ctx=ctx, root=True)
    display_btn.setToolTip("Recompute the map")
    reg.register("_sp_display_btn", display_btn)
    # Labelled, not a bare tick. A "✓" button says nothing about what it does; this one forces a fresh compute, and
    # the glyph now says so too.
    drawn = render_rows(ColumnRows(display_panel, display_lay), [specs["recompute"]], binder, registry=reg)
    drawn["recompute"].widget.setIcon(make_icon("refresh-cw", 14))
    display_lay.addStretch(1)
    band.add_action(display_btn)

    export_btn, export_menu, export_csv_act = build_plot_save_menu(
        ctx, band,
        card_key="_sp_card",
        data_label="Save summary data…",
        data_cb=lambda: sp_ctrl.sp_export_summary_csv(ctx),
        data_tooltip="Summary level only",
        cells_cb=lambda: export_cell_data_from(
            ctx, cell_scope,
            unavailable="Draw the tab first — the export follows the level and "
                        "frame on screen."),
    )
    reg.register("_sp_export_btn", export_btn)
    reg.register("_sp_export_csv_act", export_csv_act)
    band.add_action(export_btn)
    band.add_action(make_style_button(ctx, band, "spatial"))
    # The row ends in the tab group Data · Appearance · Detail · Share on every page; a slot this page
    # does not use is a disabled button, never a gap.
    finish_band(band)

    # ── parameters: colony detection, boundary, summary display ─────────────
    # Each group is shown only when the current (level, viz) actually consumes it (the specs' ``visible``, and
    # ``controls.SpatialStore.show_colonies`` / ``show_boundary`` for the two decimal fields no spec kind covers), and
    # the band's flow skips a hidden group, so the row never carries an irrelevant knob.
    render_band(band, band_specs("method"), binder, registry=reg)

    eps_spin = DoubleSpinBox()
    eps_spin.setRange(0.5, 20.0)
    eps_spin.setSingleStep(0.5)
    eps_spin.setDecimals(2)
    eps_spin.setValue(float(st.colony_eps_mult))
    eps_spin.setToolTip(
        "Colony-membership radius ε as a multiple of the median "
        "nearest-neighbour distance in this frame. Self-scales to the "
        "well's density — the same multiplier gives roughly the same "
        "'grain' of clustering whether cells are packed or sparse.\n"
        "Larger ε → fewer, bigger colonies. Smaller ε → more, tighter "
        "colonies (and more noise cells under DBSCAN)."
    )
    eps_spin.valueChanged.connect(lambda v: sp_ctrl.sp_set_colony_eps_mult(ctx, v))
    reg.register("_sp_eps_spin", eps_spin)
    grp_eps = band.add_scope("ε ×median NND", eps_spin)

    render_band(band, band_specs("min_samples"), binder, registry=reg)

    bnd_spin = DoubleSpinBox()
    bnd_spin.setRange(1.0, 50.0)
    bnd_spin.setSingleStep(1.0)
    bnd_spin.setDecimals(1)
    bnd_spin.setValue(float(st.boundary_pct))
    bnd_spin.setToolTip(
        "Fraction of each colony's cells (per colony, by percentile of "
        "distance-to-hull-edge) tagged 'boundary'. Drives the "
        "Boundary-vs-Interior violin split; 20 % is a sensible default."
    )
    bnd_spin.valueChanged.connect(lambda v: sp_ctrl.sp_set_boundary_pct(ctx, v))
    reg.register("_sp_boundary_spin", bnd_spin)
    grp_bnd = band.add_scope("Boundary %", bnd_spin)

    # Summary-only controls: which FrameSummary field to project + heatmap / line-plot toggle. Shown only at Summary
    # level, alongside the colony detection params (which still matter — one DBSCAN per frame).
    render_band(band, band_specs("summary_metric", "summary_display"), binder, registry=reg)

    layout.addWidget(band)

    def _follow_state() -> None:
        """What the two hand-built fields and the shared export menu take from the level and visualisation."""
        grp_eps.setVisible(store.show_colonies())
        grp_bnd.setVisible(store.show_boundary())
        export_csv_act.setEnabled(store.at_summary())

    binder.after_refresh(_follow_state)

    # ── the figure ───────────────────────────────────────────────────────────
    card = PlotCard(parent, figsize=(_FIG_W, _FIG_H), constrained=False,
                    header=False)
    card.setFigureTitle("")
    reg.register("_sp_card", card)
    reg.register("_sp_fig", card.figure)
    reg.register("_sp_canvas", card.canvas)
    # Lasso cells draws on this figure, so it is a tool under it rather than a band button (the user's decision,
    # #1375) — where the Nanowells Array view keeps its canvas tools.
    card.toolbar.add_group(make_lasso_button(ctx, card.toolbar, "_sp_canvas", source="lasso · Spatial map"))
    # A click on a cell in a well map focuses it; the focused cell is ringed.
    wire_cell_picking(ctx, card.canvas, lambda: card.figure)
    apply_plot_card_decorators(ctx, card, "Spatial")
    # Rendered again once a resize has settled, when the grid of wells no longer suits the figure's new shape (a phone
    # turned, its sheet opened): the grid is chosen as the page renders (``renderer.grid_is_stale``).
    from PySide6.QtCore import QTimer

    regrid = QTimer(card)
    regrid.setSingleShot(True)
    regrid.setInterval(_REGRID_MS)
    # ``render_spatial`` itself: the controller's re-render needs a computed result, which the per-well maps do not
    # keep, so through it the grid was never laid out again.
    regrid.timeout.connect(lambda: render_spatial(ctx) if grid_is_stale(card.figure) else None)
    card.canvas.mpl_connect("resize_event", lambda _event: regrid.start())
    card.plotThemeChanged.connect(lambda _m: sp_ctrl.sp_recompute(ctx))
    layout.addWidget(wrap_with_empty_state(
        ctx.window, card, icon="waypoints",
        reason=sp_ctrl.spatial_empty_reason,
    ), 1)

    store.reload()
    binder.refresh()
