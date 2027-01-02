"""The Tracking page's **Cells** view: the whole field, every cell outlined, a click on a cell follows its track.

The view's body is the track editor (:class:`~review.features.tracking.editor_view.TrackEditor`), built the first time the
view is shown into the page's stack (:func:`build_host` makes the slot, :func:`ensure_editor` fills it) and registered as
``_tr_editor``. This module is the seam between that body and the page:

- **The page's focus drives the view** (:func:`sync`, which the controller reaches through the ``_tr_cells_sync``
  registration whenever the Cells view is drawn): the view opens the focused track's field at the page's frame
  (``state.frame``, which the track viewer's scrubber moves too) with the track's cell there pinned, when the focus is
  moved (``controller.set_focus``, the scrubber). A redraw with the focus where it was, and the focus found again after an
  edit (``controller._refocus``), leave the view on the frame the person stepped to. With no focus it opens
  the first tracked field of the selected wells (``_roundtrip_controller.pick_target``), the field *Correct tracks* names.
- **The view drives the page's focus**: a cell chosen in the view with no tool armed (``TrackEditor.cellChosen``) focuses the
  track that holds it (``controller.follow_cell``), so the figures highlight it, the Table selects it and the track viewer
  jumps to it. A cell no track holds is said on the status line, and nothing else changes.
- **Editing** is the editor's Edit switch. Leaving the view turns it off (:func:`leave`), and *Correct tracks ▸ … in
  All-Well…* and the track viewer's *Correct this track…* open the view with it on (``editor_view.open_editor``).
- **On a phone** the view is offered for looking only: the Edit switch is disabled with the editor's reason
  (``_viewer_phone.EDITING_NEEDS_DESK``) and the strip shows the middle frame alone (``EditorBody.set_middle_only``).

Nothing here reads the phone layout itself: ``_viewer_phone`` is where the tracking feature does.
"""

from __future__ import annotations

import shiboken6
from PySide6.QtWidgets import QVBoxLayout, QWidget

from review.features.tracking import _viewer_phone
from review.features.tracking import controller as trc
from review.features.tracking._roundtrip_controller import pick_target
from review.features.tracking.editor_view import WINDOW_KEY, TrackEditor

#: The registry key of the slot the Cells view's body is built into, one page of the page's stack.
HOST_KEY = "_tr_cells_host"
#: The registry key of the callable the controller calls when the Cells view is drawn.
SYNC_KEY = "_tr_cells_sync"
#: The registry key of the callable the controller calls when the page leaves the Cells view.
LEAVE_KEY = "_tr_cells_leave"
#: The registry key of :func:`open_for_editing`, which ``editor_view.open_editor`` calls (this module imports that one).
OPEN_KEY = "_tr_cells_open"
#: The status line's sentence for a cell that no track holds.
NO_TRACK = "Cell {label} at {timepoint} is in no track, so there is no track to follow."


def build_host(ctx, parent: QWidget) -> QWidget:
    """The empty slot the Cells view's body is built into the first time it is shown."""
    host = QWidget(parent)
    lay = QVBoxLayout(host)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(0)
    ctx.widgets.register(HOST_KEY, host)
    ctx.widgets.register(SYNC_KEY, lambda: sync(ctx))
    ctx.widgets.register(LEAVE_KEY, lambda: leave(ctx))
    ctx.widgets.register(OPEN_KEY, lambda well, fov, timepoint=None: open_for_editing(ctx, well, fov, timepoint))
    return host


def editor(ctx) -> TrackEditor | None:
    """The Cells view's body when it has been built and still exists, else ``None``."""
    body = ctx.widgets.get_or_none(WINDOW_KEY)
    return body if body is not None and shiboken6.isValid(body) else None


def ensure_editor(ctx) -> TrackEditor | None:
    """The Cells view's body, built into the page's slot the first time it is asked for. ``None`` when the page has no slot
    (it was never built, or it has been deleted)."""
    body = editor(ctx)
    if body is not None:
        return body
    host = ctx.widgets.get_or_none(HOST_KEY)
    if host is None or not shiboken6.isValid(host):
        return None
    body = TrackEditor(host, ctx)
    host.layout().addWidget(body)
    body.show()                                      # a layout shows a child added to a shown parent only on the next pass
    ctx.widgets.register(WINDOW_KEY, body)
    body.cellChosen.connect(lambda timepoint, label: _chosen(ctx, timepoint, label))
    _viewer_phone.follow(body, lambda _on: _apply_layout(body))
    _apply_layout(body)
    return body


def _apply_layout(body) -> None:
    """The desk offers editing and the whole strip; a phone looks only, at the middle frame alone, with the header naming
    the field (the frame bar names the frame, so the header's frame chip goes)."""
    reason = _viewer_phone.editing_reason()
    body.set_edit_blocked(reason)
    body.set_bare(reason is not None)


def _chosen(ctx, timepoint: str, label: int) -> None:
    """A cell was chosen in the view: focus the track that holds it, or say that none does."""
    body = editor(ctx)
    if body is None or body.well is None or body.fov is None:
        return
    if trc.follow_cell(ctx, body.well, body.fov, timepoint, label) is None:
        ctx.notify.set_status(NO_TRACK.format(label=label, timepoint=timepoint))


def sync(ctx) -> None:
    """Point the view at the page's focus (the focused track's cell at the page's frame), else at the first tracked field of
    the selected wells; the page's channel is the picture's. Called whenever the Cells view is drawn."""
    st = ctx.state.feature_slice("tracking")
    if st is None or st.view != "cells":
        return
    body = ensure_editor(ctx)
    if body is None:
        return
    body.set_channel(st.channel or "")
    cell = trc.focused_cell(ctx)
    if cell is not None:
        # Only a focus that moved (or a well on show that was deselected) moves the view: this is called on every redraw.
        if cell != body.page_cell or body.well not in (ctx.state.selection.selected_wells or ()):
            body.page_cell = cell
            body.follow(*cell)
        return
    if body.well is not None and body.well in (ctx.state.selection.selected_wells or ()):
        return                                       # no focus: the field on show stays while its well is selected
    target = pick_target(ctx)
    if target is not None:
        body.set_field(target.well, target.fov)


def leave(ctx) -> None:
    """The page left the Cells view: editing turns off, dropping whatever was half done."""
    body = editor(ctx)
    if body is not None and body.editing():
        body.set_editing(False)


def open_for_editing(ctx, well: str, fov: str, timepoint: str | None = None) -> TrackEditor | None:
    """Show the Cells view on field *fov* of *well* (at *timepoint*, else its first frame) with editing on: what *Correct
    tracks ▸ … in All-Well…* and the track viewer's *Correct this track…* do. ``None`` when the page has no Cells view."""
    trc.set_view(ctx, "cells")
    body = ensure_editor(ctx)
    if body is None:
        return None
    body.set_field(well, fov, timepoint)
    body.set_editing(True)
    body.canvas().setFocus()
    return body
