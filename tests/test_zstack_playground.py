"""The Playground and the frame preview reduce a stack as a run would.

No app is built: the controller functions are driven through a minimal ``ctx`` (playground state, a dataset state and a
window stub whose status writes are captured), and the dataset frame is read through the real decode door
(``review.data.frame_load``) from a real zip member.

Loose stack: plane *k* is filled with ``[1, 5, 3][k]``, so the max projection (5) differs from page 0 (1) and from the
mean (3). Dataset stack: five planes whose disc holds ``10 * (k + 1)``; plane 1 carries a checker texture so that the
sharpest plane *of this channel* is not plane 3 (asserted), while the run recorded plane 3 on the nuclear channel: the
run's recorded plane (40), page 0 (10) and the max (50) are three different numbers.
"""
from __future__ import annotations

import io
import json
import types
import zipfile

import numpy as np
import pytest
import tifffile

from pipeline.io import load_2d_gray
from pipeline.zstack import best_focus_index
from review.core.dataset_state import DatasetState
from review.core.widget_registry import WidgetRegistry
from review.data import frame_load
from review.data import image_discovery as D
from review.domain.viewer_state import read_pipeline_info
from review.domain.z_view import ZRead
from review.features.image_browser.playground import controller as C
from review.features.image_browser.playground.state import PlaygroundState
from services import frame_preview
from review.core.app_runtime import AppRuntime  # noqa: E402
from review.core.image_view_state import ImageViewState  # noqa: E402

H, W = 64, 64
DISC = (slice(20, 40), slice(20, 40))


@pytest.fixture
def ctx(monkeypatch, tmp_path):
    c = types.SimpleNamespace(
        window=types.SimpleNamespace(),
        state=types.SimpleNamespace(playground=PlaygroundState(),
                                    dataset=DatasetState(), image_view=ImageViewState()),
        runtime=AppRuntime(store={}),
        widgets=WidgetRegistry(),
    )
    c.state.dataset.data_dir = tmp_path
    c.statuses = []
    monkeypatch.setattr(C, "_set_status", lambda win, text: c.statuses.append(text))
    monkeypatch.setattr(C, "_set_count", lambda win, text: None)
    monkeypatch.setattr(C, "render_playground_display", lambda win: None)
    monkeypatch.setattr(C, "build_playground_rgb",
                        lambda arr, mask, **kw: np.zeros((*np.shape(arr), 3), dtype=np.uint8))
    monkeypatch.setattr(C, "_load_mask_array", lambda *_a, **_k: None)
    D.invalidate_decode_cache()
    yield c
    D.invalidate_decode_cache()


def _loose_stack(tmp_path, values=(1, 5, 3)):
    path = tmp_path / "stack.tif"
    stack = np.stack([np.full((32, 32), v, np.uint16) for v in values])
    tifffile.imwrite(path, stack, photometric="minisblack", metadata={"axes": "ZYX"})
    return path


# ── loose files ──────────────────────────────────────────────────────────────

def test_a_loose_stack_is_read_as_its_max_projection(ctx, tmp_path):
    path = _loose_stack(tmp_path)
    frame = C._load_loose_frame(ctx, str(path))
    assert frame.shape == (32, 32)
    assert np.all(frame == 5.0)                 # page 0 would read 1, the mean 3


def test_a_loose_single_page_file_reads_as_before(ctx, tmp_path):
    path = tmp_path / "one.tif"
    tifffile.imwrite(path, (np.random.default_rng(3).random((32, 32)) * 1000).astype(np.uint16))
    frame = C._load_loose_frame(ctx, str(path))
    expected = load_2d_gray(path)
    assert frame.dtype == expected.dtype
    assert frame.tobytes() == expected.tobytes()
    assert C._loose_frame_note(ctx, str(path)) == ""


def test_the_status_names_the_projection(ctx, tmp_path):
    path = _loose_stack(tmp_path)
    C.playground_open_loose_image(ctx, str(path))
    assert ctx.state.playground.raw_arr is not None
    assert "stack.tif: max projection of 3 planes" in ctx.statuses[-1]


def test_a_single_page_status_does_not_claim_a_projection(ctx, tmp_path):
    path = tmp_path / "one.tif"
    tifffile.imwrite(path, np.full((32, 32), 7, np.uint16))
    C.playground_open_loose_image(ctx, str(path))
    assert "one.tif" in ctx.statuses[-1]
    assert "projection" not in ctx.statuses[-1]


def test_the_loose_cache_key_names_the_view(ctx, tmp_path):
    path = _loose_stack(tmp_path)
    C._load_loose_frame(ctx, str(path))
    assert ("loose", str(path), ZRead("max")) in ctx.state.playground.image_cache
    assert ("loose", str(path)) not in ctx.state.playground.image_cache
    ctx.state.playground.loose_image_path = str(path)
    _raw, _label, key = C._resolve_frame(ctx)
    assert key == ("loose", str(path), ZRead("max"))


# ── dataset frames ───────────────────────────────────────────────────────────

def _dataset_member(tmp_path):
    stack = np.zeros((5, H, W), np.uint16)
    for k in range(5):
        stack[k][DISC] = 10 * (k + 1)
    stack[1][DISC] += (np.indices((20, 20)).sum(axis=0) % 2 * 40).astype(np.uint16)   # the sharp plane of this channel
    buf = io.BytesIO()
    tifffile.imwrite(buf, stack, photometric="minisblack", metadata={"axes": "ZYX"})
    zp = tmp_path / "A01.zip"
    with zipfile.ZipFile(zp, "w", zipfile.ZIP_STORED) as zf:
        zf.writestr("A01_GFP_F001_0.tif", buf.getvalue())
    return D.ImgRef(zip_path=zp, zip_member="A01_GFP_F001_0.tif"), stack


def _load_info(ctx, tmp_path, z, plane_index=None):
    """The dataset's pipeline_info as Review reads it: written as the run writes it, loaded by the real loader."""
    info = {"fluor_tokens": ["GFP"], "z": z}
    if plane_index is not None:
        info["field_quality"] = {"wells": {"A01": {"fields": [
            {"fov": "F001", "timepoint": "0", "best_focus_plane_index": plane_index}]}}}
    out = tmp_path / "out"
    out.mkdir(exist_ok=True)
    (out / "pipeline_info.json").write_text(json.dumps(info))
    ctx.state.dataset.pipeline_info = read_pipeline_info(out, check_parent=False)[3]


def _select(ctx):
    st = ctx.state.playground
    st.well, st.channel, st.timepoint, st.fov = "A01", "GFP", "0", "F001"


def test_a_dataset_frame_is_the_run_s_measured_frame(ctx, tmp_path, monkeypatch):
    ref, stack = _dataset_member(tmp_path)
    monkeypatch.setattr(frame_load, "load_well_channel", lambda *_a, **_k: {("F001", "0"): ref})
    # This channel is sharpest on another plane; the run chose plane 3 on the segmentation channel and recorded it.
    assert best_focus_index(stack, [0, 1, 2, 3, 4]) != 3     # re-choosing on this channel would read another plane
    _load_info(ctx, tmp_path, {"handling": "best_focus", "planes_total": 5}, 3)
    _select(ctx)
    raw, label, key = C._resolve_frame(ctx)
    assert label == "A01 GFP t0 fovF001"
    assert key == ("A01", "GFP", "0", "F001", ZRead("plane", 3, acquisition=True))
    assert float(raw[25, 25] - raw[0, 0]) == 40.0, "the disc holds plane 3's value (40), not page 0's (10) or the max's (50)"
    assert np.array_equal(raw, stack[3].astype(np.float32))        # plane 3: not page 0, plane 1 or the max


def test_a_best_focus_field_without_a_record_says_so_rather_than_showing_page_zero(ctx, tmp_path, monkeypatch):
    ref, _stack = _dataset_member(tmp_path)
    monkeypatch.setattr(frame_load, "load_well_channel", lambda *_a, **_k: {("F001", "0"): ref})
    _load_info(ctx, tmp_path, {"handling": "best_focus", "planes_total": 5})
    _select(ctx)
    raw, label, key = C._resolve_frame(ctx)
    assert raw is None and key is None
    assert label == frame_load.NO_FOCUS_RECORD


def test_a_recorded_plane_the_archive_lacks_is_named_not_a_missing_image(ctx, tmp_path, monkeypatch):
    ref, _stack = _dataset_member(tmp_path)        # five planes; the record names plane 7
    monkeypatch.setattr(frame_load, "load_well_channel", lambda *_a, **_k: {("F001", "0"): ref})
    _load_info(ctx, tmp_path, {"handling": "best_focus", "planes_total": 5}, 7)
    _select(ctx)
    raw, label, key = C._resolve_frame(ctx)
    assert raw is None and key is None
    assert label == "The frame the run measured could not be read from its archive."


def test_a_whole_volume_run_is_named_not_raised(ctx, tmp_path, monkeypatch):
    ref, _stack = _dataset_member(tmp_path)
    monkeypatch.setattr(frame_load, "load_well_channel", lambda *_a, **_k: {("F001", "0"): ref})
    _load_info(ctx, tmp_path, {"handling": "volume", "planes_total": 5})
    _select(ctx)
    raw, label, key = C._resolve_frame(ctx)
    assert raw is None and key is None
    assert label.startswith("The frame the run measured cannot be shown")


# ── the preview ──────────────────────────────────────────────────────────────

@pytest.mark.parametrize("shape", [(3, 64, 64), (1, 3, 64, 64)])
def test_the_preview_refuses_a_stack(shape):
    # StarDist is absent in the test environment, where its missing-deps error would come first without the guard.
    expected = f"The preview segments one 2-D frame; this one has shape {shape}."
    for call in (lambda: frame_preview.segment_frame(np.zeros(shape)),
                 lambda: frame_preview.sweep_frame(np.zeros(shape), [0.5])):
        with pytest.raises(Exception) as e:
            call()
        assert e.type is ValueError and str(e.value) == expected
