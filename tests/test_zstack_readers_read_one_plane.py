"""Every reader of an input or output image member reads plane 0 of it, through ``pipeline.zstack`` (tracker row H7).

Each test hands one rerouted site a three-page member whose pages hold 100, 200 and 300 (or, where the site
counts or labels, three different images), and asserts the array the site hands on is ``(H, W)`` and is page 0.
The other answers are all different from it, and each is what a site got wrong before: the whole ``(3, H, W)``
array reached the detector, a maximum (300) or a mean (200) was taken, a squeeze refused it. A planar-colour page
beside it must be refused (or, where it is a grey image written as colour, read as its grey plane), never
measured at its red plane.

``tests/test_one_image_reader.py`` holds the other half: that no function reads an image any other way.
"""

from __future__ import annotations

import collections
import io
import random
import zipfile
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
import tifffile

from domain.image_identity import normalize_tp
from pipeline.zstack import ColourImageError

H, W = 12, 16


def _pages(values) -> bytes:
    """A multi-page minisblack TIF whose page *i* is constant ``values[i]``."""
    buf = io.BytesIO()
    tifffile.imwrite(buf, np.stack([np.full((H, W), v, np.uint16) for v in values]), photometric="minisblack")
    return buf.getvalue()


def _three_pages() -> bytes:
    return _pages((100, 200, 300))


def _planar(red: int, green: int, blue: int) -> bytes:
    buf = io.BytesIO()
    planes = np.stack([np.full((H, W), v, np.uint16) for v in (red, green, blue)])
    tifffile.imwrite(buf, planes, photometric="rgb", planarconfig="separate")
    return buf.getvalue()


def _planar_colour() -> bytes:
    return _planar(7, 500, 90)


def _planar_grey() -> bytes:
    return _planar(40, 40, 40)


def _zip(path: Path, members: dict[str, bytes]) -> Path:
    with zipfile.ZipFile(path, "w") as zf:
        for name, data in members.items():
            zf.writestr(name, data)
    return path


def _assert_plane_one(array: np.ndarray) -> None:
    assert array.shape == (H, W)
    assert np.unique(array).tolist() == [100]


# ---------------------------------------------------------------------------------------------------------------------
# pipeline
# ---------------------------------------------------------------------------------------------------------------------


def test_load_2d_gray_reads_plane_one_and_the_ceiling_of_its_dtype(tmp_path):
    from pipeline.io import load_2d_gray_with_ceiling

    path = tmp_path / "stack.tif"
    path.write_bytes(_three_pages())
    image, ceiling = load_2d_gray_with_ceiling(path)
    _assert_plane_one(image)
    assert image.dtype == np.float32
    assert ceiling == 65535.0


def test_load_2d_gray_refuses_a_planar_colour_page_and_reads_a_grey_one_as_its_plane(tmp_path):
    from pipeline.io import load_2d_gray_with_ceiling

    colour = tmp_path / "colour.tif"
    colour.write_bytes(_planar_colour())
    with pytest.raises(ColourImageError):
        load_2d_gray_with_ceiling(colour)
    grey = tmp_path / "grey.tif"
    grey.write_bytes(_planar_grey())
    assert np.unique(load_2d_gray_with_ceiling(grey)[0]).tolist() == [40.0]


def test_read_native_reads_plane_one():
    from pipeline.nanowell_tiles import read_native

    _assert_plane_one(read_native(io.BytesIO(_three_pages())))
    _assert_plane_one(read_native(_three_pages()))
    assert read_native(_three_pages()).dtype == np.uint16     # its own dtype, as its docstring says


def test_read_native_refuses_a_planar_colour_tile_and_reads_a_grey_one_as_its_plane():
    from pipeline.nanowell_tiles import read_native

    with pytest.raises(ColourImageError):
        read_native(_planar_colour())
    grey = read_native(_planar_grey())
    assert grey.shape == (H, W)
    assert np.unique(grey).tolist() == [40]


def test_nanowell_read_tif_reads_plane_one_as_float32(tmp_path):
    from pipeline.nanowell_task import _read_tif

    path = tmp_path / "tile.tif"
    path.write_bytes(_three_pages())
    for source in (path, str(path)):
        tile = _read_tif(source)
        _assert_plane_one(tile)
        assert tile.dtype == np.float32
    with open(path, "rb") as handle:
        _assert_plane_one(_read_tif(handle))
    colour = tmp_path / "colour.tif"
    colour.write_bytes(_planar_colour())
    with pytest.raises(ColourImageError):
        _read_tif(colour)


def test_a_scan_pattern_reads_a_planar_tile_s_size_from_its_page_not_its_colour_planes(tmp_path):
    from pipeline.nanowell_task import _pattern_record

    archive = _zip(tmp_path / "A01.zip", {"exp_c0_A01_1_0h.tif": _planar_grey()})
    pattern = {"grid": [1, 1], "scan": "top-left-row", "overlap_percent": 10, "pixel_size_um": 1.0}
    record = _pattern_record("A01", archive, {("0h", "1"): ("exp_c0_A01_1_0h.tif", [])}, pattern)
    assert record["timepoints"]["0h"]["tile_size_px"] == {"x": W, "y": H}      # (3, H) read as (width, height) was wrong


def _labels_and_input_archive(tmp_path):
    labels = np.zeros((H, W), np.uint16)
    labels[2:6, 2:6] = 1
    return labels


def test_auto_threshold_reads_plane_one_and_keeps_the_labels_integer(tmp_path, monkeypatch):
    """The labels reach the sampler as the integers the file holds: a float cast passed every earlier test."""
    from pipeline import auto_threshold as at

    labels = _labels_and_input_archive(tmp_path)
    label_buf = io.BytesIO()
    tifffile.imwrite(label_buf, labels)
    member_pages = np.stack([np.where(labels > 0, v, 0).astype(np.uint16) for v in (100, 200, 300)])
    pages_buf = io.BytesIO()
    tifffile.imwrite(pages_buf, member_pages, photometric="minisblack")

    plane = at._read_one_plane(pages_buf.getvalue(), "a_tophat.tif")
    assert plane.shape == (H, W)
    assert plane.dtype == np.uint16
    assert plane.max() == 100                       # a max over the pages would say 300, a mean 200

    seen = {}

    def spy(labels_arr, fluor_arr, *, cap, rng):
        seen["labels"], seen["fluor"] = labels_arr, fluor_arr
        return [], []

    monkeypatch.setattr(at, "sample_cell_and_bg", spy)
    archive = _zip(tmp_path / "a1_out.zip", {"a1_f0_0_cy5_labels.tif": label_buf.getvalue(),
                                              "a1_f0_0_cy5_tophat.tif": pages_buf.getvalue()})
    with zipfile.ZipFile(archive) as zf:
        at._sample_one_well(
            zf, {("f0", "0"): "a1_f0_0_cy5_labels.tif"}, {("cy5", "f0", "0"): "a1_f0_0_cy5_tophat.tif"},
            channels=["cy5"], picked_tps={"0"}, per_channel=collections.defaultdict(list),
            attempted=collections.Counter(), decode_failed=collections.Counter(), cap=10,
            rng=random.Random(0), log=None)
    assert seen["labels"].dtype == np.uint16
    assert np.array_equal(seen["labels"], labels)
    assert seen["fluor"].max() == 100


def test_the_first_colour_refusal_reaches_the_warning_and_names_the_archive_it_came_from(tmp_path):
    """A colour frame in the *input* archive must not send the user to ``*_out.zip`` members (the H8 review)."""
    import logging

    from pipeline import auto_threshold as at

    labels = _labels_and_input_archive(tmp_path)
    label_buf = io.BytesIO()
    tifffile.imwrite(label_buf, labels)
    out_zip = _zip(tmp_path / "a1_out.zip", {"a1_f0_0_cy5_labels.tif": label_buf.getvalue()})
    in_zip = _zip(tmp_path / "a1.zip", {"a1_f0_0_cy5.tif": _planar_colour()})
    refusals: dict = {}
    decode_failed, attempted = collections.Counter(), collections.Counter()
    records: list = []

    class Catch(logging.Handler):
        def emit(self, record):
            records.append(record.getMessage())

    log = logging.getLogger("h7_refusal")
    log.setLevel(logging.DEBUG)
    log.addHandler(Catch())
    with zipfile.ZipFile(out_zip) as zf, zipfile.ZipFile(in_zip) as in_zf:
        at._sample_one_well(
            zf, {("f0", "0"): "a1_f0_0_cy5_labels.tif"}, {}, channels=["cy5"], picked_tps={"0"},
            per_channel=collections.defaultdict(list), attempted=attempted, decode_failed=decode_failed, cap=10,
            rng=random.Random(0), log=log, input_zf=in_zf,
            input_frames={("cy5", "f0", "0"): "a1_f0_0_cy5.tif"}, first_refusal=refusals)
    assert refusals["cy5"].startswith("a1_f0_0_cy5.tif is a color image (16 x 12, 3 planes that differ).")
    assert refusals["cy5"].endswith("(in a1.zip)")
    at._otsu_per_channel(["cy5"], {}, attempted, decode_failed, log, refusals)
    warning = next(m for m in records if "failed to decode" in m)
    assert "The first refusal: a1_f0_0_cy5.tif is a color image" in warning
    assert "(in a1.zip)" in warning
    assert "Check for corrupt *_out.zip members" not in warning
    reason = at.no_threshold_reason(has_control_wells=False, first_refusal=refusals["cy5"])
    assert "The first refusal: a1_f0_0_cy5.tif is a color image" in reason
    assert at.no_threshold_reason(has_control_wells=False).endswith("the per-well lines above for why.")


def test_tracking_reads_the_raw_frame_at_plane_one_and_refuses_a_label_stack(tmp_path):
    from pipeline import tracking

    archive = _zip(tmp_path / "A01.zip", {"raw.tif": _three_pages(), "grey.tif": _planar_grey(),
                                          "colour.tif": _planar_colour()})
    with zipfile.ZipFile(archive) as zf:
        # K0 made the reader return (frame, plane index); with no handling the plane is page 0
        frame, index = tracking._read_raw_plane(zf, "raw.tif", (H, W))
        _assert_plane_one(frame)
        assert frame.dtype == np.uint16 and index == 0
        assert np.unique(tracking._read_raw_plane(zf, "grey.tif", (H, W))[0]).tolist() == [40]
        with pytest.raises(tracking.FieldSkipped, match="is a color image"):
            tracking._read_raw_plane(zf, "colour.tif", (H, W))
        with pytest.raises(tracking.FieldSkipped, match=r"is \(12, 16\), the field's other frames are \(4, 4\)"):
            tracking._read_raw_plane(zf, "raw.tif", (4, 4))
        # labels keep their refusal: a stack of label planes is a volume run's output, not a frame to pick a page of
        with pytest.raises(tracking.FieldSkipped, match="raw.tif is not a 2-D image"):
            tracking._read_2d(zf, "raw.tif", (H, W))


def test_tracking_reads_a_plain_label_image_unchanged(tmp_path):
    from pipeline import tracking

    labels = np.arange(H * W, dtype=np.uint16).reshape(H, W)
    buf = io.BytesIO()
    tifffile.imwrite(buf, labels)
    archive = _zip(tmp_path / "A01_out.zip", {"l.tif": buf.getvalue()})
    with zipfile.ZipFile(archive) as zf:
        assert np.array_equal(tracking._read_2d(zf, "l.tif", (H, W)), labels)


# ---------------------------------------------------------------------------------------------------------------------
# Review
# ---------------------------------------------------------------------------------------------------------------------


def _data(**kw):
    base = dict(schema="well:fov:timepoint", separator="_", phase_token="")
    base.update(kw)
    return SimpleNamespace(**base)


def test_a_nanowell_crop_reads_the_owner_tile_at_plane_one(tmp_path, monkeypatch):
    from review.features.nanowell import image_compute

    archive = _zip(tmp_path / "A01.zip", {"tile.tif": _three_pages(), "colour.tif": _planar_colour()})
    monkeypatch.setattr(image_compute, "_member_for", lambda *a, **k: "tile.tif")
    with zipfile.ZipFile(archive) as zf:
        _assert_plane_one(image_compute._owner_tile(zf, [], _data(), "A01", "0h", "1", tifffile))
        monkeypatch.setattr(image_compute, "_member_for", lambda *a, **k: "colour.tif")
        assert image_compute._owner_tile(zf, [], _data(), "A01", "0h", "1", tifffile) is None   # refused, said in the log


def test_the_array_view_reads_a_tile_at_plane_one_and_its_size_from_the_page(tmp_path):
    from review.features.nanowell import full_montage_compute as fm

    archive = _zip(tmp_path / "A01.zip", {"t.tif": _three_pages(), "c.tif": _planar_grey()})
    store = fm.TileStore(SimpleNamespace(archive=archive, tiles=(), well="A01", timepoint="0h", channel=""),
                         data=SimpleNamespace(grids={}, z_block={}))
    _assert_plane_one(store._read(SimpleNamespace(member="t.tif")))
    assert fm._tile_shape(archive, "t.tif") == (H, W)
    assert fm._tile_shape(archive, "c.tif") == (H, W)          # (3, H) for a planar page read from `.shape`


def test_the_playground_reads_a_tile_at_plane_one_and_refuses_colour(tmp_path):
    from review.features.image_browser.playground import nanowell_compute as pg

    archive = _zip(tmp_path / "A01.zip", {"t.tif": _three_pages(), "c.tif": _planar_colour()})
    with zipfile.ZipFile(archive) as zf:
        tile = pg._read_member(zf, "t.tif")
        _assert_plane_one(tile)
        assert tile.dtype == np.float32
        with pytest.raises(ValueError, match="is a color image"):
            pg._read_member(zf, "c.tif")


def _smfish_members(tmp_path):
    """A LoG member and a label member of three pages each; only page 0 may count."""
    spots0 = np.zeros((H, W), np.float32)
    spots0[2:4, 2:4] = 9.0                                    # one hit, in nucleus 1
    spots1 = np.zeros((H, W), np.float32)
    spots1[8:10, 8:10] = 9.0                                  # a hit in nucleus 2, on page 1 only
    labels0 = np.zeros((H, W), np.uint16)
    labels0[2:6, 2:6] = 1
    labels0[8:12, 8:12] = 2
    labels1 = np.zeros((H, W), np.uint16)
    labels1[0:12, 0:16] = 7                                   # a different image on page 1
    sm, mk = io.BytesIO(), io.BytesIO()
    tifffile.imwrite(sm, np.stack([spots0, spots1, spots1]), photometric="minisblack")
    tifffile.imwrite(mk, np.stack([labels0, labels1, labels1]), photometric="minisblack")
    return spots0, labels0, sm.getvalue(), mk.getvalue()


def test_smfish_read_image_arrays_reads_plane_one_of_both_members(tmp_path, monkeypatch):
    from review.features.smfish import controller

    spots0, labels0, sm, mk = _smfish_members(tmp_path)
    members = {"sm": sm, "mk": mk}
    monkeypatch.setattr(controller, "read_member_bytes", lambda *, zip_path, member, logger: members[member])
    ref = lambda name: SimpleNamespace(zip_path=tmp_path / "A01.zip", zip_member=name)   # noqa: E731
    log_img, labels, sorted_vals = controller.read_image_arrays(ref("sm"), ref("mk"))
    assert log_img.shape == (H, W) and labels.shape == (H, W)
    assert np.array_equal(log_img, spots0)
    assert np.array_equal(labels, labels0)
    assert labels.dtype == np.uint16
    assert sorted_vals.tolist() == [0.0] * (int((labels0 > 0).sum()) - 4) + [9.0] * 4


def test_smfish_worker_counts_from_plane_one_of_both_members(tmp_path, monkeypatch):
    from review.features.smfish import worker

    _spots0, _labels0, sm, mk = _smfish_members(tmp_path)
    members = {"sm1": sm, "mk1": mk}
    ref = lambda name: SimpleNamespace(zip_path=tmp_path / "A01.zip", zip_member=name)   # noqa: E731
    monkeypatch.setattr(worker, "scan_well_zip", lambda **_kw: ({("1", "24h"): ref("sm1")}, {("1", "24h"): ref("mk1")}))
    monkeypatch.setattr(worker, "read_member_bytes", lambda *, zip_path, member, logger: members[member])
    counts = worker._process_well(well="A01", zip_path=tmp_path / "A01.zip", channel="w3cy5", threshold=5.0,
                                  classifier=None, fov_tp_extractor=None)
    tp = normalize_tp("24h")
    # page 0 holds the hit in nucleus 1 only; the labels of page 1 (one nucleus, 7) must not be the mask
    assert counts == {("A01", "1", tp, "1"): 4, ("A01", "1", tp, "2"): 0}


# ---------------------------------------------------------------------------------------------------------------------
# Tracking, through the call the app makes
# ---------------------------------------------------------------------------------------------------------------------


def _tracking_well(tmp_path, raw_bytes: bytes):
    """One field at one timepoint: a 2-D label member in the output archive, *raw_bytes* as its raw frame."""
    from pipeline import tracking

    labels = np.zeros((H, W), np.uint16)
    labels[2:6, 2:6] = 1
    buf = io.BytesIO()
    tifffile.imwrite(buf, labels)
    in_zip = _zip(tmp_path / "A01.zip", {"exp_DAPI_A01_1_T0.tif": raw_bytes})
    out_zip = _zip(tmp_path / "A01_out.zip", {"exp_DAPI_A01_1_T0_labels.tif": buf.getvalue()})
    frames = tracking.list_well_frames(in_zip, out_zip, schema="experiment:channel:well:fov:timepoint", sep="_",
                                       nuclear_token="DAPI")
    return tracking, in_zip, out_zip, frames


def test_read_field_stacks_reads_the_raw_frame_at_plane_one(tmp_path):
    tracking, in_zip, out_zip, frames = _tracking_well(tmp_path, _three_pages())
    stacks = tracking.read_field_stacks(in_zip, out_zip, frames, "1")
    assert stacks.images.shape == (1, H, W)
    assert np.unique(stacks.images).tolist() == [100]          # a refusal (pre-H7), 300 (max) or 200 (mean) differ
    assert stacks.labels.shape == (1, H, W)


def _z_and_channel_axes() -> bytes:
    buf = io.BytesIO()
    tifffile.imwrite(buf, np.zeros((2, 2, H, W), np.uint16), photometric="minisblack",
                     metadata={"axes": "ZCYX"})
    return buf.getvalue()


def test_a_file_the_reader_will_not_guess_at_skips_the_field_with_the_readers_reason(tmp_path):
    tracking, in_zip, out_zip, frames = _tracking_well(tmp_path, _z_and_channel_axes())
    with pytest.raises(tracking.FieldSkipped, match=r"exp_DAPI_A01_1_T0\.tif: This image has a Z axis and a channel axis"):
        tracking.read_field_stacks(in_zip, out_zip, frames, "1")
    with zipfile.ZipFile(in_zip) as zf:
        with pytest.raises(tracking.FieldSkipped, match="Z axis and a channel axis"):
            tracking._read_2d(zf, "exp_DAPI_A01_1_T0.tif", (H, W))


def test_the_end_of_run_pass_says_which_archive_held_the_colour_frame(tmp_path):
    """Through ``run_auto_threshold_pass``: every pair failed, and the closing sentence quotes the first refusal."""
    import logging

    from pipeline.auto_threshold_pass import run_auto_threshold_pass

    labels = np.zeros((H, W), np.uint16)
    labels[2:6, 2:6] = 1
    buf = io.BytesIO()
    tifffile.imwrite(buf, labels)
    out_dir, in_dir = tmp_path / "out", tmp_path / "in"
    out_dir.mkdir()
    in_dir.mkdir()
    _zip(out_dir / "A01_out.zip", {"exp_NIR_A01_1_0_labels.tif": buf.getvalue()})
    _zip(in_dir / "A01.zip", {"exp_cy5_A01_1_0.tif": _planar_colour()})
    args = SimpleNamespace(
        no_auto_threshold=False, nuclear_token="NIR", cytoplasm_token="", segmentation_method="stardist_nuclei",
        csv_prefix="measurements", filename_schema="experiment:channel:well:fov:timepoint", filename_sep="_",
        pos_control_well="", neg_control_well="", phase_token="cy5", input_dir=in_dir)
    messages: list[str] = []

    class Catch(logging.Handler):
        def emit(self, record):
            if record.levelno >= logging.WARNING:
                messages.append(record.getMessage())

    log = logging.getLogger("h7_pass")
    log.addHandler(Catch())
    run_auto_threshold_pass(args, out_dir, ["cy5"], log)
    closing = next(m for m in messages if "no threshold could be estimated" in m)
    assert "The first refusal: exp_cy5_A01_1_0.tif is a color image" in closing
    assert closing.endswith("(in A01.zip)")
