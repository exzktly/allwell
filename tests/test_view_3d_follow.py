"""What the open 3-D view follows: the Stage, the angle the user turned to, and the cell focused when a picture is shown.

The real Segmentation builder and the real *3-D view* button, with ``tests/test_view_3d_window.py``'s recording canvas standing
in for vispy's (its ``keep_angle`` is what the real canvas is handed; the camera itself is the GL lane's).
"""

from __future__ import annotations

import threading

import numpy as np
import pytest

pytest.importorskip("PySide6")

from review.features.view_3d import volume_compute as vc
from tests.test_side_views_page import _until, volume_world  # noqa: F401  (the fixture)
from tests.test_view_3d_window import (  # noqa: F401  (the autouse fixture closes the windows)
    _btn,
    _close_windows,
    _open_with_canvas,
    _passing,
    _window,
)
from tests.test_view_3d_window_reads import (
    _choose,
    _open_without_waiting,
    _patch_field,
    _planes,
    _ramp,
    _raw_planes,
    _second_channel,
)


def _stage(w, mode):
    """The page's Stage control, as the preview panel sets it."""
    from review.features.image_browser.review_image.display_view import set_review_image_source

    set_review_image_source(w.ctx, mode)


def _next_picture(w, canvas, act):
    """Do *act*, then wait for the picture that follows it."""
    canvas.data = None
    act()
    _until(w, lambda: canvas.data is not None, "a new picture reached the canvas")
    return canvas.data


# ── the Stage (L8) ───────────────────────────────────────────────────────────────────────────────────────────────────

def test_a_stage_change_reads_the_field_again_and_the_raw_and_flat_lines_follow(volume_world, monkeypatch):
    """The run kept no corrected stack, so Corrected says the raw planes are drawn, Raw says nothing, and Flat-field divides them.
    Wrong implementation: a window that describes the Stage it was opened on."""
    w = volume_world
    field = _ramp()
    _patch_field(monkeypatch, lambda *a, **k: (field, False))
    w.ctx.state.dataset.pipeline_info["qc_options"] = {"flatfield": "basic"}
    raw = _raw_planes(w).astype(np.float32)
    canvas = _open_with_canvas(w, _passing())
    win = _window(w)
    assert vc.RAW_PLANES in win.lines()

    data = _next_picture(w, canvas, lambda: _stage(w, "raw"))
    assert vc.RAW_PLANES not in win.lines()
    assert np.array_equal(data.image, raw)
    assert canvas.kwargs["keep_angle"] is True, "the same field, read again, keeps the angle"

    data = _next_picture(w, canvas, lambda: _stage(w, "flatfield"))
    assert np.allclose(data.image, raw / field) and not np.allclose(data.image, raw)

    data = _next_picture(w, canvas, lambda: _stage(w, "corrected"))
    assert vc.RAW_PLANES in win.lines()
    assert np.array_equal(data.image, raw)


def test_a_stage_change_reads_the_window_s_own_channel_not_the_page_s(volume_world):
    """The window shows mCherry (picked in its *Channel* combo) while the page shows GFP. mCherry's corrected stack reads 200 + k on
    plane k and its raw stack 100 + k, GFP's planes read k outside the disc, so the three answers differ in every plane. Wrong
    implementation: the Stage change re-reads in the page's channel, which draws GFP and titles the window GFP under a combo that
    still says mCherry."""
    import tifffile

    from review.data import image_discovery as D
    from tests.test_zstack_segmentation import H5, W5

    w = volume_world
    _second_channel(w)
    tifffile.imwrite(w.raw_path.parent / "A01_mCherry_F001_0_tophat.tif",
                     np.stack([np.full((H5, W5), 200 + k, np.uint16) for k in range(5)]),
                     photometric="minisblack", metadata={"axes": "ZYX"})
    D.invalidate_decode_cache()
    canvas = _open_with_canvas(w, _passing())
    win = _window(w)
    assert _planes(_choose(w, canvas, "mcherry")) == [200, 201, 202, 203, 204]
    data = _next_picture(w, canvas, lambda: _stage(w, "raw"))
    assert _planes(data) == [100, 101, 102, 103, 104], "mCherry's raw planes"
    assert (win.channel, win.src.channel, win.channel_combo.currentText()) == ("mcherry", "mcherry", "mcherry")
    assert win.windowTitle() == "3-D view: A01 · field F001 · t 0 · MCHERRY"
    assert w.ctx.state.channel.active_image_channel == "gfp"        # the page's own channel is not touched


def test_a_stage_change_with_nothing_to_draw_in_the_window_s_channel_is_followed_once(volume_world):
    """The window's channel (CY5) has no stack in its field, so a Stage change re-targets nothing and the window keeps saying so.
    Wrong implementation: the window does not record the Stage it has followed, so with no target to record it it re-reads every
    tick for as long as it is open."""
    from review.core import page_follow

    w = volume_world
    _second_channel(w)
    w.ctx.state.channel.fluor_channels = ["gfp", "mcherry", "cy5"]      # cy5 has no file
    canvas = _open_with_canvas(w, _passing())
    win = _window(w)
    win.channel_combo.setCurrentIndex(win.channel_combo.findText("cy5"))
    calls = []
    real = win._on_stage
    win._on_stage = lambda ctx: (calls.append(ctx.state.review_image.image_source), real(ctx))
    canvas.data = None
    _stage(w, "raw")
    w.qtbot.wait(page_follow.FOLLOW_MS * 5)
    assert calls == ["raw"], "followed once"
    assert canvas.data is None
    assert "CY5 has no stack of two or more planes in this field." in win.lines()


def test_nothing_is_read_again_while_the_stage_stays_or_the_window_is_hidden(volume_world):
    from review.core import page_follow

    w = volume_world
    canvas = _open_with_canvas(w, _passing())
    win = _window(w)
    data = canvas.data
    assert win._follow.interval() == page_follow.FOLLOW_MS          # the cell inspector card's interval too
    w.qtbot.wait(page_follow.FOLLOW_MS * 3)
    assert canvas.data is data
    assert win._follow.isActive()
    win.hide()
    assert not win._follow.isActive()


def test_a_stage_change_keeps_the_note_that_the_film_s_channel_has_no_stack(volume_world):
    w = volume_world
    w.ctx.state.view_3d.verdict = _passing()
    from review.features.view_3d import window_view
    from tests.test_view_3d_window import _Canvas

    canvas = _Canvas()
    real = window_view.View3dWindow._ensure_canvas
    window_view.View3dWindow._ensure_canvas = lambda self: setattr(self, "canvas", self.canvas or canvas)
    try:
        assert w.ctx.features.query("view_3d.open", w.ctx, "cy5", default=False) is True
    finally:
        window_view.View3dWindow._ensure_canvas = real
    _until(w, lambda: canvas.data is not None, "the page's channel was read")
    note = "CY5 has no stack of two or more planes in this field, so GFP is drawn."
    assert note in _window(w).lines()
    _next_picture(w, canvas, lambda: _stage(w, "raw"))
    assert note in _window(w).lines()


# ── the angle (L6) ───────────────────────────────────────────────────────────────────────────────────────────────────

def test_only_opening_a_field_resets_the_angle(volume_world):
    w = volume_world
    _second_channel(w)
    canvas = _open_with_canvas(w, _passing())
    win = _window(w)
    assert canvas.kwargs["keep_angle"] is False, "the first picture of an opened field"
    for name in ("mcherry", "gfp"):
        _next_picture(w, canvas, lambda name=name: win.channel_combo.setCurrentIndex(win.channel_combo.findText(name)))
        assert canvas.kwargs["keep_angle"] is True, f"a change to {name} keeps the angle"
    _next_picture(w, canvas, _btn(w).click)
    assert _window(w) is win
    assert canvas.kwargs["keep_angle"] is False, "opening the field again resets the view"


# ── the focused cell at show time (L7) ───────────────────────────────────────────────────────────────────────────────

def _focus(w, nid):
    from review.core.cell_focus import focus_cell

    focus_cell(w.ctx, "A01", "F001", "0", nid)


def _room_for_one_cell(w, monkeypatch):
    """Cap the face budget so exactly one of the field's two cells fits: which one is the build order's, so the focus's."""
    from review.features.image_browser.review_image import _side_views_page as page
    from review.features.view_3d import collect, controller

    stack, labels, _ids = page.read_stack(w.ctx, page.stack_source(w.ctx))
    budget = max(len(vc.build_meshes(labels, [nid]).faces) for nid in (1, 2))
    real = collect.prepare
    monkeypatch.setattr(controller, "prepare", lambda *a, **k: real(*a, **{**k, "budget": budget}))


def _hold(monkeypatch, module, name, *, calls=None):
    """Hold *module*.*name* (a worker's step) until released; ``(started, release)``. *calls* records each call's thread."""
    real = getattr(module, name)
    started, gate = threading.Event(), threading.Event()

    def held(*a, **k):
        if calls is not None:
            calls.append(threading.current_thread())
        out = real(*a, **k)
        started.set()
        gate.wait(10)
        return out

    monkeypatch.setattr(module, name, held)
    return started, gate


def test_each_focus_gives_the_budget_its_own_cell(volume_world, monkeypatch):
    """The fixture tells the two orders apart, which the mid-read tests below rely on."""
    w = volume_world
    _room_for_one_cell(w, monkeypatch)
    for nid in (1, 2):
        _focus(w, nid)
        canvas = _open_with_canvas(w, _passing())
        assert canvas.data.meshes.drawn == (nid,) and canvas.data.meshes.left_out == (3 - nid,)
        _window(w).close()


def test_a_cell_focused_during_the_read_is_the_one_the_surfaces_are_ordered_around(volume_world, monkeypatch):
    from review.features.image_browser.review_image import _side_views_page as page

    w = volume_world
    _room_for_one_cell(w, monkeypatch)
    _focus(w, 1)
    rebuilt = []
    real_build = vc.build_meshes
    started, gate = _hold(monkeypatch, page, "read_stack")
    monkeypatch.setattr(vc, "build_meshes", lambda *a, **k: (rebuilt.append(k.get("focused")), real_build(*a, **k))[1])
    try:
        canvas = _open_without_waiting(w, _passing())
        _until(w, started.is_set, "the stack is being read")
        _focus(w, 2)
    finally:
        gate.set()
    _until(w, lambda: canvas.data is not None, "the field was drawn")
    assert canvas.data.meshes.drawn == (2,)
    assert rebuilt == [2], "built once, around the cell focused by then"


def test_a_cell_focused_while_the_surfaces_are_built_has_them_built_again_off_the_gui_thread(volume_world, monkeypatch):
    """Focus moves 1 → 2 during the prepare and back to 1 during the rebuild: the picture shown is ordered around 1, and only the
    surfaces are rebuilt, on a worker. Wrong implementations: the order of the focus at the start; one rebuild that ignores a
    later change; a rebuild on the GUI thread; a second shrink of the stack."""
    from review.features.view_3d import controller

    w = volume_world
    _room_for_one_cell(w, monkeypatch)
    _focus(w, 1)
    prepares = []
    prepare_started, prepare_gate = _hold(monkeypatch, controller, "prepare", calls=prepares)
    builds, spacings = [], []
    real_build = vc.build_meshes
    rebuild_started, rebuild_gate = threading.Event(), threading.Event()

    def build(*a, **k):
        builds.append((k.get("focused"), threading.current_thread()))
        spacings.append(k.get("spacing"))
        out = real_build(*a, **k)
        if len(builds) == 2:
            rebuild_started.set()
            rebuild_gate.wait(10)
        return out

    monkeypatch.setattr(vc, "build_meshes", build)
    try:
        canvas = _open_without_waiting(w, _passing())
        _until(w, prepare_started.is_set, "the surfaces are being built")
        _focus(w, 2)
        prepare_gate.set()
        _until(w, rebuild_started.is_set, "they are built again around cell 2")
        assert canvas.data is None, "the picture ordered around cell 1 is not shown"
        _focus(w, 1)
    finally:
        prepare_gate.set()
        rebuild_gate.set()
    _until(w, lambda: canvas.data is not None, "the field was drawn")
    assert canvas.data.meshes.drawn == (1,)
    assert [focused for focused, _thread in builds] == [1, 2, 1]
    assert len(prepares) == 1
    assert all(thread is not threading.main_thread() for _focused, thread in builds)
    # a rebuild orders the cells by the dataset's scale, as the first build did, not in voxels (which a rebuild given no spacing
    # measures in: WEEKLY_REVIEW_DEC26_TRACKER.md S2)
    assert spacings[0] is not None and spacings == [spacings[0]] * 3


def test_a_focus_change_with_room_for_every_cell_rebuilds_nothing(volume_world, monkeypatch):
    from review.features.view_3d import controller

    w = volume_world
    _focus(w, 1)
    builds = []
    real_build = vc.build_meshes
    monkeypatch.setattr(vc, "build_meshes", lambda *a, **k: (builds.append(1), real_build(*a, **k))[1])
    started, gate = _hold(monkeypatch, controller, "prepare")
    try:
        canvas = _open_without_waiting(w, _passing())
        _until(w, started.is_set, "the surfaces are being built")
        _focus(w, 2)
    finally:
        gate.set()
    _until(w, lambda: canvas.data is not None, "the field was drawn")
    assert builds == [1] and canvas.kwargs["focused"] == 2
