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
    ctx, _win, _split, _rail, _page, labels, _leaf = desk
    assert svc.show_detail(ctx, labels["c"], "Cell 14")
    elsewhere = QLabel("a page off screen")              # never shown: the page the user left
    assert not svc.show_detail(ctx, labels["a"], "Nanowell", anchor=elsewhere, reveal=False)
    assert svc.inspector(ctx).tabWidget("detail") is labels["c"]
    assert svc.show_detail(ctx, labels["a"], "Nanowell", anchor=labels["b"], reveal=False), \
        "a redraw of the page on screen is still shown"
    assert svc.inspector(ctx).tabWidget("detail") is labels["a"]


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
