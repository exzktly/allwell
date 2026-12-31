"""Segmentation's Colors page: three swatches adopted over the colours the drawing reads, and Reset colors as a spec.

The page is built when its row is pressed and deleted on leaving. The swatches show ``ReviewImageState``'s
``boundary_color`` / ``selected_color`` / ``tint_color`` — the fields ``display_view`` draws with — and picking one writes
that field, which the picker used to leave alone (it wrote a runtime scratch the drawing never read). Driven through the
real panel's row and swatches.
"""

from __future__ import annotations

import pytest

pytest.importorskip("PySide6")

NAMES = ("boundary", "selected", "tint")


@pytest.fixture
def panel(qtbot, monkeypatch):
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QSplitter, QVBoxLayout, QWidget

    from review.core import inspector_panels
    from review.features.image_browser.review_image import display_view
    from review.features.preview import panel_view
    from tests._minimal_shell import minimal_shell

    ctx, window = minimal_shell(qtbot)
    window._ctx, window._app_state, window._features = ctx, ctx.state, ctx.features
    frame = QWidget()
    QVBoxLayout(frame)
    split = QSplitter(Qt.Horizontal)
    split.addWidget(frame)
    window.setCentralWidget(split)
    window._h_pane = split
    window.resize(1200, 700)
    window.show()
    redraws = []
    monkeypatch.setattr(display_view, "refresh_review_image_ctx", lambda c: redraws.append(1))
    panel_view.build_review_image_panel(ctx, frame)
    assert inspector_panels.press(ctx.widgets.get("_review_colors_btn")), "the Colors row did not open"
    return ctx, window, redraws


def _swatches(ctx):
    return ctx.runtime.review_image.color_swatches


def test_each_swatch_shows_the_colour_the_drawing_reads(panel):
    ctx, _window, _redraws = panel
    assert set(_swatches(ctx)) == set(NAMES)
    for which in NAMES:
        assert tuple(_swatches(ctx)[which].color().getRgb()[:3]) == tuple(getattr(ctx.state.review_image, f"{which}_color"))


def test_a_colour_set_elsewhere_shows_on_the_open_page_after_a_refresh(panel):
    ctx, _window, _redraws = panel
    ctx.state.review_image.selected_color = (1, 2, 3)
    ctx.widgets.get("_review_image_binder").refresh()
    assert tuple(_swatches(ctx)["selected"].color().getRgb()[:3]) == (1, 2, 3)


def test_a_picked_colour_is_the_one_the_drawing_reads_and_repaints_the_image(panel):
    ctx, _window, redraws = panel
    _swatches(ctx)["tint"].pick("#102030")
    assert tuple(ctx.state.review_image.tint_color) == (16, 32, 48)
    assert tuple(_swatches(ctx)["tint"].color().getRgb()[:3]) == (16, 32, 48)
    assert redraws, "the image was not redrawn in the new colour"
    assert ctx.state.review_image.boundary_color == (255, 64, 64), "another element's colour moved"


def test_reset_colors_puts_all_three_back_and_the_swatches_show_it(panel):
    from PySide6.QtWidgets import QPushButton

    ctx, window, _redraws = panel
    for which in NAMES:
        _swatches(ctx)[which].pick("#010203")
    button = next(b for b in window.findChildren(QPushButton) if b.text() == "Reset colors")
    button.click()
    assert tuple(ctx.state.review_image.boundary_color) == (255, 64, 64)
    assert tuple(ctx.state.review_image.selected_color) == (255, 230, 64)
    assert tuple(ctx.state.review_image.tint_color) == (255, 255, 255)
    assert tuple(_swatches(ctx)["boundary"].color().getRgb()[:3]) == (255, 64, 64)


def test_leaving_the_page_deletes_it_and_the_next_opening_is_a_new_page_on_the_same_colours(panel):
    from review.core import inspector_panels, inspector_service

    ctx, _window, _redraws = panel
    ctx.state.review_image.boundary_color = (9, 8, 7)
    first = _swatches(ctx)["boundary"]
    inspector_service.pop(ctx)
    ctx.widgets.get("_review_image_binder").refresh()               # nothing left to repaint, and nothing raises
    assert inspector_panels.press(ctx.widgets.get("_review_colors_btn"))
    second = _swatches(ctx)["boundary"]
    assert second is not first
    assert tuple(second.color().getRgb()[:3]) == (9, 8, 7)
