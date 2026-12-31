"""The Tracking page's widgets: the view tab bar, the control band, the status line, the figure and the table.

Built the way ``review/features/nanowell/tab_view.py`` builds its page: a view tab bar in the shell's mode band, one
control band whose controls are shown per view through their specs' ``visible`` predicates, a status line, one plot card
and the table, held in a stacked widget inside the empty-state wrapper. Every control writes the page state through
:mod:`.controller`; nothing here computes.

The Display page, the views' controls, the Detail tab's track viewer and the Table's contents are built by the rows that
own them; this module builds the places they go.
"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFrame, QLabel, QScrollArea, QSizePolicy, QTabBar, QVBoxLayout, QWidget

from review.features.export.service import export_cell_data_from
from review.features.tracking._narrow_watch import NarrowWatch
from review.features.tracking import controller as trc
from review.features.tracking import cells_view, controls, editor_view, renderer, table_view
from review.features.tracking.lineage_row_view import LineageRow
from review.features.tracking._roundtrip_controller import build_correct_button
from review.features.tracking.cell_scope_compute import cell_scope
from review.features.tracking.state import VIEW_LABELS, VIEWS
from review.features.tracking.viewer_view import BAND_KEY
from ui import theme
from ui.controls.binding import Binder
from ui.controls.build import ColumnRows, render_band, render_rows
from widgets.control_band import ControlBand
from widgets.notice import ATTENTION, Notice
from widgets.page_stack import LeastOfCurrentPageStack

_FIG_W, _FIG_H = 8.0, renderer.BASE_HEIGHT_IN

#: Each view's tab tooltip.
_VIEW_TIPS = {
    "traces": "A measurement against time, one thin line per track, with each well's and each group's mean over them.",
    "cells": "The whole field, every cell outlined: click a cell to follow its track on every view. Turn on Edit to "
             "correct the outlines and the tracks.",
    "lineage": "Family trees, one lineage or every one of a field: time along x, one branch per track, forks at divisions.",
    "divisions": "How long cell cycles take, how many divisions there are over time, and what fraction of the cells "
                 "present at the start divided.",
    "motility": "How fast the tracks move, how straight they go, how far they drift, and where they went.",
    "table": "One row per track: its start, its fate, its length and its movement.",
}


def view_index(view: str) -> int:
    """The tab index of *view* on the view bar; the first view for a key this build does not draw."""
    return VIEWS.index(view) if view in VIEWS else 0


def build_view_bar(ctx, view: str) -> QTabBar:
    """The page's view switch: a tab strip in the shell's mode band, like every other page's sub-tabs.

    The views are a page selector, so they sit where Plotting's, Home's, Image Browser's and Nanowells' sub-tabs sit
    and carry the ``PlottingSubTabs`` object name that ``theme.qss`` styles every nested page bar with. The views stay
    one page with one state (``TrackingState.view``): a tab click only writes the view through
    :func:`controller.set_view`.
    """
    from review.core.app_shell_view import register_page_tabs

    bar = QTabBar()
    bar.setObjectName("PlottingSubTabs")
    bar.setExpanding(False)
    bar.setElideMode(Qt.ElideNone)
    bar.setUsesScrollButtons(True)
    bar.setDrawBase(False)
    for i, key in enumerate(VIEWS):
        bar.addTab(VIEW_LABELS[key])
        bar.setTabData(i, key)
        bar.setTabToolTip(i, _VIEW_TIPS[key])
    bar.setCurrentIndex(view_index(view))
    bar.currentChanged.connect(lambda idx: trc.set_view(ctx, VIEWS[idx]) if 0 <= idx < len(VIEWS) else None)
    ctx.widgets.register("_tr_view_bar", bar)
    register_page_tabs(ctx.window, "Tracking", bar)
    return bar


def _pick_row(ctx, well: str, track_id: int) -> None:
    """A row the user selected in the Table: focus its track (the track's first timepoint), unless it is already the one."""
    if ctx.state.feature_slice("tracking").focus != (well, track_id):
        trc.set_focus(ctx, well, track_id)


def build_tracking_tab(ctx, parent: QWidget) -> None:
    from review.core.band_fixed_actions import finish_band
    from review.core.inspector_panels import make_popover_button
    from review.core.ui_helpers import (
        apply_plot_card_decorators, build_plot_save_menu, install_canvas_wheel_scroll, make_plot_area,
        make_style_button, wrap_with_empty_state,
    )
    from widgets.plot_card import PlotCard

    from review.core import inspector_service

    inspector_service.set_detail_hint(
        "Tracking", "No track selected. Click a line, branch, point, cell or table row to see its images.", when=trc.offers_pick)
    st = ctx.state.feature_slice("tracking")
    reg = ctx.widgets
    plot_area, plot_layout = make_plot_area(parent)
    main = QWidget(plot_area)
    plot_layout.addWidget(main, 1)
    layout = QVBoxLayout(main)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(0)
    band = ControlBand(plot_area)
    reg.register(BAND_KEY, band)          # the film's Z bar puts its phone *Show* item in it (viewer_view)

    view_bar = build_view_bar(ctx, st.view)

    binder = Binder(controls.TrackingStore(ctx))
    reg.register("_tr_binder", binder)
    render_band(band, [s for s in controls.SPECS if s.place.home == "band" and s.place.group != controls.LINEAGE_ROW],
                binder, registry=reg, group_titles=controls.BAND_HEADINGS)

    # The Display page: the Appearance controls of the views are laid out in it, as the Nanowells page lays out its own.
    display_btn, _display_panel, display_lay = make_popover_button("Display", band, ctx=ctx, root=True)
    display_btn.setToolTip("How the open view draws what was computed.")
    render_rows(ColumnRows(_display_panel, display_lay),
                [s for s in controls.SPECS if s.place.home == "appearance"], binder, registry=reg)
    display_lay.addStretch(1)

    # The band's actions, in order: Correct tracks, the Share menu, Display, Style, then the three fixed buttons.
    build_correct_button(ctx, band, main, lambda well, fov: editor_view.open_editor(ctx, well, fov))
    export_btn, _menu, _act = build_plot_save_menu(
        ctx, band, card_key="_tr_card", data_label="Save track table…",
        data_cb=lambda: trc.export_track_table(ctx),
        data_tooltip="Save the table of tracks for the selected wells, as the Table view lists it.",
        cells_cb=lambda: export_cell_data_from(
            ctx, cell_scope, unavailable="There are no tracked cells in the selected wells."))
    band.add_action(export_btn)
    band.add_action(display_btn)
    band.add_action(make_style_button(ctx, band, "tracking"))
    finish_band(band)
    layout.addWidget(band)

    notice = Notice("", "", main, severity=ATTENTION)
    notice.hide()
    reg.register("_tr_notice", notice)
    layout.addWidget(notice)

    lineage_row = LineageRow(ctx, binder, main)
    reg.register("_tr_lineage_row", lineage_row)
    reg.register("_tr_lineage_sync", lineage_row.sync)
    layout.addWidget(lineage_row)

    # One card for the four figure views, the table for the Table view, the field for the Cells view; the stack shows the one
    # the view needs.
    card = PlotCard(main, figsize=(_FIG_W, _FIG_H), constrained=False, header=False)
    card.setFigureTitle("")
    reg.register("_tr_card", card)
    reg.register("_tr_fig", card.figure)
    reg.register("_tr_canvas", card.canvas)
    card.canvas.setFocusPolicy(Qt.ClickFocus)
    apply_plot_card_decorators(ctx, card, "Tracking")
    card.plotThemeChanged.connect(lambda _m: trc.tr_redraw(ctx))
    card.canvas.mpl_connect("button_press_event", lambda event: trc.on_press(ctx, event))
    NarrowWatch(card.canvas, narrow=lambda: trc.narrow_figure(card.figure), drawn=lambda: st.narrow_drawn,
                redraw=lambda: trc.tr_redraw(ctx))

    table = table_view.build_table(main, lambda well, track_id: _pick_row(ctx, well, track_id))
    reg.register("_tr_table", table)

    # The card in a scroll area, as every other plot page's is: a view's figure pins the card to its panels' height
    # (Motility's six stacked panels are 2,289 px on a phone), and a card laid straight into the page made that the
    # window's least height, which every screen laid out under it.
    card_scroll = reg.register("_tr_card_scroll", QScrollArea(main))
    card_scroll.setWidgetResizable(True)
    card_scroll.setFrameShape(QFrame.NoFrame)
    card_scroll.setWidget(card)
    install_canvas_wheel_scroll(card.canvas, card_scroll)

    # The least height is the shown page's: the Cells view's 300 px held the Lineage view, which has a row over its figure,
    # taller than a phone held sideways.
    stack = LeastOfCurrentPageStack(main)
    cells_host = cells_view.build_host(ctx, main)
    stack.addWidget(card_scroll)
    stack.addWidget(table)
    stack.addWidget(cells_host)
    stack.setCurrentWidget({"table": table, "cells": cells_host}.get(st.view, card_scroll))
    figures = wrap_with_empty_state(ctx.window, stack, icon="move", reason=trc.tracking_empty_reason)
    layout.addWidget(figures, 1)

    status = QLabel("", plot_area)
    status.setWordWrap(True)
    status.setProperty("textRole", "help")
    status.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Maximum)
    status.setContentsMargins(theme.Metrics.page_inset, 0, 0, 0)       # every Review page's inset (ui.theme.Metrics)
    reg.register("_tr_status", status)
    layout.addWidget(status)

    def refresh_controls() -> None:
        binder.refresh()
        blocked = view_bar.blockSignals(True)
        try:
            view_bar.setCurrentIndex(view_index(st.view))
        finally:
            view_bar.blockSignals(blocked)
        trc.viewer_follows_figure(ctx)

    reg.register("_tr_refresh_controls", refresh_controls)
    # The track viewer is built by the controller when a track is first focused; the editor imports the controller,
    # so the controller reaches the editor's entry through this registration rather than an import of its own.
    reg.register("_tr_viewer_entry", lambda viewer: editor_view.add_entry(ctx, viewer))
    # The page's own area, never its band: phone layout lends the band to its Controls sheet, which hides it while the
    # page is on screen, and judged by the band the page would skip every read a selection asked for.
    reg.register("_tr_page_visible", plot_area.isVisible)
    reg.register("_tr_page", plot_area)         # what the inspector tells this page by, whichever view is open
    trc.follow_app_focus(ctx)                   # a cell focused on another page follows its track here (one focus)
    refresh_controls()
    round_trip = reg.get_or_none("_tr_roundtrip")
    if round_trip is not None:
        round_trip.dataset_changed()            # a return an earlier session left is found when the page is first built
