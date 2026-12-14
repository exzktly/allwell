"""Whole volume with a Cellpose method (tracker row V1): the call Cellpose is given, the plan that picks it, the worker cap.

Cellpose is not installed in CI, so the model is a stand-in that records every ``eval`` call (its keyword arguments, the
shape and the values of what it was handed, and whether the calling thread was inside ``_deliberate_batch``) and returns a
connected-components labelling of the stack. Every assertion on the call is on what reached ``eval`` (the outbound call,
CLAUDE.md §7.4), not on what the code computed on the way. One test runs the real model where Cellpose is importable.
"""

from __future__ import annotations

import io
import zipfile
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
import tifffile
from scipy import ndimage

import pipeline.cellpose as cp
from pipeline import zstack_volume
from pipeline.parallelism import volume_worker_cap
from pipeline.zstack_volume import (
    VOLUME_GPU_PEAK_BYTES, VOLUME_PEAK_FACTOR, VolumePlan, VolumeScale, fit_volume_workers, peak_key, plan_volume,
    segment_volume)
from tests._pipeline_plate import run_main
from util.acquisition_record import new_record, new_timepoint, write_record


class FakeCellpose:
    """A Cellpose model that records each ``eval`` and labels the stack's connected bright regions in 3-D."""

    def __init__(self, labels=None):
        self.calls: list[dict] = []
        self.labels = labels

    def eval(self, stack, **kwargs):
        self.calls.append({"stack": np.array(stack), "batching": getattr(cp._BATCHING, "active", False), **kwargs})
        if self.labels is not None:
            return (self.labels, None, None)
        brightest = np.asarray(stack)[..., 0] if np.asarray(stack).ndim == 4 else np.asarray(stack)
        return (ndimage.label(brightest > brightest.mean())[0], None, None)


@pytest.fixture
def fake(monkeypatch):
    model = FakeCellpose()
    monkeypatch.setattr(cp, "_cellpose_model", lambda model_type=cp.DEFAULT_MODEL: model)
    monkeypatch.setattr(cp, "cellpose_major", lambda version=None: 4)
    return model


def _args(**kw) -> SimpleNamespace:
    base = dict(segmentation_method="cellpose", z_handling="volume", z_plane_index=None, z_range_index=None, z_step_every=None,
                z_volume_method=None, z_step_um=None, pixel_size_um=None)
    return SimpleNamespace(**{**base, **kw})


def _volume(depth=6, side=24) -> np.ndarray:
    stack = np.zeros((depth, side, side), np.float32)
    stack[1:4, 4:10, 4:10] = 100.0
    stack[2:6, 14:20, 14:20] = 200.0
    return stack


# ── the call Cellpose is given ───────────────────────────────────────────────────────────────────────────────────────


def test_volume_calls_cellpose_with_z_axis_do_3d_and_the_anisotropy(fake):
    """Every second plane of 11 at a stored 0.5 um step and a 0.2 um pixel: the planes held are 1.0 um apart, so the anisotropy
    is 5.0. The stored step over the pixel (2.5) is the wrong stride-blind answer and the step in micrometres (1.0) the unit-blind one."""
    plan = plan_volume(_args(z_step_every=2, z_step_um=0.5, pixel_size_um=0.2), None, depth=11)
    assert (plan.volume_method, plan.scale.z_um, plan.scale.anisotropy) == ("3d", 1.0, 5.0)
    stack = _volume()
    labels = segment_volume(None, plan, "cellpose", stack, [], cellpose_diameter=17.0, cellpose_flow_threshold=0.3,
                            cellpose_cellprob_threshold=-1.0, cellpose_model="cpsam", fluor_tokens=[])
    (call,) = fake.calls
    stack_seen = call.pop("stack")
    assert call == {"batching": False, "z_axis": 0, "do_3D": True, "anisotropy": 5.0, "diameter": 17.0, "flow_threshold": 0.3,
                    "cellprob_threshold": -1.0}
    assert "stitch_threshold" not in call
    np.testing.assert_array_equal(stack_seen, stack)
    assert labels.dtype == np.int32 and labels.shape == stack.shape and labels.max() == 2


def test_a_diameter_of_zero_passes_none_so_cellpose_keeps_its_own_scale(fake):
    segment_volume(None, plan_volume(_args(z_step_um=0.5, pixel_size_um=0.5), None, depth=6), "cellpose", _volume(), [])
    assert fake.calls[0]["diameter"] is None


def test_the_nucleus_stack_is_passed_on_a_channel_axis(fake):
    """The segmentation channel is channel 0 and the named fluorescence channel channel 1, on the last axis, whichever case the token is typed in."""
    plan = plan_volume(_args(z_step_um=0.5, pixel_size_um=0.5), None, depth=6)
    nir = _volume()
    other, nucleus = np.full_like(nir, 7.0), np.full_like(nir, 9.0)
    segment_volume(None, plan, "cellpose", nir, [other, nucleus], fluor_tokens=["GFP", "Hoechst"],
                   cellpose_nuclei_channel="hoechst")
    (call,) = fake.calls
    assert call["stack"].shape == nir.shape + (2,)
    np.testing.assert_array_equal(call["stack"][..., 0], nir)
    np.testing.assert_array_equal(call["stack"][..., 1], nucleus)       # not the first fluorescence channel (7.0)
    assert call["channel_axis"] == -1 and call["z_axis"] == 0 and call["do_3D"] is True and "channels" not in call


def test_cellpose_3_is_told_the_channels_as_the_2d_path_tells_them(fake, monkeypatch):
    monkeypatch.setattr(cp, "cellpose_major", lambda version=None: 3)
    plan = plan_volume(_args(z_step_um=0.5, pixel_size_um=0.5), None, depth=6)
    segment_volume(None, plan, "cellpose", _volume(), [_volume()], fluor_tokens=["N"], cellpose_nuclei_channel="N")
    assert fake.calls[0]["channels"] == [1, 2] and fake.calls[0]["channel_axis"] == -1


def test_no_nucleus_channel_named_passes_the_stack_alone(fake):
    plan = plan_volume(_args(z_step_um=0.5, pixel_size_um=0.5), None, depth=6)
    segment_volume(None, plan, "cellpose", _volume(), [_volume()], fluor_tokens=["GFP"], cellpose_nuclei_channel="")
    assert fake.calls[0]["stack"].ndim == 3 and "channel_axis" not in fake.calls[0]


def test_stitched_planes_pass_stitch_threshold_and_never_do_3d_or_an_anisotropy(fake):
    """The alternative of §8a Q134: Cellpose's own stitching, which needs no scale. A stack with neither flag would come back 2-D."""
    plan = plan_volume(_args(z_volume_method="linked", z_step_um=0.5, pixel_size_um=0.2), None, depth=11)
    assert plan.volume_method == "linked"
    segment_volume(None, plan, "cellpose", _volume(), [], cellpose_flow_threshold=0.4)
    (call,) = fake.calls
    call.pop("stack")
    assert call == {"batching": False, "z_axis": 0, "do_3D": False, "stitch_threshold": 0.5, "diameter": None,
                    "flow_threshold": 0.4, "cellprob_threshold": 0.0}


def test_the_stitched_planes_do_not_call_the_orchestrators_2d_segmenter(fake):
    """A Cellpose volume is Cellpose's own call, so the per-plane segmenter that plane linking would use is never invoked."""
    plan = plan_volume(_args(z_volume_method="linked"), None, depth=6)

    def segment(**_):
        raise AssertionError("plane linking's per-plane segmenter was used for Cellpose")

    labels = segment_volume(segment, plan, "cellpose", _volume(), [])
    assert labels.shape == _volume().shape and len(fake.calls) == 1


def test_a_label_image_that_is_not_a_volume_is_refused_rather_than_returned(monkeypatch):
    """M2: a stack handed to Cellpose with no 3-D flag returns one 2-D label image; a volume must never be one."""
    monkeypatch.setattr(cp, "_cellpose_model", lambda model_type=cp.DEFAULT_MODEL: FakeCellpose(np.ones((24, 24), np.int32)))
    with pytest.raises(RuntimeError, match=r"labels of shape \(24, 24\) for a stack of shape \(6, 24, 24\)"):
        cp.segment_volume(_volume(), anisotropy=None, native_3d=False)


def test_native_3d_without_an_anisotropy_is_refused_before_cellpose_is_called(fake):
    with pytest.raises(ValueError, match="needs the Z spacing and the pixel size"):
        cp.segment_volume(_volume(), anisotropy=None, native_3d=True)
    assert fake.calls == []


def test_a_volume_is_not_a_deliberate_batch_so_cellpose_warnings_are_heard(fake):
    """H5 scopes the muting of "3D stack used" to a batch of 2-D crops; a volume is not one (checked at the call, on its thread)."""
    cp.segment_volume(_volume(), anisotropy=3.0)
    assert fake.calls[0]["batching"] is False
    assert not getattr(cp._BATCHING, "active", False)


# ── the plan ─────────────────────────────────────────────────────────────────────────────────────────────────────────


def test_cellpose_defaults_to_native_3d_and_keeps_the_alternative(fake):
    assert plan_volume(_args(z_step_um=0.5, pixel_size_um=0.5), None, depth=6).volume_method == "3d"
    assert plan_volume(_args(segmentation_method="cellpose_labelfree", z_step_um=0.5, pixel_size_um=0.5), None,
                       depth=6).volume_method == "3d"
    assert plan_volume(_args(z_volume_method="linked", z_step_um=0.5, pixel_size_um=0.5), None, depth=6).volume_method == "linked"


def test_no_z_step_falls_back_to_stitched_planes_and_records_it_instead_of_refusing():
    """Q36 refused Cellpose with no step because it had no per-plane path; Q134 gave it one (stitched planes need no scale)."""
    plan = plan_volume(_args(), None, depth=6)
    assert plan.volume_method == "linked"
    assert plan.fallbacks == ({"option": "volume_method", "asked": "3d", "used": "linked", "reason": "no Z step"},)


def test_the_peak_key_follows_the_engine_and_the_method():
    for engine in ("cellpose", "cellpose_labelfree"):
        assert peak_key(VolumePlan("3d", None, VolumeScale(1.0, 0.5, 0.5)), engine) == "cellpose_3d"
        assert peak_key(VolumePlan("linked", None, VolumeScale(None, None, None)), engine) == "cellpose_stitched"
    assert peak_key(VolumePlan("linked", None, VolumeScale(None, None, None)), "stardist_nuclei") == "linked"


# ── the worker cap: the host's and the GPU's, the smaller ────────────────────────────────────────────────────────────

GB = 10 ** 9
#: 11 planes of 2048 x 2048, 16-bit, one channel: M2's stack as the run sizes a group.
GROUP = 11 * 2048 * 2048 * 2


def test_the_host_cap_uses_m2s_peak_factor():
    """Host memory 400 GB, 60% share: 240 GB over one group's 92.3 MB x 240 (22.2 GB) is 10 workers; the stitched factor of 20 is 130."""
    assert volume_worker_cap(GROUP, available=400 * GB, peak_key="cellpose_3d", gpu_free=[]) == 10
    assert volume_worker_cap(GROUP, available=400 * GB, peak_key="cellpose_stitched", gpu_free=[]) == 130


@pytest.mark.parametrize("host_gb, gpu_free_gb, expected", [
    (400, [10], 2),         # the GPU holds 10 // 4.5 = 2, the host 10
    (400, [10, 5], 3),      # two GPUs: 2 + 1
    (100, [100], 2),        # the host holds 100 * 0.6 / 22.2 = 2; the GPU 22
    (10, [100], 1),         # a host that holds none still runs one well
    (400, [1], 1),          # a GPU with less than one worker's room still runs one
])
def test_gpu_and_host_caps_take_the_smaller(host_gb, gpu_free_gb, expected):
    got = volume_worker_cap(GROUP, available=host_gb * GB, peak_key="cellpose_3d", gpu_free=[g * GB for g in gpu_free_gb])
    assert got == expected


def test_a_host_with_no_gpu_is_capped_by_the_host_alone():
    assert volume_worker_cap(GROUP, available=400 * GB, peak_key="cellpose_3d", gpu_free=[]) == 10


def test_a_key_with_no_gpu_peak_ignores_the_gpus():
    assert "linked" not in VOLUME_GPU_PEAK_BYTES
    assert volume_worker_cap(1000, available=1_000_000, peak_key="linked", gpu_free=[1]) == 30    # 600,000 / (1000 x 20)


def test_unreadable_host_memory_still_lets_a_gpu_cap_the_run(monkeypatch):
    monkeypatch.setattr("pipeline.nanowell_parallel.memory_available", lambda: None)
    assert volume_worker_cap(GROUP, peak_key="cellpose_3d", gpu_free=[10 * GB]) == 2
    assert volume_worker_cap(GROUP, peak_key="classical_3d_spacing") is None


def test_the_gpu_figures_are_in_the_peak_tables_m2_set():
    assert VOLUME_PEAK_FACTOR["cellpose_3d"] == 240.0 and VOLUME_GPU_PEAK_BYTES["cellpose_3d"] == 4_500_000_000
    assert set(VOLUME_GPU_PEAK_BYTES) <= set(VOLUME_PEAK_FACTOR)


def test_the_run_reads_the_gpus_and_says_when_none_could_be_read(monkeypatch, caplog):
    """The run's own call (``fit_volume_workers``): GPU memory reaches the cap, and the missing reading is logged."""
    import logging

    log = logging.getLogger("test_cellpose3d")
    zips = [("A01", Path("A01.zip"))]
    monkeypatch.setattr(zstack_volume, "group_bytes", lambda *a, **k: GROUP)
    plan = VolumePlan("3d", None, VolumeScale(1.0, 0.5, 0.5))
    monkeypatch.setattr("pipeline.parallelism.visible_gpu_free_bytes", lambda: [10 * GB])
    shared: dict = {"z_spec": None}
    assert fit_volume_workers(plan, shared, zips, 8, 1, log, segmentation_method="cellpose", available=400 * GB) == 2
    monkeypatch.setattr("pipeline.parallelism.visible_gpu_free_bytes", lambda: [])
    with caplog.at_level(logging.INFO, logger="test_cellpose3d"):
        assert fit_volume_workers(plan, shared, zips, 8, 1, log, segmentation_method="cellpose", available=400 * GB) == 8      # the host holds 10: the run keeps its 8
    assert any(zstack_volume.NO_GPU_MEMORY in r.getMessage() for r in caplog.records)


# ── through the app's own call sequence ──────────────────────────────────────────────────────────────────────────────

SIZE = 64


def _disc(cy, cx, radius):
    yy, xx = np.mgrid[:SIZE, :SIZE]
    return (yy - cy) ** 2 + (xx - cx) ** 2 < radius ** 2


def _plate(tmp_path: Path, step=0.5, pixel=0.65) -> Path:
    plate = tmp_path / "plate"
    (plate / "in").mkdir(parents=True)
    nuc = np.zeros((5, SIZE, SIZE), np.uint16)
    for mask, planes in ((_disc(16, 16, 6), (1, 2, 3)), (_disc(46, 46, 7), (0, 1, 2, 3, 4))):
        for k in planes:
            nuc[k][mask] = 500
    with zipfile.ZipFile(plate / "in" / "C01.zip", "w") as zf:
        for token, stack in (("DAPI", nuc), ("GFP", nuc)):
            buf = io.BytesIO()
            tifffile.imwrite(buf, stack, photometric="minisblack")
            zf.writestr(f"exp_{token}_C01_F001_0h.tif", buf.getvalue())
    record = new_record()
    tp = new_timepoint()
    tp.update(z_step_um=step, z_planes=5, z_import="kept", z_plane_indices_kept=None, pixel_size_um={"x": pixel, "y": pixel})
    record["timepoints"]["0h"] = tp
    record["tiles"].append({"well": "C01", "field": "F001", "timepoint": "0h", "mosaic_xy_px": None, "stage_xy_um": None,
                            "source_file": None})
    write_record(plate, record)
    return plate


def _run(monkeypatch, tmp_path, *flags, step=0.5):
    plate = _plate(tmp_path, step=step)
    model = FakeCellpose()
    monkeypatch.setattr(cp, "_cellpose_model", lambda model_type=cp.DEFAULT_MODEL: model)
    monkeypatch.setattr(cp, "cellpose_major", lambda version=None: 4)
    code = run_main(monkeypatch, plate, extra=("--segmentation_method", "cellpose", "--z_handling", "volume",
                                               "--no_tophat_nir", "--no_tophat_fluor", *flags))
    return plate, model, code


def test_main_hands_cellpose_the_stack_and_the_scale_the_run_resolved(tmp_path, monkeypatch):
    """The plate's own record (0.5 um step, 0.65 um pixel) and a stride of 2 reach ``eval`` as ``(1.0 / 0.65)`` through the whole path."""
    plate, model, code = _run(monkeypatch, tmp_path, "--z_step_every", "2")
    assert code == 0
    (call,) = model.calls
    assert call["do_3D"] is True and call["z_axis"] == 0 and "stitch_threshold" not in call
    assert call["anisotropy"] == pytest.approx(1.0 / 0.65)
    assert call["stack"].shape == (3, SIZE, SIZE), "pages 0, 2 and 4 of the five"
    out = plate / "out" / "measurements_C01.csv.gz"
    assert out.exists()
    import pandas as pd
    assert len(pd.read_csv(out)) == 2, "one row per 3-D object"


def test_main_with_no_z_step_runs_the_stitched_planes_and_says_so(tmp_path, monkeypatch):
    plate, model, code = _run(monkeypatch, tmp_path, step=None)
    assert code == 0
    (call,) = model.calls
    assert call["do_3D"] is False and call["stitch_threshold"] == 0.5 and "anisotropy" not in call
    import json
    z = json.loads((plate / "out" / "pipeline_info.json").read_text())["z"]
    assert z["volume_method"] == "linked"
    assert z["fallbacks"] == [{"option": "volume_method", "asked": "3d", "used": "linked", "reason": "no Z step"}]


# ── the real model, where Cellpose is installed ──────────────────────────────────────────────────────────────────────


def test_real_cellpose_segments_two_touching_spheres_as_two():
    pytest.importorskip("torch")
    pytest.importorskip("cellpose")
    side, planes, anisotropy = 48, 21, 2.0
    zz, yy, xx = np.mgrid[:planes, :side, :side].astype(np.float32)
    stack = np.full((planes, side, side), 100.0, np.float32)
    for cx in (17.0, 31.0):
        stack[((zz - 10) * anisotropy) ** 2 + (yy - 24) ** 2 + (xx - cx) ** 2 <= 8.0 ** 2] += 800.0
    labels = cp.segment_volume(stack, anisotropy=anisotropy, native_3d=True, diameter=16.0)
    assert labels.shape == stack.shape and labels.dtype == np.int32
    assert len(np.unique(labels[labels > 0])) == 2


# ── the preflight sentence ───────────────────────────────────────────────────────────────────────────────────────────


class _PlateProbe:
    """M2's stack as the input scan reports it: 11 planes of 2048 x 2048, 16-bit, one channel."""
    planes = 11
    member_bytes = GROUP
    plane_pixels = 2048 * 2048


def _cost(method, **more):
    from analyze.z_cost import volume_cost_report

    opts = {"segmentation_method": "cellpose", "z_volume_method": method, "channels": 1, **more}
    return volume_cost_report(_PlateProbe, opts, available=400 * GB, cpu_workers=8)[1]


def test_the_preflight_states_m2s_time_and_memory_for_native_3d():
    """49.9 and 133.9 s per megapixel-plane over 46.14 megapixel-planes: 38 minutes to 1.7 hours; 92.3 MB x 240 of host; 4.5 GB of GPU."""
    lines = _cost("3d")
    assert lines[0] == "Whole volume holds 11 planes per image in memory."
    assert lines[1] == ("Cellpose in 3-D takes about 38 minutes to 1.7 hours for each field on an NVIDIA L4, and holds about "
                        "22.1 GB of memory and 4.5 GB of GPU memory at a time.")


def test_the_preflight_states_the_stitched_planes_own_figures():
    """1.46 and 2.55 s per megapixel-plane: 67 seconds to 2 minutes; 92.3 MB x 20 of host; 2.0 GB of GPU."""
    assert _cost("linked")[1] == ("Cellpose on each plane, stitched, takes about 67 seconds to 2 minutes for each field on an "
                                  "NVIDIA L4, and holds about 1.8 GB of memory and 2.0 GB of GPU memory at a time.")


def test_another_engine_gets_no_cellpose_sentence():
    from analyze.z_cost import volume_cost_report

    opts = {"segmentation_method": "classical_threshold", "z_volume_method": "linked", "channels": 1}
    assert not any("Cellpose" in line for line in volume_cost_report(_PlateProbe, opts, available=400 * GB, cpu_workers=8)[1])


def test_the_input_scan_reports_the_pixels_of_a_plane(tmp_path):
    from services.input_resolution_service import probe_z_stacks

    plate = _plate(tmp_path)
    probe = probe_z_stacks(plate)
    assert (probe.planes, probe.plane_pixels, probe.member_bytes) == (5, SIZE * SIZE, SIZE * SIZE * 2 * 5)
