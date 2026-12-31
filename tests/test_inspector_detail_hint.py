"""An empty Detail tab says how to fill it, on the pages a click fills it on.

A page declares its words (``inspector_service.set_detail_hint``); the service shows them while nothing is picked there.
The hint is not a pick: it gives way to one, it neither opens nor keeps open an inspector, and it does not keep a user
on the Detail tab.
"""

from __future__ import annotations

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtWidgets import QApplication, QLabel, QSplitter, QVBoxLayout, QWidget  # noqa: E402

from review.core import band_fixed_actions  # noqa: E402
from review.core import inspector_service as svc  # noqa: E402
from tests._minimal_shell import build_page, minimal_shell  # noqa: E402
from tests._track_build import in_this_build  # noqa: E402

TRACKING_TEXT = "No track selected. Click a line, branch, cell or table row to see its images."
SCATTER_TEXT = "No cell selected. Click a point to see its cell."
NANOWELL_TEXT = "No nanowell selected. Click one on the array to see its cells."
HINT = "Click a thing to see it."


class _Desk:
    """A minimal shell at the desk: ``Hinted`` declares a hint (while ``offers``), ``Plain`` none, ``Bare`` a hint and no
    Data or Appearance page."""

    def __init__(self, qtbot, monkeypatch) -> None:
        self.ctx, window = minimal_shell(qtbot)
        split = QSplitter(Qt.Horizontal)
        page = QWidget()
        lay = QVBoxLayout(page)
        self.data, self.thing, self.other = (QLabel(n, page) for n in ("data", "thing", "other"))
        for w in (self.data, self.thing, self.other):
            lay.addWidget(w)
        split.addWidget(QWidget())
        split.addWidget(page)
        window.setCentralWidget(split)
        window._h_pane = split
        window.resize(1280, 800)
        window.show()
        self.leaf = "Hinted"
        self.offers = True
        monkeypatch.setattr(svc, "current_leaf", lambda _ctx: self.leaf)
        monkeypatch.setattr(svc, "_detail_hints", {})
        monkeypatch.setattr(svc, "_root_finders", [
            lambda _ctx, leaf: {} if leaf == "Bare" else {"data": self.data}])
        svc.set_detail_hint("Hinted", HINT, when=lambda _ctx: self.offers)
        svc.set_detail_hint("Bare", HINT)
        self.insp = svc.inspector(self.ctx)
        svc.sync(self.ctx)

    def visit(self, leaf: str) -> None:
        self.leaf = leaf
        svc.sync(self.ctx)

    def hint(self) -> str | None:
        """The words on the Detail tab, when they are the hint."""
        w = self.insp.tabWidget("detail")
        return w.text() if w is not None and w.property("detailHint") else None


@pytest.fixture
def desk(qtbot, monkeypatch):
    return _Desk(qtbot, monkeypatch)


def test_an_empty_detail_tab_is_enabled_and_says_how_to_fill_it(desk):
    label = desk.insp.tabWidget("detail")
    assert desk.hint() == HINT and desk.insp.isTabEnabled("detail")
    assert isinstance(label, QLabel) and label.wordWrap() and label.property("textRole") == "help"
    assert desk.insp.currentTab() == "data"                       # it was not brought forward
    assert svc.picked_detail(desk.ctx) is None
    desk.visit("Plain")
    assert desk.insp.tabWidget("detail") is None and not desk.insp.isTabEnabled("detail")


def test_a_pick_replaces_the_hint_and_clearing_it_puts_the_hint_back_and_leaves_the_tab(desk):
    svc.show_detail(desk.ctx, desk.thing, "Thing")
    assert desk.insp.tabWidget("detail") is desk.thing and svc.picked_detail(desk.ctx) is desk.thing
    assert desk.insp.currentTab() == "detail"
    svc.clear_detail(desk.ctx)
    assert desk.hint() == HINT and desk.insp.currentTab() == "data"
    svc.show_detail(desk.ctx, desk.thing, "Thing")
    svc.forget_detail(desk.ctx, desk.thing)
    assert desk.hint() == HINT and desk.insp.currentTab() == "data"


def test_clearing_when_nothing_is_picked_leaves_the_user_reading_the_hint(desk):
    desk.insp.showTab("detail")
    svc.clear_detail(desk.ctx)
    assert desk.insp.currentTab() == "detail" and desk.hint() == HINT


def test_changing_page_on_detail_goes_to_data_unless_the_new_page_has_a_pick(desk):
    desk.visit("Plain")
    svc.show_detail(desk.ctx, desk.thing, "Thing")
    desk.visit("Hinted")
    assert desk.hint() == HINT and desk.insp.currentTab() == "data"
    desk.insp.showTab("detail")                                   # reading the hint
    desk.visit("Plain")
    desk.visit("Hinted")
    assert desk.insp.currentTab() == "data"
    svc.show_detail(desk.ctx, desk.other, "Other")
    desk.visit("Plain")                                           # which has its own pick: stays on Detail
    assert desk.insp.currentTab() == "detail" and desk.insp.tabWidget("detail") is desk.thing
    desk.visit("Hinted")
    assert desk.insp.currentTab() == "detail" and desk.insp.tabWidget("detail") is desk.other


def test_leaving_a_pick_for_a_page_with_a_hint_goes_to_data(desk):
    desk.visit("Plain")
    svc.show_detail(desk.ctx, desk.thing, "Thing")
    assert desk.insp.currentTab() == "detail"
    desk.visit("Hinted")
    assert desk.insp.currentTab() == "data" and desk.hint() == HINT


def test_the_hint_never_opens_or_keeps_open_an_inspector(desk):
    desk.visit("Bare")
    assert not svc.is_open(desk.ctx)
    desk.visit("Hinted")
    assert svc.is_open(desk.ctx) and desk.insp.currentTab() == "data"
    svc.show_detail(desk.ctx, desk.thing, "Thing")
    desk.leaf = "Bare"
    svc.sync(desk.ctx)
    assert not svc.is_open(desk.ctx)


def test_the_hint_is_on_the_tab_again_after_close_and_open_without_opening_by_itself(desk):
    svc.close(desk.ctx)
    desk.visit("Plain")
    desk.visit("Hinted")
    assert not svc.is_open(desk.ctx)
    assert band_fixed_actions._available(desk.ctx, "detail")      # the Detail button offers it
    assert svc.toggle_tab(desk.ctx, "detail")
    assert desk.insp.currentTab() == "detail" and desk.hint() == HINT


def test_a_page_s_live_pick_comes_back_over_the_hint(desk):
    svc.show_detail(desk.ctx, desk.thing, "Thing")
    desk.visit("Plain")
    desk.visit("Hinted")
    assert desk.insp.tabWidget("detail") is desk.thing


def test_a_pick_that_is_current_again_replaces_the_hint_without_changing_tab(desk):
    live = {"on": False}
    desk.thing.pick_is_current = lambda: live["on"]
    svc.show_detail(desk.ctx, desk.thing, "Thing")
    desk.visit("Plain")
    desk.visit("Hinted")
    assert desk.hint() == HINT
    live["on"] = True
    desk.ctx.bus.focused_cell_changed.emit(None)
    assert desk.insp.tabWidget("detail") is desk.thing and desk.insp.currentTab() == "data"


def test_opening_detail_lends_a_pick_that_became_current_with_no_word_from_the_focus(desk):
    live = {"on": False}
    desk.thing.pick_is_current = lambda: live["on"]
    svc.show_detail(desk.ctx, desk.thing, "Thing")
    desk.visit("Plain")
    desk.visit("Hinted")
    live["on"] = True
    assert svc.open_tab(desk.ctx, "detail")
    assert desk.insp.tabWidget("detail") is desk.thing


def test_switching_mode_with_no_data_page_left_still_leaves_detail(desk, monkeypatch):
    monkeypatch.setattr(svc, "_root_finders", [lambda _ctx, _leaf: {"appearance": desk.data}])
    desk.visit("Plain")
    desk.visit("Hinted")
    svc.show_detail(desk.ctx, desk.thing, "Thing")
    svc.page_mode_changed(desk.ctx)
    assert desk.hint() == HINT and desk.insp.currentTab() == "appearance"


def test_another_dataset_leaves_the_hint_and_no_pick(desk):
    svc.show_detail(desk.ctx, desk.thing, "Thing")
    desk.ctx.bus.dataset_loaded.emit(None)
    assert desk.hint() == HINT and svc.picked_detail(desk.ctx) is None and desk.insp.currentTab() == "data"


def test_a_hint_that_stops_applying_goes_and_comes_back(desk):
    desk.insp.showTab("detail")
    desk.offers = False
    svc.sync_hint(desk.ctx)
    assert desk.insp.tabWidget("detail") is None and desk.insp.currentTab() == "data"
    assert not band_fixed_actions._available(desk.ctx, "detail")
    desk.offers = True
    svc.sync_hint(desk.ctx)
    assert desk.hint() == HINT and desk.insp.currentTab() == "data"


def test_a_hint_that_stops_applying_closes_an_inspector_that_held_nothing_else(desk):
    applies = {"on": True}
    svc.set_detail_hint("Bare", HINT, when=lambda _ctx: applies["on"])
    desk.visit("Bare")
    assert svc.open_tab(desk.ctx, "detail") and desk.hint() == HINT      # the user's own press
    applies["on"] = False
    svc.sync_hint(desk.ctx)
    assert not svc.is_open(desk.ctx)
    desk.visit("Hinted")                                                   # it was not the user's ✕
    assert svc.is_open(desk.ctx)


def test_a_page_that_declares_its_hint_after_the_page_change_still_shows_it(desk):
    """A section is built on its first visit, after ``sync`` has filled the inspector: ``retry``, which the build asks
    for, puts the hint on."""
    desk.visit("Late")
    assert desk.insp.tabWidget("detail") is None
    svc.set_detail_hint("Late", HINT)
    svc.retry(desk.ctx)
    assert desk.hint() == HINT


def test_switching_mode_on_detail_goes_to_data(desk):
    svc.show_detail(desk.ctx, desk.thing, "Thing")
    svc.page_mode_changed(desk.ctx)
    assert desk.hint() == HINT and desk.insp.currentTab() == "data"


def test_the_inspector_cell_viewer_offers_no_back_to_the_hint(desk, monkeypatch):
    from review.features.cell_inspector import controller as ci

    told = []

    class Card(QLabel):
        cell = None

        class st:
            request = 0

        def set_replaced(self, widget):
            told.append(widget)

        def show_cell(self, _cell):
            pass

    card = Card(desk.ctx.window)
    monkeypatch.setattr(ci, "can_inspect", lambda _ctx: True)
    monkeypatch.setattr(ci, "_card", lambda _ctx: card)
    monkeypatch.setattr("review.core.cell_focus.set_focused_cell", lambda _ctx, _cell: None)
    assert desk.hint() == HINT
    from review.core.focus_state import FocusedCell

    ci.open_inspector(desk.ctx, FocusedCell(well="A01", fov="001", tp="0", nucleus_id=1))
    assert told == [None] and desk.insp.tabWidget("detail") is card


def test_the_phone_s_sheet_shows_the_hint_wrapped_inside_it(qtbot, monkeypatch):
    from core import phone_layout

    desk = _Desk(qtbot, monkeypatch)

    class Sheet:
        def open_inspector(self):
            return True

        def close_inspector(self):
            pass

        def inspector_is_open(self):
            return True

    svc.set_phone_host(desk.ctx, Sheet())
    phone_layout.set_on(True)
    try:
        holder = QWidget()
        qtbot.addWidget(holder)
        holder.resize(300, 600)
        lay = QVBoxLayout(holder)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(desk.insp)
        holder.show()
        svc.set_detail_hint("Hinted", TRACKING_TEXT)
        svc.fill(desk.ctx)
        assert desk.insp.showTab("detail")
        QApplication.processEvents()
        label = desk.insp.tabWidget("detail")
        assert label.text() == TRACKING_TEXT
        right = label.mapTo(holder, label.rect().topRight()).x()
        assert right < holder.width() and label.height() > label.fontMetrics().height() * 1.5   # more than one line
        lay.removeWidget(desk.insp)
        desk.insp.setParent(None)
    finally:
        phone_layout.set_on(False)


# ── the three pages ─────────────────────────────────────────────────────────

def _built(pages):
    """*pages*, without the Tracking page in a build that left the feature out."""
    return [p for p in pages if in_this_build() or "Tracking" not in (p if isinstance(p, str) else p[0])]


@pytest.mark.parametrize("page, text", _built(
    [("Tracking", TRACKING_TEXT), ("Scatter Plot", SCATTER_TEXT), ("Nanowells", NANOWELL_TEXT)]))
def test_each_page_declares_its_hint_under_its_own_name(qtbot, monkeypatch, page, text):
    monkeypatch.setattr(svc, "_detail_hints", {})
    ctx = build_page(qtbot, page)[0]
    assert page in ctx.features.sub_leaves("Plotting") or ctx.features.get(page) is not None
    assert list(svc._detail_hints) == [page]
    assert svc._detail_hints[page][0] == text


def test_scatter_offers_the_hint_only_where_a_point_is_a_cell(qtbot, monkeypatch, mini_dataset):
    monkeypatch.setattr(svc, "_detail_hints", {})
    ctx = build_page(qtbot, "Scatter Plot", mini_dataset)[0]
    assert svc.hint_for(ctx, "Scatter Plot") == SCATTER_TEXT
    ctx.state.scatter.mode = "aggregate"
    assert svc.hint_for(ctx, "Scatter Plot") is None
    ctx.state.scatter.mode = "cells"
    monkeypatch.setattr("review.core.observation_band.effective_observations", lambda _ctx, _leaf: "nanowells")
    assert svc.hint_for(ctx, "Scatter Plot") is None


@pytest.mark.parametrize("page", _built(["Tracking", "Scatter Plot", "Nanowells"]))
def test_no_page_offers_the_hint_without_a_dataset(qtbot, monkeypatch, page):
    monkeypatch.setattr(svc, "_detail_hints", {})
    ctx = build_page(qtbot, page)[0]
    assert svc.hint_for(ctx, page) is None


def test_nanowells_offers_no_hint_on_a_dataset_it_draws_nothing_of(qtbot, monkeypatch, mini_dataset):
    monkeypatch.setattr(svc, "_detail_hints", {})
    ctx = build_page(qtbot, "Nanowells", mini_dataset)[0]
    assert svc.hint_for(ctx, "Nanowells") is None


def test_tracking_s_hint_follows_what_there_is_to_click(qtbot, tmp_path, monkeypatch):
    pytest.importorskip("review.features.tracking")
    pytest.importorskip("tifffile")
    from tests.test_tracking_viewer import _focus, _open

    monkeypatch.setattr(svc, "_detail_hints", {})
    ctx, _st, _ds = _open(qtbot, tmp_path)
    monkeypatch.setattr(svc, "current_leaf", lambda _ctx: "Tracking")
    insp = svc.inspector(ctx)
    svc.sync(ctx)
    assert insp.tabWidget("detail").text() == TRACKING_TEXT and svc.picked_detail(ctx) is None
    viewer = _focus(qtbot, ctx, "A01", 6, frames=4)
    assert insp.tabWidget("detail") is viewer
    viewer._pop_btn.click()                                        # popped out: "No track selected" would be untrue
    assert insp.tabWidget("detail") is None and svc.hint_for(ctx, "Tracking") is None
    viewer._popout.close()
    assert insp.tabWidget("detail") is viewer
    from review.features.tracking import controller

    controller.clear_focus(ctx)
    assert insp.tabWidget("detail").text() == TRACKING_TEXT
    ctx.state.selection.selected_wells = set()
    controller.tr_on_selection_changed(ctx)
    assert insp.tabWidget("detail") is None                        # no wells: nothing to click


def test_tracking_s_hint_is_back_after_clearing_a_popped_out_track(qtbot, tmp_path, monkeypatch):
    pytest.importorskip("review.features.tracking")
    pytest.importorskip("tifffile")
    from tests.test_tracking_viewer import _focus, _open

    monkeypatch.setattr(svc, "_detail_hints", {})
    ctx, _st, _ds = _open(qtbot, tmp_path)
    monkeypatch.setattr(svc, "current_leaf", lambda _ctx: "Tracking")
    svc.sync(ctx)
    viewer = _focus(qtbot, ctx, "A01", 6, frames=4)
    viewer._pop_btn.click()
    from review.features.tracking import controller

    controller.clear_focus(ctx)
    qtbot.waitUntil(lambda: not viewer.popped_out(), timeout=5000)
    assert svc.inspector(ctx).tabWidget("detail").text() == TRACKING_TEXT


def test_a_greyed_detail_button_says_nothing_here_opens_in_detail(qtbot, mini_dataset):
    ctx, window, _frame, _bands = build_page(qtbot, "Bar Plots", mini_dataset)
    window.show()
    qtbot.waitExposed(window)
    group = band_fixed_actions.group_of(band_fixed_actions.page_actions(ctx))
    band_fixed_actions.refresh(ctx)
    assert not group.segment("detail").isEnabled()
    assert group.segment("detail").toolTip() == "Nothing on this page opens in Detail."


def test_tracking_s_hint_is_back_when_a_popped_out_viewer_is_emptied_by_an_unread_well(qtbot, tmp_path, monkeypatch):
    pytest.importorskip("review.features.tracking")
    pytest.importorskip("tifffile")
    from review.features.tracking import controller
    from tests.test_tracking_viewer import _focus, _open

    monkeypatch.setattr(svc, "_detail_hints", {})
    ctx, _st, _ds = _open(qtbot, tmp_path, wells=("A01", "B01"), shown=("A01",))
    monkeypatch.setattr(svc, "current_leaf", lambda _ctx: "Tracking")
    svc.sync(ctx)
    viewer = _focus(qtbot, ctx, "A01", 6, frames=4)
    viewer._pop_btn.click()
    controller.set_focus(ctx, "B01", 6)                            # not read: the viewer empties and its window closes
    assert not viewer.popped_out()
    assert svc.inspector(ctx).tabWidget("detail").text() == TRACKING_TEXT


def test_nanowells_hint_comes_once_the_tables_are_read(qtbot, tmp_path, monkeypatch):
    from review.features.nanowell import controller as nwc
    from tests._page_datasets import build

    monkeypatch.setattr(svc, "_detail_hints", {})
    data, wells = build("nanowell", tmp_path)
    ctx, window, _frame, _bands = build_page(qtbot, "Nanowells", data)
    window.show()
    monkeypatch.setattr(svc, "current_leaf", lambda _ctx: "Nanowells")
    ctx.state.selection.selected_wells = set(wells)
    svc.sync(ctx)
    assert svc.inspector(ctx).tabWidget("detail") is None          # nothing read, nothing to click
    nwc.ensure_loaded(ctx)
    qtbot.waitUntil(lambda: nwc.nanowell_empty_reason(ctx) is None, timeout=20000)
    qtbot.waitUntil(lambda: svc.inspector(ctx).tabWidget("detail") is not None, timeout=5000)
    assert svc.inspector(ctx).tabWidget("detail").text() == NANOWELL_TEXT


def test_scatter_s_redraw_takes_the_hint_off_under_nanowell_observations(qtbot, monkeypatch, mini_dataset):
    from review.features.scatter.controller import redraw_scatter_orchestrate

    monkeypatch.setattr(svc, "_detail_hints", {})
    ctx = build_page(qtbot, "Scatter Plot", mini_dataset)[0]
    monkeypatch.setattr(svc, "current_leaf", lambda _ctx: "Scatter Plot")
    svc.sync(ctx)
    assert svc.inspector(ctx).tabWidget("detail").text() == SCATTER_TEXT
    monkeypatch.setattr("review.core.observation_band.effective_observations", lambda _ctx, _leaf: "nanowells")
    redraw_scatter_orchestrate(ctx)
    assert svc.inspector(ctx).tabWidget("detail") is None
