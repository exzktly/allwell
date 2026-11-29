"""Open a Scatter page's Axes panel, as a user does.

The Axes page holds only specs (``review/features/scatter/_axes_page.py``), so it is built for the inspector when its row
is pressed and deleted when it leaves: its pickers (``_scatter_ch_x_cb`` … ``_scatter_cells_nw_x_cb``) exist only while it
is on show. A test that reads or drives one opens the page first and uses the widgets it returns for as long as it stays
open.
"""

from __future__ import annotations


def open_axes(ctx, mode: str = "cells"):
    """Press the *mode*'s ("cells" or "aggregate") Axes row, leaving any page open first; return *ctx*'s registry, whose
    pickers are now there."""
    from review.core import inspector_panels, inspector_service

    button = ctx.widgets.get("_scatter_axes_btn" if mode == "cells" else "_scatter_agg_axes_btn")
    inspector_service.pop(ctx)
    assert inspector_panels.press(button), "the Axes page did not open"
    return ctx.widgets
