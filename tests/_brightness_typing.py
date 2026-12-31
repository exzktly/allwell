"""Typing into a brightness row's boxes with real keys: only typing counts there (``review.core.brightness_row``)."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtTest import QTest


def type_box(edit, text: str, key=Qt.Key_Return) -> None:
    """Type *text* over what *edit* holds, then press *key* (``None``: none, the box is not left or entered)."""
    edit.selectAll()
    QTest.keyClicks(edit, text)
    if key is not None:
        QTest.keyClick(edit, key)


def type_range(row, low: str, high: str) -> None:
    """Both ends typed, then Enter: one range."""
    type_box(row.low, low, None)
    type_box(row.high, high)
