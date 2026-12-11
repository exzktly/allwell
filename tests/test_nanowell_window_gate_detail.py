"""A Distribution window held in the Subset has a page of its own on the inspector's Detail tab, with the undo.

Reported from a phone: once a box was turned into a subset with *Use as subset* there was no visible way to undo it,
and nothing showed on the Detail tab for it. The box and its Window chip went, and the Subset chip that replaced them
is the first thing a narrow status line moves into its ⋯ menu — on a phone, always. Driven through the real page in
the minimal shell (``tests/test_nanowell_page.py``), with the drag, the buttons and the list pressed as a person
presses them (``gate_view``, ``gate_compute``, ``_window_controller.remove_window_gate``).
"""

from __future__ import annotations

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import Qt  # noqa: E402

from review.core import inspector_service as svc  # noqa: E402
from review.features.nanowell import _window_controller as wnc  # noqa: E402
from tests.test_nanowell_window_page import (  # noqa: E402,F401
    _drawn, _drawn_sites, _subset_windows, page)

MEMBERS = {("A01", 1, 0), ("B01", 0, 0)}


def _use_as_subset(page, qtbot):
    st = _drawn(page, qtbot)
    drawn = next(iter(st.windows.values()))
    qtbot.mouseClick(page.widgets.get("_nw_window_subset_btn"), Qt.LeftButton)
    return st, drawn


def test_use_as_subset_opens_the_window_s_page_on_the_detail_tab(page, qtbot):
    st, box = _use_as_subset(page, qtbot)
    gate = page.widgets.get("_nw_gate_page")
    insp = svc.inspector(page)
    assert svc.is_open(page) and insp.currentTab() == "detail" and insp.tabWidget("detail") is gate
    assert page.widgets.get("_nw_gate_heading").text() == "Window 1 · in the Subset"
    assert page.widgets.get("_nw_gate_heading").property("textRole") == "sectionHeading"
    assert page.widgets.get("_nw_gate_kept").text() == "2 nanowells kept: 1 in A01, 1 in B01"
    assert page.widgets.get("_nw_gate_remove_btn").text() == "Remove from subset"
    assert page.widgets.get("_nw_gate_after").text() == "Its box is drawn on the plot again."
    # Timepoints as the axis names them, not their keys (t_c, t_a); the bounds are the drawn box's, which follow
    # the canvas's pixels (1.49 in one worker, 1.5 in another).
    assert page.widgets.get("_nw_gate_text").text() == (
        f"Drawn on Cell count, {box.lo:.3g}–{box.hi:.3g}, at 0 h and 5 h; inside at every one.")
    members = page.widgets.get("_nw_gate_list")
    listed = {tuple(members.item(i).data(Qt.UserRole)) for i in range(members.count())}
    # Each row is named as the site detail names it, with the values the figure plots for it at 0 h and 5 h.
    rows = {members.item(i).text() for i in range(members.count())}
    assert rows == {"A01 · nanowell 1,0 · 2 → 4", "B01 · nanowell 0,0 · 3 → 3"}
    assert listed == MEMBERS and page.widgets.get("_nw_gate_remove_btn").isVisibleTo(gate)


def test_remove_from_subset_takes_it_out_and_draws_the_box_again_as_it_was(page, qtbot):
    st, drawn_box = _use_as_subset(page, qtbot)
    assert st.windows == {} and _drawn_sites(st) == MEMBERS
    qtbot.mouseClick(page.widgets.get("_nw_gate_remove_btn"), Qt.LeftButton)
    assert _subset_windows(st) == [] and len(_drawn_sites(st)) > 2      # the others are back
    assert list(st.windows.values()) == [drawn_box]                        # the very box, not one like it
    assert set(wnc.current(st)[1].sites()) == MEMBERS
    assert st.gate_windows == {}
    # The box being back, its Window chip is too, and the Detail tab no longer holds the gate's page.
    assert "window" in __import__("review.features.nanowell.status_view", fromlist=["x"]).chip_texts(page)
    assert svc.inspector(page).tabWidget("detail") is not page.widgets.get("_nw_gate_page")


def test_tapping_a_member_shows_its_detail_and_clear_selection_comes_back(page, qtbot):
    st, _box = _use_as_subset(page, qtbot)
    members = page.widgets.get("_nw_gate_list")
    item = next(members.item(i) for i in range(members.count())
                if tuple(members.item(i).data(Qt.UserRole)) == ("B01", 0, 0))
    members.itemClicked.emit(item)
    insp = svc.inspector(page)
    assert st.selected_sites == [["B01", 0, 0]] and insp.tabWidget("detail") is page.widgets.get("_nw_detail_pane")
    page.widgets.get("_nw_detail_clear_btn").click()
    assert st.selected_sites == [] and insp.tabWidget("detail") is page.widgets.get("_nw_gate_page")


def test_a_subset_with_no_window_leaves_the_detail_tab_empty(page, qtbot):
    from review.features.nanowell import controller as nwc
    from review.features.nanowell import subset_compute as ss

    st = _drawn(page, qtbot)
    assert nwc.set_subset(page, ss.Subset((ss.Condition("n0", "ge", 1),), "all"))
    assert svc.inspector(page).tabWidget("detail") is None


def test_the_box_kept_for_the_undo_survives_a_save_and_restore(page, qtbot):
    from review.features.nanowell.state import NanowellState

    st, drawn_box = _use_as_subset(page, qtbot)
    again = NanowellState()
    again.apply_config(st.to_config())
    assert again.gate_windows == {"Window 1": drawn_box}


def test_without_its_box_the_condition_is_still_removed_and_the_page_says_none_is_drawn(page, qtbot):
    st, _box = _use_as_subset(page, qtbot)
    st.gate_windows = {}                                      # a page saved before the box was kept
    page.widgets.get("_nw_gate_refresh")()
    assert page.widgets.get("_nw_gate_after").text() == "Its box was not kept, so none is drawn again."
    assert page.widgets.get("_nw_gate_text").isHidden()
    qtbot.mouseClick(page.widgets.get("_nw_gate_remove_btn"), Qt.LeftButton)
    assert _subset_windows(st) == [] and st.windows == {}


def test_on_a_phone_the_undo_is_in_the_sheet_after_use_as_subset(page, qtbot, monkeypatch):
    """Where the report came from: on a phone the inspector is the Controls sheet, and the status line's chips are in
    its strip's ⋯. Use as subset leaves the window's page, with Remove from subset, on screen in the sheet."""
    from core import phone_layout
    from tests.test_nanowell_subset_fits_a_phone import _Sheet

    sheet = _Sheet(qtbot, page, (432, 818))
    svc.set_phone_host(page, sheet)
    monkeypatch.setattr(phone_layout, "is_on", lambda: True)
    st, _box = _use_as_subset(page, qtbot)
    remove = page.widgets.get("_nw_gate_remove_btn")
    assert sheet.inspector_is_open() and sheet.holder.isAncestorOf(remove) and remove.isVisibleTo(sheet.holder)
    remove.click()
    assert _subset_windows(st) == []


def test_the_page_reads_in_order_the_undo_near_the_top_and_the_list_as_tall_as_its_rows(page, qtbot, monkeypatch):
    """The design review's D3 and D8, at a phone's sheet: heading, what was kept, the button and the line under it,
    then how it was drawn, then the list — the button in the sheet's top third, and the list no taller than its rows
    (it had stood as a box three times the height of its two members)."""
    from core import phone_layout
    from tests.test_nanowell_subset_fits_a_phone import _Sheet

    sheet = _Sheet(qtbot, page, (432, 818))
    svc.set_phone_host(page, sheet)
    monkeypatch.setattr(phone_layout, "is_on", lambda: True)
    _use_as_subset(page, qtbot)
    qtbot.wait(50)
    w = page.widgets.get
    order = [w(n) for n in ("_nw_gate_heading", "_nw_gate_kept", "_nw_gate_remove_btn", "_nw_gate_after",
                            "_nw_gate_text", "_nw_gate_list")]
    tops = [x.mapTo(sheet.holder, x.rect().topLeft()).y() for x in order]
    assert tops == sorted(tops), f"the page is not read top down: {tops}"
    remove = w("_nw_gate_remove_btn")
    assert remove.mapTo(sheet.holder, remove.rect().bottomLeft()).y() < sheet.holder.height() / 3
    members = w("_nw_gate_list")
    rows = sum(members.visualItemRect(members.item(i)).height() for i in range(members.count()))
    assert members.height() <= rows + 2 * members.frameWidth() + 2, (members.height(), rows)


def test_on_a_phone_each_member_is_a_touch_row_under_the_theme(page, qtbot, monkeypatch):
    """The design review's D2: a member is tapped to open its detail, so on a phone each row is at least the touch
    row the theme floors every list row at (``ui.theme._touch_qss``). Measured under the theme at a phone's unit."""
    from PySide6.QtWidgets import QApplication

    from core import phone_layout
    from ui import theme
    from tests.test_nanowell_subset_fits_a_phone import _Sheet

    app = QApplication.instance()
    before = app.styleSheet()
    theme.set_touch_unit(1.0)
    try:
        app.setStyleSheet(theme.qss())
        sheet = _Sheet(qtbot, page, (432, 818))
        svc.set_phone_host(page, sheet)
        monkeypatch.setattr(phone_layout, "is_on", lambda: True)
        _use_as_subset(page, qtbot)
        qtbot.wait(50)
        members = page.widgets.get("_nw_gate_list")
        heights = [members.visualItemRect(members.item(i)).height() for i in range(members.count())]
        assert heights and min(heights) >= phone_layout.TOUCH_ROW_PT, heights
    finally:
        theme.set_touch_unit(None)
        app.setStyleSheet(before)


def _toasts(page, monkeypatch):
    """Toasts raised through ``ctx.notify.toast`` as the app raises them (``ReviewApp._toast`` -> ``Toast``): the
    minimal shell's window has no ``_toast`` of its own."""
    from widgets.toast import Toast

    raised = []
    monkeypatch.setattr(page.window, "_toast", lambda msg, **kw: raised.append(Toast.show_message(page.window, msg, **kw)),
                        raising=False)
    return raised


def test_use_as_subset_offers_undo_in_a_toast_that_draws_the_box_again(page, qtbot, monkeypatch):
    """Design review D5: the undo is offered where the action happened, not only on the Detail page. Wrong
    implementations: a toast with no action, or an Undo that clears the whole Subset."""
    from review.features.nanowell import controller as nwc
    from review.features.nanowell import subset_compute as ss

    raised = _toasts(page, monkeypatch)
    st, drawn_box = _use_as_subset(page, qtbot)
    # Another condition in the Subset alongside the window: Undo must leave it.
    nwc.set_subset(page, ss.Subset((ss.Condition("n0", "ge", 1),) + st.subset.conditions, "all"))
    assert [t._label.text() for t in raised] == ["“Window 1” is now the Subset"]
    undo = raised[0].action_button
    assert undo is not None and undo.text() == "Undo" and raised[0]._msec == wnc.UNDO_TOAST_MSEC
    qtbot.mouseClick(undo, Qt.LeftButton)
    assert _subset_windows(st) == [] and list(st.windows.values()) == [drawn_box]
    assert [c.field for c in st.subset.conditions] == ["n0"]
    assert not undo.isEnabled()                                            # pressed once, it is spent


def test_undo_after_the_window_left_the_subset_takes_nothing_else_out(page, qtbot, monkeypatch):
    """The toast outlives the state it was raised for: the window removed from its page, then Undo pressed in the
    seconds left. It must not take out whatever the Subset holds now."""
    from review.features.nanowell import controller as nwc
    from review.features.nanowell import subset_compute as ss

    raised = _toasts(page, monkeypatch)
    said = []
    st, _box = _use_as_subset(page, qtbot)
    qtbot.mouseClick(page.widgets.get("_nw_gate_remove_btn"), Qt.LeftButton)
    nwc.set_subset(page, ss.Subset((ss.Condition("n0", "ge", 1),)))
    monkeypatch.setattr(page.notify, "set_status", said.append)
    qtbot.mouseClick(raised[0].action_button, Qt.LeftButton)
    assert [c.field for c in st.subset.conditions] == ["n0"]
    assert said == ["“Window 1” is no longer in the Subset, so there is nothing to undo."]


def test_undo_for_another_window_leaves_the_one_in_the_subset(page, qtbot, monkeypatch):
    """An Undo raised for one window must not take out a different window the Subset holds now (a window used
    after it, which replaces it): only the window it names is removed."""
    st, _box = _use_as_subset(page, qtbot)
    said = []
    monkeypatch.setattr(page.notify, "set_status", said.append)
    wnc.remove_window_gate(page, "Window 2")
    assert _subset_windows(st) != [] and st.gate_windows
    assert said == ["“Window 2” is no longer in the Subset, so there is nothing to undo."]


def test_a_selected_member_s_detail_keeps_the_undo_one_tap_away(page, qtbot):
    """Design review D9: selecting a nanowell puts its detail in place of the window's page, and the undo went with
    it. The detail of a nanowell the window keeps carries `In “Window 1”` and Remove from subset, which works there."""
    st, drawn_box = _use_as_subset(page, qtbot)
    members = page.widgets.get("_nw_gate_list")
    members.itemClicked.emit(members.item(0))
    row = page.widgets.get("_nw_gate_row")
    detail = page.widgets.get("_nw_detail_pane")
    assert svc.inspector(page).tabWidget("detail") is detail and detail.isAncestorOf(row) and row.isVisibleTo(detail)
    assert page.widgets.get("_nw_gate_row_label").text() == "In “Window 1”"
    qtbot.mouseClick(page.widgets.get("_nw_gate_row_btn"), Qt.LeftButton)
    assert _subset_windows(st) == [] and list(st.windows.values()) == [drawn_box]
    page.widgets.get("_nw_gate_row_refresh")()
    assert not row.isVisibleTo(detail)


def test_removing_the_window_in_the_subset_editor_draws_its_box_again(page, qtbot):
    """Design review D9: the Subset editor's × and Apply (or choosing All nanowells) took the window out of the Subset
    and left its box gone for good; it is drawn again, as Remove from subset draws it. The Subset's other conditions
    are the editor's to keep or drop."""
    from review.features.nanowell import controller as nwc
    from review.features.nanowell import subset_compute as ss

    st, drawn_box = _use_as_subset(page, qtbot)
    others = tuple(c for c in st.subset.conditions if not ss.is_window(c.field))
    nwc.set_subset(page, ss.Subset(others + (ss.Condition("n0", "ge", 1),), "all"))   # as the editor's Apply does
    assert _subset_windows(st) == [] and list(st.windows.values()) == [drawn_box] and st.gate_windows == {}
    assert "window" in __import__("review.features.nanowell.status_view", fromlist=["x"]).chip_texts(page)
