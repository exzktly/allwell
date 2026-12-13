"""smFISH's status line wraps to the page's width instead of asking for the width of its longest sentence.

The line under the image reads ``Loaded A01, field F001, 0 h. Plane 2 of 11 · measured on max projection`` on a Z-stack
dataset. It was a one-line label, so on a 432 px phone its text was cut off ("… measured on m") and the page's content
asked for more room than the screen has. The test drives the page's real builder in the minimal shell, sets the line
through the page's own ``_smfish_set_status``, and measures it at a phone's width in whatever font this runs in.
"""

from __future__ import annotations

import pytest

pytest.importorskip("PySide6")

STATUS = "Loaded A01, field F001, 0 h. Plane 2 of 11 · measured on max projection"


def test_the_status_line_wraps_inside_a_phone_wide_page(qtbot):
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QFontMetrics
    from PySide6.QtWidgets import QHBoxLayout, QWidget

    from review.features.smfish.tab_view import _smfish_set_status, build_smfish_tab
    from tests._minimal_shell import minimal_shell

    ctx, window = minimal_shell(qtbot)
    frame = QWidget()
    QHBoxLayout(frame)
    window.setCentralWidget(frame)
    build_smfish_tab(ctx, frame)
    label = ctx.widgets.get("_smfish_status_label")
    # A page narrower than the sentence set on one line, whatever the font: three quarters of its natural width.
    one_line = QFontMetrics(label.font()).horizontalAdvance(STATUS)
    width = max(120, one_line * 3 // 4)
    window.resize(width, 700)
    window.show()
    _smfish_set_status(ctx, STATUS)
    qtbot.waitUntil(label.isVisible, timeout=2000)
    qtbot.wait(50)
    assert label.wordWrap()
    assert label.width() <= width, f"the status line is {label.width()} px in a page {width} px wide"
    need = QFontMetrics(label.font()).boundingRect(0, 0, label.width(), 100_000, int(Qt.TextWordWrap), STATUS).height()
    assert need > QFontMetrics(label.font()).height(), "the fixture's page is wide enough to hold the sentence on one line"
    assert label.height() >= need, f"wrapped text needs {need}px, has {label.height()}px"
