"""The inspector says its page was laid out again without an event filter (``widgets.inspector``).

The inspector installed itself as an event filter on every page holder to see a ``LayoutRequest`` or ``Resize``, so
Python ran for every event a holder received — including those of a holder being deleted after its page was dropped.
On Windows 365 (an iPhone Duo), pressing **Analyze** from the Nanowells Distribution view crashed the app with an
access violation on the filter's first line; the rail's ☰ crash was the same shape (``test_rail_nav_needs_no_event_
filter.py``). Not reproduced off Windows. The holder's own layout now reports that it was given its geometry, which
is what the two events led to, and ``contentResized`` still follows a page that grows and an inspector resized.
"""

from __future__ import annotations

import pytest

pytest.importorskip("PySide6")


def _inspector(qtbot):
    from PySide6.QtWidgets import QLabel, QVBoxLayout, QWidget

    from widgets.inspector import Inspector

    insp = Inspector()
    qtbot.addWidget(insp)
    insp.setTabs([("data", "Data")])
    page = QWidget()
    QVBoxLayout(page).addWidget(QLabel("one", page))
    insp.pushPage("p", "Page", page)
    insp.resize(300, 400)
    insp.show()
    qtbot.waitExposed(insp)
    return insp, page


def test_a_page_that_grows_is_reported(qtbot):
    from PySide6.QtWidgets import QApplication, QLabel

    insp, page = _inspector(qtbot)
    seen = []
    insp.contentResized.connect(lambda: seen.append(1))
    page.layout().addWidget(QLabel("two", page))
    QApplication.processEvents()
    assert seen, "a row added to the page was not reported"


def test_an_inspector_resized_is_reported(qtbot):
    from PySide6.QtWidgets import QApplication

    insp, _page = _inspector(qtbot)
    seen = []
    insp.contentResized.connect(lambda: seen.append(1))
    insp.resize(360, 500)
    QApplication.processEvents()
    assert seen, "the holder resized was not reported"


def test_the_inspector_filters_no_events():
    from PySide6.QtWidgets import QWidget

    from widgets.inspector import Inspector

    assert Inspector.eventFilter is QWidget.eventFilter, "Inspector overrides eventFilter again"
