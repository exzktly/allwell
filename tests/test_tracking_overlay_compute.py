"""Rows U10, U13, U15, U16, U12: what the editor lays over its frames, on hand-built label images and link tables.

No widget and no file. Every expected number is written out from the table or the picture below, not read off the code.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from review.features.tracking import overlay_compute as oc
from review.features.tracking import strip_compute as sc

COLUMNS = ["fov", "timepoint", "nucleus_id", "prev_timepoint", "prev_nucleus_id", "track_id"]

# Field 001, by cell:
#   t3: 2 -> t4: 2          (2 continues)
#   t3: 7 has no row at t4  (7 is lost)
#   t3: 9 has no row at t4  (9 is lost)
#   t2: 5 -> t4: 6          (a gap link: 6's predecessor is two frames back, so t3 has nothing for it)
LINKS = pd.DataFrame([
    ("001", "t3", 2, "t2", 2.0, 1),
    ("001", "t3", 7, None, np.nan, 2),
    ("001", "t3", 9, None, np.nan, 3),
    ("001", "t4", 2, "t3", 2.0, 1),
    ("001", "t4", 6, "t2", 5.0, 4),
    ("002", "t4", 7, "t3", 7.0, 9),                  # another field: its link must not rescue field 001's cell 7
], columns=COLUMNS)

PREVIOUS = np.zeros((12, 12), dtype=np.int32)
PREVIOUS[1:4, 1:4] = 2
PREVIOUS[1:4, 7:10] = 7
PREVIOUS[7:10, 7:10] = 9


def test_a_cell_of_the_previous_frame_with_no_daughter_in_this_one_is_lost():
    assert oc.lost_cells(LINKS, "001", "t3", "t4", PREVIOUS) == [7, 9]


def test_a_daughter_in_another_field_or_two_frames_on_does_not_save_a_cell():
    assert oc.lost_cells(LINKS, "002", "t3", "t4", PREVIOUS) == [2, 9]              # field 002 continues 7, not 2 and 9
    assert oc.lost_cells(LINKS, "001", "t3", "t5", PREVIOUS) == [2, 7, 9]           # nothing at t5 names a t3 cell


def test_nothing_is_lost_without_a_previous_frame_a_picture_or_a_table():
    assert oc.lost_cells(LINKS, "001", None, "t4", PREVIOUS) == []
    assert oc.lost_cells(LINKS, "001", "t3", "t4", None) == []
    assert oc.lost_cells(None, "001", "t3", "t4", PREVIOUS) == []
    assert oc.lost_cells(LINKS.iloc[0:0], "001", "t3", "t4", PREVIOUS) == []


def test_a_lost_cell_s_edge_is_one_solid_outline_in_its_ink_on_the_lost_cells_only():
    out = oc.lost_outline(PREVIOUS, [9], "#112233")
    assert out.shape == (12, 12, 4)
    # Cell 9 is the 3 x 3 block at rows and columns 7 to 9: every pixel of its edge is in the ink and opaque (the view draws
    # the dashes, in screen pixels, so none is left out here), and the pixel in the middle is not on the edge.
    assert [int(out[7, c, 3]) for c in (7, 8, 9)] == [255, 255, 255]
    assert [int(out[r, 7, 3]) for r in (7, 8, 9)] == [255, 255, 255]
    assert out[9, 7].tolist() == [0x11, 0x22, 0x33, 255] and out[9, 9].tolist() == [0x11, 0x22, 0x33, 255]
    assert int(out[8, 8, 3]) == 0                                  # the cell's interior is not outlined
    assert int((out[1:4, 1:4, 3] > 0).sum()) == 0 and int((out[1:4, 7:10, 3] > 0).sum()) == 0     # 2 and 7 are not lost


def test_a_ghost_is_found_only_on_a_lost_cell_s_own_pixels():
    assert oc.ghost_at(PREVIOUS, [7, 9], 8.5, 8.5) == 9
    assert oc.ghost_at(PREVIOUS, [7, 9], 2.5, 2.5) == 0            # cell 2 is not lost
    assert oc.ghost_at(PREVIOUS, [7, 9], 0.5, 0.5) == 0            # background
    assert oc.ghost_at(PREVIOUS, [7, 9], -1.0, 3.0) == 0 and oc.ghost_at(PREVIOUS, [7, 9], 3.0, 99.0) == 0
    assert oc.ghost_at(None, [7, 9], 8.5, 8.5) == 0


def test_the_veil_covers_every_cell_but_the_lineage_and_leaves_the_rest_of_the_picture():
    veil = oc.dim_veil(PREVIOUS, (2,), "#000000")
    assert oc.veil_alpha() == 166 and oc.DIM_BRIGHTNESS == 0.35
    assert int(veil[2, 2, 3]) == 0                                  # cell 2: the lineage, untouched
    assert int(veil[2, 8, 3]) == 166 and int(veil[8, 8, 3]) == 166  # cells 7 and 9: veiled
    assert int(veil[0, 0, 3]) == 0                                  # the background keeps its picture
    assert int((veil[..., 3] > 0).sum()) == 18                      # two 3 x 3 cells
    assert int(oc.dim_veil(PREVIOUS, (), "#000000")[..., 3].astype(bool).sum()) == 27


def test_a_track_has_one_colour_wherever_it_is_drawn_and_other_tracks_another():
    tracks = oc.track_ids(LINKS, "001")
    assert tracks[("t3", 2)] == 1 and tracks[("t4", 2)] == 1 and tracks[("t4", 6)] == 4 and ("t4", 7) not in tracks
    palette = ["#AA0001", "#AA0002", "#AA0003", "#AA0004", "#AA0005"]
    ink = oc.ink_function(palette, "#808080")
    earlier = oc.track_states(PREVIOUS, "t3", tracks)
    later = oc.track_states(np.where(PREVIOUS == 2, 2, 0), "t4", tracks)
    assert ink(earlier[2]) == ink(later[2]) == "#AA0002"            # track 1, in two frames
    assert ink(earlier[7]) == "#AA0003" and ink(earlier[9]) == "#AA0004"
    assert len({ink(earlier[2]), ink(earlier[7]), ink(earlier[9])}) == 3
    assert ink(oc.UNTRACKED) == "#808080"
    assert oc.track_ink("track:7", palette, "#808080") == "#AA0003"          # 7 % 5 == 2: the id wraps the palette


def test_a_cell_the_links_give_no_track_is_untracked():
    assert oc.track_states(PREVIOUS, "t4", oc.track_ids(LINKS, "001")) == {2: "track:1", 7: oc.UNTRACKED, 9: oc.UNTRACKED}
    assert oc.track_ids(None, "001") == {} and oc.track_ids(LINKS.drop(columns="track_id"), "001") == {}


def test_the_onion_skin_is_the_previous_outlines_in_one_ink_and_opacity_and_only_when_the_pictures_line_up():
    out = oc.onion_outline(PREVIOUS, (12, 12), "#CC00FF")
    assert out[1, 1].tolist() == [0xCC, 0x00, 0xFF, oc.ONION_ALPHA] and out[2, 2, 3] == 0
    assert int((out[..., 3] > 0).sum()) == 3 * 8                    # three cells, each 8 boundary pixels of a 3 x 3 square
    assert oc.onion_outline(PREVIOUS, (12, 13), "#CC00FF") is None


def test_a_movement_is_a_drag_from_the_threshold_on_in_a_straight_line():
    assert not oc.is_drag(0, 0, 10) and not oc.is_drag(9, 0, 10) and not oc.is_drag(-9, 0, 10)
    assert oc.is_drag(10, 0, 10) and oc.is_drag(0, -10, 10)
    assert not oc.is_drag(7, 7, 10) and oc.is_drag(8, 8, 10)         # 7 * 1.414 = 9.9 and 8 * 1.414 = 11.3


def test_the_neighbouring_panes_are_a_fifth_each_and_the_middle_frame_three_fifths():
    assert sc.STRETCH == {sc.PREVIOUS: 1, "current": 3, sc.NEXT: 1}


def test_an_outline_image_is_drawn_crisp_from_one_to_one_up_and_smooth_below_it():
    assert [oc.magnified(s) for s in (0.25, 0.99, 1.0, 1.01, 9.4)] == [False, False, True, True, True]


def test_the_rubber_band_leaves_a_cell_at_its_edge_toward_the_pointer():
    # A cell centred on (100, 50) that is 40 wide and 20 tall (half sizes 20 and 10).
    assert sc.edge_point((100, 50), (200, 50), 20, 10) == (120.0, 50.0)                # straight right: the right edge
    assert sc.edge_point((100, 50), (100, 0), 20, 10) == (100.0, 40.0)                 # straight up: the top edge
    assert sc.edge_point((100, 50), (140, 70), 20, 10) == (120.0, 60.0)                # the corner, on the diagonal
    assert sc.edge_point((100, 50), (200, 100), 20, 10) == (120.0, 60.0)               # the same slope: 1/5 of the way, the corner
    assert sc.edge_point((100, 50), (110, 55), 20, 10) == (100, 50)                    # pointer inside the cell: nothing to leave
    assert sc.edge_point((100, 50), (100, 50), 20, 10) == (100, 50)
