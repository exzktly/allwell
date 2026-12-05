"""Keep every header label of a table whole, however its columns are stretched.

A stretched column takes what the others leave, and on a phone's screen that was 50 px for a header that needs 78:
Qt then clips the label from both sides ("oble" for *Problem*). :func:`keep_labels_whole` makes no section narrower
than its widest label as the style draws it (``QHeaderView.sectionSizeHint``, which counts the style sheet's padding
and weight), so a table too narrow for its columns scrolls sideways inside itself rather than cutting its headings.

The labels are measured again whenever the header's font or style changes: measured once, when the table is built,
they were measured in the desk's type, and a phone's touch scaling then drew Statistics' "Effect size" 107 px wide in
a column held to the 98 it had needed before.

Qt only: no knowledge of the application.
"""

from __future__ import annotations

from PySide6.QtCore import QEvent, QObject, QTimer
from PySide6.QtWidgets import QHeaderView

#: The events after which a header's labels may measure differently.
_REMEASURE = (QEvent.FontChange, QEvent.StyleChange, QEvent.Polish)
#: The section size a header had before :func:`keep_labels_whole`, the floor it is never held below.
_OWN_MIN = "_aw_own_min_section"


def _fit(header: QHeaderView) -> None:
    hints = [header.sectionSizeHint(i) for i in range(header.count())]
    if hints:
        header.setMinimumSectionSize(max(int(header.property(_OWN_MIN) or 0), max(hints)))


class _Remeasure(QObject):
    """Measures a header's labels again, on the next turn of the event loop, after its font or style changes."""

    def eventFilter(self, obj, event):          # noqa: N802  (Qt's name)
        if event.type() in _REMEASURE and isinstance(obj, QHeaderView):
            QTimer.singleShot(0, obj, lambda h=obj: _fit(h))
        return False


_FILTER: _Remeasure | None = None


def keep_labels_whole(header: QHeaderView) -> None:
    """Hold every section of *header* at least as wide as its widest label, now and after every change of font or
    style. Call it once the labels are set. Idempotent."""
    global _FILTER
    if header.property(_OWN_MIN) is None:
        header.setProperty(_OWN_MIN, header.minimumSectionSize())
        if _FILTER is None:
            _FILTER = _Remeasure()
        header.installEventFilter(_FILTER)
    _fit(header)
