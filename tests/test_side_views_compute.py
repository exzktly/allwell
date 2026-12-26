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


def test_cell_centre_is_the_apps_centroid_of_the_cell_in_2d_and_3d():
    from pipeline.zstack_cells import cell_centroids_3d

    stack = np.zeros((5, 10, 12), np.int32)
    stack[1:4, 2:6, 3:9] = 7                          # planes 1..3, rows 2..5, columns 3..8
    assert sv.cell_centre(stack, 7) == (6, 4)         # the mean of the voxels' x (3..8 -> 5.5, rounded to 6) and y (2..5 -> 3.5 -> 4)
    assert sv.cell_centre(stack[2], 7) == (6, 4)
    assert sv.cell_centre(stack, 8) is None
    # An L-shaped cell: its centroid is the mean of its pixels, not the middle of its bounding box (3, 3).
    shape = np.zeros((8, 8), np.int32)
    shape[0:7, 0] = 3
    shape[6, 0:7] = 3
    z, y, x = cell_centroids_3d(shape[None], np.array([3]))[0]
    assert sv.cell_centre(shape, 3) == (int(round(x)), int(round(y))) and sv.cell_centre(shape, 3) != (3, 3)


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
    assert sv.stretch_lines(plan, 0.65) == ["Z stretched ×2", "true: 2.0 µm per plane"]


def test_a_tall_enough_strip_is_at_true_scale_and_says_so():
    plan = sv.plan_stretch(11, sv.plane_aspect(0.65, 2.0), 6.0, 2.0)
    assert plan.factor == 1 and plan.aspect == pytest.approx(2.0 / 0.65)
    assert sv.stretch_lines(plan, 0.65) == [sv.TRUE_SCALE, "true: 2.0 µm per plane"]


def test_an_unrecorded_z_step_draws_one_plane_one_pixel_and_says_it_is_unknown():
    for um_px, um_plane in ((0.65, None), (None, 2.0), (0.65, 0.0), (0.65, float("nan"))):
        assert sv.plane_aspect(um_px, um_plane) is None
    plan = sv.plan_stretch(11, None, 1.47, None)
    # One plane is one image pixel tall, stretched by the same 96 px rule (11 planes at 1.47 px is 16 px: ×6), and said to be a guess.
    assert (plan.aspect, plan.factor, plan.known) == (6.0, 6, False)
    assert sv.stretch_lines(plan, 0.65) == ["Z spacing unknown: planes drawn ×6"]
    # Neither size recorded: the line names both (one rule for the strips and the 3-D view, ``side_views.unknown_scale_head``).
    for um_px in (None, 0.0, float("nan")):
        assert sv.stretch_lines(plan, um_px) == ["Pixel size and Z spacing unknown: planes drawn ×6"]


def test_a_recorded_step_with_no_pixel_size_names_the_pixel_size_and_prints_the_step():
    plan = sv.plan_stretch(11, None, 1.47, 2.0)                 # the aspect is unknown (no pixel size); the step is recorded
    assert sv.stretch_lines(plan, None) == ["Pixel size unknown: planes drawn ×6", "true: 2.0 µm per plane"]


def test_a_cut_file_s_plane_gap_scales_the_aspect():
    assert sv.plane_aspect(0.5, 2.0, plane_gap=3) == pytest.approx(12.0)


# ── the words ────────────────────────────────────────────────────────────────────────────────────────────────────

def test_the_status_line_names_the_cut_or_the_region():
    stack = _address_stack()
    cut = sv.side_cuts(stack, 5, 2, sv.whole(W, H), sv.CUT)
    # the cut is 0-based column 5, row 2; it is printed counting from 1, as Max mode prints its ranges
    assert sv.status_line(cut) == "Side views cut through x 6, y 3. Click the image to move the cut; , and . change the plane."
    big = sv.SideCuts(cut.xz, cut.yz, None, None, sv.Region(900, 1500, 400, 1000), 1204, 688, sv.MAX)
    # Inclusive ranges counted from 1 (columns 900 to 1,499 are x 901–1,500), and no click sentence: a click does not cut here.
    assert sv.status_line(big) == "Side views show the brightest value over x 901–1,500, y 401–1,000."
    assert sv.status_line(sv.SideCuts(cut.xz, cut.yz, None, None, sv.whole(48, 40), 1, 1, sv.MAX)) == (
        "Side views show the brightest value over x 1–48, y 1–40.")
    assert sv.status_line(sv.SideCuts(cut.xz, cut.yz, None, None, sv.whole(2048, 2048), 1204, 688, sv.CUT)).startswith(
        "Side views cut through x 1,205, y 689.")


def test_the_spacing_is_printed_to_three_significant_figures_and_never_as_zero():
    # one decimal printed a 0.25 µm step as 0.2 and a 0.04 µm step as 0.0, a spacing that reads as none
    lines = lambda um: sv.stretch_lines(sv.StretchPlan(1.0, 1, True, um), 1.0)[1]
    assert [lines(um) for um in (0.25, 0.15, 0.04, 2.0, 3.08)] == [
        "true: 0.25 µm per plane", "true: 0.15 µm per plane", "true: 0.04 µm per plane", "true: 2.0 µm per plane",
        "true: 3.08 µm per plane"]


def test_the_readout_has_the_position_and_the_plane():
    assert sv.readout(1204, 688, 6) == ["x 1,205 · y 689", "plane 6"]               # 0-based indices, printed from 1
    assert sv.readout(1204, 688, None) == ["x 1,205 · y 689"]
    assert sv.readout(0, 0, None) == ["x 1 · y 1"]


def test_an_unevenly_cut_dataset_is_refused_in_the_apps_plane_list_words_and_an_even_one_is_not():
    assert sv.uneven_planes((2, 4, 7)) == "Side views need evenly spaced planes; this dataset keeps planes 3, 5, 8."
    assert sv.uneven_planes((0, 2, 4)) == "" and sv.uneven_planes((1, 2, 3)) == ""      # one spacing describes them
    assert sv.uneven_planes(None) == "" and sv.uneven_planes((3,)) == ""                 # no cut, or one plane


def test_the_missing_states_have_the_approved_words():
    assert (sv.READING, sv.UNREADABLE, sv.MISMATCH) == (
        "Reading the stack…", "This field's stack could not be read.", "The stack does not match the image shown.")


# ── the one Gaussian flat-field of a stack (Q209) ─────────────────────────────────────────────────────────────────

def _uneven_stack(seed=3, shape=(11, 96, 120)):
    """Planes of random uint16 values, each scaled by its own gradient, so no plane's field is another's or the mean's."""
    rng = np.random.default_rng(seed)
    ramp = np.linspace(0.6, 1.4, shape[2])
    planes = [rng.integers(20000, 40000, size=shape[1:]) * ramp ** (k + 1) for k in range(shape[0])]
    return np.clip(np.stack(planes), 0, 65535).astype(np.uint16)


@pytest.mark.parametrize("pages", [None, (2, 3, 4, 5, 6, 7, 8)], ids=["every page", "pages 3 to 9"])
def test_a_stack_s_gaussian_field_is_the_run_s_to_the_byte(pages):
    # Oracle: the run's own estimate (``pipeline.zstack_volume._gaussian_fields``) on the run's float32 stack of the considered
    # planes. Wrong implementations: each plane's own field, the middle plane's, every page under a range. (A float64 mean is not
    # one: a uint16 stack's sum is a whole number float32 holds exactly below 256 planes, so only the one division rounds.)
    import pipeline.flatfield as ffc
    from pipeline.zstack_volume import _gaussian_fields

    stack = _uneven_stack()
    chosen = list(range(len(stack))) if pages is None else list(pages)
    run = _gaussian_fields("g", [], stack[chosen].astype(np.float32), [])["g"]
    got = sv.gaussian_field(stack, pages)
    assert got.dtype == run.dtype and np.array_equal(got, run)
    assert not np.allclose(ffc.estimate_gaussian_flatfield(stack[5].astype(np.float32)), run, rtol=1e-3)
    divided = sv.flatfielded(stack, None, True, pages)
    assert all(np.array_equal(divided[k], ffc.apply_flatfield(stack[k].astype(np.float32), run)) for k in range(len(stack)))


def test_the_pages_a_stack_s_field_is_averaged_over_are_the_run_s_considered_planes():
    # A whole-volume run of planes 3 to 9 with a stride of 2 on a member holding acquisition planes 0, 2, 4, …, 20.
    held = tuple(range(0, 22, 2))
    assert sv.considered_pages({"handling": "volume", "range_index": [4, 16]}, held) == (2, 3, 4, 5, 6, 7, 8)
    assert sv.considered_pages({"handling": "volume"}, tuple(range(5))) == (0, 1, 2, 3, 4)
    assert sv.considered_pages(None, tuple(range(3))) == (0, 1, 2)
    with pytest.raises(ValueError):
        sv.considered_pages({"handling": "volume", "range_index": [0, 30]}, tuple(range(5)))


def test_a_zero_plane_spacing_is_never_printed_as_a_true_spacing():
    """A spacing of 0.0 is read as no spacing by the head (``unknown_scale_head``), so the line beneath it must not print
    "true: 0 µm per plane", a spacing that reads as none on the line that exists to state one. Wrong implementation: printing
    whatever is not ``None``."""
    from review.domain import side_views as sv

    assert sv.stretch_lines(sv.StretchPlan(1.0, 1, False, 0.0), 0.0) == ["Pixel size and Z spacing unknown: planes drawn ×1"]
    assert sv.stretch_lines(sv.StretchPlan(1.0, 1, False, 2.0), None) == ["Pixel size unknown: planes drawn ×1",
                                                                           "true: 2.0 µm per plane"]
