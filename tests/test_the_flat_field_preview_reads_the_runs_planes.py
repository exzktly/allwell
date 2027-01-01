"""The flat-field preview of a stack that was cut to some planes, where only the acquisition record says which planes the
files hold: the field the window builds on its worker and the one the report builds on the calling thread
(``flatfield_field_for``) are the same, and are the estimate of the planes the run read.

Slow lane — this constructs a real ``ReviewApp``."""

from __future__ import annotations

import io
import json
import zipfile

import numpy as np
import pytest
import tifffile

from pipeline.flatfield import estimate_basic_flatfield
from tests.fixtures.mini_dataset import build_mini_dataset
from util.acquisition_record import new_record, new_timepoint, write_record

pytestmark = pytest.mark.slow

#: The acquisition planes (from 0, of 12) the five pages of every file hold.
KEPT = (2, 4, 6, 8, 10)
#: A different picture on every page.
PAGES = np.stack([np.full((24, 32), 200 + 100 * k) + (7 - k) ** 2 * np.arange(32) for k in range(5)]).astype(np.uint16)


def _plate(root, z_block):
    out = build_mini_dataset(root / "out")
    info = json.loads((out / "pipeline_info.json").read_text())
    info["z"] = z_block
    info["qc_options"] = {"flatfield": "empty_well", "background_well": "H12"}
    (out / "pipeline_info.json").write_text(json.dumps(info))
    (root / "in").mkdir()
    data = io.BytesIO()
    tifffile.imwrite(data, PAGES, photometric="minisblack", metadata={"axes": "ZYX"})
    with zipfile.ZipFile(root / "in" / "H12.zip", "w") as zf:
        zf.writestr("H12_gfp_F001_0h.tif", data.getvalue())
    record = new_record()
    timepoint = new_timepoint()
    timepoint.update(z_planes=12, z_plane_indices_kept=list(KEPT), z_import="kept")
    timepoint["tile_size_px"] = {"x": 32, "y": 24}
    record["timepoints"]["0h"] = timepoint
    record["tiles"].append({"well": "H12", "field": "F001", "timepoint": "0h", "mosaic_xy_px": [0, 0],
                            "stage_xy_um": None})
    write_record(root, record)
    return root


@pytest.mark.parametrize(("z_block", "pages"), [
    ({"handling": "plane", "plane_index": 4}, [1]),
    ({"handling": "plane", "plane_index": 8}, [3]),
    ({"handling": "max", "range_index": [4, 8]}, [1, 2, 3]),
    ({"handling": "max", "range_index": [4, 10], "step_every": 2}, [1, 3]),
], ids=["a plane", "a plane past the file's pages", "a range", "a stride of a range"])
def test_the_window_and_the_report_build_the_same_field(viewer_app, qtbot, tmp_path, z_block, pages):
    from review.features.image_browser.review_image import collect

    viewer_app._load_path(_plate(tmp_path / "plate", {**z_block, "planes_total": 12}))
    ctx = viewer_app._ctx
    landed = []

    field, pending = collect.flatfield_field_async(ctx, "GFP", None, "0h", "A01", lambda: landed.append(1))
    assert (field, pending) == (None, True), "the window builds the field on a worker"
    qtbot.waitUntil(lambda: bool(landed), timeout=20000)
    window, _pending = collect.flatfield_field_async(ctx, "GFP", None, "0h", "A01", lambda: None)
    ctx.state.review_image.flatfield_field_cache.clear()
    report = collect.flatfield_field_for(ctx, "GFP", None, "0h", "A01")

    wanted = estimate_basic_flatfield([PAGES[pages].max(axis=0).astype(np.float32)])
    assert np.array_equal(report, wanted)
    assert window is not None, viewer_app._status_lbl.text()
    assert np.array_equal(window, wanted)
