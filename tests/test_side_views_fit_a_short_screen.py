"""Side views on a screen too short for them: the figure keeps a readable size and the room around it scrolls (CLAUDE.md §7.10).

A sideways phone leaves the side-views figure about 250 px of a 432 px screen. The figure is laid out from its canvas, so a canvas
the page squeezed to that drew the XY image 120 px on a 936 px figure (a ninth of its width), and a canvas held at a readable
height made the page ask for more height than the screen has. Segmentation and the Playground now carry the canvas in a
vertical scroll frame (``widgets.canvas.scroll_host``) and hold its floor at the height of a figure ``READABLE_XY_SHARE`` as wide
(``review.core.side_views_canvas.hold_readable``). Both pages are built by their real builders
and the room is narrowed to the sideways phone's, as the every-page tour does."""

from __future__ import annotations

import pytest

pytest.importorskip("PySide6")

from review.core import side_views_figure as fig
from tests._layout_checks import AXES_SHARE_MIN, figure_axes_squeezed
from tests.test_side_views_page import _turn_on as _seg_on
from tests.test_side_views_page import world as seg_world  # noqa: F401  (the fixture)
from tests.test_zstack_playground_side_views import world as pg_world  # noqa: F401  (the fixture)

#: The sideways phone's figure room: the width of its screen, and the height the page's other rows leave it (the tour measured 244).
ROOM_W, ROOM_H = 936, 250


def _inputs_of(canvas):
    return canvas._side_inputs


def _readable_floor(canvas, host_width):
    inp = canvas._side_inputs
    from review.domain import side_views as sv

    h, w = inp.rgb.shape[:2]
    region = sv.visible_region(w, h, 1.0, (w // 2, h // 2))
    return fig.readable_height(host_width, region, inp.depth, inp.aspect, inp.um_per_plane, inp.phone, float(canvas.figure.dpi),
                               inp.plane_numbers)


def _narrow(host, qtbot):
    host.setFixedSize(ROOM_W, ROOM_H)
    qtbot.wait(150)


def _check(canvas, host, qtbot, window):
    _narrow(host, qtbot)
    floor = _readable_floor(canvas, ROOM_W)
    assert floor > ROOM_H, f"the room is not short for this figure ({floor} px needed): the case measures nothing"
    # The figure keeps the height it needs, and the frame around it scrolls to the rest.
    assert canvas.height() >= floor, (canvas.height(), floor)
    assert host.verticalScrollBar().maximum() > 0, "nothing to scroll to: the figure was squeezed into the room instead"
    assert host.minimumSizeHint().height() < ROOM_H, "the figure's floor reaches the page's least height again"
    # And it is drawn at a readable size: the XY axes are at least the share of the canvas the layout check asks for.
    squeezed = figure_axes_squeezed(window)
    assert not squeezed, squeezed
    xy = canvas._side_drawn["xy"].get_window_extent()
    assert xy.width >= AXES_SHARE_MIN * canvas.figure.bbox.width, (xy.width, canvas.figure.bbox.width)


def test_segmentation_side_views_keep_a_readable_figure_in_a_short_room(seg_world, qtbot):  # noqa: F811
    w = seg_world
    _seg_on(w)
    canvas = w.ctx.widgets.get("_review_image_side_canvas")
    _check(canvas, canvas._scroll_host, qtbot, w.window)


def test_playground_side_views_keep_a_readable_figure_in_a_short_room(pg_world, qtbot):  # noqa: F811
    w = pg_world
    w.tick()
    _check(w.canvas, w.canvas._scroll_host, qtbot, w.frame)


def test_a_tall_room_scrolls_nothing_and_the_figure_fills_it(seg_world, qtbot):  # noqa: F811
    """At the desk the floor is below the room: the frame holds the figure at the room's own size, with no bar."""
    w = seg_world
    _seg_on(w)
    canvas = w.ctx.widgets.get("_review_image_side_canvas")
    host = canvas._scroll_host
    host.setFixedSize(ROOM_W, 1400)
    qtbot.wait(150)
    assert host.verticalScrollBar().maximum() == 0
    assert canvas.height() == host.viewport().height()
