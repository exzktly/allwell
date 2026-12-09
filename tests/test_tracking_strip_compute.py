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


def test_a_neighbour_s_cells_keep_their_state_s_full_hue_and_the_lineage_keeps_its_own_outline():
    mask = np.zeros((8, 8), dtype=np.uint8)
    mask[1:4, 1:4] = 2
    mask[1:4, 5:8] = 3
    ink = {"linked": "#102030", "no_parent": "#405060"}
    state = {2: "linked", 3: "no_parent"}
    rgba = sc.neighbour_outline(mask, state, lambda s: ink[s])
    assert tuple(rgba[1, 1]) == (0x10, 0x20, 0x30, 255)                   # cell 2's corner: its own ink, opaque
    assert tuple(rgba[1, 5]) == (0x40, 0x50, 0x60, 255)                   # cell 3's corner: its own ink (the ring is the view's)
    assert rgba[2, 2, 3] == 0 and rgba[2, 6, 3] == 0                      # insides are not outlined


def test_a_relative_read_alone_gets_no_pill_and_one_of_several_names_its_cell():
    assert sc.pill_text(3) == ""
    assert sc.pill_text(3, owner=5) == "3 (of 5)"
    assert sc.pill_text(3, owner=(5, 6)) == "3 (of 5, 6)"
    assert sc.pill_text(3, owner=5, goes_to=4) == "3 (of 5) → 4"


def test_the_neighbours_follow_the_zoom_past_the_fit_not_the_scale():
    assert sc.relative_zoom(2.0, 1.0) == 2.0 and sc.relative_zoom(1.5, 1.5) == 1.0 and sc.relative_zoom(3.0, 0.0) == 1.0
    assert sc.fit_scale(104, 104, 100, 50) == 1.0                        # 100 px of room for 100 columns
    assert sc.fit_scale(54, 104, 100, 50) == 0.5 and sc.fit_scale(10, 10, 0, 0) == 1.0


def test_the_window_takes_nearly_the_screen_s_width_and_height():
    assert sc.window_size(1440, 900) == (1368, 855)                      # 0.95 and 0.95 of the available area
    assert sc.window_size(1000, 1000) == (950, 950)


# Worked by hand: ``int`` of each width, a picture area is the pane less ``extra`` (the caption) above it.


def test_a_strip_too_narrow_for_the_height_is_width_bound_with_neighbours_a_third_of_the_middle_frame():
    layout = sc.strip_geometry(1048, 700, 1.0, 28, 8)
    # room 672 tall would want a 672 wide middle frame and 1136 px in all; 1048 gives (1048 - 16) * 3 / 5 = 619.2.
    # Centred: the middle frame (647 tall) at (700 - 647) // 2 = 26, each neighbour on its centre line, 26 + (619 - 206) // 2 = 232.
    assert layout.previous == (0, 232, 206, 234) and layout.current == (214, 26, 619, 647) and layout.following == (841, 232, 206, 234)
    assert layout.legend == (0, 474, 206, 226)                           # the free column under the previous pane
    assert layout.picture_sizes(28) == ((206, 206), (619, 619), (206, 206))   # square pictures: no letterbox


def test_a_strip_with_width_to_spare_keeps_the_middle_frame_height_bound_and_grows_the_neighbours_to_a_share_of_it():
    layout = sc.strip_geometry(1336, 600, 1.0, 28, 8)
    # 572 tall: the middle frame 572; the neighbours take (1336 - 572 - 16) / 2 = 374, capped at 0.55 * 572 = 314.6.
    # The middle frame fills the height (y 0); the neighbours sit on its centre line, (572 - 314) // 2 = 129.
    assert layout.previous == (0, 129, 314, 342) and layout.current == (322, 0, 572, 600) and layout.following == (902, 129, 314, 342)


def test_a_wide_image_gets_wide_pictures_of_its_own_shape():
    layout = sc.strip_geometry(1000, 300, 2.0, 20, 10)
    assert layout.previous == (0, 87, 210, 125) and layout.current == (220, 0, 560, 300) and layout.following == (790, 87, 210, 125)
    assert layout.picture_sizes(20) == ((210, 105), (560, 280), (210, 105))   # every one twice as wide as it is tall


def test_all_equal_lays_the_three_frames_out_one_size_bound_by_the_width():
    layout = sc.strip_geometry(1048, 700, 1.0, 28, 8, equal=True)
    # (1048 - 16) / 3 = 344, smaller than the 672 the height would allow: every pane 344 wide, its picture 344 square.
    # Centred in the 700 px height: (700 - 372) // 2 = 164.
    assert layout.previous == (0, 164, 344, 372) and layout.current == (352, 164, 344, 372) and layout.following == (704, 164, 344, 372)
    assert layout.legend == (0, 544, 344, 156)
    assert layout.picture_sizes(28) == ((344, 344), (344, 344), (344, 344))


def test_all_equal_in_a_short_strip_is_bound_by_the_height_and_still_one_size():
    layout = sc.strip_geometry(1336, 300, 1.0, 28, 8, equal=True)
    # 272 tall is smaller than (1336 - 16) / 3 = 440: three 272 squares, left-aligned.
    assert layout.previous == (0, 0, 272, 300) and layout.current == (280, 0, 272, 300) and layout.following == (560, 0, 272, 300)


def test_the_pictures_rise_from_the_centre_only_as_far_as_the_legend_needs():
    equal = sc.strip_geometry(1048, 700, 1.0, 28, 8, equal=True, legend_height=300)
    # Centred, 156 px would be left under the previous pane; 300 are wanted, so all three rise 144 from 164 to 20.
    assert equal.previous[1] == equal.current[1] == equal.following[1] == 20 and equal.legend == (0, 400, 344, 300)
    large = sc.strip_geometry(1048, 700, 1.0, 28, 8, legend_height=400)
    # The neighbours rise 174 from 232 to 58; the middle frame cannot rise past the top and stays at 0.
    assert large.previous == (0, 58, 206, 234) and large.current == (214, 0, 619, 647) and large.legend == (0, 300, 206, 400)
    tall = sc.strip_geometry(1048, 700, 1.0, 28, 8, equal=True, legend_height=5000)
    assert tall.previous[1] == tall.current[1] == 0                      # never above the top
