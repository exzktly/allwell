"""A list row with keyboard focus shows a ring.

A list row is painted by hand (``widgets.list_row``), so the style sheet's ``QPushButton:focus`` edge never showed on
it: a focused row looked like every other.
"""

from __future__ import annotations

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtGui import QColor  # noqa: E402
from PySide6.QtWidgets import QApplication, QPushButton, QVBoxLayout, QWidget  # noqa: E402

from ui import theme  # noqa: E402
from widgets.list_row import make_list_row, make_two_line_row  # noqa: E402


def _settle():
    for _ in range(4):
        QApplication.processEvents()


@pytest.mark.parametrize("make", [lambda b: make_list_row(b, hairline=False),
                                  lambda b: make_two_line_row(b, "What it shows", hairline=False)],
                         ids=["list-row", "two-line-row"])
def test_a_focused_list_row_has_an_edge_in_the_accent_and_nothing_moves(qtbot, make):
    host = QWidget()
    qtbot.addWidget(host)
    column = QVBoxLayout(host)
    other, row = QPushButton("elsewhere"), QPushButton("Fit ›")
    column.addWidget(other)
    column.addWidget(row)
    make(row)
    host.resize(240, 160)
    host.show()
    host.activateWindow()
    qtbot.waitExposed(host)

    def look(holder):
        holder.setFocus(Qt.TabFocusReason)
        qtbot.waitUntil(holder.hasFocus)
        _settle()
        return row.grab().toImage(), row.geometry()

    plain, at = look(other)
    ringed, still = look(row)
    assert ringed != plain and still == at
    accent, (w, h) = QColor(theme.Colors.accent), (ringed.width(), ringed.height())
    edge = [(0, h // 2), (w - 1, h // 2), (w // 2, 0), (w // 2, h - 1)]
    assert [ringed.pixelColor(x, y) for x, y in edge] == [accent] * 4
    assert all(plain.pixelColor(x, y) != accent for x, y in edge)
    assert look(other)[0] == plain
