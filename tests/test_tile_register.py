"""Registration, montage and fused crops, checked against tiles rendered from a known array."""

import io
import math

import numpy as np
import pytest

from pipeline.nanowell_lattice import LatticeFit, fit_lattice
from pipeline.tile_register import (
    _AperiodicTiles,
    LATTICE, MIN_PEAK, OVERLAP, RECORDED, STEP_CHAINED, STEP_CONTENT, STEP_STAGE, STEP_TIMEPOINTS, PairConstraint, TileObservation,
    build_montage, correlate_overlap, fused_crop, lattice_phase_constraints, overlap_constraints, register_tiles,
    search_radius_px, shared_bases, solve_placements,
)
from pipeline import nanowell_tiles
from pipeline.io import load_2d_reduced
from pipeline.zstack import ZSpec, write_stack
from tests._nanowell_stack import focus_plane_of, stack_tiles
from tests._nanowell_synth import TilePlan, render_tiles

PITCH, DIAMETER, PX = 172.0, 100.0, 4.3        # um, um, um per pixel: the pitch is 40 px


def _observations(rendered, *, noise=0.3, seed=0, with_fits=True):
    """What detection would hand registration: each tile's visible sites in its own
    coordinates (the truth, plus noise), fitted. Detection itself is a later section."""
    rng = np.random.default_rng(seed)
    extent = rendered.plan.extent_um
    sites = rendered.sites_um
    if rendered.bubble is not None:
        bx, by, radius = rendered.bubble
        sites = sites[np.hypot(sites[:, 0] - bx, sites[:, 1] - by) > radius]
    out = []
    for name, (left, top) in rendered.true_left_top_um.items():
        inside = ((sites[:, 0] > left) & (sites[:, 0] < left + extent[0])
                  & (sites[:, 1] > top) & (sites[:, 1] < top + extent[1]))
        points = sites[inside] - (left, top) + rng.normal(0, noise, (int(inside.sum()), 2))
        fit = fit_lattice(points, expected_pitch=PITCH) if with_fits and len(points) >= 6 else None
        out.append(TileObservation(name, rendered.recorded_left_top_um[name], extent, fit))
    return out


def _error(registration, rendered):
    """Largest disagreement between a tile's solved position error and tile F0's, um.

    Only differences between tiles matter: the whole acquisition may sit anywhere."""
    errors = {s.tile_id: np.subtract((s.left_um, s.top_um), rendered.true_left_top_um[s.tile_id])
              for s in registration.tiles}
    base = errors["F0"]
    return max(float(np.linalg.norm(e - base)) for e in errors.values())


def _recorded_error(rendered):
    errors = {n: np.subtract(rendered.recorded_left_top_um[n], rendered.true_left_top_um[n])
              for n in rendered.images}
    return max(float(np.linalg.norm(e - errors["F0"])) for e in errors.values())


PLANS = [
    TilePlan(3, 3, (220, 220), 0.30, PX),
    TilePlan(2, 4, (260, 180), 0.15, PX),          # another plan: nothing may assume 3 x 3 / 30 %
]


@pytest.mark.parametrize("plan", PLANS)
def test_lattice_phase_removes_the_stage_jitter(plan):
    rendered = render_tiles(plan, pitch_um=PITCH, diameter_um=DIAMETER, radius_um=1800, rotation_deg=6,
                            stage_jitter_um=20, noise_sigma=0.03, cells=20, debris=10, seed=3)
    assert _recorded_error(rendered) > 15            # the jitter is real, so removing it is a result
    result = register_tiles(_observations(rendered))
    assert {s.tile_id: s.source for s in result.tiles} == {n: LATTICE for n in rendered.images}
    assert _error(result, rendered) < 1.0
    assert result.warnings == ()


@pytest.mark.parametrize("plan", PLANS)
def test_overlap_correlation_alone_also_removes_it(plan):
    rendered = render_tiles(plan, pitch_um=PITCH, diameter_um=DIAMETER, radius_um=1800, rotation_deg=6,
                            stage_jitter_um=20, noise_sigma=0.03, cells=30, debris=15, seed=3)
    observations = _observations(rendered, with_fits=False)
    result = register_tiles(observations, images=rendered.images, pixel_size_um=PX, pitch_um=PITCH)
    assert {s.source for s in result.tiles} == {OVERLAP}
    assert _error(result, rendered) < 1.5            # under a third of a pixel


def test_the_search_is_confined_so_the_periodicity_trap_cannot_be_entered():
    plan = TilePlan(1, 2, (400, 300), 0.5, PX)
    pitch_px = PITCH / PX
    rendered = render_tiles(plan, pitch_um=PITCH, diameter_um=DIAMETER, radius_um=3500, rotation_deg=5,
                            noise_sigma=0.15, vignette=0.5, cells=0, debris=0, seed=0, blur_px=1.5)
    truth = np.subtract(rendered.true_left_top_um["F1"], rendered.true_left_top_um["F0"]) / PX
    expected = truth + (0.3 * pitch_px, 0.0)         # the stage is 0.3 pitch off
    narrow = correlate_overlap(rendered.images["F0"], rendered.images["F1"], expected,
                               search_radius=int(0.475 * pitch_px))
    wide = correlate_overlap(rendered.images["F0"], rendered.images["F1"], expected,
                             search_radius=int(1.3 * pitch_px))
    # The fixture is only worth anything if the unconstrained search really is fooled: it locks
    # exactly one pitch off, and with a *higher* correlation than the right answer has.
    assert wide.offset_px[0] - truth[0] == pytest.approx(-pitch_px, abs=1.0)
    assert wide.peak > narrow.peak
    # The production path (confined to just under half a pitch) finds the true offset.
    observations = [TileObservation(n, rendered.recorded_left_top_um[n], plan.extent_um, None)
                    for n in ("F0", "F1")]
    observations[1] = TileObservation("F1", tuple(np.add(rendered.true_left_top_um["F1"], (0.3 * PITCH, 0.0))),
                                      plan.extent_um, None)
    constraints, skipped = overlap_constraints(observations, rendered.images, PX, PITCH)
    assert skipped == [] and len(constraints) == 1
    measured = np.subtract(constraints[0].offset_um, np.subtract(rendered.true_left_top_um["F1"],
                                                                 rendered.true_left_top_um["F0"]))
    assert float(np.linalg.norm(measured)) < 1.0
    assert constraints[0].correction_um == pytest.approx(0.3 * PITCH, abs=1.5)


def test_a_narrow_overlap_still_registers_where_a_fixed_template_could_not():
    # An overlap of 31 px is 0.78 of the 40 px pitch, as the real 10 % overlap is. A template that
    # had to stay inside it at every shift of up to half a pitch would not fit at all.
    plan = TilePlan(1, 2, (400, 300), 31 / 400, PX)
    rendered = render_tiles(plan, pitch_um=PITCH, diameter_um=DIAMETER, radius_um=3500, rotation_deg=5,
                            noise_sigma=0.03, cells=40, debris=20, seed=2, blur_px=1.5)
    truth = np.subtract(rendered.true_left_top_um["F1"], rendered.true_left_top_um["F0"]) / PX
    expected = truth + (-8.0, 3.0)                   # error towards more overlap, where the window is valid
    result = correlate_overlap(rendered.images["F0"], rendered.images["F1"], expected,
                               search_radius=search_radius_px(PITCH, PX))
    assert result.ok, result.reason
    assert np.allclose(np.subtract(result.offset_px, truth), 0, atol=0.7)


def test_tiles_with_no_array_keep_their_recorded_position_and_say_so():
    plan = TilePlan(5, 5, (200, 200), 0.30, PX)
    rendered = render_tiles(plan, pitch_um=PITCH, diameter_um=DIAMETER, radius_um=1000, rotation_deg=4,
                            stage_jitter_um=15, noise_sigma=0.03, seed=1)
    result = register_tiles(_observations(rendered))
    by_id = result.by_id()
    corners = ["F0", "F4", "F20", "F24"]
    for name in corners:
        solution = by_id[name]
        assert solution.source == RECORDED and solution.n_constraints == 0
        assert solution.residual_um is None and "no lattice fit" in solution.note
        assert (solution.left_um, solution.top_um) == pytest.approx(rendered.recorded_left_top_um[name])
        assert solution.correction_um == pytest.approx(0.0, abs=1e-9)
    assert by_id["F12"].source == LATTICE
    assert any(note.startswith("F0-") for note in result.skipped)


def test_the_solve_weights_each_measurement_by_its_uncertainty():
    tiles = [TileObservation("A", (0.0, 0.0), (100.0, 100.0)), TileObservation("B", (10.0, 0.0), (100.0, 100.0))]
    constraints = [PairConstraint("A", "B", (10.0, 0.0), 1.0, LATTICE),
                   PairConstraint("A", "B", (20.0, 0.0), 2.0, OVERLAP)]
    result = solve_placements(tiles, constraints, prior_sigma_um=1e6)
    a, b = result.by_id()["A"], result.by_id()["B"]
    # Weighted mean of 10 (weight 1) and 20 (weight 1/4) is 12; the prior is too weak to move it.
    assert (b.left_um - a.left_um) == pytest.approx(12.0, abs=1e-3)
    # Each tile's residual is the rms disagreement with its own constraints: 2 and 8 about 12.
    assert a.residual_um == pytest.approx(math.sqrt((2.0 ** 2 + 8.0 ** 2) / 2), rel=1e-3)
    assert a.source == LATTICE and a.n_constraints == 2


def test_a_recorded_error_nearing_half_a_pitch_is_warned_about():
    plan = TilePlan(2, 2, (220, 220), 0.30, PX)
    rendered = render_tiles(plan, pitch_um=PITCH, diameter_um=DIAMETER, radius_um=1800, rotation_deg=6,
                            noise_sigma=0.03, seed=3)
    observations = _observations(rendered)
    for offset, warned in ((0.2 * PITCH, False), (0.45 * PITCH, True)):
        shifted = [o if o.tile_id != "F1" else
                   TileObservation("F1", (o.recorded_left_top_um[0] + offset, o.recorded_left_top_um[1]),
                                   o.extent_um, o.fit) for o in observations]
        result = register_tiles(shifted)
        assert _error(result, rendered) < 1.0         # still right: under half a pitch
        assert bool(result.warnings) == warned
        if warned:
            assert "F0-F1" in result.warnings[0] and "45 %" in result.warnings[0]


def test_a_recorded_error_past_half_a_pitch_is_wrong_by_one_vector_and_nothing_says_so():
    # The limit of the lattice phase alone, pinned so it is not mistaken for a bug: with no images to read
    # the overlap's content from and no other timepoint to agree with, the lattice cannot tell an error of
    # 0.62 pitch from one of -0.38 pitch the other way. The tests after this one lift it.
    plan = TilePlan(2, 2, (220, 220), 0.30, PX)
    rendered = render_tiles(plan, pitch_um=PITCH, diameter_um=DIAMETER, radius_um=1800, rotation_deg=0,
                            noise_sigma=0.03, seed=3)
    observations = _observations(rendered)
    off = 0.62 * PITCH
    shifted = [o if o.tile_id != "F1" else
               TileObservation("F1", (o.recorded_left_top_um[0] + off, o.recorded_left_top_um[1]),
                               o.extent_um, o.fit) for o in observations]
    result = register_tiles(shifted)
    assert result.warnings == ()
    assert _error(result, rendered) == pytest.approx(PITCH, rel=0.05)


def test_pairs_that_cannot_be_constrained_are_named_with_the_reason():
    plan = TilePlan(1, 2, (220, 220), 0.30, PX)
    rendered = render_tiles(plan, pitch_um=PITCH, diameter_um=DIAMETER, radius_um=1800, seed=3)
    good = _observations(rendered)
    assert len(lattice_phase_constraints(good)[0]) == 1
    missing = [good[0], TileObservation(good[1].tile_id, good[1].recorded_left_top_um, good[1].extent_um, None)]
    constraints, skipped = lattice_phase_constraints(missing)
    assert constraints == [] and skipped == ["F0-F1: no lattice fit on F1"]
    stretched = LatticeFit(True, "", tuple(np.multiply(good[1].fit.a1, 1.12)), tuple(np.multiply(good[1].fit.a2, 1.12)),
                           good[1].fit.pitch * 1.12, good[1].fit.angle_deg, "hex", good[1].fit.phase_origin,
                           good[1].fit.rms_residual, good[1].fit.inlier_mask)
    mismatched = [good[0], TileObservation("F1", good[1].recorded_left_top_um, good[1].extent_um, stretched)]
    constraints, skipped = lattice_phase_constraints(mismatched)
    assert constraints == [] and "not one lattice" in skipped[0]


# ── montage ──────────────────────────────────────────────────────────────────
def test_the_montage_blends_overlaps_and_records_its_stretch():
    a = np.full((20, 40), 0.2, dtype=np.float32)
    b = np.full((20, 40), 0.8, dtype=np.float32)
    montage = build_montage({"a": a, "b": b}, {"a": (0.0, 0.0), "b": (30.0, 0.0)}, 1.0,
                            percentiles=(0.0, 100.0))
    assert montage.downsample == 1 and montage.um_per_px == 1.0
    assert montage.stretch == pytest.approx((0.2, 0.8))
    row = montage.image[10].astype(int)
    assert row[0] == 0 and row[69] == 255                 # the ends are the stretch's own ends
    assert row[5] == 0 and row[65] == 255                 # away from the overlap each tile is itself
    overlap = row[30:40]
    assert np.all(np.diff(overlap) > 0)                   # blended, monotonic across the seam
    assert 0 < overlap[0] < overlap[-1] < 255
    assert montage.covered.all()


def test_the_montage_long_side_is_capped_and_the_cap_sets_the_scale():
    images = {f"t{i}": np.random.default_rng(i).random((100, 100)).astype(np.float32) for i in range(3)}
    positions = {f"t{i}": (i * 180.0, 0.0) for i in range(3)}     # 90 px apart at 2 um/px: 280 px long
    montage = build_montage(images, positions, 2.0, max_side_px=100)
    assert montage.downsample == math.ceil(280 / 100) == 3
    assert montage.um_per_px == pytest.approx(6.0)
    assert max(montage.image.shape) <= 100 + 1
    assert montage.image.dtype == np.uint8


def test_uncovered_montage_pixels_are_marked_not_painted_as_data():
    a = np.full((10, 10), 0.5, dtype=np.float32)
    montage = build_montage({"a": a, "b": a.copy()}, {"a": (0.0, 0.0), "b": (30.0, 20.0)}, 1.0)
    assert not montage.covered.all() and not montage.covered[0, 25]
    assert montage.image[~montage.covered].max() == 0


# ── fused-site crops ─────────────────────────────────────────────────────────
def _seam_scene():
    plan = TilePlan(2, 2, (200, 200), 0.10, PX)
    options = dict(pitch_um=PITCH, diameter_um=DIAMETER, radius_um=1500, rotation_deg=0, cells=25, debris=10,
                   seed=5, blur_px=1.5)
    tiled = render_tiles(plan, **options)
    whole = render_tiles(TilePlan(1, 1, (380, 380), 0.0, PX), **options)       # the same field in one image
    return plan, tiled, whole


def test_a_fused_crop_matches_the_same_field_imaged_whole():
    plan, tiled, whole = _seam_scene()
    left, top = (plan.step_um[0], plan.step_um[1])
    # A site whose disk straddles the vertical seam of the two left tiles: no single tile holds it.
    sites = tiled.sites_um
    reach = DIAMETER / 2
    seam = [s for s in sites
            if left - reach < s[0] < plan.extent_um[0] + reach
            and not any(l <= s[0] - reach and s[0] + reach <= l + plan.extent_um[0] for l in (0.0, left))
            and plan.extent_um[1] / 3 < s[1] < plan.extent_um[1]]
    assert seam, "the fixture must have a site on the seam"
    site = seam[0]
    tiles = {n: (tiled.images[n], *tiled.true_left_top_um[n]) for n in tiled.images}
    crop = fused_crop(site, DIAMETER, tiles, PX, margin_um=10.0)
    reference = fused_crop(site, DIAMETER, {"whole": (whole.images["F0"], 0.0, 0.0)}, PX, margin_um=10.0)
    assert len(crop.tiles_used) >= 2 and crop.uncovered_fraction == 0.0 and not np.isnan(crop.crop).any()
    assert np.sqrt(np.mean((crop.crop - reference.crop) ** 2)) < 0.02
    # Using only the tile that holds most of the disk leaves part of the crop empty: the blend is needed.
    alone = fused_crop(site, DIAMETER, {crop.attributed_tile: tiles[crop.attributed_tile]}, PX, margin_um=10.0)
    assert alone.uncovered_fraction > 0 or np.isnan(alone.crop).any()


def test_cells_of_a_fused_site_belong_to_the_tile_holding_most_of_its_disk():
    plan, tiled, _ = _seam_scene()
    assert plan.step_um[0] == pytest.approx(774.0) and plan.extent_um[0] == pytest.approx(860.0)
    tiles = {n: (tiled.images[n], *tiled.true_left_top_um[n]) for n in tiled.images}
    # The overlap is 86 um and the disk 100 um across, so a disk centred between x = 810 and 824
    # um is held whole by neither tile. Near 811 the left tile covers nearly all of it, near 823
    # the right tile does; each cell belongs to the tile with the larger share.
    for x, owner, other in ((811.5, "F0", "F1"), (822.5, "F1", "F0")):
        crop = fused_crop((x, 400.0), DIAMETER, tiles, PX)
        assert crop.attributed_tile == owner
        assert crop.disk_fraction[owner] > crop.disk_fraction[other] > 0.5
        assert sum(crop.disk_fraction.values()) > 1.5        # the overlap is covered by both tiles
    assert crop.fused is True


def _stacks_of(tiled, depth=3):
    """Each tile as *depth* planes that differ in value, and differ between tiles, so a blend that took one plane's
    pixels, a projection, or another tile's weights for a plane would not equal the plane's own blend."""
    return {n: np.stack([img * (k + 1) + 0.37 * k * (1 + i) for k in range(depth)]).astype(np.float32)
            for i, (n, img) in enumerate(sorted(tiled.images.items()))}


def _seam_site(plan, tiled):
    left = plan.step_um[0]
    reach = DIAMETER / 2
    return next(s for s in tiled.sites_um
                if left - reach < s[0] < plan.extent_um[0] + reach
                and not any(l <= s[0] - reach and s[0] + reach <= l + plan.extent_um[0] for l in (0.0, left))
                and plan.extent_um[1] / 3 < s[1] < plan.extent_um[1])


def test_a_fused_crop_of_stacks_is_each_planes_fused_crop():
    plan, tiled, _ = _seam_scene()
    stacks = _stacks_of(tiled)
    site = _seam_site(plan, tiled)
    volume = fused_crop(site, DIAMETER, {n: (st, *tiled.true_left_top_um[n]) for n, st in stacks.items()}, PX,
                        margin_um=10.0)
    assert volume.crop.shape[0] == 3 and volume.crop.ndim == 3
    for k in range(3):
        plane = fused_crop(site, DIAMETER, {n: (st[k], *tiled.true_left_top_um[n]) for n, st in stacks.items()}, PX,
                           margin_um=10.0)
        assert np.array_equal(volume.crop[k], plane.crop, equal_nan=True), f"plane {k} is not that plane's own blend"
        assert (volume.attributed_tile, volume.disk_fraction, volume.uncovered_fraction, volume.tiles_used,
                volume.origin_um) == (plane.attributed_tile, plane.disk_fraction, plane.uncovered_fraction,
                                      plane.tiles_used, plane.origin_um)
    assert len(volume.tiles_used) >= 2
    assert not np.array_equal(volume.crop[0], volume.crop[1], equal_nan=True), "the fixture's planes must differ"


def test_a_stack_of_one_plane_is_still_a_stack():
    image = np.arange(100, dtype=np.float32).reshape(10, 10)
    assert fused_crop((5.0, 5.0), 6.0, {"t": (image[None], 0.0, 0.0)}, 1.0).crop.shape[0] == 1
    assert fused_crop((5.0, 5.0), 6.0, {"t": (image, 0.0, 0.0)}, 1.0).crop.ndim == 2


@pytest.mark.parametrize("tiles, listed", [
    ({"L": np.zeros((10, 10)), "R": np.zeros((3, 10, 10))}, "L (2-D), R (3 planes)"),
    ({"L": np.zeros((4, 10, 10)), "M": np.zeros((4, 10, 10)), "R": np.zeros((3, 10, 10))},
     "L (4 planes), M (4 planes), R (3 planes)")])
def test_mixed_depths_are_refused_naming_the_tiles(tiles, listed):
    placed = {name: (image, 20.0 * n, 0.0) for n, (name, image) in enumerate(tiles.items())}
    with pytest.raises(ValueError) as caught:
        fused_crop((15.0, 5.0), 10.0, placed, 1.0)
    assert f"differ in depth: {listed}" in str(caught.value)


def test_a_blend_of_a_four_dimensional_tile_is_refused_naming_it():
    with pytest.raises(ValueError, match=r"Tile T is a 4-D array of shape \(2, 2, 5, 5\)"):
        fused_crop((2.0, 2.0), 4.0, {"T": (np.zeros((2, 2, 5, 5)), 0.0, 0.0)}, 1.0)


def test_plane_shifts_read_a_stacks_drift_and_leave_an_unmatched_plane_unmeasured():
    from pipeline.tile_register import plane_shifts
    from tests._nanowell_stack import phase_stack

    plan, tiled, _ = _seam_scene()
    stack = phase_stack(tiled.images["F0"], 1, 4, (0.5, -0.25), sigma_px_per_plane=1.0)      # plane z shifted by (z - 1) * drift
    stack[3] = np.full_like(stack[3], 0.7)                                              # a plane with nothing to match
    shifts = plane_shifts(stack, 1)
    assert shifts[1] == (0.0, 0.0) and shifts[3] is None, "an unmeasured plane is None, never (0, 0)"
    assert shifts[0] == pytest.approx((-0.5, 0.25), abs=0.12) and shifts[2] == pytest.approx((0.5, -0.25), abs=0.12)
    with pytest.raises(ValueError, match="takes one"):
        plane_shifts(stack[0], 0)


def test_a_site_nothing_covers_reports_how_much_of_it_is_missing():
    image = np.ones((50, 50), dtype=np.float32)
    crop = fused_crop((0.0, 25.0), 20.0, {"only": (image, 0.0, 0.0)}, 1.0)
    assert crop.uncovered_fraction == pytest.approx(0.5, abs=0.06)
    assert np.isnan(crop.crop).any() and crop.attributed_tile == "only"


def test_only_tiles_whose_rectangles_overlap_are_neighbours():
    from pipeline.tile_register import neighbour_pairs
    extent = (100.0, 100.0)
    row = [TileObservation(n, (x, 0.0), extent) for n, x in (("A", 0.0), ("B", 90.0), ("C", 180.0))]
    diagonal = TileObservation("D", (90.0, 90.0), extent)
    apart = TileObservation("E", (400.0, 0.0), extent)
    assert neighbour_pairs(row + [diagonal, apart]) == [
        ("A", "B"), ("A", "D"), ("B", "C"), ("B", "D"), ("C", "D")]
    # Touching edges share no area, so they are not neighbours either.
    assert neighbour_pairs([TileObservation("P", (0.0, 0.0), extent),
                            TileObservation("Q", (100.0, 0.0), extent)]) == []


def test_a_crop_aligned_to_the_pixel_grid_is_the_image_itself():
    # With the crop's sample points on pixel centres, bilinear sampling must return the pixels
    # unchanged: this pins the pixel-centre convention against an absolute truth, which comparing
    # two crops made by the same function cannot do.
    image = np.random.default_rng(7).random((60, 80)).astype(np.float32)
    left, top, px, n = 12.0, 7.0, 2.0, 21
    i0, j0 = 30, 25                                          # centre pixel (column, row)
    site = (left + (i0 + 0.5) * px, top + (j0 + 0.5) * px)
    crop = fused_crop(site, n * px, {"t": (image, left, top)}, px)
    assert crop.crop.shape == (n, n)
    assert np.allclose(crop.crop, image[j0 - 10:j0 + 11, i0 - 10:i0 + 11], atol=1e-6)
    assert crop.origin_um == pytest.approx((left + (i0 - 10 + 0.5) * px, top + (j0 - 10 + 0.5) * px))


# ── review findings: edge cases and the gates ────────────────────────────────
def _field(seed, size=(400, 400), sigma=4.0):
    """An aperiodic smooth random image: one unambiguous correlation peak."""
    from scipy import ndimage
    field = ndimage.gaussian_filter(np.random.default_rng(seed).normal(size=size), sigma)
    return (field / field.std()).astype(np.float32)


def test_an_overlap_no_wider_than_the_search_radius_is_handled_not_crashed_on():
    # The largest shift in the window then leaves no overlap at all. At 0.325 um/px a 10 %
    # overlap of a 2048 px tile (205 px) is narrower than the 264 px half-pitch radius, which is
    # the real plan, and this used to raise IndexError for the whole well.
    a, b = _field(1, (300, 300)), _field(2, (300, 300))
    for expected in ((270, 0), (270, -20), (250, 0), (200, 0)):
        result = correlate_overlap(a, b, expected, search_radius=40)
        assert result.ok is False and result.reason       # unrelated images: refused, with a reason
    big = correlate_overlap(_field(3, (600, 600)), _field(3, (600, 600)), (520, 0), search_radius=100)
    assert big.reason or big.ok                            # reached a verdict instead of raising


def test_a_flat_or_non_finite_tile_is_refused_for_the_right_reason():
    # 65535.3 is not exactly representable, so the squared sums carry rounding noise that an
    # absolute variance threshold reads as structure and scores (a correlation of 1.0).
    for level in (1.0, 65535.3):
        flat = np.full((300, 300), level, dtype=np.float32)
        result = correlate_overlap(flat, flat, (200, 0), search_radius=20)
        assert result.ok is False and result.peak is None and "no structure" in result.reason
    noisy = _field(4, (200, 200))
    shifted = noisy.copy()
    shifted[100, 100] = np.nan
    result = correlate_overlap(noisy, shifted, (120, 0), search_radius=20)
    assert result.ok is False and "non-finite" in result.reason


def test_unrelated_tiles_are_not_accepted_as_a_match():
    # Pearson correlation over a window that shrinks with the shift is biased toward the thinnest
    # overlaps, so a gate that is too low accepts unrelated images. 40 independent pairs.
    accepted = [seed for seed in range(40)
                if correlate_overlap(_field(seed, (300, 300)), _field(1000 + seed, (300, 300)),
                                     (250, 0), search_radius=24).ok]
    assert accepted == []


def test_an_ambiguous_peak_is_refused_with_that_reason():
    plan = TilePlan(1, 2, (400, 300), 0.5, PX)
    rendered = render_tiles(plan, pitch_um=PITCH, diameter_um=DIAMETER, radius_um=3500, rotation_deg=5,
                            noise_sigma=0.15, vignette=0.5, seed=0, blur_px=1.5)
    truth = np.subtract(rendered.true_left_top_um["F1"], rendered.true_left_top_um["F0"]) / PX
    wide = correlate_overlap(rendered.images["F0"], rendered.images["F1"], truth + (12.0, 0.0),
                             search_radius=int(1.3 * PITCH / PX))
    assert wide.ok is False and "ambiguous" in wide.reason


@pytest.mark.parametrize("true_shift", [(2.4, -1.3), (-3.7, 2.6)])
def test_the_overlap_offset_is_refined_below_a_pixel_in_the_right_direction(true_shift):
    from scipy import ndimage
    whole = _field(5, (500, 500), sigma=3.0)
    a = whole[:, :300]
    # Tile j is the same field starting 240 px along, sampled at a fractional offset.
    offset = (240.0 + true_shift[0], true_shift[1])
    j = ndimage.shift(whole, (-offset[1], -offset[0]), order=3, mode="nearest")[:300, :300]
    result = correlate_overlap(a, j, (240, 0), search_radius=10)
    assert result.ok, result.reason
    assert np.allclose(result.offset_px, offset, atol=0.15)
    assert np.allclose(result.correction_px, true_shift, atol=0.15)


@pytest.mark.parametrize("ds, radius, expected_x, expected_y", [
    (8, 40, 803.0, 3.0), (8, 40, 797.0, -5.0), (5, 41, 803.4, 2.6), (6, 60, 1001.0, 0.0), (2, 17, 333.5, 1.5)])
def test_downsampling_never_widens_the_search_past_the_stated_radius(monkeypatch, ds, radius, expected_x, expected_y):
    import pipeline.tile_register as register
    seen = []
    real = register._window_scores
    monkeypatch.setattr(register, "_window_scores", lambda f, g, ex, ey, r: (seen.append((ex, ey, r)), real(f, g, ex, ey, r))[1])
    whole = _field(6, (300, 1500), sigma=4.0)
    correlate_overlap(whole[:, :1100], whole[:, 800:1300], (expected_x, expected_y), search_radius=radius,
                      downsample=ds)
    (ex, ey, r), = seen
    # The farthest offset tried, in tile pixels, along each axis: the window's centre has been
    # rounded to the coarse grid, so the radius must leave room for that rounding.
    assert abs(ex * ds - expected_x) + r * ds <= radius
    assert abs(ey * ds - expected_y) + r * ds <= radius
    assert r >= 1 or radius < 2 * ds                        # and it is not shrunk to nothing needlessly


def test_downsampling_still_finds_a_shift_inside_the_window():
    from scipy import ndimage
    whole = _field(6, (500, 1500), sigma=4.0)
    a = whole[:, :1100]
    j = ndimage.shift(whole, (0, -(803 + 20)), order=1, mode="nearest")[:, :500]
    inside = correlate_overlap(a, j, (803, 0), search_radius=60, downsample=8)
    assert inside.ok, inside.reason
    assert inside.correction_px[0] == pytest.approx(20, abs=4)


def test_a_mis_recorded_tile_does_not_show_as_a_correction_on_every_other_tile():
    extent = (100.0, 100.0)
    tiles = [TileObservation(f"T{i}", (i * 90.0 + (100.0 if i == 0 else 0.0), 0.0), extent) for i in range(5)]
    constraints = [PairConstraint(f"T{i}", f"T{i + 1}", (90.0, 0.0), 0.1, LATTICE) for i in range(4)]
    result = solve_placements(tiles, constraints)
    by_id = result.by_id()
    # Every measurement says the tiles are 90 um apart; only T0 was recorded wrongly.
    assert by_id["T0"].correction_um == pytest.approx(100.0, abs=1.0)
    for name in ("T1", "T2", "T3", "T4"):
        assert by_id[name].correction_um == pytest.approx(0.0, abs=1.0)
    assert result.common_shift_um[0] == pytest.approx(20.0, abs=1.0)


def test_lattice_and_overlap_disagreeing_about_a_pair_is_warned_about():
    extent = (100.0, 100.0)
    tiles = [TileObservation("A", (0.0, 0.0), extent), TileObservation("B", (1000.0, 0.0), extent)]
    agree = [PairConstraint("A", "B", (1000.0, 0.0), 0.01, LATTICE),
             PairConstraint("A", "B", (1001.0, 0.0), 2.0, OVERLAP)]
    assert solve_placements(tiles, agree).warnings == ()
    disagree = [PairConstraint("A", "B", (1000.0, 0.0), 0.01, LATTICE),
                PairConstraint("A", "B", (1008.0, 0.0), 2.0, OVERLAP)]
    warnings = solve_placements(tiles, disagree).warnings
    assert len(warnings) == 1 and "A-B" in warnings[0] and "8.0 um" in warnings[0]


def _hex_fit(n, scatter, *, a1=(40.0, 0.0), a2=(20.0, 34.64), rms=1.0, mean=(0.3, -0.2)):
    """A fit on *n* sites whose lattice indices have the scatter matrix *scatter* ``(Sqq, Sqr, Srr)``."""
    return LatticeFit(True, "", a1, a2, 40.0, 0.0, "hex", (5.0, 3.0), rms, (True,) * n, 60.0, 1.0, False, None,
                      scatter, mean)


def _sigma_between(fit_a, fit_b, gap_um):
    tiles = [TileObservation("A", (0.0, 0.0), (1000.0, 1000.0), fit_a),
             TileObservation("B", (gap_um, 0.0), (1000.0, 1000.0), fit_b)]
    return lattice_phase_constraints(tiles)[0][0].sigma_um


def test_a_lattice_uncertainty_shrinks_with_the_number_of_sites_fitted():
    def fit(n):
        return _hex_fit(n, (n * n / 12.0, 0.0, n * n / 12.0), rms=2.0, mean=(0.0, 0.0))
    # Two fits on 100 or 25 sites, 60 um apart (a step of two lattice vectors): the statistical phase term (2 * (2.0 um
    # rms)^2 / n) and the stated 0.25 um allowance, in quadrature, plus what the basis adds over that step (under half a micrometre here).
    sigmas = {n: _sigma_between(fit(n), fit(n), 60.0) for n in (100, 25)}
    for n, sigma in sigmas.items():
        assert math.sqrt(0.25 ** 2 + 2 * 4.0 / n) < sigma < math.sqrt(0.25 ** 2 + 2 * 4.0 / n + 0.5 ** 2)
    assert sigmas[25] > 1.5 * sigmas[100]


def test_a_thin_fit_claims_little_across_a_long_step_and_still_counts_across_a_short_one():
    """Two fits on six sites in a clump of about one lattice vector have a basis uncertain by a micrometre a vector;
    the constraint reaching 15 vectors multiplies it by 15, and the one reaching 1.5 does not."""
    thin, good = _hex_fit(6, (6.0, -5.0, 8.0)), _hex_fit(400, (3000.0, 0.0, 3000.0))
    short, long = _sigma_between(thin, thin, 60.0), _sigma_between(thin, thin, 600.0)
    assert short == pytest.approx(1.34, abs=0.05)
    assert long == pytest.approx(8.87, abs=0.1)
    # The same step across two well-fitted tiles costs almost nothing: the sigma is the step's, not a flat cut's.
    assert _sigma_between(good, good, 600.0) - _sigma_between(good, good, 60.0) < 0.1


def test_a_thin_tile_reads_its_phase_through_the_basis_the_well_shares():
    """Six sites cut by a tile's edge fit a basis 1.2 um a vector off the other tiles' (within the 5 % that still counts
    as one lattice); read through the shared basis the thin tile takes theirs and its phase moves with it, while
    a well-fitted tile does not move at all."""
    good, thin = _hex_fit(400, (3000.0, 0.0, 3000.0)), _hex_fit(6, (6.0, -5.0, 8.0), a1=(40.0, -1.2), a2=(21.2, 33.4))
    shared = shared_bases({"G1": good, "G2": good, "T": thin})
    truth = np.column_stack((good.a1, good.a2))
    assert np.abs(shared["T"].basis - truth).max() < 0.01
    assert np.abs(np.column_stack((thin.a1, thin.a2)) - truth).max() > 1.0
    assert shared["G1"].moved_um < 1e-3
    # the phase moved by (own basis - shared basis) @ the sites' mean index: (-1.2 * 0 + ..., ...) read off directly.
    expected = (np.column_stack((thin.a1, thin.a2)) - truth) @ np.array(thin.index_mean)
    assert shared["T"].phase_um - np.array(thin.phase_origin) == pytest.approx(expected, abs=0.01)
    assert shared["T"].moved_um == pytest.approx(float(np.linalg.norm(expected)), abs=0.01)


def test_an_overlap_uncertainty_falls_as_the_correlation_rises():
    plan = TilePlan(1, 2, (400, 300), 0.5, PX)
    rendered = render_tiles(plan, pitch_um=PITCH, diameter_um=DIAMETER, radius_um=3500, rotation_deg=5,
                            noise_sigma=0.05, cells=30, debris=10, seed=2, blur_px=1.5)
    observations = [TileObservation(n, rendered.true_left_top_um[n], plan.extent_um) for n in ("F0", "F1")]
    constraint = overlap_constraints(observations, rendered.images, PX, PITCH)[0][0]
    peak = correlate_overlap(rendered.images["F0"], rendered.images["F1"],
                             np.subtract(rendered.true_left_top_um["F1"], rendered.true_left_top_um["F0"]) / PX,
                             search_radius=search_radius_px(PITCH, PX)).peak
    assert constraint.sigma_um == pytest.approx(0.5 * PX / peak, rel=0.01)


def test_the_montage_places_a_tile_at_the_nearest_pixel_not_the_one_below():
    a = np.full((10, 10), 0.2, dtype=np.float32)
    b = np.full((10, 10), 0.8, dtype=np.float32)
    montage = build_montage({"a": a, "b": b}, {"a": (0.0, 0.0), "b": (20.6, 0.0)}, 1.0,
                            percentiles=(0.0, 100.0))
    assert montage.covered[5, 20] == False and montage.covered[5, 21] == True      # noqa: E712 (numpy bools)
    assert montage.image.shape[1] == 31


def test_a_crop_across_a_seam_blends_by_distance_from_each_tile_edge():
    left = np.full((40, 60), 0.2, dtype=np.float32)
    right = np.full((40, 60), 0.8, dtype=np.float32)
    # Overlap is x in [40, 60] um at 1 um/px: the left tile fades out and the right fades in.
    crop = fused_crop((50.0, 20.0), 20.0, {"L": (left, 0.0, 0.0), "R": (right, 40.0, 0.0)}, 1.0)
    row = crop.crop[crop.crop.shape[0] // 2]
    assert np.all(np.diff(row) > 0) and row[0] < 0.5 < row[-1]
    # First sample (x = 40.5): the left tile's edge ramp is 20, the right tile's is 1.
    assert row[0] == pytest.approx((0.2 * 20 + 0.8 * 1) / 21, abs=1e-6)
    assert row[-1] == pytest.approx((0.2 * 1 + 0.8 * 20) / 21, abs=1e-6)


def test_a_disk_both_tiles_hold_whole_is_attributed_to_the_first_id():
    image = np.ones((100, 100), dtype=np.float32)
    tiles = {"B": (image, 0.0, 0.0), "A": (image, 0.0, 0.0)}
    crop = fused_crop((50.0, 50.0), 20.0, tiles, 1.0)
    assert crop.disk_fraction == {"A": 1.0, "B": 1.0} and crop.attributed_tile == "A"


# ── the whole-vector choice (tracker U9a, U9b) ───────────────────────────────
def _off_by(observations, tile, dx):
    return [o if o.tile_id != tile else
            TileObservation(tile, (o.recorded_left_top_um[0] + dx, o.recorded_left_top_um[1]), o.extent_um, o.fit)
            for o in observations]


def _lattice_constraint(result, pair):
    return next(c for c in result.constraints if (c.i, c.j) == pair and c.source == LATTICE)


def test_a_stage_error_past_half_a_pitch_is_put_right_by_the_overlap_s_content():
    """The stage recorded F1 0.62 pitch to the right. The lattice alone takes the nearer whole vector, a pitch
    from the truth (the test above); cells in the overlap break the lattice's periodicity and pick the right one."""
    plan = TilePlan(2, 2, (400, 400), 0.3, PX)
    rendered = render_tiles(plan, pitch_um=PITCH, diameter_um=DIAMETER, radius_um=1800, rotation_deg=6,
                            noise_sigma=0.05, cells=400, seed=3, blur_px=1.0)
    observations = _off_by(_observations(rendered), "F1", 0.62 * PITCH)
    assert _error(register_tiles(observations), rendered) == pytest.approx(PITCH, rel=0.05)
    result = register_tiles(observations, images=rendered.images, pixel_size_um=PX, pitch_um=PITCH)
    assert _error(result, rendered) < 1.0
    pair = _lattice_constraint(result, ("F0", "F1"))
    assert pair.step_from == STEP_CONTENT
    assert np.hypot(*pair.step_moved_um) == pytest.approx(PITCH, rel=0.02)   # one whole vector from the stage's pick
    # The diagonal F1-F2 meets at a corner too small to decide; the edges around it settle it, or the stage's wrong
    # step would be averaged into the solve against them.
    assert _lattice_constraint(result, ("F1", "F2")).step_from == STEP_CHAINED
    assert result.warnings == ()


def test_content_that_leaves_a_loop_open_gives_way_to_a_layout_that_closes():
    """F1 recorded 0.62 pitch off. Content settles F0-F2 and F1-F3, but not F0-F1, whose stage pick is a step wrong:
    the loop F0-F1-F3-F2 cannot close, and solving it as it stands would average F1 half a step astray, a placement
    no timepoint has. The choices made without content close the loop (F1 a whole pitch off, which the well's other
    timepoints then put right) and are used, with the reason named."""
    plan = TilePlan(2, 2, (500, 500), 0.2, PX)
    rendered = render_tiles(plan, pitch_um=PITCH, diameter_um=DIAMETER, radius_um=1800, rotation_deg=6,
                            noise_sigma=0.05, cells=400, seed=2, blur_px=1.0)
    observations = _off_by(_observations(rendered), "F1", 0.62 * PITCH)
    result = register_tiles(observations, images=rendered.images, pixel_size_um=PX, pitch_um=PITCH)
    assert any("loops that do not close, so this pair's step is taken from the stage" in w for w in result.warnings)
    assert {c.step_from for c in result.constraints if c.source == LATTICE} == {STEP_STAGE}
    assert _error(result, rendered) == pytest.approx(PITCH, abs=1.0)


def test_a_loop_whose_steps_contradict_one_another_is_warned_about():
    """F1 recorded 0.62 pitch off, and only F0-F1 told the right offset: F1's other pairs keep the stage's wrong
    step, the loop F0-F1-F3 cannot close, and the pairs it misses are named."""
    plan = TilePlan(2, 2, (300, 300), 0.15, PX)
    rendered = render_tiles(plan, pitch_um=PITCH, diameter_um=DIAMETER, radius_um=4000, rotation_deg=6,
                            noise_sigma=0.05, seed=3, blur_px=1.0, array_shift_um=(-500.0, -500.0))
    observations = _off_by(_observations(rendered), "F1", 0.62 * PITCH)
    truth = tuple(np.subtract(rendered.true_left_top_um["F1"], rendered.true_left_top_um["F0"]))
    result = register_tiles(observations, images=rendered.images, pixel_size_um=PX, pitch_um=PITCH,
                            preferred={("F0", "F1"): truth})
    assert any(w.startswith("F0-F1: the tiles' loop does not close") for w in result.warnings)


def test_a_search_window_reaching_past_the_overlap_s_far_edge_does_not_raise():
    # The window around an offset that leaves the tiles a few pixels of overlap holds offsets with none at all; their
    # ranges in the second tile fell outside its summed-area table.
    rng = np.random.default_rng(0)
    a, b = rng.normal(size=(300, 300)), rng.normal(size=(300, 300))
    result = correlate_overlap(a, b, (-295, 259), search_radius=19)
    assert not result.ok and result.peak < MIN_PEAK          # scored, and noise matches nothing


@pytest.mark.parametrize("seed, cells", [(1, 0), (3, 0), (1, 400), (3, 400)])
def test_the_content_never_picks_a_wrong_step(seed, cells):
    """Vignetting, the array's rim in some overlaps, diagonal pairs meeting at a corner, and the stage's record a
    pitch and more from the truth for F4: content decides only where it can, and every pair it decides is right."""
    plan = TilePlan(3, 3, (700, 700), 0.10, PX)
    extent = plan.step_um[0] * 2 + plan.extent_um[0]
    rendered = render_tiles(plan, pitch_um=PITCH, diameter_um=DIAMETER, radius_um=0.40 * extent, rotation_deg=7,
                            noise_sigma=0.05, blur_px=1.0, seed=seed, vignette=0.3, stage_jitter_um=20, cells=cells)
    for shifted in (False, True):
        observations = _observations(rendered)
        if shifted:
            observations = _off_by(observations, "F4", 0.7 * PITCH)
        constraints, _ = lattice_phase_constraints(observations, images=rendered.images, pixel_size_um=PX)
        decided = [c for c in constraints if c.step_from in (STEP_CONTENT, STEP_CHAINED)]
        if cells and not shifted:
            # Cells give content something to decide on. With F4 shifted, what it decides about F4 leaves loops open
            # against the stage's picks, and the layout falls back to the stage's
            # (test_content_that_leaves_a_loop_open_gives_way_to_a_layout_that_closes).
            assert decided
        for c in decided:
            truth = np.subtract(rendered.true_left_top_um[c.j], rendered.true_left_top_um[c.i])
            assert np.hypot(*(np.asarray(c.offset_um) - truth)) < 0.25 * PITCH, (c.i, c.j, c.step_from)


def test_the_other_timepoints_settle_a_step_the_content_cannot():
    """No cells, no rim, and the central square inside F0 alone: nothing breaks the lattice in any overlap, so
    content cannot choose, and the stage's 0.62-pitch error would put F1 a pitch off. The offset the well's other
    timepoints agree on settles it."""
    plan = TilePlan(2, 2, (300, 300), 0.15, PX)
    rendered = render_tiles(plan, pitch_um=PITCH, diameter_um=DIAMETER, radius_um=4000, rotation_deg=6,
                            noise_sigma=0.05, seed=3, blur_px=1.0, array_shift_um=(-500.0, -500.0))
    observations = _off_by(_observations(rendered), "F1", 0.62 * PITCH)
    alone = register_tiles(observations, images=rendered.images, pixel_size_um=PX, pitch_um=PITCH)
    assert _lattice_constraint(alone, ("F0", "F1")).step_from == STEP_STAGE
    assert _error(alone, rendered) == pytest.approx(PITCH, rel=0.05)
    assert alone.warnings == ()      # one tile wrong in every pair it is in: its loops close, nothing else can tell
    agreed = {(i, j): tuple(np.subtract(rendered.true_left_top_um[j], rendered.true_left_top_um[i]) + (3.0, -2.0))
              for i, j in (("F0", "F1"), ("F0", "F2"), ("F0", "F3"), ("F1", "F2"), ("F1", "F3"), ("F2", "F3"))}
    helped = register_tiles(observations, images=rendered.images, pixel_size_um=PX, pitch_um=PITCH, preferred=agreed)
    assert {c.step_from for c in helped.constraints if c.source == LATTICE} == {STEP_TIMEPOINTS}
    assert _error(helped, rendered) < 1.0
    assert helped.warnings == ()


def test_content_that_disagrees_with_the_other_timepoints_is_used_and_said():
    plan = TilePlan(2, 2, (400, 400), 0.3, PX)
    rendered = render_tiles(plan, pitch_um=PITCH, diameter_um=DIAMETER, radius_um=1800, rotation_deg=6,
                            noise_sigma=0.05, cells=400, seed=3, blur_px=1.0)
    observations = _observations(rendered)
    wrong = tuple(np.subtract(rendered.true_left_top_um["F1"], rendered.true_left_top_um["F0"]) + (PITCH, 0.0))
    result = register_tiles(observations, images=rendered.images, pixel_size_um=PX, pitch_um=PITCH,
                            preferred={("F0", "F1"): wrong})
    assert _error(result, rendered) < 1.0
    assert _lattice_constraint(result, ("F0", "F1")).step_from == STEP_CONTENT
    assert any("F0-F1" in w and "other timepoints" in w for w in result.warnings)


def test_the_timepoints_agree_on_a_pair_only_by_a_majority_of_two_or_more():
    from pipeline.tile_register import agreed_offsets, disagreeing_pairs

    pair = ("F0", "F1")
    right, off = (1000.0, 0.0), (1000.0 + PITCH, 0.0)
    three = {"T0": {pair: right}, "T1": {pair: off}, "T2": {pair: (1002.0, 1.0)}}
    assert agreed_offsets(three, PITCH)[pair] == pytest.approx((1001.0, 0.5))      # the two that agree, averaged
    assert [p for p, _ in disagreeing_pairs(three["T1"], agreed_offsets(three, PITCH), PITCH)] == [pair]
    assert disagreeing_pairs(three["T0"], agreed_offsets(three, PITCH), PITCH) == []
    assert agreed_offsets({"T0": {pair: right}, "T1": {pair: off}}, PITCH) == {}    # two cannot say which is wrong
    split = {"T0": {pair: right}, "T1": {pair: off}, "T2": {pair: right}, "T3": {pair: off}}
    assert agreed_offsets(split, PITCH) == {}                                     # an even split: nobody agrees
    # Two of five agree and the other three are scattered a step or two either way: the two are a plurality round the
    # median, not a majority, and a plurality is not evidence of which step is right.
    two_steps = (1000.0 + 2 * PITCH, 0.0)
    plurality = {"T0": {pair: off}, "T1": {pair: (off[0] + 1.0, 0.0)}, "T2": {pair: right}, "T3": {pair: two_steps},
                 "T4": {pair: (1000.0 + 3 * PITCH, 0.0)}}
    assert agreed_offsets(plurality, PITCH) == {}
    near = {"T0": {pair: right}, "T1": {pair: (1000.0 + 0.4 * PITCH, 0.0)}, "T2": {pair: right}}
    assert disagreeing_pairs(near["T1"], agreed_offsets(near, PITCH), PITCH) == []   # under half a pitch: not a step


def _stack_scene():
    """Tile F0 as a (3, h, w) stack beside plain 2-D tiles, with what registration needs to be asked about them."""
    rendered = render_tiles(PLANS[0], pitch_um=PITCH, diameter_um=DIAMETER, radius_um=1800, rotation_deg=6,
                            stage_jitter_um=20, noise_sigma=0.03, cells=20, debris=10, seed=3)
    flat = dict(rendered.images)
    stacked = {**flat, "F0": np.stack([flat["F0"]] * 3)}
    tiles = _observations(rendered)
    return rendered, flat, stacked, tiles


def _call_register_tiles(rendered, flat, stacked, tiles):
    register_tiles(tiles, images=stacked, pixel_size_um=PX, pitch_um=PITCH)


def _call_build_montage(rendered, flat, stacked, tiles):
    build_montage(stacked, rendered.true_left_top_um, PX)


def _call_correlate_overlap(rendered, flat, stacked, tiles):
    correlate_overlap(stacked["F0"], flat["F1"], (10.0, 0.0), search_radius=5)


def _call_aperiodic_get(rendered, flat, stacked, tiles):
    _AperiodicTiles(stacked, PX, tiles).get("F0", np.eye(2) * PITCH)


@pytest.mark.parametrize("fn, names", [
    (_call_register_tiles, "F0"), (_call_build_montage, "F0"), (_call_correlate_overlap, "i"),
    (_call_aperiodic_get, "F0")], ids=lambda v: getattr(v, "__name__", v))
def test_a_stack_passed_to_registration_raises_naming_the_tile(fn, names):
    with pytest.raises(ValueError) as caught:
        fn(*_stack_scene())
    message = str(caught.value)
    assert f"Tile {names} is a 3-D array of shape (3, " in message, message
    assert "geometry image" in message


def test_a_missing_tile_is_still_none():
    rendered, flat, _, tiles = _stack_scene()
    made = _AperiodicTiles({n: i for n, i in flat.items() if n != "F0"}, PX, tiles)
    assert made.get("F0", np.eye(2) * PITCH) is None
    assert made.get("F1", np.eye(2) * PITCH)[0].ndim == 2          # and a 2-D tile is still made


def test_register_tiles_refuses_a_stack_from_its_own_entry_check_when_nothing_later_would_read_it():
    """A stacked image for a tile no pair of the plan touches is read by no later step; only the entry check sees it."""
    rendered, flat, _, tiles = _stack_scene()
    images = {**flat, "X9": np.stack([flat["F0"]] * 3)}
    with pytest.raises(ValueError, match=r"Tile X9 is a 3-D array of shape \(3, "):
        register_tiles(tiles, images=images, pixel_size_um=PX, pitch_um=PITCH)


def test_overlap_constraints_names_the_tile_by_its_own_id_not_by_i_and_j():
    rendered, _, stacked, tiles = _stack_scene()
    with pytest.raises(ValueError, match=r"Tile F0 is a 3-D array"):     # correlate_overlap alone would say "Tile i"
        overlap_constraints(tiles, stacked, PX, PITCH)


# ── a rendered stack registers where its geometry plane alone registers (tracker row G4) ─────────────────────────────
STACK_DEPTH, DRIFT_PX = 7, (0.3, 0.0)


def _geometry_images(stacks, z_spec):
    """What a nanowell run locates on: each tile's stack read through the run's own geometry read (the member opened
    as a stack, the phase channel's sharpest plane among the planes the spec considers, ``load_2d_reduced``)."""
    images = {}
    for name, stack in stacks.items():
        member = io.BytesIO()
        write_stack(member, stack, z_step_um=None)
        member.seek(0)
        images[name] = load_2d_reduced(member, nanowell_tiles.geometry_spec(z_spec), phase=True, name=name).image
    return images


def _stack_well():
    """A 3 x 3 well made a seven-plane stack: every tile sharp on one of planes 2, 3 and 4, and drifting 0.3 px of x per
    plane away from it, so page 0 is defocused far past registering and a projection is a smeared composite."""
    rendered = render_tiles(PLANS[0], pitch_um=PITCH, diameter_um=DIAMETER, radius_um=1800, rotation_deg=6,
                            stage_jitter_um=20, noise_sigma=0.03, cells=30, debris=15, seed=3)
    focus = {name: 2 + n % 3 for n, name in enumerate(rendered.images)}
    stacks = stack_tiles(rendered, focus, STACK_DEPTH, DRIFT_PX)
    return rendered, focus, stacks, _observations(rendered, with_fits=False)


def _register(observations, images):
    return register_tiles(observations, images=images, pixel_size_um=PX, pitch_um=PITCH)


def _largest_difference(first, second):
    return max(float(np.abs(np.subtract(first.positions()[n], second.positions()[n])).max()) for n in first.positions())


def test_a_rendered_stack_registers_where_its_geometry_planes_register():
    rendered, focus, stacks, observations = _stack_well()
    assert {n: focus_plane_of(s) for n, s in stacks.items()} == focus       # the fixture's truth is the pipeline's choice
    z_spec = ZSpec("best_focus", None, None, 1, None)
    from_stacks = _register(observations, _geometry_images(stacks, z_spec))
    from_planes = _register(observations, {n: stacks[n][focus[n]] for n in stacks})
    assert {s.source for s in from_stacks.tiles} == {OVERLAP}               # every tile placed by its overlaps
    difference = _largest_difference(from_stacks, from_planes)
    assert difference < 1e-6, f"positions differ from the focus planes' by up to {difference} um"
    assert _error(from_stacks, rendered) < 0.1 * PX                         # within a tenth of a pixel of the truth

    # The fixture must make the wrong geometry reads lose, or the equality above measures nothing.
    page0 = _register(observations, {n: s[0] for n, s in stacks.items()})
    assert "recorded" in {s.source for s in page0.tiles}, "page 0 is sharp enough to register: the fixture is vacuous"
    assert _largest_difference(page0, from_planes) > 1.0
    projected = _register(observations, {n: s.max(axis=0) for n, s in stacks.items()})
    assert _largest_difference(projected, from_planes) > 1e-3               # 0.7 um here: a projection does not meet 1e-6


def test_a_raw_stack_is_refused_loudly():
    """G1 pins the refusal on a stack made of copies of one tile (``test_a_stack_passed_to_registration_raises_...``);
    this is the same refusal on the rendered, distinct stacks a run reads, naming the first tile."""
    _, _, stacks, observations = _stack_well()
    with pytest.raises(ValueError) as caught:
        _register(observations, stacks)
    message = str(caught.value)
    assert f"Tile F0 is a 3-D array of shape ({STACK_DEPTH}, " in message, message
    assert "geometry image" in message


def _four_stack_tiles(planes, side=400):
    rng = np.random.default_rng(4)
    return {f"t{i}": (rng.integers(0, 60000, (planes, side, side), dtype=np.uint16), float(left), float(top))
            for i, (left, top) in enumerate([(0, 0), (350, 0), (0, 350), (350, 350)])}


def test_a_fused_stack_crop_is_each_planes_own_2d_crop_and_never_holds_every_plane_as_float64():
    """Plane *k* of a stack's crop is byte-for-byte the 2-D crop of plane *k* alone, and blending a stack converts one plane of one
    tile to float64 at a time, so its peak stays far under one float64 copy of the covering tiles' stacks (4 tiles x 11 planes:
    ~56 MB of float64 here; the whole-stack conversion peaked above it)."""
    import tracemalloc

    tiles = _four_stack_tiles(11)
    site = (370.0, 370.0)
    tracemalloc.start()
    tracemalloc.reset_peak()
    stack_crop = fused_crop(site, 60.0, tiles, 1.0, margin_um=4.0)
    peak = tracemalloc.get_traced_memory()[1]
    tracemalloc.stop()
    whole_stacks_as_float64 = sum(image.size for image, _l, _t in tiles.values()) * 8
    assert peak < whole_stacks_as_float64 / 4, (peak, whole_stacks_as_float64)
    assert stack_crop.crop.shape[0] == 11
    for k in (0, 5, 10):
        plane = fused_crop(site, 60.0, {n: (image[k], left, top) for n, (image, left, top) in tiles.items()}, 1.0, margin_um=4.0)
        assert plane.crop.tobytes() == stack_crop.crop[k].tobytes()


def _fused_crop_as_it_was(site_xy_um, diameter_um, tiles, pixel_size_um, margin_um=0.0):
    """The blend as written before its sampling geometry was made again for each plane of a stack (the whole of it kept from the
    first pass to the last): the oracle the present one is compared with, byte for byte."""
    from scipy import ndimage

    depth = None if all(np.ndim(t[0]) == 2 for t in tiles.values()) else np.shape(next(iter(tiles.values()))[0])[0]
    planes = 1 if depth is None else depth
    half = diameter_um / 2 + margin_um
    n = int(math.ceil(2 * half / pixel_size_um))
    cx, cy = float(site_xy_um[0]), float(site_xy_um[1])
    xs = cx - half + (np.arange(n) + 0.5) * pixel_size_um
    ys = cy - half + (np.arange(n) + 0.5) * pixel_size_um
    gx, gy = np.meshgrid(xs, ys)
    weight = np.zeros((n, n))
    sampled = []
    for name in sorted(tiles):
        image, left, top = tiles[name]
        stack = np.asarray(image).reshape(planes, *np.shape(image)[-2:])
        height, width = stack.shape[1:]
        u = (gx - left) / pixel_size_um - 0.5
        v = (gy - top) / pixel_size_um - 0.5
        inside = (u >= 0) & (u <= width - 1) & (v >= 0) & (v <= height - 1)
        if not inside.any():
            continue
        ramp = np.minimum.reduce([u + 1, width - u, v + 1, height - v])
        w = np.where(inside, np.maximum(ramp, 1e-3), 0.0)
        sampled.append((stack, u, v, w))
        weight += w
    crop = np.full((planes, n, n), np.nan, dtype=np.float32)
    ok = weight > 0
    for k in range(planes):
        total = np.zeros((n, n))
        for stack, u, v, w in sampled:
            total += ndimage.map_coordinates(np.asarray(stack[k], dtype=np.float64), [v, u], order=1, mode="nearest") * w
        crop[k][ok] = (total[ok] / weight[ok]).astype(np.float32)
    return crop[0] if depth is None else crop


@pytest.mark.parametrize("planes", [None, 1, 4])
@pytest.mark.parametrize("shape", [(360, 360), (300, 420), (420, 300)])
@pytest.mark.parametrize("site, pixel, uncovered", [((370.0, 370.0), 1.0, False), ((340.0, 20.0), 0.8, True),
                                                    ((-5.0, 700.0), 1.3, True)])
def test_the_blend_is_byte_for_byte_what_it_was_before_the_geometry_was_made_again_for_each_plane(planes, shape, site, pixel,
                                                                                                  uncovered):
    """A 2-D crop, a one-plane stack and a stack, of square and of wide and tall tiles (swapping a tile's width and height in the
    sampling geometry would pass on square ones), at a site four tiles meet at, at one on the top edge and at one off the tiles
    (NaN where none covers it): the crop is the old whole-geometry blend's, including the bytes of the NaNs. A stack keeps only
    each tile's weight and makes the coordinates again for each plane."""
    rng = np.random.default_rng(3)
    height, width = shape
    tiles = {f"t{i}": ((rng.integers(0, 60000, (height, width), dtype=np.uint16) if planes is None
                        else rng.integers(0, 60000, (planes, height, width), dtype=np.uint16)), float(left), float(top))
             for i, (left, top) in enumerate([(0, 0), (350, 0), (0, 350), (350, 350)])}
    # A tile of another shape is laid out in proportion, so the four still overlap and the sites stay where they were to them.
    tiles = {n: (image, left * width / 360, top * height / 360) for n, (image, left, top) in tiles.items()}
    site = (site[0] * width / 360, site[1] * height / 360)
    now = fused_crop(site, 60.0, tiles, pixel, margin_um=4.0)
    expected = _fused_crop_as_it_was(site, 60.0, tiles, pixel, margin_um=4.0)
    assert now.crop.shape == expected.shape and now.crop.tobytes() == expected.tobytes()
    assert np.isnan(expected).any() == uncovered                       # the sites off the tiles really have uncovered pixels
