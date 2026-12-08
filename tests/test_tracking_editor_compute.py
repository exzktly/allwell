"""Row U1, the pure half: ``editor_compute`` on hand-counted label images, no widget."""

from __future__ import annotations

import numpy as np

from review.features.tracking import editor_compute as ec
from review.features.tracking import link_state_compute as lsc

#: Two touching cells and one alone, in a 6 x 8 frame.
MASK = np.array([
    [0, 0, 0, 0, 0, 0, 0, 0],
    [0, 1, 1, 1, 2, 2, 2, 0],
    [0, 1, 1, 1, 2, 2, 2, 0],
    [0, 1, 1, 1, 2, 2, 2, 0],
    [0, 0, 0, 0, 0, 0, 0, 0],
    [0, 0, 0, 0, 0, 0, 0, 5],
], dtype=np.int32)


def test_the_boundary_is_each_cells_pixels_with_a_different_neighbour_and_touching_cells_outline_each_other():
    edge = ec.boundary(MASK)
    # cell 1 is 3 x 3: all but its centre pixel; the centre is (2, 2). The column it shares with cell 2 is boundary too.
    assert edge[1:4, 1:4].tolist() == [[True, True, True], [True, False, True], [True, True, True]]
    assert edge[1:4, 4:7].tolist() == [[True, True, True], [True, False, True], [True, True, True]]
    assert edge[5, 7] and int(edge.sum()) == 8 + 8 + 1          # a lone pixel at the frame's edge is a cell and its own outline


def test_each_outline_pixel_takes_the_ink_of_its_cells_state_and_the_rest_is_transparent():
    inks = {lsc.NEITHER: "#112233", lsc.NO_PARENT: "#AA0000", lsc.NO_DAUGHTER: "#00BB00", lsc.BOTH: "#0000CC"}
    rgba = ec.outline_rgba(MASK, {1: lsc.NO_PARENT, 2: lsc.BOTH}, inks.__getitem__)
    assert rgba.shape == (6, 8, 4)
    assert rgba[1, 1].tolist() == [0xAA, 0, 0, 255]                # cell 1's corner
    assert rgba[1, 6].tolist() == [0, 0, 0xCC, 255]                # cell 2's corner
    assert rgba[5, 7].tolist() == [0x11, 0x22, 0x33, 255]          # label 5 has no state: the ordinary ink
    assert rgba[2, 2].tolist() == [0, 0, 0, 0] and rgba[0, 0].tolist() == [0, 0, 0, 0]     # inside a cell, and background


def test_the_centre_of_a_cell_is_its_mean_pixel():
    assert ec.label_centres(MASK) == {1: (2.0, 2.0), 2: (2.0, 5.0), 5: (5.0, 7.0)}
    assert ec.label_centres(np.zeros((3, 3), np.int32)) == {}


def test_an_unlinked_cell_has_no_parent_and_no_daughter_except_at_the_ends_of_its_field():
    bounds = ("00h00m", "05h30m")
    assert ec.unlinked_state("02h00m", bounds) == lsc.BOTH
    assert ec.unlinked_state("00h00m", bounds) == lsc.NO_DAUGHTER       # the first frame cannot lack a parent
    assert ec.unlinked_state("05h30m", bounds) == lsc.NO_PARENT         # the last cannot lack a daughter
    assert ec.unlinked_state("00h00m", None) == lsc.BOTH                # no bounds known: no exemption


def test_cell_states_prefers_the_links_and_falls_back_to_the_unlinked_rule():
    given = {("001", "02h00m", 1): lsc.NO_DAUGHTER}
    got = ec.cell_states(MASK, "001", "02h00m", given, {"001": ("00h00m", "05h30m")})
    assert got == {1: lsc.NO_DAUGHTER, 2: lsc.BOTH, 5: lsc.BOTH}


def test_stepping_is_clamped_and_nothing_to_step_through_is_minus_one():
    assert [ec.stepped(0, -1, 4), ec.stepped(3, 1, 4), ec.stepped(1, 1, 4), ec.stepped(0, 1, 0)] == [0, 3, 2, -1]


def test_a_fields_timepoints_come_from_the_record_else_from_the_links_in_the_records_order():
    record = {"timepoints": ["b", "a", "c"], "fields": {"001": {"timepoints": ["x", "y"]}, "002": {}}}
    assert ec.field_timepoints(record, "001", ["a"]) == ["x", "y"]
    assert ec.field_timepoints(record, "002", ["c", "a", "b", "z"]) == ["b", "a", "c", "z"]
    assert ec.field_timepoints(None, "001", ["b", "a"]) == ["a", "b"]
