"""The inspector's view group holds views only, and a view the page has nothing for looks disabled (design tracker P14).

*Share ▾* was the last segment of the Data · Appearance · Detail button, a command joined to three views. It now
follows the group a gap away, as a button of its own. And a disabled view must not look like a view that is merely
not chosen: its label is drawn in a dimmer ink than an enabled, unlit one. Both are measured on the widget as drawn.
"""

from __future__ import annotations


def _group(qtbot):
    from PySide6.QtWidgets import QApplication, QToolButton, QWidget

    from ui import theme
    from widgets.page_tabs import PageTabs

    QApplication.instance().setStyleSheet(theme.qss())
    host = QWidget()
    qtbot.addWidget(host)
    group = PageTabs([("data", "Data"), ("appearance", "Appearance"), ("detail", "Detail")], host)
    share = QToolButton(host)
    share.setText("Share")
    group.addTrailing(share)
    group.setTabEnabled("detail", False)
    host.resize(500, 60)
    host.show()
    QApplication.processEvents()
    return group, share, host


def test_share_stands_a_gap_after_the_views_as_a_button_of_its_own(qtbot):
    from ui import theme

    group, share, _host = _group(qtbot)
    last = group.segment("detail")
    assert share.geometry().left() - (last.geometry().right() + 1) >= theme.Spacing.sm
    assert share.property("segment") == "only"
    assert last.property("segment") == "last"


def _brightest_ink(button) -> int:
    img = button.grab().toImage()
    return max(img.pixelColor(x, y).lightness() for x in range(img.width()) for y in range(img.height()))


def test_a_disabled_view_draws_dimmer_than_an_unchosen_one(qtbot):
    group, _share, _host = _group(qtbot)
    unchosen, disabled = _brightest_ink(group.segment("data")), _brightest_ink(group.segment("detail"))
    assert disabled < unchosen - 40, (unchosen, disabled)
