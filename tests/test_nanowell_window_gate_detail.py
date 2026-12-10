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
    text = page.widgets.get("_nw_gate_text").text()
    assert text.startswith("2 nanowells kept, from A01 (1), B01 (1).")
    # The drag's bounds follow the canvas's pixels (1.49 in one worker, 1.5 in another): the sentence reads the box's.
    assert f"Drawn on Cell count, {box.lo:.3g}–{box.hi:.3g}, over timepoints t_c, t_a, inside at every" in text
    members = page.widgets.get("_nw_gate_list")
    listed = {tuple(members.item(i).data(Qt.UserRole)) for i in range(members.count())}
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
    assert "Its box was not kept" in page.widgets.get("_nw_gate_text").text()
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
