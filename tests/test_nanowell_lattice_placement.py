"""A tile is placed by its lattice only when its own lattice fit can carry the step (tracker G5).

A lattice constraint between two tiles reaches across the whole step between them, 8 to 11 lattice vectors, so
an error in a fitted basis is multiplied by that step. A tile in a corner the array barely covers is fitted from
a handful of sites; its basis and the phase origin read through it are off by several micrometres with a residual
that does not show it, and the constraint claimed a quarter of a pixel while being off by up to 6.4 px (28 um).
The truth here is the rendered plate's own tile positions, not anything the fit says about itself.
"""

from __future__ import annotations

import numpy as np
import pytest

from pipeline import nanowell_run as nr
from pipeline.nanowell_lattice import fit_lattice
from pipeline.tile_register import LATTICE, MIN_LATTICE_INLIERS, TileObservation, lattice_phase_constraints
from tests._nanowell_run_fixture import PITCH, PX, build_well

SETTINGS = nr.NanowellSettings("100um")
# The plates tracker G5 measured on: 600 px tiles, 15 um of stage jitter.
PLATES = [dict(rows=3, cols=3, overlap=0.10, seed=7), dict(rows=3, cols=3, overlap=0.10, seed=3),
          dict(rows=2, cols=4, overlap=0.05, seed=2)]


def _located(plate):
    rendered, record = build_well(tile=(600, 600), stage_jitter_um=15.0, **plate)
    loc = nr.locate_timepoint("T0", record, "A01", rendered.images, SETTINGS)
    assert loc.status == nr.OK, loc.reason
    return rendered, loc


@pytest.mark.parametrize("plate", PLATES, ids=lambda p: f"{p['rows']}x{p['cols']}-ov{p['overlap']}-seed{p['seed']}")
def test_a_tile_the_lattice_or_an_overlap_placed_is_within_a_pixel_of_the_rendered_truth(plate):
    rendered, loc = _located(plate)
    error = {k: np.subtract(loc.positions[k], rendered.true_left_top_um[k]) for k in loc.positions}
    common = np.median(np.array(list(error.values())), axis=0)
    sources = {t["tile"]: t["source"] for t in loc.grid["tiles"]}
    placed = {k: float(np.linalg.norm(e - common) / PX) for k, e in error.items() if sources[k] != "recorded"}
    assert placed, "no tile was placed by measurement"
    assert max(placed.values()) < 1.0, {k: round(v, 2) for k, v in placed.items() if v >= 1.0}


def test_a_corner_tile_fitted_from_a_few_sites_makes_no_lattice_constraint_and_says_why():
    rendered, _ = _located(PLATES[0])
    sites = rendered.sites_um
    extent = rendered.plan.extent_um
    rng = np.random.default_rng(0)
    obs = []
    for name, (left, top) in rendered.true_left_top_um.items():
        inside = ((sites[:, 0] > left) & (sites[:, 0] < left + extent[0])
                  & (sites[:, 1] > top) & (sites[:, 1] < top + extent[1]))
        points = sites[inside] - (left, top) + rng.normal(0, 0.3, (int(inside.sum()), 2))
        fit = fit_lattice(points, expected_pitch=PITCH) if len(points) >= 6 else None
        obs.append(TileObservation(name, rendered.recorded_left_top_um[name], extent, fit))
    thin = {o.tile_id for o in obs if o.fit is not None and o.fit.ok and sum(o.fit.inlier_mask) < MIN_LATTICE_INLIERS}
    assert thin, "the plate must hold a tile fitted from too few sites for this to measure anything"
    constraints, skipped = lattice_phase_constraints(obs)
    touched = {t for c in constraints if c.source == LATTICE for t in (c.i, c.j)}
    assert not touched & thin
    assert all(any(f"{t}" in s and "too few sites" in s for s in skipped) for t in thin)
