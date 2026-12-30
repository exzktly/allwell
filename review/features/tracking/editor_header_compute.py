"""What the editor's toolbar says, worked out with no widget: the frame chip, the save-state chip and the View menu's words.

The editor writes every edit to disk the moment it is made (the operations files), so "saved" is not a state a person has to
reach: the chip reports how many edits this window has saved, and that the last attempt was refused when it was. The words are
the editor's own, held here so a test reads them without building a window.
"""

from __future__ import annotations

NOT_SAVED_PREFIX = "Not saved"

#: The kinds of what the editor reports as a toast (row U67), in ``widgets.toast.Toast``'s own words: an edit saved (or
#: undone, redone), an edit or a click the rules refused, a write that failed, and a plain note (a jump's find, a cancel).
DONE, REFUSED, FAILED, NOTE = "success", "warn", "danger", "neutral"
#: How long a report stays on show (ms): long enough to read a two-line sentence.
REPORT_MS = 5000

#: The Edit switch: off, the Cells view only shows the field and follows the cell clicked; on, the tools edit it.
EDIT_TEXT = "Edit"
EDIT_TIP = ("Correct the outlines and the tracks of this field. Every change is saved to the dataset as it is made. Off, a "
            "click on a cell follows its track and nothing can be changed.")
#: The View menu button at the toolbar's right end, which holds the two sections below.
VIEW_TEXT = "View"
VIEW_TIP = "How the frames are laid out (key V) and how the outlines are colored (key T)."
#: The strip's two layouts, the View menu's *Layout* section (key ``V``): the middle frame large with the neighbours beside
#: it, or the three frames one size.
LAYOUT_TITLE, LAYOUT_KEY = "Layout", "V"
LAYOUT_MODES = ("Middle large", "All equal")
LAYOUT_TIP = ("Show the frame being edited large with the previous and next frames small beside it, or all three frames the "
              "same size. Key: V.")
#: The two ways the outlines are colored, the View menu's *Color* section (key ``T``), in the order of its entries.
COLOR_TITLE, COLOR_KEY = "Color", "T"
COLOR_MODES = ("Link state", "Track")
COLOR_TIP = ("Color the outlines by their link state (the colors in the legend) or by track: every cell of a track in the "
             "same color in all three frames. Key: T. Hold P to see the previous frame's outlines on this frame.")


def frame_words(timepoint: str | None, index: int, count: int) -> str:
    """The frame on show, said once, as the toolbar's chip and the frame bar's readout both say it: its time, then its
    place in the field, ``02h00m · 5 / 12`` (frame *index*, zero-based, of *count*). Either half alone when the other is
    not known; empty before a field is open."""
    place = f"{index + 1} / {count}" if 0 <= index < count else ""
    return " · ".join(part for part in (str(timepoint or ""), place) if part)


def frame_chip(timepoint: str | None, index: int = -1, count: int = 0) -> str:
    """The toolbar's frame chip: :func:`frame_words`, or ``"No frame"`` before one is drawn. It never carries the Z note
    (the row is held to a 1440 px screen by its parts): the note is the chip's tooltip and the inspector's frame summary."""
    return frame_words(timepoint, index, count) or "No frame"


def save_state(edits: int, refused: bool) -> tuple[str, str]:
    """The save-state chip: its words and its tone (``StatusChip`` tones) for *edits* saved in this window and whether the
    last attempt was refused (a message beginning ``Not saved``)."""
    if refused:
        return "Last edit not saved", "failure"
    if edits <= 0:
        return "No edits yet", "neutral"
    return f"{edits} edit{'' if edits == 1 else 's'} saved", "done"


def is_refusal(message: str) -> bool:
    """Whether *message* is the editor saying an edit was not written."""
    return message.startswith(NOT_SAVED_PREFIX)
