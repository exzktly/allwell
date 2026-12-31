"""The track viewer's phone form: the order of its parts and the size of its thumbnails.

The viewer is the inspector's Detail tab on every screen, which on a phone is the Detail tab of the Controls sheet. Its
*interaction* differs there, which is why this lives beside the view and not in it: a contact sheet of wrapped
thumbnails would push the scrubber off the sheet, so the filmstrip becomes one row that scrolls sideways, and the parts
are ordered for a thumb (``DESIGN.md`` section 7): the frame and its scrubber come right after the heading, the
brightness comes straight after them, near the picture it changes, then the *Frames* and *Relatives* sections, the facts,
the Channel and Source choices, and *Go to* last.
At a desk the brightness is directly under the legend, beside the picture it changes.
"""

from __future__ import annotations

from core import phone_layout
from ui import theme

#: The viewer's parts, top to bottom, at a desk and on a phone. Every part is in both; only the order differs.
DESK_ORDER = ("heading", "facts", "combos", "frame", "legend", "brightness", "scrub", "side", "frames", "relatives", "goto")
PHONE_ORDER = ("heading", "frame", "legend", "scrub", "side", "brightness", "frames", "relatives", "facts", "combos", "goto")

#: A filmstrip thumbnail's side in pixels at a desk and on a phone (the shell's touch scaling is applied on top).
DESK_THUMB_PX = 38
PHONE_THUMB_PX = 56


def is_phone() -> bool:
    return phone_layout.is_on()


def order(phone: bool) -> tuple[str, ...]:
    return PHONE_ORDER if phone else DESK_ORDER


def thumb_px(phone: bool) -> int:
    """A thumbnail's side. On a phone it is at least :data:`PHONE_THUMB_PX` and at least the touch floor at the shell's
    unit (``phone_layout.TOUCH_MIN_PT`` points): a thumbnail is pressed to open its frame, and on the unfolded Duo, whose
    unit is larger than a phone's, 56 px is under the floor a thumb needs."""
    if not phone:
        return DESK_THUMB_PX
    unit = theme.touch_unit()
    return max(PHONE_THUMB_PX, round(phone_layout.TOUCH_MIN_PT * unit)) if unit else PHONE_THUMB_PX


def follow(viewer, fn) -> None:
    """Call ``fn(on)`` when phone layout turns on or off, for as long as *viewer* lives."""
    phone_layout.follow(viewer, fn)


#: Why the editor is not offered on a phone (decision D12): editing a segmentation needs a pointer and a field's whole area.
EDITING_NEEDS_DESK = "Editing needs the desk layout"


def editing_reason() -> str | None:
    """:data:`EDITING_NEEDS_DESK` in phone layout, else ``None``: the one place the editor's entry reads the layout."""
    return EDITING_NEEDS_DESK if is_phone() else None
