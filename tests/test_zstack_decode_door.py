"""R1: Review's decode door takes a Z read; the cache is keyed on it; ``dataset_dims`` offers the plane list.

No app is built. Stack fixtures are written with ``photometric='minisblack'`` (tifffile otherwise stores a
3- or 4-plane array as one planar-RGB page). Plane *k* of the five-plane fixture holds the disc value
``10 * (k + 1)`` over a background of ``BACKGROUNDS[k]``, chosen so that plane 0, plane 2, the maximum and the
mean all give different numbers at the disc *and* at the background.
"""
from __future__ import annotations

import io
import json
import zipfile
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
import tifffile

from pipeline.zstack import ZSpec, reduce_stack
from review.core.dataset_state import DatasetState
from review.data import dataset_dims, frame_load
from review.data import image_discovery as D
from review.data.image_repository import ImageRepository
from review.domain.viewer_state import make_schema_extractor
from review.domain.z_view import NO_FOCUS_RECORD, ZRead, ZView, resolve

H, W = 16, 20
BACKGROUNDS = [0, 3, 1, 9, 2, 4, 5]  # not monotonic, so the mean background (3.0) is not plane 2's (1)
DISC = (slice(4, 10), slice(5, 12))
BG = (0, 0)


def _stack(depth: int = 5) -> np.ndarray:
    out = np.zeros((depth, H, W), np.uint16)
    for k in range(depth):
        out[k] = BACKGROUNDS[k]
        out[k][DISC] = 10 * (k + 1)
    return out


def _tif_bytes(arr: np.ndarray) -> bytes:
    buf = io.BytesIO()
    if arr.ndim == 3:
        tifffile.imwrite(buf, arr, photometric="minisblack", metadata={"axes": "ZYX"})
    else:
        tifffile.imwrite(buf, arr)
    return buf.getvalue()


def _zip_member(tmp_path: Path, arr: np.ndarray, name: str = "A01_GFP_F001_0.tif",
                compression=zipfile.ZIP_STORED) -> D.ImgRef:
    zp = tmp_path / "A01.zip"
    with zipfile.ZipFile(zp, "w", compression) as zf:
        zf.writestr(name, _tif_bytes(arr))
    return D.ImgRef(zip_path=zp, zip_member=name)


@pytest.fixture(autouse=True)
def _fresh_cache():
    D.invalidate_decode_cache()
    yield
    D.invalidate_decode_cache()


def _decode(ref, z=None, **kw):
    return D.open_imgref_as_array(ref, greyscale=True, z=z, **kw)


# ── the door ─────────────────────────────────────────────────────────────────


def test_a_two_d_member_ignores_the_view(tmp_path):
    img = (np.arange(H * W, dtype=np.uint16).reshape(H, W) * 7)
    p = tmp_path / "A01_GFP_F001_0.tif"
    tifffile.imwrite(p, img)
    ref = D.ImgRef(disk_path=p)
    base = _decode(ref)
    for z in (ZRead("plane", 3), ZRead("plane", 0), ZRead("max"), ZRead("mean"),
              ZRead("max", planes=(1, 2, 3)), ZRead("mean", planes=(0, 2, 4))):
        D.invalidate_decode_cache()
        got = _decode(ref, z)
        assert got.dtype == base.dtype and got.shape == base.shape
        assert got.tobytes() == base.tobytes(), z
    assert float(base[3, 5]) == float(img[3, 5])


@pytest.mark.parametrize("where", ["disk", "zip"])
@pytest.mark.parametrize("k", [0, 2, 4])
def test_plane_reads_that_plane(tmp_path, where, k):
    if where == "disk":
        p = tmp_path / "A01_GFP_F001_0.tif"
        p.write_bytes(_tif_bytes(_stack()))
        ref = D.ImgRef(disk_path=p)
    else:
        ref = _zip_member(tmp_path, _stack())
    got = _decode(ref, ZRead("plane", k))
    assert got[DISC][0, 0] == 10 * (k + 1)
    assert got[BG] == BACKGROUNDS[k]


@pytest.mark.parametrize("compression", [zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED])
def test_max_and_mean_of_the_file(tmp_path, compression):
    ref = _zip_member(tmp_path, _stack(), compression=compression)
    mx = _decode(ref, ZRead("max"))
    mean = _decode(ref, ZRead("mean"))
    assert mx[DISC][0, 0] == 50 and mx[BG] == 9
    assert mean[DISC][0, 0] == pytest.approx(30.0) and mean[BG] == pytest.approx(3.0)
    # The middle plane differs from the mean at the background (1 against 3), so a mean that returned the
    # middle plane is caught here.
    assert _decode(ref, ZRead("plane", 2))[BG] != mean[BG]


def test_a_max_over_the_runs_planes_leaves_the_others_out(tmp_path):
    ref = _zip_member(tmp_path, _stack())
    assert _decode(ref, ZRead("max", planes=(1, 2, 3)))[DISC][0, 0] == 40
    assert _decode(ref, ZRead("mean", planes=(0, 2, 4)))[BG] == pytest.approx(1.0)  # (0 + 1 + 2) / 3


def test_the_default_read_of_a_stack_is_page_zero(tmp_path):
    ref = _zip_member(tmp_path, _stack())
    got = _decode(ref)
    assert got[DISC][0, 0] == 10 and got[BG] == 0


def test_the_cache_is_keyed_on_the_read(tmp_path):
    ref = _zip_member(tmp_path, _stack())
    one = _decode(ref, ZRead("plane", 1))
    three = _decode(ref, ZRead("plane", 3))
    assert one[DISC][0, 0] == 20 and three[DISC][0, 0] == 40
    assert _decode(ref, ZRead("plane", 1)) is one
    assert _decode(ref, ZRead("plane", 3)) is three
    assert _decode(ref, ZRead("max")) is not one


def test_cache_false_stores_nothing(tmp_path):
    ref = _zip_member(tmp_path, _stack())
    before = len(D._DECODE_CACHE)
    got = _decode(ref, ZRead("plane", 2), cache=False)
    assert got[DISC][0, 0] == 30
    assert len(D._DECODE_CACHE) == before == 0
    # And a cached read is still served to a cache=False caller without adding to it.
    cached = _decode(ref, ZRead("plane", 2))
    size = len(D._DECODE_CACHE)
    assert _decode(ref, ZRead("plane", 2), cache=False) is cached
    assert len(D._DECODE_CACHE) == size


def test_a_stack_member_is_read_from_the_archive_once_for_every_plane(tmp_path, monkeypatch):
    """M1: the member's bytes are cached, so stepping planes decodes a page and does not re-read the archive."""
    ref = _zip_member(tmp_path, _stack())
    reads = []
    real = D.read_member_bytes
    monkeypatch.setattr(D, "read_member_bytes", lambda zp, m: reads.append(m) or real(zp, m))
    values = [_decode(ref, ZRead("plane", k))[DISC][0, 0] for k in (0, 1, 2, 3, 4)]
    assert values == [10, 20, 30, 40, 50]
    assert len(reads) == 1


def test_a_two_d_member_leaves_no_bytes_in_the_cache(tmp_path):
    ref = _zip_member(tmp_path, _stack()[2])
    _decode(ref, ZRead("plane", 2))
    assert len(D._DECODE_CACHE) == 1  # the frame; no member bytes beside it


def test_a_stack_is_never_cached_decoded(tmp_path):
    ref = _zip_member(tmp_path, _stack())
    _decode(ref, ZRead("plane", 2))
    held = [v[0] for v in D._DECODE_CACHE._store.values()]
    assert sorted(type(v).__name__ for v in held) == ["bytes", "ndarray"]
    assert all(getattr(v, "ndim", 2) == 2 for v in held)


def test_page_count_reads_no_pixels(tmp_path, monkeypatch):
    ref = _zip_member(tmp_path, _stack())
    p = tmp_path / "loose.tif"
    p.write_bytes(_tif_bytes(_stack(7)))

    def boom(self, *a, **k):
        raise AssertionError("a page was decoded")

    monkeypatch.setattr(tifffile.TiffPage, "asarray", boom)
    assert ImageRepository.page_count(ref) == 5
    assert ImageRepository.page_count(D.ImgRef(disk_path=p)) == 7
    assert ImageRepository.page_count(None) == 1


# ── resolve: what "as measured" means for one field ──────────────────────────


@pytest.mark.parametrize("block,record,phase,well,expected", [
    ({"handling": None}, None, False, "A01", ZRead("plane", 0)),
    ({}, None, False, "A01", ZRead("plane", 0)),
    ({"handling": "plane", "plane_index": 3}, None, False, "A01", ZRead("plane", 3)),
    ({"handling": "best_focus"}, {"best_focus_plane_index": 1, "phase_plane_index": 4}, False, "A01", ZRead("plane", 1)),
    ({"handling": "best_focus"}, {"best_focus_plane_index": 1, "phase_plane_index": 4}, True, "A01", ZRead("plane", 4)),
    ({"handling": "max", "plane_indices": [1, 2, 3]}, None, False, "A01", ZRead("max", planes=(1, 2, 3))),
    ({"handling": "mean", "plane_indices": [0, 2, 4]}, None, False, "A01", ZRead("mean", planes=(0, 2, 4))),
    ({"handling": "max", "plane_indices": [1, 2, 3]}, {"phase_plane_index": 2}, True, "A01", ZRead("plane", 2)),
    ({"handling": "max", "plane_indices": [1, 2, 3], "page0_wells": ["A01"]}, None, False, "A01", ZRead("plane", 0)),
    ({"handling": "max", "plane_indices": [1, 2, 3], "page0_wells": ["A01"]}, None, False, "B01",
     ZRead("max", planes=(1, 2, 3))),
])
def test_measured_resolves_to_what_the_run_measured(block, record, phase, well, expected):
    assert resolve(ZView.MEASURED, z_block=block, field_record=record, phase=phase, well=well) == expected


def test_a_chosen_view_ignores_the_run():
    block = {"handling": "plane", "plane_index": 3, "page0_wells": ["A01"]}
    assert resolve(ZView("plane", 1), z_block=block, field_record=None, phase=False, well="A01") == ZRead("plane", 1)
    assert resolve(ZView("max"), z_block=block, field_record=None, phase=False, well="A01") == ZRead("max")
    assert resolve(ZView("mean"), z_block=block, field_record=None, phase=True, well="A01") == ZRead("mean")


def test_a_best_focus_field_without_a_record_resolves_to_none():
    block = {"handling": "best_focus"}
    assert resolve(ZView.MEASURED, z_block=block, field_record=None, phase=False, well="A01") is None
    assert resolve(ZView.MEASURED, z_block=block, field_record={"phase_plane_index": 2}, phase=False, well="A01") is None
    with pytest.raises(NotImplementedError):
        resolve(ZView.MEASURED, z_block={"handling": "volume"}, field_record=None, phase=False, well="A01")


def test_a_view_and_a_read_refuse_what_they_cannot_mean():
    with pytest.raises(ValueError):
        ZView("plane")
    with pytest.raises(ValueError):
        ZView("max", 2)
    with pytest.raises(ValueError):
        ZRead("plane")


# ── load_frame_array ─────────────────────────────────────────────────────────


def _frame_ctx(info: dict):
    ds = DatasetState()
    ds.pipeline_info = info
    return SimpleNamespace(state=SimpleNamespace(dataset=ds))


def _serve(monkeypatch, raw: D.ImgRef, tophat: D.ImgRef | None = None):
    """Hand ``load_frame_array`` the refs a scan would; the pixels are decoded for real."""
    def _load(ctx, cache, well, chan, *, use_tophat=False, **_kw):
        ref = tophat if (use_tophat and tophat is not None) else raw
        return {("F001", "0"): ref}
    monkeypatch.setattr(frame_load, "load_well_channel", _load)


def _frame(ctx, **kw):
    return frame_load.load_frame_array(ctx, {}, "A01", "GFP", "0", "F001", **kw)


def test_the_measured_frame_of_a_max_run_is_the_max_of_its_planes(tmp_path, monkeypatch):
    _serve(monkeypatch, _zip_member(tmp_path, _stack()))
    info = {"z": {"handling": "max", "plane_indices": [1, 2, 3]}}
    assert _frame(_frame_ctx(info))[DISC][0, 0] == 40  # a max over every plane in the file would say 50
    assert _frame(_frame_ctx(info), z_view=ZView("max"))[DISC][0, 0] == 50


def test_a_dataset_with_no_z_block_reads_page_zero(tmp_path, monkeypatch):
    _serve(monkeypatch, _zip_member(tmp_path, _stack()))
    assert _frame(_frame_ctx({}))[DISC][0, 0] == 10


def test_a_best_focus_field_reads_its_recorded_plane(tmp_path, monkeypatch):
    _serve(monkeypatch, _zip_member(tmp_path, _stack()))
    info = {"z": {"handling": "best_focus"},
            "field_quality": {"wells": {"A01": {"fields": [
                {"fov": "F001", "timepoint": "0", "best_focus_plane_index": 3}]}}}}
    assert _frame(_frame_ctx(info))[DISC][0, 0] == 40


def test_a_best_focus_field_without_a_record_says_so(tmp_path, monkeypatch):
    _serve(monkeypatch, _zip_member(tmp_path, _stack()))
    info = {"z": {"handling": "best_focus"},
            "field_quality": {"wells": {"A01": {"fields": [
                {"fov": "F002", "timepoint": "0", "best_focus_plane_index": 3}]}}}}
    notes: dict = {}
    assert _frame(_frame_ctx(info), frame_notes=notes) is None
    assert notes == {("A01", "0", "F001"): NO_FOCUS_RECORD}
    assert NO_FOCUS_RECORD == "No best-focus plane is recorded for this field."


def test_a_non_measured_view_reads_the_raw_member(tmp_path, monkeypatch):
    raw = _zip_member(tmp_path, _stack())
    tophat_path = tmp_path / "A01_GFP_F001_0_tophat.tif"
    tophat_path.write_bytes(_tif_bytes(np.full((H, W), 999, np.uint16)))
    _serve(monkeypatch, raw, D.ImgRef(disk_path=tophat_path))
    ctx = _frame_ctx({"z": {"handling": "plane", "plane_index": 3}})
    assert _frame(ctx, use_tophat=True)[DISC][0, 0] == 999          # as measured: the run's corrected frame
    assert _frame(ctx, use_tophat=True, z_view=ZView("plane", 2))[DISC][0, 0] == 30


# ── plane_options ────────────────────────────────────────────────────────────


def _plate(root: Path, depth: int) -> SimpleNamespace:
    """One well, one channel, one field: ``in/A01.zip`` holds the raw member (a stack, or 2-D when depth is 1)."""
    (root / "in").mkdir(parents=True)
    (root / "out").mkdir()
    info = {"schema": "experiment:channel:well:fov:timepoint", "separator": "_",
            "well_index": 2, "channel_index": 1, "fov_index": 3, "tp_index": 4,
            "nuclear_token": "gfp", "fluor_tokens": ["gfp"], "available_timepoints": ["0h"],
            "available_fovs": ["F001"]}
    (root / "out" / "pipeline_info.json").write_text(json.dumps(info))
    arr = _stack(depth) if depth > 1 else _stack(2)[0]
    with zipfile.ZipFile(root / "in" / "A01.zip", "w", zipfile.ZIP_STORED) as zin:
        zin.writestr("exp_GFP_A01_F001_0h.tif", _tif_bytes(arr))
    with zipfile.ZipFile(root / "out" / "A01_out.zip", "w") as zout:
        zout.writestr("exp_GFP_A01_F001_0h_tophat.tif", _tif_bytes(_stack(2)[0]))
    ds = DatasetState()
    ds.data_dir, ds.in_dir = root / "out", root / "in"
    ds.pipeline_info = info
    ds.well_paths = {"A01": root / "out" / "A01_out.zip"}
    ds.fov_tp_extractor = make_schema_extractor("_", 3, 4)
    chan = SimpleNamespace(fluor_channels=["gfp"], smfish_channels=[], seg_channel_token="gfp", ratio_metrics=[])
    return SimpleNamespace(state=SimpleNamespace(dataset=ds, channel=chan))


def test_plane_options_are_numbers_from_one_for_the_files_depth(tmp_path):
    ctx = _plate(tmp_path, 5)
    ctx.state.dataset.pipeline_info["z"] = {"handling": "max", "planes_total": 5, "plane_indices": [0, 1, 2, 3, 4]}
    options = dataset_dims.plane_options(ctx)
    assert options == [("1", 0), ("2", 1), ("3", 2), ("4", 3), ("5", 4)]


def test_a_dataset_with_no_z_block_takes_its_depth_from_its_first_image(tmp_path):
    """No ``z`` block: the page count of the first image is the depth (``_first_image_depth``), and the dataset, measured on its
    first plane, marks every other plane ``(not measured)``."""
    ctx = _plate(tmp_path, 5)
    assert "z" not in ctx.state.dataset.pipeline_info
    options = dataset_dims.plane_options(ctx)
    assert options == [("1", 0), ("2 (not measured)", 1), ("3 (not measured)", 2), ("4 (not measured)", 3),
                       ("5 (not measured)", 4)]
    assert dataset_dims.dataset_has_stacks(ctx) is True


def test_plane_options_prefer_the_runs_recorded_depth(tmp_path):
    ctx = _plate(tmp_path, 5)
    ctx.state.dataset.pipeline_info["z"] = {"handling": "max", "planes_total": 3}
    assert dataset_dims.plane_options(ctx) == [("1", 0), ("2", 1), ("3", 2)]
    assert dataset_dims.dataset_has_stacks(ctx) is True


def test_a_two_d_dataset_offers_no_planes(tmp_path):
    ctx = _plate(tmp_path, 1)
    assert dataset_dims.plane_options(ctx) == []
    assert dataset_dims.dataset_has_stacks(ctx) is False


def test_the_facade_hands_z_and_cache_to_the_door(monkeypatch):
    calls = []
    monkeypatch.setattr(D, "open_imgref_as_array", lambda ref, greyscale=False, z=None, cache=True:
                        calls.append((ref, greyscale, z, cache)) or "arr")
    ref, z = object(), ZRead("plane", 2)
    assert ImageRepository.array(ref, greyscale=True, z=z, cache=False) == "arr"
    assert ImageRepository.array(ref) == "arr"
    assert calls == [(ref, True, z, False), (ref, False, None, True)]


def test_reduce_stack_agrees_with_the_door_for_an_even_stride(tmp_path):
    """The door reduces through ``reduce_stack``; the run's own reduction of the same planes is the same array."""
    ref = _zip_member(tmp_path, _stack())
    run = reduce_stack(_stack(), ZSpec("mean", range_index=(0, 4), step_every=2))
    got = _decode(ref, ZRead("mean", planes=(0, 2, 4)))
    assert np.array_equal(got, run.astype(np.float32))


# ── review round 1: shortfalls are visible, any plane set reduces, the key is complete ─────────────────────────


def test_any_plane_set_reduces_not_only_an_even_stride(tmp_path):
    ref = _zip_member(tmp_path, _stack())
    assert _decode(ref, ZRead("max", planes=(0, 1, 3)))[DISC][0, 0] == 40
    # Planes 0, 1, 3 have backgrounds 0, 3, 9: a mean of 4. An even-stride reading (0, 1, 2) would say 1.33.
    assert _decode(ref, ZRead("mean", planes=(0, 1, 3)))[BG] == pytest.approx(4.0)
    # Order given, repeats allowed to be unordered: the same set in another order is the same picture.
    assert _decode(ref, ZRead("mean", planes=(3, 0, 1)))[BG] == pytest.approx(4.0)


def test_a_plane_the_member_lacks_raises_at_the_door(tmp_path):
    from review.data.zip_members import ZReadError

    ref = _zip_member(tmp_path, _stack())
    with pytest.raises(ZReadError):
        _decode(ref, ZRead("plane", 7))
    with pytest.raises(ZReadError):
        _decode(ref, ZRead("max", planes=(0, 1, 9)))
    assert [type(v[0]).__name__ for v in D._DECODE_CACHE._store.values()] == ["bytes"]  # no frame was kept


def test_a_plane_the_member_lacks_reaches_decode_errors(tmp_path, monkeypatch):
    """Not a "definitive absence": scan_misses and partial_scans stay empty, decode_errors names the frame."""
    _serve(monkeypatch, _zip_member(tmp_path, _stack()))
    for z in ({"handling": "plane", "plane_index": 7}, {"handling": "max", "plane_indices": [0, 1, 9]}):
        errors, misses, partial = set(), set(), set()
        out = _frame(_frame_ctx({"z": z}), decode_errors=errors, scan_misses=misses, partial_scans=partial)
        assert out is None
        assert errors == {("A01", "0", "F001")} and not misses and not partial


def test_a_run_over_planes_zero_one_three_reads_them(tmp_path, monkeypatch):
    _serve(monkeypatch, _zip_member(tmp_path, _stack()))
    out = _frame(_frame_ctx({"z": {"handling": "mean", "plane_indices": [0, 1, 3]}}))
    assert out[BG] == pytest.approx(4.0)


def test_a_whole_volume_run_and_a_malformed_block_raise(tmp_path, monkeypatch):
    _serve(monkeypatch, _zip_member(tmp_path, _stack()))
    with pytest.raises(NotImplementedError):
        _frame(_frame_ctx({"z": {"handling": "volume"}}))
    for bad in ({"handling": "plane"}, {"handling": "max"}):
        with pytest.raises(ValueError):
            _frame(_frame_ctx({"z": bad}))


def test_a_rewritten_archive_is_read_afresh_not_from_the_old_bytes(tmp_path):
    """The member bytes are keyed on the archive's mtime: a re-run that rewrites the zip must not serve the old plane."""
    import os

    ref = _zip_member(tmp_path, _stack())
    assert _decode(ref, ZRead("plane", 2))[DISC][0, 0] == 30
    stat = os.stat(ref.zip_path)
    _zip_member(tmp_path, _stack() * 2)
    os.utime(ref.zip_path, ns=(stat.st_atime_ns, stat.st_mtime_ns + 5_000_000_000))
    assert _decode(ref, ZRead("plane", 2))[DISC][0, 0] == 60


def test_a_phase_field_of_a_max_run_reads_its_own_plane(tmp_path, monkeypatch):
    _serve(monkeypatch, _zip_member(tmp_path, _stack()))
    info = {"z": {"handling": "max", "plane_indices": [1, 2, 3]}, "phase_token": "gfp",
            "field_quality": {"wells": {"A01": {"fields": [
                {"fov": "F001", "timepoint": "0", "phase_plane_index": 1}]}}}}
    assert _frame(_frame_ctx(info))[DISC][0, 0] == 20        # the phase plane, not the fluorescence max (40)
    info["phase_token"] = "dapi"
    assert _frame(_frame_ctx(info))[DISC][0, 0] == 40
