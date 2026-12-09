"""Row U9: what the editor's three-frame strip outlines and how a click across panes names its two cells, on hand-built links.

No widget and no file: ``strip_compute`` takes the effective link table (the columns the viewer's own table has) and answers.
The tables below are written out cell by cell, so every expected value is read off the table, not off the code.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from review.features.tracking import strip_compute as sc

COLUMNS = ["fov", "timepoint", "nucleus_id", "prev_timepoint", "prev_nucleus_id"]


def _links(rows):
    return pd.DataFrame(rows, columns=COLUMNS)


# fov 001: 2 at t3 divides into 3 and 4 at t4; 3 continues to t5; 9 is alone at t3; 5 at t5 names a parent two frames
# back (7 at t3), a gap, so it has no parent in the previous pane of t5 (t4).
LINKS = _links([
    ("001", "t3", 2, None, np.nan),
    ("001", "t3", 9, None, np.nan),
    ("001", "t3", 7, None, np.nan),
    ("001", "t4", 3, "t3", 2.0),
    ("001", "t4", 4, "t3", 2.0),
    ("001", "t5", 3, "t4", 3.0),
    ("001", "t5", 5, "t3", 7.0),
    ("002", "t4", 3, "t3", 99.0),
])


def test_a_cell_in_the_current_frame_outlines_its_parent_before_and_its_daughters_after():
    assert sc.highlights(LINKS, "001", "t4", 3, "t3", "t5") == sc.Highlights(previous=(2,), next=(3,))
    assert sc.highlights(LINKS, "001", "t3", 2, "t2", "t4") == sc.Highlights(previous=(), next=(3, 4))      # a division: both
    assert sc.highlights(LINKS, "001", "t4", 4, "t3", "t5") == sc.Highlights(previous=(2,), next=())        # 4 stops at t4


def test_a_cell_with_no_parent_and_no_daughter_outlines_nothing():
    assert sc.highlights(LINKS, "001", "t3", 9, "t2", "t4") == sc.Highlights()
    assert sc.highlights(LINKS, "001", "t3", 0, "t2", "t4") == sc.Highlights()          # background is no cell


def test_a_parent_two_frames_back_is_outlined_in_no_pane_because_the_previous_pane_is_not_its_frame():
    assert sc.parent_of(LINKS, "001", "t5", 5) == ("t3", 7)
    assert sc.highlights(LINKS, "001", "t5", 5, "t4", None).previous == ()
    assert sc.highlights(LINKS, "001", "t3", 7, "t2", "t4").next == ()                  # and 7's daughter is not in t4's pane


def test_a_missing_neighbour_outlines_nothing_on_its_side():
    assert sc.highlights(LINKS, "001", "t4", 3, None, "t5") == sc.Highlights(previous=(), next=(3,))
    assert sc.highlights(LINKS, "001", "t4", 3, "t3", None) == sc.Highlights(previous=(2,), next=())


def test_another_field_s_links_and_no_links_at_all_are_not_read():
    assert sc.parent_of(LINKS, "002", "t4", 3) == ("t3", 99)
    assert sc.parent_of(LINKS, "001", "t4", 3) == ("t3", 2)
    assert sc.highlights(None, "001", "t4", 3, "t3", "t5") == sc.Highlights()
    assert sc.highlights(_links([]), "001", "t4", 3, "t3", "t5") == sc.Highlights()


def test_neighbours_are_the_adjacent_timepoints_and_none_at_either_end():
    tps = ["a", "b", "c"]
    assert sc.neighbours(tps, 0) == (None, "b")
    assert sc.neighbours(tps, 1) == ("a", "c")
    assert sc.neighbours(tps, 2) == ("b", None)
    assert sc.neighbours(tps, -1) == (None, None) and sc.neighbours([], 0) == (None, None)


def test_a_click_in_the_previous_pane_names_the_parent_and_in_the_next_pane_the_daughter():
    picked, clicked = ("001", "t4", 3), ("001", "t3", 2)
    assert sc.link_cells(sc.PREVIOUS, picked, clicked) == (clicked, picked)
    later = ("001", "t5", 3)
    assert sc.link_cells(sc.NEXT, picked, later) == (picked, later)


def test_the_captions_say_the_side_the_timepoint_and_what_is_outlined():
    assert sc.caption(sc.PREVIOUS, "t3", ()) == "Previous · t3"
    assert sc.caption(sc.PREVIOUS, "t3", (2,)) == "Previous · t3 · parent 2"
    assert sc.caption(sc.NEXT, "t5", (3,)) == "Next · t5 · daughter 3"
    assert sc.caption(sc.NEXT, "t5", (3, 4)) == "Next · t5 · daughters 3, 4"
    assert sc.caption(sc.PREVIOUS, None, ()) == "No earlier frame" and sc.caption(sc.NEXT, None, ()) == "No later frame"


def test_the_refusal_names_the_pane_and_the_tool():
    assert sc.refusal(sc.NEXT, "Draw") == "The next frame is read-only for Draw: click the middle frame to use it."
    assert sc.refusal(sc.PREVIOUS, "Remove from tracks") == (
        "The previous frame is read-only for Remove from tracks: click the middle frame to use it.")
    assert sc.refusal(sc.PREVIOUS, None).startswith("The previous frame is for reading how a cell is linked")


def test_a_neighbour_s_cells_are_dimmed_and_the_lineage_is_the_accent_at_full_opacity():
    mask = np.zeros((8, 8), dtype=np.uint8)
    mask[1:4, 1:4] = 2
    mask[1:4, 5:8] = 3
    ink = {"linked": "#102030", "no_parent": "#405060"}
    state = {2: "linked", 3: "no_parent"}
    rgba = sc.highlighted(sc.dimmed_outline(mask, state, lambda s: ink[s]), mask, (3,), "#AABBCC")
    assert tuple(rgba[1, 1]) == (0x10, 0x20, 0x30, sc.DIM_ALPHA)          # cell 2's corner: its own ink, dimmed
    assert tuple(rgba[1, 5]) == (0xAA, 0xBB, 0xCC, 255)                   # cell 3's corner: the accent, opaque
    assert rgba[2, 2, 3] == 0 and rgba[2, 6, 3] == 0                      # insides are not outlined


def test_the_neighbours_follow_the_zoom_past_the_fit_not_the_scale():
    assert sc.relative_zoom(2.0, 1.0) == 2.0 and sc.relative_zoom(1.5, 1.5) == 1.0 and sc.relative_zoom(3.0, 0.0) == 1.0
    assert sc.fit_scale(104, 104, 100, 50) == 1.0                        # 100 px of room for 100 columns
    assert sc.fit_scale(54, 104, 100, 50) == 0.5 and sc.fit_scale(10, 10, 0, 0) == 1.0


def test_the_window_is_wider_than_the_one_frame_window_was_and_no_taller():
    assert sc.window_size(1440, 900) == (1368, 720)                      # 0.95 and 0.8 of the available area
    assert sc.window_size(1000, 1000) == (950, 800)
