"""Each row of wells on the Spatial page is at least ``renderer._MIN_PANEL_H_IN`` tall; the page scrolls instead.

The UX review, Spatial on a phone held upright: four wells stacked in one column shared a figure about one screen
tall, so each map was about 150 px with its x label against the next well's title (U8). The card now pins its figure
to ``least_height_px`` — rows × the least panel height, at the figure's DPI — every time the figure is drawn.

Driven through the real ``build_spatial_tab`` and a recompute, at a phone's width: a page that stopped pinning, or
pinned to one row, fails the height, whichever arrangement of rows the canvas's size gave; the pure function is held
to its arithmetic.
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
    return ctx, frame


def test_least_height_is_rows_times_the_least_panel_height():
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    from matplotlib.figure import Figure

    from review.features.spatial import renderer

    fig = Figure(figsize=(4.0, 7.0), dpi=100)
    FigureCanvasAgg(fig)
    fig._aw_spatial_shape = (4, 1)
    assert renderer.least_height_px(fig) == round(4 * renderer._MIN_PANEL_H_IN * 100)
    fig.set_dpi(170)                                  # a phone's type, raised by its DPI: more room asked for
    assert renderer.least_height_px(fig) == round(4 * renderer._MIN_PANEL_H_IN * 170)


def test_four_wells_pin_the_card_to_the_rows_they_are_drawn_in(shell, qtbot):
    """How the four wells are arranged follows the canvas's size once Qt has laid it out (four rows on a local
    offscreen screen, two by two on CI's), so the arrangement is read, not assumed: the card must hold every row it
    has, and it has more than one — a page that pinned to one row, or stopped pinning, fails."""
    from review.features.spatial import controller as spc
    from review.features.spatial import renderer
    from review.features.spatial.tab_view import build_spatial_tab

    ctx, frame = shell
    build_spatial_tab(ctx, frame)
    ctx.state.selection.selected_wells = {"A01", "A02", "B01", "B02"}
    canvas = ctx.widgets.get("_sp_canvas")
    card = ctx.widgets.get("_sp_card")
    frame.window().resize(432, 760)
    frame.window().show()
    qtbot.waitExposed(frame.window())
    canvas.figure.set_size_inches(4.06, 7.0)          # a phone's figure: taller than wide, so the wells stack
    spc.sp_recompute(ctx)
    renderer.render_spatial(ctx)
    canvas.draw()
    rows, cols = canvas.figure._aw_spatial_shape
    assert rows * cols >= 4 and rows > 1, (rows, cols)
    least = round(rows * renderer._MIN_PANEL_H_IN * canvas.figure.dpi / (canvas.device_pixel_ratio or 1.0))
    assert card.minimumHeight() == least + card.chromeHeight()


def test_a_window_shorter_than_the_rows_scrolls_them_and_lays_nothing_out_under_its_least(shell, qtbot):
    """The pinned rows are the card's least height, not the page's: the card sits in a scroll area, as every other
    plot page's does. Laid straight into the page, a 1280 × 720 tablet laid the page out under its least height, and
    the page's floor held every other page of the window to it (``SMALL_SCREEN_FIT_TRACKER.md`` F3). Wrong
    implementations: the card laid into the page (the page's least height is the rows'), or a scroll area that does
    not resize its widget (the card is not laid out at all)."""
    from PySide6.QtWidgets import QScrollArea

    from review.features.spatial import controller as spc
    from review.features.spatial import renderer
    from review.features.spatial.tab_view import build_spatial_tab
    from tests._layout_checks import laid_out_under_least

    ctx, frame = shell
    build_spatial_tab(ctx, frame)
    ctx.state.selection.selected_wells = {"A01", "A02", "B01", "B02"}
    canvas, card = ctx.widgets.get("_sp_canvas"), ctx.widgets.get("_sp_card")
    window = frame.window()
    window.resize(432, 760)
    window.show()
    qtbot.waitExposed(window)
    canvas.figure.set_size_inches(4.06, 7.0)
    spc.sp_recompute(ctx)
    renderer.render_spatial(ctx)
    canvas.draw()
    qtbot.waitUntil(lambda: card.minimumHeight() > 0)
    tall = card.minimumHeight()
    window.resize(432, max(200, tall // 2))
    qtbot.wait(50)
    assert frame.minimumSizeHint().height() < tall
    assert laid_out_under_least(window) == []
    assert card.height() >= tall
    scroll = ctx.widgets.get_or_none("_sp_scroll_canvas")
    assert isinstance(scroll, QScrollArea) and scroll.widget() is card
