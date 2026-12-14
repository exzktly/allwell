"""The classical segmenter's seed spacing and smoothing are set in micrometres and converted with the dataset's pixel size
(tracker row P21, ruling Q115).

The fixture is the case the old rule got wrong: two large, textured nuclei (26 um across, 0.202 um pixels, as in the public CHO
stacks) which five-pixel seeding cut into dozens of objects. Counts are exact, so each assertion is a value a wrong
implementation does not give.
"""
from __future__ import annotations

import io
import json
import zipfile
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
import tifffile
from scipy import ndimage as ndi

from pipeline import classical_segment
from pipeline.classical_segment import (
    PEAK_MIN_DISTANCE_PX, SEED_SPACING_UM, SMOOTHING_SIGMA_UM, classical_seeding, segment_classical, segment_classical_3d)
from pipeline.zstack_volume import VolumeScale, segment_volume
from tests._pipeline_plate import run_main
from tests.test_zstack_classical3d import _the_base_segment_classical
from tests.test_zstack_volume import _record
from util.acquisition_record import write_record

PIXEL = 0.202
CENTRES = ((150, 110), (150, 300))


def _nuclei() -> np.ndarray:
    """Two discs of radius 65 px (26 um at 0.202) with the blurred texture of a real nucleus; five-pixel seeding finds 27."""
    rng = np.random.default_rng(7)
    yy, xx = np.indices((300, 420))
    image = rng.normal(20, 3, (300, 420))
    texture = ndi.gaussian_filter(rng.normal(size=(300, 420)), 3)
    texture /= texture.std()
    for cy, cx in CENTRES:
        inside = (yy - cy) ** 2 + (xx - cx) ** 2 <= 65 ** 2
        image[inside] += 200 + 50 * texture[inside]
    return np.clip(image, 0, 65535).astype(np.uint16)


def _count(labels: np.ndarray) -> int:
    return len(np.unique(labels)) - 1


def _one_id_each(labels: np.ndarray) -> bool:
    """Each nucleus's core is (all but a hole or two of texture) one id, and the two nuclei's ids differ."""
    yy, xx = np.indices(labels.shape)
    ids = []
    for cy, cx in CENTRES:
        core = labels[(yy - cy) ** 2 + (xx - cx) ** 2 <= 40 ** 2]
        counts = np.bincount(core)
        counts[0] = 0
        ids.append(int(counts.argmax()))
        if counts.max() < 0.99 * core.size:
            return False
    return ids[0] != ids[1]


# ── the conversion ───────────────────────────────────────────────────────────────────────────────────────────────────


def test_the_spacing_and_smoothing_are_converted_with_the_pixel_size():
    assert (SEED_SPACING_UM, SMOOTHING_SIGMA_UM) == (8.0, 0.6)
    chosen = classical_seeding(PIXEL)
    assert (chosen.basis, chosen.pixel_size_um, chosen.seed_spacing_px) == ("micrometres", PIXEL, 40)
    assert chosen.smoothing_sigma_px == pytest.approx(0.6 / 0.202)
    assert classical_seeding(0.65).seed_spacing_px == 12 and classical_seeding(0.325).seed_spacing_px == 25
    assert classical_seeding(0.65).smoothing_sigma_px == pytest.approx(0.6 / 0.65)
    assert classical_seeding(100.0).seed_spacing_px == 1, "never under one pixel"


@pytest.mark.parametrize("unknown", [None, 0, 0.0, -1.0, float("nan"), float("inf")])
def test_no_known_pixel_size_keeps_five_pixels_and_no_smoothing(unknown):
    seeding = classical_seeding(unknown)
    assert (seeding.basis, seeding.pixel_size_um, seeding.seed_spacing_px, seeding.smoothing_sigma_px) == ("pixels", None, 5, 0.0)
    assert PEAK_MIN_DISTANCE_PX == 5


def test_the_record_states_the_basis_and_each_value():
    assert classical_seeding(PIXEL).record() == {
        "basis": "micrometres", "pixel_size_um": PIXEL, "seed_spacing_um": 8.0, "smoothing_sigma_um": 0.6,
        "seed_spacing_px": 40, "smoothing_sigma_px": pytest.approx(0.6 / 0.202)}
    assert classical_seeding(None).record() == {
        "basis": "pixels", "pixel_size_um": None, "seed_spacing_um": None, "smoothing_sigma_um": None,
        "seed_spacing_px": 5, "smoothing_sigma_px": 0.0}


# ── the segmenter ────────────────────────────────────────────────────────────────────────────────────────────────────


def test_large_nuclei_are_one_object_each_at_their_pixel_size_and_dozens_without_it():
    image = _nuclei()
    assert _count(segment_classical(image, PIXEL)) == 2 and _one_id_each(segment_classical(image, PIXEL))
    assert _count(segment_classical(image)) == 27, "five pixels, as before: the old over-segmentation"


def test_without_a_pixel_size_the_labels_are_the_old_ones_byte_for_byte():
    image = _nuclei()
    want = _the_base_segment_classical(image)
    for got in (segment_classical(image), segment_classical(image, None)):
        assert got.dtype == want.dtype and np.array_equal(got, want)
    assert not np.array_equal(segment_classical(image, PIXEL), want)


def test_ordinary_nuclei_at_a_10x_pixel_size_are_still_split_where_they_touch():
    # Two discs of 12 um across touching (centres 10.8 um apart) and a third alone, at 0.65 um pixels: three, as five pixels gave.
    yy, xx = np.indices((120, 160))
    image = np.full(yy.shape, 10.0, np.float32)
    for cy, cx in ((40, 30), (40, 30 + 16.6), (85, 120)):
        image[(yy - cy) ** 2 + (xx - cx) ** 2 <= (6 / 0.65) ** 2] = 110
    assert _count(segment_classical(image, 0.65)) == 3 == _count(segment_classical(image))


def test_a_volume_is_seeded_in_micrometres_too():
    volume = np.stack([_nuclei()] * 3)
    assert _count(segment_classical_3d(volume, VolumeScale(1.0, PIXEL, PIXEL))) == 2
    sigma_ruled_out = np.stack([ndi.gaussian_filter(p.astype(np.float32), 0) for p in volume])
    assert _count(segment_classical_3d(sigma_ruled_out, VolumeScale(1.0, PIXEL, PIXEL))) == 2


def test_the_linked_path_hands_the_plane_segmenter_the_pixel_size():
    from pipeline.zstack_volume import VolumePlan

    plan = VolumePlan("linked", None, VolumeScale(1.0, PIXEL, PIXEL))
    seen = []

    def segment(**kwargs):
        seen.append(kwargs["pixel_size_um"])
        return (segment_classical(kwargs["nir_corr"], kwargs["pixel_size_um"]),)

    labels = segment_volume(segment, plan, "classical_threshold", np.stack([_nuclei()] * 2), [])
    assert seen == [PIXEL, PIXEL] and _count(labels) == 2


# ── the run ──────────────────────────────────────────────────────────────────────────────────────────────────────────


def _plate(tmp_path: Path, record: dict | None) -> Path:
    plate = tmp_path / "plate"
    (plate / "in").mkdir(parents=True)
    with zipfile.ZipFile(plate / "in" / "C01.zip", "w") as zf:
        for token in ("DAPI", "GFP"):
            buf = io.BytesIO()
            tifffile.imwrite(buf, _nuclei(), photometric="minisblack")
            zf.writestr(f"exp_{token}_C01_F001_0h.tif", buf.getvalue())
    if record is not None:
        write_record(plate, record)
    return plate


_RUN = ("--segmentation_method", "classical_threshold", "--no_tophat_nir", "--no_tophat_fluor")


def _run(tmp_path, monkeypatch, record, extra=()) -> tuple[int, dict]:
    plate = _plate(tmp_path, record)
    assert run_main(monkeypatch, plate, extra=(*_RUN, *extra), stand_in_overlay=False) == 0
    rows = pd.read_csv(plate / "out" / "measurements_C01.csv.gz")
    return len(rows), json.loads((plate / "out" / "pipeline_info.json").read_text())


def test_a_run_reads_the_pixel_size_from_the_record_and_states_what_it_used(tmp_path, monkeypatch):
    rows, info = _run(tmp_path, monkeypatch, _record(step=1.0, pixel=PIXEL, planes=1))
    assert rows == 2
    assert info["classical_seeding"] == classical_seeding(PIXEL).record() | {"smoothing_sigma_px": pytest.approx(0.6 / 0.202)}


def test_a_run_without_a_pixel_size_keeps_five_pixels_and_says_so(tmp_path, monkeypatch):
    rows, info = _run(tmp_path, monkeypatch, None)
    assert rows == 27
    assert info["classical_seeding"] == classical_seeding(None).record()


def test_a_linked_volume_run_converts_with_the_pixel_size_it_states(tmp_path, monkeypatch):
    rows, info = _run(tmp_path, monkeypatch, None,
                      extra=("--z_handling", "volume", "--z_volume_method", "linked", "--pixel_size_um", str(PIXEL)))
    assert rows == 2 and info["classical_seeding"]["pixel_size_um"] == PIXEL and info["classical_seeding"]["seed_spacing_px"] == 40


@pytest.mark.parametrize("scale", [VolumeScale(1.0, 1.0, 1.0), VolumeScale(2.5, 0.65, 0.65), VolumeScale(0.5, 2.0, 2.0),
                                   VolumeScale(8.0, 8.0, 8.0), VolumeScale(0.5, 0.325, 0.325)])
def test_the_seeds_are_the_maxima_of_the_whole_footprint(scale):
    """The oracle for the two-step seed search: a maximum filter over the whole ellipsoid, which is what the seeds are defined
    as and is affordable only here (at 0.202 um it is 53,000 voxels a window and did not finish in 16 GB)."""
    rng = np.random.default_rng(1)
    mask = ndi.gaussian_filter(rng.random((9, 60, 70)).astype(np.float32), (1, 3, 3)) > 0.5
    distance = ndi.distance_transform_edt(mask, sampling=(scale.z_um, scale.y_um, scale.x_um))
    tops = (distance == ndi.maximum_filter(distance, footprint=classical_segment.peak_footprint(scale), mode="nearest")) & mask
    want = ndi.label(tops, structure=np.ones((3, 3, 3)), output=np.int32)[0]
    assert want.max() > 3, "the fixture has several seeds"
    assert np.array_equal(classical_segment._seeds(distance, mask, scale), want)
