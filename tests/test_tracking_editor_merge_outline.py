"""Row U33: with Merge armed and several cells picked, the strip reads every picked cell as Swap does, and a merge waiting for
its confirmation says what the merged cell becomes.

Driven through the real editor on the J13 field (frame 02h00m: cells 3 and 4 are both daughters of cell 2 of 01h30m, and 3
and 4 each continue into the next frame), the way a person picks them.
"""

from __future__ import annotations

import pytest
from PySide6.QtCore import Qt

from review.features.tracking import strip_compute as sc
from tests.test_tracking_editor_strip import said
from tests.test_tracking_editor_overlays import _ready
from tests.test_tracking_editor_tools import Page, clean_memo, desk  # noqa: F401 — fixtures

pytest.importorskip("tifffile")


@pytest.fixture
def page(qtbot, tmp_path):
    page = Page(qtbot, tmp_path)
    _ready(page)
    page.tool("Merge")
    return page


def test_merge_words_name_the_surviving_cell_and_every_link_it_drops():
    reading = sc.Reading(previous=((2, 3), (2, 4)), next=((3, 3), (4, 4)), many=True)
    assert sc.merge_words(reading, [3, 4]) == (
        "Merging 3, 4 into 3, which starts with no parent and no daughter. Links dropped: 2 → 3, 2 → 4, 3 → 3, 4 → 4")
    assert sc.merge_words(sc.Reading(many=True), [7, 5]) == "Merging 7, 5 into 7, which starts with no parent and no daughter. No link is dropped"
    assert sc.merge_words(reading, [3]) == "" and sc.merge_words(reading, []) == ""


def test_a_relative_of_two_read_cells_is_one_outlined_cell_naming_both():
    reading = sc.Reading(previous=((2, 3), (2, 4)), next=(), many=True)
    assert reading.labels(sc.PREVIOUS) == (2,) and reading.owners(sc.PREVIOUS) == {2: (3, 4)}
    assert sc.relative_text(2, (3, 4)) == "2 (of 3, 4)" and sc.relative_text(2, 3) == "2 (of 3)"
    assert sc.caption(sc.PREVIOUS, "t1", (2,), {2: (3, 4)}) == "Previous · t1 · parent 2 (of 3, 4)"


def test_one_picked_cell_is_read_as_before_and_says_nothing_of_a_merge(page):
    page.cell(20, 12)
    assert page.editor.focus_labels() == [3]
    assert page.editor._current_caption.text() == "Editing · 02h00m"
    assert said(page.editor.pane(sc.PREVIOUS)) == "Previous · 01h30m · parent 2"
    assert said(page.editor.pane(sc.NEXT)) == "Next · 02h30m · daughter 3"


def test_every_picked_cell_is_outlined_and_each_neighbour_relative_names_its_owner(page):
    page.cell(20, 12)
    page.cell(30, 12)
    editor = page.editor
    assert page.tools.picked() == [3, 4] and editor.focus_labels() == [3, 4]
    ring = editor._focus_ring.boundingRect()
    for row in (20.5, 30.5):                                       # the ring surrounds both picked cells
        assert ring.contains(12.5, row)
    assert said(editor.pane(sc.PREVIOUS)) == "Previous · 01h30m · parent 2 (of 3, 4)"
    assert said(editor.pane(sc.NEXT)) == "Next · 02h30m · daughters 3 (of 3), 4 (of 4)"


def test_a_merge_waiting_says_what_the_merged_cell_becomes_and_the_words_go_with_the_pick(page):
    """The merge sentence is said once, in the notice over the middle frame; the middle caption stays one line (row U45)."""
    page.cell(20, 12)
    page.cell(30, 12)
    assert page.editor.message_text() == (
        "Merging 3, 4 into 3, which starts with no parent and no daughter. "
        "Links dropped: 2 → 3, 2 → 4, 3 → 3, 4 → 4. Press Confirm or Enter; Esc cancels.")
    assert page.editor._current_caption.text() == "Editing · 02h00m"
    page.cell(30, 12)                                              # a second click drops cell 4 again
    assert "Merging" not in page.editor.notice().shown_text() and page.editor.focus_labels() == [3]
    page.cell(30, 12)
    page.key(Qt.Key_Escape)
    assert page.tools.picked() == [] and "Merging" not in page.editor.notice().shown_text()


def test_the_first_picked_cell_is_the_survivor_whatever_the_click_order(page):
    page.cell(30, 12)
    page.cell(20, 12)
    assert page.editor.message_text().startswith("Merging 4, 3 into 4, which starts with")
    page.qtbot.mouseClick(page.tools.confirm_button(), Qt.LeftButton)
    (op,) = page.mask_ops()
    assert (op["labels"], op["into"]) == ([4, 3], 4)               # what the caption promised is what was written
