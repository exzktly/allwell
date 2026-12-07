"""Where the Nanowells page decides what phone layout changes.

The page lays out differently on a phone: the crop strip under the site detail
wraps to its own shape. That decision is made here and nowhere else in the
feature, so the mode is read in
one place (``tests/test_phone_mode_stays_in_views.py``) and the controller and
the tab view only call. The renderer never reads the mode: what a narrow or short
figure needs (a footer broken to its width, a key clear of the titles) it derives
from the figure's own size in points, so a phone's figure and a small window's get
the same treatment.
"""

from __future__ import annotations

import weakref

from core import phone_layout
from ui import theme


def on_phone() -> bool:
    """Whether phone layout is on."""
    return phone_layout.is_on()


def follow(owner, fn) -> None:
    """Call ``fn(on)`` whenever phone layout turns on or off, for as long as *owner* lives
    (``core.phone_layout.follow``)."""
    phone_layout.follow(owner, fn)


def inset_status_line(line) -> None:
    """At the desk the status line under the figure starts where the band's text does
    (``theme.Metrics.page_inset``); lent to the phone's bottom strip it is padded by the strip, so its own inset goes.
    Applied now and on every switch, for as long as *line* lives."""
    ref = weakref.ref(line)

    def apply(on: bool) -> None:
        live = ref()
        if live is not None:
            side = 0 if on else theme.Metrics.page_inset
            live.setContentsMargins(side, 0, side, 0)

    apply(on_phone())
    follow(line, apply)


def strip_columns_for(fig, crops) -> int:
    """The crop strip's columns: one row at a desk (``0``), and in phone layout as many rows as make each crop
    largest in the strip's own figure (``crop_grid_compute.strip_columns``)."""
    from .crop_grid_compute import strip_columns

    if not crops or not on_phone():
        return 0
    width, height = fig.get_size_inches()
    return strip_columns(len(crops), width * 0.94, height * 0.78)
