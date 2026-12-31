"""The *Image channel* list of a one-cell viewer: which channel's picture it shows.

Scatter's cell viewer and the track viewer each have one. An entry reads in capitals, as the figure's *Channel* does, and
holds the dataset's own spelling as its data: the crops, the shared brightness window and the image files are looked up by
that spelling, so the choice is read with :func:`image_channel` and never from the text on screen.
"""

from __future__ import annotations

from PySide6.QtWidgets import QComboBox

#: Why this list and the figure's can differ, said on the list itself.
IMAGE_CHANNEL_TIP = "Which channel's image is shown here. The figure's own channel is set in the Data tab."


def fill_image_channels(combo: QComboBox, names: list[str], keep: str) -> None:
    """List *names* in *combo* without announcing a change, on *keep* where it is one of them and else on the first."""
    blocked = combo.blockSignals(True)
    try:
        combo.clear()
        for name in names:
            combo.addItem(name.upper(), name)
        if keep in names:
            combo.setCurrentIndex(combo.findData(keep))
    finally:
        combo.blockSignals(blocked)


def image_channel(combo: QComboBox) -> str:
    """The chosen channel as the dataset spells it, ``""`` while nothing is listed."""
    return str(combo.currentData() or "")
