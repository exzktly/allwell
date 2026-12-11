"""Every frame a 2-D run loads is reduced by the Z handling (tracker row P2).

The stacks here are built so that every wrong plane gives a different number: plane *k* holds ``100 * (k + 1)`` in a
disc, and exactly one *middle* plane is sharp (hard edge) while the others are Gaussian-blurred, so neither page 0 nor
the last plane is ever the sharpest, and "best focus" disagrees with both "page 0" and "max".
"""
from __future__ import annotations

import collections
import io
import logging
import random
import zipfile
from pathlib import Path

import numpy as np
import pytest
import tifffile
from scipy import ndimage

import process_microscopy as pm
from pipeline.auto_threshold import _sample_one_well
from pipeline.empty_well import sample_empty_well_images
from pipeline.field_quality import read_field_quality_block, saturated_fraction
from pipeline.io import load_2d_gray_with_ceiling, load_2d_reduced
from pipeline.zstack import ZSpec
from tests._pipeline_plate import run_main, stubbed_segmenter  # noqa: F401 (fixture)

SIZE = 48
DEPTH = 5


def _stack(sharp: int, depth: int = DEPTH, size: int = SIZE) -> np.ndarray:
    yy, xx = np.mgrid[0:size, 0:size]
    disc = ((yy - size // 2) ** 2 + (xx - size // 2) ** 2 < (size // 4) ** 2).astype(np.float64)
    planes = []
    for k in range(depth):
        plane = disc * 100.0 * (k + 1)
        if k != sharp:
            plane = ndimage.gaussian_filter(plane, 1.5 + abs(k - sharp))
        planes.append(plane)
    return np.round(np.stack(planes)).astype(np.uint16)


def _write(path: Path, stack: np.ndarray) -> Path:
    tifffile.imwrite(str(path), stack, photometric="minisblack")
    return path


def _spec(handling, **kw) -> ZSpec:
    return ZSpec(handling=handling, **kw)


def test_the_fixture_makes_page_zero_max_and_best_focus_three_different_frames():
    stack = _stack(sharp=2)
    assert not np.array_equal(stack[0], stack.max(axis=0))
    assert not np.array_equal(stack[2], stack.max(axis=0))
    assert not np.array_equal(stack[2], stack[0])


def test_no_handling_is_page_zero_byte_for_byte(tmp_path):
    path = _write(tmp_path / "s.tif", _stack(sharp=2))
    want, want_ceiling = load_2d_gray_with_ceiling(path)
    for spec in (None, ZSpec()):
        got = load_2d_reduced(path, spec)
        assert got.image.dtype == want.dtype and np.array_equal(got.image, want)
        assert got.ceiling == want_ceiling == 65535.0
        assert (got.plane_index, got.sat_frac_planes, got.planes_total) == (None, None, DEPTH)


def test_max_mean_plane_take_what_they_say(tmp_path):
    stack = _stack(sharp=2)
    path = _write(tmp_path / "s.tif", stack)
    top = load_2d_reduced(path, _spec("max"))
    assert np.array_equal(top.image, stack.max(axis=0).astype(np.float32))
    assert float(top.image.max()) == float(stack.max()) > float(stack[2].max()) and top.plane_index is None
    mean = load_2d_reduced(path, _spec("mean"))
    assert np.allclose(mean.image, stack.mean(axis=0, dtype=np.float64))
    third = load_2d_reduced(path, _spec("plane", plane_index=2))
    assert np.array_equal(third.image, stack[2].astype(np.float32)) and third.plane_index == 2
    assert float(third.image.max()) == 300.0
    assert top.ceiling == mean.ceiling == third.ceiling == 65535.0     # the stored type's ceiling, not the mean's float


def test_best_focus_takes_the_sharp_middle_plane(tmp_path):
    stack = _stack(sharp=2)
    got = load_2d_reduced(_write(tmp_path / "s.tif", stack), _spec("best_focus"))
    assert got.plane_index == 2
    assert np.array_equal(got.image, stack[2].astype(np.float32))


def _group_files(tmp_path, nuclear: np.ndarray, **channels: np.ndarray):
    nuc = _write(tmp_path / "exp_dapi_A01_F001_0h.tif", nuclear)
    return nuc, [_write(tmp_path / f"exp_{tok}_A01_F001_0h.tif", arr) for tok, arr in channels.items()]


def test_best_focus_index_is_applied_to_every_fluor_channel(tmp_path):
    nuclear, fluor = _stack(sharp=3), _stack(sharp=1)
    nuc, (gfp,) = _group_files(tmp_path, nuclear, gfp=fluor)
    nir, raws, acquisition, _ceilings = pm._load_image_group(
        nuc, [gfp], ["gfp"], None, _spec("best_focus"), nuclear_token="dapi")
    assert np.array_equal(nir, nuclear[3].astype(np.float32))
    assert np.array_equal(raws[0], fluor[3].astype(np.float32)), (
        "the fluor frame must be the plane chosen on the segmentation channel (plane 4), not its own sharpest")
    assert not np.array_equal(raws[0], fluor[1].astype(np.float32))
    assert acquisition["best_focus_plane_index"] == 3 and acquisition["z_planes"] == DEPTH


def test_a_phase_channel_takes_its_own_best_plane_under_max(tmp_path):
    nuclear, fluor, phase = _stack(sharp=3), _stack(sharp=3), _stack(sharp=1)
    nuc, (gfp, bf) = _group_files(tmp_path, nuclear, gfp=fluor, bf=phase)
    _nir, raws, acquisition, _c = pm._load_image_group(
        nuc, [gfp, bf], ["gfp", "bf"], None, _spec("max"), nuclear_token="dapi", phase_token="BF")
    assert np.array_equal(raws[0], fluor.max(axis=0).astype(np.float32))      # the readout is projected
    assert np.array_equal(raws[1], phase[1].astype(np.float32))               # the brightfield is not
    assert acquisition["phase_plane_index"] == 1


def test_a_phase_channel_under_plane_takes_the_named_plane(tmp_path):
    nuclear, phase = _stack(sharp=3), _stack(sharp=1)
    nuc, (bf,) = _group_files(tmp_path, nuclear, bf=phase)
    _nir, raws, acquisition, _c = pm._load_image_group(
        nuc, [bf], ["bf"], None, _spec("plane", plane_index=4), nuclear_token="dapi", phase_token="bf")
    assert np.array_equal(raws[0], phase[4].astype(np.float32))
    assert acquisition["phase_plane_index"] == 4


def test_a_phase_nuclear_channel_chooses_the_focus_the_others_follow(tmp_path):
    nuclear, fluor = _stack(sharp=2), _stack(sharp=4)
    nuc, (gfp,) = _group_files(tmp_path, nuclear, gfp=fluor)
    _nir, raws, acquisition, _c = pm._load_image_group(
        nuc, [gfp], ["gfp"], None, _spec("best_focus"), nuclear_token="dapi", phase_token="dapi")
    assert np.array_equal(raws[0], fluor[2].astype(np.float32))
    assert acquisition["phase_plane_index"] == acquisition["best_focus_plane_index"] == 2


def test_saturation_is_measured_per_plane(tmp_path):
    stack = np.full((3, SIZE, SIZE), 1000, dtype=np.uint16)
    stack[1, :4, :4] = 65535
    path = _write(tmp_path / "s.tif", stack)
    got = load_2d_reduced(path, _spec("mean"))
    assert got.sat_frac_planes == 16 / (SIZE * SIZE)
    # the reduced frame is below the ceiling everywhere, which is the wrong place to look
    assert saturated_fraction(got.image, dtype_max=got.ceiling) == 0.0
    nuc, _ = _group_files(tmp_path, stack)
    acquisition = pm._load_image_group(nuc, [], [], None, _spec("mean"), nuclear_token="dapi")[2]
    assert acquisition["sat_frac"] == 16 / (SIZE * SIZE)


def test_range_and_stride_choose_the_planes(tmp_path):
    values = [900, 10, 800, 20, 700, 30, 950]
    stack = np.stack([np.full((SIZE, SIZE), v, dtype=np.uint16) for v in values])
    path = _write(tmp_path / "s.tif", stack)
    got = load_2d_reduced(path, _spec("max", range_index=(1, 5), step_every=2))
    assert float(got.image.max()) == 30.0          # planes 2, 4, 6 (numbers); a start at plane 1 would give 900
    mean = load_2d_reduced(path, _spec("mean", range_index=(1, 5), step_every=2))
    assert float(mean.image[0, 0]) == pytest.approx(20.0)
    assert load_2d_reduced(path, _spec("max", range_index=(1, 5), step_every=2)).sat_frac_planes == 0.0


def test_a_missing_plane_fails_the_group_naming_the_member(tmp_path):
    path = _write(tmp_path / "exp_dapi_A01_F001_0h.tif", _stack(sharp=1, depth=3))
    with pytest.raises(ValueError, match=r"exp_dapi_A01_F001_0h\.tif: Plane 8 is not in this stack \(3 planes\)"):
        load_2d_reduced(path, _spec("plane", plane_index=7))
    with pytest.raises(ValueError, match="Plane 9 is not in this stack"):
        load_2d_reduced(path, _spec("max", range_index=(0, 8)))


def test_a_two_d_member_is_returned_as_it_is_under_every_handling(tmp_path):
    flat = _stack(sharp=0)[2]
    path = tmp_path / "flat.tif"
    tifffile.imwrite(str(path), flat)
    for spec in (_spec("max"), _spec("mean"), _spec("best_focus"), _spec("plane", plane_index=0)):
        got = load_2d_reduced(path, spec)
        assert np.array_equal(got.image, flat.astype(np.float32)) and got.planes_total == 1
    with pytest.raises(ValueError, match="Plane 2 is not in this stack"):
        load_2d_reduced(path, _spec("plane", plane_index=1))


# ── blanks ───────────────────────────────────────────────────────────────────

SCHEMA = ["experiment", "channel", "well", "fov", "timepoint"]


def _blank_input(tmp_path, **channels: np.ndarray) -> Path:
    folder = tmp_path / "in"
    folder.mkdir()
    with zipfile.ZipFile(folder / "B01.zip", "w") as zf:
        for tok, arr in channels.items():
            buf = io.BytesIO()
            tifffile.imwrite(buf, arr, photometric="minisblack")
            zf.writestr(f"exp_{tok}_B01_F001_0h.tif", buf.getvalue())
    return folder


def _blank(folder, z_spec, phase_token=""):
    got = sample_empty_well_images(folder, tokens=["gfp", "bf"], schema=SCHEMA, sep="_",
                                   background_wells=["B01"], z_spec=z_spec, phase_token=phase_token)
    frames = {tok: by_tp["_pooled"] if "_pooled" in by_tp else next(iter(by_tp.values())) for tok, by_tp in got.items()}
    return {tok: imgs[0] for tok, imgs in frames.items()}


def test_blank_frames_are_reduced(tmp_path):
    stack = _stack(sharp=1)
    folder = _blank_input(tmp_path, gfp=stack)
    assert np.array_equal(_blank(folder, _spec("max"))["gfp"], stack.max(axis=0).astype(np.float32))
    assert np.array_equal(_blank(folder, None)["gfp"], stack[0].astype(np.float32))


def test_a_blank_under_best_focus_takes_the_middle_considered_plane(tmp_path):
    stack = _stack(sharp=4)                      # the sharpest plane is the last; the middle of five is the third
    folder = _blank_input(tmp_path, gfp=stack)
    assert np.array_equal(_blank(folder, _spec("best_focus"))["gfp"], stack[2].astype(np.float32))
    narrowed = _blank(folder, _spec("best_focus", range_index=(1, 3)))["gfp"]
    assert np.array_equal(narrowed, stack[2].astype(np.float32))
    sharp_first = _stack(sharp=1)
    folder2 = tmp_path / "second"
    folder2.mkdir()
    assert np.array_equal(
        _blank(_blank_input(tmp_path / "second", gfp=sharp_first), _spec("best_focus", range_index=(1, 4)))["gfp"],
        sharp_first[3].astype(np.float32))        # planes 1..4: the middle (upper of two) is plane 3, not the sharp 1


def test_a_blank_phase_channel_follows_the_phase_rule(tmp_path):
    phase = _stack(sharp=1)
    folder = _blank_input(tmp_path, bf=phase)
    got = _blank(folder, _spec("max"), phase_token="bf")["bf"]
    assert np.array_equal(got, phase[1].astype(np.float32))


# ── auto-threshold ───────────────────────────────────────────────────────────

def test_auto_threshold_reads_the_phase_plane_the_run_took(tmp_path):
    labels = np.zeros((SIZE, SIZE), dtype=np.uint16)
    labels[SIZE // 2 - 4:SIZE // 2 + 4, SIZE // 2 - 4:SIZE // 2 + 4] = 1
    phase = _stack(sharp=3)
    buf = io.BytesIO()
    tifffile.imwrite(buf, labels)
    out = tmp_path / "A01_out.zip"
    with zipfile.ZipFile(out, "w") as zf:
        zf.writestr("exp_dapi_A01_F001_0h_labels.tif", buf.getvalue())
    inp = tmp_path / "A01.zip"
    pbuf = io.BytesIO()
    tifffile.imwrite(pbuf, phase, photometric="minisblack")
    with zipfile.ZipFile(inp, "w") as zf:
        zf.writestr("exp_bf_A01_F001_0h.tif", pbuf.getvalue())

    def sample(z_spec):
        per_channel = {"bf": []}
        with zipfile.ZipFile(out) as zf, zipfile.ZipFile(inp) as in_zf:
            _sample_one_well(
                zf, {("F001", "0h"): "exp_dapi_A01_F001_0h_labels.tif"}, {}, channels=["bf"], picked_tps={"0h"},
                per_channel=per_channel, attempted=collections.Counter(),
                decode_failed=collections.Counter(), cap=100, rng=random.Random(0),
                log=logging.getLogger("p2"), input_zf=in_zf, z_spec=z_spec,
                input_frames={("bf", "F001", "0h"): "exp_bf_A01_F001_0h.tif"})
        return per_channel["bf"]

    inside = float(phase[3][labels > 0].mean())
    assert sample(_spec("max"))[0] == inside                  # the best-focus plane, not page 0 and not the maximum
    assert sample(None)[0] == float(phase[0][labels > 0].mean())
    assert inside != float(phase[0][labels > 0].mean())


# ── through main ─────────────────────────────────────────────────────────────

def _stack_plate(tmp_path, *, depth=3):
    plate = tmp_path / "plate"
    (plate / "in").mkdir(parents=True)
    with zipfile.ZipFile(plate / "in" / "C01.zip", "w") as zf:
        for fov in ("F001", "F002"):
            for channel, base in (("DAPI", 100), ("GFP", 1000)):
                stack = np.stack([np.full((48, 48), base * (k + 1), dtype=np.uint16) for k in range(depth)])
                # page 0 is the dimmest, the last plane the brightest
                buf = io.BytesIO()
                tifffile.imwrite(buf, stack, photometric="minisblack")
                zf.writestr(f"exp_{channel}_C01_{fov}_0h.tif", buf.getvalue())
    return plate


def test_a_run_with_max_measures_the_brightest_plane_and_records_the_depth(tmp_path, monkeypatch, stubbed_segmenter):
    seen = []

    def _quantify(**k):
        mask = k["labels"] > 0
        seen.append(float(k["fluor_tophat"][-1][mask].mean()))   # [DAPI, GFP]: the readout is last
        return [{"well": "C01", "fov": Path(k["nuclear_path"]).name.split("_")[3], "timepoint": "0h",
                 "nucleus_id": 1, "area": 100.0, "gfp_mean": seen[-1]}]

    monkeypatch.setattr(pm, "_quantify_image_group", _quantify)
    plate = _stack_plate(tmp_path)
    assert run_main(monkeypatch, plate, extra=("--z_handling", "max", "--no_tophat_fluor")) == 0
    assert seen == [3000.0, 3000.0], "the readout must be measured on the brightest plane (3 x 1000), not page 0"
    fields = read_field_quality_block(plate / "out" / pm.PIPELINE_INFO_FILENAME)["wells"]["C01"]["fields"]
    assert [f["z_planes"] for f in fields] == [3, 3]


def test_a_run_naming_a_plane_that_is_not_there_writes_an_error_file_naming_the_member(
        tmp_path, monkeypatch, stubbed_segmenter):
    plate = _stack_plate(tmp_path)
    run_main(monkeypatch, plate, extra=("--z_handling", "plane", "--z_plane_index", "7"))
    errors = sorted((plate / "out" / "errors").glob("*.txt"))
    assert errors, "a field that could not be read at the asked plane must leave its traceback"
    text = errors[0].read_text()
    assert "exp_DAPI_C01_F001_0h.tif" in text and "Plane 8 is not in this stack (3 planes)" in text


# ── review round 1 ───────────────────────────────────────────────────────────

from pipeline.background import estimate_background_field  # noqa: E402
from pipeline.empty_well import _POOLED_TP  # noqa: E402
from pipeline.flatfield import estimate_basic_flatfield  # noqa: E402
from pipeline.io import PlaneRequestError  # noqa: E402


def _one_field_plate(tmp_path, blank_stacks: dict, sample_stacks: dict | None = None):
    """A plate of one sample well (C01) and one blank well (B01), one field each, one stack per channel."""
    plate = tmp_path / "plate"
    (plate / "in").mkdir(parents=True)
    wells = {"C01": sample_stacks or blank_stacks, "B01": blank_stacks}
    for well, stacks in wells.items():
        with zipfile.ZipFile(plate / "in" / f"{well}.zip", "w") as zf:
            for tok, arr in stacks.items():
                buf = io.BytesIO()
                tifffile.imwrite(buf, arr, photometric="minisblack")
                zf.writestr(f"exp_{tok}_{well}_F001_0h.tif", buf.getvalue())
    return plate


@pytest.fixture
def _models_seen(monkeypatch):
    seen: dict = {}
    real = pm._correct_image_group

    def _spy(*a, **k):
        seen.setdefault("background", k["background_models"])
        seen.setdefault("flatfield", k["flatfield_models"])
        return real(*a, **k)

    monkeypatch.setattr(pm, "_correct_image_group", _spy)
    return seen


def test_a_run_builds_its_empty_well_models_from_the_reduced_blank(tmp_path, monkeypatch, stubbed_segmenter,
                                                                    _models_seen):
    blank = {"DAPI": _stack(sharp=1), "GFP": _stack(sharp=1)}
    plate = _one_field_plate(tmp_path, blank, {"DAPI": _stack(sharp=1), "GFP": _stack(sharp=3)})
    extra = ("--z_handling", "max", "--background", "empty_well", "--background_well", "B01",
             "--flatfield", "empty_well")
    assert run_main(monkeypatch, plate, extra=extra) == 0
    top = blank["GFP"].max(axis=0).astype(np.float32)
    page0 = blank["GFP"][0].astype(np.float32)
    want_bg, wrong_bg = estimate_background_field([top]), estimate_background_field([page0])
    assert not np.array_equal(want_bg, wrong_bg)
    assert np.array_equal(_models_seen["background"]["gfp"][_POOLED_TP], want_bg)
    want_ff, wrong_ff = estimate_basic_flatfield([top]), estimate_basic_flatfield([page0])
    assert not np.array_equal(want_ff, wrong_ff)
    assert np.array_equal(_models_seen["flatfield"]["gfp"][_POOLED_TP], want_ff)


def test_a_basic_flatfield_is_built_from_the_reduced_frames_of_the_plate(tmp_path, monkeypatch, stubbed_segmenter,
                                                                          _models_seen):
    stacks = {"DAPI": _stack(sharp=1), "GFP": _stack(sharp=1)}
    plate = _one_field_plate(tmp_path, stacks)
    (plate / "in" / "B01.zip").unlink()                     # one well, one field: one frame per channel
    assert run_main(monkeypatch, plate, extra=("--z_handling", "max", "--flatfield", "basic")) == 0
    top, page0 = stacks["GFP"].max(axis=0).astype(np.float32), stacks["GFP"][0].astype(np.float32)
    want, wrong = estimate_basic_flatfield([top]), estimate_basic_flatfield([page0])
    assert not np.array_equal(want, wrong)
    assert np.array_equal(_models_seen["flatfield"]["gfp"][_POOLED_TP], want)


def test_a_blank_asked_for_a_plane_it_lacks_stops_the_run_naming_the_member(tmp_path):
    folder = _blank_input(tmp_path, gfp=_stack(sharp=1, depth=3))
    with pytest.raises(PlaneRequestError, match=r"exp_gfp_B01_F001_0h\.tif: Plane 5 is not in this stack \(3 planes\)"):
        _blank(folder, _spec("plane", plane_index=4))


# ── the phase rule under best focus, and mixed depths ────────────────────────

def test_a_phase_channel_that_is_not_the_segmentation_channel_takes_its_own_plane_under_best_focus(tmp_path):
    nuclear, fluor, phase = _stack(sharp=3), _stack(sharp=0), _stack(sharp=1)
    nuc, (gfp, bf) = _group_files(tmp_path, nuclear, gfp=fluor, bf=phase)
    _nir, raws, acquisition, _c = pm._load_image_group(
        nuc, [gfp, bf], ["gfp", "bf"], None, _spec("best_focus"), nuclear_token="dapi", phase_token="bf")
    assert np.array_equal(raws[0], fluor[3].astype(np.float32))          # the readout follows the segmentation plane
    assert np.array_equal(raws[1], phase[1].astype(np.float32))          # the brightfield does not
    assert acquisition["phase_plane_index"] == 1 and acquisition["best_focus_plane_index"] == 3


def test_a_one_plane_segmentation_channel_with_a_stacked_readout_fails_the_group_under_best_focus(tmp_path):
    flat = tmp_path / "exp_dapi_A01_F001_0h.tif"
    tifffile.imwrite(str(flat), _stack(sharp=0)[2])
    gfp = _write(tmp_path / "exp_gfp_A01_F001_0h.tif", _stack(sharp=1))
    with pytest.raises(PlaneRequestError) as info:
        pm._load_image_group(flat, [gfp], ["gfp"], None, _spec("best_focus"), nuclear_token="dapi")
    text = str(info.value)
    assert "exp_dapi_A01_F001_0h.tif" in text and "has one plane" in text
    assert "exp_gfp_A01_F001_0h.tif has 5" in text


# ── colour members ───────────────────────────────────────────────────────────

def _grey_rgb(tmp_path, corner: int = 255) -> Path:
    grey = np.full((SIZE, SIZE), 40, dtype=np.uint8)
    grey[:4, :4] = corner
    path = tmp_path / "exp_dapi_A01_F001_0h.tif"
    tifffile.imwrite(str(path), np.stack([grey] * 3, axis=-1), photometric="rgb")
    return path


def test_a_colour_member_keeps_its_saturation_under_a_handling(tmp_path):
    nuc = _grey_rgb(tmp_path)
    acquisition = pm._load_image_group(nuc, [], [], None, _spec("max"), nuclear_token="dapi")[2]
    assert acquisition["sat_frac"] == 16 / (SIZE * SIZE)


def test_a_colour_member_follows_the_plane_rule(tmp_path):
    nuc = _grey_rgb(tmp_path)
    assert load_2d_reduced(nuc, _spec("plane", plane_index=0)).plane_index == 0
    with pytest.raises(PlaneRequestError, match="Plane 2 is not in this stack"):
        load_2d_reduced(nuc, _spec("plane", plane_index=1))
