"""The Segmentation page's way into the 3-D view: a *3-D view* button on the tool row beside *Side views*, and, in phone layout,
a line in the Controls sheet saying why there is none.

Both exist only in a build whose registry offers ``view_3d.open`` (the 3-D view is a removable feature, reached only through its
services), and only on a dataset of stacks: no control for 2-D images, a disabled button with the Z bar's sentence for a field of
one plane, as the side views' button does.
"""

from __future__ import annotations

import logging

import shiboken6
from PySide6.QtWidgets import QLabel

from core.safe import swallow
from core.weak_slot import weak_ctx_slot
from ui import buttons
from widgets import form_registry

BUTTON_KEY = "_review_image_3d_btn"
NOTE_KEY = "_review_image_3d_note"

#: The button's words and tooltip; they belong to the 3-D view, which may be absent, so they are written here too rather than
#: imported from it (``review.features.view_3d.volume_compute`` holds the same, and ``tests/test_view_3d_compute.py`` holds
#: the two equal).
BUTTON = "3-D view"
BUTTON_TIP = "Open this field's stack and its cells in a window you can turn"
#: Said on the status line when the service declines (no stack of two or more planes for the shown field in the page's channel,
#: or no image there at all), as the track viewer says its own *Open in 3-D view* failing.
NOT_OPENED = "This field could not be opened in the 3-D view."


def build(ctx, *, tools_row, band, parent) -> None:
    """The button and the phone line, when this build has the 3-D view."""
    if ctx.features.service("view_3d.open") is None:
        return
    reg = ctx.widgets
    btn = buttons.default(BUTTON, parent)
    btn.setToolTip(BUTTON_TIP)
    reg.register(BUTTON_KEY, btn)
    tools_row.add(btn)

    note_fn = ctx.features.service("view_3d.phone_note")
    note = QLabel(note_fn(ctx) if note_fn is not None else "", parent)
    note.setProperty("textRole", "help")
    note.setWordWrap(True)
    note_item = band.add_scope("", note)
    note_item.hide()
    reg.register(NOTE_KEY, note_item)

    # Both handlers name the context weakly: the phone-form callback is kept by ``form_registry`` and the click by Qt on the
    # button's signal, and a closure over ``ctx`` there kept a closed window's whole context alive
    # (``tests/test_a_closed_shell_is_freed.py``).
    btn.clicked.connect(weak_ctx_slot(ctx, _pressed))
    form_registry.register(note_item, weak_ctx_slot(ctx, _phone_form), adapt_on_register=True)


def _pressed(ctx, *_args) -> None:
    opener = ctx.features.service("view_3d.open")
    if opener is None:
        return
    opened = False
    with swallow("3-D view: opening the window failed", level=logging.WARNING):
        opened = bool(opener(ctx))
    if not opened:
        ctx.notify.set_status(NOT_OPENED)


def _phone_form(ctx, _phone: bool) -> None:
    sync(ctx, ctx.state.review_image.side_zf)


def sync(ctx, zf) -> None:
    """Offer the button on a dataset of stacks at a desk, disable it for a field of one plane, and show the phone line instead of
    it in phone layout (called with each refresh's ``ZFrame``, and on a switch of layout)."""
    # heavy: would load numpy, tifffile
    from review.core.z_bar_view import ONE_PLANE

    btn = ctx.widgets.get_or_none(BUTTON_KEY)
    if btn is None or not shiboken6.isValid(btn):
        return
    can_open = ctx.features.service("view_3d.can_open")
    desk = bool(can_open(ctx)) if can_open is not None else True
    stacks = bool(getattr(zf, "stacks", False))
    one_plane = stacks and int(getattr(zf, "depth", 0) or 0) <= 1
    tools_row = ctx.widgets.get_or_none("_review_image_tools_row")
    if tools_row is not None:
        tools_row.set_offered(btn, stacks and desk)
    btn.setEnabled(stacks and not one_plane)
    btn.setToolTip(ONE_PLANE if one_plane else BUTTON_TIP)
    note = ctx.widgets.get_or_none(NOTE_KEY)
    if note is not None and shiboken6.isValid(note):
        note.setVisible(stacks and not desk)
