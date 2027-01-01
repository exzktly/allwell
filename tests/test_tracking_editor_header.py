"""Rows U27 to U29: the editor's toolbar, message row and frame bar, driven through the real editor.

What is asserted is what a person sees and presses: the chips' words, the View menu's effect on the outlines and the strip,
the icon buttons' keys in their tooltips, Confirm and Cancel beside the question, and the frame bar's own controls. The one
row, the clusters, the armed look and the fold handles are ``tests/test_tracking_editor_toolbar.py``'s. ``Page`` builds the
dialog the way the app does.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QAbstractButton, QLabel

from review.features.tracking import controller as trc
from review.features.tracking import editor_header_compute as hc
from review.features.tracking import editor_tools_compute as tc
from review.features.tracking import strip_compute as sc
from review.features.tracking.editor_header_view import words_of
from tests.test_tracking_editor_links import pick_child
from tests.test_tracking_editor_overlays import PALETTE, _ready
from tests.test_tracking_editor_strip import pane_click
from tests.test_tracking_editor_tools import size_editor, TP, Page, clean_memo, desk  # noqa: F401 — fixtures
from ui import theme
from widgets.menu_marks import is_current
from widgets.overflow_row import OverflowRow
from widgets.styled_slider import StyledSlider
from widgets.toggle_switch import ToggleSwitch

pytest.importorskip("tifffile")


@pytest.fixture
def page(qtbot, tmp_path):
    return Page(qtbot, tmp_path)


# ── the words, with no window ───────────────────────────────────────────────────────────────────────────────


def test_the_save_chip_counts_edits_and_names_a_refusal():
    assert hc.save_state(0, False) == ("No edits yet", "neutral")
    assert hc.save_state(1, False) == ("1 edit saved", "done")
    assert hc.save_state(3, False) == ("3 edits saved", "done")
    assert hc.save_state(3, True) == ("Last edit not saved", "failure")
    assert hc.frame_chip(None) == "No frame" and hc.frame_chip("02h00m") == "02h00m"
    assert hc.frame_chip("02h00m", 4, 12) == "02h00m · 5 / 12" and hc.frame_words(None, 0, 3) == "1 / 3"


# ── U27: the header ─────────────────────────────────────────────────────────────────────────────────────────


def test_the_header_names_the_field_and_the_frame_and_counts_the_saved_edits(page):
    header = page.editor.header()
    assert header.heading_text() == "A01 · field 001" and header.frame_text() == f"{TP[0]} · 1 / 12"
    assert (header.save_text(), header.save_tone()) == ("No edits yet", "neutral")
    page.goto(4)
    assert header.frame_text() == f"{TP[4]} · 5 / 12"
    page.tool("Cut")
    page.cell(20, 12)                                              # cut cell 3 from its parent: one edit saved
    assert len(page.track_ops()) == 1
    assert (header.save_text(), header.save_tone()) == ("1 edit saved", "done")
    page.qtbot.mouseClick(header.undo_button, Qt.LeftButton)
    assert header.save_text() == "No edits yet" and page.track_ops() == []


def test_a_refused_edit_turns_the_save_chip_to_failure_until_an_edit_is_saved(page):
    header = page.editor.header()
    page.goto(4)
    page.tool("Erase cell")
    page.cell(2, 2)                                                # no cell there: not a write at all
    assert header.save_text() == "No edits yet"
    page.tool("Link")
    page.cell(20, 12)                                              # cell 3 at 02h00m: the child
    page.tools._link_commit(("001", TP[3], 2), ("001", TP[4], 3), ("001", TP[3], 2))   # its link is already there
    assert _said(page) == ("Not saved: The link is already there.", _ink("warn"))
    assert (header.save_text(), header.save_tone()) == ("Last edit not saved", "failure")
    page.tool("Cut")
    page.cell(20, 12)
    assert (header.save_text(), header.save_tone()) == ("1 edit saved", "done")


def _said(page) -> tuple[str, str]:
    """The words and dot color of the toast on show."""
    toast = page.editor.toast()
    return toast.findChild(QLabel, "ToastLabel").text(), toast._dot.color().name()


def _ink(token: str) -> str:
    return QColor(getattr(theme.Colors, token)).name()


def _a_third_daughter(page):
    pick_child(page, 4, 12, 40)                                    # cell 7 at index 4: the child
    pane_click(page, sc.PREVIOUS, 24, 12)                          # cell 2 already has two daughters


def _a_shape_with_no_pixel(page):
    page.tool("Draw")
    for x, y in ((30, 30), (32, 30), (34, 30)):
        page.cell(x, y)
    page.key(Qt.Key_Return)


def _a_write_that_fails(page):
    page.tool("Cut")
    page.cell(20, 12)


def _a_dataset_that_moved(page):
    page.tools._data_dir = Path("somewhere else")
    page.tool("Cut")
    page.cell(20, 12)


@pytest.mark.parametrize("act, words, token", [
    (_a_third_daughter, f"Not saved: Cell 2 at {TP[3]} already has two daughters, 3 and 4; linking cell 7 at {TP[4]} "
                        "would make a third, and a cell divides into two at most.", "warn"),
    (_a_shape_with_no_pixel, "Not saved: The shape covers no pixel of this frame.", "warn"),
    (_a_write_that_fails, "Not saved: the disk is full.", "danger"),
    (_a_dataset_that_moved, "Not saved: the dataset changed since this field was opened. Open the field again.", "warn"),
])
def test_every_way_an_edit_is_not_written_marks_the_save_chip(page, monkeypatch, act, words, token):
    def refuse(*_a, **_k):
        raise OSError("the disk is full")

    monkeypatch.setattr(trc, "apply_track_ops", refuse)            # only the write-failure case reaches it
    page.goto(4)
    act(page)
    header = page.editor.header()
    assert _said(page) == (words, _ink(token))
    assert (header.save_text(), header.save_tone()) == ("Last edit not saved", "failure")
    assert page.track_ops() == [] and page.mask_ops() == []


def test_a_redo_saved_after_a_refused_edit_clears_the_failure_from_the_save_chip(page):
    header = page.editor.header()
    page.goto(4)
    page.tool("Cut")
    page.cell(20, 12)
    page.qtbot.mouseClick(header.undo_button, Qt.LeftButton)
    page.tool("Link")
    page.cell(20, 12)
    page.tools._link_commit(("001", TP[3], 2), ("001", TP[4], 3), ("001", TP[3], 2))   # its link is already there
    assert header.save_tone() == "failure"
    page.qtbot.mouseClick(header.redo_button, Qt.LeftButton)
    assert (header.save_text(), header.save_tone()) == ("1 edit saved", "done") and len(page.track_ops()) == 1


def test_a_refused_redo_is_said_and_leaves_the_save_chip_as_it_was(page, monkeypatch):
    header = page.editor.header()
    page.goto(4)
    page.tool("Cut")
    page.cell(20, 12)
    page.qtbot.mouseClick(header.undo_button, Qt.LeftButton)
    monkeypatch.setattr(tc, "refusal_text", lambda *_a: "Not saved: The link is already there.")
    page.qtbot.mouseClick(header.redo_button, Qt.LeftButton)
    assert _said(page) == ("Not redone: The link is already there.", _ink("warn"))
    assert (header.save_text(), header.save_tone()) == ("No edits yet", "neutral") and page.track_ops() == []


def test_a_refused_redo_leaves_the_chip_of_an_edit_refused_before_it(page, monkeypatch):
    header = page.editor.header()
    page.goto(4)
    page.tool("Cut")
    page.cell(20, 12)
    page.qtbot.mouseClick(header.undo_button, Qt.LeftButton)
    page.tool("Link")
    page.cell(20, 12)
    page.tools._link_commit(("001", TP[3], 2), ("001", TP[4], 3), ("001", TP[3], 2))   # its link is already there
    assert header.save_tone() == "failure"
    monkeypatch.setattr(tc, "refusal_text", lambda *_a: "Not saved: The link is already there.")
    page.qtbot.mouseClick(header.redo_button, Qt.LeftButton)
    assert _said(page) == ("Not redone: The link is already there.", _ink("warn"))
    page.tools.refresh_availability()                              # draws the chip again from what the editor holds
    assert (header.save_text(), header.save_tone()) == ("Last edit not saved", "failure")
    assert page.track_ops() == []


def test_a_saved_edit_whose_words_begin_like_a_refusal_is_saved(page, monkeypatch):
    words = "Not saved is only words here"
    monkeypatch.setattr(tc, "link_words", lambda *a: words)
    page.goto(4)
    page.tool("Cut")
    page.cell(20, 12)                                              # cell 3 loses its parent, so it can be linked again
    page.settle(4)
    page.tool("Link")
    page.cell(20, 12)
    pane_click(page, sc.PREVIOUS, 24, 12)
    header = page.editor.header()
    assert _said(page)[0].startswith(words) and _said(page)[1] == _ink("success")
    assert (header.save_text(), header.save_tone()) == ("2 edits saved", "done")


def test_undo_and_redo_are_icon_buttons_with_their_keys_in_the_tooltip_and_enabled_as_the_history_allows(page):
    header = page.editor.header()
    for button, key in ((header.undo_button, "Ctrl+Z"), (header.redo_button, "Ctrl+Y")):
        assert button.text() == "" and not button.icon().isNull() and key in button.toolTip()
    assert not header.undo_button.isEnabled() and not header.redo_button.isEnabled()
    page.goto(4)
    page.tool("Cut")
    page.cell(20, 12)
    assert header.undo_button.isEnabled() and not header.redo_button.isEnabled()
    page.key(Qt.Key_Z, Qt.ControlModifier)                         # the key does what the button does
    assert not header.undo_button.isEnabled() and header.redo_button.isEnabled() and page.track_ops() == []
    page.qtbot.mouseClick(header.redo_button, Qt.LeftButton)
    assert len(page.track_ops()) == 1


def test_the_view_menu_s_color_entries_color_the_outlines_and_follow_the_t_key(page):
    _ready(page)
    actions = page.editor.header().color_actions()
    assert [words_of(a) for a in actions] == ["Link state", "Track"]
    actions[1].trigger()
    assert page.editor.colour_by_track() and page.editor.outline_ink_at(6, 14) == PALETTE[1]
    page.key(Qt.Key_T)
    assert not page.editor.colour_by_track() and is_current(actions[0])
    assert page.editor.outline_ink_at(6, 14) == theme.Colors.track_linked.upper()


def test_the_inspector_s_handle_follows_the_inspector_when_it_is_folded_in_code(page):
    from review.features.tracking import editor_inspector_view as iv
    from review.features.tracking.editor_toolbar_view import INSPECTOR_HANDLE_NAME, FoldHandle

    editor = page.editor
    editor.show()
    handle = editor.findChild(FoldHandle, INSPECTOR_HANDLE_NAME)
    inspector = editor.cell_inspector
    try:
        inspector.set_open(True)
        assert handle.is_open()
        inspector.set_open(False)                                  # folded by anything else, the handle follows
        assert not handle.is_open() and iv.inspector_open() is False
        inspector.set_open(True)
        assert handle.is_open() and iv.inspector_open() is True
    finally:
        iv.set_inspector_open(True)


# ── U28: the tool row and the message row ───────────────────────────────────────────────────────────────────


def test_the_tools_sit_in_a_mask_group_and_a_links_group_in_the_order_of_the_toolbar(page):
    row = page.editor.tool_row
    assert row.parentWidget() is page.editor.header()             # the tools are in the toolbar's one row
    order = [b.accessibleName() for b in row.findChildren(QAbstractButton) if b.accessibleName()]
    assert order == ["Draw", "Redraw", "Erase cell", "Merge", "Link", "Cut", "Remove from tracks", "Swap parents"]
    groups = [w.text() for w in row.findChildren(type(page.editor.header()._heading)) if w.text() in ("MASK", "LINKS")]
    assert groups == ["MASK", "LINKS"]


def test_confirm_is_the_notice_s_one_button_beside_the_question_it_answers_and_esc_cancels(page):
    """Row U45: the question a Merge waits on is the notice over the middle frame, and its one button is *Confirm*; there is no
    Cancel button, the words say Esc cancels, and Esc does."""
    page.goto(4)
    page.tool("Merge")
    page.cell(20, 12)
    page.cell(30, 12)
    notice = page.editor.notice()
    confirm = page.tools.confirm_button()
    assert confirm is notice.action_button() and confirm.isVisibleTo(page.editor) and confirm.text() == "Confirm"
    assert notice.shown_text().endswith("Press Confirm or Enter; Esc cancels.")
    assert notice.property("severity") == "attention"
    assert not hasattr(page.tools, "cancel_button")
    page.key(Qt.Key_Escape)
    assert page.mask_ops() == [] and not confirm.isVisibleTo(page.editor)
    assert page.editor.isVisible()


# ── U29: the frame bar ──────────────────────────────────────────────────────────────────────────────────────


def test_the_frame_bar_is_one_row_of_step_buttons_readout_and_slider_and_its_jumps_are_in_the_inspector_s_footer(page):
    bar = page.editor.frame_bar()
    assert isinstance(bar.slider, StyledSlider) and isinstance(bar.auto_switch, ToggleSwitch)
    assert bar.back_button.text() == "" and bar.forward_button.text() == "" and not bar.back_button.isEnabled()
    assert bar.readout_text() == f"{TP[0]} · 1 / 12" and bar.slider.maximum() == 11
    page.editor.show()
    # one row, left to right: the step buttons, the readout, the slider; the readout is the band's gutter, left of the axis
    row = [bar.back_button, bar.forward_button, bar.findChild(QLabel), bar.slider]
    lefts = [w.geometry().left() for w in row]
    assert lefts == sorted(lefts) and len({w.geometry().center().y() // 4 for w in row}) <= 2
    # the switch and the jumps (``jump_row``) are one OverflowRow line in the open inspector's footer (rows U68, U70)
    jumps = bar.jump_row
    assert isinstance(jumps, OverflowRow) and not bar.jumps_inline()
    assert jumps.parentWidget() is page.editor.cell_inspector.footer()
    assert jumps.items()[0] is bar.auto_switch and jumps.findChild(QLabel) is None
    assert jumps.items()[1:] == [page.tools.nav.jump_button(k) for k in ("no_parent", "no_daughter", "division")]
    assert [page.tools.nav.jump_button(k).text() for k in ("no_parent", "no_daughter", "division")] == [
        "Orphans · 1", "Ends · 3", "Splits · 2"]
    bar.forward_button.click()
    page.qtbot.waitUntil(lambda: page.editor.shown_timepoint() == TP[1], timeout=10000)
    assert bar.slider.value() == 1 and bar.readout_text() == f"{TP[1]} · 2 / 12" and bar.back_button.isEnabled()
    bar.slider.setValue(5)
    page.qtbot.waitUntil(lambda: page.editor.shown_timepoint() == TP[5], timeout=10000)
    assert page.editor.position() == 5


def test_the_auto_advance_switch_is_the_navigators_and_is_off_when_the_window_opens(page):
    bar = page.editor.frame_bar()
    assert page.tools.nav.auto_advance_button() is bar.auto_switch and not page.tools.nav.auto_advance
    bar.auto_switch.setChecked(True)
    assert page.tools.nav.auto_advance


# ── the strip's layout: the middle frame large, or all three one size ─────────────────────────────────────────


def _pane_widths(editor) -> list[int]:
    return [part.width() for part in editor.strip()._parts]


def test_the_view_menu_s_layout_entries_make_the_three_frames_one_size_follow_the_v_key_and_keep_the_choice(page):
    from review.features.tracking import editor_layout_view as lv

    editor = page.editor
    size_editor(editor, 1368, 855)
    editor.show()
    page.qtbot.waitExposed(editor)
    actions = editor.header().layout_actions()
    try:
        assert [words_of(a) for a in actions] == ["Middle large", "All equal"]
        previous, current, following = _pane_widths(editor)
        assert current > 2 * previous and previous == following          # the middle frame large
        actions[1].trigger()
        assert editor.equal_frames() and lv.equal_frames_chosen() is True
        previous, current, following = _pane_widths(editor)
        assert previous == current == following > 0                      # all three one size
        page.key(Qt.Key_V)
        assert not editor.equal_frames() and is_current(actions[0]) and lv.equal_frames_chosen() is False
        assert _pane_widths(editor)[1] > 2 * _pane_widths(editor)[0]
    finally:
        lv.set_equal_frames_chosen(False)


def test_an_editor_opens_in_the_layout_it_was_last_left_in(qtbot, tmp_path):
    from review.features.tracking import editor_layout_view as lv

    lv.set_equal_frames_chosen(True)
    try:
        page = Page(qtbot, tmp_path)
        assert page.editor.equal_frames() and is_current(page.editor.header().layout_actions()[1])
    finally:
        lv.set_equal_frames_chosen(False)
