"""Rows U9 and U11: the editor with its three-frame strip (panes 1 : 3 : 1) fits a 1440 x 900 desk screen, measured in geometry.

A layout test, so it is on the local UI lane (``tests/_lanes.py::UI_LANE_FILES``) and not in CI; what the strip does is held by
``tests/test_tracking_editor_strip.py``. The editor is a dialog, not a page, so ``tests/_page_tour.py`` does not reach it.
"""

from __future__ import annotations

import pytest
from PySide6.QtCore import QRect

from review.features.tracking import strip_compute as sc
from tests.test_tracking_editor_tools import TP, Page, clean_memo, desk  # noqa: F401 — fixtures

pytest.importorskip("tifffile")


def test_on_a_1440_by_900_desk_the_window_fits_the_screen_and_the_panes_are_a_fifth_three_fifths_and_a_fifth(
        qtbot, tmp_path):
    from tests._screens import FakeScreen

    with FakeScreen(QRect(0, 0, 1440, 900)):
        page = Page(qtbot, tmp_path)
        editor = page.editor
        editor.show()
        qtbot.waitUntil(lambda: editor.pane(sc.NEXT).timepoint() == TP[1], timeout=10000)
        size = editor.size()
        assert (size.width(), size.height()) == (1368, 720)
        hint = editor.minimumSizeHint()
        assert hint.width() <= 1440 and hint.height() <= 900
        middle, left, right = page.canvas.width(), editor.pane(sc.PREVIOUS).width(), editor.pane(sc.NEXT).width()
        assert abs(left - right) <= 1
        assert middle / left == pytest.approx(3.0, rel=0.02)       # 1 : 3 : 1
        assert left + middle + right <= 1368
        assert left >= 260 and middle >= 800                       # measured 267 | 802 | 267; 1 : 4 : 1 gave 223 | 891 | 223
