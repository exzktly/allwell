"""R23: the frames a flat-field or a background is estimated from are read as the run reads them, not at page 0.

The oracle is ``pipeline.io.load_2d_reduced`` itself, which the run's blank loader and BaSiC sampler call: the array Review
decodes (``frame_load.reference_array``, through the real decode door from a real zip member) must equal the oracle's byte
for byte, for every handling, for a blank and for a plate frame, for a phase channel and for a fluorescence one.

The stack has five planes, plane *k* holding ``BASE[k] + SLOPE[k] * x`` (a ramp of its own, so that a flat-field estimated
from one plane differs from one estimated from another) and a coarse checker texture on plane 3 only, so that the sharpest plane
is plane 3, the middle plane is 2, the maximum is plane 4's ramp and page 0 is none of them. ``test_the_fixture_tells_the_
reductions_apart`` holds that.
"""
from __future__ import annotations

import io
import json
import types
import zipfile

import numpy as np
import pytest
import tifffile

from pipeline.background import estimate_background_field
from pipeline.field_quality_record import FIELD_QUALITY_BLOCK
from pipeline.flatfield import estimate_basic_flatfield
from pipeline.io import load_2d_reduced
from pipeline.zstack import ZSpec
from review.data import frame_load
from review.data import image_discovery as D
from review.domain.z_view import ZRead, reference_read

H, W = 24, 32
BASE = (100, 200, 700, 400, 900)
SLOPE = (1, 3, 5, 9, 2)
SHARP = 3
X = np.arange(W, dtype=np.float64)[None, :] * np.ones((H, 1))

#: ``(label, z block)``: every handling, a range, and a range holding an even number of planes (the upper middle, Q46).
BLOCKS = [
    ("max", {"handling": "max", "planes_total": 5}),
    ("mean", {"handling": "mean", "planes_total": 5}),
    ("best_focus", {"handling": "best_focus", "planes_total": 5}),
    ("plane", {"handling": "plane", "plane_index": 1, "planes_total": 5}),
    ("max_range", {"handling": "max", "range_index": [1, 3], "planes_total": 5}),
    ("best_focus_odd_range", {"handling": "best_focus", "range_index": [1, 3], "planes_total": 5}),
    ("best_focus_even_range", {"handling": "best_focus", "range_index": [1, 4], "planes_total": 5}),
]


def _stack() -> np.ndarray:
    planes = []
    for k in range(5):
        plane = BASE[k] + SLOPE[k] * X
        if k == SHARP:
            plane = plane + ((np.indices((H, W)) // 6).sum(axis=0) % 2) * 400
        planes.append(plane.astype(np.uint16))
    return np.stack(planes)


def _bytes() -> bytes:
    buf = io.BytesIO()
    tifffile.imwrite(buf, _stack(), photometric="minisblack", metadata={"axes": "ZYX"})
    return buf.getvalue()


@pytest.fixture
def member(tmp_path):
    D.invalidate_decode_cache()
    zp = tmp_path / "H12.zip"
    with zipfile.ZipFile(zp, "w", zipfile.ZIP_STORED) as zf:
        zf.writestr("H12_GFP_F001_0.tif", _bytes())
    yield D.ImgRef(zip_path=zp, zip_member="H12_GFP_F001_0.tif")
    D.invalidate_decode_cache()


def _oracle(block, *, blank: bool, phase: bool):
    data = io.BytesIO(_bytes())
    data.name = "H12_GFP_F001_0.tif"
    return load_2d_reduced(data, ZSpec.from_block(block), phase=phase, blank=blank)


def _ctx(block, *, phase: bool, plane_index=None, channel="GFP"):
    """A ctx as a loaded dataset gives one: the run's pipeline_info (z block, phase token, the field's record) read as a dict."""
    info = {"fluor_tokens": [channel], "z": block}
    if phase:
        info["phase_token"] = channel
    if plane_index is not None:
        key = "phase_plane_index" if phase else "best_focus_plane_index"
        info[FIELD_QUALITY_BLOCK] = {"wells": {"A01": {"fields": [{"fov": "F001", "timepoint": "0", key: plane_index}]}}}
    info = json.loads(json.dumps(info))
    dataset = types.SimpleNamespace(pipeline_info=info, data_dir=None)
    return types.SimpleNamespace(state=types.SimpleNamespace(dataset=dataset))


def _expected_and_ctx(block, *, blank: bool, phase: bool):
    oracle = _oracle(block, blank=blank, phase=phase)
    return oracle.image, _ctx(block, phase=phase, plane_index=oracle.plane_index)


def test_the_fixture_tells_the_reductions_apart():
    page0 = _stack()[0].astype(np.float32)
    seen = []
    for _label, block in BLOCKS:
        for blank in (False, True):
            for phase in (False, True):
                image = _oracle(block, blank=blank, phase=phase).image
                assert not np.array_equal(image, page0), "a reduction equal to page 0 cannot tell the read from the old one"
                seen.append(image)
    # The sharpest plane (3), the middle plane (2), the maximum and the mean are four different pictures.
    sharp = _oracle(BLOCKS[2][1], blank=False, phase=False).image
    middle = _oracle(BLOCKS[2][1], blank=True, phase=False).image
    assert not np.array_equal(sharp, middle)
    assert np.array_equal(sharp, _stack()[3].astype(np.float32)) and np.array_equal(middle, _stack()[2].astype(np.float32))


@pytest.mark.parametrize("phase", [False, True], ids=["fluor", "phase"])
@pytest.mark.parametrize("blank", [True, False], ids=["blank", "own"])
@pytest.mark.parametrize("label,block", BLOCKS, ids=[b[0] for b in BLOCKS])
def test_a_reference_frame_is_the_array_the_run_measures(member, label, block, blank, phase):
    expected, ctx = _expected_and_ctx(block, blank=blank, phase=phase)
    got = frame_load.reference_array(ctx, member, well="A01", chan_lower="gfp", fov="F001", tp="0", blank=blank)
    assert got is not None
    assert np.array_equal(np.asarray(got, dtype=np.float32), expected), (label, blank, phase)


def test_a_frame_without_a_handling_is_page_zero_as_before(member):
    ctx = _ctx({"handling": None}, phase=False)
    got = frame_load.reference_array(ctx, member, well="A01", chan_lower="gfp", fov="F001", tp="0", blank=True)
    assert np.array_equal(np.asarray(got, dtype=np.float32), _stack()[0].astype(np.float32))


def test_a_best_focus_plate_frame_with_no_recorded_plane_is_left_out_not_read_at_page_zero(member):
    ctx = _ctx({"handling": "best_focus", "planes_total": 5}, phase=False)
    assert frame_load.reference_array(ctx, member, well="A01", chan_lower="gfp", fov="F001", tp="0", blank=False) is None


def test_the_helper_names_the_runs_planes():
    block = {"handling": "best_focus", "range_index": [1, 4], "planes_total": 5}
    assert reference_read(block, 5, blank=True, phase=False) == ZRead("plane", 3, acquisition=True)        # four planes: upper middle
    assert reference_read({"handling": "best_focus"}, 5, blank=True, phase=False) == ZRead("plane", 2, acquisition=True)
    assert reference_read({"handling": "max"}, 5, blank=True, phase=False) == ZRead("max", planes=(0, 1, 2, 3, 4), acquisition=True)
    assert reference_read({"handling": "mean", "range_index": [1, 3]}, 5, blank=False, phase=False) == \
        ZRead("mean", planes=(1, 2, 3), acquisition=True)
    assert reference_read({"handling": "plane", "plane_index": 4}, 5, blank=True, phase=True) == ZRead("plane", 4, acquisition=True)
    # The member's own sharpest plane has no read: a phase channel under a reduction, and a plate frame under best focus.
    assert reference_read({"handling": "max"}, 5, blank=True, phase=True) is None
    assert reference_read({"handling": "best_focus"}, 5, blank=False, phase=False) is None
    assert reference_read({"handling": None}, 5, blank=True, phase=False) == ZRead("plane", 0)
    assert reference_read({"handling": "max"}, 1, blank=True, phase=False) == ZRead("plane", 0)


def test_a_cut_member_is_read_through_its_kept_planes():
    read = reference_read({"handling": "max", "planes_total": 9}, 3, blank=True, phase=False, kept=(2, 4, 6))
    assert read == ZRead("max", planes=(2, 4, 6), acquisition=True, kept=(2, 4, 6))


# ── the two sites, through their real functions ─────────────────────────────

def test_the_playground_reference_fields_use_the_runs_reads(member, monkeypatch):
    from review.features.image_browser.playground import worker

    monkeypatch.setattr(frame_load, "load_well_channel", lambda *_a, **_k: {("F001", "0"): member})
    block = {"handling": "best_focus", "planes_total": 5}

    # Empty-well background and flat-field: the blank's middle plane (2), where page 0 and the sharpest plane (3) are others.
    ctx = _ctx(block, phase=False, plane_index=SHARP)
    ff, bg = worker.build_reference_fields(ctx, "A01", "gfp", flatfield_mode="empty_well", background_method="empty_well")
    blank_frame = _oracle(block, blank=True, phase=False).image
    assert np.array_equal(bg, estimate_background_field([blank_frame]))
    assert not np.array_equal(bg, estimate_background_field([_stack()[0].astype(np.float32)]))
    assert np.array_equal(ff, frame_load_normalized(bg))

    # BaSiC: the plate's own frame, which under best focus takes its own (recorded) plane, 3 -- not the blank's middle plane.
    ff, bg = worker.build_reference_fields(ctx, "A01", "gfp", flatfield_mode="basic", background_method="none")
    own_frame = _oracle(block, blank=False, phase=False).image
    assert bg is None
    assert np.array_equal(ff, estimate_basic_flatfield([own_frame]))
    assert not np.array_equal(ff, estimate_basic_flatfield([blank_frame]))


def frame_load_normalized(bg):
    from pipeline.flatfield import normalize_flatfield
    return normalize_flatfield(bg)


def test_segmentations_blank_frames_are_the_runs_reduction(member):
    from review.features.image_browser.review_image.collect import _load_arrays_from_refs

    block = {"handling": "mean", "range_index": [1, 3], "planes_total": 5}
    ctx = _ctx(block, phase=False)
    out = _load_arrays_from_refs(ctx, {("F001", "0"): member}, limit=3, well="H12", chan_lower="gfp", blank=True)
    assert len(out) == 1
    assert np.array_equal(out[0], _oracle(block, blank=True, phase=False).image)
    assert not np.array_equal(out[0], _stack()[0].astype(np.float32))


def test_the_flat_field_preview_is_built_on_the_runs_blank(member):
    from review.features.image_browser.review_image import collect

    block = {"handling": "best_focus", "planes_total": 5}
    ctx = _ctx(block, phase=False)
    ctx.state.dataset.pipeline_info["qc_options"] = {"flatfield": "empty_well", "background_well": "H12"}
    ctx.state.review_image = types.SimpleNamespace(flatfield_field_cache={})
    ctx.state.images = types.SimpleNamespace(images_for_well=lambda w, channel: ({("F001", "0"): member}, None, None, None))
    ctx.notify = types.SimpleNamespace(set_status=lambda text: None)
    field = collect.flatfield_field_for(ctx, "GFP", np.zeros((H, W), np.float32), tp="0", well="A01")
    assert np.array_equal(field, estimate_basic_flatfield([_oracle(block, blank=True, phase=False).image]))
    assert not np.array_equal(field, estimate_basic_flatfield([_stack()[0].astype(np.float32)]))
