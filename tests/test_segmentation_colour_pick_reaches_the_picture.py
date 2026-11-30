"""The Segmentation colours, through the real pick path and the real draw (full app: one file, one test)."""

from __future__ import annotations

import pytest

from tests.test_show_cell_in_segmentation import app  # noqa: F401 — the fixture: a loaded app with a 1024 px field

pytestmark = pytest.mark.qt


def test_a_colour_chosen_on_the_colour_page_is_the_colour_the_picture_is_drawn_in(app, qtbot):
    """The app's own path: the Colors page's swatch asks ``pick_review_image_color`` for the colour page, the person
    chooses a colour on it, and its apply writes ``ReviewImageState.boundary_color``, which the drawing reads. Driven
    through the real swatch, the real colour page and the real draw; the neighbour's one-pixel outline is the colour."""
    from review.core import inspector_panels, inspector_service
    from review.features.image_browser.review_image import controller as ric
    from tests.test_show_cell_in_segmentation import _BOXES, _show

    ctx = _show(app, qtbot, 1)
    assert inspector_panels.press(ctx.widgets.get("_review_colors_btn")), "the Colors page did not open"
    before = tuple(ctx.state.review_image.boundary_color)
    target = (1, 200, 3) if before != (1, 200, 3) else (3, 200, 1)
    ric.pick_review_image_color(ctx, "boundary")
    page = inspector_service.inspector(ctx).currentWidget()
    page.hex_edit.setText("#%02X%02X%02X" % target)
    page.hex_edit.editingFinished.emit()
    assert tuple(ctx.state.review_image.boundary_color) == target
    ny0, _ny1, nx0, _nx1 = _BOXES[1]                                 # the neighbour: a one-pixel outline in that colour
    rgb = ctx.runtime.review_image.base_rgb
    assert tuple(int(v) for v in rgb[ny0 + 8, nx0]) == target
