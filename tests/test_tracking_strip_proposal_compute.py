"""Rows U21 and U22: what each neighbouring pane marks while a Link waits for its confirmation, and while two cells are read
together for a swap, on hand-built links. No widget and no file: every expected value is read off the table below."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from review.features.tracking import strip_compute as sc

COLUMNS = ["fov", "timepoint", "nucleus_id", "prev_timepoint", "prev_nucleus_id"]

# fov 001: at t3, 1 and 2 and 5 exist; at t4, 3 (parent 2), 4 (parent 2), 6 (parent 1), 8 (parent 5); at t5, 3 continues
# (parent 3 at t4) and 9 comes from 8.
LINKS = pd.DataFrame([
    ("001", "t3", 1, None, np.nan),
    ("001", "t3", 2, None, np.nan),
    ("001", "t3", 5, None, np.nan),
    ("001", "t4", 3, "t3", 2.0),
    ("001", "t4", 4, "t3", 2.0),
    ("001", "t4", 6, "t3", 1.0),
    ("001", "t4", 8, "t3", 5.0),
    ("001", "t5", 3, "t4", 3.0),
    ("001", "t5", 9, "t4", 8.0),
], columns=COLUMNS)


# ── U22: two cells read together ───────────────────────────────────────────────────────────────────────────


def test_two_cells_read_together_give_each_relative_its_cell_in_the_order_the_cells_were_given():
    got = sc.highlights_of(LINKS, "001", "t4", [8, 6], "t3", "t5")
    assert got.previous == ((5, 8), (1, 6)) and got.next == ((9, 8),)
    assert got.labels(sc.PREVIOUS) == (5, 1) and got.labels(sc.NEXT) == (9,)
    assert got.owners(sc.PREVIOUS) == {5: 8, 1: 6} and got.owners(sc.NEXT) == {9: 8}
    assert sc.highlights_of(LINKS, "001", "t4", [6, 8], "t3", "t5").labels(sc.PREVIOUS) == (1, 5)


def test_one_cell_read_alone_names_no_owner_and_none_reads_nothing():
    one = sc.highlights_of(LINKS, "001", "t4", [3], "t3", "t5")
    assert (one.labels(sc.PREVIOUS), one.labels(sc.NEXT), one.owners(sc.PREVIOUS), one.owners(sc.NEXT)) == ((2,), (3,), {}, {})
    assert sc.highlights_of(LINKS, "001", "t4", [], "t3", "t5") == sc.Reading()
    assert sc.highlights_of(LINKS, "001", "t4", [0], "t3", "t5") == sc.Reading()


@pytest.mark.parametrize("cells, previous, following", [
    ([3], True, False),       # 3 came from 2, which divides; it goes on
    ([3, 4], True, False),    # both daughters of 2
    ([6], False, False),      # one link either way
    ([3, 6], False, False),   # one parent divides and one does not: neither word holds for both
])
def test_a_relative_is_a_parent_or_a_daughter_only_across_a_division(cells, previous, following):
    got = sc.highlights_of(LINKS, "001", "t4", cells, "t3", "t5")
    assert (got.divided(sc.PREVIOUS), got.divided(sc.NEXT)) == (previous, following)


def test_the_cells_after_a_division_are_daughters_and_one_that_goes_on_is_not():
    got = sc.highlights_of(LINKS, "001", "t3", [2], None, "t4")
    assert got.labels(sc.NEXT) == (3, 4) and got.divided(sc.NEXT) and not got.divided(sc.PREVIOUS)
    mixed = sc.highlights_of(LINKS, "001", "t3", [2, 1], None, "t4")        # 2 divides, 1 goes on
    assert mixed.labels(sc.NEXT) == (3, 4, 6) and not mixed.divided(sc.NEXT)


def test_a_swap_gives_each_parent_to_the_other_cell_and_nothing_when_it_cannot_swap():
    assert sc.swap_destinations(LINKS, "001", "t4", [8, 6], "t3") == {5: 6, 1: 8}      # 5 parented 8 and would parent 6
    assert sc.swap_destinations(LINKS, "001", "t4", [3, 4], "t3") == {}                # both daughters of 2: nothing to swap
    assert sc.swap_destinations(LINKS, "001", "t4", [8], "t3") == {}                   # one cell is not a swap
    assert sc.swap_destinations(LINKS, "001", "t4", [8, 6], None) == {}
    assert sc.swap_destinations(LINKS, "001", "t5", [3, 9], "t4") == {3: 9, 8: 3}      # parents 3 and 8 at t4


def test_the_caption_and_ids_say_whose_relative_each_one_is_and_where_a_swap_would_send_it():
    assert sc.caption(sc.PREVIOUS, "t3", (5, 1), {5: 8, 1: 6}, divided=True) == "Previous · t3 · parents 5 (of 8), 1 (of 6)"
    assert sc.caption(sc.PREVIOUS, "t3", (5, 1), {5: 8, 1: 6}, {5: 6, 1: 8}, divided=True) == "Previous · t3 · parents 5 (of 8) → 6, 1 (of 6) → 8"
    assert sc.caption(sc.NEXT, "t5", (9,), {9: 8}, divided=True) == "Next · t5 · daughter 9 (of 8)"
    assert sc.caption(sc.PREVIOUS, "t3", (2,)) == "Previous · t3 · cell 2"
    assert (sc.relative_text(5), sc.relative_text(5, 8), sc.relative_text(5, 8, 6)) == ("5", "5 (of 8)", "5 (of 8) → 6")


# ── U21: a Link waiting for its answer ─────────────────────────────────────────────────────────────────────

TIMES = {sc.PREVIOUS: "t3", sc.NEXT: "t5"}


def test_a_link_from_a_cell_of_the_previous_frame_marks_the_new_parent_as_target_and_the_old_one_as_cut():
    # cell 3 at t4 (parent 2) is to be linked to cell 1 at t3
    marks = sc.pending_marks(("001", "t3", 1), ("001", "t4", 3), ("001", "t3", 2), TIMES)
    assert marks[sc.PREVIOUS] == sc.PaneMarks((1,), (2,), "cell 2 → 1 (pending)")
    assert sc.NEXT not in marks
    divided = sc.pending_marks(("001", "t3", 1), ("001", "t4", 3), ("001", "t3", 2), TIMES, divides=True)
    assert divided[sc.PREVIOUS].words == "parent 2 → 1 (pending)"


def test_a_click_in_the_next_pane_marks_the_daughter_and_says_which_parent_it_would_leave():
    # cell 3 at t4 is the parent; the clicked cell 9 at t5 (parent 8 at t4) becomes its daughter
    marks = sc.pending_marks(("001", "t4", 3), ("001", "t5", 9), ("001", "t4", 8), TIMES)
    assert marks == {sc.NEXT: sc.PaneMarks((9,), (), "cell 9 (pending: 8 → 3)")}
    divided = sc.pending_marks(("001", "t4", 3), ("001", "t5", 9), ("001", "t4", 8), TIMES, divides=True)
    assert divided[sc.NEXT].words == "daughter 9 (pending: parent 8 → 3)"


def test_a_former_parent_two_frames_back_is_named_in_words_because_no_pane_shows_it():
    marks = sc.pending_marks(("001", "t3", 1), ("001", "t4", 3), ("001", "t2", 7), TIMES)
    assert marks[sc.PREVIOUS] == sc.PaneMarks((1,), (), "cell 1 (pending, replacing cell 7 at t2)")
    assert sc.pending_marks(("001", "t3", 1), ("001", "t4", 3), ("001", "t2", 7), TIMES, divides=True)[sc.PREVIOUS].words == (
        "parent 1 (pending, replacing cell 7 at t2)")


@pytest.mark.parametrize("divides, previous, following", [
    (False, "cell 1 (pending)", "cell 9 (pending: cell 3)"),
    (True, "parent 1 (pending)", "daughter 9 (pending: parent 3)"),
])
def test_a_waiting_link_that_cuts_nothing_names_parents_only_at_a_division(divides, previous, following):
    before = sc.pending_marks(("001", "t3", 1), ("001", "t4", 3), None, TIMES, divides=divides)
    after = sc.pending_marks(("001", "t4", 3), ("001", "t5", 9), None, TIMES, divides=divides)
    assert (before[sc.PREVIOUS].words, after[sc.NEXT].words) == (previous, following)


def test_a_blank_pane_marks_nothing_and_the_caption_carries_the_words():
    assert sc.pending_marks(("001", "t3", 1), ("001", "t4", 3), ("001", "t3", 2), {sc.PREVIOUS: None, sc.NEXT: None}) == {}
    assert sc.caption(sc.PREVIOUS, "t3", (), pending="parent 2 → 1 (pending)") == "Previous · t3 · parent 2 → 1 (pending)"


def test_the_proposal_picture_marks_the_edges_of_the_target_and_the_cut_solid_and_is_empty_elsewhere():
    mask = np.zeros((12, 12), dtype=np.uint8)
    mask[1:6, 1:6] = 1
    mask[1:6, 7:12] = 2
    mask[8:11, 1:4] = 3
    rgba = sc.proposal_outline(mask, (1,), (2,), "#00FF00", "#FFAA00")
    assert all(tuple(px) == (0, 255, 0, 255) for px in rgba[1, 1:6])      # the top edge of cell 1, solid
    assert all(tuple(px) == (0xFF, 0xAA, 0, 255) for px in rgba[1, 7:12])      # cell 2's: solid too; the pane draws its dashes in screen pixels
    assert rgba[8:11, 1:4].sum() == 0 and rgba[3, 3].sum() == 0           # another cell and an inside are untouched
