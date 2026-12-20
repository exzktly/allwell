"""A nanowell run under *Whole volume* on rendered stacks with known answers, end to end.

``tests/test_zstack_nanowell_volume.py`` holds the measure's contract on small arrays, and ``test_zstack_nanowell_preview.py``
the preview. Nothing there runs the whole of ``process_microscopy.main`` on a rendered plate whose cells were painted
by a program that knows where each voxel is. This does: a 2 x 2 well of seven-plane stacks (``tests/_nanowell_stack.py``)
carrying five cells painted by ``paint_cell_3d``, run through ``main`` under ``--z_handling volume`` with a threshold
stand-in for Cellpose's 3-D model (no Cellpose in CI), and read back from the files it wrote.

The cells, each in a nanowell of its own, chosen so that the plausible wrong answers differ from the right one:

* **A**, one ellipsoid over three planes (2 to 4): 1 cell.
* **P1** and **P2**, two cells in *one* nanowell at the same XY, on planes 0-1 and 5-6 with empty planes between: the
  right count is 2. Counted plane by plane the nanowell holds 4 (two planes of each), and counted by footprint (the
  planes projected) 1, so both wrong counts fail.
* **S**, a cell in the one nanowell no tile holds whole (it is in the seam between all four): 1 cell, from the fused
  site, not one per tile that sees part of it.
* **L**, a cell that leans: seven discs, one on each plane, from the corner of the nanowell's crop on plane 0 (9 pixels out
  on each axis, 55 µm from its centre) to the opposite corner on plane 6. The voxel-mean centroid is at the nanowell's
  centre; plane 0's centroid is beyond the counting circle (0.9 of the radius, 44 µm), and still inside the crop a
  segmenter is given (the crop is a square, 1.2 radii each way, so only its corners are out there). A centroid taken
  from the first plane drops this cell.

Every other nanowell is empty and must count 0. Each tile is sharp on plane 3, so "the locating plane" is a plane the run found rather than the first.

Most runs use ``--nanowell_segment_scale tile``; one test (``test_the_default_segmenter_scale_gives_the_same_counts_and_
fluorescence``) runs at the default, and both exist for a reason. The default (``levelled``) sets everything outside each
nanowell's interior circle flat before the segmenter sees it, so a cell can never have a centroid outside the circle there
and the leaning cell could not tell a first-plane centroid from the voxel mean: the tile-scale runs are where that cell
(and the Break-it of taking the first plane's centroid) is measured. The default-scale run is what a person who never
opens the option gets, and it must count and measure the other cells the same. A, P1, P2 and S lie inside their circles
and read the same under either scale; the leaning cell's volume does not (the default clips it).

``--nanowell_empty_well A01`` is passed because without a named empty well the run has nothing to take the plate's
background from and confluence is blank, which the confluence test below reads.

The runs are made once per module (each is seconds) and each test reads what it needs from them.
"""
from __future__ import annotations

import csv
import json
from collections import Counter

import numpy as np
import pandas as pd
import pytest

from pipeline import nanowell_measure as nm
from pipeline import nanowell_tiles as ntl
from tests._nanowell_run_fixture import PX, build_well, threshold_segmenter
from pipeline import cellpose
from tests._nanowell_stack import paint_cell_3d, stack_tiles, stand_in_segment_volume, write_stack_archive
from tests.test_nanowell_registration_reuse import WELL, _run
from util.acquisition_record import write_record_file

TP = "0h"
DEPTH = 7
LOCATING = 3
Z_STEP_UM = 2.0
#: What a painted cell adds to the phase stack, a voxel. Measured, not chosen by eye: the highest background voxel in the
#: tiles (the nanowell rims) is 1.068 and the lowest painted voxel is 1.337, which are 0.132 below and 0.137 above the
#: stand-in segmenter's threshold of 1.2, so the threshold separates the two exactly. A stronger cell is easier to threshold and wrecks the locating plane: with 3.0 two tiles' best
#: focus moved to plane 0, because a cell painted on a blurred plane has sharp edges, and no lattice was then found.
PHASE_AMOUNT = 1.0

#: name -> (nanowell address, painter keywords, fluorescence excess a voxel)
CELLS = {
    "A": ((4, 3), dict(z_centre=3.0, z_radius_planes=1.5), 5.0),
    "P1": ((-5, 4), dict(z_centre=0.5, z_radius_planes=1.0), 5.0),
    "P2": ((-5, 4), dict(z_centre=5.5, z_radius_planes=1.0), 8.0),      # a different excess: the two cannot be mixed up
    "S": ((0, 0), dict(z_centre=3.0, z_radius_planes=1.2), 5.0),
}
LEAN_ADDRESS = (2, 3)
LEAN_OFFSET_PX, LEAN_RADIUS_PX = 9.0, 3.0
#: What each nanowell must count; every other measured nanowell counts 0.
EXPECTED_COUNTS = {(4, 3): 1, (-5, 4): 2, (0, 0): 1, LEAN_ADDRESS: 1}


def _lean_paints():
    """The leaning cell's seven discs: ``(plane, dx_um, dy_um)``, one plane each, 9 pixels out on both axes from the nanowell's
    centre on plane 0 (12.7 pixels, 55 µm, from it) to 9 pixels out the other way on plane 6; each overlaps the next by a
    third of its width, and all lie inside the crop a segmenter is given (13.8 pixels each way)."""
    step = 2 * LEAN_OFFSET_PX / (DEPTH - 1)
    return [(k, (LEAN_OFFSET_PX - step * k) * PX, (LEAN_OFFSET_PX - step * k) * PX) for k in range(DEPTH)]


def _voxels(rendered, tile, site, **paint):
    """``(z, y, x)`` of every voxel the painter puts in *tile*'s stack for the cell: the cell on its own in an empty stack."""
    shape = (DEPTH, *rendered.images[tile].shape)
    alone = {tile: np.zeros(shape, dtype=np.float32)}
    counts = paint_cell_3d(rendered, alone, site, amount=1.0, **paint)
    where = np.nonzero(alone[tile])
    assert counts[tile] == len(where[0]), "the painter's returned count is the voxels it painted"
    return where


class Plate:
    """The rendered, painted well and the truth about what is in it."""

    def __init__(self, root):
        self.root = root
        rendered, self.record = build_well(overlap=0.03, timepoint=TP)
        self.rendered = rendered
        site_of = dict(zip(rendered.array.addresses, rendered.sites_um))
        self.phase = stack_tiles(rendered, focus_plane=LOCATING, planes=DEPTH)
        self.fluor = {t: np.stack([np.full(s.shape[1:], 10.0 * (z + 1), dtype=np.float32) for z in range(DEPTH)])
                      for t, s in self.phase.items()}
        self.painted: dict = {}                 # cell -> {tile: voxels painted there}
        self.truth: dict = {}                   # cell -> the plane of each of its voxels, as the tile that sees it whole has it
        for name, (address, paint, excess) in CELLS.items():
            site = site_of[address]
            counts = paint_cell_3d(rendered, self.phase, site, amount=PHASE_AMOUNT, fluor=self.fluor, fluor_amount=excess, **paint)
            holder = max(counts, key=counts.get)
            self.painted[name] = counts
            self.truth[name] = _voxels(rendered, holder, site, **paint)[0]
        self.lean_site = site_of[LEAN_ADDRESS]
        for plane, dx, dy in _lean_paints():
            paint_cell_3d(rendered, self.phase, self.lean_site, z_centre=float(plane), z_radius_planes=0.9, dx_um=dx, dy_um=dy,
                          radius_px=LEAN_RADIUS_PX, amount=PHASE_AMOUNT)
        self.counts_of_p1_and_p2 = [Counter(self.truth[n].tolist()) for n in ("P1", "P2")]

    def archive(self, name, phase, fluor):
        plate = self.root / name
        (plate / "in").mkdir(parents=True)
        write_stack_archive(plate / "in" / f"{WELL}.zip", phase, fluor=fluor, timepoint=TP, scratch=self.root)
        write_record_file(plate / "in" / "acquisition.json", self.record)
        return plate


@pytest.fixture(scope="module")
def plate(tmp_path_factory):
    return Plate(tmp_path_factory.mktemp("n12"))


def _real_factory_over_a_stand_in():
    """``nm.cellpose_volume_segmenter`` itself (the factory the run calls, which hands the plan's method and anisotropy to
    ``cellpose.segment_volume``), built over a 2-D stand-in that can name itself for the mask cache, as the real 2-D
    segmenter can: ``_run`` replaces ``nm.cellpose_segmenter`` with a bare function that cannot."""
    real = nm.cellpose_volume_segmenter

    def build(diameter_px, plan, **options):
        two_d = threshold_segmenter()
        two_d.cache_identity = lambda: "threshold stand-in"
        with pytest.MonkeyPatch.context() as inner:
            inner.setattr(nm, "cellpose_segmenter", lambda *a, **k: two_d)
            return real(diameter_px, plan, **options)
    return build


class Runs:
    """Each run of the plate, made once: under a flag set, or on a 2-D archive made of the plate's planes."""

    def __init__(self, plate):
        self.plate, self.done = plate, {}
        self.engine_calls: dict = {}           # run key -> [(native_3d, anisotropy)] the engine was asked for

    def _make(self, key, plate_dir, *flags, scale="tile"):
        if key not in self.done:
            calls = self.engine_calls.setdefault(key, [])
            with pytest.MonkeyPatch.context() as mp:
                mp.setattr(cellpose, "segment_volume", stand_in_segment_volume(1.2, calls))
                mp.setattr(nm, "cellpose_volume_segmenter", _real_factory_over_a_stand_in())
                self.done[key] = _run(mp, plate_dir, f"out_{key}", "--nanowell_empty_well", WELL,
                                       *(("--nanowell_segment_scale", scale) if scale else ()), *flags)
        return self.done[key]

    def volume(self, *flags):
        key = "volume" + "".join(flags).replace(":", "_")
        return self._make(key, self._stacks(), "--z_handling", "volume", *flags)

    def volume_at_default_scale(self, *flags):
        """The volume run with no ``--nanowell_segment_scale``: what a person who never opens that option gets."""
        return self._make("volume_default_scale" + "".join(flags).replace(":", "_"), self._stacks(), "--z_handling", "volume",
                          *flags, scale=None)

    def stacks_without_handling(self):
        return self._make("stacks_two_d", self._stacks())

    def planar(self, name, plane):
        """A run on a 2-D archive of every tile's *plane* (no Z handling): the oracle of what a stack's read of it must be."""
        p = self.plate
        return self._make(name, p.archive(name, {t: s[plane] for t, s in p.phase.items()},
                                          {t: s[plane] for t, s in p.fluor.items()}))

    def _stacks(self):
        if not hasattr(self, "_dir"):
            self._dir = self.plate.archive("stacks", self.plate.phase, self.plate.fluor)
        return self._dir


@pytest.fixture(scope="module")
def runs(plate):
    return Runs(plate)


def _sites(out):
    rows = list(csv.DictReader((out / "nanowells" / f"{WELL}.csv").open()))
    return {(int(r["nw_q"]), int(r["nw_r"])): r for r in rows}


def _cells(out):
    return pd.read_csv(out / f"measurements_{WELL}.csv.gz")


def _in_nanowell(cells, address):
    return cells[(cells["nw_q"] == address[0]) & (cells["nw_r"] == address[1])]


# ── the fixture itself ───────────────────────────────────────────────────────────────────────────────────────────
def test_the_fixture_makes_the_wrong_counts_differ_from_the_right_one(plate):
    """The stacked pair is the case the three ways of counting disagree on: 2 as 3-D objects, 4 plane by plane, 1 by footprint."""
    from scipy import ndimage

    site = dict(zip(plate.rendered.array.addresses, plate.rendered.sites_um))[CELLS["P1"][0]]
    tile = next(t for t, n in plate.painted["P1"].items() if n == max(plate.painted["P1"].values()))
    both = np.zeros((DEPTH, *plate.rendered.images[tile].shape), dtype=np.float32)
    for name in ("P1", "P2"):
        paint_cell_3d(plate.rendered, {tile: both}, site, amount=1.0, **CELLS[name][1])
    mask = both > 0
    assert ndimage.label(mask)[1] == 2
    assert sum(ndimage.label(mask[z])[1] for z in range(DEPTH)) == 4
    assert ndimage.label(mask.any(axis=0))[1] == 1


def test_the_painted_cells_are_where_the_cases_need_them(plate, runs):
    """A cell of one plane would make a per-plane count and a 3-D count agree; each case here spans the planes it should.
    And the leaning cell is one whose first plane and whole body disagree about which nanowell it is in: inside the crop a
    segmenter is given (1.2 of the radius) the first plane's mean is beyond the counting circle (0.9 of the radius) and the
    voxel mean is well inside it."""
    planes = {name: sorted(set(z.tolist())) for name, z in plate.truth.items()}
    assert planes == {"A": [2, 3, 4], "P1": [0, 1], "P2": [5, 6], "S": [2, 3, 4]}
    radius = float(_sites(runs.volume("--z_step_um", str(Z_STEP_UM)))[LEAN_ADDRESS]["radius_um"])    # its fitted radius (49.07)
    tile = next(t for t, (left, top) in plate.rendered.true_left_top_um.items()
                if left <= plate.lean_site[0] - 60 and plate.lean_site[0] + 60 <= left + plate.rendered.plan.extent_um[0]
                and top <= plate.lean_site[1] - 60 and plate.lean_site[1] + 60 <= top + plate.rendered.plan.extent_um[1])
    left, top = plate.rendered.true_left_top_um[tile]
    alone = {tile: np.zeros((DEPTH, *plate.rendered.images[tile].shape), dtype=np.float32)}
    for plane, dx, dy in _lean_paints():
        paint_cell_3d(plate.rendered, alone, plate.lean_site, z_centre=float(plane), z_radius_planes=0.9, dx_um=dx, dy_um=dy,
                      radius_px=LEAN_RADIUS_PX, amount=1.0)
    z, y, x = np.nonzero(alone[tile])
    x_um, y_um = (x + 0.5) * PX + left - plate.lean_site[0], (y + 0.5) * PX + top - plate.lean_site[1]
    crop = (abs(x_um) <= 1.2 * radius) & (abs(y_um) <= 1.2 * radius)
    first = crop & (z == 0)
    assert np.hypot(x_um[first].mean(), y_um[first].mean()) > 0.9 * radius + 8.0, (
        "the first plane's centroid must be outside the counting circle")
    assert np.hypot(x_um[crop].mean(), y_um[crop].mean()) < 0.9 * radius / 2, "the voxel mean must be well inside it"
    assert first.sum() == (z == 0).sum() > 0, "no part of the first plane's disc is outside the crop"


# ── the counts ───────────────────────────────────────────────────────────────────────────────────────────────────
def test_known_counts_per_nanowell(runs):
    """The site table's ``n_cells`` is the painted count in every measured nanowell, empty ones 0: the cell over three
    planes once, the stacked pair twice (a per-plane count gives 4, a footprint count 1), the seam cell once, the cell
    that leans across the nanowell's border on its first plane once."""
    sites = _sites(runs.volume("--z_step_um", str(Z_STEP_UM)))
    measured = {a: r for a, r in sites.items() if r["n_cells"] != ""}
    assert len(measured) > 100 and set(EXPECTED_COUNTS) <= set(measured)
    got = {a: int(r["n_cells"]) for a, r in measured.items()}
    assert got == {a: EXPECTED_COUNTS.get(a, 0) for a in measured}
    assert sites[(0, 0)]["fused"] == "True", "the seam nanowell is the fused one"


def test_known_integrated_fluorescence_over_the_volume(runs, plate):
    """``GFP_integrated`` is, per nanowell, the fluorescence over its interior in every plane less each plane's own floor
    (``pipeline.nanowell_measure``'s site fluorescence), summed over the planes; the floor here is the flat 10 a plane
    (x plane number + 1) the stacks carry, so what is left is the painted excess: 5 a voxel for A, and 5 a voxel of P1 plus
    8 a voxel of P2 for their nanowell. That read does not depend on the segmentation at all, so its exactness says the
    painter's voxel counts and the planes read are right, not that the segmenter found the voxels. The total cannot tell
    P1 from P2 (they have the same number of voxels), so the per-cell ``GFP_mean_intensity`` is asserted too: the cell
    on planes 0-1 (P1, floor 15, excess 5) is 20.0 and the one on planes 5-6 (P2, floor 65, excess 8) is 73.0, A (planes
    2-4, floor 40, excess 5) is 45.0. Swapping the two excesses gives 23.0 and 70.0. The seam's is read from the blend of four tiles, which interpolates its edge voxels: it is held to
    6 % (measured 1.3 %), as the same fused read is in ``test_zstack_nanowell_volume.py``. The leaning cell was painted
    into no fluorescence stack, and every empty nanowell is 0."""
    out = runs.volume("--z_step_um", str(Z_STEP_UM))
    sites = _sites(out)
    voxels = {name: int(len(z)) for name, z in plate.truth.items()}
    got = {a: float(r["GFP_integrated"]) for a, r in sites.items() if r["n_cells"] != ""}
    assert got[(4, 3)] == pytest.approx(5.0 * voxels["A"], abs=1e-6)
    assert got[(-5, 4)] == pytest.approx(5.0 * voxels["P1"] + 8.0 * voxels["P2"], abs=1e-6)
    assert got[(0, 0)] == pytest.approx(5.0 * voxels["S"], rel=0.06)
    assert got[LEAN_ADDRESS] == 0.0
    cells = _cells(out)
    pair = _in_nanowell(cells, (-5, 4)).sort_values("centroid_z_um")
    assert pair["GFP_mean_intensity"].tolist() == pytest.approx([20.0, 73.0], abs=1e-6), "P1 (planes 0-1) then P2 (planes 5-6)"
    assert _in_nanowell(cells, (4, 3))["GFP_mean_intensity"].tolist() == pytest.approx([45.0], abs=1e-6)
    elsewhere = {a: v for a, v in got.items() if a not in (*(c[0] for c in CELLS.values()), LEAN_ADDRESS)}
    assert len(elsewhere) > 100 and set(elsewhere.values()) == {0.0}


def test_the_default_segmenter_scale_gives_the_same_counts_and_fluorescence(runs, plate):
    """The run a person gets with ``--nanowell_segment_scale`` left alone (``levelled``, not the tile-scale the other tests
    use so the leaning cell can be told apart): every nanowell's ``n_cells`` is the painted count, and the integrated
    fluorescence of A, the stacked pair and the seam is what the tile-scale run gives. (The leaning cell's volume differs
    at this scale, which clips it; it is counted once and holds no fluorescence either way.)"""
    out = runs.volume_at_default_scale("--z_step_um", str(Z_STEP_UM))
    assert "segment_scale" in json.loads((out / "nanowells" / f"{WELL}_grid.json").read_text())["settings"], (
        "the run was made at the default scale, which the grid records")
    sites = _sites(out)
    measured = {a: r for a, r in sites.items() if r["n_cells"] != ""}
    assert len(measured) > 100 and set(EXPECTED_COUNTS) <= set(measured)
    assert {a: int(r["n_cells"]) for a, r in measured.items()} == {a: EXPECTED_COUNTS.get(a, 0) for a in measured}
    voxels = {name: int(len(z)) for name, z in plate.truth.items()}
    assert float(measured[(4, 3)]["GFP_integrated"]) == pytest.approx(5.0 * voxels["A"], abs=1e-6)
    assert float(measured[(-5, 4)]["GFP_integrated"]) == pytest.approx(5.0 * voxels["P1"] + 8.0 * voxels["P2"], abs=1e-6)
    assert float(measured[(0, 0)]["GFP_integrated"]) == pytest.approx(5.0 * voxels["S"], rel=0.06)


def test_known_cell_volumes_and_z_centres(runs, plate):
    """Each cell's row: its voxels and its Z centre against what the painter put in the planes the run kept.

    The run keeps every second plane of 1 to 5 (planes 1, 3 and 5): the stored stack has three planes, and a cell's
    position in it (0, 1, 2) is not its index on the acquisition axis (1, 3, 5), which is what ``centroid_z_index`` is.
    A is painted over planes 2 to 4, so only its plane 3 is kept (index 3, position 1); P1 only its plane 1, P2 only its
    plane 5 (indices 1 and 5, positions 0 and 2). With no Z step stated the volume is in voxels. The leaning cell breaks
    into one object a kept plane (its discs, 35 µm apart, no longer touch) and is not read. The seam cell is the
    blend's, so its volume is held to 15 % (measured 12 %); its Z centre is exact, since the blend moves nothing in Z."""
    out = runs.volume("--z_range_index", "1:5", "--z_step_every", "2")
    cells = _cells(out)
    assert "volume_vox" in cells.columns and "volume_um3" not in cells.columns
    kept = {1, 3, 5}

    def row(address, index):
        rows = _in_nanowell(cells, address)
        match = rows[(rows["centroid_z_index"] - index).abs() < 1e-6]
        assert len(match) == 1, rows[["nw_q", "nw_r", "volume_vox", "centroid_z_index"]]
        return match.iloc[0]

    def painted(name, plane):
        return int((plate.truth[name] == plane).sum())

    assert kept & set(plate.truth["A"].tolist()) == {3}
    assert row((4, 3), 3.0)["volume_vox"] == painted("A", 3) and row((4, 3), 3.0)["z_extent_planes"] == 1
    assert row((-5, 4), 1.0)["volume_vox"] == painted("P1", 1) and row((-5, 4), 1.0)["z_extent_planes"] == 1
    assert row((-5, 4), 5.0)["volume_vox"] == painted("P2", 5) and row((-5, 4), 5.0)["z_extent_planes"] == 1
    assert len(_in_nanowell(cells, (-5, 4))) == 2
    seam = row((0, 0), 3.0)
    assert seam["volume_vox"] == pytest.approx(painted("S", 3), rel=0.15)

    # The same cells on a run with every plane and the Z step stated: the micrometre columns, from the record's rule.
    full = _cells(runs.volume("--z_step_um", str(Z_STEP_UM)))
    a = _in_nanowell(full, (4, 3)).iloc[0]
    assert a["volume_um3"] == pytest.approx(len(plate.truth["A"]) * PX * PX * Z_STEP_UM)
    assert a["centroid_z_um"] == pytest.approx(3.0 * Z_STEP_UM) and a["z_extent_planes"] == 3
    pair = _in_nanowell(full, (-5, 4)).sort_values("centroid_z_um")
    assert pair["centroid_z_um"].tolist() == pytest.approx([0.5 * Z_STEP_UM, 5.5 * Z_STEP_UM])
    assert pair["volume_um3"].tolist() == pytest.approx([len(plate.truth["P1"]) * PX * PX * Z_STEP_UM,
                                                         len(plate.truth["P2"]) * PX * PX * Z_STEP_UM])


def _grid_planes(out):
    block = json.loads((out / "nanowells" / f"{WELL}_grid.json").read_text())["timepoints"][TP]
    return {row["tile"]: row[ntl.GEOMETRY_PLANE_KEY] for row in block["tiles"]}


def test_confluence_and_focus_follow_the_locating_plane(runs, plate):
    """The volume run's confluence and focus are the 2-D run's on an archive of each tile's locating plane (3). Plane 3
    is not the first page, so a run that read page 0, or any plane but that one, would read another image: the planes
    differ by 3 to 13 pixels of blur."""
    volume, planar = runs.volume("--z_step_um", str(Z_STEP_UM)), runs.planar("plane3", LOCATING)
    assert set(_grid_planes(volume).values()) == {LOCATING}, "every tile was located on plane 3"
    mine, theirs = _sites(volume), _sites(planar)
    assert mine.keys() == theirs.keys()
    compared = 0
    for address, row in mine.items():
        for column in ("confluence", "focus"):
            assert row[column] == theirs[address][column], (address, column)
        compared += row["confluence"] != ""
    assert compared > 100
    assert max(float(r["confluence"]) for r in mine.values() if r["confluence"]) > 0.2, "the comparison is of real numbers"


def test_two_d_run_of_the_same_plate_is_unchanged(runs, plate):
    """The plate's stacks run with no Z handling give the site table a 2-D archive of each tile's first page gives, byte
    for byte: a stack under no handling is its first plane, as it was before any of this existed."""
    stacks = runs.stacks_without_handling()
    first_page = runs.planar("plane0", 0)
    assert (stacks / "nanowells" / f"{WELL}.csv").read_bytes() == (first_page / "nanowells" / f"{WELL}.csv").read_bytes()
    assert len(_sites(stacks)) > 100


# ── the two volume methods, told apart ───────────────────────────────────────────────────────────────────────────
def _z_block(out):
    return json.loads((out / "pipeline_info.json").read_text())["z"]


def _counts(out):
    return {a: int(r["n_cells"]) for a, r in _sites(out).items() if r["n_cells"] != ""}


def test_linked_and_3d_count_the_cells_the_way_each_method_labels_them(runs):
    """``--z_volume_method`` reaches the engine as ``native_3d`` and the two methods count differently where their labelling does.

    The stand-in engine (``stand_in_segment_volume``) joins voxels across planes under ``3d`` and joins a plane's object to the
    previous plane's only when they overlap by half their union under ``linked`` (Cellpose's stitching), so on this fixture:

    * ``3d``: the counts of ``EXPECTED_COUNTS`` (A 1, the stacked pair 2, the seam cell 1, the leaning cell 1).
    * ``linked``: A 1 (its end discs are 0.556 of the middle's area, so they stay joined to it), the stacked pair 2 (each is two
      equal discs), the seam cell **3** (radius 1.2 planes: its end discs are 0.306 of the middle's area, below a half, so
      they are cells of their own) and the leaning cell **5** (seven discs, each overlapping the next by about a tenth of their
      union: seven cells, of which the five whose centroids lie in the counting circle are counted; the first and last, at
      55 µm, are outside it).

    The run's ``z`` block names the method each time, and the engine was asked with the flag that method means (and, for 3-D,
    the anisotropy the Z step and pixel size make: 2.0 / 4.3)."""
    flags = ("--z_step_um", str(Z_STEP_UM))
    three_d = runs.volume(*flags, "--z_volume_method", "3d")
    linked = runs.volume(*flags, "--z_volume_method", "linked")
    expected_linked = {**{a: 0 for a in _counts(linked)}, (4, 3): 1, (-5, 4): 2, (0, 0): 3, LEAN_ADDRESS: 5}
    assert _counts(three_d) == {a: EXPECTED_COUNTS.get(a, 0) for a in _counts(three_d)}
    assert _counts(linked) == expected_linked
    assert (_z_block(three_d)["volume_method"], _z_block(three_d)["fallbacks"]) == ("3d", [])
    assert (_z_block(linked)["volume_method"], _z_block(linked)["fallbacks"]) == ("linked", [])
    asked_3d, asked_linked = (set(runs.engine_calls[k]) for k in ("volume--z_step_um2.0--z_volume_method3d",
                                                                  "volume--z_step_um2.0--z_volume_method" + "linked"))
    assert {native for native, _ in asked_3d} == {True} and {native for native, _ in asked_linked} == {False}
    assert {round(a, 6) for _, a in asked_3d} == {round(Z_STEP_UM / PX, 6)}


def test_a_run_with_no_z_step_asked_for_3d_records_the_fallback_and_counts_as_linked(runs):
    """No Z step stated (the record holds none), the default method for Cellpose (3-D) cannot be worked: the run falls back to
    plane stitching, records ``{"asked": "3d", "used": "linked", "reason": "no Z step"}``, and counts what ``linked`` counts
    (the seam cell 3, the leaning cell 5), asking the engine for stitched planes."""
    out = runs.volume("--z_volume_method", "3d")
    block = _z_block(out)
    assert block["volume_method"] == "linked"
    assert block["fallbacks"] == [{"option": "volume_method", "asked": "3d", "used": "linked", "reason": "no Z step"}]
    linked = _counts(runs.volume("--z_step_um", str(Z_STEP_UM), "--z_volume_method", "linked"))
    assert _counts(out) == linked
    assert {native for native, _ in runs.engine_calls["volume--z_volume_method3d"]} == {False}
