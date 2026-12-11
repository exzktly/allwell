"""A planar colour page is never measured at one channel, and an ambiguous stack write fails the suite.

tifffile stores a ``(3, H, W)`` or ``(4, H, W)`` array as ONE planar-RGB page unless ``photometric`` is
passed, so a reader that goes by shape alone measures such a page at its red plane. These tests pin the
readers the run and Review use for one frame, the auto-threshold pass's reader in particular, and the
``pyproject.toml`` filter that makes every ambiguous write in a test an error. Every fixture here states
its photometric.
"""
from __future__ import annotations

import collections
import io
import logging
import random
import zipfile

import numpy as np
import pytest
import tifffile

from pipeline.auto_threshold import _read_one_plane, _sample_one_well
from pipeline.empty_well import _load_image_source
from pipeline.io import ColourImageError, load_2d_gray_with_ceiling
from review.data.auto_threshold import _open_image_at
from review.data.image_discovery import ImgRef

SIZE = 48


def _tif(arr: np.ndarray, **kw) -> bytes:
    buf = io.BytesIO()
    tifffile.imwrite(buf, arr, **kw)
    return buf.getvalue()


def _labels() -> np.ndarray:
    labels = np.zeros((SIZE, SIZE), dtype=np.uint16)
    labels[10:20, 10:20] = 1
    return labels


def _planes(red: int, green: int, blue: int) -> np.ndarray:
    """A (3, H, W) array whose cell holds one value per plane; background 0."""
    cell = _labels() > 0
    out = np.zeros((3, SIZE, SIZE), dtype=np.uint16)
    for i, value in enumerate((red, green, blue)):
        out[i][cell] = value
    return out


def _planar_colour() -> bytes:
    return _tif(_planes(7, 500, 90), photometric="rgb", planarconfig="separate")


def _planar_grey() -> bytes:
    return _tif(_planes(40, 40, 40), photometric="rgb", planarconfig="separate")


def _three_pages() -> bytes:
    return _tif(_planes(10, 50, 90), photometric="minisblack")


def _sample(tmp_path, labels_bytes: bytes, tophat_bytes: bytes):
    path = tmp_path / "a1_out.zip"
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("a1_f0_0_cy5_labels.tif", labels_bytes)
        zf.writestr("a1_f0_0_cy5_tophat.tif", tophat_bytes)
    per_channel = collections.defaultdict(list)
    attempted = collections.Counter()
    decode_failed = collections.Counter()
    with zipfile.ZipFile(path) as zf:
        _sample_one_well(
            zf,
            {("f0", "0"): "a1_f0_0_cy5_labels.tif"},
            {("cy5", "f0", "0"): "a1_f0_0_cy5_tophat.tif"},
            channels=["cy5"], picked_tps={"0"}, per_channel=per_channel,
            attempted=attempted, decode_failed=decode_failed, cap=100,
            rng=random.Random(0), log=logging.getLogger("zstack_h8"))
    return per_channel, attempted, decode_failed


def test_an_ambiguous_tiff_write_fails_the_suite():
    """pyproject.toml's filterwarnings turns tifffile's planar-RGB default into an error.

    If a later tifffile stops warning because it now writes such arrays as pages, replace this test by one
    asserting ``len(TiffFile(...).pages) == 3`` for the default write.
    """
    raised = False
    try:
        tifffile.imwrite(io.BytesIO(), np.zeros((3, 8, 8), np.uint16))
    except DeprecationWarning:
        raised = True
    assert raised, "pyproject.toml's filterwarnings no longer turns tifffile's planar-RGB default into an error"


def test_auto_threshold_refuses_a_planar_colour_page(tmp_path):
    per_channel, attempted, decode_failed = _sample(tmp_path, _tif(_labels()), _planar_colour())
    # the red plane would give [7.0, 0.0]; the refusal gives nothing and counts it
    assert per_channel["cy5"] == []
    assert attempted["cy5"] == 1
    assert decode_failed["cy5"] == 1


def test_auto_threshold_refuses_a_planar_colour_label_member(tmp_path):
    tophat = np.zeros((SIZE, SIZE), dtype=np.uint16)
    tophat[10:20, 10:20] = 40
    colour_labels = _tif(_planes(1, 2, 3), photometric="rgb", planarconfig="separate")
    per_channel, _attempted, decode_failed = _sample(tmp_path, colour_labels, _tif(tophat))
    assert per_channel["cy5"] == []
    assert decode_failed["cy5"] == 1


def test_auto_threshold_reads_a_grey_planar_page_as_its_grey_plane(tmp_path):
    per_channel, _attempted, decode_failed = _sample(tmp_path, _tif(_labels()), _planar_grey())
    assert per_channel["cy5"] == [40.0, 0.0]
    assert decode_failed["cy5"] == 0


def test_auto_threshold_still_reads_plane_one_of_a_three_plane_stack(tmp_path):
    per_channel, _attempted, decode_failed = _sample(tmp_path, _tif(_labels()), _three_pages())
    # page 0 = 10; treating every (3, H, W) as colour would refuse it, a max would give 90
    assert per_channel["cy5"] == [10.0, 0.0]
    assert decode_failed["cy5"] == 0


def _write_file(tmp_path, data: bytes):
    path = tmp_path / "frame.tif"
    path.write_bytes(data)
    return path


def _zip_member(tmp_path, data: bytes):
    path = tmp_path / "w.zip"
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("frame.tif", data)
    return (path, "frame.tif")


def _via_load_2d_gray(tmp_path, data):
    try:
        return load_2d_gray_with_ceiling(_write_file(tmp_path, data))[0]
    except ColourImageError:
        return "refused"


def _via_empty_well(tmp_path, data):
    arr = _load_image_source(_zip_member(tmp_path, data))
    return "refused" if arr is None else arr


def _via_review(tmp_path, data):
    arr = _open_image_at(ImgRef(disk_path=_write_file(tmp_path, data)))
    return "refused" if arr is None else arr


def _via_auto_threshold(tmp_path, data):
    try:
        return _read_one_plane(data, "frame.tif")
    except ColourImageError:
        return "refused"


READERS = {
    "load_2d_gray_with_ceiling": _via_load_2d_gray,
    "empty_well._load_image_source": _via_empty_well,
    "review auto_threshold._open_image_at": _via_review,
    "auto_threshold._read_one_plane": _via_auto_threshold,
}


@pytest.mark.parametrize("reader", list(READERS))
def test_no_reader_measures_the_red_plane(reader, tmp_path):
    assert READERS[reader](tmp_path, _planar_colour()) == "refused"


@pytest.mark.parametrize("reader", list(READERS))
def test_every_reader_reads_a_grey_planar_page_as_its_grey_plane(reader, tmp_path):
    arr = READERS[reader](tmp_path, _planar_grey())
    assert not isinstance(arr, str)
    assert np.array_equal(np.asarray(arr), _planes(40, 40, 40)[0].astype(np.asarray(arr).dtype))
