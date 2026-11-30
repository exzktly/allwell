"""A one-line label that gives way by cutting its text short with an ellipsis, never by wrapping.

A row's caption sits beside a control on one line. A plain ``QLabel``'s minimum width is its whole text, so a long
caption holds a narrow sheet wider than the screen; a word-wrapped one breaks onto a second line and makes the row
taller than its neighbours. :class:`ElidedLabel` reports its whole text as its preferred width and only a few
characters as its minimum: given its text's width it draws it whole, given less it draws as much as fits and an
ellipsis. ``text()`` is always the whole text — what reads a caption by its text still finds it — and the whole text is
the label's tooltip, so what was cut can still be read.

Labels that are the captions of one column of rows can share a :class:`CaptionColumn`: each then asks for the widest
member's text as its preferred width, so the controls beside them start at one edge while there is room, and a row
that is short of room still cuts its own caption short rather than growing.

No All-Well coupling — a plain reusable widget (belongs in ``widgets/``).
"""

from __future__ import annotations

import weakref

import shiboken6
from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QPainter
from PySide6.QtWidgets import QLabel, QSizePolicy, QWidget

#: How many characters (and the ellipsis) a squeezed caption still shows.
MIN_CHARS = 3


class CaptionColumn:
    """The captions of one column of rows: each asks for the widest one's width (see the module docstring)."""

    def __init__(self) -> None:
        self._members: weakref.WeakSet = weakref.WeakSet()

    def add(self, label: "ElidedLabel") -> None:
        self._members.add(label)
        label._column = self
        self.changed()

    def _live(self) -> list:
        return [m for m in list(self._members) if shiboken6.isValid(m)]

    def width(self) -> int:
        """The widest member's text, in its own font."""
        return max((m.text_width() for m in self._live()), default=0)

    def changed(self) -> None:
        for member in self._live():
            member.updateGeometry()


class ElidedLabel(QLabel):
    """One line; cut short with "…" when given less than its text."""

    def __init__(self, text: str = "", parent: QWidget | None = None) -> None:
        super().__init__(text, parent)
        self._column: CaptionColumn | None = None
        self.setWordWrap(False)
        self.setTextFormat(Qt.PlainText)
        self.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Preferred)
        self.setToolTip(text)
        self.setProperty("elidesText", True)          # the layout checks read a cut caption as fitted (its tooltip)

    def setText(self, text: str) -> None:  # noqa: N802 — Qt naming
        """The text, and the tooltip that shows it whole."""
        super().setText(text)
        self.setToolTip(text)
        if self._column is not None:
            self._column.changed()

    def text_width(self) -> int:
        """The width the whole text asks for on its own, margins included. Measured from the text as drawn — an
        ampersand included: a label with a buddy measures ``&`` as a mnemonic marker, so "Largest & smallest" asked
        for less than it drew and was always cut short."""
        self.ensurePolished()
        margins = self.contentsMargins()
        own = self.fontMetrics().horizontalAdvance(self.text()) + margins.left() + margins.right() + 2 * self.margin()
        return max(QLabel.sizeHint(self).width(), own)

    def sizeHint(self) -> QSize:  # noqa: N802 — Qt naming
        hint = super().sizeHint()
        width = max(hint.width(), self.text_width())
        if self._column is not None:
            width = max(width, self._column.width())
        return QSize(width, hint.height())

    def minimumSizeHint(self) -> QSize:  # noqa: N802 — Qt naming
        hint = super().minimumSizeHint()
        self.ensurePolished()
        metrics = self.fontMetrics()
        text = self.text()
        least = metrics.horizontalAdvance(text[:MIN_CHARS] + "…") if len(text) > MIN_CHARS else hint.width()
        margins = self.contentsMargins()
        return QSize(min(hint.width(), least + margins.left() + margins.right() + 2 * self.margin()), hint.height())

    def is_elided(self) -> bool:
        """Whether the text is cut short at the width the label has now."""
        return self.fontMetrics().horizontalAdvance(self.text()) > self.contentsRect().width()

    def paintEvent(self, event) -> None:  # noqa: N802 — Qt naming
        if not self.is_elided() and "&" not in self.text():
            super().paintEvent(event)
            return
        # Drawn here, cut short or not, when the text holds an ampersand: a label with a buddy would draw ``&`` as a
        # mnemonic marker (hidden), and the caption is its literal text.
        rect = self.contentsRect()
        shown = self.fontMetrics().elidedText(self.text(), Qt.ElideRight, rect.width())
        painter = QPainter(self)
        self.style().drawItemText(painter, rect, int(self.alignment() | Qt.AlignVCenter), self.palette(),
                                  self.isEnabled(), shown, self.foregroundRole())
        painter.end()
