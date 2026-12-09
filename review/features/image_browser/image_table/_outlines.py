"""The Image Table's answer to a saved or withdrawn mask edit (row F8): draw the grid again so it shows the edited outlines.

Kept out of ``controller.py`` (a line budget) and imported by the registry's service and activation hook, not by the
controller, so the generate path does not depend on it.
"""

from __future__ import annotations

from review.features.image_browser.image_table.controller import image_table_generate


def image_table_refresh_outlines(ctx, well: str) -> None:
    """A saved or withdrawn mask edit of *well*: draw the grid again, so its outlines, Binary views and status clause
    are the edited cells'.

    The grid draws the effective masks (``_load_mask_array``) but only when it is generated, so a grid already on screen
    keeps the outlines it was drawn with. Nothing is done for a grid never generated (there is nothing drawn) or one that
    shows no cell of *well*. A grid that is showing is generated again now, from the same request (what zoom and spacing
    do); one that is built but not showing is marked and drawn when its page is next activated
    (:func:`image_table_redraw_if_stale`), since a status line written from another page would describe a page that is
    not on screen.
    """
    from review.core.tab_controller import current_centre_tab

    st = ctx.state.image_table
    if not getattr(st, "last_render", None):
        return
    cells = getattr(ctx.runtime.image_table, "cells", None) or []
    if well not in {cell.get("well") for row in cells for cell in row}:
        return
    if current_centre_tab(ctx) == "Image Table":
        st.outlines_stale = False
        image_table_generate(ctx)
    else:
        st.outlines_stale = True


def image_table_redraw_if_stale(ctx) -> None:
    """The page was activated: draw the grid again if an edit of one of its wells was saved while it was not showing."""
    st = ctx.state.image_table
    if getattr(st, "outlines_stale", False) and getattr(st, "last_render", None):
        st.outlines_stale = False
        image_table_generate(ctx)
