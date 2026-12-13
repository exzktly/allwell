"""R14: the ``stacks`` dataset of the every-page tour (``tests/_page_datasets.image_plate(planes=)``) is what it says.

The tour's Z stops are only as good as the files under them: a stack written without ``photometric="minisblack"``
is one colour page, and a dataset of those would tour a bar that says ``1 / 1`` or none at all. Each file is read back
with tifffile (never through the code under test), and the sidecar through the loader Review uses. Qt-free: it imports no Qt (``tests._page_datasets`` takes Qt and
``tests._screens`` only inside the functions that drive a window), so it runs where PySide6 is absent.
"""

from __future__ import annotations

import io
import json
import zipfile

import numpy as np
import pytest
import tifffile

from tests._page_datasets import DATASETS, STACK_PLANES, STACK_READOUT, build, image_plate

CENTRE = (32, 32)         # the centre of the 64 px field, inside the stack fixture's disc
CORNER = (0, 0)


def _member(root, name="exp_DAPI_A01_F001_0h.tif", archive="in/A01.zip") -> bytes:
    with zipfile.ZipFile(root / archive) as zf:
        return zf.read(name)


def _out_frame(root, name="exp_DAPI_A01_F001_0h_tophat.tif") -> np.ndarray:
    return tifffile.imread(io.BytesIO(_member(root, name, "out/A01_out.zip")))


def test_image_plate_with_planes_writes_stacks(tmp_path):
    from pipeline.zstack import page_count
    from review.domain.viewer_state import read_pipeline_info

    root = image_plate(tmp_path / "p", planes=11, handling="max")
    with tifffile.TiffFile(io.BytesIO(_member(root))) as tif:
        assert len(tif.pages) == 11, "not one colour page: the stack was written without photometric='minisblack'"
        assert tif.series[0].axes == "ZYX" and tuple(tif.series[0].shape) == (11, 64, 64)
        assert tif.pages[0].photometric.name == "MINISBLACK"
    stack = tifffile.imread(io.BytesIO(_member(root)))
    # Plane k holds 10 (k + 1) at the centre and k at the corner, so page 0, a projection and any plane all differ.
    assert [int(p[CENTRE]) for p in stack] == [10 * (k + 1) for k in range(11)]
    assert [int(p[CORNER]) for p in stack] == list(range(11))
    assert page_count(_member(root, "exp_GFP_A01_F001_0h.tif")) == 11
    info = read_pipeline_info(root / "out", check_parent=False)[3]
    assert info["z"]["handling"] == "max" and info["z"]["planes_total"] == 11
    assert info["z"]["plane_indices"] == list(range(11))


def test_the_default_plate_is_the_two_dimensional_one(tmp_path):
    root = image_plate(tmp_path / "p")
    assert tifffile.imread(io.BytesIO(_member(root))).shape == (64, 64)
    info = json.loads((root / "out" / "pipeline_info.json").read_text())
    assert "z" not in info and "smfish_tokens" not in info and "field_quality" not in info
    assert "gfp_smfish_count" not in (root / "out" / "measurements_A01.csv").read_text()
    assert not any(n.endswith("_smfish.tif") for n in zipfile.ZipFile(root / "out" / "A01_out.zip").namelist())


@pytest.mark.parametrize("handling, centre, corner", [
    ("max", 110, 10),                    # the last plane's values
    ("mean", 60, 5),                     # (10 + ... + 110) / 11 and (0 + ... + 10) / 11
    ("plane", 30, 2),                    # plane number 3
    ("best_focus", 50, 4),               # the plane the sidecar records (plane number 5)
])
def test_the_out_frames_are_the_reduction_the_handling_names(tmp_path, handling, centre, corner):
    root = image_plate(tmp_path / "p", planes=11, handling=handling)
    frame = _out_frame(root)
    assert frame.shape == (64, 64)
    assert (int(frame[CENTRE]), int(frame[CORNER])) == (centre, corner), handling
    info = json.loads((root / "out" / "pipeline_info.json").read_text())
    assert info["z"]["handling"] == handling
    if handling == "best_focus":
        assert info["field_quality"]["wells"]["A01"]["fields"] == [
            {"fov": "F001", "timepoint": "0h", "best_focus_plane_index": 4}]
    else:
        assert "field_quality" not in info
    if handling == "plane":
        assert info["z"]["plane_index"] == 2 and info["z"]["plane_indices"] == [2]


def test_the_stacks_dataset_is_toured_and_builds_a_stack_plate(tmp_path):
    assert "stacks" in DATASETS
    out, wells = build("stacks", tmp_path)
    assert wells == {"A01", "A02"} and out == tmp_path / "stacks" / "out"
    info = json.loads((out / "pipeline_info.json").read_text())
    assert info["z"]["planes_total"] == STACK_PLANES == 11
    assert STACK_READOUT == "2 / 11"


def test_a_three_plane_plate_is_three_pages_not_one_colour_image(tmp_path):
    """``tifffile`` stores a ``(3, H, W)`` array as one planar-RGB page unless told ``photometric="minisblack"``."""
    root = image_plate(tmp_path / "p", planes=3, handling="max")
    with tifffile.TiffFile(io.BytesIO(_member(root))) as tif:
        assert len(tif.pages) == 3 and tif.series[0].axes == "ZYX" and tif.pages[0].photometric.name == "MINISBLACK"


def test_a_grid_of_cells_with_no_image_identity_fails_the_dataset_that_built_it():
    from tests._page_datasets import assert_image_table_drew

    good = [[{"well": "A01", "chan": "NUC"}, {"well": "A01", "chan": "NUC+SEG"}]]
    assert_image_table_drew("cho", good, "Image Table: generated 2 of 2 cell(s).")
    empty = [[{"well": "", "chan": ""}, {"well": "", "chan": ""}]]
    with pytest.raises(AssertionError, match=r"cho: the Image Table grid has 2 of 2 cells with no well or channel"):
        assert_image_table_drew("cho", empty, "Image Table: generated 0 of 2 cell(s).")
    with pytest.raises(AssertionError, match=r"cho: the Image Table status reads"):
        assert_image_table_drew("cho", good, "Image Table: generated 1 of 2 cell(s).")
