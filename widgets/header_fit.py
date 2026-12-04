"""Keep every header label of a table whole, however its columns are stretched.

A stretched column takes what the others leave, and on a phone's screen that was 50 px for a header that needs 78:
Qt then clips the label from both sides ("oble" for *Problem*). :func:`keep_labels_whole` makes no section narrower
than its widest label as the style draws it (``QHeaderView.sectionSizeHint``, which counts the style sheet's padding
and weight), so a table too narrow for its columns scrolls sideways inside itself rather than cutting its headings.

Qt only: no knowledge of the application.
"""

from __future__ import annotations

from PySide6.QtWidgets import QHeaderView


def keep_labels_whole(header: QHeaderView) -> None:
    """Hold every section of *header* at least as wide as its widest label. Call it once the labels are set."""
    hints = [header.sectionSizeHint(i) for i in range(header.count())]
    if hints:
        header.setMinimumSectionSize(max(header.minimumSectionSize(), max(hints)))
