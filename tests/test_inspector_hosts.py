"""Where a window's inspector is hosted: a column at the desk, the Controls
sheet in phone layout — and that the same calls reach either.

The window here is the minimal shell's (``tests/_minimal_shell.py``) with the
splitter Review's pages sit in built the way ``app_shell_view`` builds it: the
rail as pane 0 and the page as pane 1.
"""

from __future__ import annotations

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractButton, QApplication, QLabel, QLineEdit, QPushButton, QScrollArea, QSplitter, QVBoxLayout, QWidget,
)

from review.core import inspector_service as svc
from tests._minimal_shell import minimal_shell
from tests.test_phone_layout import app_sheet  # noqa: F401
from widgets.inspector import Inspector


@pytest.fixture
def desk(qtbot, monkeypatch):
    ctx, window = minimal_shell(qtbot)
    split = QSplitter(Qt.Horizontal)
    rail = QWidget()
    rail.setFixedWidth(200)
    page = QWidget()
    lay = QVBoxLayout(page)
    labels = {n: QLabel(n, page) for n in ("a", "b", "c")}
    for lab in labels.values():
        lay.addWidget(lab)
    split.addWidget(rail)
    split.addWidget(page)
    window.setCentralWidget(split)
    window._h_pane = split
    window.resize(1280, 800)
    window.show()
    leaf = {"name": "Bar Plots"}
    monkeypatch.setattr(svc, "current_leaf", lambda _ctx: leaf["name"])
    return ctx, window, split, rail, page, labels, leaf


def _order(page) -> list[str]:
    lay = page.layout()
    return [lay.itemAt(i).widget().text() for i in range(lay.count())]


def test_at_the_desk_the_inspector_is_the_last_pane_and_the_rail_keeps_its_index(desk):
    ctx, _win, split, rail, page, labels, _leaf = desk
    assert svc.push(ctx, "fc", "Fold change", labels["b"], tab="data")
    dock = svc.host(ctx).dock
    assert svc.is_open(ctx)
    assert split.indexOf(rail) == 0 and split.indexOf(page) == 1
    assert split.indexOf(dock) == 2
    assert dock.isAncestorOf(labels["b"])
    assert svc.inspector(ctx).currentKey() == "fc"
    svc.close(ctx)
    assert split.count() == 2 and split.indexOf(rail) == 0
    assert _order(page) == ["a", "b", "c"]
    assert not svc.is_open(ctx)


def test_the_column_takes_its_width_from_the_page_and_never_from_the_rail(desk):
    ctx, _win, split, rail, page, labels, _leaf = desk
    before = page.width()
    svc.push(ctx, "fc", "Fold change", labels["b"], tab="data")
    dock = svc.host(ctx).dock
    QApplication.processEvents()
    assert rail.width() == 200
    assert svc.MIN_WIDTH <= dock.width() <= svc.MAX_WIDTH
    assert page.width() < before


def test_the_close_button_closes_the_column_and_gives_the_page_back(desk):
    ctx, _win, split, _rail, page, labels, _leaf = desk
    svc.push(ctx, "fc", "Fold change", labels["b"], tab="data")
    svc.inspector(ctx).close_button.click()
    assert not svc.is_open(ctx)
    assert _order(page) == ["a", "b", "c"]


def test_back_from_a_data_page_at_the_desk_closes_when_nothing_else_is_there(desk):
    """At the desk the Data tab has no first page (it is the band), so Back
    from a Data page with no Display or Style to fall to closes the column."""
    ctx, _win, _split, _rail, page, labels, _leaf = desk
    svc.push(ctx, "fc", "Fold change", labels["b"], tab="data")
    svc.inspector(ctx).back_button.click()
    assert not svc.is_open(ctx)
    assert _order(page) == ["a", "b", "c"]


def test_a_page_change_gives_the_last_page_its_widgets_and_fills_from_the_new_one(desk):
    ctx, _win, _split, _rail, page, labels, leaf = desk
    other = QLabel("line display")
    other.setParent(page)
    roots = {"Bar Plots": labels["a"], "Line Graphs": other}
    finder = lambda _ctx, name: {"appearance": roots.get(name)}   # noqa: E731
    svc.add_root_finder(finder)
    try:
        assert svc.open_tab(ctx, "appearance")
        insp = svc.inspector(ctx)
        assert insp.title() == "Bar Plots" and insp.tabWidget("appearance") is labels["a"]
        svc.push(ctx, "fc", "Fold change", labels["b"], tab="appearance")
        leaf["name"] = "Line Graphs"
        svc.sync(ctx)
        assert _order(page) == ["a", "b", "c"]            # both went home
        assert svc.is_open(ctx)                           # the column stays
        assert insp.title() == "Line Graphs" and insp.tabWidget("appearance") is other
        assert insp.depth() == 0
        leaf["name"] = "Home"                             # a page with nothing to show
        svc.sync(ctx)
        assert not svc.is_open(ctx)
        leaf["name"] = "Bar Plots"                        # and it returns with the next that has
        svc.sync(ctx)
        assert svc.is_open(ctx) and insp.tabWidget("appearance") is labels["a"]
    finally:
        svc._root_finders.remove(finder)


def test_the_fixed_button_toggles_its_tab(desk):
    ctx, _win, _split, _rail, page, labels, _leaf = desk
    finder = lambda _ctx, _name: {"appearance": labels["a"], "detail": labels["c"]}   # noqa: E731
    svc.add_root_finder(finder)
    try:
        assert svc.toggle_tab(ctx, "appearance") is True
        assert svc.inspector(ctx).currentTab() == "appearance"
        assert svc.toggle_tab(ctx, "detail") is True        # another tab: switches, stays open
        assert svc.is_open(ctx) and svc.inspector(ctx).currentTab() == "detail"
        assert svc.toggle_tab(ctx, "detail") is False       # the same tab: closes
        assert not svc.is_open(ctx)
        assert _order(page) == ["a", "b", "c"]
    finally:
        svc._root_finders.remove(finder)


def test_a_tab_the_page_has_nothing_for_does_not_open(desk):
    ctx, *_ = desk
    assert svc.open_tab(ctx, "detail") is False
    assert not svc.is_open(ctx)


def test_detail_shows_the_picked_thing_and_clearing_it_closes_an_empty_inspector(desk):
    ctx, _win, _split, _rail, page, labels, _leaf = desk
    assert svc.show_detail(ctx, labels["c"], "Cell 14")
    insp = svc.inspector(ctx)
    assert insp.currentTab() == "detail" and insp.currentWidget() is labels["c"]
    svc.clear_detail(ctx)
    assert not svc.is_open(ctx)
    assert _order(page) == ["a", "b", "c"]


def test_the_width_the_user_left_is_remembered(desk):
    from core import app_settings as settings
    ctx, _win, split, _rail, _page, labels, _leaf = desk
    svc.push(ctx, "fc", "Fold change", labels["b"], tab="data")
    dock = svc.host(ctx).dock
    sizes = split.sizes()
    sizes[1] -= 60
    sizes[2] += 60
    split.setSizes(sizes)
    split.splitterMoved.emit(0, 2)
    assert int(settings.app_settings().value(svc.WIDTH_SETTING)) == dock.width()
    want = dock.width()
    svc.close(ctx)
    svc.push(ctx, "fc", "Fold change", labels["b"], tab="data")
    assert svc.host(ctx).dock.width() == want


def test_switching_layout_gives_a_pushed_page_back_first(desk):
    from core import phone_layout
    ctx, _win, split, _rail, page, labels, _leaf = desk
    svc.push(ctx, "fc", "Fold change", labels["b"], tab="data")
    for listener in list(phone_layout._listeners):
        if getattr(listener, "__self__", None) is svc.host(ctx):
            listener(True)
    assert _order(page) == ["a", "b", "c"]
    assert split.count() == 2


def test_in_phone_layout_the_same_calls_reach_the_registered_phone_host(desk, monkeypatch):
    from core import phone_layout
    ctx, _win, split, _rail, _page, labels, _leaf = desk

    class Phone:
        open_ = False

        def open_inspector(self):
            self.open_ = True
            return True

        def close_inspector(self):
            self.open_ = False

        def inspector_is_open(self):
            return self.open_

    phone = Phone()
    svc.set_phone_host(ctx, phone)
    monkeypatch.setattr(phone_layout, "is_on", lambda: True)
    assert svc.push(ctx, "fc", "Fold change", labels["b"], tab="data")
    assert phone.open_ and svc.is_open(ctx)
    assert split.count() == 2                       # no desk column in phone layout
    assert svc.inspector(ctx).currentKey() == "fc"
    svc.close(ctx)
    assert not phone.open_


def test_in_split_view_a_control_pressed_in_the_other_pane_makes_that_pane_the_one_served(desk):
    """A button press does not move Split View's focus (a button is not pane
    content), so the service focuses the pane the pressed control sits in."""
    ctx, _win, _split, _rail, page, labels, _leaf = desk
    pane_a, pane_b = QWidget(page), QWidget(page)
    in_b = QLabel("in b", pane_b)
    split = ctx.runtime.split
    split.active = True
    split.pane_widgets = {"Plotting": pane_a, "Image Browser": pane_b}
    split.focused = "Plotting"
    try:
        svc.push(ctx, "x", "X", labels["b"], tab="data", anchor=in_b)
        assert split.focused == "Image Browser"
    finally:
        split.active = False
        split.pane_widgets = {}


def test_a_redraw_of_a_page_off_screen_leaves_the_detail_tab_to_the_page_on_screen(desk):
    """A worker finishing for a page the user has left redraws that page's detail with ``reveal=False``; it took
    over the Detail tab of the page on screen (#1385 review row A3). Its anchor is hidden, so the tab stays."""
    ctx, _win, _split, _rail, _page, labels, leaf = desk
    assert svc.show_detail(ctx, labels["c"], "Cell 14")
    elsewhere = QLabel("a page off screen")              # never shown: the page the user left
    assert not svc.show_detail(ctx, labels["a"], "Nanowell", anchor=elsewhere, reveal=False)
    assert svc.inspector(ctx).tabWidget("detail") is labels["c"]
    assert svc.show_detail(ctx, labels["a"], "Nanowell", anchor=labels["b"], reveal=False), \
        "a redraw of the page on screen is still shown"
    assert svc.inspector(ctx).tabWidget("detail") is labels["a"]
    assert not svc.show_detail(ctx, labels["b"], "Nanowell", anchor=elsewhere, reveal=False)
    _visit(ctx, leaf, "Line Graphs", "Bar Plots")
    assert svc.inspector(ctx).tabWidget("detail") is labels["a"], "a refused redraw was recorded as the pick"


# ── a pick stays with its page ───────────────────────────────────────────────

def _visit(ctx, leaf, *names):
    """Change page as ``tab_controller.on_tab_change`` does: the leaf, then ``sync``."""
    for name in names:
        leaf["name"] = name
        svc.sync(ctx)


@pytest.mark.parametrize("fill", [True, False])
def test_a_page_left_and_returned_to_gets_its_pick_back_on_detail(desk, fill):
    ctx, _win, _split, _rail, page, labels, leaf = desk
    assert svc.show_detail(ctx, labels["c"], "Cell", fill=fill)
    insp = svc.inspector(ctx)
    _visit(ctx, leaf, "Home")                              # nothing there; the user was on Detail
    assert insp.tabWidget("detail") is None and _order(page) == ["a", "b", "c"]
    _visit(ctx, leaf, "Bar Plots")
    assert insp.tabWidget("detail") is labels["c"] and insp.isTabEnabled("detail")
    assert insp.tabFilled("detail") is fill
    assert svc.is_open(ctx) and insp.currentTab() == "detail"


def test_each_page_gets_its_own_pick_back(desk):
    ctx, _win, _split, _rail, _page, labels, leaf = desk
    svc.show_detail(ctx, labels["a"], "Cell")
    _visit(ctx, leaf, "Line Graphs")
    insp = svc.inspector(ctx)
    assert insp.tabWidget("detail") is None
    svc.show_detail(ctx, labels["b"], "Cell")
    _visit(ctx, leaf, "Bar Plots")
    assert insp.tabWidget("detail") is labels["a"]
    _visit(ctx, leaf, "Line Graphs")
    assert insp.tabWidget("detail") is labels["b"]


def test_a_cleared_pick_stays_cleared_and_clearing_touches_the_page_on_screen_only(desk):
    ctx, _win, _split, _rail, _page, labels, leaf = desk
    svc.show_detail(ctx, labels["a"], "Cell")
    _visit(ctx, leaf, "Line Graphs")
    svc.show_detail(ctx, labels["b"], "Cell")
    svc.clear_detail(ctx)
    _visit(ctx, leaf, "Bar Plots")
    insp = svc.inspector(ctx)                               # clearing closed an inspector with nothing else to show
    assert svc.open_tab(ctx, "detail") and insp.tabWidget("detail") is labels["a"]     # Line Graphs' clear was not this
    _visit(ctx, leaf, "Line Graphs")
    assert insp.tabWidget("detail") is None


def test_a_pick_forgotten_from_another_page_is_not_given_back(desk):
    ctx, _win, _split, _rail, _page, labels, leaf = desk
    svc.show_detail(ctx, labels["a"], "Cell")
    _visit(ctx, leaf, "Line Graphs")
    svc.show_detail(ctx, labels["b"], "Cell")
    svc.forget_detail(ctx, labels["a"])
    insp = svc.inspector(ctx)
    assert insp.tabWidget("detail") is labels["b"]          # another widget's tab is left alone
    _visit(ctx, leaf, "Bar Plots")
    assert insp.tabWidget("detail") is None
    _visit(ctx, leaf, "Line Graphs")
    assert insp.tabWidget("detail") is labels["b"]


def test_forgetting_the_widget_on_show_empties_the_tab_and_every_page(desk):
    ctx, _win, _split, _rail, page, labels, leaf = desk
    svc.show_detail(ctx, labels["a"], "Cell")
    svc.forget_detail(ctx, labels["a"])
    assert not svc.is_open(ctx) and _order(page) == ["a", "b", "c"]
    _visit(ctx, leaf, "Bar Plots")
    assert svc.inspector(ctx).tabWidget("detail") is None


def test_forgetting_a_widget_still_on_the_tab_leaves_the_new_page_its_own_pick(desk):
    ctx, _win, _split, _rail, _page, labels, leaf = desk
    svc.show_detail(ctx, labels["a"], "Cell")
    _visit(ctx, leaf, "Line Graphs")
    svc.show_detail(ctx, labels["b"], "Cell")
    leaf["name"] = "Bar Plots"                              # the page has changed and the inspector has not followed yet
    svc.forget_detail(ctx, labels["b"])
    svc.sync(ctx)
    assert svc.remembered_pick(ctx, "Bar Plots") is labels["a"]
    assert svc.open_tab(ctx, "detail") and svc.inspector(ctx).currentWidget() is labels["a"]


def test_forgetting_before_there_is_an_inspector_makes_none(desk):
    ctx, _win, _split, _rail, _page, labels, _leaf = desk
    svc.forget_detail(ctx, labels["a"])
    assert not ctx.widgets.has(svc.KEY)


def test_another_dataset_forgets_every_pick(desk):
    ctx, _win, _split, _rail, _page, labels, leaf = desk
    svc.show_detail(ctx, labels["a"], "Cell")
    _visit(ctx, leaf, "Line Graphs")
    ctx.bus.dataset_loaded.emit(None)
    _visit(ctx, leaf, "Bar Plots")
    assert svc.inspector(ctx).tabWidget("detail") is None


def test_a_mode_change_forgets_the_page_s_pick(desk):
    ctx, _win, _split, _rail, _page, labels, leaf = desk
    svc.show_detail(ctx, labels["a"], "Cell")
    svc.page_mode_changed(ctx)
    _visit(ctx, leaf, "Line Graphs", "Bar Plots")
    assert svc.inspector(ctx).tabWidget("detail") is None


def test_a_picked_widget_deleted_meanwhile_is_not_given_back(desk):
    import shiboken6

    ctx, _win, _split, _rail, page, _labels, leaf = desk
    doomed = QLabel("doomed", page)
    svc.show_detail(ctx, doomed, "Cell")
    _visit(ctx, leaf, "Line Graphs")
    shiboken6.delete(doomed)
    _visit(ctx, leaf, "Bar Plots")
    assert svc.inspector(ctx).tabWidget("detail") is None


def test_the_host_does_not_keep_a_picked_widget_alive(desk):
    import gc

    ctx, _win, _split, _rail, _page, _labels, leaf = desk
    loose = QLabel("loose")                                 # no parent: only its owner's reference holds it
    svc.show_detail(ctx, loose, "Cell")
    _visit(ctx, leaf, "Line Graphs")
    ref, _fill = svc.host(ctx).picks["Bar Plots"]
    del loose
    gc.collect()
    assert ref() is None
    _visit(ctx, leaf, "Bar Plots")
    assert svc.inspector(ctx).tabWidget("detail") is None


def test_a_redraw_after_closing_keeps_the_inspector_closed(desk):
    ctx, _win, _split, _rail, page, labels, _leaf = desk
    svc.show_detail(ctx, labels["a"], "Cell")
    svc.close(ctx)
    assert svc.show_detail(ctx, labels["a"], "Cell", anchor=page, reveal=False)
    assert not svc.is_open(ctx)


def test_on_a_phone_the_sheet_opened_on_a_page_again_holds_its_pick(desk, monkeypatch):
    from core import phone_layout

    ctx, _win, _split, _rail, page, labels, leaf = desk

    class Phone:
        def open_inspector(self):
            return True

        def close_inspector(self):
            pass

        def inspector_is_open(self):
            return False

    svc.set_phone_host(ctx, Phone())
    monkeypatch.setattr(phone_layout, "is_on", lambda: True)
    svc.show_detail(ctx, labels["a"], "Cell")
    _visit(ctx, leaf, "Line Graphs")
    assert svc.inspector(ctx).tabWidget("detail") is None
    _visit(ctx, leaf, "Bar Plots")
    assert svc.inspector(ctx).tabWidget("detail") is None and _order(page) == ["a", "b", "c"], "a closed sheet took it"
    svc.fill(ctx)                                           # what the shell does as the sheet opens
    assert svc.inspector(ctx).tabWidget("detail") is labels["a"]


def test_one_widget_is_one_page_s_pick_the_last_it_was_given_for(desk):
    """The Cell Inspector's card is one widget for the window: opened on Scatter for one cell and on Segmentation for
    another, Scatter must not get it back showing the other page's cell."""
    ctx, _win, _split, _rail, _page, labels, leaf = desk
    card = labels["a"]
    svc.show_detail(ctx, card, "Cell 1")
    _visit(ctx, leaf, "Line Graphs")
    svc.show_detail(ctx, card, "Cell 2")
    _visit(ctx, leaf, "Bar Plots")
    assert svc.inspector(ctx).tabWidget("detail") is None and svc.remembered_pick(ctx, "Bar Plots") is None
    assert svc.remembered_pick(ctx, "Line Graphs") is card


def test_the_detail_button_is_enabled_for_a_pick_left_while_the_inspector_is_closed(desk):
    from review.core import band_fixed_actions as bfa

    ctx, _win, _split, _rail, _page, labels, leaf = desk
    svc.show_detail(ctx, labels["a"], "Cell")
    svc.close(ctx)
    _visit(ctx, leaf, "Line Graphs")
    assert not bfa._available(ctx, "detail")
    _visit(ctx, leaf, "Bar Plots")
    assert svc.inspector(ctx).tabWidget("detail") is None and bfa._available(ctx, "detail")
    assert svc.open_tab(ctx, "detail") and svc.inspector(ctx).currentWidget() is labels["a"]


def test_another_dataset_empties_the_detail_tab_on_show(desk):
    ctx, _win, _split, _rail, page, labels, _leaf = desk
    svc.show_detail(ctx, labels["c"], "Cell")
    told = []
    svc.add_listener(told.append)
    try:
        ctx.bus.dataset_loaded.emit(None)
    finally:
        svc._listeners.remove(told.append)
    assert svc.inspector(ctx).tabWidget("detail") is None and told == [ctx]
    assert _order(page) == ["a", "b", "c"]


def test_a_filed_pick_is_shown_on_its_own_page_only(desk):
    ctx, _win, _split, _rail, _page, labels, leaf = desk
    svc.show_detail(ctx, labels["a"], "Cell")
    svc.file_detail(ctx, "Line Graphs", labels["b"])
    insp = svc.inspector(ctx)
    assert insp.tabWidget("detail") is labels["a"]
    _visit(ctx, leaf, "Line Graphs")
    assert insp.tabWidget("detail") is labels["b"]


def test_forgetting_a_page_by_name_leaves_the_others(desk):
    ctx, _win, _split, _rail, _page, labels, leaf = desk
    svc.forget_page(ctx, "Bar Plots")                       # before there is an inspector: nothing to do
    assert not ctx.widgets.has(svc.KEY) and svc.remembered_pick(ctx, "Bar Plots") is None
    svc.show_detail(ctx, labels["a"], "Cell")
    _visit(ctx, leaf, "Line Graphs")
    svc.show_detail(ctx, labels["b"], "Cell")
    svc.forget_page(ctx, "Bar Plots")
    assert svc.remembered_pick(ctx, "Bar Plots") is None and svc.remembered_pick(ctx, "Line Graphs") is labels["b"]


def test_detail_is_lent_again_on_the_same_page_after_the_inspector_gave_everything_back(desk):
    """What closing the phone's sheet does: the shell gives every widget back, and the page is still the one served."""
    from review.core import band_fixed_actions as bfa

    ctx, _win, _split, _rail, page, labels, _leaf = desk
    svc.show_detail(ctx, labels["a"], "Cell")
    svc.inspector(ctx).giveBackAll()
    assert _order(page) == ["a", "b", "c"] and svc.host(ctx).leaf == "Bar Plots" and bfa._available(ctx, "detail")
    assert svc.open_tab(ctx, "detail") and svc.inspector(ctx).currentWidget() is labels["a"]


def test_a_pick_filed_for_the_page_still_served_is_on_its_tab_at_once_and_opens_nothing(desk):
    ctx, _win, _split, _rail, page, labels, _leaf = desk
    svc.push(ctx, "fc", "Fold change", labels["b"], tab="data")
    told = []
    svc.add_listener(told.append)
    try:
        svc.file_detail(ctx, "Bar Plots", labels["a"])
    finally:
        svc._listeners.remove(told.append)
    insp = svc.inspector(ctx)
    assert insp.tabWidget("detail") is labels["a"] and insp.currentWidget() is labels["b"] and told == [ctx]
    svc.close(ctx)
    svc.file_detail(ctx, "Bar Plots", labels["c"])
    assert not svc.is_open(ctx) and insp.tabWidget("detail") is None and _order(page) == ["a", "b", "c"]


def test_a_redraw_in_the_other_pane_of_split_view_is_kept_for_it_and_leaves_the_focus(desk, monkeypatch):
    from review.core import split_view

    ctx, _win, _split, _rail, page, labels, leaf = desk
    other = QWidget(page.parentWidget())
    other.show()
    mark = QLabel("m", other)
    mark.show()
    ctx.runtime.split.active = True
    ctx.runtime.split.pane_widgets = {"Tracking": other, "Bar Plots": page}
    ctx.runtime.split.focused = "Bar Plots"
    svc.show_detail(ctx, labels["a"], "Cell")
    assert not svc.show_detail(ctx, labels["c"], "Track", anchor=mark, reveal=False)
    assert ctx.runtime.split.focused == "Bar Plots" and svc.inspector(ctx).tabWidget("detail") is labels["a"]
    assert svc.remembered_pick(ctx, "Tracking") is labels["c"] and svc.remembered_pick(ctx, "Bar Plots") is labels["a"]
    assert not svc.serves(ctx, mark) and svc.serves(ctx, labels["b"])
    focused = []
    monkeypatch.setattr(split_view, "focus_split", lambda _ctx, top: (focused.append(top), leaf.update(name=top)))
    svc.show_detail(ctx, labels["a"], "Cell", anchor=labels["b"], reveal=False)
    assert "Tracking" not in focused and svc.remembered_pick(ctx, "Tracking") is labels["c"]
    svc.show_detail(ctx, labels["c"], "Track", anchor=mark)             # clicked there
    assert focused[-1] == "Tracking"
    _visit(ctx, leaf, "Tracking")
    assert svc.inspector(ctx).tabWidget("detail") is labels["c"]
    ctx.runtime.split.active = False


def test_a_quiet_redraw_with_no_anchor_is_the_page_on_screen_s(desk):
    ctx, _win, _split, _rail, _page, labels, _leaf = desk
    svc.host(ctx)
    svc.close(ctx)
    assert svc.show_detail(ctx, labels["a"], "Cell", reveal=False)
    assert not svc.is_open(ctx) and svc.remembered_pick(ctx, "Bar Plots") is labels["a"]


def test_a_pane_holding_several_pages_keeps_the_pick_for_the_page_it_shows(desk, monkeypatch):
    from review.core import tab_controller

    ctx, _win, _split, _rail, page, labels, _leaf = desk
    other = QWidget(page.parentWidget())
    other.show()
    monkeypatch.setattr(tab_controller, "_resolve_leaf", lambda _ctx, top: {"Plotting": "Heat Map"}.get(top, top))
    split = ctx.runtime.split
    split.active, split.pane_widgets, split.focused = True, {"Plotting": other, "Bar Plots": page}, "Bar Plots"
    svc.show_detail(ctx, labels["c"], "Cell", anchor=other, reveal=False)
    assert svc.remembered_pick(ctx, "Heat Map") is labels["c"] and svc.remembered_pick(ctx, "Plotting") is None
    split.active = False


def test_a_quiet_redraw_off_screen_leaves_the_page_its_pick(desk):
    ctx, _win, _split, _rail, _page, labels, leaf = desk
    svc.show_detail(ctx, labels["a"], "Cell", anchor=labels["b"])
    _visit(ctx, leaf, "Line Graphs")
    labels["b"].hide()
    assert not svc.show_detail(ctx, labels["a"], "Cell", anchor=labels["b"], reveal=False)
    _visit(ctx, leaf, "Bar Plots")
    assert svc.inspector(ctx).tabWidget("detail") is labels["a"]


def test_coming_back_to_the_page_still_served_tells_the_detail_button(desk):
    """The Review pane shown again after Analyze: no page change, and its tab group is brought up to date all the same."""
    ctx, _win, _split, _rail, _page, labels, _leaf = desk
    svc.show_detail(ctx, labels["a"], "Cell")
    told = []
    svc.add_listener(told.append)
    try:
        svc.sync(ctx)
    finally:
        svc._listeners.remove(told.append)
    assert told == [ctx] and svc.inspector(ctx).tabWidget("detail") is labels["a"]


@pytest.mark.parametrize("size", [(939, 1335), (844, 390)], ids=["unfolded Duo", "sideways, pinned"])
def test_a_docked_column_that_stays_up_between_two_pages_of_one_band_holds_the_pick(qapp, app_sheet, desk, tmp_path, size):
    """The phone shell itself. Two Plotting pages share a band, so the shell does not open the column again between them."""
    from PySide6.QtCore import QRect, QSettings

    from tests._screens import FakeScreen
    from tests.test_phone_layout import _pump, _shell
    from widgets.control_band import ControlBand

    ctx, window, split, _rail, page, labels, leaf = desk
    host = QWidget()
    QVBoxLayout(host).addWidget(split)
    band = ControlBand(page)
    page.layout().insertWidget(0, band)
    band.add_scope("Channel", QLabel("GFP"))
    style = QLabel("style", page)
    finder = lambda _ctx, _name: {"appearance": style}   # noqa: E731
    svc.add_root_finder(finder)
    with FakeScreen(QRect(0, 0, *size)):
        shell = _shell(host, band_roots=lambda: [page], centre_split=split, inspector=lambda: svc.inspector(ctx),
                       fill_inspector=lambda: svc.fill(ctx))
        store = QSettings(str(tmp_path / "phone.ini"), QSettings.IniFormat)
        shell._settings = lambda: store
        shell.set_pinned(True)
        svc.set_phone_host(ctx, shell)
        shell.set_on(True, restyle=False)
        try:
            shell.refresh()
            _pump(qapp)
            assert shell.is_docked() and svc.is_open(ctx)
            leaf["name"] = "Scatter Plot"
            svc.sync(ctx)
            svc.show_detail(ctx, labels["a"], "Cell")
            insp = svc.inspector(ctx)
            for name, held in (("Bar Plots", None), ("Scatter Plot", labels["a"])):
                leaf["name"] = name                          # the header's back button: the page, then the shell's refresh
                svc.sync(ctx)
                shell.page_changed()
                _pump(qapp)
                assert svc.is_open(ctx) and insp.tabWidget("detail") is held, name
                assert insp.isTabEnabled("detail") is (held is not None) and insp.tabWidget("appearance") is style
                assert insp.currentTab() == "data", "a page change opened Detail"
        finally:
            shell.set_on(False)
            _pump(qapp)
            svc._root_finders.remove(finder)


def _two_tabs(qtbot):
    """An inspector whose Data page holds a button and a field, its Appearance page a field, shown and active."""
    window = QWidget()
    qtbot.addWidget(window)
    frame = QVBoxLayout(window)
    home = QWidget(window)                  # where the pages' widgets come from: the same window, so lending them keeps
    home.hide()                             # their places in its tab order
    outside = QLineEdit(window)
    insp = Inspector(window)
    frame.addWidget(insp)
    frame.addWidget(outside)
    insp.setTabs([("data", "Data"), ("appearance", "Appearance")])
    pages = {"data": QWidget(home), "appearance": QWidget(home), "settings": QWidget(home)}
    firsts = {}
    for name, widgets in (("data", [QPushButton("Settings ›"), QLineEdit()]), ("appearance", [QLineEdit()]),
                          ("settings", [QLineEdit(), QPushButton("Reset")])):
        column = QVBoxLayout(pages[name])
        for widget in widgets:
            column.addWidget(widget)
        firsts[name] = widgets
    insp.setTabWidget("data", pages["data"])
    insp.setTabWidget("appearance", pages["appearance"])
    window.resize(320, 500)
    window.show()
    window.activateWindow()
    qtbot.waitExposed(window)
    qtbot.waitUntil(window.isActiveWindow)
    QApplication.processEvents()
    insp.held_window = window                # the test holds the inspector, which holds its window
    return insp, pages, firsts


def _segment(insp, title):
    (seg,) = [b for b in insp.findChildren(QAbstractButton) if b.text() == title and b.isVisible()]
    return seg


def _tab_from_here(qtbot):
    qtbot.keyClick(QApplication.focusWidget(), Qt.Key_Tab)
    return QApplication.focusWidget()


def test_a_tab_pressed_while_a_field_has_the_focus_rings_nothing_and_tab_goes_to_the_first_control(qtbot):
    insp, pages, firsts = _two_tabs(qtbot)
    qtbot.mouseClick(_segment(insp, "Appearance"), Qt.LeftButton)
    (field,) = firsts["appearance"]
    qtbot.mouseClick(field, Qt.LeftButton)
    assert field.hasFocus()
    insp.showTab("appearance")                               # the page that is already on show
    assert field.hasFocus()
    qtbot.mouseClick(_segment(insp, "Data"), Qt.LeftButton)
    button = firsts["data"][0]
    assert QApplication.focusWidget() is not None and QApplication.focusWidget().isAncestorOf(pages["data"])
    assert not button.hasFocus()
    assert _tab_from_here(qtbot) is button


def test_a_button_that_opens_a_page_does_not_hand_the_focus_to_a_control_of_it(qtbot):
    insp, pages, firsts = _two_tabs(qtbot)
    button = firsts["data"][0]
    button.clicked.connect(lambda: insp.pushPage("settings", "Settings", pages["settings"], tab="data"))
    qtbot.mouseClick(button, Qt.LeftButton)
    field = firsts["settings"][0]
    assert field.isVisible() and QApplication.focusWidget().isAncestorOf(pages["settings"])
    assert _tab_from_here(qtbot) is field
    assert _tab_from_here(qtbot) is firsts["settings"][1], "the rest of the page follows in its own order"


def test_the_tab_button_keeps_the_focus_when_the_keyboard_switches_tabs(qtbot):
    insp, _pages, _firsts = _two_tabs(qtbot)
    seg = _segment(insp, "Appearance")
    seg.setFocus(Qt.TabFocusReason)
    qtbot.keyClick(seg, Qt.Key_Space)
    assert insp.currentTab() == "appearance" and seg.hasFocus()


def test_tab_from_a_scrolled_page_brings_its_first_shown_control_into_view(qtbot):
    insp, pages, firsts = _two_tabs(qtbot)
    column = pages["settings"].layout()
    hidden = QLineEdit(pages["settings"])
    column.insertWidget(0, hidden)
    QWidget.setTabOrder(hidden, firsts["settings"][0])       # first in the page's order, and not shown
    QWidget.setTabOrder(*firsts["settings"])
    hidden.hide()
    pages["settings"].setMinimumHeight(1500)
    column.addStretch(1)
    insp.pushPage("settings", "Settings", pages["settings"], tab="data")
    (slot,) = [a for a in insp.findChildren(QScrollArea) if a.isVisible() and a.isAncestorOf(pages["settings"])]
    qtbot.waitUntil(lambda: slot.verticalScrollBar().maximum() > 0)
    slot.verticalScrollBar().setValue(slot.verticalScrollBar().maximum())
    slot.setFocus(Qt.OtherFocusReason)
    field = firsts["settings"][0]
    assert field.visibleRegion().isEmpty()
    assert _tab_from_here(qtbot) is field and not field.visibleRegion().isEmpty()
    slot.setFocus(Qt.OtherFocusReason)
    qtbot.keyClick(slot, Qt.Key_Backtab, Qt.ShiftModifier)
    assert QApplication.focusWidget() is not field, "Shift+Tab goes back, not into the page"
