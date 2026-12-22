"""The 3-D view in the whole app: the real ``ReviewApp`` loads a stacks dataset, the Segmentation page's *3-D view* button is
pressed, and the window is read for what a person would see (tracker row R18, brief section 8.2). Slow lane: it builds the app.

The graphics check is the real one, run in its child process. Where it finds no OpenGL (the offscreen suite platform) the window
must say why; where it passes, the window's own canvas is used. The steps after it need a canvas, so without OpenGL the window is
opened once more with a passing verdict and a recording canvas in place of vispy's (``tests/test_view_3d_window.py``), and vispy
is not needed for any of it. The dataset is the every-page tour's ``stacks`` plate (``tests/_page_datasets.image_plate``): two
wells of five-plane stacks, one field, cells 1 and 2 in each well's mask.
"""

from __future__ import annotations

import pytest

pytest.importorskip("PySide6")
pytest.importorskip("tifffile")

import shiboken6

from review.features.view_3d import probe_compute as pc
from review.features.view_3d import window_view
from tests._page_datasets import STACK_PLANES, image_plate
from tests.test_view_3d_window import _Canvas, _passing

BUTTON = "_review_image_3d_btn"


def _spy_recolours(canvas, monkeypatch) -> list:
    """Every ``recolour`` the window hands *canvas*, the recording one or the real one."""
    seen: list = []
    real = canvas.recolour

    def recolour(focused):
        seen.append(focused)
        real(focused)

    monkeypatch.setattr(canvas, "recolour", recolour)
    return seen


def test_the_3d_view_opens_from_segmentation_follows_the_focused_cell_and_closes(qtbot, tmp_path, viewer_app, monkeypatch):
    from review.core.cell_focus import focus_cell

    out = image_plate(tmp_path / "stacks", planes=STACK_PLANES, handling="max") / "out"
    app = viewer_app
    app._load_path(out)
    ctx = app._ctx
    app.resize(1600, 1000)                       # wide enough that the tool row keeps its button out of the overflow menu
    app.show()
    qtbot.waitExposed(app)
    # The user's way in: a cell is shown in Segmentation (A01, its field, cell 1), then the page's button is pressed.
    assert ctx.features.query("image_browser.show_cell", ctx, "A01", "F001", "0h", "1", default=False)
    button = ctx.widgets.get(BUTTON)
    qtbot.waitUntil(lambda: button.isEnabled() and button.isVisible(), timeout=20000)
    st = ctx.state.view_3d

    button.click()
    win = st.window
    assert win is not None and win.isVisible()
    assert (win.src.well, win.src.fov, win.src.tp) == ("A01", "F001", "0")
    qtbot.waitUntil(lambda: st.verdict is not None, timeout=int((pc.TIMEOUT_S + 10) * 1000))
    if not st.verdict.ok:
        # No OpenGL here: the window stays open on its fallback page and says why.
        assert win.pages.currentIndex() == window_view.FALLBACK
        assert st.verdict.sentence and st.verdict.sentence in win.fallback_label.text()
        win.close()
        assert st.window is None
        qtbot.waitUntil(lambda: not shiboken6.isValid(win), timeout=5000)      # closing deletes it
        st.verdict = _passing()

        def recording(self):
            if self.canvas is None:
                self.canvas = _Canvas()

        monkeypatch.setattr(window_view.View3dWindow, "_ensure_canvas", recording)
        button.click()
        win = st.window
        assert win is not None and win.isVisible()

    qtbot.waitUntil(lambda: win.prepared is not None and not st.bridges, timeout=60000)
    assert win.pages.currentIndex() == window_view.VIEW
    recolours = _spy_recolours(win.canvas, monkeypatch)

    # A cell picked somewhere else in the app: the window selects it, and nothing is selected for a cell of another field.
    focus_cell(ctx, "A01", "F001", "0", 2)
    assert recolours[-1:] == [2]
    assert not any("another field" in line for line in win.lines())
    focus_cell(ctx, "A02", "F001", "0", 1)
    assert recolours[-1:] == [None]
    assert "The selected cell is in another field (A02 · field F001 · t 0)." in win.lines()
    assert win.src.well == "A01"

    win.close()
    assert st.window is None
    qtbot.waitUntil(lambda: not shiboken6.isValid(win), timeout=5000)
