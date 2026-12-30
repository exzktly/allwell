"""Row U77: a click on a cell with no tool armed pins it, so the inspector and the strip go on reading it when the pointer moves.

J13's tracked dataset at index 4 (``02h00m``): nucleus 2 divided into 3 and 4 there, so cell 3 (rows 18-22, columns 10-14)
has parent 2 in the previous pane; cell 1 (rows 6-10, columns 14-18) continues itself; the corner at (60, 60) is empty.
The pin is the navigator's focus, the one a jump sets; Esc lets it go only after it has cancelled what waits and disarmed the
armed tool, and never closes the window.
"""

from __future__ import annotations

import pytest
from PySide6.QtCore import Qt

from review.features.tracking import strip_compute as sc
from review.features.tracking.editor_view import IDLE_HINT, PINNED_HINT
from tests.test_tracking_editor_overlays import _ready
from tests.test_tracking_editor_strip import hover
from tests.test_tracking_editor_tools import size_editor, Page, clean_memo  # noqa: F401 — fixtures

pytest.importorskip("tifffile")


@pytest.fixture
def page(qtbot, tmp_path):
    page = Page(qtbot, tmp_path)
    size_editor(page.editor, 1368, 855)
    _ready(page)
    return page


def _hover(page, row: int, col: int) -> None:
    hover(page, row, col)
    page.qtbot.wait(30)


def _read(page) -> tuple[int, str, tuple[int, ...]]:
    """What the window reads: the strip's focus, the inspector's title and the cells ringed in the previous pane."""
    editor = page.editor
    return editor.focus_label(), editor.cell_inspector._heading.text(), editor.pane(sc.PREVIOUS).shown_labels()


def test_a_click_with_no_tool_pins_the_cell_until_a_click_on_empty_space(page):
    editor = page.editor
    _hover(page, 20, 12)
    page.cell(20, 12)
    _hover(page, 8, 16)                                       # the pointer moves on to cell 1
    label, title, ringed = _read(page)
    assert editor.hover_label() == 1                          # the pointer is on cell 1 ...
    assert (label, ringed) == (3, (2,))                       # ... and the strip still reads cell 3 and its parent 2
    assert title.startswith("Cell 3") and "Hovering" not in title
    assert editor.notice_text() == PINNED_HINT.format(label=3)
    assert editor.tools().tool is None and page.mask_ops() == [] and page.track_ops() == []
    page.cell(60, 60)                                         # empty space lets it go; the hover reads again
    _hover(page, 8, 17)
    label, title, _ringed = _read(page)
    assert label == 1 and title.startswith("Hovering · Cell 1")
    assert editor.notice_text() == IDLE_HINT


def test_esc_cancels_and_disarms_first_then_lets_the_pinned_cell_go_and_never_closes_the_window(page):
    editor = page.editor
    page.cell(20, 12)
    page.tool("Cut")                                          # arming a tool keeps the pin
    assert editor.focus_label() == 3
    page.key(Qt.Key_Escape)                                   # first Esc: disarms
    assert editor.tools().tool is None and editor.focus_label() == 3
    page.key(Qt.Key_Escape)                                   # second Esc: lets the cell go
    page.qtbot.wait(30)
    assert editor.focus_label() == 0 and editor.notice_text() == IDLE_HINT
    page.key(Qt.Key_Escape)                                   # third Esc: nothing, and the window stays
    assert editor.isVisible()


def test_a_pinned_cell_is_let_go_when_another_frame_is_shown(page):
    page.cell(20, 12)
    assert page.editor.focus_label() == 3
    page.goto(5)
    assert page.editor.focus_label() == 0
