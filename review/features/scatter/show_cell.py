"""Show one cell on the per-cell Scatter: the service ``scatter.show_cell`` (the inspector's *Show in Scatter*).

The cell is focused (the app's one focus, ``review.core.cell_focus``), the Scatter Plot page is brought up in its per-cell mode and
redrawn, and the focused cell's ring is painted on the points the page drew (``_cell_rings.paint_focus_ring``, the ring every focus
change paints). Whether the cell is among the drawn points is read from those rings, so the answer is what is on the figure and not
what the filters ought to have done: a cell the page left out (filtered by Cell Gating or the page's own scope, in a well that is not
selected, or outside the sample drawn from a very large scope) is not ringed, and the caller is handed :data:`NOT_PLOTTED`."""

from __future__ import annotations

#: The sentence for a cell the Scatter did not draw. The cell is still focused.
NOT_PLOTTED = "This cell is not plotted in Scatter: it is filtered out, or its well is not selected."


def show_cell(ctx, well: str, fov, tp, nucleus_id) -> str:
    """Focus the cell, show it on the Scatter and ring it; ``""`` when it is on the plot, else the sentence saying it is not."""
    from review.core.cell_focus import focus_cell
    from review.features.scatter._cell_rings import paint_focus_ring
    from review.features.scatter.tab_view import scatter_redraw_active

    if focus_cell(ctx, well, fov, tp, nucleus_id) is None:
        return NOT_PLOTTED
    outer = getattr(ctx.window, "_notebook", None)
    if outer is not None:
        outer.setCurrentByName("Plotting")
    plotting = getattr(ctx.window, "_plotting_notebook", None)
    if plotting is not None:
        plotting.setCurrentByName("Scatter Plot")
    if ctx.state.scatter.mode == "aggregate" and ctx.runtime.scatter.set_mode is not None:
        ctx.runtime.scatter.set_mode("cells")                   # an aggregate plot has no cells to ring
    scatter_redraw_active(ctx)
    return "" if paint_focus_ring(ctx) else NOT_PLOTTED
