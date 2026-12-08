"""The shared fitting passes make text smaller only down to ``theme.PlotType.caption``.

``review.core.tick_fit`` shrank tick labels to 70% of their size and ``review.core.figure_fit`` sentences, keys and
axis labels to 60% (axis labels to 50% before breaking them), whatever size they started at: a 9 pt tick on a phone's
figure became 6.3 pt, a key 4.95 pt. Past the floor each pass has a better answer — break the words, turn the labels,
thin them, move the key — so the floor holds on every page that fits its figure, not only the Nanowells page where
the UX review measured it (``tests/test_nanowell_text_is_legible.py`` measures that page through the real app).
"""

from __future__ import annotations

import matplotlib
import pytest

matplotlib.use("Agg")

from matplotlib.backends.backend_agg import FigureCanvasAgg  # noqa: E402
from matplotlib.figure import Figure  # noqa: E402

from review.core import figure_fit  # noqa: E402
from review.core.tick_fit import fit_tick_labels  # noqa: E402
from ui import theme  # noqa: E402

FLOOR = theme.PlotType.caption


@pytest.fixture(autouse=True)
def _a_font_every_machine_has():
    with matplotlib.rc_context({"font.family": ["DejaVu Sans"]}):
        yield


def _figure(w_in: float, h_in: float = 3.0) -> Figure:
    fig = Figure(figsize=(w_in, h_in), dpi=100)
    FigureCanvasAgg(fig)
    return fig


def test_tick_labels_that_still_collide_are_not_shrunk_past_the_floor():
    fig = _figure(2.0)
    ax = fig.add_subplot(111)
    labels = [str(1000 * i) for i in range(1, 13)]           # cannot clear at any size this narrow
    ax.set_xlim(-0.5, 11.5)
    ax.set_xticks(range(12))
    ax.set_xticklabels(labels, fontsize=9.0)
    fit_tick_labels(fig)
    # 9 pt × 0.7 is 6.3 pt, the size the Trajectories ticks were drawn at on a phone.
    assert ax.get_xticklabels()[0].get_fontsize() == pytest.approx(FLOOR)


def test_a_tick_label_drawn_under_the_floor_is_not_made_smaller_still():
    fig = _figure(2.0)
    ax = fig.add_subplot(111)
    ax.set_xlim(-0.5, 11.5)
    ax.set_xticks(range(12))
    ax.set_xticklabels([str(1000 * i) for i in range(1, 13)], fontsize=5.0)
    fit_tick_labels(fig)
    assert ax.get_xticklabels()[0].get_fontsize() == pytest.approx(5.0)


def test_a_sentence_off_the_figure_is_broken_rather_than_shrunk_past_the_floor():
    fig = _figure(2.5)
    text = fig.text(0.02, 0.5, "A sentence far wider than this narrow figure can hold on one line at any size", fontsize=10.0)
    figure_fit.fit_text_inside(text, fig, fig.canvas.get_renderer())
    assert text.get_fontsize() == pytest.approx(FLOOR)           # 10 × 0.6 would be 6 pt
    assert "\n" in text.get_text()                                # and the words are broken to fit instead


def test_an_axis_label_longer_than_its_axis_stops_at_the_floor():
    fig = _figure(1.6, 1.6)
    ax = fig.add_subplot(111)
    ax.set_ylabel("A y label much longer than this very short axis", fontsize=9.0)
    figure_fit.fit_label_to_axis(ax, fig.canvas.get_renderer())
    assert ax.yaxis.label.get_fontsize() >= FLOOR - 1e-9           # 9 × 0.5 would be 4.5 pt


@pytest.mark.parametrize("ha, x, ends_aligned", (("left", 0.55, "left"), ("right", 0.45, "right"),
                                                  ("left", 0.85, "right"), ("right", 0.15, "left")))
def test_a_sentence_broken_to_fit_has_the_room_between_where_it_starts_and_the_figures_edge(ha, x, ends_aligned):
    """A note anchored a third of the way across a figure was broken to the figure's whole width, so its lines ran off the
    edge it started toward: the Tracking page's Motility note under a panel's left edge, on a phone. The room a line has
    is what is left on the side it grows into. Anchored past three quarters of the way across (or under a quarter, right
    aligned) less than a quarter of the figure is left, which a column of words cannot be held to without running off
    the figure (31 px of it, at the quarter's floor), so the sentence grows the other way and ends where it started."""
    fig = _figure(2.4, 3.0)
    t = fig.text(x, 0.5, "Displacement is drawn to a lag of 2.5 h, half the movie, not the 10.0 h asked for.", fontsize=FLOOR,
                 ha=ha)
    renderer = fig.canvas.get_renderer()
    assert figure_fit.fit_text_inside(t, fig, renderer)
    box = t.get_window_extent(renderer)
    assert box.x0 >= -0.5 and box.x1 <= fig.bbox.width + 0.5, (ha, box.x0, box.x1, fig.bbox.width)
    assert "\n" in t.get_text()
    assert t.get_horizontalalignment() == ends_aligned, (ha, x, t.get_horizontalalignment())
    again = t.get_text()
    figure_fit.fit_text_inside(t, fig, renderer)                       # drawn again: the same text, the same side
    assert (t.get_text(), t.get_horizontalalignment()) == (again, ends_aligned)
