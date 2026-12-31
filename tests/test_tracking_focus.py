"""Row J10: the focus state, ``set_focus`` and ``clear_focus``, what clears the focus, and the track viewer they show and close.

What is not here, and lands later: picking (a press sent to the canvas), Saved Plots, and every assertion that names
the track viewer (row K1). The focused lineage's highlight (the artist with ``gid`` ``focus:A01:6`` in the Lineage
view) is asserted by the row that finishes J10, beside the click that reaches it.

Page tests build through ``tests/_minimal_shell.py::build_page`` and read the figure back: the artists' ``gid``, not the
model behind them. ``gfp_mean_intensity`` of a cell is the fixture's ``base + 10 * index + n``, so track 6 (the
nucleus-3 segment, timepoint indices 4 to 7) reads 143, 153, 163, 173.
"""

from __future__ import annotations

import pytest

from tests._minimal_shell import build_page
from tests.fixtures.tracked_dataset import build_tracked_dataset

pytest.importorskip("tifffile")


@pytest.fixture(autouse=False)
def clean_memo():
    from review.data import track_store

    track_store.clear_memo()
    yield track_store
    track_store.clear_memo()


def _show(qtbot, tmp_path, *wells, shown=None, **kwargs):
    """A built Tracking page over *wells*, GFP chosen, the first of *wells* (or *shown*) selected and collected."""
    from review.data.metric_labels import METRIC_KEY_TO_LABEL
    from review.features.tracking import controller

    kwargs.setdefault("fovs", ("001",))
    kwargs.setdefault("gap_fov", None)
    ds = build_tracked_dataset(tmp_path / "ds", wells=wells, **kwargs)
    ctx = build_page(qtbot, "Tracking", ds.out_dir)[0]
    ctx.window.show()
    qtbot.waitExposed(ctx.window)
    st = ctx.state.feature_slice("tracking")
    st.channel, st.metric, st.min_steps = "GFP", METRIC_KEY_TO_LABEL["mean_intensity"], 0
    chosen = tuple(shown or wells[:1])
    ctx.state.selection.selected_wells = set(chosen)
    controller.tr_on_selection_changed(ctx)
    qtbot.waitUntil(lambda: st.bridge is None and st.data is not None and set(chosen) <= set(st.data), timeout=10000)
    return ctx, st


def _gids(ctx) -> set[str]:
    return {a.get_gid() for ax in ctx.widgets.get("_tr_fig").axes for a in ax.get_lines() if a.get_gid()}


def test_set_focus_records_the_track_and_its_first_timepoint_and_draws_it_last(qtbot, tmp_path, clean_memo):
    from review.features.tracking import controller

    ctx, st = _show(qtbot, tmp_path, "A01")
    assert (st.focus, st.frame) == (None, None)
    assert "focus:A01:6" not in _gids(ctx)
    controller.set_focus(ctx, "A01", 6)
    assert st.focus == ("A01", 6)
    assert st.frame == "02h00m"                       # track 6 starts at timepoint index 4 of 0.5 h
    lines = [ln for ax in ctx.widgets.get("_tr_fig").axes for ln in ax.get_lines() if ln.get_gid() == "focus:A01:6"]
    assert [ln.get_ydata().tolist() for ln in lines] == [[143, 153, 163, 173]]


def test_set_focus_takes_the_given_timepoint_over_the_track_s_first(qtbot, tmp_path, clean_memo):
    from review.features.tracking import controller

    ctx, st = _show(qtbot, tmp_path, "A01")
    controller.set_focus(ctx, "A01", 6, timepoint="02h30m")
    assert (st.focus, st.frame) == (("A01", 6), "02h30m")
    controller.set_focus(ctx, "A01", 7)
    assert (st.focus, st.frame) == (("A01", 7), "02h00m")      # a new track starts at its own first timepoint
    assert "focus:A01:6" not in _gids(ctx) and "focus:A01:7" in _gids(ctx)


def test_clear_focus_forgets_the_track_the_frame_and_the_drawing(qtbot, tmp_path, clean_memo):
    from review.features.tracking import controller

    ctx, st = _show(qtbot, tmp_path, "A01")
    controller.set_focus(ctx, "A01", 6, timepoint="02h30m")
    controller.clear_focus(ctx)
    assert (st.focus, st.frame) == (None, None)
    assert not [g for g in _gids(ctx) if g.startswith("focus")]
    assert "track:A01:6" in _gids(ctx)                # the track itself is still drawn, as every other


def test_picking_the_focused_track_again_opens_detail_and_a_redraw_never_does(qtbot, tmp_path, clean_memo):
    from review.core import inspector_service
    from review.features.tracking import controller

    ctx, st = _show(qtbot, tmp_path, "A01")
    controller.set_focus(ctx, "A01", 6, timepoint="02h30m")
    viewer = ctx.widgets.get("_tr_viewer")
    assert viewer.focused_track() == ("A01", 6) and viewer.current_timepoint() == "02h30m"
    insp = inspector_service.inspector(ctx)
    assert insp.tabWidget("detail") is viewer and inspector_service.is_open(ctx)
    inspector_service.close(ctx)
    controller.show_viewer(ctx)                                         # a redraw, and a landed collection
    controller.tr_redraw(ctx)
    controller._landed(ctx)
    assert not inspector_service.is_open(ctx)
    controller.set_focus(ctx, "A01", 6, timepoint="03h00m")             # the same track, picked
    assert inspector_service.is_open(ctx) and insp.currentTab() == "detail"
    inspector_service.close(ctx)
    controller.set_focus(ctx, "A01", 1)
    assert viewer.focused_track() == ("A01", 1) and inspector_service.is_open(ctx)


def test_a_click_on_the_focused_track_with_data_on_show_opens_detail(qtbot, tmp_path, clean_memo):
    from review.core import inspector_service

    ctx, st, viewer = _k5_page(qtbot, tmp_path, clean_memo)
    insp = inspector_service.inspector(ctx)
    assert inspector_service.open_tab(ctx, "data") and insp.currentTab() == "data"
    _press(ctx, *_vertex_pixels(ctx, st, ("A01", 6), (3.5, 173)))
    assert insp.currentTab() == "detail" and insp.currentWidget() is viewer


def test_picking_the_focused_track_again_on_cells_opens_nothing(qtbot, tmp_path, clean_memo):
    from review.core import inspector_service
    from review.features.tracking import controller

    ctx, st = _show(qtbot, tmp_path, "A01")
    controller.set_view(ctx, "cells")
    controller.set_focus(ctx, "A01", 6)
    inspector_service.close(ctx)
    controller.set_focus(ctx, "A01", 6)
    assert not inspector_service.is_open(ctx)


def test_the_focused_track_is_on_detail_again_after_another_page_until_the_focus_is_cleared(
        qtbot, tmp_path, clean_memo, monkeypatch):
    from review.core import inspector_service as svc
    from review.features.tracking import controller

    ctx, st = _show(qtbot, tmp_path, "A01")
    leaf = {"name": "Tracking"}
    monkeypatch.setattr(svc, "current_leaf", lambda _ctx: leaf["name"])

    def visit(name):
        leaf["name"] = name
        svc.sync(ctx)

    controller.set_focus(ctx, "A01", 6)
    viewer = ctx.widgets.get("_tr_viewer")
    insp = svc.inspector(ctx)
    visit("Bar Plots")
    assert insp.tabWidget("detail") is None
    visit("Tracking")
    assert insp.tabWidget("detail") is viewer and insp.isTabEnabled("detail")
    visit("Bar Plots")
    controller.clear_focus(ctx)                                 # from the other page
    visit("Tracking")
    assert insp.tabWidget("detail") is None


def _paged(qtbot, tmp_path, monkeypatch, *wells, **kwargs):
    """A built page with a stand-in for the window's pages: ``visit(name)`` changes page as a tab change does (the
    inspector's ``sync``, then Tracking's activation), and Tracking is on screen only while it is the page."""
    from review.core import inspector_service as svc
    from review.features.tracking import controller

    ctx, st = _show(qtbot, tmp_path, *wells, **kwargs)
    leaf = {"name": "Tracking"}
    monkeypatch.setattr(svc, "current_leaf", lambda _ctx: leaf["name"])

    def visit(name):
        leaf["name"] = name
        ctx.widgets.get("_tr_page").setVisible(name == "Tracking")
        svc.sync(ctx)
        if name == "Tracking":
            controller.tr_on_activate(ctx)

    return ctx, st, visit


def _cell(st, well, track, position):
    """The app's address of the cell of *track* at *position* in its frames."""
    from review.core.focus_state import FocusedCell

    cells = st.data[well].cells
    row = cells[cells["track_id"] == track].sort_values("index").iloc[position]
    return FocusedCell(well=well, fov=str(row["fov"]), tp=str(row["timepoint"]), nucleus_id=int(row["nucleus_id"]))


def test_a_popped_out_viewer_closed_on_another_page_leaves_that_page_its_pick(qtbot, tmp_path, clean_memo, monkeypatch):
    from PySide6.QtWidgets import QLabel

    from review.core import inspector_service as svc
    from review.features.tracking import controller

    ctx, st, visit = _paged(qtbot, tmp_path, monkeypatch, "A01")
    controller.set_focus(ctx, "A01", 6)
    viewer = ctx.widgets.get("_tr_viewer")
    qtbot.waitUntil(lambda: bool(viewer._frames), timeout=10000)
    viewer.pop_out()
    visit("Scatter Plot")
    cell = QLabel("a scatter cell", ctx.window)
    insp = svc.inspector(ctx)
    svc.show_detail(ctx, cell, "Cell")
    viewer._popout.close()
    assert insp.tabWidget("detail") is cell and not viewer.popped_out()
    assert svc.remembered_pick(ctx, "Tracking") is viewer               # filed, before the page is even shown
    visit("Tracking")
    assert insp.tabWidget("detail") is viewer
    visit("Scatter Plot")
    assert insp.tabWidget("detail") is cell


@pytest.mark.parametrize("track, position", [(1, 0), (6, 2), (1, 4)],
                         ids=["another track", "another frame", "another track, same frame"])
def test_a_focus_moved_while_the_page_was_off_screen_is_what_detail_shows_on_return(
        qtbot, tmp_path, clean_memo, monkeypatch, track, position):
    from review.core import inspector_service as svc
    from review.features.tracking import controller

    ctx, st, visit = _paged(qtbot, tmp_path, monkeypatch, "A01")
    controller.set_focus(ctx, "A01", 6)
    viewer = ctx.widgets.get("_tr_viewer")
    before = (viewer.focused_track(), viewer.current_timepoint())
    visit("Segmentation")
    controller.on_app_focus(ctx, _cell(st, "A01", track, position))
    assert st.focus == ("A01", track) and (st.focus, st.frame) != before
    visit("Tracking")
    assert svc.inspector(ctx).tabWidget("detail") is viewer
    assert (viewer.focused_track(), viewer.current_timepoint()) == (st.focus, st.frame)


def test_a_focus_that_followed_the_app_s_is_not_a_pick(qtbot, tmp_path, clean_memo, monkeypatch):
    from review.core import inspector_service as svc
    from review.features.tracking import controller

    ctx, st, _visit = _paged(qtbot, tmp_path, monkeypatch, "A01")
    controller.set_focus(ctx, "A01", 6)
    svc.close(ctx)
    controller.on_app_focus(ctx, _cell(st, "A01", 6, 2))
    assert st.frame == _cell(st, "A01", 6, 2).tp and not svc.is_open(ctx)
    controller.on_app_focus(ctx, _cell(st, "A01", 1, 0))                # another track
    assert st.focus == ("A01", 1) and not svc.is_open(ctx)
    viewer = ctx.widgets.get("_tr_viewer")
    assert viewer.focused_track() == ("A01", 1) and svc.remembered_pick(ctx, "Tracking") is viewer


def test_a_well_deselected_while_the_page_was_off_screen_clears_its_focus(qtbot, tmp_path, clean_memo, monkeypatch):
    from review.core import inspector_service as svc
    from review.features.tracking import controller

    ctx, st, visit = _paged(qtbot, tmp_path, monkeypatch, "A01", "B01", shown=("A01", "B01"))
    controller.set_focus(ctx, "A01", 6)
    visit("Bar Plots")
    ctx.state.selection.selected_wells = {"B01"}                        # the page is off screen: nothing tells it
    visit("Tracking")
    assert st.focus is None and svc.inspector(ctx).tabWidget("detail") is None


def test_a_page_whose_pick_went_elsewhere_gets_its_viewer_back(qtbot, tmp_path, clean_memo, monkeypatch):
    from PySide6.QtWidgets import QLabel

    from review.core import inspector_service as svc
    from review.features.tracking import controller

    ctx, st, visit = _paged(qtbot, tmp_path, monkeypatch, "A01")
    controller.set_focus(ctx, "A01", 6)
    card = QLabel("the cell inspector", ctx.window)                     # it took Tracking's Detail, then moved away
    svc.show_detail(ctx, card, "Cell")
    visit("Segmentation")
    svc.show_detail(ctx, card, "Cell")
    visit("Tracking")
    assert svc.inspector(ctx).tabWidget("detail") is ctx.widgets.get("_tr_viewer")


def test_what_replaced_the_viewer_on_tracking_is_still_there_on_return(qtbot, tmp_path, clean_memo, monkeypatch):
    from PySide6.QtWidgets import QLabel

    from review.core import inspector_service as svc
    from review.features.tracking import controller

    ctx, st, visit = _paged(qtbot, tmp_path, monkeypatch, "A01")
    controller.set_focus(ctx, "A01", 6)
    card = QLabel("the cell inspector", ctx.window)                     # Inspect cell, from the viewer
    svc.show_detail(ctx, card, "Cell")
    visit("Bar Plots")
    visit("Tracking")
    assert svc.inspector(ctx).tabWidget("detail") is card


@pytest.mark.parametrize("asked", [True, False], ids=["asked for (Show track)", "followed the app"])
def test_only_a_track_asked_for_is_revealed_when_its_well_lands(qtbot, tmp_path, clean_memo, monkeypatch, asked):
    from review.core import inspector_service as svc
    from review.features.tracking import controller

    ctx, st, _visit = _paged(qtbot, tmp_path, monkeypatch, "A01", "B01", shown=("A01",))
    assert not svc.is_open(ctx)
    ctx.state.selection.selected_wells = {"A01", "B01"}
    controller.tr_on_selection_changed(ctx)
    controller.set_focus(ctx, "B01", 6, picked=asked)
    viewer = ctx.widgets.get("_tr_viewer")
    assert viewer.focused_track() is None and not svc.is_open(ctx)      # its well is still being read
    assert svc.remembered_pick(ctx, "Tracking") is None
    qtbot.waitUntil(lambda: st.bridge is None and "B01" in st.data, timeout=10000)
    assert viewer.focused_track() == ("B01", 6) and svc.remembered_pick(ctx, "Tracking") is viewer
    assert svc.is_open(ctx) is asked and st.reveal_owed is False
    svc.close(ctx)
    controller._landed(ctx)                                             # the next landing owes nothing
    assert not svc.is_open(ctx)


def test_a_track_asked_for_and_left_before_it_lands_opens_nothing_on_the_other_page(
        qtbot, tmp_path, clean_memo, monkeypatch):
    from review.core import inspector_service as svc
    from review.features.tracking import controller

    ctx, st, visit = _paged(qtbot, tmp_path, monkeypatch, "A01", "B01", shown=("A01",))
    svc.host(ctx)
    svc.close(ctx)                                                      # the user closed the inspector
    ctx.state.selection.selected_wells = {"A01", "B01"}
    controller.tr_on_selection_changed(ctx)
    controller.set_focus(ctx, "B01", 6)
    visit("Bar Plots")
    qtbot.waitUntil(lambda: st.bridge is None and "B01" in st.data, timeout=10000)
    assert not svc.is_open(ctx) and svc.remembered_pick(ctx, "Bar Plots") is None
    visit("Tracking")
    assert not svc.is_open(ctx) and svc.remembered_pick(ctx, "Tracking") is ctx.widgets.get("_tr_viewer")


@pytest.mark.parametrize("view", ["traces", "table"])
def test_coming_back_to_a_moved_focus_opens_nothing_and_leaves_the_tab(qtbot, tmp_path, clean_memo, monkeypatch, view):
    from review.core import inspector_service as svc
    from review.features.tracking import controller

    ctx, st, visit = _paged(qtbot, tmp_path, monkeypatch, "A01")
    controller.set_view(ctx, view)
    controller.set_focus(ctx, "A01", 6)
    insp, viewer = svc.inspector(ctx), ctx.widgets.get("_tr_viewer")
    assert svc.open_tab(ctx, "data")
    visit("Segmentation")
    controller.on_app_focus(ctx, _cell(st, "A01", 1, 0))
    visit("Tracking")
    assert insp.currentTab() == "data" and insp.tabWidget("detail") is viewer and viewer.focused_track() == ("A01", 1)
    svc.close(ctx)
    visit("Segmentation")
    controller.on_app_focus(ctx, _cell(st, "A01", 6, 1))
    visit("Tracking")
    assert not svc.is_open(ctx) and viewer.focused_track() == ("A01", 6)
    assert svc.open_tab(ctx, "detail") and insp.currentWidget() is viewer


def test_a_first_focus_made_elsewhere_is_on_detail_on_the_table_view(qtbot, tmp_path, clean_memo, monkeypatch):
    from review.core import inspector_service as svc
    from review.features.tracking import controller

    ctx, st, visit = _paged(qtbot, tmp_path, monkeypatch, "A01")
    controller.set_view(ctx, "table")                                   # the figure's card is not on show here
    visit("Segmentation")
    controller.on_app_focus(ctx, _cell(st, "A01", 1, 0))
    visit("Tracking")
    assert svc.inspector(ctx).tabWidget("detail") is ctx.widgets.get("_tr_viewer")


def test_a_focus_in_a_well_that_is_not_selected_leaves_detail_empty_until_the_well_is(
        qtbot, tmp_path, clean_memo, monkeypatch):
    from review.core import inspector_service as svc
    from review.core import band_fixed_actions as bfa
    from review.core.focus_state import FocusedCell
    from review.features.tracking import controller

    ctx, st, visit = _paged(qtbot, tmp_path, monkeypatch, "A01", "B01", shown=("A01",))
    controller.set_focus(ctx, "A01", 6)
    a = _cell(st, "A01", 1, 0)
    visit("Segmentation")
    controller.on_app_focus(ctx, FocusedCell(well="B01", fov=a.fov, tp=a.tp, nucleus_id=a.nucleus_id))
    visit("Tracking")
    insp, viewer = svc.inspector(ctx), ctx.widgets.get("_tr_viewer")
    assert st.focus == ("B01", 1) and viewer.focused_track() is None
    assert insp.tabWidget("detail") is None and not bfa._available(ctx, "detail") and insp.currentTab() != "detail"
    ctx.state.selection.selected_wells = {"A01", "B01"}
    controller.tr_on_selection_changed(ctx)
    qtbot.waitUntil(lambda: st.bridge is None and "B01" in st.data, timeout=10000)
    assert viewer.focused_track() == ("B01", 1) and insp.tabWidget("detail") is viewer


def test_detail_holds_no_other_track_while_the_well_of_a_moved_focus_is_read_nor_for_a_track_that_is_not_there(
        qtbot, tmp_path, clean_memo, monkeypatch):
    from review.core import inspector_service as svc
    from review.features.tracking import controller

    ctx, st, _visit = _paged(qtbot, tmp_path, monkeypatch, "A01", "B01", shown=("A01",))
    controller.set_focus(ctx, "A01", 6)
    insp, viewer = svc.inspector(ctx), ctx.widgets.get("_tr_viewer")
    ctx.state.selection.selected_wells = {"A01", "B01"}
    controller.tr_on_selection_changed(ctx)
    controller.set_focus(ctx, "B01", 1)
    assert st.bridge is not None and insp.tabWidget("detail") is None          # not A01's track 6
    qtbot.waitUntil(lambda: st.bridge is None and "B01" in st.data, timeout=10000)
    assert insp.tabWidget("detail") is viewer and viewer.focused_track() == ("B01", 1)
    controller.set_focus(ctx, "B01", 999)
    assert insp.tabWidget("detail") is None and svc.remembered_pick(ctx, "Tracking") is None


def test_a_popped_out_viewer_waits_for_the_well_of_a_moved_focus(qtbot, tmp_path, clean_memo, monkeypatch):
    from review.core.focus_state import FocusedCell
    from review.features.tracking import controller

    ctx, st, visit = _paged(qtbot, tmp_path, monkeypatch, "A01", "B01", shown=("A01",))
    controller.set_focus(ctx, "A01", 6)
    viewer = ctx.widgets.get("_tr_viewer")
    viewer.pop_out()
    a = _cell(st, "A01", 1, 0)
    visit("Segmentation")
    controller.on_app_focus(ctx, FocusedCell(well="B01", fov=a.fov, tp=a.tp, nucleus_id=a.nucleus_id))
    ctx.state.selection.selected_wells = {"A01", "B01"}
    visit("Tracking")
    assert viewer.popped_out() and viewer.focused_track() == ("A01", 6)  # B01 is being read
    qtbot.waitUntil(lambda: st.bridge is None and "B01" in st.data, timeout=10000)
    assert viewer.popped_out() and viewer.focused_track() == ("B01", 1)
    viewer._popout.close()


def test_a_well_that_left_the_last_collection_takes_its_track_off_detail(qtbot, tmp_path, clean_memo, monkeypatch):
    from review.core import inspector_service as svc
    from review.features.tracking import controller

    ctx, st, _visit = _paged(qtbot, tmp_path, monkeypatch, "A01", "B01", shown=("A01", "B01"))
    ctx.state.selection.selected_wells = {"B01"}
    controller.tr_on_selection_changed(ctx)
    controller.on_app_focus(ctx, _cell(st, "A01", 1, 0))                # while the smaller selection is being read
    viewer = ctx.widgets.get("_tr_viewer")
    assert viewer.focused_track() == ("A01", 1)
    qtbot.waitUntil(lambda: st.bridge is None and "A01" not in st.data, timeout=10000)
    assert viewer.focused_track() is None and svc.inspector(ctx).tabWidget("detail") is None


def test_clear_focus_closes_the_viewer_and_empties_the_detail_tab_it_held(qtbot, tmp_path, clean_memo):
    from review.core import inspector_service
    from review.features.tracking import controller

    ctx, st = _show(qtbot, tmp_path, "A01")
    controller.set_focus(ctx, "A01", 6)
    viewer = ctx.widgets.get("_tr_viewer")
    controller.clear_focus(ctx)
    assert viewer.focused_track() is None
    assert inspector_service.inspector(ctx).tabWidget("detail") is None


def test_the_viewer_s_clear_focus_button_is_the_controllers_clear_focus(qtbot, tmp_path, clean_memo):
    from review.features.tracking import controller

    ctx, st = _show(qtbot, tmp_path, "A01")
    controller.set_focus(ctx, "A01", 6)
    viewer = ctx.widgets.get("_tr_viewer")
    viewer._clear_btn.click()
    assert (st.focus, st.frame) == (None, None) and viewer.focused_track() is None
    assert not [g for g in _gids(ctx) if g.startswith("focus")]


def test_a_focus_names_its_cell_as_the_app_s_focused_cell_and_says_nothing_else_on_the_bus(qtbot, tmp_path, clean_memo):
    """One focus (Cells tab ruling 6): a focused track makes its cell at the page's frame the app's focused cell, so the
    Segmentation page marks the cell the page follows. That is the only signal; clearing the focus sends none."""
    from PySide6.QtCore import QMetaMethod

    from domain.image_identity import normalize_fov
    from review.core import cell_focus
    from review.features.tracking import controller

    ctx, st = _show(qtbot, tmp_path, "A01")
    meta = ctx.bus.metaObject()
    signals = [meta.method(i).name().data().decode() for i in range(meta.methodOffset(), meta.methodCount())
               if meta.method(i).methodType() == QMetaMethod.Signal]
    heard = []
    for name in signals:
        getattr(ctx.bus, name).connect(lambda *_a, _n=name: heard.append(_n))
    controller.set_focus(ctx, "A01", 6, timepoint="02h30m")
    cells = st.data["A01"].cells
    row = cells[(cells["track_id"] == 6) & (cells["timepoint"] == "02h30m")].iloc[0]
    held = cell_focus.focused_cell(ctx)
    assert heard == ["focused_cell_changed"]
    assert (held.well, normalize_fov(held.fov), held.tp, held.nucleus_id) == (
        "A01", normalize_fov(str(row["fov"])), "02h30m", int(row["nucleus_id"]))
    controller.set_focus(ctx, "A01", 6, timepoint="02h30m")           # the same cell again: no echo
    controller.clear_focus(ctx)
    assert heard == ["focused_cell_changed"]


def test_set_focus_reads_the_first_timepoint_from_the_focused_well_not_another(qtbot, tmp_path, clean_memo):
    from dataclasses import replace

    from review.features.tracking import controller

    ctx, st = _show(qtbot, tmp_path, "A01", "B01", shown=("A01", "B01"))
    b01 = st.data["B01"]
    st.data["B01"] = replace(b01, table=b01.table.assign(
        first_timepoint=["03h00m" if t == 6 else v for t, v in zip(b01.table["track_id"], b01.table["first_timepoint"])]))
    controller.set_focus(ctx, "B01", 6)
    assert st.frame == "03h00m"                               # A01's track 6 starts at 02h00m
    assert st.frame == ctx.widgets.get("_tr_viewer").current_timepoint()
    controller.set_focus(ctx, "A01", 6)
    assert st.frame == "02h00m"


def test_changing_the_view_keeps_the_focus(qtbot, tmp_path, clean_memo):
    from review.features.tracking import controller

    ctx, st = _show(qtbot, tmp_path, "A01")
    controller.set_focus(ctx, "A01", 6, timepoint="02h30m")
    controller.set_view(ctx, "motility")
    assert (st.view, st.focus, st.frame) == ("motility", ("A01", 6), "02h30m")
    controller.set_view(ctx, "traces")
    assert (st.focus, st.frame) == (("A01", 6), "02h30m")
    assert "focus:A01:6" in _gids(ctx)


def test_selecting_wells_that_leave_the_focused_well_out_clears_the_focus_and_its_drawing(qtbot, tmp_path, clean_memo):
    from review.features.tracking import controller

    ctx, st = _show(qtbot, tmp_path, "A01", "B01", shown=("A01", "B01"))
    controller.set_focus(ctx, "A01", 6, timepoint="02h30m")
    ctx.state.selection.selected_wells = {"A01"}
    controller.tr_on_selection_changed(ctx)
    assert (st.focus, st.frame) == (("A01", 6), "02h30m")        # the focused well is still among the page's
    ctx.state.selection.selected_wells = {"B01"}
    controller.tr_on_selection_changed(ctx)
    assert (st.focus, st.frame) == (None, None)
    assert not [g for g in _gids(ctx) if g.startswith("focus")]
    viewer = ctx.widgets.get("_tr_viewer")
    assert viewer.focused_track() is None and viewer.current_cell() is None      # the viewer is closed with the focus


def test_loading_a_dataset_clears_the_focus_and_the_frame(qtbot, tmp_path, clean_memo):
    from review.features.tracking import controller

    ctx, st = _show(qtbot, tmp_path, "A01")
    controller.set_focus(ctx, "A01", 6, timepoint="02h30m")
    viewer = ctx.widgets.get("_tr_viewer")
    viewer.pop_out()
    assert viewer.popped_out()
    window = viewer._popout
    controller.tr_on_dataset_loaded(ctx)
    assert (st.focus, st.frame) == (None, None)
    assert viewer.focused_track() is None and viewer.current_cell() is None          # the old dataset's frames are gone
    assert not viewer.popped_out() and not window.isVisible()
    from review.core import inspector_service

    assert inspector_service.inspector(ctx).tabWidget("detail") is None


# ── picking: row J10's second part ────────────────────────────────────────────────────────────────────────


def test_a_click_within_six_pixels_of_a_vertex_picks_it_and_one_beyond_picks_nothing():
    from review.features.tracking.pick_compute import nearest_track

    track = [("A01", 6), [(100.0, 100.0), (110.0, 100.0)], ("02h00m", "02h30m")]
    assert nearest_track([track], 115.0, 100.0) == (("A01", 6), "02h30m")        # 5 px from the second vertex
    assert nearest_track([track], 117.0, 100.0) is None                          # 7 px from it
    assert nearest_track([track], 116.0, 100.0) == (("A01", 6), "02h30m")        # 6 px: the radius is inclusive
    assert nearest_track([track], 100.0, 94.0) == (("A01", 6), "02h00m")         # the timepoint is the nearest vertex's


def test_the_nearer_of_two_tracks_wins_and_the_focused_one_wins_over_a_nearer_neighbour():
    from review.features.tracking.pick_compute import nearest_track

    near = [("A01", 1), [(102.0, 100.0)], ("a",)]
    far = [("A01", 2), [(104.0, 100.0)], ("b",)]
    assert nearest_track([far, near], 100.0, 100.0) == (("A01", 1), "a")
    assert nearest_track([far, near], 100.0, 100.0, focus=("A01", 2)) == (("A01", 2), "b")
    assert nearest_track([far, near], 100.0, 100.0, focus=("A01", 3)) == (("A01", 1), "a")   # a focus that is no candidate
    assert nearest_track([[("B01", 1), [(103.0, 100.0)], ("c",)], [("A01", 9), [(97.0, 100.0)], ("d",)]],
                         100.0, 100.0) == (("A01", 9), "d")                                  # a tie goes to the smaller key


def test_a_vertex_that_is_not_a_number_is_never_nearest():
    from review.features.tracking.pick_compute import nearest_track

    nan = float("nan")
    assert nearest_track([[("A01", 1), [(nan, nan), (101.0, 100.0)], ("a", "b")]], 100.0, 100.0) == (("A01", 1), "b")
    assert nearest_track([[("A01", 1), [(nan, nan)], ("a",)]], 100.0, 100.0) is None


def _press(ctx, x, y, button=1):
    """A mouse press at display pixels ``(x, y)`` sent through the canvas's own callback registry, as Qt's mouse press
    reaches it."""
    from matplotlib.backend_bases import MouseEvent

    canvas = ctx.widgets.get("_tr_canvas")
    canvas.callbacks.process("button_press_event", MouseEvent("button_press_event", canvas, x, y, button=button))


def _vertex_pixels(ctx, st, key, data_xy):
    """The display pixels of *data_xy* on the axes of the hit whose key is *key*, after a final layout."""
    ctx.widgets.get("_tr_canvas").draw()
    hit = next(h for h in st.hits if h.key == key)
    return tuple(hit.ax.transData.transform(data_xy))


def _artists(ctx, gid):
    fig = ctx.widgets.get("_tr_fig")
    return [a for ax in fig.axes for a in (*ax.lines, *ax.collections, *ax.texts) if a.get_gid() == gid]


def test_a_press_on_a_drawn_track_focuses_it_at_the_vertex_it_hit_and_every_view_shows_it(qtbot, tmp_path, clean_memo):
    from matplotlib.colors import to_hex

    from review.features.tracking import controller
    from ui.theme import Colors

    ctx, st = _show(qtbot, tmp_path, "A01")
    x, y = _vertex_pixels(ctx, st, ("A01", 6), (2.5, 153))            # track 6's second vertex
    _press(ctx, x + 2, y - 1)
    assert st.focus == ("A01", 6) and st.frame == "02h30m"           # not the track's first, 02h00m
    assert ctx.widgets.get("_tr_viewer").focused_track() == ("A01", 6)   # the click opened the viewer on it
    assert "focus:A01:6" in _gids(ctx)
    controller.set_view(ctx, "lineage")                               # the focus follows the page into Lineage
    assert len(_artists(ctx, "focus:A01:6")) == 1                     # the rails above and below the branch
    label = _artists(ctx, "id:A01:6")[0]
    assert label.get_text() == "A01 · #6" and label.get_fontweight() == "bold"
    assert to_hex(label.get_color()).lower() == Colors.focused_cell.lower()
    assert "Lineage 2 · A01" in ctx.widgets.get("_tr_fig").axes[0].get_title("left")   # the subject is root 2


def test_a_press_far_from_every_line_or_with_another_button_changes_nothing(qtbot, tmp_path, clean_memo):
    from review.features.tracking import controller

    ctx, st = _show(qtbot, tmp_path, "A01")
    controller.set_focus(ctx, "A01", 6, timepoint="02h30m")
    ctx.widgets.get("_tr_canvas").draw()
    ax = next(h.ax for h in st.hits)
    _x0, _y0, x1, y1 = ax.get_window_extent().extents
    _press(ctx, x1 - 2, y1 - 2)                                       # a corner of the axes, away from any line
    assert (st.focus, st.frame) == (("A01", 6), "02h30m")             # a miss clears nothing and moves nothing
    seven = next(h for h in st.hits if h.key == ("A01", 7))
    px, py = _vertex_pixels(ctx, st, ("A01", 7), seven.xy_data[-1])
    _press(ctx, px, py, button=3)                                     # a right press on a line is not a pick
    assert st.focus == ("A01", 6)
    _press(ctx, px, py)
    assert st.focus == ("A01", 7)


def test_a_press_on_the_focused_track_keeps_the_focus_where_two_tracks_overlap(qtbot, tmp_path, clean_memo):
    import numpy as np

    from review.features.tracking import controller
    from review.features.tracking.renderer import Hit

    ctx, st = _show(qtbot, tmp_path, "A01")
    ax = next(h.ax for h in st.hits if h.key == ("A01", 6))
    x, y = _vertex_pixels(ctx, st, ("A01", 6), (2.5, 153))
    # A second drawn track whose one vertex is 1 px from the click, nearer than track 6's own (which is 2 px away).
    ghost = Hit(("A01", 99), ax, np.array([ax.transData.inverted().transform((x + 1, y))]), ("99h00m",))
    st.hits = [*st.hits, ghost]
    _press(ctx, x + 2, y)
    assert st.focus == ("A01", 99)                                    # nothing focused: the nearer wins
    controller.set_focus(ctx, "A01", 6)                               # redraws: the hits are the figure's own again
    x, y = _vertex_pixels(ctx, st, ("A01", 6), (2.5, 153))
    ax = next(h.ax for h in st.hits if h.key == ("A01", 6))
    st.hits = [*st.hits, Hit(("A01", 99), ax, np.array([ax.transData.inverted().transform((x + 1, y))]), ("99h00m",))]
    _press(ctx, x + 2, y)
    assert (st.focus, st.frame) == (("A01", 6), "02h30m")             # the focused one wins though 99 is nearer


def test_a_press_sends_only_the_focused_cell_over_the_bus(qtbot, tmp_path, clean_memo):
    ctx, st = _show(qtbot, tmp_path, "A01")
    heard = []
    for name in ("channel_changed", "selection_changed", "dataset_loaded", "plot_options_changed",
                 "focused_cell_changed"):
        getattr(ctx.bus, name).connect(lambda *_a, _n=name: heard.append(_n))
    x, y = _vertex_pixels(ctx, st, ("A01", 6), (2.5, 153))
    _press(ctx, x, y)
    assert st.focus == ("A01", 6) and heard == ["focused_cell_changed"]


def test_every_view_that_draws_tracks_leaves_hits_a_press_can_pick(qtbot, tmp_path, clean_memo):
    from review.features.tracking import controller

    ctx, st = _show(qtbot, tmp_path, "A01")
    st.min_cycle_steps = 1                                            # the fixture's cycles are short
    for view in ("traces", "lineage", "divisions", "motility"):
        controller.set_view(ctx, view)
        assert st.hits, view
        controller.clear_focus(ctx)
        key = st.hits[0].key
        px, py = _vertex_pixels(ctx, st, key, st.hits[0].xy_data[0])
        _press(ctx, px, py)
        assert st.focus is not None, view
        controller.clear_focus(ctx)


# ── Saved Plots ───────────────────────────────────────────────────────────────────────────────────────────


def _non_default():
    from review.features.tracking.state import TrackingState

    return TrackingState(
        view="motility", channel="GFP", metric="Mean intensity", x_mode="since_birth", tracks="born", min_steps=3,
        panels="together", max_lines=17, show_tracks=False, show_well_means=False, show_band=False,
        lineage=("A01", 2), colour_by="none", min_cycle_steps=4, msd_min_steps=5, max_lag_steps=6,
        table_start="born", table_fate="divided", table_search="a01", focus=("A01", 6), frame="02h30m",
        lineage_show="field", lineage_dividing=False)


def test_a_saved_plot_block_round_trips_every_stored_field_through_json(qtbot, tmp_path, clean_memo):
    import json

    from review.features.tracking.state import TrackingState
    from review.features.tracking.view_state_io import apply_tracking, snapshot_tracking

    ctx, st = _show(qtbot, tmp_path, "A01")
    expected = _non_default().to_config()
    fresh = TrackingState().to_config()
    assert [k for k, v in expected.items() if v == fresh[k]] == []    # no field is left at its default
    st.adopt(_non_default())
    block = json.loads(json.dumps(snapshot_tracking(ctx)))
    st.adopt(TrackingState())
    assert st.to_config() == fresh
    apply_tracking(ctx, block)
    assert st.to_config() == expected
    assert ctx.widgets.get("_tr_view_bar").currentIndex() == 4        # the Motility tab is the one showing


def test_a_snapshot_reads_only_the_state_so_a_page_that_was_never_built_can_be_saved():
    from types import SimpleNamespace

    from review.features.tracking.state import TrackingState
    from review.features.tracking.view_state_io import snapshot_tracking

    st = _non_default()
    ctx = SimpleNamespace(state=SimpleNamespace(feature_slice=lambda name: st if name == "tracking" else None))
    assert snapshot_tracking(ctx) == st.to_config()
    assert TrackingState.from_config(snapshot_tracking(ctx)).focus == ("A01", 6)


def test_a_saved_plot_restores_through_the_apps_own_save_and_restore(qtbot, tmp_path, clean_memo):
    import json

    from review.features.tracking import controller
    from review.persistence import view_state

    ctx, st = _show(qtbot, tmp_path, "A01")
    controller.set_focus(ctx, "A01", 6, timepoint="02h30m")
    controller.set_view(ctx, "motility")
    st.max_lines, st.show_band = 17, False
    saved = json.loads(json.dumps(view_state.snapshot(ctx)))
    name = "Tracking"
    assert saved["tabs"][name]["focus"] == ["A01", 6] and saved["tabs"][name]["view"] == "motility"
    st.adopt(type(st)())                                              # another view, no focus
    view_state.restore(ctx, saved)
    assert view_state.apply_pending_tab_state(ctx, name) is True
    assert (st.view, st.focus, st.frame, st.max_lines, st.show_band) == ("motility", ("A01", 6), "02h30m", 17, False)
    assert ctx.widgets.get("_tr_view_bar").currentIndex() == 4
    qtbot.waitUntil(lambda: st.bridge is None and st.data is not None, timeout=10000)
    assert st.focus == ("A01", 6)                                     # the track is in the table, so it stays


def test_restoring_the_table_view_shows_the_table_not_the_figure(qtbot, tmp_path, clean_memo):
    from review.features.tracking.state import TrackingState
    from review.features.tracking.view_state_io import apply_tracking

    ctx, st = _show(qtbot, tmp_path, "A01")
    apply_tracking(ctx, TrackingState(view="table").to_config())
    qtbot.waitUntil(lambda: st.bridge is None and st.data is not None, timeout=10000)
    assert ctx.widgets.get("_tr_card_scroll").parentWidget().currentWidget() is ctx.widgets.get("_tr_table")


def test_a_restored_focus_that_names_no_track_is_cleared_when_the_collection_lands_and_the_user_is_told(
        qtbot, tmp_path, clean_memo, monkeypatch):
    from review.features.tracking.state import TrackingState
    from review.features.tracking.view_state_io import apply_tracking

    ctx, st = _show(qtbot, tmp_path, "A01")
    said = []
    monkeypatch.setattr(ctx.notify, "set_status", lambda text, *a, **k: said.append(text))
    apply_tracking(ctx, TrackingState(focus=("A01", 99), frame="02h00m").to_config())
    qtbot.waitUntil(lambda: st.bridge is None and st.data is not None and "A01" in st.data, timeout=10000)
    assert (st.focus, st.frame) == (None, None)
    assert "The saved track A01 · #99 is not in this dataset's tracks." in said
    said.clear()
    apply_tracking(ctx, TrackingState(focus=("A01", 6), frame="02h30m").to_config())
    qtbot.waitUntil(lambda: st.bridge is None and st.data is not None and "A01" in st.data, timeout=10000)
    assert (st.focus, st.frame) == (("A01", 6), "02h30m") and not [s for s in said if "saved track" in s]


# ── fix round: the toolbar, a HiDPI screen, the wording of a lost focus, a restore not yet visited ──────────


def test_equally_near_vertices_of_one_track_pick_the_first():
    from review.features.tracking.pick_compute import nearest_track

    track = [("A01", 6), [(100.0, 100.0), (110.0, 100.0)], ("02h00m", "02h30m")]
    assert nearest_track([track], 105.0, 100.0) == (("A01", 6), "02h00m")
    track = [("A01", 6), [(110.0, 100.0), (100.0, 100.0)], ("02h30m", "02h00m")]
    assert nearest_track([track], 105.0, 100.0) == (("A01", 6), "02h30m")        # the first listed, not the earlier time


def test_a_press_while_pan_is_on_is_the_toolbars_and_focuses_nothing(qtbot, tmp_path, clean_memo):
    ctx, st = _show(qtbot, tmp_path, "A01")
    card = ctx.widgets.get("_tr_card")
    x, y = _vertex_pixels(ctx, st, ("A01", 6), (2.5, 153))
    card._nav.pan()
    assert card._nav.mode                                             # Pan is on
    _press(ctx, x, y)
    assert st.focus is None
    card._nav.pan()                                                   # off again
    _press(ctx, x, y)
    assert st.focus == ("A01", 6)


def test_the_pick_radius_is_six_logical_pixels_on_a_screen_with_a_device_pixel_ratio_of_two(
        qtbot, tmp_path, clean_memo, monkeypatch):
    ctx, st = _show(qtbot, tmp_path, "A01")
    canvas = ctx.widgets.get("_tr_canvas")
    x, y = _vertex_pixels(ctx, st, ("A01", 6), (2.5, 153))
    monkeypatch.setattr(type(canvas), "device_pixel_ratio", property(lambda _self: 2.0))
    _press(ctx, x + 14, y)                                            # 7 logical pixels: outside
    assert st.focus is None
    _press(ctx, x + 10, y)                                            # 5 logical pixels: inside
    assert (st.focus, st.frame) == (("A01", 6), "02h30m")
    st.focus = None
    monkeypatch.setattr(type(canvas), "device_pixel_ratio", property(lambda _self: 1.0))
    _press(ctx, x + 10, y)                                            # the same 10 pixels on an ordinary screen: outside
    assert st.focus is None


def test_a_focus_that_was_not_saved_and_is_lost_is_cleared_with_a_neutral_sentence(
        qtbot, tmp_path, clean_memo, monkeypatch):
    from review.features.tracking import controller

    ctx, st = _show(qtbot, tmp_path, "A01")
    said = []
    monkeypatch.setattr(ctx.notify, "set_status", lambda text, *a, **k: said.append(text))
    controller.set_focus(ctx, "A01", 99)                              # a track the table does not hold
    controller.tr_recompute(ctx)
    qtbot.waitUntil(lambda: st.bridge is None and st.focus is None, timeout=10000)
    assert said[-1] == "Track A01 · #99 is no longer in this dataset's tracks."
    assert not [s for s in said if "saved" in s]


def test_a_restored_focus_is_called_saved_only_until_it_has_been_judged_once(qtbot, tmp_path, clean_memo, monkeypatch):
    from review.features.tracking import controller
    from review.features.tracking.state import TrackingState
    from review.features.tracking.view_state_io import apply_tracking

    ctx, st = _show(qtbot, tmp_path, "A01")
    said = []
    monkeypatch.setattr(ctx.notify, "set_status", lambda text, *a, **k: said.append(text))
    apply_tracking(ctx, TrackingState(focus=("A01", 6), frame="02h00m").to_config())
    qtbot.waitUntil(lambda: st.bridge is None and st.data is not None and "A01" in st.data, timeout=10000)
    assert st.focus == ("A01", 6) and st.restored is False            # judged, found, and no longer "restored"
    st.focus = ("A01", 99)                                            # lost later, by some other route
    controller.tr_recompute(ctx)
    qtbot.waitUntil(lambda: st.bridge is None and st.focus is None, timeout=10000)
    assert said[-1] == "Track A01 · #99 is no longer in this dataset's tracks."


def test_saving_again_before_the_tracking_page_is_visited_keeps_the_restored_block(qtbot, tmp_path, clean_memo):
    import json

    from review.features.tracking import controller
    from review.persistence import view_state

    ctx, st = _show(qtbot, tmp_path, "A01")
    controller.set_focus(ctx, "A01", 6, timepoint="02h30m")
    controller.set_view(ctx, "motility")
    saved = json.loads(json.dumps(view_state.snapshot(ctx)))
    st.adopt(type(st)())                                              # a fresh session: the page's slice is defaults
    view_state.restore(ctx, saved)                                    # the block waits in view_state.pending
    again = json.loads(json.dumps(view_state.snapshot(ctx)))          # saved without visiting Tracking
    assert (again["tabs"]["Tracking"]["view"], again["tabs"]["Tracking"]["focus"]) == ("motility", ["A01", 6])
    assert view_state.apply_pending_tab_state(ctx, "Tracking") is True
    assert (st.view, st.focus) == ("motility", ("A01", 6))
    # Once visited the page is the authority, defaults included: a deliberate return to them is saved.
    st.adopt(type(st)())
    last = view_state.snapshot(ctx)
    assert last["tabs"]["Tracking"]["view"] == "traces" and last["tabs"]["Tracking"]["focus"] is None


# ── row K5: the scrubber and the Traces view follow each other ───────────────────────────────────────────────


def _k5_page(qtbot, tmp_path, clean_memo):
    """A built page on ``A01``, track 6 focused (``min_steps=0``), the viewer shown on it: the figure and the viewer
    are the registered ones. Track 6 is the nucleus-3 segment at timepoint indices 4 to 7, 0.5 h apart, so its vertices
    are at 2.0, 2.5, 3.0 and 3.5 h and read 143, 153, 163 and 173."""
    from review.features.tracking import controller

    ctx, st = _show(qtbot, tmp_path, "A01")
    controller.set_focus(ctx, "A01", 6)
    return ctx, st, ctx.widgets.get("_tr_viewer")


def _one(ctx, gid):
    found = _artists(ctx, gid)
    assert len(found) == 1, f"{gid}: {len(found)} artists"
    return found[0]


def test_the_scrubber_moves_the_cursor_and_the_ring_on_the_focused_line_without_a_redraw(qtbot, tmp_path, clean_memo,
                                                                                         monkeypatch):
    from review.features.tracking import controller

    ctx, st, viewer = _k5_page(qtbot, tmp_path, clean_memo)
    assert list(_one(ctx, "cursor").get_xdata()) == [2.0, 2.0]              # the track's first frame
    redraws, repaints = [], []
    monkeypatch.setattr(controller, "tr_redraw", lambda c: redraws.append(1))
    canvas = ctx.widgets.get("_tr_canvas")
    monkeypatch.setattr(canvas, "draw_idle", lambda: repaints.append(1))
    viewer._slider.setValue(2)                                                  # the real QSlider
    assert repaints == [1]                                                      # the canvas is asked to repaint, once
    assert list(_one(ctx, "cursor").get_xdata()) == [3.0, 3.0]
    ring = _one(ctx, "cursor_ring")
    assert (list(ring.get_xdata()), list(ring.get_ydata()), ring.get_visible()) == ([3.0], [163], True)
    assert st.frame == "03h00m" and redraws == []


def test_play_steps_the_cursor_and_the_step_button_moves_it_back(qtbot, tmp_path, clean_memo):
    ctx, st, viewer = _k5_page(qtbot, tmp_path, clean_memo)
    viewer._fwd_btn.click()
    assert (list(_one(ctx, "cursor").get_xdata()), st.frame) == ([2.5, 2.5], "02h30m")
    viewer._fwd_btn.click()
    viewer._back_btn.click()
    assert (list(_one(ctx, "cursor").get_xdata()), st.frame) == ([2.5, 2.5], "02h30m")
    viewer._play_btn.click()
    qtbot.waitUntil(lambda: st.frame == "03h30m", timeout=10000)
    assert list(_one(ctx, "cursor").get_xdata()) == [3.5, 3.5]


def test_a_redraw_keeps_the_cursor_where_the_scrubber_stands(qtbot, tmp_path, clean_memo):
    from review.features.tracking import controller

    ctx, st, viewer = _k5_page(qtbot, tmp_path, clean_memo)
    viewer._slider.setValue(1)
    controller.tr_redraw(ctx)
    assert list(_one(ctx, "cursor").get_xdata()) == [2.5, 2.5]
    assert list(_one(ctx, "cursor_ring").get_ydata()) == [153]


def test_since_birth_puts_the_cursor_at_the_hours_since_the_track_s_first_timepoint(qtbot, tmp_path, clean_memo):
    ctx, st, viewer = _k5_page(qtbot, tmp_path, clean_memo)
    viewer._slider.setValue(2)
    ctx.widgets.get("_tr_x_seg").setCurrentByData("since_birth")               # the band's real control
    assert st.x_mode == "since_birth"
    assert list(_one(ctx, "cursor").get_xdata()) == [1.0, 1.0]
    assert list(_one(ctx, "cursor_ring").get_xdata()) == [1.0]
    viewer._slider.setValue(3)
    assert list(_one(ctx, "cursor").get_xdata()) == [1.5, 1.5]


def test_a_track_the_view_does_not_draw_has_no_cursor_and_moving_the_scrubber_changes_nothing(qtbot, tmp_path,
                                                                                              clean_memo):
    from review.features.tracking import controller

    ctx, st = _show(qtbot, tmp_path, "A01")
    st.x_mode = "since_birth"
    controller.tr_redraw(ctx)
    controller.set_focus(ctx, "A01", 1)                       # track 1 was not born in the movie
    assert _artists(ctx, "cursor") == [] and _artists(ctx, "cursor_ring") == []
    ctx.widgets.get("_tr_viewer")._slider.setValue(2)
    assert _artists(ctx, "cursor") == [] and _artists(ctx, "cursor_ring") == []


def test_the_ring_is_hidden_where_the_track_has_no_value_and_back_where_it_has(qtbot, tmp_path, clean_memo):
    from review.features.tracking import renderer

    ctx, st, viewer = _k5_page(qtbot, tmp_path, clean_memo)
    fig = ctx.widgets.get("_tr_fig")
    assert renderer.move_cursor(fig, 2.75) is True                              # between two vertices
    assert list(_one(ctx, "cursor").get_xdata()) == [2.75, 2.75]
    assert _one(ctx, "cursor_ring").get_visible() is False
    renderer.move_cursor(fig, 3.5)
    ring = _one(ctx, "cursor_ring")
    assert (ring.get_visible(), list(ring.get_ydata())) == (True, [173])


def test_the_lineage_view_shows_the_focus_and_no_cursor(qtbot, tmp_path, clean_memo, monkeypatch):
    from review.features.tracking import controller

    ctx, st, viewer = _k5_page(qtbot, tmp_path, clean_memo)
    controller.set_view(ctx, "lineage")
    moves = []
    monkeypatch.setattr(controller.renderer, "move_cursor", lambda fig, x: moves.append(x))
    viewer._slider.setValue(2)
    assert moves == []                                            # nothing is asked to move in the Lineage view
    assert _artists(ctx, "cursor") == [] and _artists(ctx, "cursor_ring") == []
    assert st.frame == "03h00m"                                   # the position is still remembered
    monkeypatch.undo()
    controller.set_view(ctx, "traces")
    assert list(_one(ctx, "cursor").get_xdata()) == [3.0, 3.0]


def test_a_click_on_the_focused_line_moves_the_scrubber_without_loading_the_track_again(qtbot, tmp_path, clean_memo):
    ctx, st, viewer = _k5_page(qtbot, tmp_path, clean_memo)
    request = viewer._request
    _press(ctx, *_vertex_pixels(ctx, st, ("A01", 6), (3.5, 173)))
    assert (viewer._slider.value(), st.frame) == (3, "03h30m")
    assert viewer._request == request                              # the track on show: no reload
    assert list(_one(ctx, "cursor").get_xdata()) == [3.5, 3.5]


def test_the_cursor_is_the_plot_s_foreground_on_each_theme_and_keeps_its_ring_through_the_style_pass(
        qtbot, tmp_path, clean_memo):
    from matplotlib.colors import to_hex

    from review.core.plot_style import figure_prefs
    from review.features.tracking import controller
    from ui import theme
    from widgets.plot_card import plot_tokens

    ctx, st, viewer = _k5_page(qtbot, tmp_path, clean_memo)
    card, fig = ctx.widgets.get("_tr_card"), ctx.widgets.get("_tr_fig")

    def colours():
        return {g: to_hex(_one(ctx, g).get_color()).lower() for g in ("cursor", "cursor_ring")}

    screen = to_hex(plot_tokens("screen")[1]).lower()
    pub = to_hex(theme.CPub.text).lower()
    assert colours() == {"cursor": screen, "cursor_ring": screen}
    card.setPlotTheme("publication")
    controller.tr_redraw(ctx)
    assert colours() == {"cursor": pub, "cursor_ring": pub}
    card.setPlotTheme("screen")
    controller.tr_redraw(ctx)
    with card._publication_capture():                                          # a capture flips the theme, no redraw
        assert colours() == {"cursor": pub, "cursor_ring": pub}
    assert colours() == {"cursor": screen, "cursor_ring": screen}
    prefs = figure_prefs(ctx, fig)
    prefs["line_width"], prefs["marker_size"] = 3.6, 3.0
    controller.tr_redraw(ctx)
    ring, line = _one(ctx, "cursor_ring"), _one(ctx, "cursor")
    assert (ring.get_marker(), ring.get_markersize(), ring.get_markerfacecolor(), ring.get_linestyle()) == (
        "o", 8, "none", "None")
    assert (line.get_linewidth(), line.get_linestyle()) == (1.0, "--")


def test_the_cursor_x_of_a_timepoint_without_hours_is_its_index_and_an_unknown_timepoint_has_none():
    from types import SimpleNamespace

    import pandas as pd

    from review.features.tracking import traces_compute

    wd = SimpleNamespace(timepoints=("T1", "T2", "T3", "T4"), hours=None,
                         table=pd.DataFrame({"track_id": [5], "first_index": [1]}))
    assert traces_compute.cursor_x(wd, 5, "T3", x_mode="time") == 2.0
    assert traces_compute.cursor_x(wd, 5, "T3", x_mode="since_birth") == 1.0
    assert traces_compute.cursor_x(wd, 5, "T9", x_mode="time") is None
    assert traces_compute.cursor_x(wd, 6, "T3", x_mode="since_birth") is None


def test_track_of_finds_a_cell_s_track_by_its_field_and_timepoint_and_the_field_as_the_join_writes_it(
        qtbot, tmp_path, clean_memo):
    from review.features.tracking import controller

    ctx, st = _show(qtbot, tmp_path, "A01", fovs=("001", "002"))
    assert controller.track_of(ctx, "A01", "002", "02h30m", 3) == 15       # the same nucleus id in another field
    assert controller.track_of(ctx, "A01", "001", "00h00m", 3) is None     # nucleus 3 has no cell at that timepoint
    assert controller.track_of(ctx, "A01", "1", "02h30m", 3) == 6          # "1" is "001" as the join writes it
    assert controller.track_of(ctx, "A01", "001", "02h30m", "3") == 6
    assert controller.track_of(ctx, "A01", "001", "02h30m", 99) is None


def test_a_well_in_two_groups_has_a_cursor_and_a_ring_in_each_panel_and_the_scrubber_moves_them_all(
        qtbot, tmp_path, clean_memo):
    from matplotlib.figure import Figure

    from review.features.tracking import renderer, traces_compute

    ctx, st, viewer = _k5_page(qtbot, tmp_path, clean_memo)
    groups = [("g1", ["A01"]), ("g2", ["A01"])]
    data = traces_compute.collect_traces(st.data, groups, x_mode="time", tracks="all", min_steps=0, max_lines=300,
                                         focus=("A01", 6))
    fig = Figure()
    renderer.draw_traces(fig, data, groups, colours={"g1": "#1f77b4", "g2": "#d62728"},
                         labels=renderer.TraceLabels(x="x", y="y"), options=renderer.TraceOptions(), focus=("A01", 6),
                         cursor_x=2.0)
    assert len(fig.axes) == 2
    assert renderer.move_cursor(fig, 3.0) is True
    for ax in fig.axes:
        cursor = next(a for a in ax.lines if a.get_gid() == "cursor")
        ring = next(a for a in ax.lines if a.get_gid() == "cursor_ring")
        assert (list(cursor.get_xdata()), list(ring.get_xdata()), list(ring.get_ydata()), ring.get_visible()) == (
            [3.0, 3.0], [3.0], [163], True)


def test_a_focus_set_before_its_well_was_collected_shows_the_viewer_when_the_collection_lands(
        qtbot, tmp_path, clean_memo):
    from review.features.tracking import controller

    ctx, st = _show(qtbot, tmp_path, "A01")
    st.data = {}                                              # as when Show track reaches a page nobody has opened
    controller.set_focus(ctx, "A01", 6, timepoint="02h30m")
    assert ctx.widgets.get_or_none("_tr_viewer") is None or ctx.widgets.get("_tr_viewer").focused_track() is None
    controller.tr_recompute(ctx)
    qtbot.waitUntil(lambda: st.bridge is None and "A01" in st.data, timeout=10000)
    viewer = ctx.widgets.get("_tr_viewer")
    assert (viewer.focused_track(), viewer.current_timepoint(), st.focus) == (("A01", 6), "02h30m", ("A01", 6))


def test_show_track_focuses_the_cell_s_track_at_its_timepoint_and_refuses_a_well_that_is_not_selected(
        qtbot, tmp_path, clean_memo):
    from types import SimpleNamespace

    from review.features.tracking import controller

    ctx, st = _show(qtbot, tmp_path, "A01", "A02")
    shown = []
    ctx.window._notebook = SimpleNamespace(setCurrentByName=shown.append)
    sent = []
    ctx.notify.set_status = sent.append
    assert controller.show_track(ctx, "A01", "001", "02h30m", 3) is True
    assert (shown, st.focus, st.frame) == (["Tracking"], ("A01", 6), "02h30m")
    assert controller.show_track(ctx, "A02", "001", "02h30m", 3) is False          # A02 is not selected
    assert (st.focus, sent) == (("A01", 6), ["Select A02 on the plate to see its track."])
    assert controller.show_track(ctx, "A01", "001", "02h30m", 99) is False
    assert sent[-1] == "This cell is in no track."
