"""The Identity view's texts and its Blink timer (the *Compare* mode switch, the Distance map's *Colour* switch and
*Reset zoom* are specs, ``_section_controls``). The *Nanowell* box that goes to one nanowell is the whole page's (``goto_view``).

Every control writes through the controller, which redraws; the timer belongs to the band, so it is deleted with the
page, and the controller starts it only while Blink frames are on screen and stops it on the first tick after they
are not (``_identity_controller.blink_tick``).
"""

from __future__ import annotations

from PySide6.QtCore import QTimer

from review.features.nanowell import _identity_controller as idc
from review.features.nanowell import _identity_zoom as izoom

#: The modes as the switch lists them.
MODES = (("distance", "Distance map"), ("blink", "Blink"), ("sides", "Side by side"), ("diagnostics", "Diagnostics"))
#: What the Distance map colours by, as its switch lists them (``state.IDENTITY_COLOURS``).
COLOURS = (("auto", "Auto"), ("status", "Status"), ("distance", "Distance"))
MODE_TIP = ("What the Identity view shows of the chosen timepoint against the well's reference timepoint:\n"
             "Distance map: each nanowell at its reference position, colored by its status or by how far its address\n"
             "lands from itself; the compared timepoint's tiles mapped onto the reference.\n"
             "Blink: the two montages alternating in the reference's frame — a correct mapping keeps the lattice still,\n"
             "and each frame's own address labels jump where the addresses name other nanowells.\n"
             "Side by side: the two montages; hover a nanowell to light its address on both, with the registration's\n"
             "prediction crossed.\n"
             "Diagnostics: the central square looked for, where it was found and how clearly, and every check the\n"
             "verdict rests on with its numbers and thresholds.\n"
             "Every mode zooms: the wheel about the pointer, drag to pan, Reset zoom or a double-click for the whole view.")
COLOUR_TIP = ("What the Distance map colors each nanowell by:\n"
               "Status: lands on itself, imprecise, wrong name, in a tile placed a lattice step off, or not compared —\n"
               "with a count of each, so the nanowells left out are seen at once.\n"
               "Distance: how far its address lands from itself, in nanowell spacings.\n"
               "Auto: Status unless the timepoint is confirmed.")


RESET_ZOOM_TEXT = "Reset zoom"


def build_blink_timer(ctx, band) -> QTimer:
    """The Blink timer. It belongs to the band, so it is deleted with the page; the controller starts it only while
    Blink frames are on screen. (The *Compare* and *Color* switches and *Reset zoom* are specs: ``_section_controls``.)"""
    timer = QTimer(band)
    timer.setInterval(idc.BLINK_MS)
    timer.timeout.connect(lambda: idc.blink_tick(ctx))
    ctx.widgets.register("_nw_blink_timer", timer)
    return timer


def reset_zoom(ctx) -> None:
    st = ctx.state.feature_slice("nanowell")
    izoom.reset(ctx, st)
