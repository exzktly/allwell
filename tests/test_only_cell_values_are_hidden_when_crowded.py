"""``figure_fit.keep_values_apart`` hides a panel's words only when its renderer said they are cell values.

The pass makes a grid's cell values smaller together and, when even the smallest size leaves two overlapping, hides
them all with the note *Values not written: the cells are too small at this size*. It used to decide what a grid is
by counting: any panel with four or more texts. A Bar Plot's cluster headers and significance stars are four or more
texts, so on a narrow card both were hidden under a note about cells while the brackets stayed drawn.

The decision is the renderer's now (``figure_fit.mark_cell_value``). The first test draws a narrow bar figure with
the real header and bracket renderers and runs the real ``fit_words``; the others hold every renderer that writes
cell values to its marks, through its own drawing code, so a host that stopped marking would stop being fitted —
and its values would be fitted one at a time by ``fit_text_inside`` instead, which no test of the pass would see.
"""

from __future__ import annotations

import numpy as np
import pytest

pytest.importorskip("PySide6")


def _agg(w_in: float, h_in: float):
    import matplotlib

    matplotlib.use("agg")
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    from matplotlib.figure import Figure

    fig = Figure(figsize=(w_in, h_in), dpi=100)
    FigureCanvasAgg(fig)
    return fig


def _settle(fig) -> None:
    """Draw and fit until the passes change nothing, as ``keep_ticks_apart`` does on a card."""
    from review.core.figure_fit import fit_words

    for _ in range(6):
        fig.canvas.draw()
        if not fit_words(fig, fig.canvas.get_renderer()):
            return


def _notes(ax) -> list[str]:
    from review.core.figure_fit import HIDDEN_GID

    return [t.get_text().replace("\n", " ") for t in ax.texts if t.get_gid() == HIDDEN_GID]   # broken to fit, maybe


def test_a_narrow_bar_figure_keeps_its_significance_stars_and_cluster_headers():
    from review.features.barplot.renderer import annotate_group_key_headers
    from review.features.barplot._significance import draw_significance_brackets
    from tests.test_bar_significance import _app

    from types import SimpleNamespace

    keys = ["Control DMSO 0.1%", "Drug A 1uM + LPS", "Drug A 10uM", "Drug B 1uM", "Drug B 10uM", "Drug C 10uM"]
    xs = [float(i) for i in range(len(keys))]
    fig = _agg(3.0, 3.0)                                     # a phone-width card
    ax = fig.add_subplot(111)
    ax.bar(xs, [1, 2, 3, 2, 1, 2])
    ax.set_xlim(-0.5, 5.5)
    ax.set_ylim(0, 4)
    annotate_group_key_headers([ax], xs, keys)
    app = _app([{"a": keys[0], "b": keys[1], "p": 0.003, "p_adj": 0.003, "stat": "mean"},
                {"a": keys[2], "b": keys[3], "p": 0.04, "p_adj": 0.04, "stat": "mean"}])
    app._bar_xs_keys, app._bar_xs = keys, xs
    bars = [SimpleNamespace(key=k, has_mean=True, mean=m, spread=0.2, has_frac=False, frac=0.0, frac_spread=0.0)
            for k, m in zip(keys, [1, 2, 3, 2, 1, 2])]
    draw_significance_brackets(app._ctx, bars, ax_mean=ax)
    headers = [t for t in ax.texts if t.get_text() in keys]
    stars = [t for t in ax.texts if t.get_text() in ("**", "*")]
    assert len(headers) == 6 and sorted(t.get_text() for t in stars) == ["*", "**"], "the fixture drew what it means to"

    _settle(fig)
    assert [t.get_visible() for t in stars] == [True, True], "the significance stars were hidden"
    assert all(t.get_visible() for t in headers), "the cluster headers were hidden"
    assert _notes(ax) == [], "a bar figure was told its cells are too small"


def test_unmarked_crowded_texts_are_not_judged_a_grid():
    """The pass's own boundary: twenty-five overlapping texts nobody marked keep their size and stay visible."""
    from review.core import figure_fit

    fig = _agg(0.6, 0.6)
    ax = fig.add_axes((0.1, 0.1, 0.8, 0.8))
    for i in range(5):
        for j in range(5):
            ax.text(i / 5 + 0.1, j / 5 + 0.1, "1.00", fontsize=12, ha="center", va="center", transform=ax.transAxes)
    fig.canvas.draw()
    assert not figure_fit.keep_values_apart(fig, fig.canvas.get_renderer())
    assert all(t.get_visible() and t.get_fontsize() == 12 for t in ax.texts)
    assert _notes(ax) == []


def test_a_correlation_matrix_s_values_are_still_hidden_when_its_cells_are_too_small():
    """Multivariate's annotated matrices (``_annotated_matrix``: correlation, loadings, cluster profile, facet grid)."""
    from review.features.multivariate.renderer import _annotated_matrix

    def draw(size):
        fig = _agg(*size)
        ax = fig.add_axes((0.15, 0.15, 0.8, 0.8))
        mat = np.full((8, 8), -0.123)
        _annotated_matrix(ax, mat, cmap="RdBu_r", vmin=-1, vmax=1, row_labels=list("abcdefgh"),
                          col_labels=list("abcdefgh"), muted_fg="#555555", fmt="{:.2f}", annotate=True,
                          annot_color=lambda v: "#000000")
        values = [t for t in ax.texts if t.get_text() == "-0.12"]
        assert len(values) == 64
        return fig, ax, values

    # Wide cells, short rows: each value fits its cell's width, so ``_CellValue`` draws it, and the rows run
    # into each other at every size down to the smallest — which is this pass's to judge. (At 0.3 in tall the
    # rows part at 3.6 pt under the figure's own 100 dpi, so nothing is hidden; 0.15 in is crowded at any dpi.)
    fig, ax, values = draw((4.0, 0.15))
    _settle(fig)
    assert not any(t.get_visible() for t in values)
    # What the screen shows is the next draw: ``_CellValue`` decides its visibility at each draw, and must not undo
    # the crowding pass's hide beneath the note that says the values were not written.
    fig.canvas.draw()
    assert not any(t.get_visible() for t in values), "a redraw wrote the values the note says were not written"
    assert _notes(ax) == ["Values not written: the cells are too small at this size."]


def test_a_heat_map_s_cell_values_are_still_hidden_when_its_cells_are_too_small(qtbot, mini_dataset):
    """The Heat Map's name, value and ± lines in each cell, drawn by the real page over the mini dataset."""
    from matplotlib.backends.backend_agg import FigureCanvasAgg

    from review.features.heatmap.controller import redraw_heatmap
    from review.features.heatmap.layout_view import _ensure_sidebar_layout
    from tests._minimal_shell import build_page

    ctx, _window, _frame, _bands = build_page(qtbot, "Heat Map", mini_dataset)
    layout = _ensure_sidebar_layout(ctx)
    layout.resize(2, 2)
    for rc, well in (((0, 0), "A01"), ((0, 1), "A02"), ((1, 0), "B01"), ((1, 1), "B02")):
        layout.assign(*rc, [well])
    redraw_heatmap(ctx)
    fig, ax = ctx.widgets.get("_heatmap_fig"), ctx.widgets.get("_heatmap_ax")
    wells = [t for t in ax.texts if t.get_text() in ("A01", "A02", "B01", "B02")]
    assert len(wells) == 4, "the page wrote each cell's well name"
    FigureCanvasAgg(fig)                                   # measured off screen, at a size too small for the values
    fig.set_size_inches(0.3, 0.3)
    _settle(fig)
    assert not any(t.get_visible() for t in wells)
    assert _notes(ax) == ["Values not written: the cells are too small at this size."]
