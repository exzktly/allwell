"""Cell tiles (the Scatter popup's crop and the Cell Browser's thumbnails) are always the measured image.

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
from review.domain.z_view import NO_FOCUS_RECORD, ZView, tiles_note
from review.features.image_browser.cell_browser import worker
from review.features.image_browser.cell_browser.collect import CellDescriptor
try:
    from tests.test_tracking_edited_cells_are_stated_on_image_pages import world  # noqa: E402,F401
except ImportError:
    # The Cell Browser page fixture lives with the Tracking feature's tests, which a build without that feature deletes
    # (tests/test_track_feature_removable.py runs this file in such a build); the tests that need the page then skip.
    @pytest.fixture
    def world():
        pytest.skip("the Tracking feature is not in this build: the Cell Browser page fixture is one of its tests")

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
    features = SimpleNamespace(service=lambda *_a, **_k: None, query=lambda *_a, default=None, **_k: default)
    yield SimpleNamespace(state=SimpleNamespace(dataset=ds, image_view=view), features=features)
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
     "Tiles show the measured image (mean of 3 of 11 planes)."),
    ({"handling": "best_focus", "planes_total": 11},
     "Tiles show the measured image (each field's best-focus plane)."),
    ({"handling": "plane", "plane_index": 5, "planes_total": 11},
     "Tiles show the measured image (plane 6 of 11)."),
    ({"handling": "max", "planes_total": 11, "plane_indices": [2, 3, 4, 5, 6, 7, 8]},
     "Tiles show the measured image (max of planes 3 to 9 of 11)."),
    ({"handling": "max", "planes_total": 11, "plane_indices": [4]},
     "Tiles show the measured image (max of plane 5 of 11)."),
    ({"handling": "max"}, "Tiles show the measured image."),         # a block with no count: never a bare "(max)"
    ({"handling": "mean", "plane_indices": None, "planes_total": None}, "Tiles show the measured image."),
    ({"handling": None}, ""),
    (None, ""),
    # Wells kept from a run that read page 0 were measured on plane 1; a note that ignores page0_wells fails these.
    ({"handling": None, "page0_wells": ["A01", "A02"]},
     "Tiles show plane 1 of each stack (measured by an earlier version)."),
    ({"handling": "max", "planes_total": 11, "plane_indices": list(range(11)), "page0_wells": ["A01", "B02"]},
     "Tiles show the measured image (max of 11 planes); 2 wells on plane 1 (earlier version)."),
    ({"handling": "best_focus", "planes_total": 11, "page0_wells": ["A01"]},
     "Tiles show the measured image (each field's best-focus plane); 1 well on plane 1 (earlier version)."),
])
def test_tiles_note(block, expected):
    assert tiles_note(block, wells=["A01", "A02", "B02"]) == expected


def test_the_plane_1_count_is_the_wells_with_results_not_every_name_the_block_lists():
    block = {"handling": "max", "planes_total": 11, "plane_indices": list(range(11)), "page0_wells": ["A01", "B02", "Z99"]}
    assert tiles_note(block, wells=["A01", "B02", "C03"]).endswith("; 2 wells on plane 1 (earlier version).")
    assert tiles_note(block, wells=["C03"]) == "Tiles show the measured image (max of 11 planes)."


def test_a_best_focus_field_with_no_record_is_named_not_called_a_missing_image(ctx):
    ctx.state.dataset.pipeline_info["field_quality"] = {"wells": {}}
    crops = load_cell(ctx, well="A01", fov="F001", tp="0", nucleus_id=NUCLEUS, channels=["gfp"])
    assert crops.missing == {"gfp": NO_FOCUS_RECORD}


def test_the_popup_crop_is_the_measured_plane_whatever_the_shared_view(ctx, qtbot, monkeypatch):
    """Drives ``CellViewer.reload`` itself (the call that passes the view), the off-thread hop run inline."""
    from core import worker_bridge
    from review.core import cell_viewer_view as cv

    monkeypatch.setattr(worker_bridge, "run_off_thread",
                        lambda fn, on_done, on_failed=None, **_k: on_done(fn()))
    monkeypatch.setattr(cv, "popup_channels", lambda _ctx: ["gfp"])
    viewer = cv.CellViewer(None, ctx, is_current=lambda _v: True)
    qtbot.addWidget(viewer)
    viewer.address = SimpleNamespace(well="A01", fov="F001", tp="0", nucleus_id=NUCLEUS)
    viewer.reload()
    crop = viewer._crops.crops["gfp"]
    assert float(crop.max()) == 40.0        # the shared view says plane 1 (20)


def test_the_real_cell_browser_page_prints_the_note_under_its_count(qtbot, world):
    from tests.test_tracking_edited_cells_are_stated_on_image_pages import _count_label, _page

    ctx = _page(qtbot, world, "Cell Browser")
    ctx.state.dataset.pipeline_info["z"] = {"handling": "max", "planes_total": 11, "plane_indices": list(range(11))}
    assert _count_label(ctx) == "Showing 1 / 1 cells\nTiles show the measured image (max of 11 planes)."
    ctx.state.dataset.pipeline_info["z"] = {"handling": None}
    assert _count_label(ctx) == "Showing 1 / 1 cells"


def _blank_gallery(qtbot, world):
    """The real Cell Browser page over a best-focus dataset with no field record, one cell of A01, first page loaded."""
    from review.features.image_browser.cell_browser import controller as C
    from tests.test_tracking_edited_cells_are_stated_on_image_pages import _page

    ctx = _page(qtbot, world, "Cell Browser")
    ctx.state.dataset.pipeline_info["z"] = {"handling": "best_focus", "planes_total": 5}
    ctx.state.dataset.pipeline_info["field_quality"] = {"wells": {}}
    st = ctx.runtime.cell_browser.state
    st.cells = [CellDescriptor(well="A01", fov="001", tp_token="00h00m", timepoint_h=0.0, filename="f",
                               nucleus_id="2", row_idx=0, centroid_row=None, centroid_col=None)]
    st.n_matched, st.loaded, st.unshown = 1, 0, {}
    st.channels_on = [c.lower() for c in ctx.state.channel.fluor_channels][:1]
    ctx.runtime.cell_browser.gen = ctx.runtime.cell_browser.gen or 0
    C.load_next_page(ctx)
    qtbot.waitUntil(lambda: not st.loading_page, timeout=10000)
    return ctx, st, ctx.widgets.get("_cell_browser_count_label")


BLANK_LABEL = ("Showing 1 / 1 cells\n"
               "Tiles show the measured image (each field's best-focus plane).\n"
               "1 tile not shown: No best-focus plane is recorded for this field.")


def test_a_blank_tile_is_explained_under_the_count_by_the_real_loader(qtbot, world):
    """A best-focus dataset with no field record: the real page's loader draws nothing, and the label says why."""
    _ctx, _st, label = _blank_gallery(qtbot, world)
    assert label.text() == BLANK_LABEL


def test_redrawing_outlines_does_not_count_the_blank_tile_twice(qtbot, world, monkeypatch):
    from review.features.image_browser.cell_browser import controller as C

    ctx, st, label = _blank_gallery(qtbot, world)
    cells = list(st.cells)
    monkeypatch.setattr(C, "collect_cells", lambda *_a, **_k: list(cells))     # the gallery is hand-built: collect what it holds
    C.redraw_outlines(ctx, "A01")
    qtbot.waitUntil(lambda: not st.loading_page, timeout=10000)
    assert label.text() == BLANK_LABEL


def test_generating_again_does_not_count_the_blank_tiles_twice(qtbot, world, monkeypatch):
    from review.features.image_browser.cell_browser import controller as C

    ctx, st, label = _blank_gallery(qtbot, world)
    cells = list(st.cells)
    monkeypatch.setattr(C, "collect_cells", lambda *_a, **_k: list(cells))     # the page's pickers start empty
    C.apply_filters(ctx)
    qtbot.waitUntil(lambda: not st.loading_page and st.loaded > 0, timeout=10000)
    first = dict(st.unshown)
    assert first and sum(first.values()) == st.loaded       # every tile of the page is blank, and counted once
    C.apply_filters(ctx)
    qtbot.waitUntil(lambda: not st.loading_page and st.loaded > 0, timeout=10000)
    assert st.unshown == first


def test_the_popup_refusal_reads_as_one_sentence(ctx, qtbot, monkeypatch):
    from core import worker_bridge
    from review.core import cell_viewer_view as cv

    ctx.state.dataset.pipeline_info["field_quality"] = {"wells": {}}
    monkeypatch.setattr(worker_bridge, "run_off_thread",
                        lambda fn, on_done, on_failed=None, **_k: on_done(fn()))
    monkeypatch.setattr(cv, "popup_channels", lambda _ctx: ["gfp"])
    viewer = cv.CellViewer(None, ctx, is_current=lambda _v: True)
    qtbot.addWidget(viewer)
    viewer.address = SimpleNamespace(well="A01", fov="F001", tp="0", nucleus_id=NUCLEUS)
    viewer.reload()
    assert viewer._img_label.text() == "No channel could be shown — no best-focus plane is recorded for this field."


def _popup(ctx, qtbot, monkeypatch):
    from core import worker_bridge
    from review.core import cell_viewer_view as cv

    monkeypatch.setattr(worker_bridge, "run_off_thread",
                        lambda fn, on_done, on_failed=None, **_k: on_done(fn()))
    monkeypatch.setattr(cv, "popup_channels", lambda _ctx: ["gfp"])
    viewer = cv.CellViewer(None, ctx, is_current=lambda _v: True)
    qtbot.addWidget(viewer)
    viewer.address = SimpleNamespace(well="A01", fov="F001", tp="0", nucleus_id=NUCLEUS)
    viewer.reload()
    return viewer


def test_the_popup_says_as_measured(ctx, qtbot, monkeypatch):
    """Best focus: the chip names this field's plane (index 3 is plane 4 of 5), not just the run's handling, on a line of its own."""
    viewer = _popup(ctx, qtbot, monkeypatch)
    lines = viewer._brightness.sentence().split("\n")
    assert lines[0] == "As measured \u00b7 best-focus plane 4 of 5"
    assert lines[1].startswith("Brightness:")


def test_the_popup_chip_follows_the_fields_own_plane(ctx, qtbot, monkeypatch):
    ctx.state.dataset.pipeline_info["field_quality"]["wells"]["A01"]["fields"][0]["best_focus_plane_index"] = 1
    viewer = _popup(ctx, qtbot, monkeypatch)
    assert viewer._brightness.sentence().split("\n")[0] == "As measured \u00b7 best-focus plane 2 of 5"


def test_the_popup_chip_for_a_projection_run(ctx, qtbot, monkeypatch):
    ctx.state.dataset.pipeline_info = {"z": {"handling": "max", "planes_total": 5, "plane_indices": [0, 1, 2, 3, 4]}}
    viewer = _popup(ctx, qtbot, monkeypatch)
    assert viewer._brightness.sentence().split("\n")[0] == "As measured \u00b7 max of 5 planes"


def test_the_popup_chip_for_a_stack_from_before_the_z_work(ctx, qtbot, monkeypatch):
    """No ``z`` block and a 5-plane member: it was measured on plane 1, and the popup says so."""
    from review.data import dataset_dims

    ctx.state.dataset.pipeline_info = {"z": {"handling": None}}      # the shape read_pipeline_info always yields
    monkeypatch.setattr(dataset_dims, "dataset_has_stacks", lambda _ctx: True)      # the fake ctx lists no wells to count
    viewer = _popup(ctx, qtbot, monkeypatch)
    assert viewer._brightness.sentence().split("\n")[0] == "As measured \u00b7 plane 1 of 5"


def test_the_popup_of_a_2d_dataset_has_no_chip(ctx, qtbot, monkeypatch):
    from review.data import dataset_dims

    ctx.state.dataset.pipeline_info = {"z": {"handling": None}}
    monkeypatch.setattr(dataset_dims, "dataset_has_stacks", lambda _ctx: False)
    reads = frame_load.load_well_channel
    scans = []
    monkeypatch.setattr(frame_load, "load_well_channel", lambda *a, **k: scans.append(1) or reads(*a, **k))
    viewer = _popup(ctx, qtbot, monkeypatch)
    assert viewer._chips == {}
    assert scans == [1]                     # load_cell's own read of the one channel; the chip added none
    assert viewer._brightness.sentence().startswith("Brightness:")


def test_the_popup_chip_of_a_subset_cut_stack_names_the_acquisitions_plane(ctx, qtbot, monkeypatch):
    """The file holds source planes 4 to 8 of 11; the field's recorded plane is acquisition index 5, so the chip reads plane 6 of
    11 (without the numbering it reads "plane 6 of 5")."""
    from review.data import dataset_dims

    ctx.state.dataset.pipeline_info = {"z": {"handling": "best_focus"},
                                       "field_quality": {"wells": {"A01": {"fields": [
                                           {"fov": "F001", "timepoint": "0", "best_focus_plane_index": 5}]}}}}
    monkeypatch.setattr(dataset_dims, "source_planes", lambda _ctx: ((3, 4, 5, 6, 7), 11))
    viewer = _popup(ctx, qtbot, monkeypatch)
    assert viewer._brightness.sentence().split("\n")[0] == "As measured \u00b7 best-focus plane 6 of 11"


def test_the_popup_chip_of_the_phase_channel_names_its_own_plane(ctx, qtbot, monkeypatch):
    """Phase is drawn on one plane under a max run (``phase_plane_index``), which the chip names for that channel."""
    ctx.state.dataset.pipeline_info = {"phase_token": "GFP",
                                       "z": {"handling": "max", "planes_total": 5, "plane_indices": [0, 1, 2, 3, 4]},
                                       "field_quality": {"wells": {"A01": {"fields": [
                                           {"fov": "F001", "timepoint": "0", "phase_plane_index": 2}]}}}}
    viewer = _popup(ctx, qtbot, monkeypatch)
    assert viewer._brightness.sentence().split("\n")[0] == "Plane 3 of 5 \u00b7 phase channel's best-focus plane"
