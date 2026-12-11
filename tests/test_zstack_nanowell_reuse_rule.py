"""A located result taken from a named folder must have been found on the image this run locates on (row N1).

No rendering: the ``located.npz`` files are written with ``nanowell_located``'s own encoder from a ``Located`` that holds
only a grid block and tile positions, which is all ``refuse_unfitting_folder`` reads.
"""
from __future__ import annotations

import numpy as np

from pipeline import nanowell_located as nl
from pipeline import nanowell_run as nr
from pipeline import nanowell_tiles as ntl
from pipeline.zstack import ZSpec

WELL, TP = "A01", "0h"
TILES = ("F0", "F1")
RECORD = {"tiles": [{"well": WELL, "timepoint": TP, "field": f, "mosaic_xy_px": [0.0, 0.0], "stage_xy_um": None}
                    for f in TILES],
          "timepoints": {TP: {"tile_size_px": {"x": 8, "y": 8}, "pixel_size_um": {"x": 1.0, "y": 1.0},
                              "declared_overlap_percent": {"x": 10, "y": 10}}}}
BEST = ntl.GEOMETRY_PHASE_BEST_FOCUS


def _folder(tmp_path, rule: str | None, *, grid_extra: dict | None = None):
    """An output folder whose located result for the well was found on *rule* (``None``: written before the rule)."""
    grid = {"grid_status": "complete", **(grid_extra or {})}
    if rule is not None:
        grid[ntl.GEOMETRY_IMAGE_KEY] = rule
    located = nr.Located(timepoint=TP, status=nr.OK, grid=grid, positions={f: (0.0, 0.0) for f in TILES})
    nl.write_located(nl.located_path(tmp_path / "nanowells", WELL), {TP: nl.encode_located(located)})
    return tmp_path


def _refusals(folder, rule: str) -> list[str]:
    said: list[str] = []
    nl.refuse_unfitting_folder(folder, [(WELL, "A01.zip")], lambda _zip: RECORD, said.append, geometry_image=rule)
    return said


def test_a_folder_located_under_another_rule_is_refused_naming_both(tmp_path):
    (said,) = _refusals(_folder(tmp_path, ntl.GEOMETRY_PAGE0), BEST)
    assert "A01 at 0h: the folder's wells were located on page 0, this run locates them on the phase channel's " \
           "best-focus plane of each tile" in said
    (reverse,) = _refusals(_folder(tmp_path / "b", BEST), ntl.GEOMETRY_PAGE0)
    assert "A01 at 0h: the folder's wells were located on the phase channel's best-focus plane of each tile, " \
           "this run locates them on page 0" in reverse


def test_a_folder_from_before_the_rule_fits_a_two_d_run(tmp_path):
    folder = _folder(tmp_path, None)
    assert _refusals(folder, ntl.GEOMETRY_PAGE0) == []
    assert len(_refusals(folder, BEST)) == 1                     # an absent key is page 0, so a stack run is refused
    assert _refusals(_folder(tmp_path / "b", BEST), BEST) == []


def test_a_timepoint_that_was_not_located_says_nothing_about_the_rule(tmp_path):
    """``run_well`` keeps an empty grid for a timepoint it did not locate; the rule cannot be read off nothing."""
    located = nr.Located(timepoint=TP, status=nr.NO_LATTICE, grid={}, positions={})
    nl.write_located(nl.located_path(tmp_path / "nanowells", WELL), {TP: nl.encode_located(located)})
    assert _refusals(tmp_path, BEST) == []


def test_a_stored_placement_from_page0_is_not_reused_by_a_best_focus_run():
    """The registration key hashes every tile's pixels, so placements solved on page 0 of a stack are not taken by a
    run that locates on each tile's best-focus plane, with nothing added to the key."""
    rng = np.random.default_rng(3)
    stacks = {tile: rng.normal(size=(5, 16, 16)).astype(np.float32) for tile in TILES}
    focus = {"F0": 3, "F1": 1}
    settings = nr.NanowellSettings("100um")

    def key(images):
        return nr.registration_key(RECORD, WELL, TP, images, settings, 172.0, "hex")

    page0 = key({t: s[0] for t, s in stacks.items()})
    best = key({t: s[focus[t]] for t, s in stacks.items()})
    assert page0 != best
    assert best == key({t: s[focus[t]].copy() for t, s in stacks.items()})
    placement = {"registration": {"key": page0, "tile_lattice_fits": 2},
                 "tiles": [{"tile": t, "left_um": 0.0, "top_um": 0.0} for t in TILES]}
    assert nr.stored_placement([("earlier", placement)], page0, list(TILES)) is not None
    assert nr.stored_placement([("earlier", placement)], best, list(TILES)) is None


def test_stamp_leaves_an_empty_grid_empty_and_a_two_d_run_unchanged():
    """``run_well`` tells a timepoint that was not located by its empty grid, and a 2-D run's record is unchanged."""
    stack_run = ntl.TileReads(None, {}, ZSpec("max"))
    assert stack_run.stamp(TP, {}) == {}
    located = {"tiles": [{"tile": "F0"}]}
    assert stack_run.stamp(TP, located)[ntl.GEOMETRY_IMAGE_KEY] == BEST
    for none in (None, ZSpec(None)):
        grid = {"tiles": [{"tile": "F0"}], "status": "ok"}
        assert ntl.TileReads(None, {}, none).stamp(TP, grid) == {"tiles": [{"tile": "F0"}], "status": "ok"}
