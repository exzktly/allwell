"""The every-page figure checks read a figure's text as a reader would: a legend the plot hides is not on the page.

Line Graphs stacks three panels and keeps a legend on the top one only, hiding the others. A hidden legend is never
drawn, so its entries are never placed and measure at the figure's corner (0, -6): the checks reported
"'A01' spans 0..29" on every dataset. Wrong implementation this rules out: reading every legend's entries whatever
the legend's visibility; and the one it keeps catching: a shown legend whose entry really runs off the figure.
"""
from __future__ import annotations

import pytest
from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg
from matplotlib.figure import Figure
from PySide6.QtWidgets import QVBoxLayout, QWidget

from tests._layout_checks import figure_text_outside, figure_text_overlap


@pytest.fixture
def window(qapp):
    win = QWidget()
    win.resize(600, 500)
    fig = Figure(figsize=(6, 5))
    canvas = FigureCanvasQTAgg(fig)
    QVBoxLayout(win).addWidget(canvas)
    win.show()
    qapp.processEvents()
    yield win, fig
    win.close()
    win.deleteLater()


def _panels(fig):
    top, bottom = fig.subplots(2, 1)
    for ax in (top, bottom):
        for name in ("A01", "A02"):
            ax.plot([0, 1], [0, 1], label=name)
        ax.legend()
    return top, bottom


def test_a_hidden_legend_s_entries_are_not_measured(window):
    win, fig = window
    _top, bottom = _panels(fig)
    bottom.get_legend().set_visible(False)
    assert figure_text_outside(win) == []
    assert figure_text_overlap(win) == []


def test_a_shown_legend_running_off_the_figure_is_still_found(window):
    win, fig = window
    top, _bottom = _panels(fig)
    top.legend(loc="center left", bbox_to_anchor=(1.5, 0.5))
    assert any("A01" in f.detail for f in figure_text_outside(win))
