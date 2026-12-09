"""Rows S1 and S3: applying a field-frame's mask edits (``review/domain/mask_edits.py``).

The fixture is a hand-drawn 8 x 10 label image (rows 0-7, columns 0-9); every expected pixel count below was counted
by hand from this picture, never computed with the code under test::

        col  0 1 2 3 4 5 6 7 8 9
    row 0    . . . . . . . . . .
    row 1    . 1 1 1 1 2 2 2 2 .       label 1: rows 1-3, columns 1-4   (12 pixels)
    row 2    . 1 1 1 1 2 2 2 2 .       label 2: rows 1-3, columns 5-8   (12 pixels)
    row 3    . 1 1 1 1 2 2 2 2 .       label 3: rows 5-6, columns 1-2   ( 4 pixels)
    row 4    . . . . . . . . . .
    row 5    . 3 3 . . . . . . .
    row 6    . 3 3 . . . . . . .
    row 7    . . . . . . . . . .
"""

from __future__ import annotations

import numpy as np
import pytest

from review.domain import mask_edits as me
from review.domain.mask_edits import apply_mask_edits

CS = "T2:0a1b2c3d:80"
SHAPE = (8, 10)
A, B, C = "a" * 32, "b" * 32, "c" * 32


def _mask():
    m = np.zeros(SHAPE, dtype=np.int32)
    m[1:4, 1:5] = 1
    m[1:4, 5:9] = 2
    m[5:7, 1:3] = 3
    return m


def _rect(x0, y0, x1, y1):
    return [[x0, y0], [x1, y0], [x1, y1], [x0, y1]]


def _op(kind, ident="a", **keys):
    return {"op": kind, "id": ident * 32, "fov": "001", "timepoint": "T2", "frames": {"T2": CS},
            "source": "all-well", **keys}


def _count(mask, label):
    return int((mask == label).sum())


# --- rasterisation ----------------------------------------------------------------------------------------


def test_a_rectangle_on_integer_vertices_covers_exactly_the_pixels_between_them():
    got = me.rasterise_polygon(_rect(1, 1, 5, 4), SHAPE)
    want = np.zeros(SHAPE, dtype=bool)
    want[1:4, 1:5] = True  # rows 1..3, columns 1..4 = 3 x 4 = 12 pixels
    assert got.sum() == 12
    assert np.array_equal(got, want)


def test_a_triangle_covers_the_pixels_whose_centres_are_inside_it():
    # vertices (0,0) (4,0) (0,4): a centre (c + .5, r + .5) is inside when c + r + 1 < 4, i.e. 3 + 2 + 1 pixels,
    # and the centre on the hypotenuse (row 0, column 3: 3.5 + 0.5 = 4) is outside
    got = me.rasterise_polygon([[0, 0], [4, 0], [0, 4]], (5, 5)).astype(int)
    assert got.tolist() == [[1, 1, 1, 0, 0], [1, 1, 0, 0, 0], [1, 0, 0, 0, 0], [0, 0, 0, 0, 0], [0, 0, 0, 0, 0]]


def test_a_self_crossing_polygon_is_filled_by_the_even_odd_rule():
    # a bow tie with its crossing at (2, 2): the left and right triangles are filled, top and bottom are not
    got = me.rasterise_polygon([[0, 0], [4, 4], [4, 0], [0, 4]], (4, 4)).astype(int)
    assert got.tolist() == [[0, 0, 0, 1], [1, 0, 1, 1], [1, 0, 1, 1], [0, 0, 0, 1]]


def test_a_centre_on_a_left_edge_is_inside_and_one_on_a_right_edge_is_outside():
    # x from 1.5 to 3.5: the centres 1.5 and 2.5 are inside, 3.5 sits on the right edge
    got = me.rasterise_polygon(_rect(1.5, 0, 3.5, 2), (3, 5)).astype(int)
    assert got.tolist() == [[0, 1, 1, 0, 0], [0, 1, 1, 0, 0], [0, 0, 0, 0, 0]]


def test_the_part_of_a_polygon_outside_the_frame_is_dropped():
    got = me.rasterise_polygon(_rect(-3, -3, 2, 2), SHAPE)
    assert got.sum() == 4  # rows 0-1, columns 0-1
    assert got[:2, :2].all()


def test_x_runs_along_columns_and_y_along_rows():
    got = me.rasterise_polygon(_rect(6, 2, 9, 3), SHAPE)  # x 6..9, y 2..3: one row, three columns
    assert got.sum() == 3
    assert got[2, 6:9].all()


@pytest.mark.parametrize(
    "bad", [[[0, 0], [1, 1]], [[0, 0], [1, 1], [2]], [[0, 0], [1, 1], [float("nan"), 2]], "abc", None]
)
def test_rasterise_polygon_rejects_what_is_not_a_polygon(bad):
    with pytest.raises(ValueError):
        me.rasterise_polygon(bad, SHAPE)


# --- run-length encoding ----------------------------------------------------------------------------------


def test_the_run_length_encoding_is_start_and_length_over_row_major_indices():
    pixels = np.zeros(SHAPE, dtype=bool)
    pixels[6, 4:9] = True  # flat 6 * 10 + 4 = 64, five pixels
    pixels[7, 0] = True  # flat 70
    assert me.encode_rle(pixels) == [64, 5, 70, 1]
    assert np.array_equal(me.decode_rle([64, 5, 70, 1], SHAPE), pixels)


def test_a_run_that_wraps_a_row_is_one_run():
    pixels = np.zeros(SHAPE, dtype=bool)
    pixels[1, 8:] = True
    pixels[2, :2] = True  # flat 18..21 is one run of four
    assert me.encode_rle(pixels) == [18, 4]


def test_an_empty_image_encodes_to_an_empty_list_and_back():
    assert me.encode_rle(np.zeros(SHAPE, dtype=bool)) == []
    assert not me.decode_rle([], SHAPE).any()


@pytest.mark.parametrize("bad", [[1], [5, 3, 6, 1], [3, 0], [-1, 2], [79, 2], [1.5, 2], "ab", None, [0, 2, 1, 2]])
def test_decode_rle_refuses_an_invalid_encoding(bad):
    assert me.decode_rle(bad, SHAPE) is None


# --- the five kinds ---------------------------------------------------------------------------------------


def test_add_fills_the_polygon_with_the_new_label():
    ops = [_op("add", label=4, polygon=_rect(6, 5, 9, 7))]  # rows 5-6, columns 6-8: 6 pixels
    out, rep = apply_mask_edits(_mask(), ops, CS)
    assert _count(out, 4) == 6 and out[5:7, 6:9].tolist() == [[4, 4, 4], [4, 4, 4]]
    assert (_count(out, 1), _count(out, 2), _count(out, 3)) == (12, 12, 4)
    assert rep.applied == (A,) and rep.created == {4} and rep.reshaped == frozenset() and rep.removed == frozenset()
    assert rep.effects == (me.OpEffect(A, (4,), (), ()),)


def test_a_polygon_takes_the_pixels_it_overlaps_from_the_cells_under_it():
    # rows 2-3, columns 3-6: 8 pixels, 4 of them label 1's (columns 3-4) and 4 label 2's (columns 5-6)
    ops = [_op("add", label=4, polygon=_rect(3, 2, 7, 4))]
    out, rep = apply_mask_edits(_mask(), ops, CS)
    assert (_count(out, 4), _count(out, 1), _count(out, 2)) == (8, 8, 8)
    assert out[2:4, 3:7].tolist() == [[4] * 4, [4] * 4]
    assert out[1, 1:9].tolist() == [1, 1, 1, 1, 2, 2, 2, 2]  # row 1 untouched
    assert rep.created == {4} and rep.reshaped == {1, 2} and rep.removed == frozenset() and rep.emptied == ()
    assert rep.effects[0] == me.OpEffect(A, (4,), (1, 2), ())


def test_a_cell_left_with_no_pixel_is_removed_and_reported_as_emptied_by_the_operation():
    ops = [_op("add", "b", label=9, polygon=_rect(0, 5, 4, 7))]  # rows 5-6, columns 0-3 covers all of label 3
    out, rep = apply_mask_edits(_mask(), ops, CS)
    assert _count(out, 3) == 0 and _count(out, 9) == 8
    assert rep.emptied == ((3, B),)
    assert rep.removed == {3} and rep.created == {9}
    assert rep.effects[0] == me.OpEffect(B, (9,), (), (3,))


def test_add_with_a_label_already_in_the_frame_is_refused_and_changes_nothing():
    before = _mask()
    out, rep = apply_mask_edits(before, [_op("add", label=2, polygon=_rect(6, 5, 9, 7))], CS)
    assert np.array_equal(out, before)
    assert rep.applied == () and rep.not_applicable == ((A, me.REASON_LABEL_TAKEN),)


def test_redraw_replaces_the_cells_pixels_with_the_polygon_and_keeps_its_label():
    ops = [_op("redraw", label=1, polygon=_rect(1, 1, 3, 3))]  # rows 1-2, columns 1-2: 4 pixels
    out, rep = apply_mask_edits(_mask(), ops, CS)
    assert _count(out, 1) == 4 and out[1:3, 1:3].tolist() == [[1, 1], [1, 1]]
    assert out[3, 1:5].tolist() == [0, 0, 0, 0]  # the rest of the old cell is background now
    assert rep.reshaped == {1} and rep.created == frozenset() and rep.removed == frozenset()


def test_redraw_over_a_neighbour_takes_its_pixels():
    ops = [_op("redraw", label=1, polygon=_rect(3, 1, 7, 3))]  # rows 1-2, columns 3-6: 8 pixels, 4 of them label 2's
    out, rep = apply_mask_edits(_mask(), ops, CS)
    assert (_count(out, 1), _count(out, 2)) == (8, 8)
    assert out[1:3, 3:7].tolist() == [[1] * 4, [1] * 4]
    assert out[3, 1:9].tolist() == [0, 0, 0, 0, 2, 2, 2, 2]
    assert rep.reshaped == {1, 2}


def test_redraw_and_delete_of_a_label_not_in_the_frame_are_refused():
    before = _mask()
    for op in (_op("redraw", label=7, polygon=_rect(6, 5, 9, 7)), _op("delete", label=7)):
        out, rep = apply_mask_edits(before, [op], CS)
        assert np.array_equal(out, before)
        assert rep.not_applicable == ((A, me.REASON_NO_LABEL),)


def test_delete_turns_the_cells_pixels_to_background():
    out, rep = apply_mask_edits(_mask(), [_op("delete", label=2)], CS)
    assert _count(out, 2) == 0 and int((out != 0).sum()) == 12 + 4
    assert rep.removed == {2} and rep.effects[0] == me.OpEffect(A, (), (), (2,))


def test_merge_turns_every_listed_cell_into_the_into_label():
    out, rep = apply_mask_edits(_mask(), [_op("merge", labels=[1, 2], into=2)], CS)
    assert _count(out, 2) == 24 and _count(out, 1) == 0 and _count(out, 3) == 4
    assert rep.removed == {1} and rep.reshaped == {2} and rep.created == frozenset()
    assert rep.effects[0] == me.OpEffect(A, (), (2,), (1,), (2,))   # `into` is detached: it starts unlinked (D3)
    assert rep.detached == {2}


def test_a_three_way_merge_removes_two_labels():
    out, rep = apply_mask_edits(_mask(), [_op("merge", labels=[3, 1, 2], into=1)], CS)
    assert _count(out, 1) == 28 and rep.removed == {2, 3} and rep.reshaped == {1} and rep.detached == {1}


def test_a_merged_cell_that_a_later_operation_deletes_is_removed_and_not_detached():
    ops = [_op("merge", "a", labels=[1, 2], into=2), _op("delete", "b", label=2)]
    _out, rep = apply_mask_edits(_mask(), ops, CS)
    assert rep.removed == {1, 2} and rep.detached == frozenset()


@pytest.mark.parametrize(
    "keys, reason",
    [
        ({"labels": [1], "into": 1}, me.REASON_BAD_MERGE),
        ({"labels": [1, 1], "into": 1}, me.REASON_BAD_MERGE),
        ({"labels": [1, 2], "into": 3}, me.REASON_BAD_MERGE),
        ({"labels": [1, 7], "into": 1}, me.REASON_NO_LABEL),
        ({"labels": 1, "into": 1}, me.REASON_MALFORMED),
        ({"labels": [1, "2"], "into": 1}, me.REASON_MALFORMED),
    ],
)
def test_a_merge_that_cannot_apply_is_refused_with_its_reason_and_changes_nothing(keys, reason):
    before = _mask()
    out, rep = apply_mask_edits(before, [_op("merge", **keys)], CS)
    assert np.array_equal(out, before)
    assert rep.not_applicable == ((A, reason),)


def test_paint_sets_the_cell_to_exactly_the_encoded_pixels_and_creates_the_label():
    ops = [_op("paint", label=5, rle=[64, 5, 70, 1])]  # row 6 columns 4-8 and row 7 column 0
    out, rep = apply_mask_edits(_mask(), ops, CS)
    assert _count(out, 5) == 6
    assert out[6, 4:9].tolist() == [5] * 5 and out[7, 0] == 5
    assert rep.created == {5} and rep.effects[0] == me.OpEffect(A, (5,), (), ())


def test_paint_of_an_existing_cell_replaces_it_and_takes_what_it_covers():
    # label 1 becomes row 1 columns 1-2 (flat 11, length 2) plus row 1 column 5 (flat 15, one pixel of label 2's)
    out, rep = apply_mask_edits(_mask(), [_op("paint", label=1, rle=[11, 2, 15, 1])], CS)
    assert _count(out, 1) == 3 and out[1, 1:3].tolist() == [1, 1] and out[1, 5] == 1
    assert _count(out, 2) == 11
    assert rep.reshaped == {1, 2} and rep.created == frozenset() and rep.removed == frozenset()


@pytest.mark.parametrize("bad", [[5, 3, 6, 1], [79, 2], [3, 0], [1], "x"])
def test_paint_with_an_invalid_encoding_is_refused_as_malformed(bad):
    before = _mask()
    out, rep = apply_mask_edits(before, [_op("paint", label=5, rle=bad)], CS)
    assert np.array_equal(out, before) and rep.not_applicable == ((A, me.REASON_MALFORMED),)


def test_paint_of_no_pixel_is_refused_not_a_silent_delete():
    before = _mask()
    out, rep = apply_mask_edits(before, [_op("paint", label=1, rle=[])], CS)
    assert np.array_equal(out, before) and rep.not_applicable == ((A, me.REASON_NO_PIXELS),)


# --- refusals ---------------------------------------------------------------------------------------------


def test_a_polygon_with_no_pixel_in_the_frame_is_refused():
    before = _mask()
    for polygon in (_rect(20, 20, 30, 30), _rect(1.1, 1.1, 1.4, 1.4)):  # outside, and between two pixel centres
        out, rep = apply_mask_edits(before, [_op("add", label=4, polygon=polygon)], CS)
        assert np.array_equal(out, before) and rep.not_applicable == ((A, me.REASON_NO_PIXELS),)


def _without(op, key):
    return {k: v for k, v in op.items() if k != key}


@pytest.mark.parametrize(
    "op",
    [
        _op("add", label=4, polygon=[[1, 1], [3, 3]]),
        _op("add", label=0, polygon=_rect(6, 5, 9, 7)),
        _op("add", label=True, polygon=_rect(6, 5, 9, 7)),
        _op("add", label="4", polygon=_rect(6, 5, 9, 7)),
        _op("add", label=2**31, polygon=_rect(6, 5, 9, 7)),
        _op("delete", label=-1),
        _without(_op("delete", label=1), "frames"),
        _without(_op("delete", label=1), "timepoint"),
        _without(_op("add", polygon=_rect(6, 5, 9, 7)), "label"),
    ],
)
def test_a_malformed_operation_is_refused_and_changes_nothing(op):
    before = _mask()
    out, rep = apply_mask_edits(before, [op], CS)
    assert np.array_equal(out, before)
    assert rep.applied == () and rep.not_applicable == ((A, me.REASON_MALFORMED),)


def test_a_label_larger_than_the_masks_dtype_is_refused():
    before = _mask().astype(np.uint8)
    out, rep = apply_mask_edits(before, [_op("add", label=300, polygon=_rect(6, 5, 9, 7))], CS)
    assert np.array_equal(out, before) and rep.not_applicable == ((A, me.REASON_MALFORMED),)


def test_an_unknown_kind_is_reported_as_unknown_and_changes_nothing():
    before = _mask()
    out, rep = apply_mask_edits(before, [_op("dilate", label=1)], CS)
    assert np.array_equal(out, before) and rep.unknown == (A,) and rep.applied == ()


def test_an_operation_made_on_another_frame_is_stale_and_changes_nothing():
    before = _mask()
    stale = _op("delete", label=1)
    stale["frames"] = {"T2": "T2:ffffffff:80"}
    elsewhere = _op("delete", "b", label=1)
    elsewhere["frames"] = {"T9": CS}  # names no checksum for this frame's timepoint
    out, rep = apply_mask_edits(before, [stale, elsewhere], CS)
    assert np.array_equal(out, before) and rep.stale == (A, B) and rep.applied == ()


def test_with_no_archive_checksum_no_operation_is_stale():
    stale = _op("delete", label=1)
    stale["frames"] = {"T2": "T2:ffffffff:80"}
    out, rep = apply_mask_edits(_mask(), [stale], None)
    assert rep.applied == (A,) and rep.stale == () and _count(out, 1) == 0


def test_an_operation_with_no_id_is_reported_by_its_index():
    op = _without(_op("delete", label=1), "id")
    _, rep = apply_mask_edits(_mask(), [_op("dilate"), op], CS)
    assert rep.unknown == (A,) and rep.applied == ("#1",)


def test_a_refused_operation_does_not_stop_the_ones_after_it():
    ops = [_op("delete", "a", label=7), _op("delete", "b", label=2)]
    out, rep = apply_mask_edits(_mask(), ops, CS)
    assert rep.applied == (B,) and rep.not_applicable == ((A, me.REASON_NO_LABEL),) and _count(out, 2) == 0


# --- order, purity ----------------------------------------------------------------------------------------


def test_order_is_meaning_delete_then_redraw_refuses_the_redraw_and_the_reverse_applies_both():
    delete = _op("delete", "a", label=1)
    redraw = _op("redraw", "b", label=1, polygon=_rect(1, 1, 3, 3))
    first, rep1 = apply_mask_edits(_mask(), [delete, redraw], CS)
    second, rep2 = apply_mask_edits(_mask(), [redraw, delete], CS)
    assert rep1.applied == (A,) and rep1.not_applicable == ((B, me.REASON_NO_LABEL),)
    assert rep2.applied == (B, A) and rep2.not_applicable == ()
    assert _count(first, 1) == 0 and _count(second, 1) == 0


def test_order_is_meaning_the_later_of_two_overlapping_shapes_owns_the_overlap():
    a = _op("paint", "a", label=4, rle=[64, 5])  # row 6, columns 4-8 (flat 64..68)
    b = _op("paint", "b", label=5, rle=[66, 5])  # flat 66..70: row 6 columns 6-9 and row 7 column 0
    ab, _ = apply_mask_edits(_mask(), [a, b], CS)
    ba, _ = apply_mask_edits(_mask(), [b, a], CS)
    # the overlap is flat 66..68, row 6 columns 6-8
    assert ab[6, 4:9].tolist() == [4, 4, 5, 5, 5] and (_count(ab, 4), _count(ab, 5)) == (2, 5)
    assert ba[6, 4:9].tolist() == [4, 4, 4, 4, 4] and (_count(ba, 4), _count(ba, 5)) == (5, 2)


def test_a_cell_added_and_erased_again_is_in_the_effects_but_in_no_net_set():
    ops = [_op("add", "a", label=4, polygon=_rect(6, 5, 9, 7)), _op("delete", "b", label=4)]
    out, rep = apply_mask_edits(_mask(), ops, CS)
    assert np.array_equal(out, _mask())
    assert rep.created == frozenset() and rep.removed == frozenset() and rep.reshaped == frozenset()
    assert [e.created for e in rep.effects] == [(4,), ()] and [e.removed for e in rep.effects] == [(), (4,)]


def test_a_later_operation_can_address_a_cell_an_earlier_one_created():
    ops = [_op("add", "a", label=4, polygon=_rect(6, 5, 9, 7)), _op("merge", "b", labels=[3, 4], into=3)]
    out, rep = apply_mask_edits(_mask(), ops, CS)
    assert _count(out, 3) == 10 and _count(out, 4) == 0
    assert rep.created == frozenset() and rep.removed == frozenset() and rep.reshaped == {3}


def test_the_input_is_never_mutated_and_the_result_keeps_its_dtype_and_shape():
    for dtype in (np.int32, np.uint16):
        before = _mask().astype(dtype)
        keep = before.copy()
        ops = [_op("add", "a", label=4, polygon=_rect(3, 2, 7, 4)), _op("delete", "b", label=3),
               _op("merge", "c", labels=[1, 2], into=1)]
        out, _ = apply_mask_edits(before, ops, CS)
        assert np.array_equal(before, keep) and out is not before
        assert out.dtype == dtype and out.shape == SHAPE
    out, _ = apply_mask_edits(before, [], CS)
    assert out is not before and np.array_equal(out, before)


def test_the_operations_are_not_mutated():
    op = _op("add", label=4, polygon=_rect(3, 2, 7, 4))
    snapshot = repr(sorted(op.items()))
    apply_mask_edits(_mask(), [op], CS)
    assert repr(sorted(op.items())) == snapshot


# --- minting labels (row S3) ------------------------------------------------------------------------------


def test_the_next_label_is_one_more_than_the_original_frames_largest():
    assert me.next_label(_mask(), [], "001", "T2") == 4
    assert me.next_label(np.zeros(SHAPE, dtype=np.int32), [], "001", "T2") == 1


def test_a_label_an_operation_minted_is_taken_even_after_its_cell_was_erased():
    ops = [_op("add", "a", label=4, polygon=_rect(6, 5, 9, 7)), _op("delete", "b", label=4)]
    assert me.next_label(_mask(), ops, "001", "T2") == 5  # the effective frame has no 4 any more, the file still names it
    ops.append(_op("add", "c", label=5, polygon=_rect(6, 5, 9, 7)))
    assert me.next_label(_mask(), ops, "001", "T2") == 6


def test_a_label_a_refused_or_stale_operation_names_is_not_handed_out_again():
    stale = _op("add", "a", label=9, polygon=_rect(6, 5, 9, 7))
    stale["frames"] = {"T2": "T2:ffffffff:80"}
    assert me.next_label(_mask(), [stale], "001", "T2") == 10


def test_another_field_or_frames_operations_do_not_count():
    elsewhere = _op("add", "a", label=50, polygon=_rect(6, 5, 9, 7))
    elsewhere["fov"] = "002"
    later = _op("add", "b", label=60, polygon=_rect(6, 5, 9, 7))
    later["timepoint"] = "T3"
    assert me.next_label(_mask(), [elsewhere, later], "001", "T2") == 4
    assert me.next_label(_mask(), [elsewhere, later], "002", "T2") == 51


def test_merge_and_paint_labels_count_too():
    ops = [_op("merge", "a", labels=[1, 20], into=20), _op("paint", "b", label=30, rle=[0, 1])]
    assert me.minted_labels(ops, "001", "T2") == {1, 20, 30}
    assert me.next_label(_mask(), ops, "001", "T2") == 31
