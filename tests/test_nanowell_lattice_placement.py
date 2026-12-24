"""A tile is placed by its lattice as far as its lattice fit can carry the step to its neighbour (tracker G5).

A lattice constraint between two tiles reaches across the whole step between them, so an error in a fitted basis is
multiplied by the number of lattice vectors in that step: 8 to 11 on a 4.3 um/px plate with 260 sites a tile, one to
four on a 1 to 2 um/px plate with a dozen. A tile in a corner the array barely covers is fitted from a handful of sites
that its edge has cut; its basis, and the phase origin read through it, are off by several micrometres with a residual
that does not show it, and the constraint claimed a quarter of a pixel while being off by up to 6.4 px (28 um).

A flat cut at 20 fitted sites cured that plate and, on a plate whose full tiles hold fewer sites than that, removed
every lattice constraint and left every tile at its recorded position (13 to 21 px out) without a word. What holds now
is a basis shared by the well's tiles, through which a thin tile's phase is read again, and a sigma that grows with the
step. The truth here is the rendered plate's own tile positions, not anything a fit says about itself.
"""

from __future__ import annotations

import numpy as np
import pytest

from pipeline import nanowell_run as nr
from pipeline import tile_register as tr
from pipeline.nanowell_lattice import fit_lattice
from pipeline.tile_register import LATTICE, TileObservation, lattice_phase_constraints
from tests._nanowell_run_fixture import PITCH, PX, build_well, record_for
from tests._nanowell_synth import TilePlan, render_tiles

SETTINGS = nr.NanowellSettings("100um")
# The 4.3 um/px plates tracker G5 measured on: 600 px tiles, 15 um of stage jitter, ten seeds on each grid.
# Ten 3 x 3 seeds, because they differ in what they notice: with each tile given its own basis only seeds 1, 3 and 9
# fail, and with a constraint's sigma fixed only 3, 6, 7 and 9. No 2 x 4 seed of ten failed under any fault put into
# the placement (those two, both at once, the phase not re-read, a cut at 20 sites), so two keep that layout covered.
PLATES = [dict(rows=rows, cols=cols, overlap=overlap, seed=seed)
          for rows, cols, overlap, seeds in ((3, 3, 0.10, 10), (2, 4, 0.05, 2)) for seed in range(seeds)]
# Plates whose full tiles hold few sites (a dozen to thirty): 3 x 3, 10 % overlap, 15 um of jitter, the array filling
# half the well. (format, pitch um, diameter um, um/px, tile px). Two seeds each: a cut at 20 sites fails every seed.
FEW_SITES = [("100um", 172.0, 100.0, 1.3, 512), ("custom", 300.0, 200.0, 2.0, 600), ("50um", 143.0, 50.0, 1.0, 600)]


def _error_px(loc, rendered, px):
    """``{tile: distance from the rendered truth, px}``, after taking out the shift every tile shares."""
    error = {k: np.subtract(loc.positions[k], rendered.true_left_top_um[k]) for k in loc.positions}
    common = np.median(np.array(list(error.values())), axis=0)
    return {k: float(np.linalg.norm(e - common) / px) for k, e in error.items()}


def _placed_within_a_pixel(loc, rendered, px):
    """Every tile with a lattice fit is placed by a measurement, and every one so placed is within a pixel."""
    sources = {t["tile"]: t["source"] for t in loc.grid["tiles"]}
    fitted, total = loc.grid["tile_lattice_fits"]
    recorded = [k for k, v in sources.items() if v == "recorded"]
    assert len(recorded) <= total - fitted, f"tiles kept at the recorded position though fitted: {recorded}"
    off = {k: round(v, 2) for k, v in _error_px(loc, rendered, px).items() if sources[k] != "recorded"}
    assert off, "no tile was placed by measurement"
    assert max(off.values()) < 1.0, off


@pytest.mark.parametrize("plate", PLATES, ids=lambda p: f"{p['rows']}x{p['cols']}-ov{p['overlap']}-seed{p['seed']}")
def test_a_tile_the_lattice_or_an_overlap_placed_is_within_a_pixel_of_the_rendered_truth(plate):
    rendered, record = build_well(tile=(600, 600), stage_jitter_um=15.0, **plate)
    loc = nr.locate_timepoint("T0", record, "A01", rendered.images, SETTINGS)
    assert loc.status == nr.OK, loc.reason
    sources = {t["tile"]: t["source"] for t in loc.grid["tiles"]}
    placed = {k: round(v, 2) for k, v in _error_px(loc, rendered, PX).items() if sources[k] != "recorded"}
    assert placed, "no tile was placed by measurement"
    assert max(placed.values()) < 1.0, {k: v for k, v in placed.items() if v >= 1.0}


def _few_sites_well(pitch, diameter, px, tile, seed):
    plan = TilePlan(3, 3, (tile, tile), 0.10, px)
    full = (plan.step_um[0] * 2 + plan.extent_um[0], plan.step_um[1] * 2 + plan.extent_um[1])
    return render_tiles(plan, pitch_um=pitch, diameter_um=diameter, radius_um=0.5 * min(full), rotation_deg=7.0,
                        noise_sigma=0.05, blur_px=1.0, seed=seed, stage_jitter_um=15.0)


@pytest.mark.parametrize("seed", [1, 2])
@pytest.mark.parametrize("geometry", FEW_SITES, ids=lambda g: f"{g[0]}-{g[3]}um-px-{g[4]}px")
def test_a_plate_whose_full_tiles_hold_few_sites_is_still_placed_by_its_lattice(geometry, seed):
    """Each full tile of these holds a dozen to thirty sites, so a fit on fewer than twenty is every tile's: a cut on
    the number of sites left all nine at their recorded positions, 8 to 21 px out, and said nothing."""
    fmt, pitch, diameter, px, tile = geometry
    rendered = _few_sites_well(pitch, diameter, px, tile, seed)
    settings = nr.NanowellSettings("custom", custom=(pitch, diameter)) if fmt == "custom" else nr.NanowellSettings(fmt)
    loc = nr.locate_timepoint("T0", record_for(rendered), "A01", rendered.images, settings)
    assert loc.status == nr.OK, loc.reason
    sources = {t["tile"]: t["source"] for t in loc.grid["tiles"]}
    assert sum(v == LATTICE for v in sources.values()) >= 8, sources
    _placed_within_a_pixel(loc, rendered, px)


def _tile_observations(rendered, *, shift_tile=None, shift_um=(0.0, 0.0)):
    """Each tile's own lattice fit, from the plate's true sites in it plus 0.3 um of position noise, with the recorded
    position of *shift_tile* moved by *shift_um*."""
    sites, extent = rendered.sites_um, rendered.plan.extent_um
    rng = np.random.default_rng(0)
    obs = []
    for name, (left, top) in rendered.true_left_top_um.items():
        inside = ((sites[:, 0] > left) & (sites[:, 0] < left + extent[0])
                  & (sites[:, 1] > top) & (sites[:, 1] < top + extent[1]))
        points = sites[inside] - (left, top) + rng.normal(0, 0.3, (int(inside.sum()), 2))
        fit = fit_lattice(points, expected_pitch=PITCH) if len(points) >= 6 else None
        recorded = np.array(rendered.recorded_left_top_um[name], dtype=float)
        if name == shift_tile:
            recorded = recorded + shift_um
        obs.append(TileObservation(name, tuple(recorded), extent, fit))
    return obs


def test_a_thin_tile_a_stage_error_past_half_a_pitch_has_moved_is_still_warned_about():
    """A lattice constraint from a tile fitted on seven sites still reaches the whole-vector choice, so a stage error
    that picks the wrong vector is reported; with the constraint removed the tile is simply wrong, and silent."""
    rendered, _ = build_well(rows=3, cols=3, overlap=0.10, seed=7, tile=(600, 600), stage_jitter_um=15.0)
    thin = "F0"
    clean = _tile_observations(rendered)
    assert sum(next(o for o in clean if o.tile_id == thin).fit.inlier_mask) < 20, "F0 must be a thin fit here"
    shifted = _tile_observations(rendered, shift_tile=thin, shift_um=(0.62 * PITCH, 0.0))
    kwargs = dict(images=rendered.images, pixel_size_um=PX, pitch_um=PITCH)
    assert tr.register_tiles(clean, **kwargs).warnings == ()
    warnings = tr.register_tiles(shifted, **kwargs).warnings
    assert any(f"{thin}-" in w and "whole-vector" in w for w in warnings), warnings


def test_every_pair_a_thin_tile_is_in_makes_a_lattice_constraint():
    """The thin tiles of the 4.3 um/px plate (fits on 6 to 8 sites) are no longer left without one."""
    rendered, _ = build_well(rows=3, cols=3, overlap=0.10, seed=7, tile=(600, 600), stage_jitter_um=15.0)
    obs = _tile_observations(rendered)
    thin = {o.tile_id for o in obs if o.fit is not None and o.fit.ok and sum(o.fit.inlier_mask) < 20}
    assert thin, "the plate must hold a tile fitted from few sites for this to measure anything"
    constraints, skipped = lattice_phase_constraints(obs)
    touched = {t for c in constraints if c.source == LATTICE for t in (c.i, c.j)}
    assert thin <= touched, (thin - touched, skipped)
