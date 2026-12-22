"""A label that can wrap inside a path, without changing what it says.

Qt breaks a line after a space, ``/`` and ``-``, but never inside ``C:\\Users\\…`` or a name joined with ``_``, so a
word-wrapped label holding a long path asks for the whole path's width. :class:`BreakingLabel` draws a zero-width
space after each ``/``, ``\\`` and ``_`` to give it those break points. The space is for display only: ``text()``
returns what was set, and what a person copies from a label made :meth:`selectable` carries none.
"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QAction, QClipboard, QGuiApplication, QKeySequence
from PySide6.QtWidgets import QLabel, QWidget

_BREAK = "\u200b"
_BREAK_AFTER = ("/", "\\", "_")


def breakable(text: str) -> str:
    """*text* with a zero-width space, which draws nothing, after each character a path may wrap at."""
    for mark in _BREAK_AFTER:
        text = text.replace(mark, mark + _BREAK)
    return text


class BreakingLabel(QLabel):
    """A plain-text label whose paths wrap. Word wrap is the caller's to set."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._value = ""
        self._selectable = False
        self.setTextFormat(Qt.PlainText)

    def setText(self, text: str) -> None:  # noqa: N802 - Qt's name
        self._value = text.replace(_BREAK, "")
        super().setText(breakable(self._value))

    def text(self) -> str:
        return self._value

    def selectable(self) -> None:
        """Let the text be selected and copied, by the mouse, the copy key and a context menu."""
        self._selectable = True
        self.setTextInteractionFlags(Qt.TextSelectableByMouse)
        copy = QAction("Copy", self)
        copy.triggered.connect(self.copy_selection)
        self.addAction(copy)
        self.setContextMenuPolicy(Qt.ActionsContextMenu)

    def _selection(self) -> str:
        return self.selectedText().replace(_BREAK, "")

    def copy_selection(self) -> None:
        if self.hasSelectedText():
            QGuiApplication.clipboard().setText(self._selection())

    def keyPressEvent(self, event) -> None:  # noqa: N802 - Qt's name
        if self._selectable and event.matches(QKeySequence.Copy):
            self.copy_selection()      # Qt's own copy would take the zero-width spaces with it
            return
        super().keyPressEvent(event)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802 - Qt's name
        super().mouseReleaseEvent(event)
        clipboard = QGuiApplication.clipboard()
        # Where a selection is itself a clipboard (X11's middle-click paste), Qt has just put the drawn text on it.
        if self._selectable and self.hasSelectedText() and clipboard.supportsSelection():
            clipboard.setText(self._selection(), QClipboard.Selection)
