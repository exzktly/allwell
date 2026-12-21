"""Synthetic input that leaves Qt's mouse state as a real gesture does.

``QTest.mouseDClick`` (PySide6 6.7.3) sends press, release, press and no final release, so the process is left
believing a button is still down. The window it was sent to is deleted when the test ends, and the next window any
later test shows in the same process then receives no Enter event from a pointer move (``QTest.mouseMove`` onto it
changes nothing: ``underMouse()`` stays False, ``enterEvent`` never runs). ``tests/test_home_empty_state.py``'s
hover test failed in the fast lane for that reason whenever ``tests/test_heatmap_layout_panel.py`` ran before it in
the same worker, and passed alone. A real double click ends with a release, so :func:`double_click` sends one.
"""
from __future__ import annotations

from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest


def double_click(widget, button=Qt.LeftButton, modifier=Qt.NoModifier, pos: QPoint = QPoint()) -> None:
    """A double click on *widget* at *pos* (its centre when omitted), ending with the button released."""
    QTest.mouseDClick(widget, button, modifier, pos)
    QTest.mouseRelease(widget, button, modifier, pos)
