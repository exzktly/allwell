"""The frames a flat-field or a background is estimated from are read as the run reads them, not at page 0.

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

#: ``(label, z block)``: every handling, a range, and a range holding an even number of planes (the upper middle).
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
    dataset = types.SimpleNamespace(pipeline_info=info, data_dir=None, acquisition_record=None)
    return types.SimpleNamespace(state=types.SimpleNamespace(dataset=dataset), window=types.SimpleNamespace())


#: What the run recorded for the field, which is chosen on the *segmentation* channel: nothing, or plane 1, which is neither the
#: sharpest plane of this stack (3) nor its middle (2), so a reader that took the record reads another picture than the run did.
RECORDS = [None, 1]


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
@pytest.mark.parametrize("record", RECORDS, ids=["no_record", "record_plane_1"])
@pytest.mark.parametrize("blank", [True, False], ids=["blank", "own"])
@pytest.mark.parametrize("label,block", BLOCKS, ids=[b[0] for b in BLOCKS])
def test_a_reference_frame_is_the_array_the_run_measures(member, label, block, blank, phase, record):
    expected = _oracle(block, blank=blank, phase=phase).image
    ctx = _ctx(block, phase=phase, plane_index=record)
    got = frame_load.reference_array(ctx, member, chan_lower="gfp", blank=blank)
    assert got is not None
    assert np.array_equal(np.asarray(got, dtype=np.float32), expected), (label, blank, phase)


#: Whole-volume z blocks: every plane, and a range (the considered planes are the range's).
VOLUME_BLOCKS = [
    ("volume", {"handling": "volume", "planes_total": 5}),
    ("volume_range", {"handling": "volume", "range_index": [1, 3], "planes_total": 5}),
]


def _volume_oracle(member, block, *, blank: bool, phase: bool):
    """What a whole-volume run estimates its field from: ``pipeline.empty_well._load_image_source``, which reads a blank or a
    plate sample as ``mean`` reduces it (``load_2d_reduced`` refuses ``volume``), a phase channel at its own sharpest plane."""
    from pipeline.empty_well import _load_image_source

    return _load_image_source((member.zip_path, member.zip_member), ZSpec.from_block(block), phase=phase, blank=blank)


@pytest.mark.parametrize("phase", [False, True], ids=["fluor", "phase"])
@pytest.mark.parametrize("blank", [True, False], ids=["blank", "own"])
@pytest.mark.parametrize("label,block", VOLUME_BLOCKS, ids=[b[0] for b in VOLUME_BLOCKS])
def test_a_whole_volume_runs_reference_frame_is_the_array_the_run_estimates_from(member, label, block, blank, phase):
    expected = _volume_oracle(member, block, blank=blank, phase=phase)
    ctx = _ctx(block, phase=phase)
    got = frame_load.reference_array(ctx, member, chan_lower="gfp", blank=blank)
    assert got is not None
    assert np.array_equal(np.asarray(got, dtype=np.float32), expected), (label, blank, phase)
    # The fixture tells the mean from page 0, the middle plane and the sharpest plane, so a read of any of those fails here.
    others = [_stack()[k].astype(np.float32) for k in (0, 2, SHARP)]
    if not phase:
        assert not any(np.array_equal(expected, other) for other in others)
    else:
        assert np.array_equal(expected, _stack()[SHARP].astype(np.float32)), "a phase channel takes its own sharpest plane"


def test_the_helper_reads_a_whole_volume_run_as_mean():
    assert reference_read({"handling": "volume"}, 5, blank=True, phase=False) == ZRead("mean", planes=(0, 1, 2, 3, 4), acquisition=True)
    assert reference_read({"handling": "volume", "range_index": [1, 3]}, 5, blank=False, phase=False) == \
        ZRead("mean", planes=(1, 2, 3), acquisition=True)
    assert reference_read({"handling": "volume"}, 5, blank=True, phase=True) is None      # its own sharpest plane


def test_a_frame_without_a_handling_is_page_zero_as_before(member):
    ctx = _ctx({"handling": None}, phase=False)
    got = frame_load.reference_array(ctx, member, chan_lower="gfp", blank=True)
    assert np.array_equal(np.asarray(got, dtype=np.float32), _stack()[0].astype(np.float32))


def test_a_plate_frame_takes_its_own_sharpest_plane_not_the_recorded_one(member):
    """The ``basic`` flat-field samples the plate's frames with no ``focus_index``: each takes its own sharpest plane (3),
    where the run recorded plane 1 for the field on the segmentation channel, and page 0 is another picture again."""
    block = {"handling": "best_focus", "planes_total": 5}
    for record in RECORDS:
        ctx = _ctx(block, phase=False, plane_index=record)
        got = frame_load.reference_array(ctx, member, chan_lower="gfp", blank=False)
        assert np.array_equal(np.asarray(got, dtype=np.float32), _stack()[SHARP].astype(np.float32)), record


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
    ctx = _ctx(block, phase=False, plane_index=1)
    ff, bg = worker.build_reference_fields(ctx, "A01", "gfp", flatfield_mode="empty_well", background_method="empty_well")
    blank_frame = _oracle(block, blank=True, phase=False).image
    assert np.array_equal(bg, estimate_background_field([blank_frame]))
    assert not np.array_equal(bg, estimate_background_field([_stack()[0].astype(np.float32)]))
    assert np.array_equal(ff, frame_load_normalized(bg))

    # BaSiC: the plate's own frame, which under best focus takes its own sharpest plane, 3 (the run recorded 1) -- not the blank's middle plane.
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
    out = _load_arrays_from_refs(ctx, {("F001", "0"): member}, limit=3, chan_lower="gfp", blank=True)
    assert len(out) == 1
    assert np.array_equal(out[0], _oracle(block, blank=True, phase=False).image)
    assert not np.array_equal(out[0], _stack()[0].astype(np.float32))


def test_the_flat_field_preview_is_built_on_the_runs_blank(member):
    from review.features.image_browser.review_image import collect

    block = {"handling": "best_focus", "planes_total": 5}
    ctx = _ctx(block, phase=False)
    ctx.state.dataset.pipeline_info["qc_options"] = {"flatfield": "empty_well", "background_well": "H12"}
    ctx.state.review_image = _review_image_state()
    ctx.state.images = types.SimpleNamespace(images_for_well=lambda w, channel: ({("F001", "0"): member}, None, None, None))
    ctx.notify = types.SimpleNamespace(set_status=lambda text: None)
    field = collect.flatfield_field_for(ctx, "GFP", np.zeros((H, W), np.float32), tp="0", well="A01")
    assert np.array_equal(field, estimate_basic_flatfield([_oracle(block, blank=True, phase=False).image]))
    assert not np.array_equal(field, estimate_basic_flatfield([_stack()[0].astype(np.float32)]))


def _review_image_state():
    from review.features.image_browser.review_image.state import ReviewImageState
    return ReviewImageState()


def _collect_ctx(block, members):
    ctx = _ctx(block, phase=False)
    ctx.state.dataset.pipeline_info["qc_options"] = {"flatfield": "basic"}
    ctx.state.review_image = _review_image_state()
    ctx.state.preview = types.SimpleNamespace(fluor=members)
    ctx.statuses = []
    ctx.notify = types.SimpleNamespace(set_status=ctx.statuses.append)
    return ctx


def test_the_basic_flat_field_is_each_wells_own(member, tmp_path):
    from review.features.image_browser.review_image import collect

    block = {"handling": "max", "planes_total": 5}
    other = tmp_path / "B02.zip"
    stack = _stack()
    stack[:, :, : W // 2] //= 3            # a second well whose illumination is not the first's
    buf = io.BytesIO()
    tifffile.imwrite(buf, stack, photometric="minisblack", metadata={"axes": "ZYX"})
    with zipfile.ZipFile(other, "w") as zf:
        zf.writestr("B02_GFP_F001_0.tif", buf.getvalue())
    second = D.ImgRef(zip_path=other, zip_member="B02_GFP_F001_0.tif")
    ctx = _collect_ctx(block, {("F001", "0"): member})
    a = collect.flatfield_field_for(ctx, "GFP", np.zeros((H, W), np.float32), tp="0", well="A01")
    ctx.state.preview.fluor = {("F001", "0"): second}
    b = collect.flatfield_field_for(ctx, "GFP", np.zeros((H, W), np.float32), tp="0", well="B02")
    wanted_a = estimate_basic_flatfield([_oracle(block, blank=False, phase=False).image])
    assert np.array_equal(a, wanted_a)
    assert not np.array_equal(a, b), "the second well was served the first well's field"
    data = io.BytesIO(buf.getvalue())
    data.name = "B02_GFP_F001_0.tif"
    expected_b = load_2d_reduced(data, ZSpec.from_block(block), blank=False).image
    assert np.array_equal(b, estimate_basic_flatfield([expected_b]))


def _gone(tmp_path):
    return D.ImgRef(zip_path=tmp_path / "missing.zip", zip_member="x.tif")


def _unavailable(ctx):
    return [t for t in ctx.statuses if t.startswith("Flat-field preview unavailable")]


def test_a_flat_field_that_could_not_be_built_says_so_and_is_cached_with_its_reason(tmp_path, monkeypatch):
    from review.features.image_browser.review_image import collect

    calls = []
    real = collect._estimate_flatfield
    monkeypatch.setattr(collect, "_estimate_flatfield", lambda *a, **k: calls.append(1) or real(*a, **k))
    ctx = _collect_ctx({"handling": "max", "planes_total": 5}, {("F001", "0"): _gone(tmp_path)})
    for _ in range(3):
        assert collect.flatfield_field_for(ctx, "GFP", np.zeros((H, W), np.float32), tp="0", well="A01") is None
    assert len(calls) == 1, "a key whose build failed was rebuilt on a redraw"
    assert ctx.statuses[-1] == "Flat-field preview unavailable (none of the frames could be read); showing the frame uncorrected."
    (entry,) = ctx.state.review_image.flatfield_field_cache.values()
    assert entry == (None, "none of the frames could be read")


def test_an_estimate_that_gives_no_field_and_a_blank_less_well_are_said_and_cached(member, monkeypatch):
    from review.features.image_browser.review_image import collect

    block = {"handling": "max", "planes_total": 5}
    ctx = _collect_ctx(block, {("F001", "0"): member})
    monkeypatch.setattr("pipeline.flatfield.estimate_basic_flatfield", lambda arrs, *a, **k: None)
    assert collect.flatfield_field_for(ctx, "GFP", np.zeros((H, W), np.float32), tp="0", well="A01") is None
    assert ctx.statuses[-1] == "Flat-field preview unavailable (the frames do not give a flat-field); showing the frame uncorrected."
    assert list(ctx.state.review_image.flatfield_field_cache.values()) == [(None, "the frames do not give a flat-field")]
    # empty_well with no blank for the well
    ctx = _collect_ctx(block, {})
    ctx.state.dataset.pipeline_info["qc_options"] = {"flatfield": "empty_well", "background_well": ""}
    assert collect.flatfield_field_for(ctx, "GFP", np.zeros((H, W), np.float32), tp="0", well="A01") is None
    assert ctx.statuses[-1] == "Flat-field preview unavailable (no blank well applies to this well); showing the frame uncorrected."
    assert list(ctx.state.review_image.flatfield_field_cache.values()) == [(None, "no blank well applies to this well")]


def test_a_failure_message_is_cleared_by_the_next_success(member, tmp_path):
    from review.features.image_browser.review_image import collect

    block = {"handling": "max", "planes_total": 5}
    ctx = _collect_ctx(block, {("F001", "0"): _gone(tmp_path)})
    shown = []
    ctx.notify = types.SimpleNamespace(set_status=lambda text: (ctx.statuses.append(text), shown.append(text)))
    collect.flatfield_field_for(ctx, "GFP", np.zeros((H, W), np.float32), tp="0", well="A01")
    assert shown[-1].startswith("Flat-field preview unavailable")
    ctx.state.preview.fluor = {("F001", "0"): member}       # another well, whose frames read
    field = collect.flatfield_field_for(ctx, "GFP", np.zeros((H, W), np.float32), tp="0", well="B02")
    assert field is not None and shown[-1] == "", shown
    # and a cache hit on the good entry says nothing; a hit on the bad one says why again
    collect.flatfield_field_for(ctx, "GFP", np.zeros((H, W), np.float32), tp="0", well="B02")
    assert shown[-1] == ""
    collect.flatfield_field_for(ctx, "GFP", np.zeros((H, W), np.float32), tp="0", well="A01")
    assert shown[-1].startswith("Flat-field preview unavailable")


def test_the_gui_thread_returns_before_the_flat_field_is_built(member, qtbot, monkeypatch):
    """CLAUDE.md §5: the build (8 frames x every plane under best focus) runs on a worker; the redraw says it is building and
    the field is drawn, through ``on_ready``, when it lands."""
    import threading

    from review.features.image_browser.review_image import collect

    release = threading.Event()
    real = collect._estimate_flatfield

    def slow(*a, **k):
        assert release.wait(10), "the test never released the build"
        return real(*a, **k)

    monkeypatch.setattr(collect, "_estimate_flatfield", slow)
    block = {"handling": "best_focus", "planes_total": 5}
    ctx = _collect_ctx(block, {("F001", "0"): member})
    ready = []
    arr = np.zeros((H, W), np.float32)
    assert collect.flatfield_field_async(ctx, "GFP", arr, "0", "A01", lambda: ready.append(1), "page.xy") == (None, True)
    assert ctx.statuses[-1] == "Building flat-field preview…" and not ready
    # a redraw while it builds starts no second build, is still pending, and is the same waiter (its latest repaint is called)
    ctx.statuses.append("another feature's sentence")
    assert collect.flatfield_field_async(ctx, "GFP", arr, "0", "A01", lambda: ready.append(2), "page.xy") == (None, True)
    assert len(ctx.state.review_image.flatfield_bridges) == 1
    assert ctx.statuses[-1] == "another feature's sentence", "the building sentence is said when the build starts, not per ask"
    release.set()
    qtbot.waitUntil(lambda: ready == [2], timeout=10000)
    field, pending = collect.flatfield_field_async(ctx, "GFP", arr, "0", "A01", lambda: ready.append(3))
    assert not pending and ctx.statuses[-1] == ""
    assert np.array_equal(field, estimate_basic_flatfield([_oracle(block, blank=False, phase=False).image]))
    assert ready == [2] and ctx.state.review_image.flatfield_building == set()


def _held(ctx_member, monkeypatch, *, fail=False):
    """A ``max`` build of *ctx_member*'s well held on its worker until the returned event is set (a second build is not held)."""
    import threading

    from review.features.image_browser.review_image import collect

    release = threading.Event()
    real = collect._estimate_flatfield
    calls: list = []

    def estimate(*a, **k):
        calls.append(1)
        if len(calls) == 1:
            assert release.wait(10), "the test never released the build"
            if fail:
                raise RuntimeError("no frame to estimate from")
        return real(*a, **k)

    monkeypatch.setattr(collect, "_estimate_flatfield", estimate)
    block = {"handling": "max", "planes_total": 5}
    return _collect_ctx(block, {("F001", "0"): ctx_member}), release, calls, collect


def test_every_owner_waiting_on_one_build_is_called_once(member, qtbot, monkeypatch):
    # The XY image starts the build, asks five times more while it runs; the strips and the Cell Browser ask too, and a fourth
    # owner's repaint raises. Each owner is called once, in the order it first asked, and the raising one stops no other.
    ctx, release, calls, collect = _held(member, monkeypatch)
    arr = np.zeros((H, W), np.float32)
    ready: list = []

    def boom():
        ready.append("boom")
        raise RuntimeError("a repaint failed")

    for _ask in range(6):
        assert collect.flatfield_field_async(ctx, "GFP", arr, "0", "A01", lambda: ready.append("xy"), "page.xy")[1]
    assert collect.flatfield_field_async(ctx, "GFP", None, "0", "A01", lambda: ready.append("strips"), "page.strips")[1]
    assert collect.flatfield_field_async(ctx, "GFP", None, "0", "A01", boom, "broken")[1]
    assert collect.flatfield_field_async(ctx, "GFP", None, "0", "A01", lambda: ready.append("cb"), "cell_browser")[1]
    release.set()
    qtbot.waitUntil(lambda: len(ready) == 4, timeout=10000)
    qtbot.wait(100)
    assert ready == ["xy", "strips", "boom", "cb"] and calls == [1]
    assert ctx.state.review_image.flatfield_waiters == {}


def test_two_callers_with_no_owner_are_two_waiters(member, qtbot, monkeypatch):
    ctx, release, _calls, collect = _held(member, monkeypatch)
    ready: list = []
    collect.flatfield_field_async(ctx, "GFP", None, "0", "A01", lambda: ready.append(1))
    collect.flatfield_field_async(ctx, "GFP", None, "0", "A01", lambda: ready.append(2))
    release.set()
    qtbot.waitUntil(lambda: sorted(ready) == [1, 2], timeout=10000)


def test_a_build_that_fails_still_calls_its_waiters(member, qtbot, monkeypatch):
    ctx, release, _calls, collect = _held(member, monkeypatch, fail=True)
    ready: list = []
    collect.flatfield_field_async(ctx, "GFP", None, "0", "A01", lambda: ready.append("xy"), "page.xy")
    collect.flatfield_field_async(ctx, "GFP", None, "0", "A01", lambda: ready.append("cb"), "cell_browser")
    release.set()
    qtbot.waitUntil(lambda: ready == ["xy", "cb"], timeout=10000)
    field, pending = collect.flatfield_field_async(ctx, "GFP", None, "0", "A01", lambda: ready.append("again"), "page.xy")
    assert field is None and not pending, "a failed build is not started again on every ask"


def test_a_waiter_from_before_a_dataset_load_asks_again_and_draws_the_new_field(member, tmp_path, qtbot, monkeypatch):
    # The old build ends after the load: its waiter is called, asks again, starts the new dataset's build, and draws its field.
    ctx, release, calls, collect = _held(member, monkeypatch)
    drawn: list = []

    def repaint():
        field, pending = collect.flatfield_field_async(ctx, "GFP", None, "0", "A01", repaint, "page.xy")
        drawn.append("pending" if pending else field)

    assert collect.flatfield_field_async(ctx, "GFP", None, "0", "A01", repaint, "page.xy") == (None, True)
    ctx.state.review_image.clear_caches()
    other, other_bytes = _second_member(tmp_path)
    ctx.state.preview.fluor = {("F001", "0"): other}
    release.set()
    qtbot.waitUntil(lambda: len(drawn) == 2, timeout=10000)
    data = io.BytesIO(other_bytes)
    data.name = "B02_GFP_F001_0.tif"
    wanted = estimate_basic_flatfield([load_2d_reduced(data, ZSpec.from_block({"handling": "max", "planes_total": 5}),
                                                       blank=False).image])
    assert drawn[0] == "pending" and np.array_equal(drawn[1], wanted) and calls == [1, 1]
    assert ctx.state.review_image.flatfield_waiters == {}


def test_the_renderer_asks_for_the_field_off_the_gui_thread():
    """The Segmentation page's redraw calls the asynchronous builder and does not cache the frame it drew without the field."""
    import inspect

    from review.features.image_browser.review_image import display_view

    src = inspect.getsource(display_view)
    assert "flatfield_field_async(" in src and "flatfield_field_for(" not in src
    assert "if not flatfield_pending:" in src


def test_a_cut_member_is_planned_on_its_own_recorded_planes(tmp_path):
    from pipeline.zstack import write_stack

    stack = _stack()[:3]
    buf = io.BytesIO()
    write_stack(buf, stack, z_step_um=None, plane_indices=[2, 4, 6])
    zp = tmp_path / "C03.zip"
    with zipfile.ZipFile(zp, "w") as zf:
        zf.writestr("C03_GFP_F001_0.tif", buf.getvalue())
    ref = D.ImgRef(zip_path=zp, zip_member="C03_GFP_F001_0.tif")
    block = {"handling": "plane", "plane_index": 4, "planes_total": 9}
    ctx = _ctx(block, phase=False)               # the dataset records no kept planes: only the member knows
    got = frame_load.reference_array(ctx, ref, chan_lower="gfp", blank=True)
    assert np.array_equal(np.asarray(got, dtype=np.float32), stack[1].astype(np.float32))
    ctx = _ctx({"handling": "best_focus", "planes_total": 9}, phase=False)
    got = frame_load.reference_array(ctx, ref, chan_lower="gfp", blank=True)    # middle of the three held planes: plane 4
    assert np.array_equal(np.asarray(got, dtype=np.float32), stack[1].astype(np.float32))


def _second_member(tmp_path):
    stack = _stack()
    stack[:, :, : W // 2] //= 3
    buf = io.BytesIO()
    tifffile.imwrite(buf, stack, photometric="minisblack", metadata={"axes": "ZYX"})
    zp = tmp_path / "B02.zip"
    with zipfile.ZipFile(zp, "w") as zf:
        zf.writestr("B02_GFP_F001_0.tif", buf.getvalue())
    return D.ImgRef(zip_path=zp, zip_member="B02_GFP_F001_0.tif"), buf.getvalue()


def test_a_build_in_flight_across_a_dataset_load_lands_on_nothing(member, tmp_path, qtbot, monkeypatch):
    import threading

    from review.features.image_browser.review_image import collect

    release = threading.Event()
    real = collect._estimate_flatfield
    calls = []

    def estimate(*a, **k):
        calls.append(1)
        if len(calls) == 1:
            assert release.wait(10), "the test never released the first build"
        return real(*a, **k)

    monkeypatch.setattr(collect, "_estimate_flatfield", estimate)
    block = {"handling": "max", "planes_total": 5}
    ctx = _collect_ctx(block, {("F001", "0"): member})
    arr = np.zeros((H, W), np.float32)
    ready = []
    assert collect.flatfield_field_async(ctx, "GFP", arr, "0", "A01", lambda: ready.append("old")) == (None, True)
    # A dataset load: the caches are cleared, and the new dataset's well has the same name and other pixels.
    ctx.state.review_image.clear_caches()
    other, other_bytes = _second_member(tmp_path)
    ctx.state.preview.fluor = {("F001", "0"): other}
    assert collect.flatfield_field_async(ctx, "GFP", arr, "0", "A01", lambda: ready.append("new")) == (None, True)
    qtbot.waitUntil(lambda: ready == ["new"], timeout=10000)
    release.set()
    qtbot.waitUntil(lambda: ready == ["new", "old"], timeout=10000)   # the old build lands now: dropped, its waiter still called
    data = io.BytesIO(other_bytes)
    data.name = "B02_GFP_F001_0.tif"
    wanted = estimate_basic_flatfield([load_2d_reduced(data, ZSpec.from_block(block), blank=False).image])
    (entry,) = ctx.state.review_image.flatfield_field_cache.values()
    assert np.array_equal(entry[0], wanted), "the previous dataset's field was cached under the new dataset's key"
    assert ready == ["new", "old"] and ctx.state.review_image.flatfield_building == set()
    assert ctx.statuses[-1] == ""            # nothing said by the old build either


def test_clearing_the_flat_field_message_leaves_another_features_message(member, tmp_path):
    from review.features.image_browser.review_image import collect

    block = {"handling": "max", "planes_total": 5}
    ctx = _collect_ctx(block, {("F001", "0"): _gone(tmp_path)})
    label = types.SimpleNamespace(shown="", text=lambda: label.shown)
    ctx.window = types.SimpleNamespace(_status_lbl=label)
    ctx.notify = types.SimpleNamespace(set_status=lambda text: (setattr(label, "shown", text), ctx.statuses.append(text)))
    good = {("F001", "0"): member}
    bad = {("F001", "0"): _gone(tmp_path)}
    arr = np.zeros((H, W), np.float32)
    ctx.state.preview.fluor = good
    assert collect.flatfield_field_for(ctx, "GFP", arr, tp="0", well="B02") is not None
    ctx.state.preview.fluor = bad
    collect.flatfield_field_for(ctx, "GFP", arr, tp="0", well="A01")
    assert label.shown.startswith("Flat-field preview unavailable")
    label.shown = "Image Table: generated 8 of 12 cells"          # another feature wrote since
    assert collect.flatfield_field_for(ctx, "GFP", arr, tp="0", well="B02") is not None      # a hit on the good entry
    assert label.shown == "Image Table: generated 8 of 12 cells"


def test_one_rule_says_which_planes_a_member_holds():
    from pipeline.zstack import held_planes

    assert held_planes([2, 4, 6], (0, 1, 2, 3, 4), 3) == (2, 4, 6)        # the member's own record always wins
    assert held_planes(None, (2, 4, 6), 3) == (2, 4, 6)
    assert held_planes(None, (0, 1, 2, 3, 4), 3) is None                  # a kept list that does not fit the member is not guessed at
    assert held_planes(None, None, 3) is None


def test_a_member_whose_record_does_not_fit_is_refused_by_both_readers(tmp_path):
    stack = _stack()[:3]
    buf = io.BytesIO()
    tifffile.imwrite(buf, stack, photometric="minisblack", metadata={"axes": "ZYX", "plane_indices": [2, 4]})
    zp = tmp_path / "D04.zip"
    with zipfile.ZipFile(zp, "w") as zf:
        zf.writestr("D04_GFP_F001_0.tif", buf.getvalue())
    ref = D.ImgRef(zip_path=zp, zip_member="D04_GFP_F001_0.tif")
    ctx = _ctx({"handling": "max", "planes_total": 9}, phase=False)
    with pytest.raises(ValueError, match="plane indices"):
        frame_load.reference_array(ctx, ref, chan_lower="gfp", blank=True)
    D.invalidate_decode_cache()
    with pytest.raises(Exception, match="plane indices"):                 # the decode door refuses it in the same words
        D.open_imgref_as_array(ref, greyscale=True, z=ZRead("plane", 4, acquisition=True))
