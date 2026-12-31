"""The Playground's Z bar under its canvas, and what the tab does with a plane or projection the run did not measure.

The user's ruling: the live correction and the live segmentation run on the shown frame, and the status
says so. The controller functions are driven through a light ``ctx`` (playground state, dataset state, the shared image-view
state and a widget registry) with the frame read through the real decode door from a real zip member; the bar's own tests
build the real tab through ``build_playground_tab``.

Dataset fixture: five planes, plane *k*'s disc holds ``10 * (k + 1)`` on a ramp background, plus one bright pixel so the
auto LUT leaves the disc dark. The run measured plane 2 (index 1, a ``plane`` run) or the max (50), so the measured frame,
page 0 and each other plane are different numbers.
"""
from __future__ import annotations

import io
import json
import types
import zipfile

import numpy as np
import pytest
import tifffile

from review.core.dataset_state import DatasetState
from review.core.image_view_state import ImageViewState
from review.core.widget_registry import WidgetRegistry
from review.data import image_discovery as D
from review.domain.viewer_state import read_pipeline_info
from review.domain.z_view import ZRead, ZView
from review.features.image_browser.playground import controller as C
from review.features.image_browser.playground import zbar_view
from review.features.image_browser.playground.state import PlaygroundState
from review.data import frame_load
from review.core.app_runtime import AppRuntime  # noqa: E402

H, W = 64, 64
DISC = (slice(20, 40), slice(20, 40))
PLANE_2 = ZView("plane", 1)
PLANE_4 = ZView("plane", 3)


@pytest.fixture
def ctx(monkeypatch, tmp_path):
    c = types.SimpleNamespace(
        window=types.SimpleNamespace(),
        state=types.SimpleNamespace(playground=PlaygroundState(), dataset=DatasetState(), image_view=ImageViewState()),
        runtime=AppRuntime(store={}),
        widgets=WidgetRegistry(),
    )
    c.state.dataset.data_dir = tmp_path
    c.statuses, c.drawn = [], []
    monkeypatch.setattr(C, "_set_status", lambda win, text: c.statuses.append(text))
    monkeypatch.setattr(C, "_set_count", lambda win, text: None)
    monkeypatch.setattr(C, "render_playground_display", lambda win: None)
    real_build = C.build_playground_rgb

    def spy(arr, mask, **kw):
        c.drawn.append(np.array(arr))
        return real_build(arr, mask, **kw)

    monkeypatch.setattr(C, "build_playground_rgb", spy)
    monkeypatch.setattr(C, "_load_mask_array", lambda *_a, **_k: None)
    D.invalidate_decode_cache()
    yield c
    D.invalidate_decode_cache()


def _member(tmp_path):
    ramp = np.tile(np.linspace(0, 30, W, dtype=np.float32), (H, 1))
    stack = np.zeros((5, H, W), np.uint16)
    for k in range(5):
        stack[k] = ramp
        stack[k][DISC] += 10 * (k + 1)
        stack[k][2, 2] = 1000
    buf = io.BytesIO()
    tifffile.imwrite(buf, stack, photometric="minisblack", metadata={"axes": "ZYX"})
    zp = tmp_path / "A01.zip"
    with zipfile.ZipFile(zp, "w", zipfile.ZIP_STORED) as zf:
        zf.writestr("A01_GFP_F001_0.tif", buf.getvalue())
    return D.ImgRef(zip_path=zp, zip_member="A01_GFP_F001_0.tif"), stack


def _dataset(ctx, tmp_path, monkeypatch, z=None):
    ref, stack = _member(tmp_path)
    monkeypatch.setattr(frame_load, "load_well_channel", lambda *_a, **_k: {("F001", "0"): ref})
    z = z or {"handling": "max", "planes_total": 5, "plane_indices": [0, 1, 2, 3, 4]}
    out = tmp_path / "out"
    out.mkdir(exist_ok=True)
    (out / "pipeline_info.json").write_text(json.dumps({"fluor_tokens": ["GFP"], "z": z}))
    ctx.state.dataset.pipeline_info = read_pipeline_info(out, check_parent=False)[3]
    st = ctx.state.playground
    st.well, st.channel, st.timepoint, st.fov = "A01", "GFP", "0", "F001"
    st.source = "raw"
    return stack


def _disc_value(arr):
    ramp = np.tile(np.linspace(0, 30, W, dtype=np.float32), (H, 1))
    return float(np.round((arr - ramp)[30, 30]))


def _bar(ctx, qapp, planes=5):
    from PySide6.QtWidgets import QWidget

    host = QWidget()
    bar = zbar_view.create_bar(ctx, host)
    ctx.state.image_view.add_z_view_listener(lambda _v: C.playground_on_change(ctx))
    bar._host = host
    bar.set_planes(planes)
    return bar


# ── the bar, built by the real tab ───────────────────────────────────────────

def test_the_bar_sits_under_the_canvas(qapp, monkeypatch):
    from PySide6.QtWidgets import QHBoxLayout, QWidget

    from review.features.image_browser.playground import tab_view as T
    from ui import theme

    monkeypatch.setattr(T, "playground_repopulate_dropdowns", lambda *_a: None)
    monkeypatch.setattr(T, "render_playground_display", lambda *_a: None)
    win = types.SimpleNamespace(_app_state=types.SimpleNamespace(playground=PlaygroundState(), dataset=DatasetState(), image_view=ImageViewState()))
    ctx = types.SimpleNamespace(window=win, widgets=WidgetRegistry(), state=win._app_state)
    win._ctx = ctx
    frame = QWidget()
    QHBoxLayout(frame)
    frame.setStyleSheet(theme.qss())
    T.build_playground_tab(ctx, frame)
    bar = ctx.widgets.get(zbar_view.BAR_KEY)
    column = bar.parentWidget().layout()
    assert column.indexOf(win._playground_image_canvas) == 0
    assert column.indexOf(ctx.widgets.get('_playground_side_canvas')._scroll_host) == 1      # the side views' canvas takes the image's place, hidden
    assert column.indexOf(bar) == 2
    assert bar.isHidden()                                   # no frame: nothing to step
    assert ctx.widgets.get_or_none(zbar_view.PHONE_SHOW_KEY) is not None


# ── a step shows that plane ──────────────────────────────────────────────────

def test_a_step_shows_that_plane(ctx, tmp_path, monkeypatch, qapp):
    _dataset(ctx, tmp_path, monkeypatch)
    C.playground_on_change(ctx)
    assert _disc_value(ctx.drawn[-1]) == 50.0               # as measured: the max
    bar = _bar(ctx, qapp)
    bar._step_if_usable(1)                                  # the '.' key: from plane 1 of an As-measured view, to plane 2
    bar.flush()
    assert ctx.state.image_view.z_view == ZView("plane", 1)
    assert _disc_value(ctx.drawn[-1]) == 20.0               # plane 2 of 5 (index 1), not the measured max (50) or page 0 (10)
    bar._step_if_usable(1)
    bar.flush()
    assert _disc_value(ctx.drawn[-1]) == 30.0


def test_the_status_says_it_tunes_on_the_shown_frame(ctx, tmp_path, monkeypatch):
    _dataset(ctx, tmp_path, monkeypatch)
    C.playground_on_change(ctx)
    assert "Tuning" not in ctx.statuses[-1]
    ctx.state.image_view.set_z_view(ZView("plane", 5 - 3))
    C.playground_on_change(ctx)
    assert "Tuning on plane 3 of 5; the run measured on max projection." in ctx.statuses[-1]


# ── the frame key carries the view ───────────────────────────────────────────

def test_the_frame_key_carries_the_view(ctx, tmp_path, monkeypatch):
    _dataset(ctx, tmp_path, monkeypatch)
    ctx.state.image_view.set_z_view(PLANE_2)
    _raw, _label, key_2 = C._resolve_frame(ctx)
    ctx.state.image_view.set_z_view(PLANE_4)
    _raw, _label, key_4 = C._resolve_frame(ctx)
    assert key_2 == ("A01", "GFP", "0", "F001", ZRead("plane", 1))
    assert key_4 == ("A01", "GFP", "0", "F001", ZRead("plane", 3))


def test_a_live_segmentation_of_one_plane_is_stale_on_another(ctx, tmp_path, monkeypatch):
    _dataset(ctx, tmp_path, monkeypatch)
    ctx.state.image_view.set_z_view(PLANE_2)
    C.playground_on_change(ctx)
    st = ctx.state.playground
    st.seg_live, st.seg_labels, st.seg_key = True, np.ones((H, W), np.int32), C._seg_key(ctx)
    assert not C._seg_is_stale(ctx), "the labels were computed for this very frame"
    ctx.state.image_view.set_z_view(PLANE_4)
    C.playground_on_change(ctx)
    assert C._seg_is_stale(ctx), "plane 2's segmentation is being served for plane 4"


# ── a loose stack ────────────────────────────────────────────────────────────

def _loose(tmp_path):
    path = tmp_path / "stack.tif"
    stack = np.stack([np.full((32, 32), v, np.uint16) for v in (1, 5, 3)])
    tifffile.imwrite(path, stack, photometric="minisblack", metadata={"axes": "ZYX"})
    return path


def test_a_loose_stack_cannot_be_as_measured(ctx, tmp_path, qapp):
    from PySide6.QtWidgets import QScrollArea, QVBoxLayout, QWidget, QLabel

    host = QWidget()
    lay = QVBoxLayout(host)
    canvas = QScrollArea(host)
    label = QLabel(canvas)
    canvas.setWidget(label)
    lay.addWidget(canvas)
    bar = zbar_view.create_bar(ctx, host)
    zbar_view.attach(ctx, bar, lay, canvas, label)
    ctx.state.playground.loose_image_path = str(_loose(tmp_path))
    C.playground_on_change(ctx)
    assert float(ctx.drawn[-1][0, 0]) == 5.0                # As measured is the max projection (page 0 reads 1)
    assert _key(ctx) == ("loose", str(_loose(tmp_path)), ZRead("max"))
    item = bar.show_combo.model().item(0)
    assert not item.isEnabled()
    from PySide6.QtCore import Qt
    assert bar.show_combo.itemData(0, Qt.ToolTipRole) == "A loose file has no run; it opens as its max projection."
    chip = ctx.widgets.get(zbar_view.CHIP_KEY)
    assert chip._label.text() == "Max of 3 planes · loose file, not measured"
    ctx.state.image_view.set_z_view(ZView("plane", 2))
    C.playground_on_change(ctx)
    assert float(ctx.drawn[-1][0, 0]) == 3.0
    assert "Tuning on plane 3 of 3; a loose file has no run." in ctx.statuses[-1]


def _key(ctx):
    return C._resolve_frame(ctx)[2]


# ── the pipeline mask ────────────────────────────────────────────────────────

def test_the_pipeline_mask_is_dashed_off_measured(ctx, tmp_path, monkeypatch):
    from review.core.frame_render import boundary_mask
    from ui.dash_mask import look_only_dash_mask

    _dataset(ctx, tmp_path, monkeypatch)
    mask = np.zeros((H, W), np.int32)
    mask[DISC] = 1
    monkeypatch.setattr(C, "_load_mask_array", lambda *_a, **_k: mask)
    boundary = boundary_mask(mask, (H, W))
    dash = look_only_dash_mask(H, W)
    st = ctx.state.playground

    def painted():
        st.show_overlay = True
        C.playground_on_change(ctx)
        with_outline = np.array(st.base_rgb)
        st.show_overlay = False
        C.playground_on_change(ctx)
        plain = np.array(st.base_rgb)
        st.show_overlay = True
        return (with_outline != plain).any(axis=2)

    solid = painted()
    assert int(solid.sum()) == int(boundary.sum()) == 76
    assert (solid == boundary).all()
    ctx.state.image_view.set_z_view(PLANE_2)
    dashed = painted()
    assert 0 < int(dashed.sum()) < int(boundary.sum())
    assert (dashed == (boundary & dash)).all()


# ── the correction runs on the shown frame ─────────────────────────────

def test_correction_applies_to_a_plane(ctx, tmp_path, monkeypatch):
    _dataset(ctx, tmp_path, monkeypatch, z={"handling": "plane", "plane_index": 1, "planes_total": 5})
    st = ctx.state.playground
    st.source, st.background_method, st.radius = "corrected", "sliding_disk", 5
    C.playground_on_change(ctx)
    measured = ctx.drawn[-1]
    assert _disc_value(st.raw_arr) == 20.0                  # the run's own plane (index 1)
    ctx.state.image_view.set_z_view(PLANE_4)
    C.playground_on_change(ctx)
    corrected_4 = ctx.drawn[-1]
    assert _disc_value(st.raw_arr) == 40.0
    assert not np.array_equal(corrected_4, st.raw_arr), "plane 4 was not corrected"
    assert not np.array_equal(corrected_4, measured), "the measured frame's correction was served"
    assert "Tuning on plane 4 of 5; the run measured on plane 2." in ctx.statuses[-1]


# ── a cut dataset: the bar steps the file's pages, the run recorded the acquisition's index ───────────────────────────

def _write_cut_record(root, kept, total):
    from util.acquisition_record import new_record, new_timepoint, write_record

    record = new_record(source_files=["a.czi"])
    meta = new_timepoint()
    meta.update(z_planes=total, z_import="kept", z_plane_indices_kept=list(kept))
    record["timepoints"]["0h"] = meta
    record["tiles"].append({"well": "A01", "field": "f0", "timepoint": "0h", "mosaic_xy_px": None,
                            "stage_xy_um": None, "source_file": "a.czi"})
    (root / "in").mkdir(exist_ok=True)
    write_record(root, record)
    return record


def _with_dataset_and_bar(ctx, tmp_path, monkeypatch, qapp, z, field_plane=None):
    from PySide6.QtWidgets import QLabel

    record = _write_cut_record(tmp_path, kept=range(2, 7), total=11)  # the file's five pages are source planes 3 to 7 of 11
    _dataset(ctx, tmp_path, monkeypatch, z=z)
    ctx.state.dataset.acquisition_record = record                    # the loaded copy begin_load keeps, which Review reads
    if field_plane is not None:
        info = ctx.state.dataset.pipeline_info
        info["field_quality"] = {"wells": {"A01": {"fields": [
            {"fov": "F001", "timepoint": "0", "best_focus_plane_index": field_plane}]}}}
    bar = _bar(ctx, qapp, planes=5)
    ctx.state.image_view._z_view_listeners.clear()
    label = QLabel()
    label.show()
    bar._label = label
    ctx.state.image_view.add_z_view_listener(zbar_view.z_view_listener(ctx, label, C.playground_on_change))
    return bar


@pytest.mark.parametrize("z, field_plane", [
    ({"handling": "plane", "plane_index": 4, "planes_total": 11}, None),
    ({"handling": "best_focus", "planes_total": 11}, 4),
], ids=["plane run", "best-focus run"])
def test_a_cut_dataset_opens_on_the_page_the_run_measured(ctx, tmp_path, monkeypatch, qapp, qtbot, z, field_plane):
    bar = _with_dataset_and_bar(ctx, tmp_path, monkeypatch, qapp, z, field_plane)
    C.playground_on_change(ctx)
    assert _disc_value(ctx.drawn[-1]) == 30.0               # acquisition plane 5 is the file's third page
    assert bar.scrubber.readout.text() == "5 / 11", "the readout names the acquisition's plane 5, not 7 / 11"
    bar._step_if_usable(1)
    bar.flush()
    qtbot.waitUntil(lambda: not ctx.state.playground.z_bridges and _disc_value(ctx.drawn[-1]) == 40.0, timeout=5000)
    assert bar.scrubber.readout.text() == "6 / 11"
    assert ctx.state.image_view.z_view == ZView("plane", 3)


def test_a_measured_index_is_never_pointed_past_the_file():
    from review.data.dataset_dims import measured_page

    assert measured_page(4, 5, (3, 4, 5, 6, 7)) == 2
    assert measured_page(9, 5, (3, 4, 5, 6, 7)) is None       # a plane the cut file does not hold
    assert measured_page(9, 5, None) is None                  # an index past the file
    assert measured_page(3, 5, None) == 3
    assert measured_page(None, 5, None) is None


# ── a dataset swap with a plane chosen ───────────────────────────────────────

def test_a_dataset_swap_reads_as_measured_in_the_bar_and_the_image(ctx, tmp_path, monkeypatch, qapp):
    _dataset(ctx, tmp_path, monkeypatch)
    bar = _bar(ctx, qapp)
    ctx.state.image_view.set_z_view(PLANE_4)
    assert bar.view() == PLANE_4 and _disc_value(ctx.drawn[-1]) == 40.0
    ctx.state.image_view.reset_for_new_dataset()            # the swap resets the view without announcing it
    ctx.state.playground.clear_caches()
    D.invalidate_decode_cache()
    C.playground_on_change(ctx)
    assert bar.view() == ZView.MEASURED
    assert bar.show_combo.currentText() == "As measured"
    assert _disc_value(ctx.drawn[-1]) == 50.0               # the max the run measured, not plane 4


def test_a_dataset_swap_onto_a_one_plane_field_reads_as_measured(ctx, tmp_path, monkeypatch, qapp):
    from review.core.z_bar_view import ONE_PLANE

    _dataset(ctx, tmp_path, monkeypatch)
    bar = _bar(ctx, qapp)
    ctx.state.image_view.set_z_view(PLANE_4)
    ctx.state.image_view.reset_for_new_dataset()
    ctx.state.playground.clear_caches()
    D.invalidate_decode_cache()
    flat = tmp_path / "flat"
    flat.mkdir()
    ref, _stack = _member(flat)
    buf = io.BytesIO()
    tifffile.imwrite(buf, np.full((H, W), 7, np.uint16))
    with zipfile.ZipFile(flat / "A01.zip", "w") as zf:
        zf.writestr("A01_GFP_F001_0.tif", buf.getvalue())
    ref = D.ImgRef(zip_path=flat / "A01.zip", zip_member="A01_GFP_F001_0.tif")
    monkeypatch.setattr(frame_load, "load_well_channel", lambda *_a, **_k: {("F001", "0"): ref})
    C.playground_on_change(ctx)
    assert bar.unavailable_reason() == ONE_PLANE
    assert bar.view() == ZView.MEASURED, "a bar that was not told stays on plane 4 beside an image that is measured"


# ── a step decodes off the UI thread ─────────────────────────────────────────

def test_a_step_decodes_off_the_ui_thread_and_the_last_plane_wins(ctx, tmp_path, monkeypatch, qapp, qtbot):
    import threading

    bar = _with_dataset_and_bar(ctx, tmp_path, monkeypatch, qapp, {"handling": "max", "planes_total": 5,
                                                                      "plane_indices": [0, 1, 2, 3, 4]})
    C.playground_on_change(ctx)
    ctx.state.playground.z_warm.clear()
    threads = []
    # The decode every frame read reaches (frame_load -> image_discovery), not ImageRepository.array, which the
    # Playground's redraw does not call: a spy there would miss a decode on the UI thread.
    real = D._preview_open_imgref_as_array

    def spy(*args, **kwargs):
        threads.append(threading.current_thread() is threading.main_thread())
        return real(*args, **kwargs)

    monkeypatch.setattr(D, "_preview_open_imgref_as_array", spy)
    D.invalidate_decode_cache()
    ctx.drawn.clear()
    bar.set_view(PLANE_2)
    bar.set_view(PLANE_4)                                    # asked before plane 2 has landed
    qtbot.waitUntil(lambda: not ctx.state.playground.z_bridges and len(ctx.drawn) >= 1, timeout=5000)
    assert threads and not any(threads), "a step decoded on the calling thread"
    assert [_disc_value(a) for a in ctx.drawn] == [40.0], "plane 2's frame was drawn after plane 4 was asked for"
