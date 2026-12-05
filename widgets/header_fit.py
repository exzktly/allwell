"""Keep every header label of a table whole, however its columns are stretched.

A stretched column takes what the others leave, and on a phone's screen that was 50 px for a header that needs 78:
Qt then clips the label from both sides ("oble" for *Problem*). Qt holds a stretched section to no minimum — not
``minimumSectionSize``, not its label — so :func:`keep_labels_whole` decides it: while the stretched columns' share
of the header is at least as wide as their labels as the style draws them (``QHeaderView.sectionSizeHint``, which
counts the style sheet's padding and weight) they stretch, and when it is not they stop stretching and are sized to
their labels, so the table scrolls sideways inside itself rather than cutting its headings. No other column changes
width.

The decision is made again whenever the header is resized or its font or style changes: made once, when the table
was built, it was made in the desk's type and at the desk's width, and a phone's touch scaling then drew Statistics'
"Effect size" 122 px wide in a column given 100.

Qt only: no knowledge of the application.
"""

from __future__ import annotations

from PySide6.QtCore import QEvent, QObject, QTimer
from PySide6.QtWidgets import QHeaderView

#: The events after which the stretched columns' share, or their labels' widths, may have changed.
_REFIT = (QEvent.Resize, QEvent.FontChange, QEvent.StyleChange, QEvent.Polish)
#: On a header: the sections :func:`keep_labels_whole` stretches while their labels fit.
_STRETCHED = "_aw_stretched_sections"


def _stretched(header: QHeaderView) -> list[int]:
    return [int(i) for i in (header.property(_STRETCHED) or [])]


def _fit(header: QHeaderView) -> None:
    """Stretch the header's stretched sections while their share holds their labels; otherwise size them to them."""
    stretched = [i for i in _stretched(header) if i < header.count() and not header.isSectionHidden(i)]
    if not stretched:
        return
    others = sum(header.sectionSize(i) for i in range(header.count())
                 if i not in stretched and not header.isSectionHidden(i))
    share = (header.width() - others) / len(stretched)
    fits = share >= max(header.sectionSizeHint(i) for i in stretched)
    for i in stretched:
        if fits:
            header.setSectionResizeMode(i, QHeaderView.Stretch)
        else:
            header.setSectionResizeMode(i, QHeaderView.Interactive)
            header.resizeSection(i, header.sectionSizeHint(i))


class _Refit(QObject):
    """Decides a header's stretched columns again, on the next turn of the event loop, after it changes size, font
    or style."""

    def eventFilter(self, obj, event):          # noqa: N802  (Qt's name)
        if event.type() in _REFIT and isinstance(obj, QHeaderView):
            QTimer.singleShot(0, obj, lambda h=obj: _fit(h))
        return False


_FILTER: _Refit | None = None


def keep_labels_whole(header: QHeaderView) -> None:
    """Keep *header*'s stretched columns — those in ``Stretch`` mode, and the last one when it stretches — no
    narrower than their labels, now and whenever the header's size, font or style changes. Call it once the labels
    and resize modes are set. Idempotent."""
    global _FILTER
    if header.property(_STRETCHED) is None:
        stretched = [i for i in range(header.count()) if header.sectionResizeMode(i) == QHeaderView.Stretch]
        if header.stretchLastSection() and header.count():
            # One mechanism for both: the last section stretched by mode, which this can switch off and on again.
            header.setStretchLastSection(False)
            stretched = sorted({*stretched, header.count() - 1})
        header.setProperty(_STRETCHED, stretched)
        if _FILTER is None:
            _FILTER = _Refit()
        header.installEventFilter(_FILTER)
    _fit(header)
