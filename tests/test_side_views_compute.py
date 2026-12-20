"""Side views' pure half (``review.domain.side_views``): the cuts of a stack, the Z stretch rule, the words.

Every cut is checked against a stack whose every voxel is its own address, so a cut along the wrong axis, a transposed strip
or an off-by-one region reads a different number (CLAUDE.md §7.8: the wrong implementation each assertion rules out is named
beside it)."""

from __future__ import annotations

import numpy as np
import pytest

from review.domain import side_views as sv

DEPTH, H, W = 4, 6, 8


def _address_stack():
    """Voxel ``(z, y, x)`` holds ``100 * z + 10 * y + x`` (x < 10), so each voxel names where it came from."""
    z, y, x = np.indices((DEPTH, H, W))
    return (100 * z + 10 * y + x).astype(np.int32)


# ── the cuts ─────────────────────────────────────────────────────────────────────────────────────────────────────

def test_cut_mode_is_the_row_and_column_through_the_crosshair():
    stack = _address_stack()
    cuts = sv.side_cuts(stack, x=5, y=2, region=sv.whole(W, H), mode=sv.CUT)
    # XZ: planes down, x across, at y = 2. Rules out a cut at x (a transposed XZ) or one taken over a whole axis.
    assert cuts.xz.shape == (DEPTH, W)
    assert cuts.xz.tolist() == [[100 * z + 20 + x for x in range(W)] for z in range(DEPTH)]
    # YZ: y down, the planes across, at x = 5. Rules out the (planes, y) orientation, which would not sit beside XY.
    assert cuts.yz.shape == (H, DEPTH)
    assert cuts.yz.tolist() == [[100 * z + 10 * y + 5 for z in range(DEPTH)] for y in range(H)]


def test_the_cut_covers_the_shown_region_only():
    stack = _address_stack()
    region = sv.Region(2, 6, 1, 5)
    cuts = sv.side_cuts(stack, x=3, y=2, region=region, mode=sv.CUT)
    assert cuts.xz.shape == (DEPTH, 4) and cuts.yz.shape == (4, DEPTH)
    assert cuts.xz[0].tolist() == [22, 23, 24, 25]               # x 2..5 of row y = 2, plane 0
    assert cuts.yz[:, 1].tolist() == [113, 123, 133, 143]        # y 1..4 of column x = 3, plane 1


def test_max_mode_is_the_brightest_value_over_the_region_not_the_row_through_the_crosshair():
    stack = _address_stack()
    region = sv.Region(2, 6, 1, 5)
    cuts = sv.side_cuts(stack, x=3, y=2, region=region, mode=sv.MAX)
    # XZ: the maximum along y (rows 1..4) of each (plane, x): the largest y is 4. A cut at y = 2 would read 2 instead of 4.
    assert cuts.xz.tolist() == [[100 * z + 40 + x for x in range(2, 6)] for z in range(DEPTH)]
    # YZ: the maximum along x (columns 2..5) of each (y, plane): the largest x is 5 (not the crosshair's 3).
    assert cuts.yz.tolist() == [[100 * z + 10 * y + 5 for z in range(DEPTH)] for y in range(1, 5)]


def test_labels_are_cut_alike_in_cut_mode_and_absent_in_max_mode():
    stack = _address_stack()
    labels = (stack % 7).astype(np.int32)
    cut = sv.side_cuts(stack, 5, 2, sv.whole(W, H), sv.CUT, labels)
    assert np.array_equal(cut.xz_labels, labels[:, 2, :]) and np.array_equal(cut.yz_labels, labels[:, :, 5].T)
    # The maximum of many cells' labels is one picture that outlines no cell, so none is offered.
    assert sv.side_cuts(stack, 5, 2, sv.whole(W, H), sv.MAX, labels).xz_labels is None


def test_a_crosshair_or_region_outside_the_image_is_held_inside_it():
    stack = _address_stack()
    cuts = sv.side_cuts(stack, x=99, y=-4, region=sv.Region(-3, 99, -1, 99), mode=sv.CUT)
    assert (cuts.x, cuts.y) == (W - 1, 0)
    assert cuts.region == sv.whole(W, H)
    assert cuts.xz.shape == (DEPTH, W)


def test_an_unknown_mode_is_refused():
    with pytest.raises(ValueError):
        sv.side_cuts(_address_stack(), 1, 1, sv.whole(W, H), "mean")


def test_the_visible_region_is_centred_on_the_crosshair_and_kept_inside_the_image():
    assert sv.visible_region(2048, 1024, 1.0, (700, 300)) == sv.whole(2048, 1024)
    assert sv.visible_region(2048, 2048, 4.0, (1200, 700)) == sv.Region(944, 1456, 444, 956)
    # Near an edge the region is moved in, not shrunk: a 512 px region stays 512 px.
    assert sv.visible_region(2048, 2048, 4.0, (10, 2040)) == sv.Region(0, 512, 1536, 2048)


def test_cell_centre_reads_pixels_in_2d_and_voxels_in_3d():
    stack = np.zeros((5, 10, 12), np.int32)
    stack[1:4, 2:6, 3:9] = 7                          # planes 1..3, rows 2..5, columns 3..8
    assert sv.cell_centre(stack, 7) == (6, 4, 2)      # the middle of three planes is plane 2
    assert sv.cell_centre(stack[2], 7) == (6, 4, None)
    assert sv.cell_centre(stack, 8) is None


def test_boundaries_are_the_pixels_a_neighbour_disagrees_with_and_can_be_one_cell():
    lab = np.zeros((7, 7), np.int32)
    lab[1:6, 1:6] = 1
    lab[3, 3] = 2
    ring = sv.boundaries(lab)
    assert ring[1, 1] and ring[1, 3] and not ring[2, 2] and ring[3, 3]
    assert not sv.boundaries(lab, only=2)[1, 1] and sv.boundaries(lab, only=2)[3, 3]


# ── the Z stretch (Q161) ─────────────────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("true_px,factor", [(15, 7), (95, 2), (96, 1), (200, 1)])
def test_the_stretch_is_the_smallest_whole_factor_that_reaches_96_px(true_px, factor):
    assert sv.z_stretch(true_px) == factor
    # Rules out always stretching (a strip already 96 or 200 px is left at true scale) and out a rounded-down factor (95 px
    # at ×1 is still under 96).
    assert true_px * sv.z_stretch(true_px) >= sv.MIN_STRIP_PX
    if factor > 1:
        assert true_px * (factor - 1) < sv.MIN_STRIP_PX


def test_the_plan_stretches_a_thin_strip_and_prints_it():
    # 11 planes of 2.0 µm over 0.65 µm pixels: one plane is 3.077 px tall; 1.47 screen px to an image pixel is
    # 11 * 3.077 * 1.47 = 49.7 px at true scale, so ×2 reaches 99.5 px.
    aspect = sv.plane_aspect(0.65, 2.0)
    assert aspect == pytest.approx(2.0 / 0.65)
    plan = sv.plan_stretch(11, aspect, 1.47, 2.0)
    assert (plan.factor, plan.known) == (2, True)
    assert plan.aspect == pytest.approx(2 * aspect)
    assert sv.stretch_lines(plan) == ["Z stretched ×2", "true: 2 µm per plane"]


def test_a_tall_enough_strip_is_at_true_scale_and_says_so():
    plan = sv.plan_stretch(11, sv.plane_aspect(0.65, 2.0), 6.0, 2.0)
    assert plan.factor == 1 and plan.aspect == pytest.approx(2.0 / 0.65)
    assert sv.stretch_lines(plan) == [sv.TRUE_SCALE, "true: 2 µm per plane"]


def test_an_unrecorded_z_step_draws_one_plane_one_pixel_and_says_it_is_unknown():
    for um_px, um_plane in ((0.65, None), (None, 2.0), (0.65, 0.0), (0.65, float("nan"))):
        assert sv.plane_aspect(um_px, um_plane) is None
    plan = sv.plan_stretch(11, None, 1.47, None)
    # Not true scale (that would claim a spacing) and not stretched (that would claim one too).
    assert (plan.aspect, plan.factor, plan.known) == (1.0, 1, False)
    assert sv.stretch_lines(plan) == ["Z spacing unknown: one plane per pixel row"]


def test_a_cut_file_s_plane_gap_scales_the_aspect():
    assert sv.plane_aspect(0.5, 2.0, plane_gap=3) == pytest.approx(12.0)


# ── the words ────────────────────────────────────────────────────────────────────────────────────────────────────

def test_the_status_line_names_the_cut_or_the_region():
    stack = _address_stack()
    cut = sv.side_cuts(stack, 5, 2, sv.whole(W, H), sv.CUT)
    assert sv.status_line(cut) == "Side views cut through x 5, y 2. Click the image to move the cut; , and . change the plane."
    big = sv.SideCuts(cut.xz, cut.yz, None, None, sv.Region(900, 1500, 400, 1000), 1204, 688, sv.MAX)
    assert sv.status_line(big) == ("Side views show the brightest value over x 900–1,500, y 400–1,000. "
                                   "Click the image to move the cut; , and . change the plane.")
    assert sv.status_line(sv.SideCuts(cut.xz, cut.yz, None, None, sv.whole(2048, 2048), 1204, 688, sv.CUT)).startswith(
        "Side views cut through x 1,204, y 688.")


def test_the_readout_has_the_position_and_the_plane():
    assert sv.readout(1204, 688, 6) == ["x 1,204 · y 688", "plane 6"]
    assert sv.readout(1204, 688, None) == ["x 1,204 · y 688"]
