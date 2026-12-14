"""A read-only block of result sentences that scrolls instead of growing.

A dialog that writes its outcome into a word-wrapped ``QLabel`` grows by every line it writes: the Z-stack
measurements' summary and the scheduler test's are a dozen sentences or more, and the window then ran past the screen
with no way to scroll to its foot. This is a ``QPlainTextEdit`` that wraps at the widget's width, scrolls when the
text is taller than the space the layout gives it, and keeps ``QLabel``'s ``setText`` / ``text`` so a caller and its
tests read it the same way. The text stays selectable, so a sentence can be copied.
"""

from __future__ import annotations

from PySide6.QtWidgets import QFrame, QPlainTextEdit, QSizePolicy, QWidget


class ResultText(QPlainTextEdit):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setReadOnly(True)
        self.setLineWrapMode(QPlainTextEdit.LineWrapMode.WidgetWidth)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setVisible(False)          # nothing to show until a result arrives

    def setText(self, text: str) -> None:  # noqa: N802 — QLabel's name, kept so callers read either the same way
        self.setPlainText(text)
        self.setVisible(bool(text))

    def text(self) -> str:
        return self.toPlainText()
