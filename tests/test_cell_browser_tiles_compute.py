"""The Cell Browser's tile composers in numpy: which planes a strip holds, how it is painted, how a side view is stretched.

No Qt and no app. Each test names the wrong implementation it rules out.
"""

from __future__ import annotations

import numpy as np
import pytest

from review.domain import side_views as sv
from review.features.image_browser.cell_browser import tiles_compute as tc


def test_a_strip_holds_the_skipped_plane_between_two_occupied_ones():
    # A cell on planes 3, 4 and 6 of 8: plane 5 is in the strip and skipped, 2 and 7 flank it. Rules out a strip of the occupied
    # planes only (it would hide the very gap the strip exists to show) and a flank marked skipped.
    assert tc.strip_kinds([3, 4, 6], 8) == [(2, tc.FLANK), (3, tc.OCCUPIED), (4, tc.OCCUPIED), (5, tc.SKIPPED),
                                            (6, tc.OCCUPIED), (7, tc.FLANK)]
    assert tc.strip_planes([3, 4, 6], 8) == [2, 3, 4, 5, 6, 7]


def test_a_strip_stops_at_the_ends_of_the_field():
    # Rules out a flank at plane -1 or past the last plane (an index error, or a wrapped plane).
    assert tc.strip_planes([0, 1], 8) == [0, 1, 2]
    assert tc.strip_planes([7], 8) == [6, 7]
    assert tc.strip_planes([0], 1) == [0]
    assert tc.strip_kinds([0], 1) == [(0, tc.OCCUPIED)]
    assert tc.strip_planes([], 8) == []


def test_two_occupied_planes_with_a_gap_of_two_mark_both():
    assert [k for _p, k in tc.strip_kinds([2, 5], 9)] == [tc.FLANK, tc.OCCUPIED, tc.SKIPPED, tc.SKIPPED, tc.OCCUPIED, tc.FLANK]


def test_the_header_names_well_field_cell_and_the_first_and_last_plane_numbers():
    assert tc.strip_header("C04", "F003", 1482, 3, 9) == "C04 · f3 · cell 1,482 · planes 3–9"
    assert tc.strip_header("C04", "003", 7, 1, 2) == "C04 · f3 · cell 7 · planes 1–2"
    assert tc.strip_header("C04", "left", 7, 1, 2) == "C04 · left · cell 7 · planes 1–2"


def _reference_composite(crops_windows_tints, shape):
    """The rule the Centre plane tile had before it was shared, written out here: scale by the window, multiply by the tint, per-pixel max."""
    rgb = np.zeros((*shape, 3), np.float32)
    for crop, (lo, hi), tint in crops_windows_tints:
        norm = np.nan_to_num(np.clip((np.asarray(crop, np.float32) - lo) / (hi - lo), 0.0, 1.0), nan=0.0)
        rgb = np.maximum(rgb, norm[..., None] * np.asarray(tint, np.float32))
    return (np.clip(rgb, 0.0, 1.0) * 255.0).astype(np.uint8)


def test_paint_is_the_centre_tile_rule_byte_for_byte():
    rng = np.random.default_rng(3)
    a, b = rng.integers(0, 4000, (2, 20, 30)).astype(np.float32)
    a[0, 0] = np.nan
    layers = [tc.Layer(a, (100.0, 3000.0), (0.0, 1.0, 0.0)), tc.Layer(b, (0.0, 500.0), (1.0, 0.0, 1.0))]
    assert np.array_equal(tc.paint((20, 30), layers),
                          _reference_composite([(a, (100.0, 3000.0), (0.0, 1.0, 0.0)), (b, (0.0, 500.0), (1.0, 0.0, 1.0))], (20, 30)))


def _volume(values):
    """A strip volume of one square per value, each filled with it."""
    return np.stack([np.full((6, 6), v, np.float32) for v in values])


def test_a_strip_is_windowed_once_so_a_dim_plane_stays_dim():
    # Plane values 10 (a flank), 100 and 100 (occupied). One window over the strip: the flank is darker than the occupied planes.
    # Rules out windowing each square alone, which stretches the dim plane to the same full brightness as the bright ones.
    labels = [None, None, None]
    rgbs = tc.planes_strip_rgb([_volume([10, 100, 100])], ["gfp"], {}, {}, labels, 1, False)
    greens = [int(r[..., 1].max()) for r in rgbs]
    assert greens[1] == greens[2] and greens[0] < greens[1] // 2


def test_a_shared_brightness_window_is_the_same_on_every_square():
    rgbs = tc.planes_strip_rgb([_volume([10, 20, 40])], ["gfp"], {"gfp": (0.0, 100.0)}, {}, [None] * 3, 1, False)
    assert [int(r[..., 1].max()) for r in rgbs] == [25, 51, 102]       # value / 100 of 255, truncated: the planes' own values


def test_the_outline_is_burned_only_on_the_squares_given_a_label_crop():
    # Rules out an outline on a flank or a skipped plane, where the cell has no pixel.
    labels = np.zeros((6, 6), np.int32)
    labels[1:5, 1:5] = 7
    rgbs = tc.planes_strip_rgb([_volume([50, 50])], ["gfp"], {"gfp": (0.0, 100.0)}, {}, [labels, None], 7, True)
    yellow = lambda r: bool(((r[..., 0] == 255) & (r[..., 1] == 255) & (r[..., 2] == 0)).any())  # noqa: E731
    assert yellow(rgbs[0]) and not yellow(rgbs[1])
    plain = tc.planes_strip_rgb([_volume([50, 50])], ["gfp"], {"gfp": (0.0, 100.0)}, {}, [labels, None], 7, False)
    assert not yellow(plain[0]), "Boundaries off draws no outline"


def test_a_channel_that_could_not_be_read_is_left_out_and_none_is_none():
    rgbs = tc.planes_strip_rgb([None, _volume([50])], ["dapi", "gfp"], {"gfp": (0.0, 100.0)},
                                 {"gfp": (0, 255, 0)}, [None], 1, False)
    assert int(rgbs[0][..., 1].max()) == 127 and int(rgbs[0][..., 0].max()) == 0
    assert tc.planes_strip_rgb([None], ["dapi"], {}, {}, [None], 1, False) is None


def test_a_plane_the_member_does_not_hold_draws_black_and_does_not_move_the_window():
    volume = np.stack([np.full((6, 6), np.nan, np.float32), np.arange(36, dtype=np.float32).reshape(6, 6)])
    assert tc.window_over(volume, None) == tc.window_over(volume[1:], None)
    rgbs = tc.planes_strip_rgb([volume], ["gfp"], {}, {}, [None, None], 1, False)
    assert int(rgbs[0].max()) == 0 and int(rgbs[1].max()) > 0


def test_side_view_stretches_z_by_the_shared_rule_and_prints_its_lines():
    # Anisotropy 3.08 over 11 planes at 2 screen px per image px: 11 * 3.08 * 2 = 67.8 px, under the 96 floor, so ×2.
    # Rules out a stretch of 1 (true scale: a strip 68 px thin) and lines worded apart from ``stretch_lines``.
    depth, h, w = 11, 12, 14
    volume = np.zeros((depth, h, w), np.float32)
    labels = np.zeros((depth, h, w), np.int32)
    labels[3:8, 4:8, 5:9] = 1
    volume[labels == 1] = 80
    aspect = sv.plane_aspect(1.0, 3.08)
    tile = tc.side_view_rgb([volume], ["gfp"], {"gfp": (0.0, 100.0)}, {}, labels, 1, 5, aspect, 3.08, 1.0, 2.0, True)
    plan = sv.plan_stretch(depth, aspect, 2.0, 3.08)
    assert plan.factor == 2
    assert tile.lines == tuple(sv.stretch_lines(plan, 1.0)) == ("Z stretched ×2", "true: 3.08 µm per plane")
    assert tile.xy.shape == (h, w, 3)
    assert tile.xz.shape == (round(depth * plan.aspect), w, 3), "one stored plane is aspect px tall, stretch included"


def test_side_view_without_a_recorded_scale_says_so():
    volume = np.ones((4, 8, 8), np.float32)
    labels = np.zeros((4, 8, 8), np.int32)
    labels[1:3, 2:6, 2:6] = 2
    tile = tc.side_view_rgb([volume], ["gfp"], {}, {}, labels, 2, 1, None, None, None, 1.0, False)
    assert tile.lines == (f"{sv.BOTH_UNKNOWN}{tile.plan.factor}",) and not tile.plan.known
    tile = tc.side_view_rgb([volume], ["gfp"], {}, {}, labels, 2, 1, None, None, 0.65, 1.0, False)
    assert tile.lines == (f"{sv.SPACING_UNKNOWN}{tile.plan.factor}",)


def test_side_view_cuts_through_the_cells_centroid_not_the_boxs_middle():
    # The cell sits in the box's top-left; an XZ cut through the box's middle row sees no cell. Rules out cutting the middle.
    volume = np.zeros((3, 20, 20), np.float32)
    labels = np.zeros((3, 20, 20), np.int32)
    labels[:, 2:5, 2:5] = 1
    volume[labels == 1] = 100
    tile = tc.side_view_rgb([volume], ["gfp"], {"gfp": (0.0, 100.0)}, {}, labels, 1, 1, 1.0, 1.0, 1.0, 100.0, False)
    assert int(tile.xz[..., 1].max()) == 255


def test_side_view_cuts_along_the_row_through_the_centroid_not_the_column():
    # A cell tall in Y at the left (rows 2..17, columns 1..3: centroid x 2, y 9) with a bright mark on row 9 at columns 12..15,
    # outside the cell. The XZ cut is the row y = 9, so it holds the mark; a cut taken at row x = 2 (the centroid's coordinates
    # swapped) sees only the cell, and no column-for-row mix-up can give the mark's columns.
    volume = np.zeros((3, 20, 20), np.float32)
    labels = np.zeros((3, 20, 20), np.int32)
    labels[:, 2:17, 1:4] = 1
    volume[labels == 1] = 50
    volume[:, 9, 12:16] = 100
    tile = tc.side_view_rgb([volume], ["gfp"], {"gfp": (0.0, 100.0)}, {}, labels, 1, 1, 1.0, 1.0, 1.0, 100.0, False)
    row = tile.xz[0, :, 1]
    assert [int(v) for v in row[12:16]] == [255] * 4 and int(row[2]) == 127


def test_the_shared_stretch_is_none_when_tiles_disagree():
    assert tc.shared_stretch([("a",), ("a",)]) == ("a",)
    assert tc.shared_stretch([("a",), ("b",)]) == ()
    assert tc.shared_stretch([]) == ()


def test_a_cells_objects_in_its_label_stack_are_its_footprint_its_pages_and_its_slice_on_each():
    # Cell 5 is at x 10-19 on page 1 and x 30-39 rows 4-7 on page 3, and skips page 2: its footprint box spans both, padded,
    # and is neither page's own; cell 2 is one pixel on page 0. Expected boxes are worked out from np.where, not find_objects.
    from review.data.cell_crop import CELL_PAD_PX, StackObjects

    stack = np.zeros((5, 60, 80), np.int32)
    stack[1, 20:30, 10:20] = 5
    stack[3, 4:8, 30:40] = 5
    stack[0, 50, 70] = 2

    def padded(rows, cols):
        return (max(0, rows.min() - CELL_PAD_PX), max(0, cols.min() - CELL_PAD_PX),
                min(60, rows.max() + 1 + CELL_PAD_PX), min(80, cols.max() + 1 + CELL_PAD_PX))

    objects = StackObjects(stack)
    _z, rows, cols = np.where(stack == 5)
    assert objects.footprint_box(5) == padded(rows, cols)
    assert objects.occupied(5) == (1, 3)
    assert objects.on_page(1, 5) == (slice(20, 30), slice(10, 20)) and objects.on_page(2, 5) is None
    assert objects.footprint_box(2) == padded(np.array([50]), np.array([70])) and objects.occupied(2) == (0,)
    assert objects.footprint_box(4) is None and objects.occupied(4) == () and objects.footprint_box(99) is None


def test_a_side_view_of_a_deep_stack_of_thin_planes_draws_every_plane_once_and_prints_the_drawn_stretch():
    # 60 planes of 0.2 µm at 0.65 µm a pixel under a 60 px box: plan_stretch asks only that the strip reach its minimum on screen,
    # which left one plane 0.92 of a row tall, so nearest-row drawing skipped planes 12, 25, 38 and 51 and repeated plane 59
    # under a "×3" that was not the ratio drawn
    from review.domain import side_views as sv
    from review.features.image_browser.cell_browser import tiles_compute as tc

    plan = tc.whole_rows(sv.plan_stretch(60, sv.plane_aspect(0.65, 0.2), 110 / 60, 0.2))
    rows = tc.stretch_rows(np.arange(60)[:, None], plan.aspect)[:, 0]
    assert sorted(set(rows.tolist())) == list(range(60)) and bool(np.all(np.diff(rows) >= 0))
    assert plan.factor == 4 and plan.aspect == pytest.approx(0.2 / 0.65 * 4)       # the factor printed is the one the rows got
    assert sv.stretch_lines(plan, 1.0)[0] == "Z stretched ×4"
