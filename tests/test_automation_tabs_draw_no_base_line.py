"""Automation's Queue / Recipes / Runs strip draws no white base line (design tracker P22).

In document mode Qt paints the tab bar's base in the palette's light colour, which is no theme colour: a 1 px white
line ran across the top of the strip. Measured in pixels on the real ``AutomationPage`` under the theme, so it is in
``tests/_lanes.py::UI_LANE_FILES``.
"""
from __future__ import annotations

from PySide6.QtWidgets import QApplication, QLabel

from datasets.job_queue.automation_view import AutomationPage
from datasets.job_queue.view import JobQueuePage
from ui import theme


def test_the_strip_draws_no_line_right_of_its_tabs(qtbot):
    QApplication.instance().setStyleSheet(theme.qss())
    page = AutomationPage(JobQueuePage(), QLabel("recipes"), QLabel("runs"))
    qtbot.addWidget(page)
    page.resize(900, 300)
    page.show()
    qtbot.waitExposed(page)
    img = page.grab().toImage()
    bar = page.tabs.tabBar()
    # Right of the last tab, across the bar's height, nothing is drawn: the column is the page's one background colour.
    x = bar.tabRect(bar.count() - 1).right() + 40
    assert x < page.width()
    column = [img.pixelColor(x, y).name() for y in range(bar.height())]
    lines = [(y, c) for y, c in enumerate(column) if c != column[-1]]
    assert not lines, f"a line across the strip, right of the tabs: {lines}"
