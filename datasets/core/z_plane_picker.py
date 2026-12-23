"""The converters' Z-plane picker: which planes of each stack to convert.

The same picker as the timepoint one (:class:`~datasets.core.timepoint_picker.TokenPicker`: everything
ticked is no selection, nothing ticked is refused, a restored plane the source lacks is kept and marked)
with two differences a timepoint does not have:

* an item's **data** is the 0-based plane *index* (what ``ConversionParams.z_plane_indices`` and every
  record hold), while its **label** is the plane *number* a person reads (``index + 1``); and
* a plane can exist in some channels and not in others, so a plane the source holds in only part of it is
  labelled ``9 (not in every channel)``.
"""

from __future__ import annotations

from PySide6.QtWidgets import QWidget

from datasets.core.timepoint_picker import TokenPicker
from pipeline.zstack import plane_number

PARTIAL_SUFFIX = " (not in every channel)"
MISSING_SUFFIX = " (not in this source)"
READING_TEXT = "Reading the Z-planes… they are listed here once the source has been read"


class ZPlanePicker(TokenPicker):
    """Tick the Z-planes to convert; ``subset()`` is a tuple of 0-based indices, ``()`` or ``None``."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(
            parent, noun="Z-planes", empty_text="No Z-planes ticked", reading_text=READING_TEXT,
            missing_suffix=MISSING_SUFFIX, partial_suffix=PARTIAL_SUFFIX,
            label=lambda index: str(plane_number(int(index))),
            reading_face="Reading the Z-planes…", all_face="Every Z-plane",
            reading_tip=("The source is still being read. Its Z-planes are listed here as soon as they are "
                         "known; a conversion started before then keeps every plane."),
            tooltip=("Which Z-planes to convert, by the number they were acquired at. Everything ticked keeps "
                     "the whole stack; the stride beside this then keeps every nth of the ticked ones. A kept "
                     "plane keeps its own number."))
        self.setObjectName("ZPlanePicker")

    def set_subset(self, indices) -> None:
        """Restore a saved selection of plane indices; empty ticks every plane."""
        super().set_subset(int(i) for i in (indices or ()))


def show_while_offered(binder, offered, *widgets: QWidget) -> None:
    """Show *widgets* (a row's caption and the picker) while ``offered()`` is true, after every refresh.

    The picker is not a spec widget, so the binder's own visibility rules do not reach it; this ties it
    to the same ``z_offered`` flag that shows the *Z stacks* and *Keep every nth Z-plane* rows, so the
    three appear and disappear together. Nothing hides under *Max projection only*: the stride and the
    pick choose which planes are projected.
    """
    def sync() -> None:
        want = bool(offered())
        for widget in widgets:
            widget.setVisible(want)

    binder.after_refresh(sync)
    sync()
