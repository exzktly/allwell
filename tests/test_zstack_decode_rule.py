"""One "colour or stack" rule: Review decodes a stack to the plane the pipeline measures.

Fixtures are written with ``photometric='minisblack'`` (tifffile otherwise stores a
3- or 4-plane array as one planar-RGB page) and page *k* holds the constant
``100 * (k + 1)``, so page 0, the mean, the maximum and a strip all differ.
"""
from __future__ import annotations

import zipfile

import numpy as np
import pytest
import tifffile

from pipeline.io import ColourImageError, colour_or_stack, first_2d_plane, load_2d_gray_with_ceiling
from review.data import image_discovery as D

H, W = 12, 16


def _stack(depth: int) -> np.ndarray:
    return np.stack([np.full((H, W), 100 * (k + 1), dtype=np.uint16) for k in range(depth)])


def _write_stack(path, depth: int):
    tifffile.imwrite(path, _stack(depth), photometric="minisblack", metadata={"axes": "ZYX"})
    return path


def _planar_rgb(path, differing: bool):
    rgb = np.zeros((3, H, W), dtype=np.uint16)
    rgb[0] = 100
    rgb[1] = 200 if differing else 100
    rgb[2] = 300 if differing else 100
    tifffile.imwrite(path, rgb, photometric="rgb", planarconfig="separate")
    return path


def _decode(ref, greyscale=True):
    D.invalidate_decode_cache()
    return D.open_imgref_as_array(ref, greyscale=greyscale)


@pytest.mark.parametrize("depth", [2, 3, 4, 5, 11])
def test_review_decodes_a_stack_to_the_measured_plane(tmp_path, depth):
    p = _write_stack(tmp_path / "A01_GFP_A01_1_1.tif", depth)
    out = _decode(D.ImgRef(disk_path=p))
    assert out.shape == (H, W)
    assert float(out.max()) == 100.0 and float(out.min()) == 100.0


@pytest.mark.parametrize("depth", [2, 3, 4, 5, 11])
def test_review_and_pipeline_read_the_same_plane(tmp_path, depth):
    p = _write_stack(tmp_path / "A01_GFP_A01_1_1.tif", depth)
    measured = load_2d_gray_with_ceiling(p)[0]
    assert float(measured.max()) == 100.0
    loose = _decode(D.ImgRef(disk_path=p))
    assert np.array_equal(loose, measured)
    z = tmp_path / "A01.zip"
    with zipfile.ZipFile(z, "w") as zf:
        zf.write(p, "A01_GFP_A01_1_1.tif")
    member = _decode(D.ImgRef(zip_path=z, zip_member="A01_GFP_A01_1_1.tif"))
    assert np.array_equal(member, measured)


def test_a_planar_rgb_page_is_still_colour(tmp_path):
    p = _planar_rgb(tmp_path / "A01_GFP_A01_1_1.tif", differing=True)
    with tifffile.TiffFile(p) as t:
        assert t.series[0].axes == "SYX" and len(t.pages) == 1
    out = _decode(D.ImgRef(disk_path=p), greyscale=False)
    assert out.shape == (H, W, 3)
    assert [int(out[0, 0, c]) for c in range(3)] == [100, 200, 300]
    with pytest.raises(ColourImageError):
        load_2d_gray_with_ceiling(p)


def test_an_rgb_page_with_equal_channels_is_still_grey(tmp_path):
    p = _planar_rgb(tmp_path / "A01_GFP_A01_1_1.tif", differing=False)
    measured = load_2d_gray_with_ceiling(p)[0]
    assert measured.shape == (H, W) and float(measured.max()) == 100.0
    assert float(_decode(D.ImgRef(disk_path=p)).max()) == 100.0


def test_two_extra_axes_are_refused(tmp_path):
    p = tmp_path / "A01_GFP_A01_1_1.tif"
    arr = np.zeros((2, 3, H, W), dtype=np.uint16)
    tifffile.imwrite(p, arr, photometric="minisblack", metadata={"axes": "CZYX"})
    assert _decode(D.ImgRef(disk_path=p)) is None
    with pytest.raises(ValueError, match="more than one axis besides Y and X \\(axes CZYX\\)"):
        colour_or_stack(arr, "CZYX")


def test_a_colour_axis_longer_than_four_is_refused():
    with pytest.raises(ValueError, match="Cannot tell a 3-plane stack from a color image. Re-convert this dataset."):
        colour_or_stack(np.zeros((H, W, 5)), "YXS")


def test_colour_or_stack_reads_the_metadata_first():
    arr = np.arange(3 * H * W).reshape(3, H, W)
    assert colour_or_stack(arr, "ZYX")[0] == "stack"
    kind, out = colour_or_stack(arr, "SYX")
    assert kind == "colour" and out.shape == (H, W, 3)
    assert np.array_equal(out[..., 1], arr[1])


def test_no_axes_keeps_todays_shape_rule():
    plane = np.arange(H * W).reshape(H, W)
    assert np.array_equal(first_2d_plane(plane), plane)
    grey_rgb = np.repeat(plane[..., None], 3, axis=2)
    assert np.array_equal(first_2d_plane(grey_rgb), plane)
    with pytest.raises(ColourImageError):
        first_2d_plane(np.stack([plane, plane + 1, plane + 2], axis=2))
    # (3, H, W) without axes is a stack on today's rule: page 0.
    stack = np.stack([plane, plane + 1, plane + 2])
    assert np.array_equal(first_2d_plane(stack), plane)
