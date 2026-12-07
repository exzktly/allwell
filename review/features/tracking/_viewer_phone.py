"""The track viewer's phone form: the order of its parts and the size of its thumbnails.

The viewer is the inspector's Detail tab on every screen, which on a phone is the Detail tab of the Controls sheet. Its
*interaction* differs there, which is why this lives beside the view and not in it: a contact sheet of wrapped
thumbnails would push the scrubber off the sheet, so the filmstrip becomes one row that scrolls sideways, and the parts
are ordered for a thumb (``DESIGN.md`` section 7): the frame and its scrubber come right after the heading, and the
facts, the Channel and Source choices and the actions follow the filmstrip and the relatives.
"""

from __future__ import annotations

from core import phone_layout

#: The viewer's parts, top to bottom, at a desk and on a phone. Every part is in both; only the order differs.
DESK_ORDER = ("heading", "facts", "combos", "frame", "scrub", "strip", "edit", "relatives", "actions", "brightness")
PHONE_ORDER = ("heading", "frame", "scrub", "strip", "edit", "relatives", "facts", "combos", "actions", "brightness")

#: A filmstrip thumbnail's side in pixels at a desk and on a phone (the shell's touch scaling is applied on top).
DESK_THUMB_SIDE = 38
PHONE_THUMB_SIDE = 56


def is_phone() -> bool:
    return phone_layout.is_on()


def order(phone: bool) -> tuple[str, ...]:
    return PHONE_ORDER if phone else DESK_ORDER


def thumb_px(phone: bool) -> int:
    return PHONE_THUMB_SIDE if phone else DESK_THUMB_SIDE


def follow(viewer, fn) -> None:
    """Call ``fn(on)`` when phone layout turns on or off, for as long as *viewer* lives."""
    phone_layout.follow(viewer, fn)
