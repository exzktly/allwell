"""The inspector card's phone form: what changes when the card is the Detail tab of the phone's Controls sheet.

The card's *interaction* differs on a phone, which is why this lives beside the view and not in it:

* **The surface turns by the buttons only.** A swipe on the figure scrolls the sheet, so a drag must not turn it.
* **One scroll, the sheet's.** At a desk the card fills its Detail tab and its figure scrolls inside it. On a phone the
  Detail tab is already a page of the sheet that scrolls, so a second scroll area inside it was a sliver of a window
  (measured: 107 px of a 936 px window, the figure read through a slot) and a swipe moved one or the other. On a phone the
  card's own scroll area is as tall as the figure and never scrolls; the sheet scrolls the whole card.
* **Touch targets.** The turn and track buttons are one glyph wide (⟲ ⟳ ‹ ›), 34 to 41 px at the phone's unit, under the
  touch floor (``phone_layout.TOUCH_MIN_PT`` points). On a phone they are at least that wide.
"""

from __future__ import annotations

from PySide6.QtCore import Qt

from core import phone_layout
from ui import theme


def touch_side() -> int:
    """The touch floor in pixels at the shell's unit, ``0`` when touch sizing is off."""
    unit = theme.touch_unit()
    return round(phone_layout.TOUCH_MIN_PT * unit) if unit else 0


def apply(card, on: bool) -> None:
    """Give *card* its phone form (*on*) or its desk form back."""
    side = touch_side() if on else 0
    for button in card.glyph_buttons():
        button.setMinimumWidth(side)
    card.scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff if on else Qt.ScrollBarAsNeeded)
    fit_scroll(card, on)


def fit_scroll(card, on: bool) -> None:
    """On a phone, make the card's scroll area as tall as its figure (the sheet scrolls it); at a desk let it be as short as
    the tab it fills."""
    card.scroll.setMinimumHeight(card.canvas.minimumHeight() if on else 0)
