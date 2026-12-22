"""The 3-D view through the real Segmentation panel builder, with no OpenGL (the suite's offscreen platform has none).

The page is ``tests/test_side_views_page.py``'s whole-volume world: a five-plane field whose label volume holds cell 1 (a disc on
planes 2 to 4, the one cell the run's CSV lists, so the one included) and cell 2 (a corner block on planes 1 and 2, in no CSV
row, so excluded). The *3-D view* button is pressed as a person presses it. Under offscreen the real graphics check runs in its
child process and finds no context, so the window shows the fallback page and vispy is never imported.

The drawing path past a passing check is driven here with a recording canvas standing in for vispy's (vispy is not in the test
stack): what reaches it — the shrunk image, the surfaces of the included cells, the recolour on a focus — is what these tests
read. The real canvas is the GL lane's (``tests/test_view_3d_gl.py``).
"""

from __future__ import annotations

import sys

import numpy as np
import pytest

pytest.importorskip("PySide6")

from PySide6.QtWidgets import QApplication

from review.features.view_3d import probe_compute as pc
from tests.test_side_views_page import _join_reads, _until, volume_world  # noqa: F401  (the fixture)
from tests.test_zstack_segmentation import H5, W5, _World

BUTTON = "_review_image_3d_btn"
NOTE = "_review_image_3d_note"


def _btn(w):
    return w.ctx.widgets.get(BUTTON)


def _window(w):
    return w.ctx.state.view_3d.window


class _Canvas:
    """Records what the window hands the canvas (the vispy canvas's own methods, by name)."""

    def __init__(self):
        self.native = None
        self.data = None
        self.kwargs = None
        self.recoloured = []
        self.scales = []
        self.shows = []
        self.resets = self.fits = 0
        self.closed = False

    def set_data(self, prepared, **kw):
        self.data, self.kwargs = prepared, kw

    def recolour(self, focused):
        self.recoloured.append(focused)

    def set_scale(self, scale):
        self.scales.append(scale)

    def set_show(self, show):
        self.shows.append(show)

    def reset_view(self):
        self.resets += 1

    def fit_view(self):
        self.fits += 1

    def clear(self):
        pass

    def close(self):
        self.closed = True


def _passing(max_3d=2048, renderer="Test GPU"):
    return pc.GlVerdict(True, pc.OK, "", "4.5", renderer, max_3d, pc.is_software(renderer), "{}", {})


def _open_with_canvas(w, verdict, override=None):
    """Open the window with *verdict* already known and a recording canvas in place of vispy's; wait for the field to land."""
    st = w.ctx.state.view_3d
    st.verdict = verdict
    st.max_3d_override = override
    canvas = _Canvas()
    from review.features.view_3d import window_view

    real = window_view.View3dWindow._ensure_canvas

    def fake(self):
        if self.canvas is None:
            self.canvas = canvas

    window_view.View3dWindow._ensure_canvas = fake
    try:
        _btn(w).click()
        _until(w, lambda: canvas.data is not None, "the field was read, prepared and handed to the canvas")
    finally:
        window_view.View3dWindow._ensure_canvas = real
    return canvas


@pytest.fixture(autouse=True)
def _close_windows():
    yield
    for top in QApplication.topLevelWidgets():
        if type(top).__name__ == "View3dWindow":
            top.close()


def test_the_button_is_on_the_tool_row_for_a_stack_and_absent_for_2d_images(qtbot, tmp_path, volume_world):
    w = volume_world
    assert _btn(w).isVisibleTo(w.window) and _btn(w).isEnabled()
    assert _btn(w).text() == "3-D view"
    (tmp_path / "flat").mkdir()
    flat = _World(qtbot, tmp_path / "flat", block=None, depth=1)
    assert not flat.ctx.widgets.get(BUTTON).isVisibleTo(flat.window)


def test_pressing_it_with_no_opengl_opens_a_window_that_says_why_and_never_imports_vispy(volume_world):
    w = volume_world
    _btn(w).click()
    win = _window(w)
    assert win is not None and win.isVisible() and not win.isModal()
    _until(w, lambda: w.ctx.state.view_3d.verdict is not None, "the graphics check answered")
    _until(w, lambda: win.pages.currentIndex() == 1, "the fallback page is shown")
    # The cell inspector (R30) is in every build that has the Segmentation page, so the sentence names it.
    assert w.ctx.features.get("Cell Inspector") is not None
    assert win.fallback_label.text() == (
        "3-D view is not available on this computer: no OpenGL context could be created. Side views on the Segmentation page "
        "show this field in depth without it. So does the cell inspector.")
    assert win.canvas is None
    assert "vispy" not in sys.modules and "review.features.view_3d.canvas_view" not in sys.modules
    win.copy_btn.click()
    assert '"created": false' in QApplication.clipboard().text()
    assert win.windowTitle() == "3-D view: A01 · field F001 · t 0 · GFP"
    # Pressing it again re-targets the one window rather than opening a second.
    _btn(w).click()
    assert _window(w) is win
    assert sum(type(t).__name__ == "View3dWindow" and t.isVisible() for t in QApplication.topLevelWidgets()) == 1


def test_a_passing_check_draws_the_shrunk_field_and_only_the_included_cell(volume_world):
    from tests.test_side_views_page import _two_cells_on_one_row

    w = volume_world
    _two_cells_on_one_row(w, second_included=False)             # cell 2 deleted by hand: not drawn
    canvas = _open_with_canvas(w, _passing(), override=16)       # 50 px wide at a 16-px limit: stride 4
    p = canvas.data
    assert p.stride == 4 and p.limit == 16
    assert p.image.shape == (5, -(-H5 // 4), -(-W5 // 4))
    assert p.labels.shape == p.image.shape
    assert p.meshes.drawn == (1,) and p.meshes.total == 1           # cell 2 is excluded: never drawn, not even counted
    assert canvas.kwargs["scale"] == pytest.approx((0.65 * 4, 0.65 * 4, 0.2))
    lines = _window(w).lines()
    assert "XY shown at 1/4: this computer draws at most 16 pixels a side." in lines
    assert "Z at true scale · 0.2 µm per plane" in lines
    assert ("A rendering, not a measurement: how big a cell looks here depends on brightness and on the drawn surface."
            in lines)
    assert "Drawing without a graphics card (Test GPU): turning may be slow." not in lines


def test_no_shrinking_at_the_context_s_own_limit_and_a_software_renderer_is_said(volume_world):
    w = volume_world
    canvas = _open_with_canvas(w, _passing(renderer="llvmpipe (LLVM 20.1.2)"))
    assert canvas.data.stride == 1 and canvas.data.image.shape == (5, H5, W5)
    assert set(canvas.data.meshes.drawn) == {1, 2}                  # both included here
    lines = _window(w).lines()
    assert not any(line.startswith("XY shown at") for line in lines)
    assert lines[0] == "Drawing without a graphics card (llvmpipe (LLVM 20.1.2)): turning may be slow."


def test_the_z_stretch_rescales_without_a_reread(volume_world):
    w = volume_world
    canvas = _open_with_canvas(w, _passing())
    win = _window(w)
    data = canvas.data
    win.stretch_combo.setCurrentIndex(win.stretch_combo.findData(4))
    assert canvas.scales[-1] == pytest.approx((0.65, 0.65, 0.8))
    assert canvas.data is data
    assert "Z stretched ×4 · true: 0.2 µm per plane" in win.lines()
    assert [win.stretch_combo.itemText(i) for i in range(win.stretch_combo.count())] == ["×1 (true scale)", "×2", "×4", "×8"]


def test_a_click_on_a_cell_focuses_it_and_a_focus_elsewhere_is_said(volume_world):
    from review.core.cell_focus import focus_cell, focused_cell

    w = volume_world
    canvas = _open_with_canvas(w, _passing())
    win = _window(w)
    win._picked(1)                                    # what the canvas calls with the cell a click landed on
    cell = focused_cell(w.ctx)
    assert (cell.well, cell.fov, cell.tp, cell.nucleus_id) == ("A01", "F001", "0", 1)
    assert canvas.recoloured[-1:] == [1], "the bus event came back and the surface was recoloured"
    win._picked(None)                                 # a click on nothing changes nothing
    assert focused_cell(w.ctx).nucleus_id == 1
    focus_cell(w.ctx, "B02", "F003", "12", 7)
    assert canvas.recoloured[-1:] == [None], "not in this field: nothing highlighted"
    assert "The selected cell is in another field (B02 · field F003 · t 12)." in win.lines()
    assert win.src.well == "A01"                      # Q173: the window stays on its field


def test_an_uneven_cut_is_refused_before_any_read(volume_world):
    w = volume_world
    w.ctx.state.dataset.acquisition_record = {"timepoints": {"0": {"z_planes": 9, "z_plane_indices_kept": [2, 4, 7, 8, 0]}}}
    from util.acquisition_record import dataset_z

    kept = dataset_z(w.ctx.state.dataset.acquisition_record)["kept"]
    st = w.ctx.state.view_3d
    st.verdict = _passing()
    from review.features.view_3d import window_view

    real = window_view.View3dWindow._ensure_canvas
    window_view.View3dWindow._ensure_canvas = lambda self: setattr(self, "canvas", self.canvas or _Canvas())
    try:
        _btn(w).click()
    finally:
        window_view.View3dWindow._ensure_canvas = real
    win = _window(w)
    from review.features.view_3d import volume_compute as vc

    assert kept is not None
    assert win.lines()[-1] == vc.uneven_refusal(kept)
    assert win.lines()[-1].startswith("This field cannot be drawn in 3-D: its planes were kept unevenly (planes ")
    assert win.canvas.data is None                    # nothing was read or drawn


def test_a_run_without_whole_volume_masks_draws_the_image_only_and_says_so(qtbot, tmp_path):
    from tests.test_side_views_page import _record
    from tests.test_zstack_segmentation import PLANE_RUN

    w = _World(qtbot, tmp_path, block=PLANE_RUN, depth=5)
    w.ctx.state.dataset.acquisition_record = _record(0.2)
    w.refresh()
    try:
        canvas = _open_with_canvas(w, _passing())
        assert canvas.data.meshes is None
        assert "This run made no whole-volume masks, so only the image is drawn." in _window(w).lines()
    finally:
        _join_reads(w)


def test_phone_layout_offers_no_button_and_says_why_and_closes_an_open_window(volume_world):
    from core import phone_layout
    from widgets import form_registry

    w = volume_world
    _btn(w).click()
    win = _window(w)
    assert win.isVisible()
    phone_layout.set_on(True)
    try:
        # What the phone shell does on the switch: hand every registered widget its phone form.
        form_registry.custom_apply(win)(True)
        note = w.ctx.widgets.get(NOTE)
        form_registry.custom_apply(note)(True)
        assert not win.isVisible() and w.ctx.state.view_3d.window is None   # the window closed
        assert not _btn(w).isVisibleTo(w.window)
        assert note.isVisibleTo(w.window)
        from PySide6.QtWidgets import QLabel

        assert w.ctx.features.get("Cell Inspector") is not None         # in this build, so the note names it
        said = [label for label in w.window.findChildren(QLabel) if label.text() == (
            "3-D view needs a desk-sized window. Side views and the cell inspector show this field in depth on a phone.")]
        assert len(said) == 1 and said[0].isVisibleTo(w.window)
        from review.features.view_3d.controller import open_view

        assert open_view(w.ctx) is False
    finally:
        phone_layout.set_on(False)


def test_closing_the_window_drops_the_canvas_and_the_arrays(volume_world):
    w = volume_world
    canvas = _open_with_canvas(w, _passing())
    win = _window(w)
    win.close()
    assert canvas.closed
    assert w.ctx.state.view_3d.window is None
    assert win.prepared is None and win.src is None


def test_the_check_runs_once_a_session(volume_world, monkeypatch):
    from review.features.view_3d import controller

    w = volume_world
    calls = []
    monkeypatch.setattr(controller, "run_probe", lambda: calls.append(1) or pc.parse_probe(0, "", "", False))
    _btn(w).click()
    _until(w, lambda: w.ctx.state.view_3d.verdict is not None, "the check answered")
    _window(w).close()
    _btn(w).click()
    w.qtbot.wait(100)
    assert calls == [1]
    _window(w).check_btn.click()                      # Check again runs it again
    _until(w, lambda: len(calls) == 2, "Check again ran the check")
    assert np.asarray(calls).sum() == 2


def test_a_stack_deeper_than_the_context_s_limit_is_refused_with_both_numbers(volume_world):
    from review.features.view_3d import volume_compute as vc
    from review.features.view_3d import window_view

    w = volume_world
    st = w.ctx.state.view_3d
    st.verdict = _passing()
    st.max_3d_override = 4                            # five planes, four a side: too deep
    real = window_view.View3dWindow._ensure_canvas
    window_view.View3dWindow._ensure_canvas = lambda self: setattr(self, "canvas", self.canvas or _Canvas())
    try:
        _btn(w).click()
    finally:
        window_view.View3dWindow._ensure_canvas = real
    win = _window(w)
    _until(w, lambda: vc.too_deep(5, 4) in win.lines(), "the depth refusal is said")
    assert vc.too_deep(5, 4) == "This field has 5 planes, more than this computer can draw (4)."
    assert win.canvas.data is None                    # nothing was shrunk in Z or drawn


def test_a_read_that_lands_after_the_window_moved_to_another_field_is_dropped(volume_world, monkeypatch):
    import dataclasses
    import threading

    from review.features.image_browser.review_image import _side_views_page as page
    from review.features.view_3d import window_view

    w = volume_world
    st = w.ctx.state.view_3d
    st.verdict = _passing()
    gate, started, finished = threading.Event(), threading.Event(), threading.Event()
    real_read = page.read_stack

    def slow_read(ctx, src, flat=None):
        started.set()
        gate.wait(10)
        try:
            return real_read(ctx, src) if flat is None else real_read(ctx, src, flat)
        finally:
            finished.set()

    monkeypatch.setattr(page, "read_stack", slow_read)
    real = window_view.View3dWindow._ensure_canvas
    window_view.View3dWindow._ensure_canvas = lambda self: setattr(self, "canvas", self.canvas or _Canvas())
    try:
        _btn(w).click()
    finally:
        window_view.View3dWindow._ensure_canvas = real
    win = _window(w)
    _until(w, started.is_set, "the read started")
    win.src = dataclasses.replace(win.src, fov="F002")  # what a re-target does to the window while the read is out
    gate.set()
    _until(w, finished.is_set, "the read finished")
    w.qtbot.wait(300)                                 # its result is delivered to the GUI thread
    assert win.canvas.data is None                    # F001's stack was not drawn under F002's title


def _a_field_with_no_image(w):
    """Put the page on F002, which has a label map but no image in the page's channel: the page's refresh stops at *No image for the
    selected FOV / timepoint* before it resolves the field's Z frame, so the one held is still F001's."""
    from review.core.ui_helpers import set_combo_values

    pv = w.ctx.state.preview
    pv.mask[("F002", "0")] = pv.mask[("F001", "0")]
    menu = w.ctx.widgets.get("_review_image_fov_menu")
    w.R._offer(menu, ["F001", "F002"], set_combo_values)
    menu.setCurrentIndex(1)
    w.refresh()
    assert w.status.startswith("No image for the selected FOV / timepoint")
    assert w.ctx.state.review_image.side_zf.field == ("A01", "F001", "0", "gfp"), "the fixture leaves F001's Z frame behind"


def test_a_field_with_no_image_in_the_page_s_channel_opens_no_window_and_the_status_line_says_so(volume_world):
    """The Z frame the page holds is F001's; drawing it under F002's title would show one field's stack as another's. The button
    opens nothing and says so, as the track viewer's *Open in 3-D view* does when the service declines."""
    from review.features.image_browser.review_image import _side_views_page as page
    from review.features.image_browser.review_image import _view_3d_entry as entry

    w = volume_world
    _a_field_with_no_image(w)
    assert page.stack_source(w.ctx) is None
    said = []
    w.ctx.notify.set_status = said.append
    _btn(w).click()
    assert _window(w) is None
    assert said == [entry.NOT_OPENED] == ["This field could not be opened in the 3-D view."]


def test_the_side_views_do_not_cut_an_earlier_field_s_stack_under_this_one(volume_world):
    from review.features.image_browser.review_image import _side_views_page as page

    w = volume_world
    assert page._fields(w.ctx) is not None and page._fields(w.ctx).fov == "F001"
    _a_field_with_no_image(w)
    assert page._fields(w.ctx) is None


def test_with_no_image_drawn_the_page_s_channel_is_drawn_in_the_data_s_own_range(volume_world):
    """``last_fluor_arr`` is ``None`` while a frame's placeholder is shown; the window then has no page window to match, and draws
    the stack's own range rather than 0 to 1 (which saturated every pixel above 1)."""
    from review.features.image_browser.review_image import _side_views_page as page

    w = volume_world
    w.ctx.state.review_image.last_fluor_arr = None
    src = page.stack_source(w.ctx)
    assert src.lut == (0.0, 0.0)
    canvas = _open_with_canvas(w, _passing())
    stack = page.read_stack(w.ctx, src)[0]
    assert canvas.data.clim == (float(stack.min()), float(stack.max()))
    assert canvas.data.clim[1] > 1.0
