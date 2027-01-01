"""The Cell Inspector's services: open the card on a cell, and draw a saved inspector without a window.

``cell_inspector.open(ctx, cell)`` is what the Scatter cell popup, a Cell Browser tile and a nucleus clicked in Segmentation call
(through ``ctx.features.query``, so a build without this feature offers no action). It focuses *cell*, and lends the card to the
inspector's Detail tab, replacing what the tab held with a *Back* to it.

``cell_inspector.render_saved(ctx, rec)`` is the per-feature render service Saved Plots consults before its card path
(``saved_plots._render.render_saved_plot``): it reads the record's parameters, reads the cell, and draws
:func:`~review.features.cell_inspector.renderer.export` (the very drawing the card's *Save to Saved Plots* filed); no tab, no
restore, no widget. A cell the segmentation no longer holds is a sentence, never a stale picture.

``cell_inspector.restore_saved(ctx, rec)`` is the per-feature restore service Saved Plots' *Restore* consults before its own
(``saved_plots.controller.restore_saved_plot``): it opens the card on the record's cell at the record's channel and angle. A
saved inspector carries no gating, no soloed wells and no view state, so the generic restore, which re-applies all three, would
clear the user's gates for nothing; this one touches none of them.
"""

from __future__ import annotations

from review.core import cell_focus, inspector_service
from review.core.focus_state import FocusedCell
from review.features.cell_inspector import inspector_compute as ic
from review.features.cell_inspector import collect, inspector_view, renderer, worker
from review.features.cell_inspector.inspector_view import CellInspectorCard

KEY = "_cell_inspector_card"
TAB = inspector_view.TAB


def can_inspect(ctx) -> bool:
    """Whether the open dataset offers the inspector: a whole-volume dataset (``volume_mask.is_volume``)."""
    # heavy: would load pandas, tifffile
    from review.data.volume_mask import is_volume

    return is_volume(ctx)


def _card(ctx) -> CellInspectorCard:
    card = ctx.widgets.get_or_none(KEY)
    if card is None:
        card = CellInspectorCard(ctx.window, ctx)
        card.hide()
        ctx.widgets.register(KEY, card)
    return card


def open_inspector(ctx, cell: FocusedCell, *, view: dict | None = None) -> bool:
    """Focus *cell* and show it on the Detail tab; ``False`` (nothing opened) for a dataset that is not a whole volume. *view*
    (``channel``, ``azim``, ``elev``, ``show_neighbours``: a saved record's) is applied to the card before the cell is read."""
    if not can_inspect(ctx):
        return False
    card = _card(ctx)
    if view:
        card.apply_view(view)
    previous = inspector_service.picked_detail(ctx)     # never the page's hint: there is no going Back to that
    replaced = previous if previous is not None and previous is not card else None
    card.set_replaced(replaced)
    asked = card.st.request
    cell_focus.set_focused_cell(ctx, cell)                       # the card follows the focus (Q203): this is what shows the cell
    if card.st.request == asked and (card.cell != cell or view):
        # Nothing was read: a focus already on *cell* emits nothing, a card not yet on the Detail tab does not follow it,
        # and one that does reads it only a turn later (``_on_focus``); reading it here clears that pending read. A saved view (Restore) is read even for the cell on show, or the card would keep its old channel and angle
        # drawn under controls that say the saved ones.
        card.show_cell(cell)
    return inspector_service.show_detail(ctx, card, ic.title(cell.nucleus_id), fill=True)


def _cell_of(rec) -> FocusedCell | None:
    p = rec.params or {}
    try:
        return FocusedCell(well=str(p["well"]), fov=str(p["fov"]), tp=str(p["tp"]), nucleus_id=int(p["nucleus_id"]))
    except (KeyError, TypeError, ValueError):
        return None


NO_CELL = "the saved record does not name a cell"


def restore_saved(ctx, rec) -> None:
    """Saved Plots' *Restore* for a saved inspector: the card on the record's cell, channel and angle, with nothing else of
    the app's state touched (no gates, no soloed wells, no tab's view state: the record has none). What cannot be shown is
    said on the status line."""
    cell = _cell_of(rec)
    if cell is None:
        ctx.notify.set_status(f"Could not restore “{rec.title}”: {NO_CELL}.")
        return
    if not open_inspector(ctx, cell, view=dict(rec.params or {})):
        ctx.notify.set_status(f"Could not restore “{rec.title}”: {collect.NOT_VOLUME_REASON}.")


def saved_window(params: dict) -> tuple[float, float] | object | None:
    """The brightness window a saved inspector was drawn in, as :func:`collect.read_cell`'s *lut*: its ``(lo, hi)`` when it was
    the channel's shared window, ``None`` (the crop's own, worked out again) when it was automatic, and the page's window for
    a record saved before the window was recorded."""
    # heavy: would load tifffile
    from review.data.cell_crop import AUTO_WINDOW, SHARED_WINDOW

    rule, window = params.get("window_rule"), params.get("window")
    if rule == AUTO_WINDOW:
        return None
    if rule == SHARED_WINDOW:
        try:
            lo, hi = (float(v) for v in window)
        except (TypeError, ValueError):
            return collect.PAGE_WINDOW
        return lo, hi
    return collect.PAGE_WINDOW


def render_saved(ctx, rec) -> tuple[bytes, bytes, str]:
    """``(png, svg, reason)`` of saved inspector *rec*, drawn from the open dataset: ``reason`` is non-empty, and the pictures
    empty, when it cannot be."""
    p = rec.params or {}
    cell = _cell_of(rec)
    if cell is None:
        return b"", b"", NO_CELL
    if not can_inspect(ctx):
        return b"", b"", collect.NOT_VOLUME_REASON
    stage, channel = str(p.get("stage") or "raw"), str(p.get("channel") or "")
    show_neighbours = bool(p.get("show_neighbours"))
    flat = None
    if stage == "flatfield":                  # the page's one field of the cell's raw stack (Q209), built here: no event loop
        flat = collect.flat_for(ctx, cell, channel, collect.raw_ref(ctx, cell, channel), lambda: None, wait=True)[0]
    loaded = worker.load(ctx, cell, channel, stage=stage, with_track=False, flat=flat, neighbours=show_neighbours,
                         lut=saved_window(p))
    if isinstance(loaded, str):
        return b"", b"", loaded
    png, svg = renderer.export(renderer.InspectorInputs(
        data=loaded.data, mesh=loaded.mesh, neighbours=loaded.neighbours, left_out=loaded.left_out,
        show_neighbours=show_neighbours, azim=float(p.get("azim", -60.0)), elev=float(p.get("elev", 20.0))))
    return png, svg, ""
