"""Test detection on a Z stack: it locates on the image the run locates on and counts on the image the run counts on.

Rendered tiles made into five-plane stacks whose tiles are sharp on *different* planes, with page 0 defocused
(``tests/_nanowell_stack.py``, the fixture of ``test_zstack_nanowell_geometry``). The preview reads each member with the
run's two reads (``pipeline.nanowell_tiles.geometry_frame`` and ``measure_phase_frame``); the oracle here is the run's
own path, :class:`pipeline.nanowell_tiles.TileReads`, over the same archive.
"""
from __future__ import annotations

import numpy as np
import pytest

import process_microscopy as pm
from pipeline import nanowell_measure as nm
from pipeline import nanowell_run as nr
from pipeline import nanowell_task as nt
from pipeline import nanowell_tiles as ntl
from pipeline.nanowell_preview import preview_timepoint
from pipeline.zstack import ZSpec
from tests._nanowell_run_fixture import build_well, paint_cell, threshold_segmenter
from tests._nanowell_stack import fluor_stack, stack_tiles, threshold_volume_segmenter
from tests.test_nanowell_cli import SCHEMA, WELL
from tests.test_zstack_nanowell_geometry import FOCUS, TP, _plate
from util.acquisition_record import read_record_file
from tests._located_once import located_once  # noqa: F401  (autouse: one detection per distinct input)

SETTINGS = nr.NanowellSettings("100um")
MAX, PLANE_4 = ZSpec("max"), ZSpec("plane", 4, None, 1)


@pytest.fixture(scope="module")
def stacks():
    rendered, record = build_well(timepoint=TP)
    truth = dict(zip(rendered.array.addresses, rendered.sites_um))
    paint_cell(rendered, truth[(1, 2)], dx_um=3.0, dy_um=-2.0)
    phase = stack_tiles(rendered, FOCUS)
    fluor = {name: fluor_stack(image.shape, seed=n) for n, (name, image) in enumerate(rendered.images.items())}
    return phase, fluor, record


@pytest.fixture(scope="module")
def plate(tmp_path_factory, stacks):
    phase, fluor, record = stacks
    return _plate(tmp_path_factory.mktemp("n6"), record, phase, fluor)


def _preview(plate, tmp_path, z_spec, segmenter=None, **kwargs):
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    return preview_timepoint(plate / "in" / f"{WELL}.zip", WELL, TP, SETTINGS, grouper=pm.find_image_groups_in_zip,
                             parse=pm.parse_filename, schema=SCHEMA, sep="_", phase_token="PHASE", scratch=scratch,
                             segmenter=segmenter or threshold_segmenter(), z_spec=z_spec, **kwargs)


def _the_runs_montage(plate, z_spec) -> np.ndarray:
    """The montage ``locate_timepoint`` makes from the images the run's own :class:`TileReads` hands it."""
    zip_path = plate / "in" / f"{WELL}.zip"
    record = nt._placing_record(read_record_file(plate / "in" / "acquisition.json"), WELL, None)
    index = {(TP, tile): (f"exp_PHASE_{WELL}_{tile}_{TP}.tif", []) for tile in FOCUS}
    tiles = ntl.WellTiles(zip_path, WELL, [m for m, _ in index.values()], budget=0, network=False)
    try:
        reads = ntl.TileReads(tiles, index, z_spec)
        images = {tile: reads.geometry(TP, tile) for tile in FOCUS}
        return nr.locate_timepoint(TP, record, WELL, images, SETTINGS).montage.image
    finally:
        tiles.close()


@pytest.mark.parametrize("z_spec", [MAX, PLANE_4], ids=["max", "plane"])
def test_preview_locates_on_the_runs_geometry_images(plate, tmp_path, stacks, z_spec):
    result = _preview(plate, tmp_path, z_spec)
    expected = _the_runs_montage(plate, z_spec)
    assert result.montage is not None and result.montage.shape == expected.shape
    assert np.array_equal(result.montage, expected)
    assert result.geometry_planes == FOCUS                                   # each tile's own sharpest plane
    assert result.geometry_image == ntl.GEOMETRY_PHASE_BEST_FOCUS
    # The fixture tells right from wrong: the montage of page 0 (defocused) is another image.
    page0 = _the_runs_montage(plate, None)
    assert page0.shape != expected.shape or not np.array_equal(page0, expected)


def test_no_handling_is_page_zero_and_records_no_planes(plate, tmp_path):
    result = _preview(plate, tmp_path, None)
    assert np.array_equal(result.montage, _the_runs_montage(plate, None))
    assert result.geometry_planes == {} and result.geometry_image == ntl.GEOMETRY_PAGE0
    assert not any("sharpest phase plane" in note for note in result.notes)


class _SeenImages:
    """The image each ``rim_suppress`` call was given (what the crops are cut from), and every segmenter input."""

    def __init__(self, monkeypatch):
        self.images, self.inputs = [], []
        real = nm.rim_suppress

        def watching(image, *args, **kwargs):
            self.images.append(np.array(image))
            return real(image, *args, **kwargs)

        monkeypatch.setattr(nm, "rim_suppress", watching)
        inner = threshold_segmenter()

        def segment(rim):
            self.inputs.append(np.array(rim))
            return inner(rim)

        self.segment = segment


def _plane(stacks, tile, z) -> np.ndarray:
    return np.asarray(stacks[0][tile][z], dtype=np.float32)


def test_preview_counts_on_the_named_plane_under_plane(plate, tmp_path, monkeypatch, stacks):
    seen = _SeenImages(monkeypatch)
    result = _preview(plate, tmp_path, PLANE_4, segmenter=seen.segment, n_crops=3)
    assert result.crops and seen.images
    plane_4 = [_plane(stacks, tile, 4) for tile in FOCUS]
    focus = [_plane(stacks, tile, z) for tile, z in FOCUS.items()]
    for image in seen.images:                                                # the segmenter's input is cut from plane 4 ...
        assert any(np.array_equal(image, p) for p in plane_4)
        assert not any(np.array_equal(image, p) for p in focus)             # ... never from the best-focus plane
    for crop in result.crops:                                                 # and each crop is a window of one input
        h, w = crop["rim"].shape
        assert any(np.array_equal(crop["rim"], rim[y:y + h, x:x + w].astype(np.float32))
                   for rim in seen.inputs for y in range(rim.shape[0] - h + 1) for x in range(rim.shape[1] - w + 1)
                   if rim[y, x] == crop["rim"][0, 0])


def test_preview_counts_on_the_geometry_image_under_best_focus(plate, tmp_path, monkeypatch, stacks):
    seen = _SeenImages(monkeypatch)
    _preview(plate, tmp_path, ZSpec("best_focus", None, None, 1), segmenter=seen.segment, n_crops=2)
    focus = [_plane(stacks, tile, z) for tile, z in FOCUS.items()]
    assert seen.images and all(any(np.array_equal(image, p) for p in focus) for image in seen.images)


def test_preview_names_the_planes(plate, tmp_path):
    (tmp_path / "a").mkdir()
    best = _preview(plate, tmp_path / "a", ZSpec("best_focus", None, None, 1))
    assert best.notes[0] == "Located on each tile's sharpest phase plane (planes 1 to 5 of 5)"
    (tmp_path / "b").mkdir()
    narrow = _preview(plate, tmp_path / "b", ZSpec("best_focus", None, (1, 3), 1))
    assert narrow.notes[0] == "Located on each tile's sharpest phase plane (planes 2 to 4 of 5)"
    (tmp_path / "d").mkdir()
    strided = _preview(plate, tmp_path / "d", ZSpec("best_focus", None, None, 2))
    assert strided.notes[0] == "Located on each tile's sharpest phase plane (planes 1, 3, 5 of 5)"   # not "1 to 5"
    (tmp_path / "c").mkdir()
    named = _preview(plate, tmp_path / "c", PLANE_4)
    assert named.notes[0] == ("Located on each tile's sharpest phase plane (planes 1 to 5 of 5); "
                              "cells counted on plane 5")


def test_a_short_stack_is_a_refusal_not_a_crash(stacks, tmp_path):
    phase, fluor, record = stacks
    plate = _plate(tmp_path / "short", record, {**phase, "F2": phase["F2"][:3]}, fluor)   # plane index 4 is past its end
    result = _preview(plate, tmp_path, PLANE_4)
    assert result.status == "error" and "exp_PHASE_A01_F2_0h.tif" in result.reason and "5" in result.reason
    assert result.montage is None


# -- Whole volume -------------------------------------------------------------------------------

CELL_PLANES = slice(2, 5)                         # planes 3 to 5, as a person numbers them
CELL_RADII_PX = (3.0, 3.0, 5.0)                   # the last plane's disc holds the others, and no tile is located on that plane (FOCUS)


@pytest.fixture(scope="module")
def volume_plate(tmp_path_factory):
    """The rendered stack well with one cell that exists on planes 3 to 5 only, in a nanowell, and the plan a run would
    resolve for it."""
    from tests._nanowell_stack import paint_cell_planes

    rendered, record = build_well(timepoint=TP)
    truth = dict(zip(rendered.array.addresses, rendered.sites_um))
    phase = stack_tiles(rendered, FOCUS)
    cell_only = {name: np.zeros_like(stack) for name, stack in phase.items()}      # the cell alone: the oracle's footprint
    for plane, radius in zip(range(CELL_PLANES.start, CELL_PLANES.stop), CELL_RADII_PX):   # a different footprint on each plane
        for stacks_ in (phase, cell_only):
            paint_cell_planes(rendered, stacks_, truth[(1, 2)], slice(plane, plane + 1), radius_px=radius)
    fluor = {name: fluor_stack(image.shape, seed=n) for n, (name, image) in enumerate(rendered.images.items())}
    footprints = [(stack > 0).any(axis=0) for stack in cell_only.values()]
    return _plate(tmp_path_factory.mktemp("n6v"), record, phase, fluor), phase, [f for f in footprints if f.any()]


def _volume_preview(volume_plate, tmp_path, level, z_spec=ZSpec("volume", None, None, 1), *, segmenter="stand-in", **kwargs):
    from pipeline.zstack_volume import VolumePlan, VolumeScale

    plan = VolumePlan("3d", None, VolumeScale(2.0, 1.0, 1.0), z_step_um=2.0, z_index_um=2.0)
    plate = volume_plate[0]
    settings = nr.NanowellSettings("100um", volume_plan=plan)
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    return preview_timepoint(plate / "in" / f"{WELL}.zip", WELL, TP, settings, grouper=pm.find_image_groups_in_zip,
                             parse=pm.parse_filename, schema=SCHEMA, sep="_", phase_token="PHASE", scratch=scratch,
                             segmenter=threshold_volume_segmenter(level) if segmenter == "stand-in" else segmenter,
                             z_spec=z_spec, **kwargs)


def test_volume_preview_crops_show_footprints(volume_plate, tmp_path):
    """A cell on planes 3 to 5 is one cell with one outline: its footprint over the locating plane as stored."""
    from scipy import ndimage
    from skimage.segmentation import find_boundaries

    result = _volume_preview(volume_plate, tmp_path, 2.0, n_crops=2)
    loaded = [s for s in result.sites if (s["n_cells"] or 0) > 0]
    assert [s["n_cells"] for s in loaded] == [1]                          # counted once, not once a plane
    crop = next(c for c in result.crops if c["n_cells"] == 1)
    assert crop["plane"] == "locating"
    assert sorted(np.unique(crop["labels"][crop["labels"] > 0])) == [1]  # one cell
    # The oracle is the cell painted alone: its footprint is the union of its three planes' discs, which the widest holds.
    bbox = ndimage.find_objects((crop["labels"] > 0).astype(int))[0]
    got = (crop["labels"] > 0)[bbox]
    assert any(footprint[ndimage.find_objects(footprint.astype(int))[0]].shape == got.shape
               and np.array_equal(footprint[ndimage.find_objects(footprint.astype(int))[0]], got)
               for footprint in volume_plate[2])
    assert crop["outlines"].sum() == find_boundaries(np.pad(got, 1), mode="outer").sum()   # the footprint's one outline
    assert ndimage.label(crop["outlines"], structure=np.ones((3, 3)))[1] == 1                        # one ring, not one per plane
    # the image under it is the locating plane as stored, not the rim-divided one
    phase = volume_plate[1]
    h, w = crop["rim"].shape
    planes = [np.asarray(phase[tile][z], dtype=np.float32) for tile, z in result.geometry_planes.items()]
    assert any(np.array_equal(crop["rim"], p[y:y + h, x:x + w]) for p in planes
               for y, x in zip(*np.nonzero(p[:p.shape[0] - h + 1, :p.shape[1] - w + 1] == crop["rim"][0, 0])))


def test_volume_preview_says_which_planes_and_that_the_rim_is_not_applied(volume_plate, tmp_path):
    result = _volume_preview(volume_plate, tmp_path, 2.0, z_spec=ZSpec("volume", None, (1, 3), 1),
                             plan_notes=("Z step 3 µm entered; the acquisition record says 2 µm.",))
    assert result.notes[0] == "Z step 3 µm entered; the acquisition record says 2 µm."      # the plan's own sentence first
    assert "Cells segmented in 3-D over planes 2 to 4; outlines are each cell's footprint" in result.notes
    assert nr.RIM_NOT_APPLIED_NOTE in result.notes


def test_a_volume_preview_without_a_plan_is_a_programming_error(volume_plate, tmp_path):
    """The job resolves the plan before it calls the preview, so a preview with none is a bug in the caller: it raises."""
    plate = volume_plate[0]
    scratch = tmp_path / "s"
    scratch.mkdir()
    with pytest.raises(ValueError, match="no volume plan"):
        preview_timepoint(plate / "in" / f"{WELL}.zip", WELL, TP, SETTINGS, grouper=pm.find_image_groups_in_zip,
                          parse=pm.parse_filename, schema=SCHEMA, sep="_", phase_token="PHASE", scratch=scratch,
                          segmenter=threshold_volume_segmenter(2.0), z_spec=ZSpec("volume", None, None, 1))


def test_the_preview_counts_with_the_runs_production_volume_segmenter(volume_plate, tmp_path, monkeypatch):
    """With no segmenter handed in the preview asks for the run's: ``cellpose_volume_segmenter`` on the job's own plan, at the pixel
    size the tile is placed and measured at (the record's 4.3 µm, not the plan's 1.0 µm), so its anisotropy is the Z step over that."""
    seen: list = []

    def recording(diameter_px, plan, **options):
        seen.append((diameter_px, plan, options))
        return threshold_volume_segmenter(2.0)

    monkeypatch.setattr(nm, "cellpose_volume_segmenter", recording)
    result = _volume_preview(volume_plate, tmp_path, 2.0, segmenter=None)
    assert result.status == "ok" and result.counted
    (diameter, plan, options), *_ = seen
    from pipeline.zstack_volume import VolumeScale
    from tests._nanowell_run_fixture import PX

    assert plan.volume_method == "3d" and plan.z_index_um == 2.0                 # the plan the job resolved
    assert plan.scale == VolumeScale(2.0, PX, PX) and plan.scale.anisotropy == pytest.approx(2.0 / PX)
    assert diameter > 0
    assert set(options) == set(nr.NanowellSettings("100um", volume_plan=plan).segmenter_options())


def test_when_cellpose_cannot_load_the_volume_preview_still_measures_the_volume(volume_plate, tmp_path, monkeypatch):
    def refusing(*_args, **_kwargs):                  # the real one imports Cellpose when it is first called on an image
        def segment(*_image, **_options):
            raise ImportError("No module named 'cellpose'")

        segment.is_volume = True
        return segment

    monkeypatch.setattr(nm, "cellpose_volume_segmenter", refusing)
    calls: list = []
    real = nr.measure_timepoint

    def spy(*args, **kwargs):
        calls.append(kwargs)
        return real(*args, **kwargs)

    monkeypatch.setattr(nr, "measure_timepoint", spy)
    result = _volume_preview(volume_plate, tmp_path, 2.0, segmenter=None)
    assert result.counted is False and result.status == "ok"
    assert len(calls) == 2 and all(isinstance(call["volume"], nr.VolumeInputs) for call in calls)   # counting, then not
    assert calls[1]["count_cells"] is False
    assert any("Cells were not counted" in note for note in result.notes)


def test_the_volume_is_segmented_around_the_plane_each_tile_was_located_on(volume_plate, tmp_path, monkeypatch):
    """``VolumeMeasure.locating`` is the *position* of the locating plane among the planes the range keeps, not its index
    and not 0: with planes 2 to 4 kept, a tile located on plane index 3 is located on position 2."""
    located: dict = {}
    real = nr._volume_tile

    def watching(owner, volume, settings, px, fit_sites):
        tile = real(owner, volume, settings, px, fit_sites)
        located[owner] = tile.measure.locating
        return tile

    monkeypatch.setattr(nr, "_volume_tile", watching)
    result = _volume_preview(volume_plate, tmp_path, 2.0, z_spec=ZSpec("volume", None, (1, 3), 1), n_crops=3)
    assert result.geometry_planes == FOCUS
    assert located == {tile: FOCUS[tile] - 1 for tile in located} and set(located) >= {"F1", "F2"}   # positions in [1, 2, 3]
    assert len(set(located.values())) > 1                                     # the fixture tells position 0 from the rest
