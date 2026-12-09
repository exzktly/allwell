"""Rows U27 to U29: the editor's header, tool row, message row and frame bar, driven through the real editor.

What is asserted is what a person sees and presses: the chips' words, the segmented control's effect on the outlines, the icon
buttons' keys in their tooltips, the armed tool drawn as a filled button, Confirm and Cancel beside the question, and the frame
bar's own controls. ``Page`` builds the dialog the way the app does.
"""

from __future__ import annotations

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QAbstractButton, QLabel, QWidget

from review.features.tracking import editor_header_compute as hc
from tests.test_tracking_editor_overlays import PALETTE, _ready
from tests.test_tracking_editor_tools import TP, Page, clean_memo, desk  # noqa: F401 — fixtures
from ui import theme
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
    assert hc.is_refusal("Not saved: x.") and not hc.is_refusal("Link: click a cell")
    assert hc.frame_chip(None) == "No frame" and hc.frame_chip("02h00m") == "02h00m"


# ── U27: the header ─────────────────────────────────────────────────────────────────────────────────────────


def test_the_header_names_the_field_and_the_frame_and_counts_the_saved_edits(page):
    header = page.editor.header()
    assert header.heading_text() == "A01 · field 001" and header.frame_text() == TP[0]
    assert (header.save_text(), header.save_tone()) == ("No edits yet", "neutral")
    page.goto(4)
    assert header.frame_text() == TP[4]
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
    page.tools._say("Not saved: the disk is full.")
    assert (header.save_text(), header.save_tone()) == ("Last edit not saved", "failure")
    page.tool("Cut")
    page.cell(20, 12)
    assert (header.save_text(), header.save_tone()) == ("1 edit saved", "done")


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


def test_the_color_mode_segments_color_the_outlines_and_follow_the_t_key(page):
    _ready(page)
    mode = page.editor.header().color_mode()
    assert [mode.segmentText(i) for i in range(mode.count())] == ["Link state", "Track"]
    mode.findChildren(QAbstractButton)[1].click()
    assert page.editor.colour_by_track() and page.editor.outline_ink_at(6, 14) == PALETTE[1]
    page.key(Qt.Key_T)
    assert not page.editor.colour_by_track() and mode.currentIndex() == 0
    assert page.editor.outline_ink_at(6, 14) == theme.Colors.track_linked.upper()


def test_the_inspector_toggle_folds_and_opens_the_inspector_and_keeps_the_choice(page):
    from review.features.tracking import editor_inspector_view as iv

    editor = page.editor
    editor.show()
    toggle = editor.header().inspector_toggle()
    inspector = editor.cell_inspector
    try:
        iv.set_inspector_open(True)
        inspector.set_open(True)
        assert toggle.isChecked() and inspector.is_open()
        page.qtbot.mouseClick(toggle, Qt.LeftButton)
        assert not toggle.isChecked() and not inspector.is_open() and iv.inspector_open() is False   # the inspector's own setting
        inspector.toggle_button().click()                          # the inspector's own button opens it, and the header follows
        assert inspector.is_open() and toggle.isChecked() and iv.inspector_open() is True
    finally:
        iv.set_inspector_open(True)


# ── U28: the tool row and the message row ───────────────────────────────────────────────────────────────────


def test_the_tools_sit_in_a_mask_group_and_a_links_group_in_the_order_of_the_toolbar(page):
    row = page.editor.tool_row
    order = [b.accessibleName() for b in row.findChildren(QAbstractButton) if b.accessibleName()]
    assert order == ["Draw", "Redraw", "Erase cell", "Merge", "Link", "Cut", "Remove from tracks", "Swap parents"]
    groups = [w.text() for w in row.findChildren(type(page.editor.header()._heading)) if w.text() in ("MASK", "LINKS")]
    assert groups == ["MASK", "LINKS"]


def test_an_armed_tool_is_a_filled_accent_button_and_an_unarmed_one_is_not(page, qapp):
    qapp.setStyleSheet(theme.qss())                                # the theme draws the armed fill; the bare test app has none
    page.editor.show()
    button = page.tools.button("Link")
    page.qtbot.mouseClick(button, Qt.LeftButton)
    image = button.grab().toImage()
    inside = image.pixelColor(image.width() // 2, 3)               # above the label, in the fill
    assert inside.name().upper() == theme.Colors.accent.upper()
    page.qtbot.mouseClick(button, Qt.LeftButton)
    assert button.grab().toImage().pixelColor(image.width() // 2, 3).name().upper() != theme.Colors.accent.upper()
    qapp.setStyleSheet("")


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


def test_the_frame_bar_is_one_row_of_step_buttons_readout_and_slider_and_its_jumps_stack_under_the_inspector(page):
    bar = page.editor.frame_bar()
    assert isinstance(bar.slider, StyledSlider) and isinstance(bar.auto_switch, ToggleSwitch)
    assert bar.back_button.text() == "" and bar.forward_button.text() == "" and not bar.back_button.isEnabled()
    assert bar.readout_text() == "frame 1 of 12" and bar.slider.maximum() == 11
    page.editor.show()
    # one row, left to right: the step buttons, the readout, the slider; the readout is the band's gutter, left of the axis
    row = [bar.back_button, bar.forward_button, bar.findChild(QLabel), bar.slider]
    lefts = [w.geometry().left() for w in row]
    assert lefts == sorted(lefts) and len({w.geometry().center().y() // 4 for w in row}) <= 2
    # the jumps and the switch (``jump_row``) are out of the bar, stacked under the inspector: the label, the buttons, the switch
    jumps = bar.jump_row
    assert jumps.parentWidget() is page.editor.body() and not bar.jumps_inline()
    group = jumps.findChild(OverflowRow)
    assert group.parentWidget() is jumps and bar.auto_switch.parentWidget() is jumps
    # stacked, the jumps are one to a line (row U66: all three show in 280 px), under the label and above the switch
    stack = jumps.findChild(QWidget, "TrackEditorJumpStack")
    assert stack.isVisibleTo(jumps) and not group.isVisibleTo(jumps)
    assert stack.geometry().top() >= jumps.findChild(QLabel).geometry().bottom()
    assert bar.auto_switch.geometry().top() >= stack.geometry().bottom()
    tops = [page.tools.nav.jump_button(k).mapTo(jumps, page.tools.nav.jump_button(k).rect().topLeft()).y()
            for k in ("no_parent", "no_daughter", "division")]
    assert tops == sorted(tops) and len(set(tops)) == 3
    assert [page.tools.nav.jump_button(k).text() for k in ("no_parent", "no_daughter", "division")] == [
        "No parent · 1", "No daughter · 3", "Division · 2"]
    bar.forward_button.click()
    page.qtbot.waitUntil(lambda: page.editor.shown_timepoint() == TP[1], timeout=10000)
    assert bar.slider.value() == 1 and bar.readout_text() == "frame 2 of 12" and bar.back_button.isEnabled()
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


def test_the_layout_segments_make_the_three_frames_one_size_follow_the_v_key_and_keep_the_choice(page):
    from review.features.tracking import editor_layout_view as lv

    editor = page.editor
    editor.resize(1368, 855)
    editor.show()
    page.qtbot.waitExposed(editor)
    mode = editor.header().layout_mode()
    try:
        assert [mode.segmentText(i) for i in range(mode.count())] == ["Middle large", "All equal"]
        previous, current, following = _pane_widths(editor)
        assert current > 2 * previous and previous == following          # the middle frame large
        mode.findChildren(QAbstractButton)[1].click()
        assert editor.equal_frames() and lv.equal_frames_chosen() is True
        previous, current, following = _pane_widths(editor)
        assert previous == current == following > 0                      # all three one size
        page.key(Qt.Key_V)
        assert not editor.equal_frames() and mode.currentIndex() == 0 and lv.equal_frames_chosen() is False
        assert _pane_widths(editor)[1] > 2 * _pane_widths(editor)[0]
    finally:
        lv.set_equal_frames_chosen(False)


def test_an_editor_opens_in_the_layout_it_was_last_left_in(qtbot, tmp_path):
    from review.features.tracking import editor_layout_view as lv

    lv.set_equal_frames_chosen(True)
    try:
        page = Page(qtbot, tmp_path)
        assert page.editor.equal_frames() and page.editor.header().layout_mode().currentIndex() == 1
    finally:
        lv.set_equal_frames_chosen(False)
