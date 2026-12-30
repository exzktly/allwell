"""Rows U45, U53, U54, U55, U56, U59, U62 and U63: the editor's keys wherever the focus is, its one notice, its captions, its gap
frames and its jump buttons, driven through the real editor on J13's tracked dataset (``tests/test_tracking_editor_tools.py``
has the script of the cells).

Every value asserted here is worked from that script by hand: the field holds two divisions (2 into 3 and 4 at index 4, 3 into
5 and 6 at index 8), so the *Splits* jump reads ``Splits · 2``; ``gap_fov="001"`` takes the label image of index 6
(``03h00m``) away from field 001, so that field has twelve frames of which the seventh is blank.
"""

from __future__ import annotations

import pytest
from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QFontMetrics
from PySide6.QtWidgets import QApplication, QWidget

from review.features.tracking import strip_compute as sc
from tests.test_tracking_editor_strip import said
from tests.test_tracking_editor_overlays import _ready
from tests.test_tracking_editor_tools import size_editor, TP, Page, clean_memo, desk  # noqa: F401
from widgets.kbd_hint import KbdHint

pytest.importorskip("tifffile")


def _geometry(page, widget: QWidget) -> tuple[int, int, int, int]:
    top = widget.mapTo(page.editor, widget.rect().topLeft())
    return top.x(), top.y(), widget.width(), widget.height()


def _override_pending(page) -> None:
    """At frame 5 (``02h30m``) with *Link* armed: pick cell 3, then click cell 4 of the previous frame, which would cut cell 3's
    link to its parent 3 (the editor asks before it does)."""
    page.goto(5)
    if page.tools.tool != "Link":
        page.tool("Link")
    page.cell(20, 12)
    view = page.editor.pane(sc.PREVIOUS).view()
    page.qtbot.mouseClick(view.viewport(), Qt.LeftButton, pos=view.mapFromScene(QPointF(12.5, 30.5)))
    assert page.tools.pending_link() is not None


# ── U53: Esc never closes the editor ───────────────────────────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("where", ["canvas", "window", "jump"])
def test_esc_disarms_the_tool_and_never_closes_the_window(qtbot, tmp_path, where):
    """With a tool armed, Esc disarms it; a second Esc does nothing. The window stays open, wherever the focus was."""
    page = Page(qtbot, tmp_path)
    _ready(page)
    target = {"canvas": page.canvas, "window": page.editor,
              "jump": page.tools.nav.jump_button("division")}[where]
    page.tool("Draw")
    assert page.tools.tool == "Draw"
    qtbot.keyClick(target, Qt.Key_Escape)
    assert page.editor.isVisible(), "the first Esc closed the editor"
    assert page.tools.tool is None
    qtbot.keyClick(target, Qt.Key_Escape)
    assert page.editor.isVisible(), "the second Esc closed the editor"


def test_esc_cancels_a_pending_link_and_keeps_the_window(qtbot, tmp_path):
    page = Page(qtbot, tmp_path)
    _ready(page)
    _override_pending(page)
    page.key(Qt.Key_Escape)
    assert page.tools.pending_link() is None
    assert page.editor.isVisible()
    assert page.track_ops() == []
    page.key(Qt.Key_Escape)
    page.key(Qt.Key_Escape)
    assert page.editor.isVisible()
    assert page.tools.tool is None


# ── U45 and U54: one notice, of a fixed height, over the middle frame; captions of one line ──────────────────────────────


def test_the_middle_frame_does_not_move_while_a_link_waits_and_after(qtbot, tmp_path):
    """The sequence that moved it: a two-line sentence and a long neighbour caption (a link waiting to be confirmed), then
    one-line ones. With *Link* armed throughout, the notice shows throughout (row U67), so the canvas is the same rectangle
    before, during and after."""
    page = Page(qtbot, tmp_path)
    _ready(page)
    page.goto(5)
    page.tool("Link")
    qtbot.wait(50)
    before = _geometry(page, page.canvas)
    _override_pending(page)
    qtbot.wait(50)
    assert _geometry(page, page.canvas) == before
    assert page.editor.message_text().endswith("Esc cancels.")
    caption = page.editor.pane(sc.PREVIOUS)._caption
    assert caption.height() <= caption.fontMetrics().lineSpacing() + caption.contentsMargins().top() \
        + caption.contentsMargins().bottom() + 2
    page.key(Qt.Key_Escape)
    qtbot.wait(50)
    assert _geometry(page, page.canvas) == before
    page.key(Qt.Key_Right)
    page.settle(6)
    qtbot.wait(50)
    assert _geometry(page, page.canvas) == before


def test_a_waiting_link_offers_one_confirm_which_writes_it(qtbot, tmp_path):
    page = Page(qtbot, tmp_path)
    _ready(page)
    confirm = page.tools.confirm_button()
    assert not confirm.isVisibleTo(page.editor)
    _override_pending(page)
    assert confirm.isVisibleTo(page.editor) and confirm.isEnabled()
    assert confirm.text() == "Confirm"
    qtbot.mouseClick(confirm, Qt.LeftButton)
    assert [op["op"] for op in page.track_ops()] == ["cut", "link"]       # the former link cut, the new one written
    assert not confirm.isVisibleTo(page.editor)


def test_notice_elides_to_its_line_limit(qapp):
    from widgets.notice import ELLIPSIS, elide_lines

    label = QWidget()
    font = QFontMetrics(label.font())
    words = " ".join(["word"] * 200)
    width = font.horizontalAdvance("word " * 10)
    lines = elide_lines(font, words, width, 2)
    assert lines.endswith(ELLIPSIS)
    assert lines.count("\n") <= 1
    assert elide_lines(font, "short", width, 2) == "short"


# ── U55: the keys wherever the focus is; tab order; step tooltips ────────────────────────────────────────────────────────


def test_arrow_and_display_keys_work_after_clicking_a_jump_button(qtbot, tmp_path):
    page = Page(qtbot, tmp_path)
    _ready(page, 2)
    button = page.tools.nav.jump_button("division")
    qtbot.mouseClick(button, Qt.LeftButton)
    page.qtbot.waitUntil(lambda: page.editor.mask() is not None, timeout=10000)
    here = page.editor.position()
    button.setFocus()
    qtbot.keyClick(button, Qt.Key_Right)
    assert page.editor.position() == here + 1, "→ on a focused button did not step the frame"
    page.settle(here + 1)
    qtbot.keyClick(button, Qt.Key_Left)
    page.settle(here)
    colour, equal = page.editor.colour_by_track(), page.editor.equal_frames()
    qtbot.keyClick(button, Qt.Key_T)
    assert page.editor.colour_by_track() is (not colour)
    qtbot.keyClick(button, Qt.Key_V)
    assert page.editor.equal_frames() is (not equal)
    qtbot.keyPress(button, Qt.Key_P)
    assert page.editor.peeking()
    qtbot.keyRelease(button, Qt.Key_P)
    assert not page.editor.peeking()


def test_arrow_keys_step_from_the_auto_advance_switch_and_copy_values(qtbot, tmp_path):
    page = Page(qtbot, tmp_path)
    _ready(page, 4)
    for widget, index in ((page.tools.nav.auto_advance_button(), 5), (page.editor.frame_bar().forward_button, 6)):
        qtbot.keyClick(widget, Qt.Key_Right)
        assert page.editor.position() == index, widget.objectName()
        page.settle(index)


def test_tab_walks_tools_then_canvas_then_inspector_then_the_frame_bar(qtbot, tmp_path):
    """Tab from *Draw*, as the editor chains its widgets once it has laid itself out: the tool row, the middle frame, the
    inspector (its *Copy values* included), then the frame bar's step buttons."""
    page = Page(qtbot, tmp_path)
    _ready(page, 5)
    page.tools.nav.go_to(TP[5], 3, "")
    qtbot.wait(100)
    editor = page.editor
    first = page.tools.button("Draw")

    def tabbable(widget) -> bool:
        return bool(widget.focusPolicy() & Qt.TabFocus) and widget.isVisibleTo(editor) and widget.isEnabled() \
            and editor.isAncestorOf(widget)

    chain, widget = [first], first.nextInFocusChain()
    while widget is not first and len(chain) < 500:
        if tabbable(widget):
            chain.append(widget)
        widget = widget.nextInFocusChain()
    swap = page.tools.button("Swap parents")
    copy = page.editor.cell_inspector.button("TrackEditorInspectorCopy")
    back = page.editor.frame_bar().back_button
    assert chain.index(swap) < chain.index(page.canvas) < chain.index(copy) < chain.index(back), \
        [w.objectName() or type(w).__name__ for w in chain]


def test_the_step_buttons_name_their_keys(qtbot, tmp_path):
    page = Page(qtbot, tmp_path)
    bar = page.editor.frame_bar()
    assert bar.back_button.toolTip() == "Previous frame. Key: ←."
    assert bar.forward_button.toolTip() == "Next frame. Key: →."


# ── U56: the jump buttons ───────────────────────────────────────────────────────────────────────────────────────────────


def test_jump_buttons_count_the_field_and_name_their_key(qtbot, tmp_path):
    """Each jump names its kind and the field's count; its key is at the end of its tooltip, never in a key box beside it
    (row U44: the editor builds no ``KbdHint``). In the inspector's 280 px footer (row U68) a jump is on the line or, when the
    line has no room for it, an entry of the row's ⋯ with the same words and tooltip; every jump is one or the other."""
    page = Page(qtbot, tmp_path)
    size_editor(page.editor, 1368, 855)
    _ready(page, 4)
    nav = page.tools.nav
    assert [nav.jump_button(k).text() for k in ("no_parent", "no_daughter", "division")] == [
        "Orphans · 1", "Ends · 3", "Splits · 2"]     # 9 is born late; 7, 8 and 9 end early; 2 and 3 divide
    division = nav.jump_button("division")
    assert division.toolTip().endswith("The count is of the whole field: 2 divisions. Key: 3.")
    assert page.editor.findChildren(KbdHint) == []
    row = page.editor.frame_bar().jump_row
    row.fit()
    row.menu.aboutToShow.emit()
    entries = {a.text(): a.toolTip() for a in row.menu.actions()}
    for kind in ("no_parent", "no_daughter", "division"):
        button = nav.jump_button(kind)
        if button.isVisibleTo(page.editor):
            right = button.mapTo(page.editor, button.rect().topRight()).x()
            assert right <= page.editor.width(), (kind, right)
            assert button.text() not in entries
        else:
            assert entries.get(button.text()) == button.toolTip(), (kind, entries)


# ── U59: a missing neighbour says so once ──────────────────────────────────────────────────────────────────────────────


def test_the_first_frame_s_missing_neighbour_says_so_once(qtbot, tmp_path):
    page = Page(qtbot, tmp_path)
    page.editor.show()
    page.goto(0)
    pane = page.editor.pane(sc.PREVIOUS)
    qtbot.waitUntil(lambda: pane.blank_text() is not None, timeout=10000)
    assert said(pane) == "Previous"
    assert pane.blank_text() == "No earlier frame"


# ── U62: a frame with no label image is a labelled blank in the sequence ───────────────────────────────────────────────


def test_stepping_across_a_gap_shows_the_gap_frame(qtbot, tmp_path):
    page = Page(qtbot, tmp_path, gap_fov="001")
    editor = page.editor
    editor.show()
    assert editor.timepoints() == [TP[i] for i in range(12)]
    page.goto(5)
    page.key(Qt.Key_Right)
    qtbot.waitUntil(lambda: editor.shown_timepoint() == "03h00m", timeout=10000)
    qtbot.waitUntil(lambda: editor.middle_blank_text() is not None, timeout=10000)
    assert editor.middle_blank_text() == "No segmentation at 03h00m"
    assert editor.position_text() == "03h00m · 7 / 12"                     # the readout's words (row U46): frame 7 of 12
    assert editor.mask() is None
    page.goto(7)
    previous = editor.pane(sc.PREVIOUS)
    qtbot.waitUntil(lambda: previous.blank_text() is not None, timeout=10000)
    assert previous.blank_text() == "No segmentation at 03h00m"
    band = editor.lineage_band()
    assert band.gaps() == (6,)
    point = QPointF(band.x_of(6) + 1, band.axis_y() - 1)
    assert band.gap_at(point) == 6
    assert band.tooltip_at(point) == "No segmentation at 03h00m"


# ── U63: the inspector's buttons and the pair grid ──────────────────────────────────────────────────────────────────────


def test_the_inspector_s_lineage_buttons_are_a_field_tall(qtbot, tmp_path, qapp):
    """Under the app's style sheet, where a quiet button's padding is what made the chips 19 px tall."""
    import ui.theme
    from widgets.stepper import control_row_height

    before = qapp.styleSheet()
    qapp.setStyleSheet(ui.theme.qss())
    page = Page(qtbot, tmp_path)
    size_editor(page.editor, 1368, 855)
    _ready(page, 5)
    page.tools.nav.go_to(TP[5], 3, "")
    qtbot.wait(50)
    inspector = page.editor.cell_inspector
    chips = [inspector.button(n) for n in inspector.button_names() if n.startswith("TrackEditorInspectorLink")]
    chips += [b for n in inspector.button_names() for b in [inspector.button(n)] if "@" in b.text()]
    assert chips
    try:
        for chip in chips:
            assert chip.height() >= control_row_height(), (chip.text(), chip.height())
    finally:
        qapp.setStyleSheet(before)


def test_a_merge_s_parents_read_on_one_line(qtbot, tmp_path):
    page = Page(qtbot, tmp_path)
    size_editor(page.editor, 1368, 855)
    _ready(page, 5)
    page.tool("Merge")
    page.cell(20, 12)
    page.cell(30, 12)
    qtbot.wait(50)
    inspector = page.editor.cell_inspector
    for label in (3, 4):
        value = inspector.value_label(f"Parent now:{label}")
        assert value.text() == f"{label} @ 02h00m"                  # past the division at index 4, each continues itself
        # however narrow the column's value is, the phrase asks for one line, never "2 @" over "01h30m"
        narrow = value.fontMetrics().horizontalAdvance(value.text()) // 2
        assert value.heightForWidth(narrow) < 2 * value.fontMetrics().lineSpacing(), value.heightForWidth(narrow)


def test_keys_go_on_to_a_text_field(qtbot, tmp_path):
    from PySide6.QtWidgets import QLineEdit

    page = Page(qtbot, tmp_path)
    _ready(page, 4)
    field = QLineEdit(page.editor)
    field.show()
    qtbot.keyClick(field, Qt.Key_T)
    assert field.text() == "t"
    assert QApplication.instance() is not None
