"""The every-page render's plot checks fire on the defect each exists for, and stay quiet on a clean figure.

``tests/_layout_checks.py`` judges every canvas the page tour shows. A check that cannot fail reads as a clean
sweep, so each one is handed a figure holding its defect — a glyph the font has not got, a constrained layout that
gave up, a plot squeezed to a strip — and then a clean figure, and must tell the two apart.
"""

from __future__ import annotations

import pytest
from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg
from matplotlib.figure import Figure
from PySide6.QtWidgets import QApplication, QVBoxLayout, QWidget

from tests._layout_checks import figure_axes_squeezed, figure_layout_collapsed, figure_missing_glyphs

# The defects these figures are built to hold warn as they draw; the checks read those warnings themselves.
pytestmark = [pytest.mark.filterwarnings("ignore:Glyph 28450:UserWarning"),
              pytest.mark.filterwarnings("ignore:constrained_layout not applied:UserWarning")]


def _window(qtbot, fig, width=400, height=400):
    window = QWidget()
    qtbot.addWidget(window)
    layout = QVBoxLayout(window)
    layout.setContentsMargins(0, 0, 0, 0)
    canvas = FigureCanvasQTAgg(fig)
    layout.addWidget(canvas)
    window.resize(width, height)
    window.show()
    qtbot.waitExposed(window)
    QApplication.processEvents()          # the canvas's idle draw now, while it is alive, not after the test
    return window


def _plot(**adjust):
    fig = Figure(figsize=(4, 4), dpi=100)
    ax = fig.add_subplot(1, 1, 1)
    ax.plot([0, 1, 2], [1, 3, 2])
    if adjust:
        fig.subplots_adjust(**adjust)
    return fig, ax


def test_a_glyph_the_font_has_not_got_is_found(qtbot):
    fig, ax = _plot()
    ax.set_title("Nanowell \u6f22 Cell count")              # a CJK ideograph: no face matplotlib is given draws it
    found = figure_missing_glyphs(_window(qtbot, fig))
    assert [f.check for f in found] == ["glyph"]
    assert "28450" in found[0].detail                         # matplotlib names the glyph by its code point


def test_a_title_every_glyph_of_which_is_drawn_is_not_a_finding(qtbot):
    fig, ax = _plot()
    ax.set_title("Nanowell ▸ Cell count")
    assert figure_missing_glyphs(_window(qtbot, fig)) == []


def test_a_constrained_layout_that_gave_up_is_found(qtbot):
    fig = Figure(figsize=(1.2, 1.2), dpi=100, layout="constrained")
    ax = fig.add_subplot(1, 1, 1)
    ax.plot([0, 1], [0, 1])
    ax.set_ylabel("a label\n" * 12)                           # more lines than the figure is tall
    found = figure_layout_collapsed(_window(qtbot, fig, 120, 120))
    assert [f.check for f in found] == ["layout collapsed"]


def test_a_constrained_layout_with_room_is_not_a_finding(qtbot):
    fig = Figure(figsize=(4, 4), dpi=100, layout="constrained")
    fig.add_subplot(1, 1, 1).plot([0, 1], [0, 1])
    assert figure_layout_collapsed(_window(qtbot, fig)) == []


def test_a_plot_squeezed_to_a_strip_is_found(qtbot):
    fig, _ax = _plot(left=0.8, right=0.9)                     # 10 % of the canvas's width
    found = figure_axes_squeezed(_window(qtbot, fig))
    assert [f.check for f in found] == ["squeezed plot"]


def test_a_plot_filling_its_canvas_is_not_a_finding(qtbot):
    fig, _ax = _plot()
    assert figure_axes_squeezed(_window(qtbot, fig)) == []


def test_a_grid_of_small_panels_is_judged_per_panel(qtbot):
    fig = Figure(figsize=(4, 4), dpi=100)
    for i, ax in enumerate(fig.subplots(3, 4).flat):
        ax.plot([0, 1], [0, i])
    assert figure_axes_squeezed(_window(qtbot, fig)) == []


@pytest.mark.parametrize("width", [60, 100])
def test_a_canvas_too_small_to_judge_is_left_alone(qtbot, width):
    fig, _ax = _plot(left=0.8, right=0.9)
    assert figure_axes_squeezed(_window(qtbot, fig, width, width)) == []


@pytest.mark.parametrize(("left", "right", "squeezed"), [(0.65, 0.95, False), (0.75, 0.95, True)])
def test_the_line_is_a_quarter_of_the_canvas(qtbot, left, right, squeezed):
    """30 % of the width passes and 20 % does not: ``AXES_SHARE_MIN`` is 0.25."""
    fig, _ax = _plot(left=left, right=right)
    assert bool(figure_axes_squeezed(_window(qtbot, fig))) is squeezed


def test_a_column_of_squeezed_panels_is_one_column(qtbot):
    """Panels stacked one above another share their left edge, so they are one column: three plots each 15 % wide
    are three squeezed plots, not one 45 % wide."""
    fig = Figure(figsize=(4, 4), dpi=100)
    for ax in fig.subplots(3, 1).flat:
        ax.plot([0, 1], [0, 1])
    fig.subplots_adjust(left=0.75, right=0.9)
    assert [f.check for f in figure_axes_squeezed(_window(qtbot, fig))] == ["squeezed plot"]


def test_a_colour_bar_is_not_a_panel_tagged_or_not(qtbot):
    """The Heat Map's structure with its colour bar untagged: a grid squeezed to a strip beside a divider-appended bar
    as wide as itself. Counted as a second column, the bar doubled the grid's share past the line."""
    import numpy as np
    from mpl_toolkits.axes_grid1 import make_axes_locatable

    fig = Figure(figsize=(4, 4), dpi=100)
    ax = fig.add_subplot(1, 1, 1)
    fig.subplots_adjust(left=0.6, right=0.9)                 # grid and bar about 15 % each, 29 % together
    im = ax.imshow(np.arange(96.0).reshape(8, 12), aspect="auto")
    fig.colorbar(im, cax=make_axes_locatable(ax).append_axes("right", "100%", pad=0.05))
    assert [f.check for f in figure_axes_squeezed(_window(qtbot, fig))] == ["squeezed plot"]


def test_an_image_s_own_shape_is_not_a_squeeze(qtbot):
    """A 2 x 24 image of square cells draws 26 px tall on a 400 px canvas because that is its shape: it is judged by
    the room its layout gave it."""
    import numpy as np

    fig = Figure(figsize=(4, 4), dpi=100)
    fig.add_subplot(1, 1, 1).imshow(np.arange(48.0).reshape(2, 24))
    assert figure_axes_squeezed(_window(qtbot, fig)) == []
