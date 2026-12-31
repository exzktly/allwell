"""What the 3-D view reads and says about it, through the real Segmentation builder (CLAUDE.md §7.6, §7.8).

Each test presses the real *3-D view* button on ``tests/test_side_views_page.py``'s worlds and reads what reached the canvas (a
recording stand-in for vispy's, ``tests/test_view_3d_window.py``'s) and the lines under it: the flat-field Stage's pixels, the
raw-planes note, the three reasons a field has no surfaces, the *Channel* choice, and the two stale-target drops. The GL lane
(``tests/test_view_3d_gl.py``) is the real canvas's."""

from __future__ import annotations

import numpy as np
import pytest

pytest.importorskip("PySide6")

from review.features.view_3d import volume_compute as vc
from tests.test_side_views_page import _flatfield_world, _until, volume_world, world  # noqa: F401  (the fixtures)
from tests.test_view_3d_window import (  # noqa: F401  (the autouse fixture closes the windows)
    _btn,
    _Canvas,
    _close_windows,
    _open_with_canvas,
    _passing,
    _window,
)
from tests.test_zstack_segmentation import H5, W5


def _open_without_waiting(w, verdict):
    """Press the button with *verdict* known and a recording canvas in vispy's place; return the canvas without waiting."""
    from review.features.view_3d import window_view

    st = w.ctx.state.view_3d
    st.verdict = verdict
    canvas = _Canvas()
    real = window_view.View3dWindow._ensure_canvas
    window_view.View3dWindow._ensure_canvas = lambda self: setattr(self, "canvas", self.canvas or canvas)
    try:
        _btn(w).click()
    finally:
        window_view.View3dWindow._ensure_canvas = real
    return canvas


def _raw_planes(w) -> np.ndarray:
    import tifffile

    return tifffile.imread(w.raw_path)


def _ramp():
    return np.tile(np.linspace(0.5, 1.5, W5, dtype=np.float32), (H5, 1))


def _patch_field(monkeypatch, build):
    from review.features.image_browser.review_image import collect, display_view

    for module in (collect, display_view):
        monkeypatch.setattr(module, "flatfield_field_async", build)


# ── the flat-field Stage ─────────────────────────────────────────────────────────────────────────────────────────────

def test_on_the_flat_field_stage_the_window_draws_the_planes_the_xy_image_shows(volume_world, monkeypatch):
    """Wrong implementation: the raw stack drawn with no note, which is what the window did on the flat-field Stage."""
    import pipeline.flatfield as ffc

    field = _ramp()
    _patch_field(monkeypatch, lambda *a, **k: (field, False))
    w = _flatfield_world(volume_world, "basic")
    raw = _raw_planes(w).astype(np.float32)
    expected = np.stack([ffc.apply_flatfield(plane, field) for plane in raw])
    assert not np.allclose(expected, raw), "the fixture's ramp changes the planes"
    canvas = _open_with_canvas(w, _passing())
    assert np.allclose(canvas.data.image, expected)
    assert not any(line.startswith("The flat-field could not") for line in _window(w).lines())


def test_on_the_gaussian_flat_field_stage_every_plane_is_divided_by_the_run_s_one_field(volume_world):
    """A whole-volume run with the Gaussian flat-field divides every plane by one field estimated from the mean of its considered
    planes (Q209); the window draws what that run measured. Each plane's background is a gradient of its own strength, so the
    run's field, each plane's own field and no field all give different planes. Wrong implementations: each plane divided by its
    own estimate (the rule Q209 replaced), or the raw planes drawn."""
    import tifffile

    import pipeline.flatfield as ffc
    from review.data import image_discovery as D
    from tests.test_side_views_page import _run_gaussian_field

    w = volume_world
    ramp = np.linspace(-1.0, 1.0, W5, dtype=np.float32)
    raw = np.stack([np.tile(300 + 50 * (k + 1) ** 2 * ramp, (H5, 1)) for k in range(5)]).astype(np.uint16)
    tifffile.imwrite(w.raw_path, raw, photometric="minisblack", metadata={"axes": "ZYX"})
    D.invalidate_decode_cache()
    w = _flatfield_world(w, "gaussian")
    field = _run_gaussian_field(w.raw_path, w.ctx.state.dataset.pipeline_info["z"])
    canvas = _open_without_waiting(w, _passing())
    _until(w, lambda: canvas.data is not None, "the field was built and the planes drawn")
    page_wait(w)
    for k in range(5):
        plane = raw[k].astype(np.float32)
        expected = ffc.apply_flatfield(plane, field)
        own = ffc.apply_flatfield(plane, ffc.estimate_gaussian_flatfield(plane))
        assert not np.allclose(own, expected, rtol=1e-4), f"the fixture tells plane {k}'s own field from the run's"
        assert not np.allclose(plane, expected, rtol=1e-4), f"the fixture's field changes plane {k}"
        assert np.allclose(canvas.data.image[k], expected, rtol=1e-4), f"plane {k} is divided by the run's one field"


def test_while_the_flat_field_is_built_the_window_waits_on_the_build_s_callback_and_reads_when_it_lands(volume_world, monkeypatch):
    """The real build (``collect.flatfield_field_async``), held until released: the window says it is waiting, registers as the
    build's waiter ``("view_3d", id(win))``, and reads when the build calls it back. ``QTimer.singleShot`` raises for any callable
    of the 3-D view's (and every such call is recorded, since a raise inside a Qt slot need not reach the test), so a window that
    polls fails here even when it also waits. Wrong implementations: a timer loop beside or instead of the waiter, a read started
    before the field lands (draws the raw planes), or no waiter at all (nothing is ever drawn)."""
    import threading

    from PySide6.QtCore import QTimer

    from review.features.image_browser.review_image import collect

    field = _ramp()
    gate = threading.Event()

    def held(*_a, **_k):
        gate.wait(20)
        return field, ""

    monkeypatch.setattr(collect, "_estimate_flatfield", held)
    w = _flatfield_world(volume_world, "basic")
    polled = []
    real_single_shot = QTimer.singleShot

    def no_timer_for_the_3d_view(*args, **kwargs):
        fn = args[-1] if args else None
        if "view_3d" in str(getattr(fn, "__module__", "")):
            polled.append(fn)
            raise AssertionError("the 3-D view polled with a timer instead of waiting on the build")
        return real_single_shot(*args, **kwargs)

    monkeypatch.setattr(QTimer, "singleShot", no_timer_for_the_3d_view)
    try:
        canvas = _open_without_waiting(w, _passing())
        win = _window(w)
        _until(w, lambda: vc.FLAT_BUILDING in win.lines(), "the window says the flat-field is being built")
        owners = {owner for waiters in w.ctx.state.review_image.flatfield_waiters.values() for owner in waiters}
        assert ("view_3d", id(win)) in owners
        assert canvas.data is None, "nothing is read, or drawn raw, while the field is not there"
    finally:
        gate.set()
    _until(w, lambda: canvas.data is not None, "the stack was read once the field landed")
    assert canvas.data.image[0, 0, 0] == pytest.approx(float(_raw_planes(w)[0, 0, 0]) / field[0, 0])
    assert vc.FLAT_BUILDING not in win.lines()
    assert polled == [], "the 3-D view set a timer while it waited"


def test_a_flat_field_that_could_not_be_built_is_said_and_the_planes_are_drawn_as_read(volume_world, monkeypatch):
    from review.features.image_browser.review_image import _side_views_page as page
    from review.features.image_browser.review_image import collect

    _patch_field(monkeypatch, lambda *a, **k: (None, False))
    w = _flatfield_world(volume_world, "basic")
    src = page.stack_source(w.ctx)
    key = collect._flatfield_setup(w.ctx, src.channel, None, src.tp, src.well)[1]
    w.ctx.state.review_image.flatfield_field_cache[key] = (None, "no blank well")
    canvas = _open_with_canvas(w, _passing())
    assert "The flat-field could not be built (no blank well): the planes are drawn uncorrected." in _window(w).lines()
    assert np.array_equal(canvas.data.image, _raw_planes(w))


def test_off_the_flat_field_stage_there_is_no_flat_field_line(volume_world):
    canvas = _open_with_canvas(volume_world, _passing())
    assert canvas.data is not None
    assert not any("flat-field" in line for line in _window(volume_world).lines())


# ── the raw planes ───────────────────────────────────────────────────────────────────────────────────────────────────

def test_a_run_with_no_corrected_stack_draws_the_raw_planes_and_the_window_says_so(world):
    """A plane run saves one corrected plane, so the Corrected Stage has no stack: the window draws the raw planes. Wrong
    implementation: the same picture with no note (or a note that is always there: the Raw Stage below)."""
    w = world
    _open_with_canvas(w, _passing())
    assert vc.RAW_PLANES == "The raw planes are drawn: this run kept no corrected stack."
    assert vc.RAW_PLANES in _window(w).lines()
    _window(w).close()
    w.ctx.state.review_image.image_source = "raw"
    w.ctx.state.review_image.clear_caches()
    w.refresh()
    _open_with_canvas(w, _passing())
    assert vc.RAW_PLANES not in _window(w).lines()


# ── three reasons for no surfaces ────────────────────────────────────────────────────────────────────────────────────

def test_a_run_without_whole_volume_masks_says_so_and_not_one_of_the_other_two(world):
    _open_with_canvas(world, _passing())
    lines = _window(world).lines()
    assert vc.NO_VOLUME_MASKS in lines
    assert vc.UNREADABLE_MASKS not in lines and vc.MISMATCHED_MASKS not in lines


def test_a_label_volume_that_cannot_be_read_is_not_called_a_run_without_masks(volume_world, monkeypatch):
    from review.data import volume_mask

    monkeypatch.setattr(volume_mask, "label_stack", lambda *a, **k: None)
    canvas = _open_with_canvas(volume_world, _passing())
    assert canvas.data.meshes is None
    lines = _window(volume_world).lines()
    assert "This field's cell masks could not be read, so only the image is drawn." in lines
    assert vc.NO_VOLUME_MASKS not in lines


def test_a_label_volume_of_another_size_is_not_called_a_run_without_masks(volume_world, monkeypatch):
    from review.features.image_browser.review_image import _side_views_page as page

    real = page.read_stack

    def narrower(ctx, src, flat=page.NO_FLAT):
        stack, labels, ids = real(ctx, src, flat)
        return stack, labels[:, :, :-1], ids

    monkeypatch.setattr(page, "read_stack", narrower)
    canvas = _open_with_canvas(volume_world, _passing())
    assert canvas.data.meshes is None and canvas.data.labels is None
    lines = _window(volume_world).lines()
    assert "The cell masks do not match this stack's size, so only the image is drawn." in lines
    assert vc.NO_VOLUME_MASKS not in lines and vc.UNREADABLE_MASKS not in lines


# ── the Channel choice ───────────────────────────────────────────────────────────────────────────────────────────────

def _second_channel(w, name="mCherry", fill=100):
    """A second channel's stack on disk, found by the page's own listing (A01_<name>_F001_0.tif), plane k reading ``fill + k``."""
    import tifffile

    from review.data import image_discovery as D

    tifffile.imwrite(w.raw_path.parent / f"A01_{name}_F001_0.tif",
                     np.stack([np.full((H5, W5), fill + k, np.uint16) for k in range(5)]),
                     photometric="minisblack", metadata={"axes": "ZYX"})
    D.invalidate_decode_cache()
    w.ctx.state.dataset.fov_tp_extractor = lambda stem: ("F001", "0")
    w.ctx.state.channel.fluor_channels = ["gfp", name.lower()]


def test_the_channel_combo_offers_the_channels_opens_on_the_pages_and_a_change_reads_that_channel(volume_world):
    w = volume_world
    _second_channel(w)
    canvas = _open_with_canvas(w, _passing())
    win = _window(w)
    assert [win.channel_combo.itemText(i) for i in range(win.channel_combo.count())] == ["gfp", "mcherry"]
    assert win.channel_combo.currentText() == "gfp"                 # the page's channel
    assert canvas.data.image[3, 0, 0] == 3                          # GFP's plane 4 reads 3 outside the disc
    canvas.data = None
    win.channel_combo.setCurrentIndex(win.channel_combo.findText("mcherry"))
    _until(w, lambda: canvas.data is not None, "the other channel was read and drawn")
    assert [int(canvas.data.image[k, 0, 0]) for k in range(5)] == [100, 101, 102, 103, 104]
    assert win.windowTitle() == "3-D view: A01 · field F001 · t 0 · MCHERRY"
    assert win.src.channel == "mcherry"
    assert w.ctx.state.channel.active_image_channel == "gfp"        # the page's own channel is not touched


def test_opening_with_a_channel_opens_on_it_as_the_track_viewer_does(volume_world):
    w = volume_world
    _second_channel(w)
    w.ctx.state.view_3d.verdict = _passing()
    canvas = _Canvas()
    from review.features.view_3d import window_view

    real = window_view.View3dWindow._ensure_canvas
    window_view.View3dWindow._ensure_canvas = lambda self: setattr(self, "canvas", self.canvas or canvas)
    try:
        assert w.ctx.features.query("view_3d.open", w.ctx, "mCherry", default=False) is True
    finally:
        window_view.View3dWindow._ensure_canvas = real
    _until(w, lambda: canvas.data is not None, "the field was read in the film's channel")
    assert int(canvas.data.image[2, 0, 0]) == 102
    assert _window(w).channel_combo.currentText() == "mcherry"


def _choose(w, canvas, name):
    """Pick *name* in the window's *Channel* combo and wait for it to be drawn."""
    win = _window(w)
    canvas.data = None
    win.channel_combo.setCurrentIndex(win.channel_combo.findText(name))
    _until(w, lambda: canvas.data is not None, f"{name} was read and drawn")
    return canvas.data


def _planes(data) -> list[int]:
    return [int(data.image[k, 0, 0]) for k in range(data.image.shape[0])]


def test_another_channel_is_drawn_from_the_stage_the_page_shows(volume_world):
    """The other channel's member follows the page's Stage: its corrected stack on Corrected, its raw stack on Raw. The fixture's
    two stacks differ in every pixel (raw plane k reads 100 + k, corrected 200 + k). Wrong implementations: always the corrected
    member (Raw draws 200s), always the raw one (Corrected draws 100s)."""
    import tifffile

    from review.data import image_discovery as D

    w = volume_world
    _second_channel(w)
    tifffile.imwrite(w.raw_path.parent / "A01_mCherry_F001_0_tophat.tif",
                     np.stack([np.full((H5, W5), 200 + k, np.uint16) for k in range(5)]),
                     photometric="minisblack", metadata={"axes": "ZYX"})
    D.invalidate_decode_cache()
    assert w.ctx.state.review_image.image_source == "corrected"
    canvas = _open_with_canvas(w, _passing())
    data = _choose(w, canvas, "mcherry")
    assert _planes(data) == [200, 201, 202, 203, 204]
    assert vc.RAW_PLANES not in _window(w).lines()
    _window(w).close()
    w.ctx.state.review_image.image_source = "raw"
    w.ctx.state.review_image.clear_caches()
    w.refresh()
    canvas = _open_with_canvas(w, _passing())
    assert _planes(_choose(w, canvas, "mcherry")) == [100, 101, 102, 103, 104]


def test_another_channel_is_drawn_in_its_saved_brightness_window_else_its_own_range(volume_world):
    """The other channel's brightness window is the one saved for it on the page (here 50 to 150, wider than its data's 100 to 104);
    with none saved, or an empty one, the data's own range. Wrong implementations: always the data's range (the saved window is
    ignored), or the page channel's window."""
    w = volume_world
    _second_channel(w)
    lut = w.ctx.state.image_view.lut_by_channel
    lut["mcherry"] = (50.0, 150.0)
    canvas = _open_with_canvas(w, _passing())
    assert _choose(w, canvas, "mcherry").clim == (50.0, 150.0)
    _choose(w, canvas, "gfp")
    lut.pop("mcherry")
    assert _choose(w, canvas, "mcherry").clim == (100.0, 104.0)
    _choose(w, canvas, "gfp")
    lut["mcherry"] = (80.0, 80.0)                                       # an empty window is no window
    assert _choose(w, canvas, "mcherry").clim == (100.0, 104.0)


def test_the_window_holds_no_bridge_once_its_jobs_have_landed(volume_world):
    """``View3dState.bridges`` holds only the jobs under way. Wrong implementation: every read and prepare kept for ever."""
    w = volume_world
    _second_channel(w)
    canvas = _open_with_canvas(w, _passing())
    for name in ("mcherry", "gfp", "mcherry"):
        _choose(w, canvas, name)
    _until(w, lambda: not w.ctx.state.view_3d.bridges, "every bridge was let go once it delivered")
    assert w.ctx.state.view_3d.bridges == []


def test_a_film_channel_with_no_stack_opens_the_page_s_channel_and_says_so(volume_world):
    """The track viewer asks for its film's channel; where that channel has no stack in the field the window still opens, on the
    page's channel, and says which it drew. Wrong implementations: refusing to open (the status line's bare "could not be
    opened"), or opening on the page's channel with no word."""
    w = volume_world
    _second_channel(w)
    w.ctx.state.view_3d.verdict = _passing()
    canvas = _Canvas()
    from review.features.view_3d import window_view

    real = window_view.View3dWindow._ensure_canvas
    window_view.View3dWindow._ensure_canvas = lambda self: setattr(self, "canvas", self.canvas or canvas)
    try:
        assert w.ctx.features.query("view_3d.open", w.ctx, "cy5", default=False) is True
    finally:
        window_view.View3dWindow._ensure_canvas = real
    _until(w, lambda: canvas.data is not None, "the page's channel was read")
    win = _window(w)
    assert win.src.channel == "gfp"
    assert "CY5 has no stack of two or more planes in this field, so GFP is drawn." in win.lines()
    _choose(w, canvas, "mcherry")                                       # a channel the user picks is drawn as asked: no note
    assert not any("so GFP is drawn" in line for line in win.lines())


def test_a_channel_with_no_stack_in_this_field_says_so_and_draws_nothing(volume_world):
    w = volume_world
    _second_channel(w)
    w.ctx.state.channel.fluor_channels = ["gfp", "mcherry", "cy5"]      # cy5 has no file
    _open_with_canvas(w, _passing())
    win = _window(w)
    win.channel_combo.setCurrentIndex(win.channel_combo.findText("cy5"))
    assert win.prepared is None
    assert "CY5 has no stack of two or more planes in this field." in win.lines()


def _no_stack_lines_hold(w, win, canvas):
    """After CY5 (no stack here) was picked: nothing drawn, the CY5 line still said, and the title naming CY5."""
    page_wait(w)
    w.qtbot.wait(300)
    assert canvas.data is None, "the old channel's picture was drawn while CY5 is chosen"
    assert "CY5 has no stack of two or more planes in this field." in win.lines()
    assert win.windowTitle() == "3-D view: A01 · field F001 · t 0 · CY5"


def test_a_channel_with_no_stack_picked_while_the_old_channel_is_read_draws_nothing_when_the_read_lands(volume_world, monkeypatch):
    """GFP is being read when CY5 (no stack in this field) is picked. Wrong implementation: the target kept, so GFP's read lands,
    is drawn under the CY5 choice and wipes the CY5 line (the window then contradicts itself)."""
    import threading

    from review.features.image_browser.review_image import _side_views_page as page

    w = volume_world
    _second_channel(w)
    w.ctx.state.channel.fluor_channels = ["gfp", "mcherry", "cy5"]
    released, started = threading.Event(), threading.Event()
    real_read = page.read_stack

    def held_read(ctx, src, flat=page.NO_FLAT):
        started.set()
        released.wait(10)
        return real_read(ctx, src, flat)

    monkeypatch.setattr(page, "read_stack", held_read)
    try:
        canvas = _open_without_waiting(w, _passing())
        win = _window(w)
        _until(w, started.is_set, "GFP's read started")
        win.channel_combo.setCurrentIndex(win.channel_combo.findText("cy5"))
    finally:
        released.set()
    _no_stack_lines_hold(w, win, canvas)
    data = _choose(w, canvas, "mcherry")                             # the window's field is kept for the next channel
    assert _planes(data) == [100, 101, 102, 103, 104]


def test_a_channel_with_no_stack_picked_while_the_old_flat_field_is_built_draws_nothing_when_it_lands(volume_world, monkeypatch):
    """GFP's flat-field is being built when CY5 is picked. Wrong implementation: the waiter finds its target unchanged and reads and
    draws GFP when the build lands."""
    _field, gate = _held_flat_build(monkeypatch)
    w = _flatfield_world(volume_world, "basic")
    _second_channel(w)
    w.ctx.state.channel.fluor_channels = ["gfp", "mcherry", "cy5"]
    try:
        canvas = _open_without_waiting(w, _passing())
        win = _window(w)
        _until(w, lambda: vc.FLAT_BUILDING in win.lines(), "the window waits for GFP's flat-field")
        win.channel_combo.setCurrentIndex(win.channel_combo.findText("cy5"))
    finally:
        gate.set()
    _until(w, lambda: not w.ctx.state.review_image.flatfield_waiters, "every waiter was called")
    _no_stack_lines_hold(w, win, canvas)


def test_a_channel_with_no_stack_picked_during_the_graphics_check_draws_nothing_when_the_verdict_lands(volume_world, monkeypatch):
    """The graphics check is still running when CY5 is picked. Wrong implementation: the passing verdict loads the old GFP target."""
    import threading

    from review.features.view_3d import controller, window_view

    w = volume_world
    _second_channel(w)
    w.ctx.state.channel.fluor_channels = ["gfp", "mcherry", "cy5"]
    gate = threading.Event()
    monkeypatch.setattr(controller, "run_probe", lambda *a, **k: (gate.wait(10), _passing())[1])
    canvas = _Canvas()
    monkeypatch.setattr(window_view.View3dWindow, "_ensure_canvas", lambda self: setattr(self, "canvas", self.canvas or canvas))
    _btn(w).click()
    win = _window(w)
    win.channel_combo.setCurrentIndex(win.channel_combo.findText("cy5"))
    gate.set()
    _until(w, lambda: w.ctx.state.view_3d.verdict is not None, "the verdict landed")
    _no_stack_lines_hold(w, win, canvas)


# ── a result for a target that has moved is dropped ──────────────────────────────────────────────────────────────────

def test_a_field_prepared_after_the_window_moved_on_is_not_drawn_and_a_moved_read_is_not_prepared(volume_world, monkeypatch):
    import dataclasses
    import threading

    from review.features.view_3d import controller
    from review.features.view_3d import collect as view_collect

    w = volume_world
    gate, started, finished = threading.Event(), threading.Event(), threading.Event()
    real = view_collect.prepare

    def slow_prepare(*a, **k):
        started.set()
        gate.wait(10)
        try:
            return real(*a, **k)
        finally:
            finished.set()

    monkeypatch.setattr(controller, "prepare", slow_prepare)
    canvas = _open_without_waiting(w, _passing())
    win = _window(w)
    _until(w, started.is_set, "the field's preparing started")
    win.src = dataclasses.replace(win.src, fov="F002")            # a re-target while the surfaces are being built
    gate.set()
    _until(w, finished.is_set, "the preparing finished")
    w.qtbot.wait(300)
    assert canvas.data is None, "F001's surfaces were not drawn under F002's title"

    # A read that lands for a target that moved never reaches prepare at all.
    calls = []
    monkeypatch.setattr(controller, "prepare", lambda *a, **k: calls.append(1))
    from review.features.image_browser.review_image import _side_views_page as page

    released, read_started, read_done = threading.Event(), threading.Event(), threading.Event()
    real_read = page.read_stack

    def slow_read(ctx, src, flat=page.NO_FLAT):
        read_started.set()
        released.wait(10)
        try:
            return real_read(ctx, src, flat)
        finally:
            read_done.set()

    monkeypatch.setattr(page, "read_stack", slow_read)
    win.target(page.stack_source(w.ctx))
    controller.load(w.ctx)
    _until(w, read_started.is_set, "the read started")
    win.src = dataclasses.replace(win.src, fov="F003")
    released.set()
    _until(w, read_done.is_set, "the read finished")
    w.qtbot.wait(300)
    assert calls == [], "a read for a field that is no longer the target is not prepared"


# ── what the window's own controls do ────────────────────────────────────────────────────────────────────────────────

def test_a_new_z_stretch_refits_the_view_and_keeps_the_angle_the_user_turned_to(volume_world):
    """Wrong implementation: ``reset_view`` on a stretch, which puts the camera back to its first angle."""
    w = volume_world
    canvas = _open_with_canvas(w, _passing())
    win = _window(w)
    before = canvas.resets
    win.stretch_combo.setCurrentIndex(win.stretch_combo.findData(4))
    assert canvas.fits == 1 and canvas.resets == before
    win.reset_btn.click()
    assert canvas.resets == before + 1                              # the button still puts the view back


def test_the_show_choice_decides_which_of_the_limit_lines_are_said(volume_world):
    """*Masks* lines (S-W4, S-W5) describe the surfaces, so *Image* alone does not print them. Wrong implementation: printed
    whatever is shown."""
    from review.features.view_3d.collect import Prepared

    w = volume_world
    canvas = _open_with_canvas(w, _passing())
    win = _window(w)
    meshes = vc.Meshes(np.zeros((0, 3), np.float32), np.zeros((0, 3), np.int32), np.zeros((0,), np.int32), (1,), (2,), (3, 4), 4, 10)
    win.prepared = Prepared(canvas.data.image, (0.0, 1.0), meshes, canvas.data.labels, 1, 2048)
    both = ["Masks: 1 of 4 cells drawn (limit 10 faces).", "2 cells are too small to draw at this size."]
    for index, text in ((win.show_combo.findData(vc.BOTH), "both"), (win.show_combo.findData(vc.MASKS), "masks")):
        win.show_combo.setCurrentIndex(index)
        assert all(line in win.lines() for line in both), text
    win.show_combo.setCurrentIndex(win.show_combo.findData(vc.IMAGE))
    assert not any(line in win.lines() for line in both)
    assert canvas.shows[-1] == vc.IMAGE


def test_the_tool_row_button_is_disabled_for_a_field_of_one_plane_and_says_why(volume_world):
    from types import SimpleNamespace

    from review.core.z_bar_view import ONE_PLANE
    from review.features.image_browser.review_image import _view_3d_entry as entry

    w = volume_world
    btn = _btn(w)
    assert btn.isEnabled() and btn.toolTip() == vc.BUTTON_TIP
    entry.sync(w.ctx, SimpleNamespace(stacks=True, depth=1))
    assert not btn.isEnabled() and btn.toolTip() == ONE_PLANE
    entry.sync(w.ctx, SimpleNamespace(stacks=True, depth=5))
    assert btn.isEnabled() and btn.toolTip() == vc.BUTTON_TIP


def test_the_3d_button_follows_the_page_to_the_field_it_shows_after_a_cell_is_opened(qtbot, tmp_path):
    """The track viewer's *Open in 3-D view* puts Segmentation on the cell's field (``image_browser.show_cell``) and then opens the
    window on what the page shows. With two fields, the window must name the second after that call (it reads the page's field,
    so a page that did not move would put the 3-D view on the wrong one)."""
    import re

    from review.data import image_discovery as D
    from review.features.image_browser.review_image import _navigate
    from review.features.image_browser.review_image import _side_views_page as page
    from tests.test_side_views_page import VOLUME
    from tests.test_zstack_segmentation import _World, _write_2d, _write_mask, _write_stack

    w = _World(qtbot, tmp_path, block=VOLUME, depth=5)
    try:
        _write_stack(tmp_path / "A01_GFP_F002_0.tif", 5)
        _write_2d(tmp_path / "A01_GFP_F002_0_tophat.tif", 20)
        _write_mask(tmp_path / "A01_mask_F002_0.tif")
        D.invalidate_decode_cache()
        w.ctx.state.dataset.fov_tp_extractor = lambda stem: re.search(r"_(F\d{3})_(\d+)", stem).groups()
        assert page.stack_source(w.ctx).fov == "F001"
        assert _navigate.show_cell(w.ctx, "A01", "F002", "0", "1") is True
        src = page.stack_source(w.ctx)
        assert (src.well, src.fov, src.tp) == ("A01", "F002", "0")
        assert "F002" in src.fields.stack_ref.full_path_str and "F001" not in src.fields.stack_ref.full_path_str
        assert w.ctx.features.query("view_3d.open", w.ctx, default=False) is True
        assert _window(w).windowTitle() == "3-D view: A01 · field F002 · t 0 · GFP"
    finally:
        page.wait_for_reads(w.ctx)
        D.invalidate_decode_cache()


# ── the window keeps its own field ───────────────────────────────────────────────────────────────────────────────────

def test_a_channel_change_reads_the_window_s_own_field_after_the_page_has_moved_on(qtbot, tmp_path):
    """Two fields, each with GFP and mCherry. The window opens on F001, the Segmentation page then moves to F002, and the user
    picks mCherry: the window reads mCherry of F001, its own field. Wrong implementation: the channel read through the page's
    shown field, which moved the window to F002 (the reviewer's probe: ``3-D view: A01 · field F002 · t 0 · MCHERRY``)."""
    import re

    import tifffile

    from review.data import image_discovery as D
    from review.features.image_browser.review_image import _navigate
    from review.features.image_browser.review_image import _side_views_page as page
    from tests.test_side_views_page import VOLUME
    from tests.test_zstack_segmentation import _World, _write_2d, _write_mask, _write_stack

    w = _World(qtbot, tmp_path, block=VOLUME, depth=5)
    try:
        _write_stack(tmp_path / "A01_GFP_F002_0.tif", 5)
        _write_2d(tmp_path / "A01_GFP_F002_0_tophat.tif", 20)
        _write_mask(tmp_path / "A01_mask_F002_0.tif")
        for fov, base in (("F001", 100), ("F002", 300)):           # the two fields' mCherry planes differ in every pixel
            tifffile.imwrite(tmp_path / f"A01_mCherry_{fov}_0.tif",
                             np.stack([np.full((H5, W5), base + k, np.uint16) for k in range(5)]),
                             photometric="minisblack", metadata={"axes": "ZYX"})
        D.invalidate_decode_cache()
        w.ctx.state.dataset.fov_tp_extractor = lambda stem: re.search(r"_(F\d{3})_(\d+)", stem).groups()
        w.ctx.state.channel.fluor_channels = ["gfp", "mcherry"]
        canvas = _open_with_canvas(w, _passing())
        win = _window(w)
        assert win.src.fov == "F001"
        assert _navigate.show_cell(w.ctx, "A01", "F002", "0", "1") is True
        assert page.stack_source(w.ctx).fov == "F002", "the page has moved on"
        data = _choose(w, canvas, "mcherry")
        assert (win.src.fov, win.src.channel) == ("F001", "mcherry")
        assert win.windowTitle() == "3-D view: A01 · field F001 · t 0 · MCHERRY"
        assert _planes(data) == [100, 101, 102, 103, 104]
        _choose(w, canvas, "gfp")                                    # back to the page's channel: still the window's field
        assert win.src.fov == "F001" and "F001" in win.src.stack_ref.full_path_str
    finally:
        page.wait_for_reads(w.ctx)
        D.invalidate_decode_cache()


def test_another_channel_is_drawn_in_its_own_colour_never_the_page_channel_s(volume_world):
    """The page draws GFP in green; mCherry, picked in the window, is drawn in the colour saved for mCherry, else white. Wrong
    implementation: every channel in the page channel's tint (mCherry painted green)."""
    w = volume_world
    _second_channel(w)
    w.ctx.state.review_image.tint_color = (0, 255, 0)
    canvas = _open_with_canvas(w, _passing())
    assert canvas.kwargs["tint"] == (0, 255, 0)                     # the page's channel: the page's colour
    w.ctx.state.image_view.set_tint("mcherry", (255, 0, 255))
    _choose(w, canvas, "mcherry")
    assert canvas.kwargs["tint"] == (255, 0, 255)
    _choose(w, canvas, "gfp")
    w.ctx.state.image_view.set_tint("mcherry", None)
    _choose(w, canvas, "mcherry")
    assert canvas.kwargs["tint"] == (255, 255, 255)


# ── a target that moves on while the flat-field is built ─────────────────────────────────────────────────────────────

def _held_flat_build(monkeypatch):
    """Hold every flat-field build on an event; return (the field it returns, the event)."""
    import threading

    from review.features.image_browser.review_image import collect

    field = _ramp()
    gate = threading.Event()

    def held(*_a, **_k):
        gate.wait(20)
        return field, ""

    monkeypatch.setattr(collect, "_estimate_flatfield", held)
    return field, gate


def _record_reads(monkeypatch):
    """Record the field and channel of every read the controller starts (its ``_read``), still starting it."""
    from review.features.view_3d import controller

    reads = []
    real = controller._read

    def recording(ctx, win, src, read, flat):
        reads.append((src.fov, src.channel))
        return real(ctx, win, src, read, flat)

    monkeypatch.setattr(controller, "_read", recording)
    return reads


def test_a_window_re_targeted_while_the_flat_field_is_built_reads_only_its_new_target(volume_world, monkeypatch):
    """The window waits on GFP's flat-field, then the user picks mCherry; when the builds land only mCherry is read. Wrong
    implementation: the first waiter, called back after the re-target, also reads GFP (a whole field decoded for nothing, and a
    race for which picture is drawn last)."""
    field, gate = _held_flat_build(monkeypatch)
    w = _flatfield_world(volume_world, "basic")
    _second_channel(w)
    reads = _record_reads(monkeypatch)
    try:
        canvas = _open_without_waiting(w, _passing())
        win = _window(w)
        _until(w, lambda: vc.FLAT_BUILDING in win.lines(), "the window waits for GFP's flat-field")
        win.channel_combo.setCurrentIndex(win.channel_combo.findText("mcherry"))
        assert win.src.channel == "mcherry"
        assert reads == [], "nothing is read while the fields are being built"
    finally:
        gate.set()
    _until(w, lambda: canvas.data is not None, "mCherry was read once its field landed")
    _until(w, lambda: not w.ctx.state.review_image.flatfield_waiters, "every waiter was called")
    page_wait(w)
    assert reads == [("F001", "mcherry")]
    assert int(canvas.data.image[0, 0, 0]) == pytest.approx(100 / field[0, 0])


def test_on_the_flat_field_stage_another_channel_is_divided_by_its_own_field(volume_world, monkeypatch):
    """On the flat-field Stage each channel has its own field. The window opens on GFP (the page's channel) and the user picks
    mCherry: mCherry's planes are divided by mCherry's field. Wrong implementation: the field of the page's channel (GFP's),
    which an estimate returning one field for every channel cannot tell apart (review r18rev6, mutation M4)."""
    from review.features.image_browser.review_image import collect

    fields = {"gfp": _ramp(), "mcherry": _ramp()[:, ::-1].copy()}
    asked = []

    def per_channel(_ctx, _mode, chan, *_a, **_k):
        asked.append(str(chan).lower())
        return fields[str(chan).lower()], ""

    monkeypatch.setattr(collect, "_estimate_flatfield", per_channel)
    w = _flatfield_world(volume_world, "basic")
    _second_channel(w)
    canvas = _open_without_waiting(w, _passing())
    _until(w, lambda: canvas.data is not None, "GFP was drawn")
    page_wait(w)
    data = _choose(w, canvas, "mcherry")
    page_wait(w)
    assert "mcherry" in asked
    expected = np.float32(100) / fields["mcherry"]
    assert np.allclose(data.image[0], expected, rtol=1e-3), "mCherry is divided by mCherry's own field"
    assert not np.allclose(data.image[0], np.float32(100) / fields["gfp"], rtol=1e-3)


def page_wait(w):
    from review.features.image_browser.review_image import _side_views_page as page

    page.wait_for_reads(w.ctx)
    w.qtbot.wait(50)


# ── another dataset is loaded while the window is open ──────────────────────────────────────────────────────────────

def _load_another_dataset(w):
    """What the app's load does for this feature: its ``on_dataset_loaded`` hook, from the registry."""
    descriptor = w.ctx.features.get("3-D View")
    descriptor.on_dataset_loaded(w.ctx)


def test_a_dataset_load_drops_the_window_s_target_and_says_so(volume_world):
    """Wrong implementations: the old field kept on show (a click would then select a cell of the old dataset in the new one), or
    a channel change that reads the old target."""
    from review.core.cell_focus import focused_cell

    w = volume_world
    _second_channel(w)
    canvas = _open_with_canvas(w, _passing())
    win = _window(w)
    _load_another_dataset(w)
    assert win.src is None and win.prepared is None
    assert vc.DATASET_CHANGED in win.lines()
    assert win.windowTitle() == vc.BUTTON
    before = focused_cell(w.ctx)
    win._picked(1)                                                   # a click that would have landed on the old field
    assert focused_cell(w.ctx) == before
    canvas.data = None
    win.channel_combo.setCurrentIndex(win.channel_combo.findText("mcherry"))
    w.qtbot.wait(200)
    assert canvas.data is None, "a channel change after the load reads nothing"
    assert vc.DATASET_CHANGED in win.lines()


def test_a_flat_field_waiter_of_the_old_dataset_starts_no_read(volume_world, monkeypatch):
    """The window waits on the flat-field build when another dataset is loaded; the build then lands and calls it back. Wrong
    implementation: the waiter asks again with the old target and reads the old field (divided by the new dataset's flat-field)."""
    _field, gate = _held_flat_build(monkeypatch)
    w = _flatfield_world(volume_world, "basic")
    reads = _record_reads(monkeypatch)
    try:
        canvas = _open_without_waiting(w, _passing())
        win = _window(w)
        _until(w, lambda: vc.FLAT_BUILDING in win.lines(), "the window waits for the flat-field")
        _load_another_dataset(w)
    finally:
        gate.set()
    _until(w, lambda: not w.ctx.state.review_image.flatfield_waiters, "the build called its waiters")
    page_wait(w)
    assert reads == []
    assert canvas.data is None
    assert vc.DATASET_CHANGED in win.lines() and vc.FLAT_BUILDING not in win.lines()


def test_a_strided_run_draws_its_cells_and_says_its_corrected_stack_holds_only_the_measured_planes(qtbot, tmp_path):
    """A stride of 2 over five planes: the labels of the three measured planes are placed on the raw stack's pages (so the cell has
    a surface, where the window used to call the masks mismatched), and the raw-planes line says the corrected stack holds the
    measured planes only, not that the run kept none."""
    from tests.test_side_views_page import _join_reads, _strided_world

    w = _strided_world(qtbot, tmp_path)
    try:
        canvas = _open_with_canvas(w, _passing())
        lines = _window(w).lines()
        assert vc.RAW_PLANES_MEASURED in lines and vc.RAW_PLANES not in lines
        assert canvas.data.masks == "" and canvas.data.meshes is not None
        assert canvas.data.labels.shape[0] == 5 and not canvas.data.labels[[1, 3]].any()
    finally:
        _join_reads(w)
