"""Plane linking: the 2-D masks of consecutive planes become 3-D objects by overlap (tracker row V1b).

Every fixture is built so that the right and the wrong answer differ: the merge and the split give a different id to the
survivor than a rule that lets every cell take its best partner, and the ties are built to the pixel.
"""
from __future__ import annotations

import numpy as np
import pytest

from pipeline.zstack_link import link_planes


def _rect(shape, rows, cols, label):
    plane = np.zeros(shape, dtype=np.int32)
    plane[rows[0]:rows[1], cols[0]:cols[1]] = label
    return plane


def _put(plane, rows, cols, label):
    plane[rows[0]:rows[1], cols[0]:cols[1]] = label
    return plane


def _iou(a, b):
    return float((a & b).sum() / (a | b).sum())


def test_one_cell_through_three_planes_is_one_object():
    disc = np.zeros((40, 40), dtype=np.int32)
    yy, xx = np.mgrid[:40, :40]
    disc[(yy - 20) ** 2 + (xx - 20) ** 2 < 100] = 7          # a label of 7 on every plane, 3 and 9 on two others
    planes = [disc, np.where(disc > 0, 3, 0), np.where(disc > 0, 9, 0)]
    out = link_planes(planes)
    for k in range(3):
        assert np.array_equal(out[k], (disc > 0).astype(np.int32)), f"plane {k} is not the one object with id 1"


def test_iou_below_threshold_starts_a_new_object():
    shape = (30, 40)
    # Two squares side by side on plane 0 (labels 1 and 2); on plane 1 the left one moves 4 columns, the right one 3.
    first = _put(_rect(shape, (0, 10), (0, 10), 1), (0, 10), (20, 30), 2)
    second = _put(_rect(shape, (0, 10), (4, 14), 5), (0, 10), (23, 33), 6)
    left = _iou(first == 1, second == 5)
    right = _iou(first == 2, second == 6)
    assert left < 0.5 <= right, (left, right)                 # the fixture straddles the threshold, measured here
    out = link_planes([first, second])
    assert set(np.unique(out[0])) == {0, 1, 2}
    assert np.unique(out[1][second == 6]).tolist() == [2], "the overlap above the threshold keeps its id"
    assert np.unique(out[1][second == 5]).tolist() == [3], "the overlap below the threshold is a new object"


def test_a_pair_exactly_at_min_iou_is_linked_and_one_just_above_it_is_not():
    shape = (20, 30)
    first = _rect(shape, (0, 10), (0, 10), 1)
    second = _rect(shape, (0, 10), (3, 13), 1)
    value = _iou(first > 0, second > 0)
    assert np.array_equal(np.unique(link_planes([first, second], min_iou=value)[1]), [0, 1])
    assert np.array_equal(np.unique(link_planes([first, second], min_iou=value + 1e-9)[1]), [0, 2])


def test_greedy_one_to_one_takes_the_larger_iou_on_a_merge():
    shape = (20, 40)
    # Plane 0: A (label 1, columns 0-9) and B (label 2, columns 10-24). Plane 1: one cell C over columns 1-24, which
    # overlaps B far more than A.
    first = _put(_rect(shape, (0, 10), (0, 10), 1), (0, 10), (10, 25), 2)
    second = _rect(shape, (0, 10), (1, 25), 4)
    assert _iou(first == 2, second == 4) > _iou(first == 1, second == 4) >= 0.3    # both are links the threshold allows
    out = link_planes([first, second], min_iou=0.3)
    assert out[0][0, 0] == 1 and out[0][0, 12] == 2
    assert np.unique(out[1][second == 4]).tolist() == [2], (
        "the merged cell takes the id of the plane-0 cell it overlaps most (2), and the other (1) ends there")
    assert 1 not in out[1]


def test_greedy_one_to_one_takes_the_larger_iou_on_a_split():
    shape = (20, 40)
    # Plane 0: one cell S (label 1). Plane 1: S1 (label 6, the larger piece) and S2 (label 2, the smaller).
    first = _rect(shape, (0, 10), (0, 20), 1)
    second = _put(_rect(shape, (0, 10), (0, 14), 6), (0, 10), (14, 20), 2)
    assert _iou(first == 1, second == 6) > _iou(first == 1, second == 2) >= 0.3
    out = link_planes([first, second], min_iou=0.3)
    assert np.unique(out[1][second == 6]).tolist() == [1], "the larger piece keeps the cell's id even with the higher label"
    assert np.unique(out[1][second == 2]).tolist() == [2], "the smaller piece starts a new object, not a second copy of 1"


def test_ties_break_by_lower_id_then_lower_label():
    shape = (20, 40)
    # A tie on the plane-1 side: one cell X, two cells of equal overlap with it; the lower label (3) takes X's id.
    first = _rect(shape, (0, 10), (0, 20), 1)
    second = _put(_rect(shape, (0, 10), (0, 10), 5), (0, 10), (10, 20), 3)
    assert _iou(first == 1, second == 5) == _iou(first == 1, second == 3)
    out = link_planes([first, second], min_iou=0.4)
    assert np.unique(out[1][second == 3]).tolist() == [1] and np.unique(out[1][second == 5]).tolist() == [2]


def test_a_tie_on_the_earlier_plane_goes_to_the_lower_id_not_the_lower_label():
    """Ids follow labels on plane 0, so a tie built there cannot tell "lower id" from "lower label". On plane 1 the labels
    are reversed: label 9 carries id 1 and label 4 carries id 2, and one cell on plane 2 overlaps both equally."""
    shape = (20, 40)
    zero = _put(_rect(shape, (0, 10), (0, 10), 1), (0, 10), (10, 20), 2)          # ids 1 and 2, left and right
    one = _put(_rect(shape, (0, 10), (0, 10), 9), (0, 10), (10, 20), 4)           # label 9 is id 1, label 4 is id 2
    two = _rect(shape, (0, 10), (0, 20), 1)
    assert _iou(one == 9, two == 1) == _iou(one == 4, two == 1)
    out = link_planes([zero, one, two], min_iou=0.4)
    assert [int(out[1][0, 0]), int(out[1][0, 10])] == [1, 2], "the premise: the higher label carries the lower id"
    assert np.unique(out[2][two == 1]).tolist() == [1], "the cell takes id 1 (label 9 on plane 1), not id 2 (label 4)"


def test_a_tie_is_settled_by_the_labels_and_not_by_where_the_cells_sit():
    shape = (20, 40)
    first = _rect(shape, (0, 10), (0, 20), 1)
    second = _put(_rect(shape, (0, 10), (0, 10), 5), (0, 10), (10, 20), 3)
    plain = link_planes([first, second], min_iou=0.4)
    for flip in (np.fliplr, np.flipud):
        flipped = link_planes([flip(first), flip(second)], min_iou=0.4)
        assert np.array_equal(flipped, np.stack([flip(p) for p in plain])), "the winner of a tie moved with the picture"


def test_no_gap_bridging():
    disc = _rect((20, 20), (5, 15), (5, 15), 1)
    out = link_planes([disc, np.zeros_like(disc), disc])
    assert np.unique(out[0]).tolist() == [0, 1] and np.unique(out[2]).tolist() == [0, 2]
    assert not out[1].any()


def test_ids_run_from_one_by_first_appearance():
    shape = (20, 40)
    first = _put(_rect(shape, (0, 8), (0, 8), 7), (0, 8), (20, 28), 3)      # label 3 is met first, then 7
    second = _put(_rect(shape, (0, 8), (0, 8), 1), (10, 18), (30, 38), 2)   # a linked cell, and a new one
    out = link_planes([first, second])
    assert out[0][0, 20] == 1 and out[0][0, 0] == 2
    assert out[1][0, 0] == 2 and out[1][12, 32] == 3, "a new object takes the next id after every one seen so far"
    assert out.max() == 3


def test_output_is_int32_zyx():
    planes = [_rect((12, 16), (2, 8), (2, 8), 1)] * 4
    for given in (planes, np.stack(planes), [p.astype(np.uint16) for p in planes]):
        out = link_planes(given)
        assert out.dtype == np.int32 and out.shape == (4, 12, 16)


def test_an_empty_sequence_is_refused_and_empty_planes_stay_background():
    with pytest.raises(ValueError, match="^link_planes needs at least one plane$"):
        link_planes([])
    out = link_planes([np.zeros((5, 6), dtype=np.int32)] * 3)
    assert out.shape == (3, 5, 6) and not out.any()


def test_planes_of_different_shapes_are_refused():
    with pytest.raises(ValueError, match="one shape"):
        link_planes([np.zeros((5, 6), np.int32), np.zeros((5, 7), np.int32)])
