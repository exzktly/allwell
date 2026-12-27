"""A list, tree or table drawn with alternating rows takes the theme's alternate colour, never the palette's white.

Reported on a phone, true at a desk too: Remote storage's folders drew every other row white, its pale text barely
legible, because the theme set ``alternate-background-color`` for tables alone and a tree took the palette's
``AlternateBase``. Home ▸ Pipeline Info's tree is the other alternating tree.
"""

from __future__ import annotations

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import QPoint  # noqa: E402
from PySide6.QtGui import QColor, QCursor  # noqa: E402
from PySide6.QtWidgets import QApplication, QTreeWidget, QTreeWidgetItem  # noqa: E402


def test_a_tree_s_alternate_rows_are_the_theme_s_colour(qtbot):
    """The edit that breaks it: ``alternate-background-color`` back on ``QTableView, QTableWidget`` alone."""
    from ui import theme

    tree = QTreeWidget()
    qtbot.addWidget(tree)
    tree.setStyleSheet(theme.qss())
    tree.setAlternatingRowColors(True)
    tree.setHeaderHidden(True)
    for text in ("first", "second", "third"):
        QTreeWidgetItem(tree, [text])
    tree.resize(240, 160)
    # The cursor away from the tree before it is shown: the cursor is the process's, and a test before this one in
    # the same worker can leave it over the row measured, which then draws in ``Colors.hover`` (#212b3b) and fails a
    # check that is not about hover.
    QCursor.setPos(QPoint(10_000, 10_000))
    tree.show()
    QApplication.processEvents()
    second = tree.visualItemRect(tree.topLevelItem(1))
    image = tree.viewport().grab().toImage()
    pixel = image.pixelColor(second.right() - 4, second.center().y())
    assert pixel.lightness() < 128, f"the alternate row is drawn {pixel.name()}, not the dark theme's colour"
    assert pixel.name() == QColor(theme.Colors.control).name()
