"""The Cell Inspector's services: open the card on a cell, and draw a saved inspector without a window.

``cell_inspector.open(ctx, cell)`` is what the Scatter cell popup, a Cell Browser tile and a nucleus clicked in Segmentation call
(through ``ctx.features.query``, so a build without this feature offers no action). It focuses *cell*, and lends the card to the
inspector's Detail tab, replacing what the tab held with a *Back* to it.

``cell_inspector.render_saved(ctx, rec)`` is the per-feature render service Saved Plots consults before its card path
(``saved_plots._render.render_saved_plot``): it reads the record's parameters, reads the cell, and draws
:func:`~review.features.cell_inspector.renderer.draw_inspector` into an offscreen figure; no tab, no restore, no widget. A cell
the segmentation no longer holds is a sentence, never a stale picture.
"""

from __future__ import annotations

import io

from review.core.focus_state import FocusedCell
from review.features.cell_inspector import inspector_compute as ic
from review.features.cell_inspector import collect, renderer, worker
from review.features.cell_inspector.inspector_view import CellInspectorCard

KEY = "_cell_inspector_card"
TAB = "Cell Inspector"
#: The saved figure's size in inches and its resolution.
SAVED_SIZE_IN = (3.6, 9.0)
SAVED_DPI = 200


def can_inspect(ctx) -> bool:
    """Whether the open dataset offers the inspector: a whole-volume dataset (``volume_mask.is_volume``)."""
    from review.data.volume_mask import is_volume

    return is_volume(ctx)


def open_inspector(ctx, cell: FocusedCell) -> bool:
    """Focus *cell* and show it on the Detail tab; ``False`` (nothing opened) for a dataset that is not a whole volume."""
    from review.core import inspector_service
    from review.core.cell_focus import set_focused_cell

    if not can_inspect(ctx):
        return False
    set_focused_cell(ctx, cell)
    card = ctx.widgets.get_or_none(KEY)
    if card is None:
        card = CellInspectorCard(ctx.window, ctx)
        card.hide()
        ctx.widgets.register(KEY, card)
    previous = inspector_service.inspector(ctx).tabWidget("detail") if ctx.widgets.has(inspector_service.KEY) else None
    replaced = previous if previous is not None and previous is not card else None
    card.show_cell(cell, replaced=replaced)
    return inspector_service.show_detail(ctx, card, ic.title(cell.nucleus_id), fill=True)


def render_saved(ctx, rec) -> tuple[bytes, bytes, str]:
    """``(png, svg, reason)`` of saved inspector *rec*, drawn from the open dataset: ``reason`` is non-empty, and the pictures
    empty, when it cannot be."""
    from matplotlib.figure import Figure

    p = rec.params or {}
    try:
        cell = FocusedCell(well=str(p["well"]), fov=str(p["fov"]), tp=str(p["tp"]), nucleus_id=int(p["nucleus_id"]))
    except (KeyError, TypeError, ValueError):
        return b"", b"", "the saved record does not name a cell"
    if not can_inspect(ctx):
        return b"", b"", "the open dataset is not a whole volume"
    stage, channel = str(p.get("stage") or "raw"), str(p.get("channel") or "")
    flat = collect.flat_for(ctx, cell, channel, lambda: None, wait=True)[0] if stage == "flatfield" else None
    loaded = worker.load(ctx, cell, channel, stage=stage, with_track=False, flat=flat)
    if isinstance(loaded, str):
        return b"", b"", loaded
    fig = Figure(figsize=SAVED_SIZE_IN, dpi=SAVED_DPI)
    renderer.draw_inspector(fig, renderer.InspectorInputs(
        data=loaded.data, mesh=loaded.mesh, neighbours=loaded.neighbours, left_out=loaded.left_out,
        show_neighbours=bool(p.get("show_neighbours")), azim=float(p.get("azim", -60.0)), elev=float(p.get("elev", 20.0)),
        buttons_only=True))
    png, svg = io.BytesIO(), io.BytesIO()
    fig.savefig(png, format="png", dpi=SAVED_DPI, facecolor=fig.get_facecolor())
    fig.savefig(svg, format="svg", facecolor=fig.get_facecolor())
    return png.getvalue(), svg.getvalue(), ""
