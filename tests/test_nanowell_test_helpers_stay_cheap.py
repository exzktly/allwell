"""The nanowell lanes' synthetic-plate helpers stay cheap, and stay exactly what they were.

Most of the nanowell end-to-end lane's time was once these helpers rather than the pipeline under test.
``paint_cell`` tested every pixel of every tile for each cell it drew — 27 ms a cell, hundreds of cells a plate — so
in one profiled test 57 s of 80 were painting and 14 s the pipeline. And ``render_tiles``, ~1 s a well, was called
454 times across the lane for 165 distinct wells. Neither shows in any test's own logic, so nothing else notices
them coming back; these do.

Both speed-ups also promise *nothing changed*, which is the half that matters more: a painter that clips the wrong
pixel, or a cache that hands two tests the same arrays, would move numbers in a lane whose tests assert numbers.
The reference painter below is the whole-tile one, kept as the oracle.

The timing bounds are far from the measured figures in both directions (painting: 0.03 s measured, 1 s allowed,
~6.6 s before; a remembered render: ~2 ms measured, 0.3 s allowed, ~1.2 s before), so a loaded runner does not flake
them and a regression cannot slip under them.

The stack renderer (``tests/_nanowell_stack.py``, tracker row M11) is held the same way: its cost is one Gaussian
filter per plane per tile (a 2 x 2 well of five planes under M11's model: ~0.25 s measured, 2.5 s allowed), and its
focus plane is the rendered tile itself, byte for byte, so a stack test's "the focus plane" is the image the plate
was rendered as.

The 3-D painter (``paint_cell_3d``, tracker row N12) is held to the same two things: an oracle that tests every voxel of
every stack (voxels and returned counts equal, on the phase and the fluorescence stack) and a time bound. It tests the
bounding box of each ellipsoid only: 148 cells into the seven-plane stacks of a 2 x 2 well took 0.01 s measured against
0.5 s allowed, where the whole-stack oracle took 45 s for the same cells, so a painter that has gone back to whole
stacks fails the bound by two orders of magnitude and a loaded runner does not flake it.
"""

from __future__ import annotations

import copy
import time

import numpy as np

from tests import _nanowell_synth as synth
from tests._nanowell_run_fixture import PX, build_well, paint_cell
from tests._nanowell_stack import paint_cell_3d, stack_tiles

#: Tracker row M11's stack model at its stated values (``stack_tiles``' spec), noise off unless a test turns it on.
#: ``paint_cell_3d``: 148 ellipsoids into the seven-plane stacks of a 2 x 2 well (``_cells(n=100)``), measured in this container and allowed.
PAINT_3D_SECONDS_MEASURED, PAINT_3D_SECONDS_ALLOWED = 0.01, 0.5

M11_MODEL = dict(sigma_px_per_plane=1.5, contrast_per_plane=0.15, invert_beyond=3)


def _paint_by_whole_tile(rendered, site_um, *, dx_um=0.0, dy_um=0.0, radius_px=4.0, amount=0.35):
    """The painter as first written: every pixel of every tile tested. The oracle for ``paint_cell``."""
    cx, cy = site_um[0] + dx_um, site_um[1] + dy_um
    for name, image in rendered.images.items():
        left, top = rendered.true_left_top_um[name]
        yy, xx = np.mgrid[0:image.shape[0], 0:image.shape[1]]
        inside = np.hypot((xx + 0.5) * PX + left - cx, (yy + 0.5) * PX + top - cy) <= radius_px * PX
        image[inside] += amount


def _cells(rendered, n=120, seed=0):
    """Cells across and beyond the plate — in tiles, in overlaps, off every tile, and on pixel boundaries."""
    rng = np.random.default_rng(seed)
    lefts = [lt[0] for lt in rendered.true_left_top_um.values()]
    tops = [lt[1] for lt in rendered.true_left_top_um.values()]
    w, h = rendered.plan.extent_um
    cells = [((rng.uniform(min(lefts) - 40, max(lefts) + w + 40), rng.uniform(min(tops) - 40, max(tops) + h + 40)),
              float(rng.uniform(0.5, 9.0))) for _ in range(n)]
    cells += [((left + k * PX / 2, top + k * PX / 4), 4.0)
              for left, top in rendered.true_left_top_um.values() for k in range(-6, 6)]
    return cells


def test_paint_cell_paints_exactly_the_pixels_the_whole_tile_painter_paints():
    rendered, _ = build_well(tile=(300, 300), seed=5)      # small tiles: the oracle is the slow painter
    mine, oracle = copy.deepcopy(rendered), copy.deepcopy(rendered)
    for site, radius in _cells(rendered, n=60):
        paint_cell(mine, site, radius_px=radius)
        _paint_by_whole_tile(oracle, site, radius_px=radius)
    changed = sum(int((oracle.images[n] != rendered.images[n]).sum()) for n in oracle.images)
    assert changed > 1000, "the fixture painted almost nothing, so the comparison below would measure nothing"
    for name in oracle.images:
        assert np.array_equal(mine.images[name], oracle.images[name]), name


def test_painting_costs_the_cell_not_the_tile():
    rendered, _ = build_well(seed=5)
    cells = _cells(rendered, n=200)
    started = time.perf_counter()
    for site, radius in cells:
        paint_cell(rendered, site, radius_px=radius)
    took = time.perf_counter() - started
    assert took < 1.0, (f"painting {len(cells)} cells took {took:.2f} s: paint_cell is testing whole tiles again "
                        "rather than each blob's bounding box")


def test_a_remembered_render_is_the_render_byte_for_byte():
    plan = synth.TilePlan(2, 2, (300, 300), 0.1, PX)
    kwargs = dict(pitch_um=172.0, diameter_um=100.0, radius_um=200.0, rotation_deg=7.0, noise_sigma=0.05, seed=11,
                  cells=6)
    fresh = synth._render_tiles(plan, **kwargs)
    first = synth.render_tiles(plan, **kwargs)
    again = synth.render_tiles(plan, **kwargs)
    for name in fresh.images:
        assert np.array_equal(first.images[name], fresh.images[name]), name
        assert np.array_equal(again.images[name], fresh.images[name]), name


def test_each_caller_gets_its_own_tiles():
    """A test paints into the tiles it is handed. Were two tests handed the same arrays, the second would start
    from the first one's cells."""
    first, _ = build_well(seed=5)
    painted = next(iter(first.images))
    first.images[painted][:] = 0.0
    paint_cell(first, (100.0, 100.0))
    second, _ = build_well(seed=5)
    assert second.images is not first.images
    assert all(second.images[n] is not first.images[n] for n in first.images)
    assert second.images[painted].any(), "the second caller received the first caller's painted-over tile"


def test_rendering_a_well_already_rendered_costs_a_copy_not_a_render():
    build_well(seed=5)
    started = time.perf_counter()
    build_well(seed=5)
    took = time.perf_counter() - started
    assert took < 0.3, (f"rendering the same well a second time took {took:.2f} s: render_tiles is rendering again "
                        "rather than copying what this worker already rendered")


def test_an_argument_the_cache_cannot_key_on_is_rendered_not_remembered():
    """An array's repr is elided past a few elements, so two different arrays can share one: a key built from it
    could hand one test another's well. Such a call is rendered every time."""
    assert synth._plain([1, 2.5, "hex", None, (0.0, 1.0), [(1, 2)]])
    assert not synth._plain([np.zeros(3)])
    assert not synth._plain([(np.float64(1.0), np.zeros(2))])


def test_stack_tiles_is_cheap():
    rendered, _ = build_well(seed=5)
    started = time.perf_counter()
    stacks = stack_tiles(rendered, planes=5, focus_plane=2, noise=0.01, **M11_MODEL)
    took = time.perf_counter() - started
    assert {name: stack.shape for name, stack in stacks.items()} == {
        name: (5, *image.shape) for name, image in rendered.images.items()}
    assert took < 2.5, (f"stacking {len(stacks)} tiles of 5 planes took {took:.2f} s against ~0.25 s measured: "
                        "stack_tiles is doing more than one Gaussian filter per plane per tile")


def test_stack_tiles_focus_plane_is_the_rendered_tile():
    """Plane *focus* of every tile is its rendered image exactly when noise is 0, each tile on its own plane; every
    other plane differs from it, so a test that reads "the focus plane" cannot be handed a neighbour."""
    rendered, _ = build_well(seed=5)
    focus = {name: n % 5 for n, name in enumerate(rendered.images)}
    for options in ({}, M11_MODEL, {**M11_MODEL, "drift_px_per_plane": (0.3, 0.0)}):
        stacks = stack_tiles(rendered, planes=5, focus_plane=focus, **options)
        for name, image in rendered.images.items():
            assert np.array_equal(stacks[name][focus[name]], image), (name, options)
            others = [z for z in range(5) if z != focus[name]]
            assert all(not np.allclose(stacks[name][z], image, atol=1e-3) for z in others), (name, options)
    # Noise is on every plane, the focus plane included, and seeded: the same seed gives the same stacks.
    noisy = stack_tiles(rendered, planes=5, focus_plane=focus, noise=0.01, seed=3, **M11_MODEL)
    again = stack_tiles(rendered, planes=5, focus_plane=focus, noise=0.01, seed=3, **M11_MODEL)
    name = next(iter(rendered.images))
    assert not np.array_equal(noisy[name][focus[name]], rendered.images[name])
    assert all(np.array_equal(noisy[n], again[n]) for n in noisy)


def _paint_3d_by_whole_stack(rendered, stacks, site_um, *, z_centre, z_radius_planes, dx_um=0.0, dy_um=0.0,
                             radius_px=4.0, amount=0.35, fluor=None, fluor_amount=5.0):
    """The 3-D painter as first written: every voxel of every stack tested. The oracle for ``paint_cell_3d``."""
    cx, cy = site_um[0] + dx_um, site_um[1] + dy_um
    counts = {}
    for name, stack in stacks.items():
        left, top = rendered.true_left_top_um[name]
        zz, yy, xx = np.mgrid[0:stack.shape[0], 0:stack.shape[1], 0:stack.shape[2]]
        inside = ((((xx + 0.5) * PX + left - cx) ** 2 + ((yy + 0.5) * PX + top - cy) ** 2) / (radius_px * PX) ** 2
                  + ((zz - z_centre) / z_radius_planes) ** 2) <= 1.0
        stack[inside] += amount
        if fluor is not None:
            fluor[name][inside] += fluor_amount
        counts[name] = int(inside.sum())
    return counts


def test_paint_cell_3d_paints_exactly_the_voxels_the_whole_stack_painter_paints():
    """Cells in tiles, in overlaps and off every tile, with centres on and between planes, radii that reach past the
    first and last planes: every voxel, and the count returned for each tile, equal the oracle's."""
    rendered, _ = build_well(tile=(300, 300), seed=5)
    rng = np.random.default_rng(7)
    mine = stack_tiles(rendered, planes=7, focus_plane=3)
    oracle = copy.deepcopy(mine)
    zeros = {name: np.zeros_like(stack) for name, stack in mine.items()}
    mine_fluor, oracle_fluor = copy.deepcopy(zeros), copy.deepcopy(zeros)
    cells = [(site, float(rng.uniform(-1.0, 7.0)), float(rng.uniform(0.4, 3.5)), radius)
             for site, radius in _cells(rendered, n=20)]
    # Cells on a plane exactly (an integer centre), whose widest disc has pixels exactly on its edge: the bounding box must
    # include them, which a cell between planes (whose every disc is smaller than its widest) never tests.
    cells += [((left + k * PX / 2, top + k * PX / 4), 2.0, 1.5, 4.0)
              for left, top in rendered.true_left_top_um.values() for k in range(-6, 6)]
    # Cells centred on a pixel's centre exactly, with a whole-pixel radius: the pixels at ``centre +- radius`` are exactly on
    # the ellipse's edge in X and Y, and a bounding box tightened by one pixel on any side (every other cell above has its
    # centre between pixel centres, so its box has pixels of slack) would drop them.
    left, top = next(iter(rendered.true_left_top_um.values()))
    cells += [((left + (i + 0.5) * PX, top + (i + 0.5) * PX), 1.0, 1.0, r) for i in (50, 120) for r in (2.0, 3.0, 4.0, 5.0)]
    for site, z_centre, z_radius, radius in cells:
        options = dict(z_centre=z_centre, z_radius_planes=z_radius, radius_px=radius, fluor_amount=2.0)
        got = paint_cell_3d(rendered, mine, site, fluor=mine_fluor, **options)
        want = _paint_3d_by_whole_stack(rendered, oracle, site, fluor=oracle_fluor, **options)
        assert got == want
    painted = sum(int((oracle_fluor[n] != 0).sum()) for n in oracle)
    assert painted > 1000, "the fixture painted almost nothing, so the comparison below would measure nothing"
    for name in oracle:
        assert np.array_equal(mine[name], oracle[name]), name
        assert np.array_equal(mine_fluor[name], oracle_fluor[name]), name


def test_painting_a_3d_cell_costs_the_cell_not_the_stack():
    rendered, _ = build_well(seed=5)
    stacks = stack_tiles(rendered, planes=7, focus_plane=3)
    cells = _cells(rendered, n=100)
    started = time.perf_counter()
    for site, radius in cells:
        paint_cell_3d(rendered, stacks, site, z_centre=3.0, z_radius_planes=2.0, radius_px=radius)
    took = time.perf_counter() - started
    assert took < PAINT_3D_SECONDS_ALLOWED, (
        f"painting {len(cells)} 3-D cells took {took:.2f} s against ~{PAINT_3D_SECONDS_MEASURED} s measured: "
        "paint_cell_3d is testing whole stacks again rather than each ellipsoid's bounding box")
