"""The side-views canvas's height on a page that scrolls it: held at what the figure needs to be readable.

Segmentation and the Playground draw their side-views figure on a canvas carried by ``widgets.canvas.scroll_host``. The figure
lays itself out from the canvas's size, so a canvas the page squeezes (a sideways phone leaves it 250 px of 432) draws the XY
image a ninth of its width. :func:`hold_readable` sets the canvas's floor, from the inputs it is about to draw, to
``side_views_figure.readable_height`` (the height a figure ``READABLE_XY_SHARE`` as wide needs; ``pin_min_height``, which phone
layout keeps), so a short screen scrolls to the strips instead.
"""

from __future__ import annotations

import math

import shiboken6

from review.core import side_views_figure as fig
from widgets.canvas import pin_min_height


def hold_readable(canvas, inp, region) -> None:
    """Set *canvas*'s least height for drawing *inp* over *region*. The width it is measured at is the scroll frame's, which a
    scroll bar appearing does not change (the canvas's own width loses the bar's, and a floor that depended on it would flip the
    bar on and off). A canvas not yet in a frame with a width is left alone."""
    host = getattr(canvas, "_scroll_host", None)
    if host is None or not shiboken6.isValid(host) or host.width() < 2:
        return
    dpr = float(canvas.devicePixelRatioF())
    dpi = float(canvas.figure.dpi)
    px = fig.readable_height(host.width() * dpr, region, max(1, inp.depth), inp.aspect, inp.um_per_plane, inp.phone, dpi,
                             inp.plane_numbers)
    pixels = int(math.ceil(px / dpr))
    if canvas.minimumHeight() != pixels:
        pin_min_height(canvas, pixels)
