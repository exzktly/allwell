"""Plot text is drawn in the UI font with a fallback, and a label already on two lines is fitted line by line.

The style pass set every axis label, title and tick to the UI font alone (``plot_style.plot_font_family``, the bundled
Inter), and matplotlib draws a character with the first family that has it — so with one family, a character Inter
lacks had nowhere to go. The per-cell Scatter's "Nanowell ▸ Cell count" drew a missing-glyph box where the ▸ is
(tracker row B4). ``plot_style.plot_font_stack`` puts a face that has it after Inter.

``_fit_axis_label`` measured a label its renderer had already written on two lines as one string, newline included —
the "Glyph 10 missing" warning in the UI lane — and then returned it untouched however wide its lines were (row B5).

Name the wrong implementation that still passes: a stack whose fallback also lacks ▸ would still warn, so the test
reads matplotlib's own warning rather than the family list; a fit that re-wrapped the whole label as one paragraph
would also make every line fit, so the test pins that the short line is kept as written.
"""

from __future__ import annotations

import warnings

import pytest

pytest.importorskip("matplotlib")


@pytest.fixture
def inter(monkeypatch):
    """The plot font as the app has it: the bundled Inter registered with matplotlib and named by the theme."""
    from startup.app_fonts import register_mpl_ui_font
    from ui import theme

    name = register_mpl_ui_font()
    if not name:
        pytest.skip("the bundled UI font is not in this checkout")
    monkeypatch.setattr(theme.Typography, "family", name)
    return name


def _missing_glyphs(fig) -> list[str]:
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        fig.canvas.draw()
    return [str(w.message) for w in caught if "missing from font" in str(w.message)]


def test_a_label_with_a_character_the_ui_font_lacks_draws_it(inter):
    import matplotlib
    matplotlib.use("Agg")
    from matplotlib.figure import Figure

    from review.core import plot_style

    from matplotlib.backends.backend_agg import FigureCanvasAgg

    fig = Figure(figsize=(4, 3))
    FigureCanvasAgg(fig)               # a canvas that draws: a bare Figure's draw() does nothing and warns of nothing
    ax = fig.add_subplot()
    ax.set_ylabel("Nanowell ▸ Cell count")
    ax.set_title("A ─ B")
    plot_style._style_axis_typography(ax, 0, plot_style._AxisPrefs({}))
    assert ax.yaxis.label.get_fontfamily()[0] == inter, "the UI font is no longer the first choice"
    assert _missing_glyphs(fig) == []


def test_a_two_line_label_is_fitted_line_by_line():
    import matplotlib
    matplotlib.use("Agg")
    from matplotlib.figure import Figure

    from review.core import plot_style

    from matplotlib.backends.backend_agg import FigureCanvasAgg

    fig = Figure(figsize=(3, 3), dpi=100)
    FigureCanvasAgg(fig)
    ax = fig.add_subplot()
    renderer = fig.canvas.get_renderer()
    long_line = "GFP mean intensity of the cells above the threshold"
    ax.set_xlabel(f"Cell count\n{long_line}")

    def measure(label, text):
        return renderer.get_text_width_height_descent(text, label.get_fontproperties(), ismath=False)[0]

    room = measure(ax.xaxis.label, long_line) / 2
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        plot_style._fit_axis_label(ax.xaxis.label, room, measure)
    assert not [w for w in caught if "Glyph 10" in str(w.message)], "a newline was measured as a glyph"
    lines = ax.xaxis.label.get_text().split("\n")
    assert lines[0] == "Cell count", "a line that fits is kept as its renderer wrote it"
    assert len(lines) >= 3, f"the long line was not broken: {lines}"
    assert " ".join(lines[1:]) == long_line, "the long line lost or reordered words"
    assert all(measure(ax.xaxis.label, line) <= room * 1.15 for line in lines), "a line still runs past the room"
