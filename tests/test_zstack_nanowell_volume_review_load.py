"""Review's Nanowells page reads a whole-volume run's output as the run wrote it, end to end.

``tests/test_zstack_nanowell_volume_run.py`` runs ``process_microscopy.main`` on a rendered plate of seven-plane stacks whose cells
were painted by a program that knows each voxel, and reads the files back with ``csv`` and ``pandas``. This file reads the same
run, built by that file's own ``Plate`` and ``Runs``, through the readers the page uses (``load_nanowell_data``,
``site_metrics``, ``tile_read``, ``z_bar_compute``) and asserts what the page would draw: the count per nanowell, the cell
volume metric in µm³, and the plane each tile's image is read on. No results file is written by hand.
"""
from __future__ import annotations

import numpy as np
import pytest

pytest.importorskip("PySide6")

from review.domain.z_view import ZRead, ZView  # noqa: E402
from review.features.nanowell import z_bar_compute  # noqa: E402
from review.features.nanowell.collect import is_volume, load_nanowell_data  # noqa: E402
from review.features.nanowell.image_compute import tile_read  # noqa: E402
from review.features.nanowell.series_compute import site_metrics  # noqa: E402
from tests._nanowell_run_fixture import PX  # noqa: E402
from tests.test_nanowell_registration_reuse import WELL  # noqa: E402
from tests.test_zstack_nanowell_volume_run import (  # noqa: E402
    CELLS, EXPECTED_COUNTS, LEAN_ADDRESS, LOCATING, TP, Z_STEP_UM, Plate, Runs)


@pytest.fixture(scope="module")
def plate(tmp_path_factory):
    return Plate(tmp_path_factory.mktemp("n12r"))


@pytest.fixture(scope="module")
def runs(plate):
    return Runs(plate)


@pytest.fixture(scope="module")
def data(runs):
    out = runs.volume("--z_step_um", str(Z_STEP_UM))
    loaded = load_nanowell_data(out)
    assert loaded is not None
    return loaded


def _by_nanowell(data, column):
    """``{(nw_q, nw_r): value}`` of *column* over the measured nanowells of the page's per-site table, a nanowell with no value left out."""
    metrics = site_metrics(data)
    metrics = metrics[metrics[column].notna()]
    return {(int(q), int(r)): float(v) for q, r, v in zip(metrics["nw_q"], metrics["nw_r"], metrics[column])}


def test_the_page_counts_each_nanowell_as_painted(data):
    """The page's per-nanowell count (``site_metrics``' ``n``) is the painted count in every measured nanowell, the stacked
    pair twice (a plane-by-plane count is 4, a footprint count 1), the seam cell and the leaning cell once, every other
    nanowell 0."""
    counts = _by_nanowell(data, "n")
    assert is_volume(data) and len(counts) > 100 and set(EXPECTED_COUNTS) <= set(counts)
    assert counts == {a: float(EXPECTED_COUNTS.get(a, 0)) for a in counts}


def test_the_cell_volume_metric_is_the_painted_volume_in_micrometres(data, plate):
    """The page's cell volume is the mean of a nanowell's cells' volumes in µm³: voxels painted x pixel area x Z step. A (one
    cell, 103 voxels) is 103 x 4.3 x 4.3 x 2.0; the stacked pair's is the mean of its two cells' (a sum, 5,473, is twice it); the
    seam cell's is the blend's, held to 15 % as the run file holds it. Every nanowell without cells has no volume."""
    volume = _by_nanowell(data, "volume")
    per_voxel = PX * PX * Z_STEP_UM
    assert volume[CELLS["A"][0]] == pytest.approx(len(plate.truth["A"]) * per_voxel)
    assert volume[CELLS["P1"][0]] == pytest.approx((len(plate.truth["P1"]) + len(plate.truth["P2"])) / 2 * per_voxel)
    assert volume[CELLS["S"][0]] == pytest.approx(len(plate.truth["S"]) * per_voxel, rel=0.15)
    assert LEAN_ADDRESS in volume and volume[LEAN_ADDRESS] > 0
    assert set(volume) == set(EXPECTED_COUNTS), "a value only where the nanowell has cells"


def test_the_z_bar_reads_every_tile_on_the_plane_the_run_located_it_on(data, runs):
    """Every tile's phase image is read on plane 3, the plane the run located the wells on (the grid's
    ``geometry_plane_index``), whatever the bar's opening plane is. On the full-stack run the two coincide (the middle of seven
    is 3), so the same plate is run again keeping planes 2 to 6: the page then opens on plane 4, the middle of those five,
    while a tile's image is still read on 3, and the cell of planes 0-1 is gone from the count (nothing of it is kept)."""
    tiles = [t["tile"] for t in data.grids[WELL][TP]["tiles"]]
    assert len(tiles) == 4
    assert {tile_read(data, WELL, TP, t, "") for t in tiles} == {ZRead("plane", LOCATING, acquisition=True)}
    assert z_bar_compute.opening_view(data) == ZView("plane", 3)
    ranged = load_nanowell_data(runs.volume("--z_range_index", "2:6", "--z_step_um", str(Z_STEP_UM)))
    assert ranged.z_block["plane_indices"] == [2, 3, 4, 5, 6]
    assert {tile_read(ranged, WELL, TP, t, "") for t in tiles} == {ZRead("plane", LOCATING, acquisition=True)}
    assert z_bar_compute.opening_view(ranged) == ZView("plane", 4)
    assert _by_nanowell(ranged, "n")[CELLS["P1"][0]] == 1.0
