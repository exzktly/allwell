"""Rows U21 and U22: what the strip's panes outline while a Link waits for its confirmation (U21) and while a Swap has two cells
picked (U22), driven by real mouse and key events on the real editor.

J13's tracked dataset (``tests/fixtures/tracked_dataset.py``) in field 001 through ``tests.test_tracking_editor_tools.Page``. A
cell's position is read from the effective mask of its frame (``page.effective(i)``), never typed in; what is expected is read
off the fixture's script: 1 lives the whole movie; 2 lives indices 0-3 and divides at 4 into 3 (4-7) and 4 (4-11); 3 divides at
8 into 5 and 6; 9 lives at index 3 alone. So at index 4 cell 3's parent is 2, at index 8 cell 5's parent is 3 and cell 4's is 4.
"""

from __future__ import annotations

import numpy as np
import pytest
from PySide6.QtCore import Qt

from review.features.tracking import editor_compute
from review.features.tracking import strip_compute as sc
from tests.test_tracking_editor_links import at_strip, pick_child
from tests.test_tracking_editor_strip import pane_click, pane_ring_colour, said, shown
from tests.test_tracking_editor_tools import TP, Page, clean_memo, desk, page  # noqa: F401 — fixtures
from ui import theme

pytest.importorskip("tifffile")

ACCENT, SUCCESS, WARN = (c.upper() for c in (theme.Colors.accent, theme.Colors.success, theme.Colors.warn))


def centre(page, index: int, label: int) -> tuple[int, int]:
    """The ``(row, col)`` of the middle of cell *label* in the effective mask of frame *index*."""
    rows, cols = np.nonzero(page.effective(index) == label)
    assert len(rows), f"cell {label} is not in frame {index}"
    return int(round(rows.mean())), int(round(cols.mean()))


def corner(page, index: int, label: int) -> tuple[int, int]:
    rows, cols = np.nonzero(page.effective(index) == label)
    return int(rows.min()), int(cols.min())


def edge_pixels(pane, label: int) -> list[tuple[int, int]]:
    mask = pane.mask()
    edge = editor_compute.boundary(np.where(mask == label, mask, 0))
    return [(int(r), int(c)) for r, c in zip(*np.nonzero(edge))]


def proposal_colours(pane, label: int) -> set:
    """The distinct ``proposal_outline_at`` answers along the outline of *label*."""
    return {pane.proposal_outline_at(r, c) for r, c in edge_pixels(pane, label)}


def click_cell(page, index: int, label: int) -> None:
    row, col = centre(page, index, label)
    page.cell(row, col)


def click_in_pane(page, side: str, index: int, label: int) -> None:
    row, col = centre(page, index, label)
    pane_click(page, side, row, col)


# ── U21: a Link waiting for its answer shows the link it proposes ───────────────────────────────────────────


def test_a_waiting_override_outlines_the_chosen_parent_as_target_and_the_parent_it_would_cut_dashed_with_both_named(page):
    at_strip(page, 4)
    page.tool("Link")
    click_cell(page, 4, 3)                                             # the child, whose parent is 2
    before = page.editor.pane(sc.PREVIOUS)
    assert shown(page, sc.PREVIOUS) == (2,) and said(before) == f"Previous · {TP[3]} · parent 2"
    click_in_pane(page, sc.PREVIOUS, 3, 1)                             # the new parent: cell 1
    assert page.tools.pending_link() is not None
    assert before.marks() == sc.PaneMarks((1,), (2,), "parent 2 → 1 (pending)")
    assert said(before) == f"Previous · {TP[3]} · parent 2 → 1 (pending)"
    assert shown(page, sc.PREVIOUS) == () and before.id_texts() == {1: "1", 2: "2"}      # 2 is no longer outlined as the parent
    r1, c1 = corner(page, 3, 1)
    assert before.proposal_outline_at(r1, c1) == (SUCCESS, 255) and proposal_colours(before, 1) == {(SUCCESS, 255)}
    assert proposal_colours(before, 2) == {(WARN, 255)}                # the cut cell's edge, in the warning ink (drawn dashed in screen pixels: test_tracking_editor_crisp.py)
    r2, c2 = corner(page, 3, 2)
    assert before.outline_at(r2, c2) != (ACCENT, 255)                  # not the accent of a relative
    assert before.veil_at(*centre(page, 3, 1)) == 0 and before.veil_at(*centre(page, 3, 2)) == 0     # neither is dimmed
    assert before.veil_at(*centre(page, 3, 8)) > 0                     # another cell still is
    after = page.editor.pane(sc.NEXT)
    assert shown(page, sc.NEXT) == (3,) and said(after) == f"Next · {TP[5]} · cell 3" and after.marks() == sc.PaneMarks()
    assert page.track_ops() == []


def test_confirming_clears_the_marks_and_the_pane_then_outlines_the_new_parent_as_a_relative(page):
    at_strip(page, 4)
    page.tool("Link")
    click_cell(page, 4, 3)
    click_in_pane(page, sc.PREVIOUS, 3, 1)
    click_in_pane(page, sc.PREVIOUS, 3, 1)                             # the same cell again confirms
    assert len(page.track_ops()) == 2
    before = page.editor.pane(sc.PREVIOUS)
    assert before.marks() == sc.PaneMarks() and before.proposal_outline_at(*corner(page, 3, 1)) is None
    page.settle(4)
    page.qtbot.waitUntil(lambda: shown(page, sc.PREVIOUS) == () and page.tools.link_child is None, timeout=10000)


def test_escape_clears_the_marks_and_a_click_on_another_cell_moves_them_to_what_that_click_proposes(page):
    at_strip(page, 4)
    page.tool("Link")
    click_cell(page, 4, 3)
    click_in_pane(page, sc.PREVIOUS, 3, 1)
    before = page.editor.pane(sc.PREVIOUS)
    assert before.marks().target == (1,)
    click_in_pane(page, sc.PREVIOUS, 3, 8)                             # not the cell that named it: answers no, then proposes 8
    assert before.marks() == sc.PaneMarks((8,), (2,), "parent 2 → 8 (pending)")
    assert before.proposal_outline_at(*corner(page, 3, 1)) is None and proposal_colours(before, 8) == {(SUCCESS, 255)}
    page.key(Qt.Key_Escape)
    assert before.marks() == sc.PaneMarks() and page.tools.pending_link() is None and page.track_ops() == []
    assert all(before.proposal_outline_at(r, c) is None for label in (1, 2, 8) for r, c in edge_pixels(before, label))


def test_a_key_that_answers_no_clears_the_marks_without_a_step_or_a_redraw_of_the_frame(page):
    at_strip(page, 4)
    page.tool("Link")
    click_cell(page, 4, 3)
    click_in_pane(page, sc.PREVIOUS, 3, 1)
    assert page.editor.pane(sc.PREVIOUS).marks().target == (1,)
    page.key(Qt.Key_O)                                                 # no tool and no view key: it only answers no
    assert page.tools.pending_link() is None and page.editor.message_text() == "Link not made: nothing was written."
    assert page.editor.pane(sc.PREVIOUS).marks() == sc.PaneMarks()
    assert shown(page, sc.PREVIOUS) == (2,) and said(page.editor.pane(sc.PREVIOUS)) == f"Previous · {TP[3]} · parent 2"


def test_after_escape_the_old_parent_is_outlined_as_a_relative_again_when_the_child_is_picked_again(page):
    at_strip(page, 4)
    page.tool("Link")
    click_cell(page, 4, 3)
    click_in_pane(page, sc.PREVIOUS, 3, 1)
    page.key(Qt.Key_Escape)
    click_cell(page, 4, 3)
    before = page.editor.pane(sc.PREVIOUS)
    assert shown(page, sc.PREVIOUS) == (2,) and said(before) == f"Previous · {TP[3]} · parent 2"
    assert before.marks() == sc.PaneMarks()


def test_a_waiting_override_named_in_the_next_pane_marks_the_daughter_and_says_which_parent_it_would_leave(page):
    at_strip(page, 4)
    page.tool("Link")
    click_cell(page, 4, 3)
    click_in_pane(page, sc.NEXT, 5, 4)                                 # cell 4 at index 5, whose parent is 4 at index 4
    after = page.editor.pane(sc.NEXT)
    assert page.tools.pending_link() is not None
    assert after.marks() == sc.PaneMarks((4,), (), "daughter 4 (pending: parent 4 → 3)")
    assert said(after) == f"Next · {TP[5]} · daughter 4 (pending: parent 4 → 3)"
    assert shown(page, sc.NEXT) == (3,) and after.id_texts() == {4: "4"}     # 3's own daughter stays a relative (ringed, no pill)
    assert pane_ring_colour(page, sc.NEXT, 3) == ACCENT
    assert proposal_colours(after, 4) == {(SUCCESS, 255)}
    assert page.editor.pane(sc.PREVIOUS).marks() == sc.PaneMarks()


def test_a_waiting_override_named_by_a_ghost_marks_the_ghost_s_cell_in_the_previous_pane(page):
    at_strip(page, 4)
    page.tool("Link")
    click_cell(page, 4, 3)
    assert page.editor.ghost_labels() == [9]                           # 9 lived at index 3 alone
    click_cell(page, 3, 9)                                             # its dashed outline, at its place in the previous frame
    before = page.editor.pane(sc.PREVIOUS)
    assert page.tools.pending_link() is not None
    assert before.marks() == sc.PaneMarks((9,), (2,), "parent 2 → 9 (pending)")
    assert said(before) == f"Previous · {TP[3]} · parent 2 → 9 (pending)"
    assert proposal_colours(before, 9) == {(SUCCESS, 255)} and proposal_colours(before, 2) == {(WARN, 255)}
    page.key(Qt.Key_Escape)
    assert before.marks() == sc.PaneMarks()


def test_a_link_that_cuts_nothing_waits_for_nothing_and_marks_nothing(page):
    at_strip(page, 4)
    page.tool("Link")
    click_cell(page, 4, 3)
    click_in_pane(page, sc.PREVIOUS, 3, 2)                             # 2 is already its parent: saved at once
    assert page.tools.pending_link() is None
    assert page.editor.pane(sc.PREVIOUS).marks() == sc.PaneMarks()


def test_stepping_to_another_frame_drops_a_waiting_link_and_its_marks(page):
    pick_child(page, 4, *centre(page, 4, 3))
    click_in_pane(page, sc.PREVIOUS, 3, 1)
    assert page.editor.pane(sc.PREVIOUS).marks().target == (1,)
    page.key(Qt.Key_Right)
    page.settle(5)
    assert page.tools.pending_link() is None
    assert all(page.editor.pane(side).marks() == sc.PaneMarks() for side in sc.SIDES)


# ── U22: a Swap with two cells picked reads both ─────────────────────────────────────────────────────────────


def _swap_five_and_four(page) -> None:
    """Index 8: cell 5 (parent 3) then cell 4 (parent 4) picked for a swap."""
    at_strip(page, 8)
    page.key(Qt.Key_S)
    click_cell(page, 8, 5)


def test_one_picked_cell_outlines_only_its_own_relatives_and_names_no_owner(page):
    _swap_five_and_four(page)
    before, after = page.editor.pane(sc.PREVIOUS), page.editor.pane(sc.NEXT)
    assert shown(page, sc.PREVIOUS) == (3,) and said(before) == f"Previous · {TP[7]} · parent 3"
    assert shown(page, sc.NEXT) == (5,) and said(after) == f"Next · {TP[9]} · cell 5"
    assert before.id_texts() == {}                                               # read alone: the caption names it, no pill
    assert pane_ring_colour(page, sc.PREVIOUS, 3) == ACCENT


def test_two_picked_cells_outline_both_cells_parents_and_daughters_each_tied_to_its_cell_and_say_what_each_parent_would_take(page):
    _swap_five_and_four(page)
    click_cell(page, 8, 4)
    assert page.tools.picked() == [5, 4]
    before, after = page.editor.pane(sc.PREVIOUS), page.editor.pane(sc.NEXT)
    assert shown(page, sc.PREVIOUS) == (3, 4) and shown(page, sc.NEXT) == (5, 4)
    assert before.id_texts() == {3: "3 (of 5) → 4", 4: "4 (of 4) → 5"}           # 5's parent 3 would take 4; 4's parent 4, 5
    assert said(before) == f"Previous · {TP[7]} · cells 3 (of 5) → 4, 4 (of 4) → 5"   # 3 divides, 4 goes on
    assert after.id_texts() == {5: "5 (of 5)", 4: "4 (of 4)"}
    assert said(after) == f"Next · {TP[9]} · cells 5 (of 5), 4 (of 4)"
    linked = theme.Colors.track_linked.upper()
    own = {3: theme.Colors.track_division.upper(), 4: linked}                      # 3 still divides (into 6 and 4), 4 does not
    for label in (3, 4):
        assert before.outline_at(*corner(page, 7, label)) == (own[label], 255)      # both parents keep their own ink
        assert pane_ring_colour(page, sc.PREVIOUS, label) == ACCENT                  # and are ringed in the accent
    for label in (5, 4):
        assert after.outline_at(*corner(page, 9, label)) == (linked, 255)
        assert pane_ring_colour(page, sc.NEXT, label) == ACCENT
    assert before.veil_at(*centre(page, 7, 3)) == 0 and before.veil_at(*centre(page, 7, 4)) == 0
    assert before.veil_at(*centre(page, 7, 1)) > 0                                  # cell 1 is neither
    for label in (5, 4):                                                            # both picked cells in the middle frame are ringed
        assert page.ring_colour(label) == ACCENT
    assert page.ring_colour(1) != ACCENT                                            # and cell 1 is not
    assert page.track_ops() == []


def test_dropping_a_pick_reads_the_remaining_cell_alone_again_and_confirming_clears_the_swap_words(page):
    _swap_five_and_four(page)
    click_cell(page, 8, 4)
    click_cell(page, 8, 4)                                                           # clicked again: dropped
    before = page.editor.pane(sc.PREVIOUS)
    assert page.tools.picked() == [5] and shown(page, sc.PREVIOUS) == (3,) and before.id_texts() == {}
    click_cell(page, 8, 4)
    page.key(Qt.Key_Return)                                                          # confirm the swap
    assert len(page.track_ops()) == 4
    page.settle(8)
    assert "→" not in said(before) and page.tools.picked() == []


def test_two_picks_that_cannot_swap_read_only_the_first_cell(page):
    at_strip(page, 8)
    page.key(Qt.Key_S)
    click_cell(page, 8, 5)
    click_cell(page, 8, 6)                                                           # both daughters of 3: refused and dropped
    assert page.tools.picked() == [5]
    assert shown(page, sc.PREVIOUS) == (3,) and page.editor.pane(sc.PREVIOUS).id_texts() == {}
