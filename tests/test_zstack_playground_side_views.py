"""Side views on the Playground, through the real tab builder (CLAUDE.md §7.6, §7.8).

``build_playground_tab`` builds the tab; a test ticks **Side views** the way a person does, clicks the image through the axes' own
transform, presses ``.`` and reads what the figure drew. The fixture is built so that right and wrong differ: plane *k*'s disc holds
``10 * (k + 1)`` over a ramp, and one bright voxel (1000) sits at row 2, column 2 on every plane, off the row the crosshair is put on, so a
*cut* and a *max* of the same field are different pictures, and a strip made by stretching the shown 2-D plane is none of them.
"""
from __future__ import annotations

import io
import json
import re
import types
import zipfile

import numpy as np
import pytest
import tifffile

pytest.importorskip("PySide6")

from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QHBoxLayout, QWidget

from review.core.dataset_state import DatasetState
from review.core.image_view_state import ImageViewState
from review.core.widget_registry import WidgetRegistry
from review.data import frame_load
from review.data import image_discovery as D
from review.domain import side_views as sv
from review.domain.viewer_state import read_pipeline_info
from review.features.image_browser.playground import _side_views as side
from review.features.image_browser.playground import controller as C
from review.features.image_browser.playground import tab_view as T
from review.features.image_browser.playground import zbar_view
from review.features.image_browser.playground.state import PlaygroundState
from ui import theme
from review.core.app_runtime import AppRuntime  # noqa: E402

H, W = 64, 64
DISC = (slice(20, 40), slice(20, 40))
DEPTH = 5


def _record(z_step, pixel=0.65) -> dict:
    return {"format_version": 1, "source_files": [], "tiles": [], "timepoints": {"0": {
        "pixel_size_um": {"x": pixel, "y": pixel}, "z_step_um": z_step, "z_step_acquired_um": z_step, "z_planes": DEPTH,
        "z_import": "kept", "z_plane_indices_kept": None, "z_step_reason": None if z_step else "not stated"}}}


def _stack() -> np.ndarray:
    ramp = np.tile(np.linspace(0, 30, W, dtype=np.float32), (H, 1))
    stack = np.zeros((DEPTH, H, W), np.uint16)
    for k in range(DEPTH):
        stack[k] = ramp
        stack[k][DISC] += 10 * (k + 1)
        stack[k][2, 2] = 1000
    return stack


class World:
    def __init__(self, qtbot, tmp_path, monkeypatch, *, z=None, record=0.2, depth=DEPTH, handling_volume=False):
        self.qtbot = qtbot
        self.stack = _stack()[:depth]
        buf = io.BytesIO()
        tifffile.imwrite(buf, self.stack, photometric="minisblack", metadata={"axes": "ZYX"})
        zp = tmp_path / "A01.zip"
        with zipfile.ZipFile(zp, "w", zipfile.ZIP_STORED) as zf:
            zf.writestr("A01_GFP_F001_0.tif", buf.getvalue())
        self.ref = D.ImgRef(zip_path=zp, zip_member="A01_GFP_F001_0.tif")
        monkeypatch.setattr(frame_load, "load_well_channel", lambda *_a, **_k: {("F001", "0"): self.ref})
        monkeypatch.setattr(T, "playground_repopulate_dropdowns", lambda *_a: None)
        z = z or {"handling": "plane", "planes_total": DEPTH, "plane_index": 1, "plane_indices": [1], "page0_wells": []}
        out = tmp_path / "out"
        out.mkdir(exist_ok=True)
        (out / "pipeline_info.json").write_text(json.dumps({"fluor_tokens": ["GFP"], "z": z}))
        win = types.SimpleNamespace()
        state = types.SimpleNamespace(playground=PlaygroundState(), dataset=DatasetState(), image_view=ImageViewState())
        self.ctx = ctx = types.SimpleNamespace(window=win, widgets=WidgetRegistry(), state=state,
                                               runtime=AppRuntime(store={}))
        win._ctx, win._app_state = ctx, state
        state.dataset.data_dir = tmp_path
        state.dataset.pipeline_info = read_pipeline_info(out, check_parent=False)[3]
        state.dataset.acquisition_record = _record(record) if record is not None else None
        self.frame = QWidget()
        QHBoxLayout(self.frame)
        self.frame.setStyleSheet(theme.qss())
        self.frame.resize(1100, 800)
        T.build_playground_tab(ctx, self.frame)
        self.frame.show()
        qtbot.addWidget(self.frame)
        st = state.playground
        st.well, st.channel, st.timepoint, st.fov = "A01", "GFP", "0", "F001"
        st.source = "raw"
        C.playground_on_change(ctx)

    @property
    def st(self):
        return self.ctx.state.playground

    @property
    def canvas(self):
        return self.ctx.widgets.get(side.CANVAS_KEY)

    def tick(self, on=True):
        box = self.ctx.widgets.get("_playground_side_cb")
        if box.isChecked() != on:
            box.click()
        self.qtbot.waitUntil(lambda: getattr(self.canvas, "_side_drawn", None) is not None
                             and self.canvas._side_drawn["xz"] is not None, timeout=10000)
        self.qtbot.wait(30)

    def click_image(self, x, y):
        px, py = self.canvas._side_drawn["xy"].transData.transform((x, y))
        QTest.mouseClick(self.canvas, Qt.LeftButton, Qt.NoModifier, QPoint(int(round(px)), int(round(self.canvas.height() - py))))
        self.qtbot.wait(30)

    @property
    def drawn(self):
        return self.canvas._side_drawn

    def text(self):
        return "\n".join(self.drawn["text"])

    def status(self):
        return self.ctx.window._playground_status.text()

    def expected_strip(self, plane_rows, lo=None, hi=None):
        from review.core.frame_render import lut_to_u8, tint_rgb

        arr = self.st.display_arr
        lo = float(arr.min()) if lo is None else lo
        hi = float(arr.max()) if hi is None else hi
        return tint_rgb(lut_to_u8(np.asarray(plane_rows, np.float32), lo, hi), (255, 255, 255))


@pytest.fixture
def world(qtbot, tmp_path, monkeypatch):
    D.invalidate_decode_cache()
    w = World(qtbot, tmp_path, monkeypatch)
    yield w
    from PySide6.QtWidgets import QApplication

    for r in (w.st.side_reader, w.st.side_corr_reader):
        if r is not None:
            r.wait()
    QApplication.processEvents()
    D.invalidate_decode_cache()


def test_side_views_off_is_the_blit_as_it_was(world):
    w = world
    assert not w.canvas.isVisible() and world.ctx.window._playground_image_canvas.isVisible()
    disp = w.ctx.window._playground_disp
    assert disp is not None and (disp["iw"], disp["ih"]) == (W, H), "the hover mapping of the blit is still set"
    assert getattr(w.canvas, "_side_drawn", None) is None, "nothing was drawn into the side canvas"


def test_ticking_swaps_the_image_for_the_figure_and_the_strips_are_the_cut_through_the_click(world):
    w = world
    w.tick()
    assert w.canvas.isVisible() and not w.ctx.window._playground_image_canvas.isVisible()
    assert w.ctx.window._playground_disp is None
    w.click_image(10, 30)                                   # a row the disc does not reach on the left, and not the bright voxel's row 2
    xz = np.asarray(w.drawn["xz"].images[0].get_array())
    assert xz.shape[:2] == (DEPTH, W)
    stack = w.stack
    assert np.array_equal(xz, w.expected_strip(stack[:, 30, :])), "the XZ strip is the plane stack's row 30, plane by plane"
    yz = np.asarray(w.drawn["yz"].images[0].get_array())
    assert np.array_equal(yz, w.expected_strip(stack[:, :, 10].T))
    # The bright voxel is on row 2: a cut at row 30 must not show it, a strip made of the shown plane repeated would not differ per plane.
    assert xz[:, 2, 0].max() < 255 and len({int(xz[k, 25, 0]) for k in range(DEPTH)}) == DEPTH
    assert w.status().splitlines()[1].startswith("Side views cut through x 11, y 31.")


def test_max_mode_is_chosen_in_the_combo_and_shows_the_brightest_value_over_the_region(world):
    w = world
    w.tick()
    w.click_image(10, 30)
    combo = w.ctx.widgets.get("_playground_side_mode_cb")
    assert [combo.itemText(i) for i in range(combo.count())] == ["Cut through the crosshair", "Max over the shown region"]
    combo.setCurrentIndex(1)
    w.qtbot.wait(50)
    xz = np.asarray(w.drawn["xz"].images[0].get_array())
    assert np.array_equal(xz, w.expected_strip(w.stack.max(axis=1))), "the max over every row, not the row of the crosshair"
    assert xz[0, 2, 0] == 255, "the bright voxel off the crosshair's row is in a max strip"
    assert w.status().splitlines()[1].startswith(f"Side views show the brightest value over x 1–{W}, y 1–{H}.")


def test_the_dot_key_steps_the_plane_line(world):
    w = world
    w.tick()
    top = w.drawn["xz"].get_ylim()[0]
    line = lambda: [float(l.get_ydata()[0]) for l in w.drawn["xz"].lines if len(set(l.get_ydata())) == 1 and len(set(l.get_xdata())) > 1][0]  # noqa: E731
    before = line()
    bar = w.ctx.widgets.get(zbar_view.BAR_KEY)
    w.frame.activateWindow()
    bar.setFocus()
    QTest.keyClick(bar, Qt.Key_Period)
    w.qtbot.waitUntil(lambda: abs(line() - before) > 1e-9, timeout=5000)
    assert line() == pytest.approx(before + top / DEPTH), "the plane line moved down one plane"


def test_the_stretch_is_printed_and_is_the_picture_s(world):
    w = world
    w.tick()
    match = re.search(r"Z stretched ×(\d+)", w.text())
    assert match, w.text()
    factor = int(match.group(1))
    thick = w.drawn["xz"].get_window_extent().height
    assert factor > 1 and thick / factor * factor >= 96 - 1 and thick / factor * (factor - 1) < 96
    assert "true: 0.2 µm per plane" in w.text()


def test_a_dataset_with_no_pixel_size_says_the_spacing_is_unknown(qtbot, tmp_path, monkeypatch):
    w = World(qtbot, tmp_path, monkeypatch, record=None)
    try:
        w.tick()
        # no record: neither the pixel size nor the Z step is stated, and the head names both
        assert re.search(r"^Pixel size and Z spacing unknown: planes drawn ×\d+$", w.text(), re.M), w.text()
        assert "µm" not in w.text() and "true scale" not in w.text()
    finally:
        w.st.side_reader.wait()


def test_a_dataset_with_a_pixel_size_and_no_z_step_says_only_the_spacing_is_unknown(qtbot, tmp_path, monkeypatch):
    """Wrong implementation: the Playground leaves the dataset's pixel size out of what it hands the figure, which then says both
    are unknown."""
    w = World(qtbot, tmp_path, monkeypatch, record=None)
    try:
        w.ctx.state.dataset.acquisition_record = _record(None)          # the pixel size is recorded, the Z step is not
        w.tick()
        assert re.search(r"^Z spacing unknown: planes drawn ×\d+$", w.text(), re.M), w.text()
    finally:
        w.st.side_reader.wait()


def test_the_live_segmentation_has_no_side_view_and_says_so(world):
    w = world
    w.st.seg_live = True
    w.tick()
    assert side.LIVE_NO_VOLUME in w.text() and sv.PHONE_NOTE not in w.text()
    w.st.seg_live = False
    C.playground_on_change(w.ctx)
    w.qtbot.wait(30)
    assert side.LIVE_NO_VOLUME not in w.text()


def _corrected_rows(w, rows_of):
    """The strip a person should see on the flat-field stage: ``correct_single_frame`` of *every* plane, then the row."""
    import process_microscopy as pm

    planes = np.stack([pm.correct_single_frame(p, flatfield_mode="gaussian") for p in w.stack])
    return rows_of(planes)


def test_on_a_corrected_stage_every_strip_plane_is_corrected_like_the_plane_shown(world):
    w = world
    w.st.source, w.st.flatfield_mode = "flatfield", "gaussian"
    w.tick()
    w.click_image(10, 30)
    xz = np.asarray(w.drawn["xz"].images[0].get_array())
    expected = w.expected_strip(_corrected_rows(w, lambda c: c[:, 30, :]))
    assert np.array_equal(xz, expected), "each plane's row is corrected with that plane's own estimate"
    raw = w.expected_strip(w.stack[:, 30, :])
    assert not np.array_equal(xz, raw), "the fixture's planes differ, so a raw strip is not the corrected one"
    assert sv.RAW_STRIPS not in w.text(), "nothing is substituted, so nothing is said"
    yz = np.asarray(w.drawn["yz"].images[0].get_array())
    assert np.array_equal(yz, w.expected_strip(_corrected_rows(w, lambda c: c[:, :, 10].T)))


def test_a_correction_that_cannot_be_laid_over_every_plane_says_the_strips_are_raw(world, monkeypatch):
    w = world
    w.st.source, w.st.flatfield_mode, w.st.background_well = "flatfield", "empty_well", "A01"
    monkeypatch.setattr(side, "_reference_fields_for", lambda *a, **k: C._RefFields("empty_well", "none", None, None, True, ""))
    monkeypatch.setattr(C, "_build_reference_then_render", lambda ctx, *a, **k: C._render(ctx, ctx.state.playground.raw_arr))
    w.tick()
    w.click_image(10, 30)
    xz = np.asarray(w.drawn["xz"].images[0].get_array())
    assert np.array_equal(xz, w.expected_strip(w.stack[:, 30, :]))
    assert sv.RAW_STRIPS in w.text()
    assert "applied to the plane shown only" not in w.text()


def test_changing_the_background_or_its_radius_recorrects_the_strips_held(world):
    import process_microscopy as pm

    w = world
    w.st.source, w.st.flatfield_mode, w.st.background_method, w.st.radius = "corrected", "gaussian", "top_hat", 5
    w.tick()
    w.click_image(10, 30)

    def expect(**kw):
        planes = np.stack([pm.correct_single_frame(p, flatfield_mode="gaussian", background_method="top_hat", **kw) for p in w.stack])
        return w.expected_strip(planes[:, 30, :])

    assert np.array_equal(np.asarray(w.drawn["xz"].images[0].get_array()), expect(radius=5))
    w.st.radius = 20
    C.playground_on_change(w.ctx)
    w.qtbot.waitUntil(lambda: w.drawn["xz"] is not None
                      and np.array_equal(np.asarray(w.drawn["xz"].images[0].get_array()), expect(radius=20)), timeout=10000)
    w.st.flatfield_mode = "none"
    C.playground_on_change(w.ctx)
    w.qtbot.waitUntil(lambda: w.drawn["xz"] is not None and np.array_equal(
        np.asarray(w.drawn["xz"].images[0].get_array()),
        w.expected_strip(np.stack([pm.correct_single_frame(p, background_method="top_hat", radius=20) for p in w.stack])[:, 30, :])),
        timeout=10000)


def test_a_rebuilt_reference_field_recorrects_the_strips(world):
    import process_microscopy as pm

    w = world
    w.st.source, w.st.flatfield_mode, w.st.background_well = "flatfield", "empty_well", "A01"
    key = ("ff", "A01", "gfp", "empty_well")

    def field(slope):
        return (1.0 + slope * np.linspace(-1, 1, W, dtype=np.float32))[None, :].repeat(H, 0)

    def expect(f):
        planes = np.stack([pm.correct_single_frame(p, flatfield_mode="empty_well", ff_field=f) for p in w.stack])
        return w.expected_strip(planes[:, 30, :])

    first, second = field(0.2), field(-0.3)
    w.st.store_reference(key, first)
    w.tick()
    w.click_image(10, 30)
    assert np.array_equal(np.asarray(w.drawn["xz"].images[0].get_array()), expect(first))
    w.st.store_reference(key, second)
    C.playground_on_change(w.ctx)
    w.qtbot.waitUntil(lambda: w.drawn["xz"] is not None
                      and np.array_equal(np.asarray(w.drawn["xz"].images[0].get_array()), expect(second)), timeout=10000)


def test_changing_the_correction_recorrects_the_strips(world):
    w = world
    w.st.source = "flatfield"
    w.st.flatfield_mode = "none"
    w.tick()
    w.click_image(10, 30)
    first = np.asarray(w.drawn["xz"].images[0].get_array()).copy()
    w.st.flatfield_mode = "gaussian"
    C.playground_on_change(w.ctx)
    w.qtbot.waitUntil(lambda: w.drawn["xz"] is not None
                      and not np.array_equal(np.asarray(w.drawn["xz"].images[0].get_array()), first), timeout=10000)
    assert np.array_equal(np.asarray(w.drawn["xz"].images[0].get_array()),
                          w.expected_strip(_corrected_rows(w, lambda c: c[:, 30, :])))


def test_a_projected_frame_has_no_plane_line_and_keeps_the_strips(world):
    from review.domain.z_view import ZView

    w = world
    w.tick()
    w.ctx.state.image_view.set_z_view(ZView("max"))
    w.qtbot.waitUntil(lambda: not re.search(r"plane \d", w.text()), timeout=5000)
    ys = [l for l in w.drawn["xz"].lines if len(set(l.get_ydata())) == 1 and len(set(l.get_xdata())) > 1]
    assert ys == [], "a projection is no one plane: no plane line"
    assert w.drawn["xz"].images[0].get_array().shape[0] == DEPTH


def test_a_loose_stack_with_no_stated_scale_prints_unknown_spacing(world, tmp_path):
    w = world
    path = tmp_path / "loose.tif"
    tifffile.imwrite(str(path), w.stack, photometric="minisblack", metadata={"axes": "ZYX"})
    C.playground_open_loose_image(w.ctx, str(path))
    w.tick()
    assert re.search(r"^Pixel size and Z spacing unknown: planes drawn ×\d+$", w.text(), re.M), (
        "a loose file is never drawn at a scale nobody stated, whatever the dataset says", w.text())
    assert "µm" not in w.text()


def test_an_unevenly_cut_dataset_shows_no_strips_and_says_why(qtbot, tmp_path, monkeypatch):
    rec = _record(0.2)
    rec["timepoints"]["0"]["z_plane_indices_kept"] = [2, 4, 7, 8, 9]
    w = World(qtbot, tmp_path, monkeypatch, z={"handling": "plane", "planes_total": 10, "plane_index": 4, "plane_indices": [2, 4, 7, 8, 9]})
    try:
        w.ctx.state.dataset.acquisition_record = rec
        C.playground_on_change(w.ctx)
        w.ctx.widgets.get("_playground_side_cb").click()
        w.qtbot.waitUntil(lambda: getattr(w.canvas, "_side_drawn", None) is not None, timeout=10000)
        assert w.drawn["xz"] is None
        assert w.status().splitlines()[1].startswith("Side views need evenly spaced planes")
    finally:
        if w.st.side_reader is not None:
            w.st.side_reader.wait()


def test_a_field_of_one_plane_has_the_box_greyed_with_the_bars_sentence(qtbot, tmp_path, monkeypatch):
    from review.core.z_bar_view import ONE_PLANE

    w = World(qtbot, tmp_path, monkeypatch, depth=1)
    box = w.ctx.widgets.get("_playground_side_cb")
    assert not box.isEnabled() and not box.isHidden()
    assert ONE_PLANE in (box.toolTip() or box.parentWidget().toolTip()), "the box says why it is greyed"


def test_a_2d_dataset_has_no_side_views_box(qtbot, tmp_path, monkeypatch):
    w = World(qtbot, tmp_path, monkeypatch, depth=1)
    w.ctx.state.playground.z_frame = zbar_view.PlaygroundZ(False, 0, w.ctx.state.image_view.z_view, None)
    side.sync(w.ctx)
    assert w.ctx.widgets.get("_playground_side_cb").isHidden()


def test_a_phone_draws_the_xz_strip_only_and_the_note_is_shown(world):
    w = world
    note = w.ctx.widgets.get(side.NOTE_KEY)
    from widgets import form_registry

    form_registry.custom_apply(note)(True)
    w.tick()
    assert w.drawn["xz"] is not None and w.drawn["yz"] is None
    assert note.text() == sv.PHONE_NOTE and not note.isHidden()
    form_registry.custom_apply(note)(False)
    assert note.isHidden()


def test_no_outline_is_drawn_in_a_strip_for_the_live_result(world):
    w = world
    w.st.seg_live = True
    w.tick()
    assert [c for c in w.drawn["xz"].collections] == [] and side.LIVE_NO_VOLUME in w.text()


# ── the correction's cost, its supersession and the stacks' lifetime ─────────────────────────────────────────────────

def _worker_gate(monkeypatch, request, hold_radius):
    """Patch ``correct_single_frame`` so a worker-thread call with *hold_radius* waits on the returned event; every worker-thread
    call's radius is recorded (the live frame's own correction, on the GUI thread, is neither held nor recorded)."""
    import threading

    import process_microscopy as pm

    real = pm.correct_single_frame
    gate, calls = threading.Event(), []

    def gated(plane, **kw):
        if threading.current_thread() is not threading.main_thread():
            calls.append(kw.get("radius"))
            if kw.get("radius") == hold_radius:
                gate.wait(10)
        return real(plane, **kw)

    monkeypatch.setattr(pm, "correct_single_frame", gated)
    request.addfinalizer(gate.set)                                   # a failing test never leaves a worker held past its teardown
    return gate, calls, real


def test_only_the_newest_correction_runs_and_a_superseded_one_stops_between_planes(world, monkeypatch, request):
    w = world
    gate, calls, real = _worker_gate(monkeypatch, request, hold_radius=5)
    w.st.source, w.st.flatfield_mode, w.st.background_method, w.st.radius = "corrected", "none", "top_hat", 5
    C.playground_on_change(w.ctx)
    w.ctx.widgets.get("_playground_side_cb").click()
    corr = side.corr_reader(w.ctx)
    w.qtbot.waitUntil(lambda: corr.started == 1 and calls == [5], timeout=10000)
    assert "\nCorrecting every plane of the stack for the side views…\n" in w.status(), "the strips' wait is said on the status line"
    for radius in (6, 7, 8):                                         # a slider dragged through three values while the first runs
        w.st.radius = radius
        C.playground_on_change(w.ctx)
    assert corr.started == 1, "nothing else starts while one correction runs: the newest waits behind it"
    gate.set()
    planes = np.stack([real(p, background_method="top_hat", radius=8) for p in w.stack])
    expect = w.expected_strip(planes[:, w.st.side_y if w.st.side_y is not None else H // 2, :])
    w.qtbot.waitUntil(lambda: w.drawn is not None and w.drawn["xz"] is not None
                      and np.array_equal(np.asarray(w.drawn["xz"].images[0].get_array()), expect), timeout=10000)
    assert corr.started == 2, "the first and the newest; the two in between never started"
    assert calls.count(5) == 1, "the superseded correction gave up after the plane it was on"
    assert 6 not in calls and 7 not in calls and calls.count(8) == DEPTH


def test_the_correcting_sentence_names_the_measured_cost_of_a_slow_mode_on_a_large_stack():
    voxels = 11 * 2048 * 2048
    assert side.correcting_sentence("none", "sliding_disk", voxels) == \
        "Correcting every plane of the stack for the side views (about 35 s)…"   # 0.81 s/Mvoxel x 46.1 Mvoxels = 37 s, to 5 s
    assert side.correcting_sentence("gaussian", "top_hat", voxels) == \
        "Correcting every plane of the stack for the side views (about 15 s)…"   # (0.22 + 0.072) x 46.1 = 13.5 s
    assert side.correcting_sentence("empty_well", "none", voxels) == "Correcting every plane of the stack for the side views…"
    assert side.correcting_sentence("gaussian", "none", DEPTH * H * W) == "Correcting every plane of the stack for the side views…"


def test_unticking_frees_the_raw_and_the_corrected_stacks(world):
    w = world
    w.st.source, w.st.flatfield_mode = "flatfield", "gaussian"
    w.tick()
    assert w.st.side_reader.held and w.st.side_corr_reader.held
    w.ctx.widgets.get("_playground_side_cb").click()
    w.qtbot.waitUntil(lambda: not w.st.side_views, timeout=5000)
    C.playground_on_change(w.ctx)
    assert not w.st.side_reader.held and not w.st.side_corr_reader.held, "neither stack is kept while the strips are not drawn"


def test_a_new_dataset_resets_the_side_views_box_and_mode():
    st = PlaygroundState()
    st.side_views, st.side_mode, st.side_centre = True, sv.MAX, (3.0, 4.0)
    generation = st.ref_generation
    st.clear_caches()
    assert (st.side_views, st.side_mode, st.side_centre) == (False, "cut", None)
    assert st.ref_generation == generation + 1, "a reference field filed later under the same key is a new one"


# ── the pointer: hover, click and drag ───────────────────────────────────────────────────────────────────────────────

def _screen(w, x, y):
    px, py = w.canvas._side_drawn["xy"].transData.transform((x, y))
    return QPoint(int(round(px)), int(round(w.canvas.height() - py)))


def test_hovering_the_image_with_side_views_on_shows_the_pixel_s_value(world):
    w = world
    w.tick()
    w.canvas._side_hover = None
    QTest.mouseMove(w.canvas, _screen(w, 2, 2))                      # the bright voxel: 1000 on every plane
    w.qtbot.waitUntil(lambda: w.canvas._side_hover is not None, timeout=5000)
    assert w.canvas._side_hover == C.pixel_text(w.st.display_arr, 2, 2)
    assert "1000" in w.canvas._side_hover.replace(",", "")


def test_a_drag_pans_the_region_and_a_click_still_moves_the_crosshair(world):
    w = world
    w.st.zoom = 4.0
    C.playground_on_change(w.ctx)
    w.tick()
    before = w.drawn["xy"].get_xlim()
    crosshair = (w.st.side_x, w.st.side_y)
    start, end = _screen(w, 32, 32), _screen(w, 28, 32)
    QTest.mousePress(w.canvas, Qt.LeftButton, Qt.NoModifier, start)
    QTest.mouseMove(w.canvas, end)
    QTest.mouseRelease(w.canvas, Qt.LeftButton, Qt.NoModifier, end)
    w.qtbot.wait(30)
    after = w.drawn["xy"].get_xlim()
    assert after[0] > before[0] and after[1] > before[1], "dragging left shows what lies to the right"
    assert (w.st.side_x, w.st.side_y) == crosshair, "a drag does not move the crosshair"
    w.click_image(30, 30)
    assert (w.st.side_x, w.st.side_y) == (30, 30) and w.st.side_centre is None, "a click moves it, and the region follows it again"


def test_a_drag_past_the_edge_stops_there_so_dragging_back_moves_the_region_at_once(world):
    """Panning past the image's edge holds the region at the edge; the next drag back must move it straight away, not first
    pay back the distance dragged beyond the edge (where the stored centre would otherwise have run off to)."""
    w = world
    w.st.zoom = 2.0
    C.playground_on_change(w.ctx)
    w.tick()
    h, wd = w.st.base_rgb.shape[:2]
    shown = int(round(wd / 2.0))
    start = _screen(w, 32, 32)
    far = QPoint(start.x() - 4 * w.canvas.width(), start.y())        # far to the left: the region runs to the right edge
    QTest.mousePress(w.canvas, Qt.LeftButton, Qt.NoModifier, start)
    QTest.mouseMove(w.canvas, far)
    QTest.mouseRelease(w.canvas, Qt.LeftButton, Qt.NoModifier, far)
    w.qtbot.wait(30)
    assert w.drawn["xy"].get_xlim()[1] >= wd - 0.5 - 1e-6, "the region reached the right edge"
    assert w.st.side_centre[0] == wd - shown / 2, "the stored centre stops where the region stops"
    at_edge = w.drawn["xy"].get_xlim()
    begin, back = _screen(w, wd - 10, 32), _screen(w, wd - 6, 32)   # four pixels back towards the left
    QTest.mousePress(w.canvas, Qt.LeftButton, Qt.NoModifier, begin)
    QTest.mouseMove(w.canvas, back)
    QTest.mouseRelease(w.canvas, Qt.LeftButton, Qt.NoModifier, back)
    w.qtbot.wait(30)
    after = w.drawn["xy"].get_xlim()
    assert after[0] < at_edge[0] - 2, f"dragging back moved the region at once: {at_edge} -> {after}"


def test_a_centre_kept_from_a_closer_zoom_moves_at_once_after_zooming_out(world):
    """A centre at the edge at zoom 2 lies beyond the edge at zoom 1.5; a drag after zooming out moves the region by the
    whole distance dragged, not by what is left after paying back the difference."""
    w = world
    h, wd = w.st.base_rgb.shape[:2]
    w.st.zoom, w.st.side_centre = 2.0, (wd - 16.0, 32.0)             # the right edge at zoom 2
    C.playground_on_change(w.ctx)
    w.st.zoom = 1.5
    C.playground_on_change(w.ctx)
    w.tick()
    at_edge = w.drawn["xy"].get_xlim()
    assert at_edge[1] >= wd - 0.5 - 1e-6
    begin, back = _screen(w, wd - 10, 32), _screen(w, wd - 6, 32)   # four pixels back towards the left
    QTest.mousePress(w.canvas, Qt.LeftButton, Qt.NoModifier, begin)
    QTest.mouseMove(w.canvas, back)
    QTest.mouseRelease(w.canvas, Qt.LeftButton, Qt.NoModifier, back)
    w.qtbot.wait(30)
    moved = at_edge[0] - w.drawn["xy"].get_xlim()[0]
    assert abs(moved - 4) <= 1, f"the region moved by the whole drag of 4 pixels, not {moved}"


def test_a_centre_is_held_where_the_region_can_centre_on_it():
    assert sv.clamp_centre(64, 64, 2.0, (-500.0, 900.0)) == (16.0, 48.0)
    assert sv.clamp_centre(64, 64, 2.0, (20.0, 30.0)) == (20.0, 30.0)
    assert sv.clamp_centre(64, 64, 1.0, (5.0, 60.0)) == (32.0, 32.0), "at zoom 1 the whole image shows: one centre"
    assert sv.clamp_centre(65, 64, 3.0, (0.0, 0.0)) == (11.0, 10.5), "an odd side: half of round(65 / 3) = 22"


def test_a_loose_stack_with_a_recorded_z_step_prints_the_step_when_the_pixel_size_is_not(world, tmp_path):
    w = world
    path = tmp_path / "loose_step.tif"
    from pipeline.zstack import write_stack

    write_stack(str(path), w.stack, z_step_um=0.5)                  # the step a stack written by All-Well records
    C.playground_open_loose_image(w.ctx, str(path))
    w.tick()
    # the step is a fact, so the head names what is missing (the pixel size) rather than denying the spacing printed under it
    assert "Pixel size unknown: planes drawn ×" in w.text() and "Z spacing unknown" not in w.text()
    assert "true: 0.5 µm per plane" in w.text()
