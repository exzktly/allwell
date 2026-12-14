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
from skimage.morphology import local_maxima

from pipeline import classical_segment
from pipeline.classical_segment import (
    PEAK_MIN_DISTANCE_PX, SEED_SPACING_UM, SMOOTHING_SIGMA_UM, classical_seeding, classical_seeding_3d, segment_classical,
    segment_classical_3d)
from pipeline.zstack_volume import VolumeScale, segment_volume
from tests._pipeline_plate import run_main
from tests.test_zstack_classical3d import _the_base_segment_classical
from tests.test_zstack_volume import _record
from util.acquisition_record import write_record

PIXEL = 0.202
#: The numbers below are Li's. The fixture's two nuclei cover 0.21 of the frame, just past the switch method's 0.2
#: (``classical_segment.FOREGROUND_SWITCH_FRACTION``), so the default would cut them with Otsu's threshold, which narrows each mask
#: and changes what five-pixel seeding finds (27 objects rather than 6). These tests are about the seeding, so they ask for Li.
LI = "li"
#: The seeding tests are about the ``spacing`` rule (8 um in micrometres, 5 pixels without a pixel size), not the default ``h_maxima``.
SP = "spacing"
CENTRES = ((150, 110), (150, 300))


def _nuclei() -> np.ndarray:
    """Two discs of radius 65 px (26 um at 0.202) with the blurred texture of a real nucleus; five-pixel seeding finds 6 (27 with the Otsu threshold the segmenter used before Li's)."""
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
        "seed_spacing_px": 40, "smoothing_sigma_px": pytest.approx(0.6 / 0.202), "threshold": "li_otsu_switch", "seeds": "h_maxima", "nucleus_um": 10.0, "h_um": 1.0, "h_px": pytest.approx(1.0 / 0.202)}
    assert classical_seeding(None).record() == {
        "basis": "pixels", "pixel_size_um": None, "seed_spacing_um": None, "smoothing_sigma_um": None,
        "seed_spacing_px": 5, "smoothing_sigma_px": 0.0, "threshold": "li_otsu_switch", "seeds": "spacing", "seeds_reason": "no pixel size"}


def test_a_volume_runs_record_also_states_the_z_reach_in_planes_and_the_z_sigma():
    block = classical_seeding_3d(VolumeScale(2.5, PIXEL, PIXEL)).record()
    assert block == classical_seeding(PIXEL).record() | {"seed_reach_z_planes": 3, "smoothing_sigma_z_px": pytest.approx(0.6 / 2.5)}
    assert classical_seeding_3d(VolumeScale(0.5, PIXEL, PIXEL)).record()["seed_reach_z_planes"] == 16
    assert "seed_reach_z_planes" not in classical_seeding(PIXEL).record(), "a plane run has no Z to state"


def test_run_classical_seeding_states_the_z_values_for_a_3d_plan_and_xy_only_for_a_linked_one(tmp_path):
    from argparse import Namespace

    from pipeline.zstack_volume import VolumePlan, run_classical_seeding

    args = Namespace(segmentation_method="classical_threshold", pixel_size_um=PIXEL, z_step_um=None)
    scale = VolumeScale(2.5, PIXEL, PIXEL)
    _, three_d = run_classical_seeding(args, tmp_path, VolumePlan("3d", None, scale))
    assert (three_d["seed_reach_z_planes"], three_d["smoothing_sigma_z_px"]) == (3, pytest.approx(0.24))
    assert args.classical_seeding == three_d, "the run's namespace, which its settings key reads, carries the same block"
    _, linked = run_classical_seeding(args, tmp_path, VolumePlan("linked", None, scale))
    assert "seed_reach_z_planes" not in linked and linked["seed_spacing_px"] == 40


# ── the segmenter ────────────────────────────────────────────────────────────────────────────────────────────────────


def test_large_nuclei_are_one_object_each_at_their_pixel_size_and_several_without_it():
    image = _nuclei()
    assert _count(segment_classical(image, PIXEL, LI, SP)) == 2 and _one_id_each(segment_classical(image, PIXEL, LI, SP))
    assert _count(segment_classical(image, None, LI, SP)) == 6, "five pixels: the old over-segmentation (27 under Otsu)"


def test_without_a_pixel_size_the_labels_are_the_old_ones_byte_for_byte():
    image = _nuclei()
    want = _the_base_segment_classical(image)
    for got in (segment_classical(image, None, LI, SP), segment_classical(image, None, foreground=LI, seeds=SP)):
        assert got.dtype == want.dtype and np.array_equal(got, want)
    assert not np.array_equal(segment_classical(image, PIXEL, LI, SP), want)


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


def test_the_volume_is_smoothed_per_axis_in_micrometres_not_isotropically_in_xy_pixels():
    """Bright square on the even planes of an 8-plane stack, planes 4 um apart, pixels 0.2 um: sigma 0.6 um is 0.15 plane along Z,
    so the odd planes stay empty, and 3 pixels in XY (the square's edge widens from 144 to 292 pixels under Li's low threshold; 184 under Otsu's). Smoothing every axis by
    the XY pixels' 3 would spread the square over all eight planes (measured with Li: 268, 252, 232 ... 124 pixels, one object)."""
    volume = np.zeros((8, 24, 24), np.float32)
    volume[::2, 6:18, 6:18] = 100
    labels = segment_classical_3d(volume, VolumeScale(4.0, 0.2, 0.2), LI, SP)
    assert [int((labels[z] > 0).sum()) for z in range(8)] == [292, 0, 292, 0, 292, 0, 292, 0]
    assert _count(labels) == 4, "four bright planes 4 um apart are four objects"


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


_RUN = ("--segmentation_method", "classical_threshold", "--classical_foreground", LI, "--classical_seeds", SP, "--no_tophat_nir", "--no_tophat_fluor")


def _run(tmp_path, monkeypatch, record, extra=()) -> tuple[int, dict]:
    plate = _plate(tmp_path, record)
    assert run_main(monkeypatch, plate, extra=(*_RUN, *extra), stand_in_overlay=False) == 0
    rows = pd.read_csv(plate / "out" / "measurements_C01.csv.gz")
    return len(rows), json.loads((plate / "out" / "pipeline_info.json").read_text())


def test_a_run_reads_the_pixel_size_from_the_record_and_states_what_it_used(tmp_path, monkeypatch):
    rows, info = _run(tmp_path, monkeypatch, _record(step=1.0, pixel=PIXEL, planes=1))
    assert rows == 2
    assert info["classical_seeding"] == classical_seeding(PIXEL, LI, SP).record() | {"smoothing_sigma_px": pytest.approx(0.6 / 0.202)}


def test_a_run_without_a_pixel_size_keeps_five_pixels_and_says_so(tmp_path, monkeypatch):
    rows, info = _run(tmp_path, monkeypatch, None)
    assert rows == 6
    assert info["classical_seeding"] == classical_seeding(None, LI, SP).record()


def test_a_linked_volume_run_converts_with_the_pixel_size_it_states(tmp_path, monkeypatch):
    rows, info = _run(tmp_path, monkeypatch, None,
                      extra=("--z_handling", "volume", "--z_volume_method", "linked", "--pixel_size_um", str(PIXEL)))
    assert rows == 2 and info["classical_seeding"]["pixel_size_um"] == PIXEL and info["classical_seeding"]["seed_spacing_px"] == 40


@pytest.mark.parametrize("scale", [VolumeScale(1.0, 1.0, 1.0), VolumeScale(2.5, 0.65, 0.65), VolumeScale(0.5, 2.0, 2.0),
                                   VolumeScale(8.0, 8.0, 8.0)])
def test_the_seeds_are_the_maxima_of_the_whole_footprint(scale):
    """The oracle for the two-step seed search: a maximum filter over the whole ellipsoid, which is what the seeds are defined
    as (then kept where it is a regional maximum of the distance, which a level plateau cut by the footprint is not) and is affordable
    only at these scales. Its cost grows with the footprint's voxel count: at 0.325 um in XY and 0.5 um in
    Z (a 33 x 51 x 51 footprint) the oracle alone took 21 s and 7.5 GB, too much for a fast-lane worker, and at 0.202 um it did
    not finish in 16 GB. The four scales cover isotropic, finer-Z, coarser-Z and coarse sampling."""
    rng = np.random.default_rng(1)
    mask = ndi.gaussian_filter(rng.random((9, 60, 70)).astype(np.float32), (1, 3, 3)) > 0.5
    distance = ndi.distance_transform_edt(mask, sampling=(scale.z_um, scale.y_um, scale.x_um))
    tops = (distance == ndi.maximum_filter(distance, footprint=classical_segment.peak_footprint(scale), mode="nearest")) & mask
    tops &= local_maxima(distance, connectivity=3, allow_borders=True)
    want = ndi.label(tops, structure=np.ones((3, 3, 3)), output=np.int32)[0]
    assert want.max() > 3, "the fixture has several seeds"
    assert np.array_equal(classical_segment._seeds(distance, mask, scale), want)


# ── reuse: the record's pixel size is part of what a run is ───────────────────────────────────────────────────────────


def test_an_incremental_run_after_the_record_appeared_is_refused_and_adds_no_rows(tmp_path, monkeypatch, capsys):
    """The probe: a classical run on a plate with no acquisition record (5 pixel seeding, 6 rows), then the record is written
    (0.202 um) and the run repeated with --incremental. The second run would seed in micrometres and add 2-row wells beside the
    6, under a sidecar that says micrometres; it is refused (exit 2) with the existing mixed-settings sentence, and the folder
    is as the first run left it."""
    plate = _plate(tmp_path, None)
    assert run_main(monkeypatch, plate, extra=_RUN, stand_in_overlay=False) == 0
    csv = plate / "out" / "measurements_C01.csv.gz"
    first = csv.read_bytes()
    assert len(pd.read_csv(csv)) == 6
    write_record(plate, _record(step=1.0, pixel=PIXEL, planes=1))
    capsys.readouterr()
    assert run_main(monkeypatch, plate, extra=(*_RUN, "--incremental"), stand_in_overlay=False) == 2
    err = " ".join(capsys.readouterr().err.split())
    assert "Fill in what's missing cannot add to C01: it was measured with other settings" in err
    assert "What differs: the pixel size (the classical segmenter's seed spacing follows it)." in err
    assert csv.read_bytes() == first
    info = json.loads((plate / "out" / "pipeline_info.json").read_text())
    assert info["classical_seeding"]["basis"] == "pixels", "the sidecar still describes the 6 rows"


def test_a_volume_run_whose_pixel_size_flag_differs_names_the_flag_alone(tmp_path, monkeypatch, capsys):
    """A volume run states its pixel size with --pixel_size_um; when that flag differs between runs it is the whole story, and
    the refusal names the flag alone rather than also naming the seeding that follows from it."""
    plate = _plate(tmp_path, None)
    volume = ("--z_handling", "volume", "--z_volume_method", "linked")
    assert run_main(monkeypatch, plate, extra=(*_RUN, *volume, "--pixel_size_um", str(PIXEL)), stand_in_overlay=False) == 0
    capsys.readouterr()
    assert run_main(monkeypatch, plate, extra=(*_RUN, *volume, "--pixel_size_um", "0.3", "--incremental"),
                    stand_in_overlay=False) == 2
    err = " ".join(capsys.readouterr().err.split())
    assert "What differs: --pixel_size_um." in err


def test_forcing_the_well_after_the_record_appeared_measures_it_again_in_micrometres(tmp_path, monkeypatch):
    plate = _plate(tmp_path, None)
    assert run_main(monkeypatch, plate, extra=_RUN, stand_in_overlay=False) == 0
    write_record(plate, _record(step=1.0, pixel=PIXEL, planes=1))
    assert run_main(monkeypatch, plate, extra=(*_RUN, "--force_wells", "C01"), stand_in_overlay=False) == 0
    assert len(pd.read_csv(plate / "out" / "measurements_C01.csv.gz")) == 2
    assert json.loads((plate / "out" / "pipeline_info.json").read_text())["classical_seeding"]["basis"] == "micrometres"


def test_a_run_with_the_same_record_fills_in_as_before(tmp_path, monkeypatch):
    plate = _plate(tmp_path, _record(step=1.0, pixel=PIXEL, planes=1))
    assert run_main(monkeypatch, plate, extra=_RUN, stand_in_overlay=False) == 0
    assert run_main(monkeypatch, plate, extra=(*_RUN, "--incremental"), stand_in_overlay=False) == 0
    assert len(pd.read_csv(plate / "out" / "measurements_C01.csv.gz")) == 2


def _opts(seeding=None, method="classical_threshold"):
    return {"segmentation_method": method, "nuclear_token": "DAPI", **({"classical_seeding": seeding} if seeding else {})}


def test_the_settings_key_names_the_seeding_and_does_not_alias_what_an_earlier_build_recorded():
    from util.settings_digest import legacy_settings_digests, settings_digest, settings_key_aliases, settings_key_for

    micrometres = classical_seeding(PIXEL).record()
    bare = _opts()
    with_seeding = _opts(micrometres)
    assert settings_digest(with_seeding) != settings_digest(bare)
    # What a build that did not read the pixel size recorded for these flags is not accepted as this run's, current or legacy:
    assert settings_digest(bare) not in settings_key_aliases(settings_key_for(with_seeding))
    assert all(d not in legacy_settings_digests(bare) for d in settings_key_aliases(settings_key_for(with_seeding)))
    # A different pixel size, or a different rule, is another run:
    assert settings_digest(_opts(classical_seeding(0.325).record())) != settings_digest(with_seeding)
    assert settings_digest(_opts({**micrometres, "seed_spacing_um": 6.0})) != settings_digest(with_seeding)


def test_a_run_that_kept_five_pixels_adds_no_seeding_and_differs_from_an_otsu_run_by_the_threshold_alone():
    from util.settings_digest import settings_difference, settings_digest, settings_key_for

    pixels = classical_seeding(None, seeds=SP).record()
    assert settings_difference(_opts(), _opts(pixels)) == ["classical_threshold"], "a record with no threshold entry is Otsu"
    otsu_era = {k: v for k, v in pixels.items() if k != "threshold"}      # the spacing rule adds nothing to the key
    assert settings_digest(_opts(otsu_era)) == settings_digest(_opts()), "no seeding, no threshold entry: the key of an Otsu build"
    assert settings_key_for(_opts(otsu_era)) == settings_key_for(_opts())
    assert settings_digest(_opts(pixels)) != settings_digest(_opts())


def test_another_engine_ignores_the_seeding_block():
    from util.settings_digest import settings_digest

    assert settings_digest(_opts(classical_seeding(PIXEL).record(), method="stardist_nuclei")) == settings_digest(
        _opts(method="stardist_nuclei"))


@pytest.mark.parametrize("background", ["robust_mesh", "sliding_disk"])
def test_a_typed_pixel_size_seeds_in_micrometres_for_any_run_and_any_background_method(tmp_path, monkeypatch, background):
    rows, info = _run(tmp_path, monkeypatch, None, extra=("--background", background, "--pixel_size_um", str(PIXEL)))
    assert rows == 2
    assert (info["classical_seeding"]["basis"], info["classical_seeding"]["pixel_size_um"],
            info["classical_seeding"]["seed_spacing_px"]) == ("micrometres", PIXEL, 40)
