"""The Scatter tab's side of the one-cell viewer (``review.core.cell_viewer_view``): the cell a clicked point stands for.

The cell is read from the clicked row, the viewer's Detail line says that nothing in it changes the figure, and its pick is
current while the plot rings the focused cell.
"""

from __future__ import annotations

from review.core.cell_viewer_view import CellAddress, CellViewer
from review.data.data_loading import get_rows


def address_from_row(ctx, well: str, row_idx: int, nuclear_id: str) -> tuple[CellAddress | None, str]:
    """The clicked row's cell, or ``None`` and the sentence saying why not.

    The point carries the row's position in the well's rows and its nucleus
    id. The two are checked against each other: a row whose id is not the one
    the point was drawn with means the rows changed under the plot, and the
    viewer says so rather than showing whichever cell sits there now.
    """
    if well not in ctx.state.dataset.well_paths:
        return None, f"Well {well} is no longer loaded."
    rows = get_rows(ctx, well)
    if not 0 <= int(row_idx) < len(rows):
        return None, f"Row {row_idx} is not in {well}'s rows any more; redraw the plot."
    row = rows.iloc[int(row_idx)]
    try:
        nid = int(float(row.get("nucleus_id")))
    except (TypeError, ValueError):
        return None, f"The row for this point in {well} carries no nucleus id."
    if str(nuclear_id).strip():
        try:
            if int(float(nuclear_id)) != nid:
                return None, (f"The plotted point is nucleus {nuclear_id} but that row of {well} now "
                              f"holds nucleus {nid}; redraw the plot.")
        except (TypeError, ValueError):
            pass
    fov = str(row.get("fov") if row.get("fov") is not None else "").strip()
    tp = str(row.get("timepoint") if row.get("timepoint") is not None else "").strip()
    return CellAddress(well=well, fov=fov, tp=tp, nucleus_id=nid), ""


def _is_current(viewer: CellViewer) -> bool:
    """Whether the cell on show is the app's focused cell, the one the plot rings, on a plot that has cells to ring."""
    from review.core.cell_focus import focused_nucleus_in
    from review.features.scatter._cell_rings import plot_marks_cells, plot_rings_focus

    ctx, a = viewer.ctx, viewer.address
    return a is not None and plot_marks_cells(ctx) and plot_rings_focus(ctx) and focused_nucleus_in(ctx, a.well, a.fov, a.tp) == a.nucleus_id


def new_viewer(parent, ctx) -> CellViewer:
    """A one-cell viewer as the Scatter Plot has it."""
    return CellViewer(parent, ctx, is_current=_is_current, note_page="Scatter Plot")


def show_point(viewer: CellViewer, well: str, row_idx: int, nuclear_id: str) -> None:
    """Show in *viewer* the cell behind a clicked point (well, row position, nucleus id)."""
    address, problem = address_from_row(viewer.ctx, well, row_idx, nuclear_id)
    viewer.show_cell(address, well=well, problem=problem)


def open_scatter_cell_viewer(ctx, well_label: str, filename: str, nuclear_id: str,
                             row_idx: int) -> None:
    """Show the picked cell on the inspector's Detail tab.

    One viewer per window: picking another point updates it in place, so the
    plot the point was picked on stays in view beside it (at the desk) or above
    it (the phone's sheet, at the height of what it holds).

    *filename* is accepted for the callers' sake and not used: the cell is found
    by its well, field, timepoint and nucleus id, never by guessing a file.
    """
    from review.core import inspector_service

    del filename
    viewer = ctx.runtime.scatter.cell_viewer
    if viewer is None:
        viewer = new_viewer(ctx.window, ctx)
        viewer.hide()
        ctx.runtime.scatter.cell_viewer = viewer
    show_point(viewer, well_label, row_idx, nuclear_id)
    inspector_service.show_detail(ctx, viewer, viewer._title_label.text(),
                                  anchor=ctx.widgets.get_or_none("_scatter_canvas"))
