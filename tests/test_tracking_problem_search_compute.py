"""Rows U17 to U20: the pure decisions behind the editor's override confirmation, Swap parents, and jump keys, on hand-built links.

No widget and no file. Each table is written out cell by cell, so every expected value is read off the table.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from review.features.tracking import editor_tools_compute as tc
from review.features.tracking import problem_search_compute as psc

COLUMNS = ["fov", "timepoint", "nucleus_id", "prev_timepoint", "prev_nucleus_id"]
TPS = ["t0", "t1", "t2", "t3"]
BOUNDS = {"001": ("t0", "t3")}


def _links(rows):
    return pd.DataFrame(rows, columns=COLUMNS)


# fov 001, t0..t3. 1 runs the whole field. 2 divides at t2 into 3 and 4; 3 stops at t2 (no daughter, not the last frame) and 4
# continues to t3. 5 appears at t1 with no parent and runs to t3. 6 is alone at t2 (no parent, no daughter). fov 002 has a
# parentless cell that must never be found in 001.
LINKS = _links([
    ("001", "t0", 1, None, np.nan), ("001", "t1", 1, "t0", 1.0), ("001", "t2", 1, "t1", 1.0), ("001", "t3", 1, "t2", 1.0),
    ("001", "t0", 2, None, np.nan), ("001", "t1", 2, "t0", 2.0),
    ("001", "t2", 3, "t1", 2.0), ("001", "t2", 4, "t1", 2.0), ("001", "t3", 4, "t2", 4.0),
    ("001", "t1", 5, None, np.nan), ("001", "t2", 5, "t1", 5.0), ("001", "t3", 5, "t2", 5.0),
    ("001", "t2", 6, None, np.nan),
    ("002", "t1", 9, None, np.nan),
])


def test_no_parent_finds_every_parentless_cell_except_the_first_frames_in_frame_order():
    # 5 at t1 and 6 at t2 have no parent; the cells of t0 are exempt; fov 002's 9 is another field's
    assert psc.problem_cells(psc.NO_PARENT, LINKS, BOUNDS, TPS, "001") == [(1, 5), (2, 6)]


def test_no_daughter_finds_the_cells_a_track_stops_at_but_never_the_last_frames():
    # 3 stops at t2; 6 is alone at t2; 4, 1 and 5 reach t3, which is the last frame, so those are exempt there
    assert psc.problem_cells(psc.NO_DAUGHTER, LINKS, BOUNDS, TPS, "001") == [(2, 3), (2, 6)]


def test_a_division_is_found_at_the_cell_that_divides():
    assert psc.problem_cells(psc.DIVISION, LINKS, BOUNDS, TPS, "001") == [(1, 2)]


def test_a_cell_an_edit_made_has_a_row_with_no_links_and_is_found_unless_it_was_made_in_the_fields_first_frame():
    made = _links([("001", "t0", 11, None, np.nan), ("001", "t2", 12, None, np.nan)])      # what track_store gives created cells
    links = pd.concat([LINKS, made], ignore_index=True)
    assert psc.problem_cells(psc.NO_PARENT, links, BOUNDS, TPS, "001") == [(1, 5), (2, 6), (2, 12)]
    # no daughter either, and t0 is not the last frame: both made cells have none
    assert psc.problem_cells(psc.NO_DAUGHTER, links, BOUNDS, TPS, "001") == [(0, 11), (2, 3), (2, 6), (2, 12)]


def test_a_cell_at_a_timepoint_the_field_does_not_list_is_not_found():
    assert psc.problem_cells(psc.NO_PARENT, LINKS, BOUNDS, ["t0", "t1"], "001") == [(1, 5)]


def test_next_after_is_strictly_after_and_does_not_wrap():
    cells = [(1, 5), (2, 3), (2, 6)]
    assert psc.next_after(cells, (0, 0)) == (1, 5)
    assert psc.next_after(cells, (1, 5)) == (2, 3)
    assert psc.next_after(cells, (2, 3)) == (2, 6)
    assert psc.next_after(cells, (2, 6)) is None
    assert psc.next_after(cells, (2, 0)) == (2, 3)                # the start of a frame includes that frame's cells


def test_lost_cells_are_the_cells_of_a_frame_with_no_daughter_and_the_last_frame_has_none():
    assert psc.lost_cells(LINKS, BOUNDS, "001", "t2") == [3, 6]
    assert psc.lost_cells(LINKS, BOUNDS, "001", "t3") == []
    assert psc.lost_cells(LINKS, BOUNDS, "001", "t2", labels=[3, 6, 20]) == [3, 6, 20]     # 20 has no row: no daughter either
    assert psc.lost_cells(None, BOUNDS, "001", "t2", labels=[20]) == [20]


def test_the_sentences_say_how_many_and_which():
    assert psc.lost_words("t2", [3]) == "1 cell of the previous frame (t2) has no daughter: 3."
    assert psc.lost_words("t2", [3, 6]) == "2 cells of the previous frame (t2) have no daughter: 3, 6."
    assert psc.lost_words("t2", []) == ""
    assert psc.lost_words("t2", list(range(1, 12))).endswith("1, 2, 3, 4, 5, 6, 7, 8 and 3 more.")
    assert psc.jump_words(psc.NO_PARENT, (1, 5), "t1", 1, 0) == "The next cell with no parent is cell 5 at t1. 1 more further on."
    assert psc.none_ahead_words(psc.DIVISION, "t2", 1) == (
        "No division after t2. 1 lies earlier in the field: step back to the first frame and search again.")
    assert psc.none_ahead_words(psc.DIVISION, "t2", 0) == "This field has no division."


# ── U17: what a Link would break ────────────────────────────────────────────────────────────────────────────


def test_a_link_over_the_childs_existing_parent_plans_a_cut_of_the_child_and_names_the_former_parent():
    plan = tc.plan_link(LINKS, ("001", "t1", 5), ("001", "t2", 3))             # 3's parent is 2; the new parent is 5
    assert plan.cuts == (("001", "t2", 3),) and plan.former == ("001", "t1", 2) and plan.third == ()


def test_a_link_to_the_childs_own_parent_breaks_nothing():
    assert tc.plan_link(LINKS, ("001", "t1", 2), ("001", "t2", 3)).cuts == ()


def test_a_link_of_a_cell_with_no_parent_breaks_nothing_and_a_second_daughter_is_allowed():
    # 1 and 5 at t1 each go on as one cell at t2; a second one is a division, not a break
    for parent in (1, 5):
        assert tc.plan_link(LINKS, ("001", "t1", parent), ("001", "t2", 6)) == tc.LinkPlan((), None, (), divides=True)
    # 3 at t2 goes on as nothing, so a link of it to a cell at t3 is no division
    assert not tc.plan_link(LINKS, ("001", "t2", 3), ("001", "t3", 1)).divides


def test_a_parent_with_two_daughters_would_get_a_third_and_the_plan_names_the_two():
    plan = tc.plan_link(LINKS, ("001", "t1", 2), ("001", "t2", 6))
    assert plan.third == (("001", "t2", 3), ("001", "t2", 4)) and plan.cuts == ()
    assert tc.third_daughter_refusal(("001", "t1", 2), ("001", "t2", 6), plan.third) == (
        "Not saved: Cell 2 at t1 already has two daughters, 3 and 4; linking cell 6 at t2 would make a third, "
        "and a cell divides into two at most.")


def test_one_of_the_two_daughters_linked_again_is_not_a_third():
    assert tc.plan_link(LINKS, ("001", "t1", 2), ("001", "t2", 3)).third == ()


# ── U18: swapping parents ───────────────────────────────────────────────────────────────────────────────────


def test_swap_exchanges_the_parents_of_two_cells_that_have_different_ones():
    plan = tc.plan_swap(LINKS, ("001", "t3", 1), ("001", "t3", 4))
    assert plan.refusal is None and plan.parents == (("001", "t2", 1), ("001", "t2", 4))


def test_swap_is_refused_when_a_cell_has_no_parent_and_names_it():
    plan = tc.plan_swap(LINKS, ("001", "t2", 6), ("001", "t2", 3))
    assert plan.parents is None and plan.refusal == "Not swapped: cell 6 has no parent, so there is no parent to exchange."
    both = tc.plan_swap(LINKS, ("001", "t2", 6), ("001", "t1", 5))
    assert both.refusal == "Not swapped: cells 6 and 5 have no parent, so there is no parent to exchange."


def test_swap_is_refused_when_both_cells_share_a_parent():
    plan = tc.plan_swap(LINKS, ("001", "t2", 3), ("001", "t2", 4))
    assert plan.refusal == "Not swapped: cells 3 and 4 are both daughters of cell 2 at t1, so swapping would change nothing."


def test_a_first_pick_must_have_a_parent_and_a_second_must_pass_the_plan():
    assert tc.swap_pick_refusal(LINKS, [], ("001", "t2", 6)) == "Not swapped: cell 6 has no parent, so there is no parent to exchange."
    assert tc.swap_pick_refusal(LINKS, [], ("001", "t2", 3)) is None
    assert tc.swap_pick_refusal(LINKS, [("001", "t2", 3)], ("001", "t2", 4)) is not None
    assert tc.swap_pick_refusal(LINKS, [("001", "t2", 3)], ("001", "t2", 5)) is None
