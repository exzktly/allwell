"""What the editor's header says, worked out with no widget: the frame chip, the save-state chip and the colour-mode words.

The editor writes every edit to disk the moment it is made (the operations files), so "saved" is not a state a person has to
reach: the chip reports how many edits this window has saved, and that the last attempt was refused when it was. The words are
the editor's own, held here so a test reads them without building a window.
"""

from __future__ import annotations

NOT_SAVED_PREFIX = "Not saved"

#: The strip's two layouts, the header's second segmented control (key ``V``): the middle frame large with the neighbours beside
#: it, or the three frames one size.
LAYOUT_MODES = ("Middle large", "All equal")
LAYOUT_TIP = ("Show the frame being edited large with the previous and next frames small beside it, or all three frames the "
              "same size. Key: V.")
#: The two ways the outlines are colored, in the order of the header's segmented control, with the words on each segment.
COLOR_MODES = ("Link state", "Track")
COLOR_TIP = ("Color the outlines by their link state (the colors in the legend) or by track: every cell of a track in the "
             "same color in all three frames. Key: T. Hold P to see the previous frame's outlines on this frame.")


def frame_chip(timepoint: str | None) -> str:
    """The frame on show, as the header names it (``"No frame"`` before one is drawn)."""
    return "No frame" if not timepoint else str(timepoint)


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
