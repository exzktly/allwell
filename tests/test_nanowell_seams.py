"""The fused nanowells are given an image to be counted on (``pipeline.nanowell_seams``).

An edge site (wholly inside one tile, short of the margin at the scan's outer edge) is measured on the tile that
holds it; a blend site (straddling a seam) on a seam tile blended from every tile that covers it, its row naming the
real tile covering most of its disk. These pin the assignment, the blend's pixels and its channels; the run's own
counting of a seam nanowell is pinned in ``test_nanowell_run.py``.
"""

from __future__ import annotations

from types import SimpleNamespace

import numpy as np

from pipeline import nanowell_seams as ns

PX = 1.0
DIAMETER = 20.0
#: Two 60 x 60 µm tiles overlapping by 10 µm along x: the seam band is x in [50, 60].
RECTS = {"L": (0.0, 0.0, 60.0, 60.0), "R": (50.0, 0.0, 110.0, 60.0)}


def _images(level_l=1.0, level_r=3.0):
    return {"L": np.full((60, 60), level_l, dtype=np.float32), "R": np.full((60, 60), level_r, dtype=np.float32)}


def _report(owners, edge=(), blend=()):
    return SimpleNamespace(owners=tuple(owners), edge_indices=tuple(edge), blend_indices=tuple(blend),
                           fused_indices=tuple(sorted((*edge, *blend))))


def test_an_edge_site_is_measured_on_the_tile_that_holds_it():
    # (15, 12): inside L with its 10 µm radius, but within a margin of L's top edge (the scan's outer edge).
    centres = np.array([[15.0, 12.0]])
    seams = ns.seam_tiles(_report([None], edge=[0]), centres, RECTS, _images(), DIAMETER, 30.0, 5.0, PX)
    assert seams.owners == ("L",) and seams.reported == {0: "L"} and not seams.images


def test_a_seam_site_gets_a_blended_tile_and_names_the_tile_covering_most_of_it():
    # (57, 30) straddles the seam; more of its disk lies in R (x 47-67: 3 µm of it left of R's edge at 50).
    centres = np.array([[57.0, 30.0]])
    seams = ns.seam_tiles(_report([None], blend=[0]), centres, RECTS, _images(), DIAMETER, 30.0, 4.0, PX)
    (tile,) = seams.images
    assert ns.is_seam_tile(tile) and seams.owners == (tile,) and seams.reported == {0: "R"}
    image, (left, top) = seams.images[tile], seams.positions[tile]
    assert np.isfinite(image).all()
    # The size of a real tile: the segmenter is only ever given whole tiles (tracker L3).
    assert image.shape == _images()["L"].shape
    # Pure L left of the seam band, pure R right of it, a blend between: sampled at the site's row.
    row = image[int(30.0 - top)]
    x = left + (np.arange(len(row)) + 0.5) * PX
    assert np.allclose(row[x < 49.0], 1.0) and np.allclose(row[x > 61.0], 3.0)
    between = row[(x > 51.0) & (x < 59.0)]
    assert between.size and (between > 1.0).all() and (between < 3.0).all()


def test_seam_sites_that_fit_one_tile_share_a_seam_tile_and_others_do_not():
    # A bin is a tile's extent less each site's disk and surround: 60 - 2 * (10 + 4) = 32 µm.
    centres = np.array([[55.0, 10.0], [55.0, 25.0], [55.0, 45.0]])
    seams = ns.seam_tiles(_report([None] * 3, blend=[0, 1, 2]), centres, RECTS, _images(), DIAMETER, 30.0, 4.0, PX)
    assert seams.owners[0] == seams.owners[1] != seams.owners[2] and all(map(ns.is_seam_tile, seams.owners))
    for i, owner in enumerate(seams.owners):           # every site lies inside its seam tile with its disk
        left, top = seams.positions[owner]
        h, w = seams.images[owner].shape
        x, y = centres[i]
        assert left <= x - DIAMETER / 2 and x + DIAMETER / 2 <= left + w * PX
        assert top <= y - DIAMETER / 2 and y + DIAMETER / 2 <= top + h * PX


def test_a_seam_tile_s_channel_is_blended_on_the_same_pixels_and_an_ordinary_tile_passes_through():
    centres = np.array([[57.0, 30.0]])
    seams = ns.seam_tiles(_report([None], blend=[0]), centres, RECTS, _images(), DIAMETER, 30.0, 4.0, PX)
    (tile,) = seams.images
    gfp = _images(10.0, 30.0)
    channels = seams.channels({"GFP": gfp.get}, RECTS, PX)
    blended = channels["GFP"](tile)
    assert blended.shape == seams.images[tile].shape
    assert np.allclose(blended, 10.0 * seams.images[tile])          # the same weights, ten times the levels
    assert channels["GFP"]("L") is gfp["L"]
    missing = seams.channels({"RFP": {"L": gfp["L"]}.get}, RECTS, PX)
    assert missing["RFP"](tile) is None                              # a covering tile with no image: none


def test_nothing_fused_changes_nothing():
    centres = np.array([[20.0, 30.0]])
    seams = ns.seam_tiles(_report(["L"]), centres, RECTS, _images(), DIAMETER, 30.0, 4.0, PX)
    assert seams.owners == ("L",) and not seams.images and not seams.reported


def test_a_blend_whose_square_rounds_up_is_centred_on_the_site_and_the_square_is_the_one_the_memory_counts():
    """At 0.7 µm a 450-pixel side asked of ``fused_crop`` comes back 451 pixels across (``ceil(450 * 0.7 / 0.7)``), and
    ``blend_square`` says so. A 450 × 449 seam tile is cut from that square 0 columns and 1 row in (``(451 - 449) // 2``), so its
    top edge is the square's own (``centre - side / 2``) plus one pixel; an offset taken from the tile's own longer side (450)
    would cut it a row higher and put the tile a whole pixel off."""
    px, nw, nh = 0.7, 450, 449
    side, n = ns.blend_square(nw, nh, px)
    assert (side, n) == (450 * 0.7, 451)
    rng = np.random.default_rng(1)
    big = rng.normal(size=(2, 1000, 1000)).astype(np.float32) + 100.0
    centre = (350.0, 350.0)
    image, (left, top) = ns._blend(centre, (nw * px, nh * px), {"A": (big, 0.0, 0.0)}, px)
    assert image.shape == (2, nh, nw)
    assert left == np.float64(centre[0] - side / 2)                          # 451 - 450 = 1: no whole pixel to cut
    assert abs(top - (centre[1] - side / 2 + px)) < 1e-9                      # 451 - 449 = 2: one pixel in
