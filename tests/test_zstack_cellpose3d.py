"""Whole volume with a Cellpose method: the call Cellpose is given, the plan that picks it, the worker cap.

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
    """The alternative: Cellpose's own stitching, which needs no scale. A stack with neither flag would come back 2-D."""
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
    """A stack handed to Cellpose with no 3-D flag returns one 2-D label image; a volume must never be one."""
    monkeypatch.setattr(cp, "_cellpose_model", lambda model_type=cp.DEFAULT_MODEL: FakeCellpose(np.ones((24, 24), np.int32)))
    with pytest.raises(RuntimeError, match=r"labels of shape \(24, 24\) for a stack of shape \(6, 24, 24\)"):
        cp.segment_volume(_volume(), anisotropy=None, native_3d=False)


def test_native_3d_without_an_anisotropy_is_refused_before_cellpose_is_called(fake):
    with pytest.raises(ValueError, match="needs the Z spacing and the pixel size"):
        cp.segment_volume(_volume(), anisotropy=None, native_3d=True)
    assert fake.calls == []


def test_a_volume_is_not_a_deliberate_batch_so_cellpose_warnings_are_heard(fake):
    """The muting scopes the muting of "3D stack used" to a batch of 2-D crops; a volume is not one (checked at the call, on its thread)."""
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
    """Cellpose with no step used to be refused because it had no per-plane path; it now has one (stitched planes need no scale)."""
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
#: 11 planes of 2048 x 2048, 16-bit, one channel: the ``m2`` measurement's stack as the run sizes a group.
GROUP = 11 * 2048 * 2048 * 2
#: Cellpose's resampled volume for the ``m2`` stack at anisotropy 3: 33 x 2048 x 2048 voxels at 135 bytes (``m2``'s 18.7 GB).
EXTRA = 18_685_624_320


def test_the_extra_bytes_are_m2s_measurement_and_follow_the_resampled_volume():
    from pipeline.zstack_volume import cellpose_extra_bytes

    assert cellpose_extra_bytes("cellpose_3d", 11, 2048, 2048, 3.0) == EXTRA
    assert EXTRA == pytest.approx(18.7e9, rel=0.001)
    assert cellpose_extra_bytes("cellpose_3d", 11, 2048, 2048, 6.0) == 2 * EXTRA, "twice the anisotropy, twice the planes Cellpose holds"
    assert cellpose_extra_bytes("cellpose_3d", 11, 2048, 2048, 3.0, 15.0) == 8 * EXTRA, "a diameter of 15 resizes every axis by 2"
    assert cellpose_extra_bytes("cellpose_stitched", 11, 2048, 2048, 3.0) == 0
    assert cellpose_extra_bytes("cellpose_3d", 11, 2048, 2048, None) == 0


def test_the_host_cap_is_the_linked_copies_plus_the_resampled_volume():
    """400 GB x 0.6 over (92.3 MB x 20 + 18.7 GB) is 11 workers; without the resampled term it would be 130."""
    assert volume_worker_cap(GROUP, available=400 * GB, peak_key="cellpose_3d", gpu_free=[], extra_bytes=EXTRA) == 11
    assert volume_worker_cap(GROUP, available=400 * GB, peak_key="cellpose_3d", gpu_free=[]) == 130
    assert volume_worker_cap(GROUP, available=400 * GB, peak_key="cellpose_stitched", gpu_free=[]) == 130


@pytest.mark.parametrize("host_gb, gpu_free_gb, expected", [
    (400, [10], 2),         # the GPU holds 10 // 4.5 = 2, the host 11
    (400, [10, 5], 2),      # workers go round-robin over the GPUs, so the 5 GB one decides: 2 x (5 // 4.5 = 1)
    (400, [20, 10], 4),     # 2 x min(4, 2)
    (100, [100], 2),        # the host holds 100 * 0.6 / 20.5 = 2; the GPU 22
    (10, [100], 1),         # a host that holds none still runs one well
    (400, [1], 1),          # a GPU with less than one worker's room still runs one
])
def test_gpu_and_host_caps_take_the_smaller(host_gb, gpu_free_gb, expected):
    got = volume_worker_cap(GROUP, available=host_gb * GB, peak_key="cellpose_3d", gpu_free=[g * GB for g in gpu_free_gb],
                            extra_bytes=EXTRA)
    assert got == expected


def test_a_host_with_no_gpu_is_capped_by_the_host_alone():
    assert volume_worker_cap(GROUP, available=400 * GB, peak_key="cellpose_3d", gpu_free=[], extra_bytes=EXTRA) == 11


def test_a_key_with_no_gpu_peak_ignores_the_gpus():
    assert "linked" not in VOLUME_GPU_PEAK_BYTES
    assert volume_worker_cap(1000, available=1_000_000, peak_key="linked", gpu_free=[1]) == 30    # 600,000 / (1000 x 20)


def test_unreadable_host_memory_still_lets_a_gpu_cap_the_run(monkeypatch):
    monkeypatch.setattr("pipeline.nanowell_parallel.memory_available", lambda: None)
    assert volume_worker_cap(GROUP, peak_key="cellpose_3d", gpu_free=[10 * GB]) == 2
    assert volume_worker_cap(GROUP, peak_key="classical_3d_spacing") is None


def test_the_gpu_cap_applies_when_the_group_size_could_not_be_read():
    from pipeline.zstack_volume import fit_workers

    assert fit_workers(8, None, 400 * GB, "cellpose_3d", [10 * GB]) == (2, "Wells in parallel reduced from 8 to 2 to fit GPU memory.")
    assert fit_workers(8, None, 400 * GB, "linked")[1].startswith("The size of a field group could not be read")


def test_the_sentence_names_the_memory_that_bound_the_wells():
    from pipeline.zstack_volume import fit_workers

    assert fit_workers(8, GROUP, 100 * GB, "cellpose_3d", [100 * GB], EXTRA) == (2, "Wells in parallel reduced from 8 to 2 to fit memory.")
    assert fit_workers(8, GROUP, 400 * GB, "cellpose_3d", [10 * GB], EXTRA) == (2, "Wells in parallel reduced from 8 to 2 to fit GPU memory.")


def test_the_gpu_figures_are_in_the_peak_tables_m2_set():
    assert VOLUME_PEAK_FACTOR["cellpose_3d"] == 20.0 and VOLUME_GPU_PEAK_BYTES["cellpose_3d"] == 4_500_000_000
    assert set(VOLUME_GPU_PEAK_BYTES) <= set(VOLUME_PEAK_FACTOR)


def test_the_run_reads_the_gpus_and_says_when_none_could_be_read(monkeypatch, caplog):
    """The run's own call (``fit_volume_workers``): GPU memory and the resampled volume reach the cap, and the missing reading is logged."""
    import logging

    from pipeline.zstack import ZSpec

    log = logging.getLogger("test_cellpose3d")
    zips = [("A01", Path("A01.zip"))]
    monkeypatch.setattr(zstack_volume, "group_bytes", lambda *a, **k: GROUP)
    monkeypatch.setattr(zstack_volume, "group_shape", lambda *a, **k: (2048, 2048, np.dtype("uint16"), 11))
    plan = VolumePlan("3d", None, VolumeScale(1.5, 0.5, 0.5))          # anisotropy 3
    monkeypatch.setattr("pipeline.parallelism.visible_gpu_free_bytes", lambda: [10 * GB])
    shared: dict = {"z_spec": ZSpec()}
    with caplog.at_level(logging.INFO, logger="test_cellpose3d"):
        assert fit_volume_workers(plan, shared, zips, 8, 1, log, segmentation_method="cellpose", available=400 * GB) == 2
        assert "Wells in parallel reduced from 8 to 2 to fit GPU memory." in [r.getMessage() for r in caplog.records]
        monkeypatch.setattr("pipeline.parallelism.visible_gpu_free_bytes", lambda: [])
        assert fit_volume_workers(plan, shared, zips, 12, 1, log, segmentation_method="cellpose", available=400 * GB) == 11   # the host's
        shared["cellpose_diameter"] = 15.0     # a diameter of 15 resizes each axis by 2: eight times the voxels, one well
        assert fit_volume_workers(plan, shared, zips, 12, 1, log, segmentation_method="cellpose", available=400 * GB) == 1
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
    """The ``m2`` measurement's stack as the input scan reports it: 11 planes of 2048 x 2048, 16-bit, one channel."""
    planes = 11
    member_bytes = GROUP
    plane_shape = (2048, 2048)
    gpu_free = (10 * GB,)


def _cost(method, **more):
    from analyze.z_cost import volume_cost_report

    opts = {"segmentation_method": "cellpose", "z_volume_method": method, "channels": 1, "z_step_um": 1.5, "pixel_size_um": 0.5, **more}
    return volume_cost_report(_PlateProbe, opts, available=400 * GB, cpu_workers=8)[1]


def test_the_preflight_states_m2s_time_and_memory_for_native_3d():
    """44,260 network tiles (33 resampled planes of 2048 x 2048) at 0.049 to 0.052 s: 36 to 38 minutes; 92.3 MB x 20 + 18.7 GB of host."""
    lines = _cost("3d")
    assert lines[0] == "Whole volume holds 11 planes per image in memory."
    assert lines[1] == ("Cellpose in 3-D takes about 36 to 38 minutes for each field on an NVIDIA L4, and holds about "
                        "20.5 GB of memory and 4.5 GB of GPU memory at a time.")
    assert lines[2] == "Wells in parallel reduced from 8 to 2 to fit GPU memory."     # one 10 GB GPU holds 10 // 4.5 = 2 workers


def test_the_preflight_cost_follows_the_z_step_not_the_planes_alone():
    """Native 3-D resamples Z to the pixel size, so a Z step twice as large doubles the planes Cellpose holds (66, not 33):
    the resampled host memory doubles (39.2 GB) and the tiles, which are mostly the two side views, grow by an eighth."""
    assert _cost("3d", z_step_um=3.0)[1] == ("Cellpose in 3-D takes about 39 to 41 minutes for each field on an NVIDIA L4, and holds about "
                                              "39.2 GB of memory and 4.5 GB of GPU memory at a time.")


def test_the_preflight_states_the_stitched_planes_own_figures():
    """1.46 and 2.55 s per megapixel-plane: 67 seconds to 2 minutes; 92.3 MB x 20 of host; 2.0 GB of GPU."""
    assert _cost("linked")[1] == ("Cellpose on each plane, stitched, takes about 67 seconds to 2 minutes for each field on an "
                                  "NVIDIA L4, and holds about 1.8 GB of memory and 2.0 GB of GPU memory at a time.")


def test_another_engine_gets_no_cellpose_sentence():
    from analyze.z_cost import volume_cost_report

    opts = {"segmentation_method": "classical_threshold", "z_volume_method": "linked", "channels": 1}
    assert not any("Cellpose" in line for line in volume_cost_report(_PlateProbe, opts, available=400 * GB, cpu_workers=8)[1])


def test_the_input_scan_reports_the_shape_of_a_plane_and_the_gpus_free_memory(tmp_path, monkeypatch):
    from services.input_resolution_service import probe_z_stacks

    monkeypatch.setattr("pipeline.parallelism.visible_gpu_free_bytes", lambda: [7 * GB, 3 * GB])
    plate = _plate(tmp_path)
    probe = probe_z_stacks(plate, read_gpus=True)
    assert (probe.planes, probe.plane_shape, probe.member_bytes) == (5, (SIZE, SIZE), SIZE * SIZE * 2 * 5)
    assert probe.gpu_free == (7 * GB, 3 * GB)


# ── the cost model against the recorded measurements ───────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("planes, rows, cols, anisotropy, measured_s", [
    (11, 2048, 2048, 3.0, 2304.0),       # ``m2``, the rendered plate
    (5, 443, 512, 4.95, 151.8),          # ``m2``, CHO
    (5, 160, 160, 3.0, 17.3),            # ``m8``, per crop
    (11, 160, 160, 3.0, 18.2),           # ``m8``, per crop
])
def test_the_native_3d_time_model_reproduces_every_recorded_run(planes, rows, cols, anisotropy, measured_s):
    from pipeline.zstack_volume import NATIVE_3D_SECONDS_PER_TILE, cellpose_3d_tiles

    tiles = cellpose_3d_tiles(planes, rows, cols, anisotropy)
    low, high = NATIVE_3D_SECONDS_PER_TILE
    assert low * tiles * 0.95 <= measured_s <= high * tiles * 1.05
    assert 0.0505 * tiles == pytest.approx(measured_s, rel=0.05)


def test_the_tile_counts_are_the_three_planes_cellpose_runs():
    from pipeline.zstack_volume import cellpose_3d_tiles

    assert [cellpose_3d_tiles(*a) for a in ((11, 2048, 2048, 3.0), (5, 443, 512, 4.95), (5, 160, 160, 3.0), (11, 160, 160, 3.0))] == [
        44260, 3081, 335, 353]


def test_the_stitched_time_stays_linear_in_planes():
    from analyze.z_cost import cellpose_cost_sentence

    assert cellpose_cost_sentence(False, 11, (2048, 2048), 3.0, None, None).split(" for each field")[0].endswith("takes about 67 seconds to 2 minutes")
    assert cellpose_cost_sentence(False, 22, (2048, 2048), 3.0, None, None).split(" for each field")[0].endswith("takes about 2 to 4 minutes")


def test_the_measurement_constants_live_in_the_volume_module_and_the_card_does_not_import_cellpose():
    import subprocess
    import sys

    from pipeline import zstack_volume as zv

    for name in ("NATIVE_3D_SECONDS_PER_TILE", "STITCHED_SECONDS_PER_MEGAPIXEL_PLANE", "MEASURED_ON_GPU", "STITCH_THRESHOLD"):
        assert hasattr(zv, name) and not hasattr(cp, name), name
    code = "import sys, analyze.z_cost; sys.exit(1 if 'pipeline.cellpose' in sys.modules else 0)"
    assert subprocess.run([sys.executable, "-c", code], cwd=Path(__file__).resolve().parent.parent).returncode == 0


# ── the arguments both paths share (the nanowell run calls ``cellpose.segment_volume`` with these) ──────────────────────────────

def test_lowhigh_prescales_the_stack_and_turns_normalisation_off_as_the_2d_path_does(fake):
    vol = np.zeros((3, 20, 20), np.uint16)
    vol[:, 5:10, 5:10] = 3000
    cp.segment_volume(vol, anisotropy=2.0, lowhigh=(0, 6000))
    (call,) = fake.calls
    assert call["normalize"] is False and call["do_3D"] is True and call["anisotropy"] == 2.0
    assert call["stack"].dtype == np.float32 and float(call["stack"].max()) == 0.5 and float(call["stack"].min()) == 0.0


def test_lowhigh_with_a_nucleus_stack_is_refused_as_in_2d(fake):
    vol = np.zeros((3, 20, 20), np.uint16)
    with pytest.raises(ValueError, match="fixed intensity range"):
        cp.segment_volume(vol, anisotropy=2.0, lowhigh=(0, 6000), nucleus_stack=vol)
    assert fake.calls == []


def test_max_size_fraction_is_passed_only_to_cellpose_4(fake, monkeypatch):
    vol = np.zeros((3, 20, 20), np.uint16)
    cp.segment_volume(vol, anisotropy=2.0, max_size_fraction=0.5)
    assert fake.calls[-1]["max_size_fraction"] == 0.5
    monkeypatch.setattr(cp, "cellpose_major", lambda version=None: 3)
    cp.segment_volume(vol, anisotropy=2.0, max_size_fraction=0.5)
    assert "max_size_fraction" not in fake.calls[-1] and fake.calls[-1]["channels"] == [0, 0]


def test_the_2d_and_the_volume_paths_build_their_call_from_one_helper(fake, monkeypatch):
    seen = []
    real = cp._eval_input
    monkeypatch.setattr(cp, "_eval_input", lambda *a, **k: seen.append(k) or real(*a, **k))
    cp._segment_cellpose(np.zeros((8, 8), np.uint16), lowhigh=(0, 10))
    cp.segment_volume(np.zeros((2, 8, 8), np.uint16), anisotropy=1.0, lowhigh=(0, 10))
    assert [bool(k.get("volume")) for k in seen] == [False, True]


def test_a_volume_of_one_plane_comes_back_as_one_plane(fake):
    fake.labels = np.ones((8, 8), np.int32)                 # what Cellpose returns for a one-plane stack: no Z axis
    out = cp.segment_volume(np.zeros((1, 8, 8), np.uint16), anisotropy=1.0, native_3d=False)
    assert out.shape == (1, 8, 8) and out.dtype == np.int32


def test_detecting_a_layout_on_the_interface_thread_never_asks_the_driver_for_the_gpus(tmp_path, monkeypatch):
    """``detect_layout`` (the run's start and the pre-flight call it on the GUI thread) probes the stacks without ``nvidia-smi``;
    only the input scan's worker (``read_gpus=True``) reads the GPUs, and only for a plate that holds stacks."""
    from pipeline import parallelism
    from services.input_resolution_service import probe_z_stacks
    from services.run_detect import detect_layout

    asked: list = []
    monkeypatch.setattr(parallelism, "run_bounded", lambda argv, *a, **k: asked.append(list(argv)) or (_ for _ in ()).throw(OSError("no gpu")))
    plate = _plate(tmp_path)
    detect_layout(plate)
    assert asked == []
    assert probe_z_stacks(plate).gpu_free == () and asked == []
    probe_z_stacks(plate, read_gpus=True)
    assert asked, "the scan worker is the one place that reads the GPUs"
