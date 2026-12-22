"""The corner text of a phone's side-views figure stays inside the figure, whatever the width of the image (CLAUDE.md §7.10).

On a phone the strip is as wide as the image, and a tall narrow image makes a strip narrower than ``Z spacing unknown: planes drawn ×4``: the
text then ran off the left of the canvas (the every-page tour found it on the Playground of the ``stacks`` dataset, 16 px out).
"""
from __future__ import annotations

import numpy as np
import pytest

pytest.importorskip("matplotlib")

from matplotlib.backends.backend_agg import FigureCanvasAgg  # noqa: E402
from matplotlib.figure import Figure  # noqa: E402

from review.core import side_views_figure as fig  # noqa: E402
from review.domain import side_views as sv  # noqa: E402


def _draw(image_w: int, image_h: int, *, aspect=None, um=None, um_px=1.0, phone=True, px=(408, 700), note=""):
    stack = np.random.default_rng(0).integers(0, 1000, (6, image_h, image_w)).astype(np.uint16)
    region = sv.whole(image_w, image_h)
    cuts = sv.side_cuts(stack, image_w // 2, image_h // 2, region, sv.MAX)
    inp = fig.SideInputs(rgb=np.zeros((image_h, image_w, 3), np.uint8), cuts=cuts, depth=6, plane=2, plane_numbers=None, aspect=aspect,
                         um_per_plane=um, um_per_px=um_px, lut=(0.0, 1000.0), tint=(255, 255, 255), phone=phone, note=note)
    figure = Figure(figsize=(px[0] / 100, px[1] / 100), dpi=100)
    FigureCanvasAgg(figure)
    drawn = fig.draw_side_views(figure, inp, region)
    figure.canvas.draw()
    return figure, drawn


def _extents(figure):
    renderer = figure.canvas.get_renderer()
    return [(t.get_text(), t.get_window_extent(renderer)) for ax in figure.axes for t in ax.texts if t.get_text().strip()]


def test_the_phone_corner_text_is_inside_a_strip_narrower_than_its_sentence():
    figure, _ = _draw(12, 90)                                                  # a narrow, tall image: a strip narrower than the sentence
    xz = figure.axes[1] if len(figure.axes) > 1 else figure.axes[0]
    texts = _extents(figure)
    room = xz.get_window_extent(figure.canvas.get_renderer())
    assert room.width < 150, "the fixture's strip is narrower than the sentence at one line"
    for text, extent in texts:
        assert extent.x0 >= room.x0 - 1.5 and extent.x1 <= room.x1 + 1.5, f"{text!r} spans {extent.x0:.0f}..{extent.x1:.0f} in a strip {room.x0:.0f}..{room.x1:.0f}"
    assert "".join("".join(t.split()) for t, _e in texts).count("Zspacingunknown:planesdrawn×") == 1, "wrapped, not cut"


def test_a_sentence_that_fits_is_left_on_one_line():
    figure, _ = _draw(64, 40, px=(900, 700))
    lines = [t for t, _e in _extents(figure)]
    assert lines == ["Z spacing unknown: planes drawn ×" + lines[0].rsplit("×", 1)[1]], lines


@pytest.mark.parametrize("dpi", [100.0, 200.0])
def test_a_surface_sized_by_width_gets_the_layout_the_figure_is_then_drawn_with(dpi):
    """``fitted_height`` and ``xy_width`` lay the figure out with the tick labels and dpi ``draw_side_views`` draws with, so a surface
    sized from them (the Tracking film) gets an XY panel and strips exactly where they are then drawn. Plane numbers in the hundreds make
    the labels wider than counting from 1 would, and a dpi of 200 makes them twice as wide: either difference moves the panel."""
    image_w, image_h, depth, width = 80, 60, 6, 520
    numbers = (101, 103, 105, 107, 109, 111)
    stack = np.random.default_rng(1).integers(0, 1000, (depth, image_h, image_w)).astype(np.uint16)
    region = sv.whole(image_w, image_h)
    height = fig.fitted_height(width, region, depth, 1.5, 2.0, False, dpi, numbers)
    inp = fig.SideInputs(rgb=np.zeros((image_h, image_w, 3), np.uint8), cuts=sv.side_cuts(stack, 40, 30, region, sv.CUT), depth=depth,
                         plane=1, plane_numbers=numbers, aspect=1.5, um_per_plane=2.0, um_per_px=2.0 / 1.5, lut=(0.0, 1000.0), tint=(255, 255, 255))
    figure = Figure(figsize=(width / dpi, height / dpi), dpi=dpi)
    FigureCanvasAgg(figure)
    lay = fig.draw_side_views(figure, inp, region)["layout"]
    assert lay["xy"][2] == pytest.approx(fig.xy_width(width, region, depth, 1.5, 2.0, False, dpi, numbers), abs=1e-6)
    left, top, _w, h = lay["xz"]
    assert top + h + fig._PAD == pytest.approx(height, abs=1.0), "the figure is exactly as tall as its contents"
    assert left == pytest.approx(fig._PAD + fig._tick_label_px(["101", "107", "111"], dpi))   # pages 0, 3, 5
