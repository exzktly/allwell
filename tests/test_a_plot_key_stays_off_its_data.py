"""A plot key that had no place clear of its data (UX review U8, the user's choice: per plot).

Distribution: four wells' histograms whose bars reach the top of the axis across its width left matplotlib's "best"
placement no clear place, and the key was written over the bars. The axis is now raised until the key fits above the
tallest bar or curve (``distribution._key_room``), measured once the panel has its size. Driven through the real
``build_distribution_tab`` and redraw on the mini dataset, where the key covers bars without it.

Line Graphs: the Fraction panel's key repeated the Mean panel's — same series, same colours — over an area shaded
under every curve; the Fraction and N keys are off until the user right-clicks the panel
(``plot_state.default_legend``).
"""

from __future__ import annotations

import pytest

pytest.importorskip("PySide6")


@pytest.fixture
def shell(qtbot, mini_dataset_shape):
    from PySide6.QtWidgets import QHBoxLayout, QWidget

    from tests._minimal_shell import load_dataset, minimal_shell

    ctx, window = minimal_shell(qtbot)
    window._ctx, window._app_state, window._features = ctx, ctx.state, ctx.features
    load_dataset(ctx, mini_dataset_shape)
    frame = QWidget()
    QHBoxLayout(frame)
    window.setCentralWidget(frame)
    window.resize(1200, 800)
    window.show()
    qtbot.waitExposed(window)
    return ctx, frame


def test_the_distribution_key_sits_above_the_tallest_bar(shell):
    from review.features.distribution import controller as dist
    from review.features.distribution.tab_view import build_distribution_tab

    ctx, frame = shell
    build_distribution_tab(ctx, frame)
    ctx.state.selection.selected_wells = {"A01", "A02", "B01", "B02"}
    dist.redraw_distribution(ctx)
    fig = ctx.widgets.get("_distribution_fig")
    fig.canvas.draw()
    ax = ctx.widgets.get("_distribution_ax")
    renderer = fig.canvas.get_renderer()
    key = ax.get_legend().get_window_extent(renderer)
    bars = [p.get_window_extent(renderer) for p in ax.patches if p.get_visible() and p.get_height() > 0]
    assert bars, "the fixture must draw bars"
    under_key = [b for b in bars if b.x1 > key.x0 and b.x0 < key.x1]
    assert under_key, "the fixture must put bars under the key's span"
    assert max(b.y1 for b in under_key) <= key.y0, "a bar reaches into the key"


def test_only_the_mean_and_cdf_panels_draw_a_key_by_default():
    from review.core.plot_state import PlotState
    from review.features.lineplot import controller as lp

    assert PlotState().legend_visible == lp._DEFAULT_LEGEND_VISIBLE
    assert {k for k, on in lp._DEFAULT_LEGEND_VISIBLE.items() if on} == {"mean", "cdf"}
