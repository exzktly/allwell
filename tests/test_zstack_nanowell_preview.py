"""Test detection on a Z stack: it locates on the image the run locates on and counts on the image the run counts on
(row N6, stage 1).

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
from tests._nanowell_stack import fluor_stack, stack_tiles
from tests.test_nanowell_cli import SCHEMA, WELL
from tests.test_zstack_nanowell_geometry import FOCUS, TP, _plate
from util.acquisition_record import read_record_file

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
