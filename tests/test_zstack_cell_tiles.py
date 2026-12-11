"""R7: cell tiles (the Scatter popup's crop and the Cell Browser's thumbnails) are always the measured image.

No app is built. A five-plane member is served through the real decode door; plane *k* of it holds the disc value
``10 * (k + 1)``, so plane 3 (a best-focus field's recorded plane) reads 40 and the plane the shared Z view asks for
(plane 1) reads 20: a tile that read the shared view, or page 0 (10), cannot give 40.
"""
from __future__ import annotations

import io
import zipfile
from types import SimpleNamespace

import numpy as np
import pytest
import tifffile

from review.core.dataset_state import DatasetState
from review.core.image_view_state import ImageViewState
from review.data import frame_load
from review.data import image_discovery as D
from review.data.cell_crop import load_cell
from review.domain.z_view import ZView, tiles_note
from review.features.image_browser.cell_browser import controller as cb_controller
from review.features.image_browser.cell_browser import worker
from review.features.image_browser.cell_browser.collect import CellDescriptor

H, W = 40, 50
DISC = (slice(15, 22), slice(20, 28))
NUCLEUS = 7


def _member(tmp_path):
    stack = np.zeros((5, H, W), np.uint16)
    for k in range(5):
        stack[k][DISC] = 10 * (k + 1)
    buf = io.BytesIO()
    tifffile.imwrite(buf, stack, photometric="minisblack", metadata={"axes": "ZYX"})
    zp = tmp_path / "A01.zip"
    with zipfile.ZipFile(zp, "w", zipfile.ZIP_STORED) as zf:
        zf.writestr("A01_GFP_F001_0.tif", buf.getvalue())
    return D.ImgRef(zip_path=zp, zip_member="A01_GFP_F001_0.tif")


@pytest.fixture
def ctx(tmp_path, monkeypatch):
    D.invalidate_decode_cache()
    ref = _member(tmp_path)
    mask = np.zeros((H, W), np.int32)
    mask[DISC] = NUCLEUS
    monkeypatch.setattr(frame_load, "load_well_channel", lambda *_a, **_k: {("F001", "0"): ref})
    monkeypatch.setattr(frame_load, "load_mask_array", lambda *_a, **_k: mask)
    monkeypatch.setattr(worker, "load_mask_array", lambda *_a, **_k: mask)
    ds = DatasetState()
    ds.pipeline_info = {"z": {"handling": "best_focus", "planes_total": 5},
                        "field_quality": {"wells": {"A01": {"fields": [
                            {"fov": "F001", "timepoint": "0", "best_focus_plane_index": 3}]}}}}
    view = ImageViewState()
    view.set_z_view(ZView("plane", 1))          # the shared viewers look at plane 2; tiles must not follow
    yield SimpleNamespace(state=SimpleNamespace(dataset=ds, image_view=view))
    D.invalidate_decode_cache()


def test_load_cell_reads_the_measured_plane(ctx):
    crops = load_cell(ctx, well="A01", fov="F001", tp="0", nucleus_id=NUCLEUS, channels=["gfp"])
    crop = crops.crops["gfp"]
    assert crop.max() == 40.0              # plane 3's disc; the shared view's plane 1 would read 20, page 0 10
    assert float(crop[crop > 0].mean()) == 40.0
    assert ctx.state.image_view.z_view == ZView("plane", 1)


def test_the_cell_browser_reads_the_measured_plane(ctx):
    desc = CellDescriptor(well="A01", fov="F001", tp_token="0", timepoint_h=0.0, filename="f",
                          nucleus_id=str(NUCLEUS), row_idx=0, centroid_row=18.0, centroid_col=24.0)
    rgb = worker.compose_cell_rgb(ctx, desc, ["gfp"], False, {}, lut_by_channel={"gfp": (0.0, 255.0)})
    assert rgb is not None
    assert int(rgb.max()) == 40           # plane 1 would paint 20


@pytest.mark.parametrize("block, expected", [
    ({"handling": "max", "planes_total": 11, "plane_indices": list(range(11))},
     "Tiles show the measured image (max of 11 planes)."),
    ({"handling": "mean", "planes_total": 11, "plane_indices": [2, 4, 6]},
     "Tiles show the measured image (mean of 3 planes)."),
    ({"handling": "best_focus", "planes_total": 11},
     "Tiles show the measured image (each field's best-focus plane)."),
    ({"handling": "plane", "plane_index": 5, "planes_total": 11},
     "Tiles show the measured image (plane 6 of 11)."),
    ({"handling": None}, ""),
    (None, ""),
])
def test_tiles_note(block, expected):
    assert tiles_note(block) == expected


def test_the_cell_browser_count_line_carries_the_note_on_a_stack_only(ctx):
    ctx.state.dataset.pipeline_info["z"] = {"handling": "max", "planes_total": 11, "plane_indices": list(range(11))}
    assert cb_controller._tiles_note_line(ctx) == "\nTiles show the measured image (max of 11 planes)."
    ctx.state.dataset.pipeline_info["z"] = {"handling": None}
    assert cb_controller._tiles_note_line(ctx) == ""
