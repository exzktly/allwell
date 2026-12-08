"""Rows U2 to U6, the half with no widget: coordinates, the polygon in progress, the preview's words, the history.

Every number is hand-counted on a 6 x 8 frame (6 rows, 8 columns): cell 1 is rows 1-2, columns 1-3 (6 pixels) and cell 2 is
row 4, columns 5-6 (2 pixels).
"""

from __future__ import annotations

import numpy as np

from review.features.tracking import editor_tools_compute as tc


def _frame() -> np.ndarray:
    mask = np.zeros((6, 8), dtype=int)
    mask[1:3, 1:4] = 1
    mask[4, 5:7] = 2
    return mask


def test_a_scene_point_snaps_to_the_nearest_pixel_corner_with_x_along_the_columns():
    assert tc.snap_vertex(30.4, 30.6, 64, 64) == [30, 31]
    assert tc.snap_vertex(3.0, 1.0, 6, 8) == [3, 1]                 # x first: column 3, row 1
    assert tc.snap_vertex(7.9, 5.9, 6, 8) == [8, 6]                 # the far corner of the last pixel is on the frame
    assert tc.snap_vertex(-0.4, -0.4, 6, 8) == [0, 0]
    assert tc.snap_vertex(8.6, 2.0, 6, 8) is None and tc.snap_vertex(2.0, -0.6, 6, 8) is None


def test_the_cell_under_a_scene_point_is_read_by_row_and_column_not_by_corner():
    mask = _frame()
    assert tc.cell_at(mask, 1.0, 1.0) == 1                          # the corner belongs to the pixel to its right and below
    assert tc.cell_at(mask, 3.99, 2.99) == 1 and tc.cell_at(mask, 4.0, 2.0) == 0
    assert tc.cell_at(mask, 5.5, 4.5) == 2 and tc.cell_at(mask, -0.1, 0.0) == 0 and tc.cell_at(mask, 8.0, 0.0) == 0


def test_a_sketch_ignores_a_repeated_point_and_closes_from_three():
    sketch = tc.Sketch()
    assert sketch.add([1, 1]) and not sketch.add([1, 1]) and sketch.add([4, 1])
    assert not sketch.closable()
    sketch.add([4, 3])
    assert sketch.closable() and sketch.vertices == [[1, 1], [4, 1], [4, 3]]
    assert sketch.backspace() and sketch.vertices == [[1, 1], [4, 1]] and not sketch.closable()
    sketch.clear()
    assert not sketch.backspace()


def test_the_pixels_a_polygon_takes_are_counted_per_cell_and_a_cell_it_empties_is_named():
    mask = _frame()
    covered, taken, emptied = tc.pixels_taken(mask, [[0, 0], [5, 0], [5, 3], [0, 3]])   # rows 0-2, columns 0-4
    assert int(covered.sum()) == 15 and taken == {1: 6} and emptied == [1]
    covered, taken, emptied = tc.pixels_taken(mask, [[2, 1], [4, 1], [4, 3], [2, 3]])   # rows 1-2, columns 2-3
    assert int(covered.sum()) == 4 and taken == {1: 4} and emptied == []
    covered, taken, emptied = tc.pixels_taken(mask, [[2, 1], [4, 1], [4, 3], [2, 3]], own=1)
    assert int(covered.sum()) == 4 and taken == {} and emptied == []                  # a redrawn cell does not take from itself


def test_the_preview_says_how_many_pixels_whose_and_which_cells_are_left_empty():
    assert tc.take_words(0, {}, []) == "This shape covers no pixel yet."
    assert tc.take_words(15, {1: 6}, [1]) == (
        "This covers 15 pixels, taking 6 of cell 1. Cell 1 would be left with no pixels and removed.")
    assert tc.take_words(1, {}, []) == "This covers 1 pixel."


def test_a_refusal_names_the_reason_and_says_nothing_was_saved():
    from review.domain.mask_edits import MaskEditReport

    report = MaskEditReport((), (("a" * 32, "the shape covers no pixel of this frame"),), (), (), (), (), frozenset(),
                            frozenset(), frozenset())
    assert tc.refusal_text(report, ["a" * 32]) == "Not saved: The shape covers no pixel of this frame."
    stale = MaskEditReport((), (), ("b" * 32,), (), (), (), frozenset(), frozenset(), frozenset())
    assert tc.refusal_text(stale, ["b" * 32]) == "Not saved: The frame has changed since it was drawn on."
    applied = MaskEditReport(("c" * 32,), (), (), (), (), (), frozenset(), frozenset(), frozenset())
    assert tc.refusal_text(applied, ["c" * 32]) is None


def test_the_history_undoes_in_reverse_order_and_a_new_edit_empties_redo():
    history = tc.History()
    first, second = tc.Entry(tc.MASK, ({"id": "1" * 32},), "A."), tc.Entry(tc.TRACK, ({"id": "2" * 32},), "B.")
    history.saved(first)
    history.saved(second)
    assert history.done[-1] is second and history.undo() is second and history.can_redo()
    history.saved(first)                                            # a new edit
    assert not history.can_redo() and history.done == [first, first]
    assert second.ids == ["2" * 32]


def test_raw_frames_are_missing_when_the_well_zip_is_not_in_the_input_folder(tmp_path):
    assert "no input folder" in tc.raw_frames_reason(None, "A01")
    assert tc.raw_frames_reason(tmp_path, "A01") == f"Drawing and erasing cells needs the raw images: A01.zip is not in {tmp_path}."
    (tmp_path / "A01.zip").write_bytes(b"")
    assert tc.raw_frames_reason(tmp_path, "A01") is None


def test_a_made_operation_carries_a_hex_id_and_the_editors_source():
    op = tc.mask_op("delete", "001", "00h00m", {"00h00m": "x"}, "b" * 32, label=3)
    assert len(op["id"]) == 32 and op["source"] == "all-well" and op["frames"] == {"00h00m": "x"} and op["label"] == 3
    cut = tc.track_op("cut", {}, "b" * 32, cell=["001", "00h00m", 3])
    assert cut["op"] == "cut" and cut["cell"] == ["001", "00h00m", 3] and cut["id"] != op["id"]
