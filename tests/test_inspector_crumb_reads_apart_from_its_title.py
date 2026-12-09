"""The inspector's header draws its crumb apart from its title (design tracker P24).

On a pushed page the header shows the tab ("Data") above the page's title ("Layout"). Both labels carried a ``role``
property that no stylesheet rule reads, so they drew in one font and one ink and read as a heading wrapped onto two
lines — "Data Layout" on the Heat Map's inspector. The crumb is now in the help role (smaller, secondary ink) and the
title a section heading. Measured on the real ``widgets.inspector.Inspector`` under the theme.

Appearance, so in ``tests/_lanes.py::UI_LANE_FILES``. The guard that nothing sets a ``role`` property again is in
``tests/test_theme_selectors.py``, which CI runs.
"""
from __future__ import annotations

from PySide6.QtGui import QColor
from PySide6.QtWidgets import QApplication, QLabel

from ui import theme


def test_the_crumb_is_smaller_and_in_the_secondary_ink(qtbot):
    from widgets.inspector import Inspector

    QApplication.instance().setStyleSheet(theme.qss())
    ins = Inspector()
    qtbot.addWidget(ins)
    ins.setTabs([("data", "Data"), ("appearance", "Appearance")])
    ins.setTabWidget("data", QLabel("body"))
    ins.resize(360, 300)
    ins.show()
    qtbot.waitExposed(ins)
    ins.pushPage("data", "Layout", QLabel("layout page"))
    QApplication.processEvents()

    crumb, title = ins.crumb_label, ins.title_label
    assert (crumb.text(), title.text()) == ("Data", "Layout")

    def ink(label):
        return label.palette().color(label.foregroundRole()).name()

    assert ink(crumb) == QColor(theme.Colors.text_secondary).name()
    assert ink(title) == QColor(theme.Colors.text_primary).name()
    assert crumb.fontInfo().pixelSize() < title.fontInfo().pixelSize()
