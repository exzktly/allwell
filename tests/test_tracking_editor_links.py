"""Rows U17 to U20: confirming a Link that breaks a link, Swap parents, auto-advance after a Link and the jump keys, driven by
real mouse and key events on the real editor.

J13's tracked dataset (``tests/fixtures/tracked_dataset.py``) in field 001, opened through the page's real *Correct tracks* menu
with ``tests.test_tracking_editor_tools.Page``. Every expectation is read off the fixture's script (cells are 5 x 5 squares of
their own label, ``(row, col)`` the centre; index ``i`` is the ``i``-th half hour): 1 lives the whole movie at ``(8, 8 + 2i)``;
2 lives indices 0-3 at ``(24, 12)`` and divides at 4 into 3 at ``(20, 12)`` (4-7) and 4 at ``(30, 12)`` (4-11); 3 divides at 8
into 5 at ``(17, 12)`` and 6 at ``(23, 12)``; 7 lives 0-5 at ``(40 - 7i, 40)``; 8 lives 0-6 at ``(44, 24)``; 9 lives at 3 alone at
``(44, 44)``. So at index 3 the cells without a daughter are 9 (alone), at 5 it is 7, and at 6 it is 8.
"""

from __future__ import annotations

import pytest
from PySide6.QtCore import Qt

from review.features.tracking import controller
from review.features.tracking import strip_compute as sc
from tests.test_tracking_editor import _shown
from tests.test_tracking_editor_strip import pane_at, pane_click, shown
from tests.test_tracking_editor_tools import TP, Page, clean_memo, desk, page  # noqa: F401 — fixtures

pytest.importorskip("tifffile")

ENTER_OR_CLICK = "Click it again, or press Confirm or Enter; Esc cancels."
DROPPED = "Link not made: nothing was written."


def bare(op: dict) -> dict:
    """An operation without what differs per run: its id, its batch and when it was written."""
    return {k: v for k, v in op.items() if k not in ("id", "batch", "written_at")}


def frames(page, *indices: int) -> dict[str, str]:
    """The checksums of the frames at *indices*, as the archive holds them (what an operation's ``frames`` is)."""
    out: dict[str, str] = {}
    for i in indices:
        out.update(controller.frame_stamp(page.ctx, "A01", "001", TP[i]))
    assert len(out) == len(indices) and all(out.values())
    return out


def cut(page, index: int, label: int) -> dict:
    return {"op": "cut", "cell": ["001", TP[index], label], "frames": frames(page, index), "source": "all-well"}


def link(page, parent: tuple[int, int], child: tuple[int, int]) -> dict:
    """A ``link`` of ``(index, label)`` to ``(index, label)``."""
    return {"op": "link", "parent": ["001", TP[parent[0]], parent[1]], "child": ["001", TP[child[0]], child[1]],
            "frames": frames(page, parent[0], child[0]), "source": "all-well"}


def at_strip(page, index: int) -> None:
    """Go to *index* and wait for both neighbouring panes to show their frames."""
    page.goto(index)
    for side, other in ((sc.PREVIOUS, index - 1), (sc.NEXT, index + 1)):
        if 0 <= other < 12:
            pane_at(page, side, TP[other])


def pick_child(page, index: int, row: int, col: int) -> None:
    """Arm Link and pick the cell at ``(row, col)`` of frame *index* as the child."""
    at_strip(page, index)
    page.tool("Link")
    page.cell(row, col)


def wait_state(page, label: int, state: str) -> None:
    page.qtbot.waitUntil(lambda: page.editor.cell_states().get(label) == state, timeout=10000)


# ── U17: a Link that would break a link asks first ──────────────────────────────────────────────────────────


def test_a_link_over_the_childs_parent_says_what_it_would_cut_writes_nothing_and_a_second_click_on_the_same_cell_writes_cut_and_link(page):
    pick_child(page, 4, 20, 12)                                    # cell 3 at index 4, whose parent is 2 at index 3
    pane_click(page, sc.PREVIOUS, 44, 44)                          # cell 9 at index 3, the new parent
    assert page.editor.message_text() == (
        f"Linking cell 3 at {TP[4]} to cell 9 at {TP[3]} cuts its link to cell 2 at {TP[3]}. "
        + ENTER_OR_CLICK)
    assert page.track_ops() == []                                  # nothing is written until it is confirmed
    pane_click(page, sc.PREVIOUS, 44, 44)
    saved = page.track_ops()
    assert [bare(op) for op in saved] == [cut(page, 4, 3), link(page, (3, 9), (4, 3))]
    assert len({op["batch"] for op in saved}) == 1 and len({op["id"] for op in saved}) == 2     # one action, two operations
    assert page.editor.message_text() == f"Linked cell 9 at {TP[3]} to cell 3 at {TP[4]}, replacing its link to cell 2 at {TP[3]}."
    assert page.tools.tool == "Link" and page.tools.link_child is None
    page.settle(4)
    wait_state(page, 3, "linked")


def test_one_undo_withdraws_the_cut_and_the_link_of_a_confirmed_override_together_and_redo_writes_the_same_two(page):
    pick_child(page, 4, 20, 12)
    pane_click(page, sc.PREVIOUS, 44, 44)
    pane_click(page, sc.PREVIOUS, 44, 44)
    first = page.track_ops()
    assert len(first) == 2
    page.settle(4)
    page.qtbot.mouseClick(page.tools.button("Undo"), Qt.LeftButton)
    assert page.track_ops() == []                                  # both operations, by one Undo
    assert not page.tools.button("Undo").isEnabled() and page.tools.button("Redo").isEnabled()
    page.settle(4)
    wait_state(page, 3, "division")                                # the pipeline's own link to 2 is back: 2's daughter again
    page.qtbot.mouseClick(page.tools.button("Redo"), Qt.LeftButton)
    again = page.track_ops()                                       # the same two, with the same ids, in the same order
    assert [(op["id"], bare(op)) for op in again] == [(op["id"], bare(op)) for op in first]
    assert len({op["batch"] for op in again}) == 1


@pytest.mark.parametrize("answer", ["escape", "other_key", "step", "background", "other_cell"])
def test_anything_but_the_same_cell_or_enter_cancels_an_override_and_nothing_is_written(page, answer):
    pick_child(page, 4, 20, 12)
    pane_click(page, sc.PREVIOUS, 44, 44)
    assert page.editor.message_text().startswith(f"Linking cell 3 at {TP[4]} to cell 9 at {TP[3]}")
    if answer == "escape":
        page.key(Qt.Key_Escape)
        assert page.editor.message_text() == "Link cancelled: nothing was written." and page.tools.link_child is None
    elif answer == "other_key":
        page.key(Qt.Key_Q)                                         # a key nobody uses
        assert page.editor.message_text() == DROPPED
    elif answer == "step":
        page.key(Qt.Key_Right)
        _shown(page.qtbot, page.editor, TP[5])
        assert page.editor.message_text() == DROPPED
    elif answer == "background":
        pane_click(page, sc.PREVIOUS, 2, 2)
        assert page.editor.message_text() == "There is no cell there."
    else:
        pane_click(page, sc.PREVIOUS, 44, 24)                      # cell 8 at index 3: a different parent, asked about afresh
        assert page.editor.message_text().startswith(f"Linking cell 3 at {TP[4]} to cell 8 at {TP[3]}")
    assert page.track_ops() == []
    if answer in ("escape", "other_key", "step", "background"):
        page.key(Qt.Key_Return)                                    # nothing waits any more, so Enter writes nothing
        assert page.track_ops() == []
    else:
        pane_click(page, sc.PREVIOUS, 44, 44)                      # 9 was the old target: it is only asked about again
        assert page.track_ops() == [] and page.editor.message_text().startswith("Linking cell 3 at")


def test_enter_confirms_an_override_named_from_the_next_pane(page):
    at_strip(page, 3)
    page.tool("Link")
    page.cell(8, 14)                                               # cell 1 at index 3: the parent
    pane_click(page, sc.NEXT, 12, 40)                              # cell 7 at index 4, a daughter of 7 at index 3
    assert page.editor.message_text() == (
        f"Linking cell 7 at {TP[4]} to cell 1 at {TP[3]} cuts its link to cell 7 at {TP[3]}. "
        + ENTER_OR_CLICK)
    assert page.track_ops() == []
    page.key(Qt.Key_Return)
    assert [bare(op) for op in page.track_ops()] == [cut(page, 4, 7), link(page, (3, 1), (4, 7))]


def test_a_link_that_would_give_a_parent_a_third_daughter_is_refused_with_its_reason_and_cannot_be_confirmed(page):
    pick_child(page, 4, 12, 40)                                    # cell 7 at index 4
    pane_click(page, sc.PREVIOUS, 24, 12)                          # cell 2 at index 3 already has 3 and 4
    refusal = (f"Not saved: Cell 2 at {TP[3]} already has two daughters, 3 and 4; linking cell 7 at {TP[4]} would make a third, "
               "and a cell divides into two at most.")
    assert page.editor.message_text() == refusal and page.track_ops() == []
    pane_click(page, sc.PREVIOUS, 24, 12)                          # a second click is not a confirmation
    assert page.editor.message_text() == refusal and page.track_ops() == []
    page.key(Qt.Key_Return)
    assert page.track_ops() == [] and page.tools.link_child == ("001", TP[4], 7)       # the pick stays for another try


def test_a_link_that_breaks_nothing_is_still_saved_at_once(page):
    pick_child(page, 4, 20, 12)
    pane_click(page, sc.PREVIOUS, 24, 12)                          # 3's own parent: the pipeline's link is already there
    assert page.editor.message_text() == "Not saved: The link is already there." and page.track_ops() == []
    page.tool("Cut")
    page.cell(20, 12)
    page.settle(4)
    wait_state(page, 3, "no_parent")
    page.tool("Link")
    page.cell(20, 12)
    pane_click(page, sc.PREVIOUS, 24, 12)                          # nothing to break now: no question
    assert [bare(op) for op in page.track_ops()] == [cut(page, 4, 3), link(page, (3, 2), (4, 3))]


# ── U18: Swap parents ───────────────────────────────────────────────────────────────────────────────────────


def _swap_one_and_two(page) -> None:
    at_strip(page, 2)
    page.key(Qt.Key_S)
    page.cell(8, 12)                                               # cell 1 at index 2
    page.cell(24, 12)                                              # cell 2


def test_swap_saves_what_four_manual_cut_and_link_steps_save_and_one_undo_takes_all_four_back(page):
    _swap_one_and_two(page)
    assert page.tools.tool == "Swap parents" and page.tools.picked() == [1, 2]
    assert page.editor.message_text() == (
        f"Cell 1 would take cell 2 at {TP[1]} as its parent and cell 2 cell 1 at {TP[1]}. "
        "Press Confirm or Enter; Esc cancels.")
    assert page.track_ops() == []
    page.qtbot.mouseClick(page.tools.confirm_button(), Qt.LeftButton)
    swapped = page.track_ops()
    wanted = [cut(page, 2, 1), cut(page, 2, 2), link(page, (1, 2), (2, 1)), link(page, (1, 1), (2, 2))]
    assert [bare(op) for op in swapped] == wanted
    assert len({op["batch"] for op in swapped}) == 1 and len({op["id"] for op in swapped}) == 4
    assert page.editor.message_text() == "Swapped the parents of cells 1 and 2."
    page.settle(2)
    page.qtbot.mouseClick(page.tools.button("Undo"), Qt.LeftButton)
    assert page.track_ops() == []                                  # all four, by one Undo
    # the same four steps by hand save the same operations
    page.settle(2)
    page.tool("Cut")
    page.cell(8, 12)
    page.settle(2)
    page.cell(24, 12)
    page.settle(2)
    page.tool("Link")
    page.cell(8, 12)
    pane_click(page, sc.PREVIOUS, 24, 12)
    page.settle(2)
    page.cell(24, 12)
    pane_click(page, sc.PREVIOUS, 8, 10)
    assert [bare(op) for op in page.track_ops()] == wanted


def test_swap_with_enter_exchanges_the_links_the_outlines_follow(page):
    _swap_one_and_two(page)
    page.key(Qt.Key_Return)
    assert len(page.track_ops()) == 4
    page.settle(2)
    from review.data import track_join

    links = track_join.load_for(page.ctx, "A01").links
    row = links[(links["timepoint"] == TP[2]) & (links["nucleus_id"].isin([1, 2]))].set_index("nucleus_id")
    assert (row.loc[1, "prev_timepoint"], int(row.loc[1, "prev_nucleus_id"])) == (TP[1], 2)
    assert (row.loc[2, "prev_timepoint"], int(row.loc[2, "prev_nucleus_id"])) == (TP[1], 1)


def test_swap_is_refused_for_a_cell_with_no_parent_and_for_cells_sharing_a_parent_and_writes_nothing(page):
    at_strip(page, 0)
    page.key(Qt.Key_S)
    page.cell(8, 8)                                                # cell 1 at the field's first frame: no parent
    assert page.editor.message_text() == "Not swapped: cell 1 has no parent, so there is no parent to exchange."
    assert page.tools.picked() == []
    at_strip(page, 3)
    page.cell(8, 14)                                               # cell 1 has one
    assert page.tools.picked() == [1]
    page.cell(44, 44)                                              # cell 9 has none
    assert page.editor.message_text() == "Not swapped: cell 9 has no parent, so there is no parent to exchange."
    assert page.tools.picked() == [1]
    at_strip(page, 8)                                              # stepping away dropped cell 1; Swap is still armed
    assert page.tools.picked() == [] and page.tools.tool == "Swap parents"
    page.cell(17, 12)                                              # cell 5
    page.cell(23, 12)                                              # cell 6: both daughters of 3
    assert page.editor.message_text() == f"Not swapped: cells 5 and 6 are both daughters of cell 3 at {TP[7]}, so swapping would change nothing."
    assert page.tools.picked() == [5] and not page.tools.confirm_button().isEnabled()
    assert page.track_ops() == []


def test_a_third_cell_is_refused_and_a_picked_cell_clicked_again_is_dropped(page):
    at_strip(page, 2)
    page.key(Qt.Key_S)
    page.cell(8, 12)
    page.cell(24, 12)
    page.cell(26, 40)                                              # cell 7 at index 2
    assert page.editor.message_text() == "Swap exchanges two cells' parents: click one of the two picked cells to drop it first."
    assert page.tools.picked() == [1, 2]
    page.cell(8, 12)
    assert page.tools.picked() == [2] and not page.tools.confirm_button().isEnabled()      # one cell is not a swap
    assert page.track_ops() == []


# ── U19: auto-advance after a Link ──────────────────────────────────────────────────────────────────────────


def _cut_three_and_arm(page) -> None:
    """Cell 3 at index 4 loses its parent; auto-advance is turned on with the real button; Link is armed on the cell."""
    at_strip(page, 4)
    page.tool("Cut")
    page.cell(20, 12)
    page.settle(4)
    wait_state(page, 3, "no_parent")
    page.qtbot.mouseClick(page.tools.nav.auto_advance_button(), Qt.LeftButton)
    assert page.tools.nav.auto_advance
    page.tool("Link")
    page.cell(20, 12)


def test_auto_advance_is_off_when_the_window_opens_and_a_link_then_stays_on_its_frame(page):
    assert page.tools.nav.auto_advance is False and not page.tools.nav.auto_advance_button().isChecked()
    pick_child(page, 4, 20, 12)
    page.tool("Cut")
    page.cell(20, 12)
    page.settle(4)
    page.tool("Link")
    page.cell(20, 12)
    pane_click(page, sc.PREVIOUS, 24, 12)
    assert len(page.track_ops()) == 2
    page.settle(4)                                                 # it is still on the frame it was made on
    assert page.tools.link_child is None and page.editor.message_text().startswith(f"Linked cell 2 at {TP[3]}")


def test_after_a_saved_link_auto_advance_steps_on_and_picks_the_linked_cells_daughter_with_link_still_armed(page):
    _cut_three_and_arm(page)
    pane_click(page, sc.PREVIOUS, 24, 12)                          # cell 2 at index 3 is 3's parent again
    _shown(page.qtbot, page.editor, TP[5])
    assert page.tools.link_child == ("001", TP[5], 3)              # 3's own continuation at the next frame
    assert page.tools.tool == "Link" and page.tools.button("Link").isChecked()
    assert page.editor.message_text() == (
        f"Linked cell 3 at {TP[4]}. Auto-advanced to {TP[5]}: cell 3 is picked as the next child. "
        "Click its parent in the previous frame, or press Esc to stop.")
    assert page.editor.focus_label() == 3 and shown(page, sc.PREVIOUS) == (3,)         # the strip reads the picked cell
    assert len(page.track_ops()) == 2                              # the cut and the link, nothing else


def test_auto_advance_stops_with_its_reason_when_the_cell_has_no_daughter_divides_or_is_at_the_last_frame(page):
    at_strip(page, 5)
    page.tool("Cut")
    page.cell(5, 40)                                               # cell 7 at index 5, the last frame it lives
    page.settle(5)
    wait_state(page, 7, "no_parent_no_daughter")
    page.qtbot.mouseClick(page.tools.nav.auto_advance_button(), Qt.LeftButton)
    page.tool("Link")
    page.cell(5, 40)
    pane_click(page, sc.PREVIOUS, 12, 40)                          # back to its parent, cell 7 at index 4
    page.settle(5)
    assert page.tools.link_child is None
    assert page.editor.message_text() == f"Linked cell 7 at {TP[5]}. Auto-advance stopped: cell 7 is linked to no cell at {TP[6]}."
    # a division: 3 at index 7 has 5 and 6 at index 8
    at_strip(page, 7)
    page.tool("Cut")
    page.cell(20, 12)
    page.settle(7)
    wait_state(page, 3, "no_parent")
    page.tool("Link")
    page.cell(20, 12)
    pane_click(page, sc.PREVIOUS, 20, 12)                          # 3 at index 6 is its parent
    page.settle(7)
    assert page.editor.message_text() == (
        f"Linked cell 3 at {TP[7]}. Auto-advance stopped: cell 3 divides at {TP[8]} into 5 and 6, so there is no one next child.")
    # the last frame of the field
    at_strip(page, 11)
    page.tool("Cut")
    page.cell(30, 12)                                              # cell 4 at index 11
    page.settle(11)
    wait_state(page, 4, "no_parent")
    page.tool("Link")
    page.cell(30, 12)
    pane_click(page, sc.PREVIOUS, 30, 12)
    page.settle(11)
    assert page.editor.message_text() == f"Linked cell 4 at {TP[11]}. Auto-advance stopped: {TP[11]} is the last frame of this field."


# ── U20: jump keys ──────────────────────────────────────────────────────────────────────────────────────────


def where(page) -> tuple[str | None, int]:
    return page.editor.shown_timepoint(), page.editor.focus_label()


def test_no_daughter_jumps_forward_cell_by_cell_and_stops_at_the_end_of_the_field_saying_so(page):
    page.key(Qt.Key_2)                                             # from index 0: 9 at 3, then 7 at 5, then 8 at 6
    page.qtbot.waitUntil(lambda: where(page) == (TP[3], 9), timeout=10000)
    assert page.editor.message_text() == f"The next cell with no daughter is cell 9 at {TP[3]}. 2 more further on."
    page.key(Qt.Key_2)
    page.qtbot.waitUntil(lambda: where(page) == (TP[5], 7), timeout=10000)
    assert page.editor.message_text() == f"The next cell with no daughter is cell 7 at {TP[5]}. 1 more further on."
    page.qtbot.mouseClick(page.tools.nav.jump_button("no_daughter"), Qt.LeftButton)       # the button is the same jump
    page.qtbot.waitUntil(lambda: where(page) == (TP[6], 8), timeout=10000)
    assert page.editor.message_text() == f"The next cell with no daughter is cell 8 at {TP[6]}. It is the last one ahead; 2 lie earlier in the field."
    page.key(Qt.Key_2)
    assert where(page) == (TP[6], 8)                               # it did not wrap, and it did not move
    assert page.editor.message_text() == (
        f"No cell with no daughter after {TP[6]}. 3 lie earlier in the field: step back to the first frame and search again.")


def test_the_cell_jumped_to_is_the_one_the_strip_outlines_the_relatives_of(page):
    page.key(Qt.Key_3)                                             # the first division: cell 2 at index 3
    page.qtbot.waitUntil(lambda: where(page) == (TP[3], 2), timeout=10000)
    assert page.editor.message_text() == f"The next division is cell 2 at {TP[3]}. 1 more further on."
    pane_at(page, sc.NEXT, TP[4])
    assert shown(page, sc.NEXT) == (3, 4) and shown(page, sc.PREVIOUS) == (2,)       # both daughters, and the cell's own parent
    page.key(Qt.Key_3)
    page.qtbot.waitUntil(lambda: where(page) == (TP[7], 3), timeout=10000)           # 3 divides into 5 and 6 after index 7
    pane_at(page, sc.NEXT, TP[8])
    assert shown(page, sc.NEXT) == (5, 6)
    page.cell(8, 22)                                               # no tool is armed: a click pins cell 1 instead (row U77)
    assert where(page) == (TP[7], 1) and page.mask_ops() == [] and page.track_ops() == []


def test_no_parent_skips_the_first_frame_and_finds_cells_an_edit_made_anywhere_else(page):
    at_strip(page, 0)
    page.tool("Draw")
    for x, y in ((30, 30), (38, 30), (38, 34), (30, 34)):
        page.click(x, y)
    page.key(Qt.Key_Return)                                        # a cell drawn in the field's first frame: exempt
    (first,) = page.mask_ops()
    page.settle(0)
    at_strip(page, 5)                                              # Draw is still armed
    for x, y in ((30, 30), (38, 30), (38, 34), (30, 34)):
        page.click(x, y)
    page.key(Qt.Key_Return)                                        # and one in index 5: no parent, by definition
    page.settle(5)
    second = [op for op in page.mask_ops() if op["id"] != first["id"]][0]
    page.key(Qt.Key_D)                                             # put the tool down: the digit keys are only jumps
    assert page.tools.tool is None
    page.goto(0)
    page.key(Qt.Key_1)
    page.qtbot.waitUntil(lambda: where(page) == (TP[3], 9), timeout=10000)            # not the cell drawn at index 0
    page.key(Qt.Key_1)
    page.qtbot.waitUntil(lambda: where(page) == (TP[5], second["label"]), timeout=10000)
    page.key(Qt.Key_1)
    assert where(page) == (TP[5], second["label"])                 # nothing further ahead


def test_a_jump_changes_no_tools_pick_and_goes_when_a_cell_is_clicked_or_another_frame_is_shown(page):
    page.tool("Cut")
    page.key(Qt.Key_2)
    page.qtbot.waitUntil(lambda: where(page) == (TP[3], 9), timeout=10000)
    assert page.tools.tool == "Cut" and page.tools.picked() == [] and page.tools.link_child is None
    page.goto(4)
    assert where(page) == (TP[4], 0)                               # another frame: the focus is gone
    page.key(Qt.Key_2)                                             # the search starts again from the frame shown
    page.qtbot.waitUntil(lambda: where(page) == (TP[5], 7), timeout=10000)
    page.cell(8, 18)                                               # Cut is armed: the click cuts cell 1, and the focus is spent
    assert [op["cell"] for op in page.track_ops()] == [["001", TP[5], 1]]
    assert page.editor.focus_label() == 0


def test_the_jump_buttons_and_the_auto_advance_toggle_are_in_the_toolbar_with_their_keys(page):
    """Each jump names how many cells of its kind the field holds (row U56), worked from the script: only 9 is born after the
    first frame (no parent: 1); 7, 8 and 9 end before the last frame without dividing (no daughter: 3); 2 and 3 divide
    (division: 2). Its key is the hint beside it and the last words of its tooltip, not a number in its text."""
    nav = page.tools.nav
    assert [nav.jump_button(k).text() for k in ("no_parent", "no_daughter", "division")] == [
        "Orphans \u00b7 1", "Ends \u00b7 3", "Splits \u00b7 2"]
    assert [nav.jump_button(k).toolTip().endswith(f"Key: {d}.") for k, d in
            (("no_parent", 1), ("no_daughter", 2), ("division", 3))] == [True, True, True]
    assert nav.auto_advance_button().text() == "Auto-advance after link" and nav.auto_advance_button().isCheckable()
    assert page.tools.button("Swap parents").text() == "Swap parents"


# ── stepping forward past lost cells ────────────────────────────────────────────────────────────────────────


def test_stepping_one_frame_forward_past_a_frame_with_cells_that_have_no_daughter_says_how_many(page):
    page.goto(3)
    page.key(Qt.Key_Right)
    _shown(page.qtbot, page.editor, TP[4])
    assert page.editor.message_text() == f"1 cell of the previous frame ({TP[3]}) has no daughter: 9."
    page.key(Qt.Key_Right)                                         # index 4 has none
    _shown(page.qtbot, page.editor, TP[5])
    assert page.editor.message_text() == f"1 cell of the previous frame ({TP[3]}) has no daughter: 9."       # unchanged
    page.key(Qt.Key_Right)
    _shown(page.qtbot, page.editor, TP[6])
    assert page.editor.message_text() == f"1 cell of the previous frame ({TP[5]}) has no daughter: 7."


def test_two_lost_cells_are_counted_and_named_and_a_jump_across_frames_says_only_what_it_found(page):
    at_strip(page, 4)
    page.tool("Cut")
    page.cell(20, 12)                                              # 3 and 4 lose their parent 2, so 2 has no daughter
    page.settle(4)
    page.cell(30, 12)
    page.settle(4)
    wait_state(page, 4, "no_parent")
    page.goto(3)
    page.key(Qt.Key_Right)
    _shown(page.qtbot, page.editor, TP[4])
    assert page.editor.message_text() == f"2 cells of the previous frame ({TP[3]}) have no daughter: 2, 9."
    page.goto(0)
    page.key(Qt.Key_2)
    page.qtbot.waitUntil(lambda: where(page) == (TP[3], 2), timeout=10000)
    assert page.editor.message_text().startswith(f"The next cell with no daughter is cell 2 at {TP[3]}.")      # not a lost-cells line


def test_auto_advance_calls_the_next_child_a_daughter_when_the_linked_cell_has_divided(page):
    switch = page.tools.nav.auto_advance_button()
    tip = ("After a Link is saved, step to the next frame and pick the cell it continues as there, if there is exactly one. "
           "Off when the window opens.")
    assert switch.toolTip() == tip
    for on in (True, False):                                       # a toggle rewrites the tooltip from the control's spec
        page.qtbot.mouseClick(switch, Qt.LeftButton)
        assert switch.isChecked() is on and switch.toolTip() == tip
    pick_child(page, 6, 30, 12)                                    # cell 4 at index 6 ...
    at_strip(page, 4)
    page.cell(20, 12)                                              # ... is given cell 3 at index 4 as its parent,
    page.cell(20, 12)                                              # confirmed: 3 now divides, across a gap
    page.settle(4)
    wait_state(page, 3, "division")
    assert page.editor.message_text().startswith(f"Linked cell 3 at {TP[4]} to its daughter 4 at {TP[6]}")
    _cut_three_and_arm(page)
    pane_click(page, sc.PREVIOUS, 24, 12)                          # cell 2 is 3's parent again
    _shown(page.qtbot, page.editor, TP[5])
    assert page.editor.message_text() == (
        f"Linked cell 3 at {TP[4]}. Auto-advanced to {TP[5]}: cell 3, its daughter, is picked as the next child. "
        "Click its parent in the previous frame, or press Esc to stop.")
