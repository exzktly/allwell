"""The smFISH spot filter of a whole-volume run: per plane in 2-D or one 3-D filter with the Z step (tracker row V2).

The 3-D tests go through ``correct_volume`` with the orchestrator's own ``_correct_image_group``, because the defect this row
can have is a sequence one: the per-plane kernel still running inside ``_correct_image_group`` and the 3-D filter run again on
its output, which no test of ``filter_volume`` on its own can see.
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest

import process_microscopy as pm
from pipeline.smfish_filter import (
    SMFISH_LOG_SIGMA_PX, SMFISH_LOG_SIGMA_Z_FLOOR, apply_smfish_log, filter_volume, smfish_sigma)
from pipeline.zstack_volume import VolumePlan, VolumeScale, block_arguments, correct_volume, plan_volume
from pipeline.zstack_record import z_block_for_run
from tests._pipeline_plate import run_main
from tests.test_zstack_volume import _RUN, _args, _parsed, _plate, _record, _run_real
from util.settings_digest import settings_digest

SIZE = 32
SCALE = VolumeScale(z_um=0.65, y_um=0.65, x_um=0.65)


def _spots() -> np.ndarray:
    """Five planes of 100 background-free counts: spot A (3 x 3 px) on planes 1-3, spot B of the same intensity on plane 2 only."""
    stack = np.zeros((5, SIZE, SIZE), np.float32)
    stack[1:4, 7:10, 7:10] = 100.0
    stack[2, 22:25, 22:25] = 100.0
    return stack


def _correct(stack: np.ndarray, plan: VolumePlan | None, *, smfish=("GFP",)):
    """``correct_volume`` over the orchestrator's real corrector, with the background and flat-field off so the filter's input is *stack*."""
    nuclear = np.ones_like(stack)
    return correct_volume(
        pm._correct_image_group, nuclear, [stack], plan=plan, nuclear_path=Path("exp_DAPI_C01_F001_0h.tif"),
        nuclear_token="DAPI", fluor_tokens=["GFP"], tophat_nir=False, tophat_radius_nir=15, tophat_fluor=[False],
        tophat_radius_fluor=[15], fft_small_nir=0, fft_small_fluor=None, flatfield_mode="none", flatfield_models=None,
        background_method="none", background_models=None, smfish_tokens=list(smfish), mesh_ratio=3.0, mesh_sigma=3.0,
        schema=None, sep="_")


def _plan(kind: str | None) -> VolumePlan:
    return VolumePlan("linked", kind, SCALE)


def _peaks(filtered: np.ndarray) -> tuple[float, float]:
    return float(filtered[:, 6:11, 6:11].max()), float(filtered[:, 21:26, 21:26].max())


def test_per_plane_is_byte_identical_to_the_2d_filter():
    stack = _spots()
    corrected = _correct(stack, _plan("per_plane"))[4][0]
    want = np.stack([apply_smfish_log(plane) for plane in stack])
    assert np.array_equal(corrected, want) and corrected.dtype == want.dtype
    # The centre of a 3 x 3 block of 100 under the kernel is 100 * (2+3+2 + 3+4+3 + 2+3+2): the same for both spots, on plane 2.
    assert _peaks(corrected) == (2400.0, 2400.0)


def test_3d_filter_responds_to_a_spot_that_spans_planes_more_than_to_one_that_does_not():
    stack = _spots()
    three_d = _correct(stack, _plan("3d"))[4][0]
    a3, b3 = _peaks(three_d)
    # Through correct_volume the result is the 3-D filter of the corrected stack once: a doubled filter (the 2-D kernel
    # first, then this) would be a different array, and so would filtering a plane alone.
    assert np.array_equal(three_d, filter_volume(stack, SCALE))
    assert a3 > 1.5 * b3, f"a spot on three planes ({a3:.1f}) must out-rank the same spot on one plane ({b3:.1f})"
    per_plane = _correct(stack, _plan("per_plane"))[4][0]
    assert _peaks(per_plane) == (2400.0, 2400.0), "per plane cannot tell them apart"
    assert (round(a3, 1), round(b3, 1)) == (41.7, 19.6), "the 3-D values are on their own scale, not the kernel's"


def test_the_2d_kernel_does_not_run_inside_the_per_plane_correction_of_a_3d_run(monkeypatch):
    # correct_volume filters from the background-corrected stack itself, so a 2-D kernel left running inside each plane's
    # correction would not change a value: it would filter every smFISH plane a second time and throw the result away.
    # The orchestrator's kernel is therefore counted, and the keyword each plane's call is given is read.
    seen: list = []
    real = apply_smfish_log
    monkeypatch.setattr(pm, "apply_smfish_log", lambda image: seen.append(1) or real(image))
    stack = _spots()
    _correct(stack, _plan("3d"))
    assert seen == [], f"the 2-D smFISH kernel ran {len(seen)} time(s) inside a 3-D run's per-plane correction"
    _correct(stack, _plan("per_plane"))
    assert seen == [], "a per-plane run filters in correct_volume, once per plane, with the same kernel"


def test_sigma_z_follows_the_scale_and_is_floored():
    assert smfish_sigma(VolumeScale(1.3, 0.65, 0.65)) == pytest.approx([SMFISH_LOG_SIGMA_PX * 0.5, 1.37, 1.37])
    assert smfish_sigma(VolumeScale(0.65, 0.65, 0.65)) == pytest.approx([1.37, 1.37, 1.37])
    floored = smfish_sigma(VolumeScale(6.5, 0.65, 0.65))       # 1.37 * 0.1 = 0.137 planes: below half a plane
    assert floored == [SMFISH_LOG_SIGMA_Z_FLOOR, 1.37, 1.37] and SMFISH_LOG_SIGMA_Z_FLOOR == 0.5
    with pytest.raises(ValueError, match="needs the Z step and the pixel size"):
        smfish_sigma(VolumeScale(None, 0.65, 0.65))
    # And it is the σ the filter uses: a plane-thin spot is not smeared into its neighbours by a floored σ_z.
    spot = np.zeros((7, 15, 15), np.float32)
    spot[3, 7, 7] = 1.0
    assert not np.array_equal(filter_volume(spot, VolumeScale(6.5, 0.65, 0.65)), filter_volume(spot, VolumeScale(1.3, 0.65, 0.65)))
    block = z_block_for_run(*block_arguments(_args(z_handling="volume"), _plan("3d"), None)[:1], planes_total=5, z_step_um=0.65)
    assert block["smfish_sigma"] == pytest.approx([1.37, 1.37, 1.37])
    per_plane_block = z_block_for_run(*block_arguments(_args(z_handling="volume"), _plan("per_plane"), None)[:1],
                                      planes_total=5, z_step_um=0.65)
    assert per_plane_block["smfish_sigma"] is None and per_plane_block["smfish_filter_z"] == "per_plane"


def test_default_is_3d_and_falls_back_without_a_z_step():
    spots = {"smfish_tokens": ["GFP"]}
    assert plan_volume(_args(**spots), _record(), depth=11).smfish_filter_z == "3d"
    # The classical segmenter's default volume method is 3d too, so a missing scale substitutes it first; the run below asks
    # for linked where only the smFISH filter's substitution is under test.
    linked = {"z_volume_method": "linked"}
    assert plan_volume(_args(**spots, **linked, smfish_filter_z="per_plane"), _record(step=None), depth=11).fallbacks == ()
    plan = plan_volume(_args(**spots, **linked), _record(step=None), depth=11)
    assert plan.smfish_filter_z == "per_plane"
    assert plan.fallbacks == ({"option": "smfish_filter_z", "asked": "3d", "used": "per_plane", "reason": "no Z step"},)
    plan = plan_volume(_args(**spots, **linked, smfish_filter_z="3d"), _record(pixel=None), depth=11)
    assert plan.fallbacks == ({"option": "smfish_filter_z", "asked": "3d", "used": "per_plane", "reason": "no pixel size"},)
    plan = plan_volume(_args(**spots), _record(step=None), depth=11)
    assert plan.fallbacks == ({"option": "volume_method", "asked": "3d", "used": "linked", "reason": "no Z step"},
                              {"option": "smfish_filter_z", "asked": "3d", "used": "per_plane", "reason": "no Z step"}), (
        "both defaults substituted, each recorded once, the method first")
    assert plan_volume(_args(**spots, z_step_um=0.4, pixel_size_um=0.5), None, depth=11).smfish_filter_z == "3d"
    assert plan_volume(_args(), _record(step=None), depth=11).smfish_filter_z is None, "no smFISH channel: nothing to substitute"
    assert plan_volume(_args(**linked), _record(step=None), depth=11).fallbacks == (), "no smFISH channel: no filter fallback"


def test_the_3d_filter_takes_sigma_z_on_the_z_axis_and_the_lateral_sigma_on_y_and_x():
    from scipy.ndimage import gaussian_laplace

    impulse = np.zeros((9, 15, 15), np.float32)
    impulse[4, 7, 7] = 1.0
    got = filter_volume(impulse, VolumeScale(1.3, 0.65, 0.65))
    # σ_z = 1.37 * 0.65 / 1.3 = 0.685 planes, 1.37 px laterally; a tuple in the other order would blur 0.685 px across X.
    want = -gaussian_laplace(impulse, sigma=(1.37 * 0.5, 1.37, 1.37))
    assert np.allclose(got, want, atol=1e-7)
    assert not np.allclose(got, -gaussian_laplace(impulse, sigma=(1.37, 1.37, 1.37 * 0.5)), atol=1e-7)


def test_a_volume_run_filters_smfish_as_its_plan_chose_and_writes_the_stack(tmp_path, monkeypatch):
    """Row V9: a volume run with smFISH tokens runs the filter its plan chose, once per field group and by that kernel only,
    and writes the filtered stack as the well's ``_smfish`` member (one page per measured plane), because Review counts spots
    on it."""
    import io
    import zipfile

    import tifffile

    import pipeline.zstack_volume as zv

    real_vol, real_2d = zv.filter_volume, zv.apply_smfish_log
    for kind, other in (("3d", "per_plane"), ("per_plane", "3d")):
        calls: list[str] = []
        monkeypatch.setattr(zv, "filter_volume", lambda *a, **k: calls.append("3d") or real_vol(*a, **k))
        monkeypatch.setattr(zv, "apply_smfish_log", lambda *a, **k: calls.append("per_plane") or real_2d(*a, **k))
        plate = _plate(tmp_path / kind, _record(step=0.65, pixel=0.65, planes=5))
        assert _run_real(monkeypatch, plate, "--smfish_tokens", "GFP", "--smfish_filter_z", kind) == 0
        assert _z_block(plate)["smfish_filter_z"] == kind
        assert set(calls) == {kind} and other not in calls, f"asked for {kind}, the run called {calls}"
        with zipfile.ZipFile(plate / "out" / "C01_out.zip") as zf:
            names = [n for n in zf.namelist() if n.endswith("_smfish.tif")]
            assert names == ["exp_GFP_C01_F001_0h_smfish.tif"], f"the well's archive holds {zf.namelist()}"
            written = tifffile.imread(io.BytesIO(zf.read(names[0])))
        assert written.shape[0] == 5 and written.dtype == np.float32, "a float32 stack, one page per measured plane"
        assert float(written.max()) > 0.0, "the filtered image, not an empty one"


def test_smfish_filter_flag_needs_volume_and_smfish_tokens():
    assert _parsed("--smfish_filter_z", "3d") == "--smfish_filter_z needs --z_handling volume."
    assert _parsed("--z_handling", "max", "--smfish_filter_z", "per_plane", "--smfish_tokens", "GFP") == \
        "--smfish_filter_z needs --z_handling volume."
    assert _parsed("--z_handling", "volume", "--smfish_filter_z", "3d") == (
        "--smfish_filter_z needs --smfish_tokens: it chooses how the spot filter runs, and none is asked for.")
    args = _parsed("--z_handling", "volume", "--smfish_filter_z", "per_plane", "--smfish_tokens", "GFP")
    assert args.smfish_filter_z == "per_plane"
    assert _parsed("--z_handling", "volume", "--smfish_tokens", "GFP").smfish_filter_z is None, "absent stays absent until the plan"


def test_the_filter_is_in_the_settings_digest_only_when_set():
    base = {"segmentation_method": "stardist_nuclei", "nuclear_token": "DAPI", "z_handling": "volume",
            "smfish_tokens": ["GFP"]}
    assert settings_digest({**base, "smfish_filter_z": None}) == settings_digest(base)
    assert settings_digest({**base, "smfish_filter_z": "3d"}) != settings_digest({**base, "smfish_filter_z": "per_plane"})


def _z_block(plate: Path) -> dict:
    return json.loads((plate / "out" / pm.PIPELINE_INFO_FILENAME).read_text())["z"]


def test_a_run_resolves_the_filter_into_its_record_and_its_settings(tmp_path, monkeypatch):
    plate = _plate(tmp_path, _record(step=0.65, pixel=0.65, planes=5))
    assert run_main(monkeypatch, plate, extra=(*_RUN, "--smfish_tokens", "GFP")) == 0
    z = _z_block(plate)
    assert (z["smfish_filter_z"], z["fallbacks"], z["blank_reduction"]) == ("3d", [], None), "no blank was read"
    assert z["smfish_sigma"] == pytest.approx([1.37, 1.37, 1.37])
    options = json.loads((plate / "out" / pm.PIPELINE_INFO_FILENAME).read_text())["execution_options"]
    assert options["smfish_filter_z"] == "3d", "the digest is taken over the resolved value, not the flag as typed"


def test_a_run_without_a_z_step_says_it_used_the_per_plane_filter(tmp_path, monkeypatch):
    plate = _plate(tmp_path, _record(step=None, pixel=0.65, planes=5))
    assert _run_real(monkeypatch, plate, "--smfish_tokens", "GFP") == 0
    z = _z_block(plate)
    assert (z["smfish_filter_z"], z["smfish_sigma"]) == ("per_plane", None)
    assert z["fallbacks"] == [{"option": "volume_method", "asked": "3d", "used": "linked", "reason": "no Z step"},
                              {"option": "smfish_filter_z", "asked": "3d", "used": "per_plane", "reason": "no Z step"}], (
        "the classical segmenter's default 3d is substituted for the same reason")
