"""A nanowell run on stacks: every tile is located on its own sharpest phase plane, whatever it is measured on.

Rendered tiles are made into five-plane stacks (``tests/_nanowell_stack.py``) whose tiles are sharp on *different*
planes, with page 0 defocused, and run through ``process_microscopy.main`` on the harness of
``test_nanowell_registration_reuse``: the reads are decided in ``nanowell_task.process_well_zip`` from the archive, so
only the real entry point exercises them in the order the app runs them. The fluorescence stack holds
``10 * (z + 1)`` on plane *z*, so the plane a site was measured on is read off its ``GFP_background`` column.
"""
from __future__ import annotations

import copy
import csv
import json
import zipfile
from collections import Counter
from pathlib import Path

import numpy as np
import pytest

from pipeline import nanowell_located as nl
from pipeline import nanowell_task as nt
from pipeline import nanowell_run as nr
from pipeline import nanowell_parallel as par
from pipeline import nanowell_sites
from pipeline import nanowell_tiles as ntl
from pipeline.io import PlaneRequestError
from pipeline.zip_members import ZipMemberReader
from tests._nanowell_run_fixture import build_well, paint_cell
from tests._nanowell_stack import (
    FLUOR_STEP, TEXTURED_PLANE, fluor_stack, focus_plane_of, stack_tiles, write_stack_archive)
from tests.test_nanowell_registration_reuse import WELL, _run
from util.acquisition_record import write_record_file
from tests._located_once import located_once  # noqa: F401  (autouse: one detection per distinct input)

TP = "0h"
#: The plane each tile is sharp on: not one plane for the well, and never page 0.
FOCUS = {"F0": 1, "F1": 3, "F2": 2, "F3": 1}


@pytest.fixture(scope="module")
def stacks():
    rendered, record = build_well(timepoint=TP)
    truth = dict(zip(rendered.array.addresses, rendered.sites_um))
    paint_cell(rendered, truth[(1, 2)], dx_um=3.0, dy_um=-2.0)
    phase = stack_tiles(rendered, FOCUS)
    fluor = {name: fluor_stack(image.shape, seed=n) for n, (name, image) in enumerate(rendered.images.items())}
    return phase, fluor, record


def _plate(root, record, phase, fluor):
    plate = root / "plate"
    (plate / "in").mkdir(parents=True)
    write_stack_archive(plate / "in" / f"{WELL}.zip", phase, fluor=fluor, timepoint=TP, scratch=root)
    write_record_file(plate / "in" / "acquisition.json", record)
    return plate


class _Runs:
    """Runs of the stacks' plate, each under its own flags, made once per module (a run is seconds)."""

    def __init__(self, root, stacks):
        self.root, (self.phase, self.fluor, self.record) = root, stacks
        self.plate = _plate(root / "stacks", self.record, self.phase, self.fluor)
        self.done: dict = {}

    def __call__(self, *flags):
        if flags not in self.done:
            with pytest.MonkeyPatch.context() as mp:
                self.done[flags] = _run(mp, self.plate, f"out{len(self.done)}", *flags)
        return self.done[flags]

    def two_d(self, name, pick):
        """A run on a 2-D archive of ``pick(tile id) -> 2-D image`` (no Z handling): the oracle of a stack's reads."""
        plate = _plate(self.root / name, self.record, {t: pick(t) for t in self.phase},
                       {t: self.fluor[t][0] for t in self.fluor})
        with pytest.MonkeyPatch.context() as mp:
            return _run(mp, plate, "out")


@pytest.fixture(scope="module")
def runs(tmp_path_factory, stacks):
    return _Runs(tmp_path_factory.mktemp("n1"), stacks)


def _block(out) -> dict:
    return json.loads((out / "nanowells" / f"{WELL}_grid.json").read_text())["timepoints"][TP]


def _planes(block) -> dict:
    return {row["tile"]: row[ntl.GEOMETRY_PLANE_KEY] for row in block["tiles"]}


def _per_tile(out, column) -> dict:
    """``owner tile -> the value of *column*`` over its sites (their mean; the sites of a tile agree to 0.3)."""
    seen: dict = {}
    for row in csv.DictReader((out / "nanowells" / f"{WELL}.csv").open()):
        if row[column]:
            seen.setdefault(row["owner"], []).append(float(row[column]))
    assert all(max(v) - min(v) < 0.3 for v in seen.values()), seen
    return {tile: float(np.mean(v)) for tile, v in seen.items()}


def _floors(expected: dict) -> object:
    """What ``_per_tile(..., "GFP_background")`` must equal: the plane's constant, to the texture's noise."""
    return pytest.approx(expected, abs=0.2)


def test_the_fixture_makes_the_right_and_wrong_planes_differ(stacks):
    phase, fluor, _ = stacks
    for tile, stack in phase.items():
        assert focus_plane_of(stack) == FOCUS[tile] != 0                          # page 0 is defocused
        assert focus_plane_of(fluor[tile]) == TEXTURED_PLANE not in FOCUS.values()


def test_each_tile_is_located_on_its_own_phase_best_focus_plane(runs):
    block = _block(runs("--z_handling", "best_focus"))
    assert _planes(block) == FOCUS
    assert sorted(set(_planes(block).values())) == [1, 2, 3]                       # not one plane for the whole well
    assert {row[ntl.GEOMETRY_EDGE_KEY] for row in block["tiles"]} == {False}


def test_the_edge_flag_marks_a_tile_located_on_the_first_or_last_considered_plane(runs):
    block = _block(runs("--z_handling", "max", "--z_range_index", "1:3"))
    assert {row["tile"]: row[ntl.GEOMETRY_EDGE_KEY] for row in block["tiles"]} == {
        "F0": True, "F1": True, "F2": False, "F3": True}


def test_projection_runs_locate_on_the_best_focus_planes_not_the_projection(runs, stacks):
    phase, _, _ = stacks
    key = _block(runs("--z_handling", "max"))["registration"]["key"]
    oracle = runs.two_d("best_focus_2d", lambda t: phase[t][FOCUS[t]])
    projected = runs.two_d("max_2d", lambda t: phase[t].max(axis=0))
    assert key == _block(oracle)["registration"]["key"], "the tiles were not located on their best-focus planes"
    assert key != _block(projected)["registration"]["key"], "the key does not tell the two images apart"
    assert _planes(_block(runs("--z_handling", "mean"))) == FOCUS
    # Under One plane the geometry is still the best-focus planes, not the plane the cells are measured on.
    named = _block(runs("--z_handling", "plane", "--z_plane_index", "4"))["registration"]["key"]
    assert named == key, "the tiles were located on the named plane, not on their best-focus planes"


def test_the_rule_is_recorded_in_the_grid_record_and_in_located_npz(runs):
    out = runs("--z_handling", "best_focus")
    block = _block(out)
    assert block[ntl.GEOMETRY_IMAGE_KEY] == ntl.GEOMETRY_PHASE_BEST_FOCUS == "phase_best_focus"
    kept = nl.read_located(nl.located_path(out / "nanowells", WELL))
    grid = nl.decode_located(*kept[TP])["grid"]
    assert grid[ntl.GEOMETRY_IMAGE_KEY] == "phase_best_focus"
    assert _planes(grid) == _planes(block) == FOCUS


def test_a_two_d_run_records_nothing_new(runs, stacks):
    phase, _, _ = stacks
    out = runs.two_d("page0_2d", lambda t: phase[t][FOCUS[t]])
    block = _block(out)
    assert ntl.GEOMETRY_IMAGE_KEY not in block
    assert all(set(row) & {ntl.GEOMETRY_PLANE_KEY, ntl.GEOMETRY_EDGE_KEY} == set() for row in block["tiles"])
    grid = nl.decode_located(*nl.read_located(nl.located_path(out / "nanowells", WELL))[TP])["grid"]
    assert ntl.GEOMETRY_IMAGE_KEY not in grid


def test_fluorescence_under_best_focus_reads_the_phase_tiles_plane(runs):
    floors = _per_tile(runs("--z_handling", "best_focus"), "GFP_background")
    assert floors == _floors({tile: FLUOR_STEP * (plane + 1) for tile, plane in FOCUS.items()})
    assert floors == _floors({"F0": 20.0, "F1": 40.0, "F2": 30.0, "F3": 20.0})
    # Neither the fluorescence stack's own sharpest plane (4: 50) nor page 0 (10).


def test_fluorescence_under_max_and_mean_is_reduced(runs):
    assert _per_tile(runs("--z_handling", "max"), "GFP_background") == _floors({t: 50.0 for t in FOCUS})
    assert _per_tile(runs("--z_handling", "mean"), "GFP_background") == _floors({t: 30.0 for t in FOCUS})
    # Planes 0 to 2 only: (10 + 20 + 30) / 3, where every plane's mean is 30 and the maximum of the three is 30.
    assert _per_tile(runs("--z_handling", "mean", "--z_range_index", "0:2"), "GFP_background") == _floors(
        {t: 20.0 for t in FOCUS})
    assert _per_tile(runs("--z_handling", "max", "--z_range_index", "0:2"), "GFP_background") == _floors(
        {t: 30.0 for t in FOCUS})


def test_the_phase_channels_intensity_is_read_on_the_best_focus_plane_under_a_projection(runs, stacks):
    """``PHASE_background`` is the phase channel quantified as a channel; under ``max`` it must not be a projection of
    brightfield but the tile's sharpest plane, as a run on a 2-D archive of those planes reads it."""
    phase, _, _ = stacks
    oracle = _per_tile(runs.two_d("best_focus_2d_phase", lambda t: phase[t][FOCUS[t]]), "PHASE_background")
    for flags in (("--z_handling", "max"), ("--z_handling", "mean"), ("--z_handling", "best_focus")):
        assert _per_tile(runs(*flags), "PHASE_background") == pytest.approx(oracle, abs=1e-6), flags
    projection = {t: float(np.median(phase[t].max(axis=0))) for t in phase}
    assert projection != pytest.approx(oracle, abs=1e-3)                      # the fixture tells the two images apart


def test_a_stack_run_refuses_a_registration_folder_located_on_page_0(runs, stacks, capsys):
    phase, _, _ = stacks
    folder = runs.two_d("page0_folder", lambda t: phase[t][FOCUS[t]])         # a 2-D run: located on page 0
    with pytest.MonkeyPatch.context() as mp, pytest.raises(SystemExit):
        _run(mp, runs.plate, "refused", "--z_handling", "best_focus", "--nanowell_registration_from", str(folder))
    err = capsys.readouterr().err
    assert (f"{WELL} at {TP}: the folder's wells were located on page 0, this run locates them on the phase "
            "channel's best-focus plane of each tile") in err
    assert not (runs.plate / "refused" / "nanowells" / f"{WELL}.csv").exists()


class _SeenFocus:
    """``nanowell_sites.rim_focus`` recording which stored plane each image it was given is, per tile."""

    def __init__(self, monkeypatch, phase):
        self.which: set = set()
        real = nanowell_sites.rim_focus

        def watching(image, px, geometry):
            for tile, stack in phase.items():
                for z in range(len(stack)):
                    if image.shape == stack[z].shape and np.array_equal(image, stack[z]):
                        self.which.add((tile, z))
            return real(image, px, geometry)

        monkeypatch.setattr(nanowell_sites, "rim_focus", watching)


def test_phase_under_plane_measures_the_named_plane_and_locates_on_best_focus(tmp_path, monkeypatch, stacks):
    phase, _, record = stacks
    seen = _SeenFocus(monkeypatch, phase)
    plate = _plate(tmp_path, record, phase, stacks[1])
    out = _run(monkeypatch, plate, "out", "--z_handling", "plane", "--z_plane_index", "4")
    assert _planes(_block(out)) == FOCUS                                           # located on best focus ...
    assert sorted(seen.which) == [(t, 4) for t in sorted(FOCUS)]                                  # ... measured on plane 4, always
    assert {tile for tile, _z in seen.which} == set(FOCUS)
    assert _per_tile(out, "GFP_background") == _floors({t: 50.0 for t in FOCUS})


class _CountingReads:
    """Every decode ``WellTiles.tile`` makes of a phase image, by member: the *read* it is given, wrapped. (The phase
    member is also quantified as the ``PHASE`` channel, which reads the same phase image through the same key.)"""

    def __init__(self, monkeypatch):
        self.decoded: Counter = Counter()
        real = ntl.WellTiles.tile
        counts = self.decoded

        def tile(this, key, member, read):
            def counted(source):
                if key[2] == "phase":
                    counts[key[1]] += 1
                return read(source)
            return real(this, key, member, counted)

        monkeypatch.setattr(ntl.WellTiles, "tile", tile)
        monkeypatch.setattr(par, "worker_memory_budget", lambda workers=None: 1 << 33)   # room to keep every tile


def test_one_read_serves_geometry_and_phase_under_a_projection(tmp_path, monkeypatch, stacks):
    phase, fluor, record = stacks
    reads = _CountingReads(monkeypatch)
    out = _run(monkeypatch, _plate(tmp_path, record, phase, fluor), "out", "--z_handling", "max")
    assert (out / "nanowells" / f"{WELL}.csv").is_file()
    assert set(reads.decoded) == {f"exp_PHASE_{WELL}_{tile}_{TP}.tif" for tile in FOCUS}
    assert set(reads.decoded.values()) == {1}, reads.decoded


def test_a_short_stack_fails_the_well_naming_the_member(tmp_path, monkeypatch, stacks):
    phase, fluor, record = stacks
    short = {**phase, "F2": phase["F2"][:3]}                                       # plane 4 (index) is past its end
    plate = _plate(tmp_path, record, short, fluor)
    with pytest.raises(PlaneRequestError, match=r"exp_PHASE_A01_F2_0h\.tif"):
        _run(monkeypatch, plate, "out", "--z_handling", "plane", "--z_plane_index", "4")
    assert not (plate / "out" / "nanowells" / f"{WELL}.csv").exists()


@pytest.mark.parametrize("flags", [("--z_handling", "max"), ("--z_handling", "plane", "--z_plane_index", "4")],
                         ids=["max", "plane4"])
def test_locating_receives_two_d_geometry_images(tmp_path, monkeypatch, stacks, flags):
    """Under One plane the measured phase image is plane 4, not the focus plane, so only that case can tell the image
    locating is handed from the one measuring reads."""
    phase, fluor, record = stacks
    seen: list = []
    real = nr.locate_timepoint

    def spy(timepoint, record, well, images, *args, **kwargs):
        seen.append(dict(images))
        return real(timepoint, record, well, images, *args, **kwargs)

    monkeypatch.setattr(nr, "locate_timepoint", spy)
    _run(monkeypatch, _plate(tmp_path, record, phase, fluor), "out", *flags)
    assert seen, "the run never located a timepoint"
    for images in seen:
        assert sorted(images) == sorted(FOCUS)
        for tile, image in images.items():
            assert image.ndim == 2, f"{tile} reached locating as a {image.ndim}-D array of shape {image.shape}"
            assert np.array_equal(image, phase[tile][FOCUS[tile]]), f"{tile} is not its focus plane {FOCUS[tile]}"


def test_locate_timepoint_names_a_stacked_tile_before_it_reads_the_record(stacks):
    phase, _, _ = stacks
    with pytest.raises(ValueError, match=r"Tile F0 is a 3-D array of shape \(5, "):
        nr.locate_timepoint("T0", {}, "A01", dict(phase), nr.NanowellSettings("100um"))


class _PlaneRun:
    """One run under ``--z_handling plane --z_plane_index 4`` on a record that states five planes, watched at the three
    places the task hands a stack's depth on: every open of an archive member, the ``WellTiles`` the task built (and what
    it was given), and what each timepoint's tile threads were sized from."""

    def __init__(self, root, stacks):
        phase, fluor, record = stacks
        record = copy.deepcopy(record)
        record["timepoints"][TP]["z_planes"] = len(next(iter(phase.values())))
        self.opens: Counter = Counter()
        self.wells: list = []
        self.sized: list = []
        plate = _plate(root, record, phase, fluor)
        self.members = {f"exp_{channel}_{WELL}_{tile}_{TP}.tif": channel for channel in ("PHASE", "GFP") for tile in FOCUS}
        with pytest.MonkeyPatch.context() as mp:
            real_open, real_why = ZipMemberReader.open, nr._tile_threads_why
            opens, wells, sized = self.opens, self.wells, self.sized

            def counting(reader, path):
                opens[Path(path).name] += 1
                return real_open(reader, path)

            class Watched(ntl.WellTiles):
                def __init__(self, *args, **kwargs):
                    super().__init__(*args, **kwargs)
                    wells.append((self, kwargs))

            def why(prepared):
                sized.append((prepared.stack_planes, prepared.stack_itemsize))
                return real_why(prepared)

            mp.setattr(ZipMemberReader, "open", counting)
            mp.setattr(nt, "WellTiles", Watched)
            mp.setattr(nr, "_tile_threads_why", why)
            mp.setattr(par, "worker_memory_budget", lambda workers=None: 1 << 33)        # room to keep every tile
            self.out = _run(mp, plate, "out", "--z_handling", "plane", "--z_plane_index", "4")
        with zipfile.ZipFile(plate / "in" / f"{WELL}.zip") as archive:
            self.sizes = {Path(i.filename).name: i.file_size for i in archive.infolist()}


@pytest.fixture(scope="module")
def plane_run(tmp_path_factory, stacks):
    return _PlaneRun(tmp_path_factory.mktemp("n2plane"), stacks)


def test_under_plane_each_member_is_opened_exactly_once_through_the_task(plane_run):
    """Locating reads each phase member's sharpest plane and measuring its named plane, the PHASE channel reads the same
    image and each GFP tile is read for its floor and its intensities: one open of each member, ten in all."""
    assert (plane_run.out / "nanowells" / f"{WELL}.csv").is_file()
    assert dict(plane_run.opens) == {name: 1 for name in plane_run.members}, plane_run.opens


def test_the_task_sizes_the_tile_cache_for_two_reads_of_each_phase_member(plane_run):
    (well, given), = plane_run.wells
    assert sorted(Path(n).name for n in given["twice"]) == sorted(n for n, channel in plane_run.members.items() if channel == "PHASE")
    # One member of each channel is probed for its pixel size, so a well is sized by its widest channel.
    assert {plane_run.members[Path(n).name] for n in given["probes"]} == set(plane_run.members.values())
    # Each file holds five planes (the record's depth, given for every member): a phase member keeps two reductions.
    assert well.estimate == sum(size // 5 * (2 if plane_run.members[name] == "PHASE" else 1)
                                for name, size in plane_run.sizes.items())
    assert given["planes"] == {name: 5 for name in plane_run.members}


def test_the_tile_threads_are_sized_from_the_record_s_depth_and_the_files_dtype(plane_run):
    """The record states five planes and the members are float32: every timepoint's tile threads count five planes of four
    bytes a pixel (``run_well`` sets the depth on each prepared timepoint, the task hands it the cache's itemsize)."""
    assert plane_run.sized and set(plane_run.sized) == {(5, 4)}, plane_run.sized
