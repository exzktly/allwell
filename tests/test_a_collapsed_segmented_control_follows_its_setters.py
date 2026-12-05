"""A segmented control drawn as its pop-up shows the value and the greyed entries the control holds, however they changed.

Below the width its segments need, a collapsible ``SegmentedControl`` (every segmented spec in an inspector row, so the
whole phone Controls sheet) draws a pop-up choice in their place. The pop-up's entries were copied from the segments
only when the control collapsed, on a resize and when a user picked from it, so a change made by code — a restored
view, a reset, another page writing the same setting, a binder refresh — moved the hidden segments and left the pop-up
reading the old choice: the state said *violin*, the segment data said *violin*, and the button on screen read *Bars*.

Name the wrong implementation that still passes: one that re-syncs only from ``setCurrentIndex`` passes the value tests
and fails the greyed and re-worded ones; one that re-syncs only on the next resize passes nothing here, because no
resize happens between the change and the read. Each test reads the pop-up itself, the thing on screen, rather than the
control's ``currentData``, which was right all along.
"""

from __future__ import annotations

import pytest

pytest.importorskip("PySide6")
pytest.importorskip("pytestqt")

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtWidgets import QApplication, QVBoxLayout, QWidget  # noqa: E402

_ENABLED = int((Qt.ItemFlag.ItemIsSelectable | Qt.ItemFlag.ItemIsEnabled).value)
_GREYED = int(Qt.ItemFlag.ItemIsSelectable.value)


def _settle():
    for _ in range(5):
        QApplication.processEvents()


def _collapsed_control(qtbot):
    from widgets.segmented_control import SegmentedControl

    seg = SegmentedControl()
    qtbot.addWidget(seg)
    for text in ("Bars", "Beeswarm", "Violin", "Histogram"):
        seg.addSegment(text, data=text.lower())
    seg.setCollapsible(True)
    seg.resize(60, 30)
    seg.show()
    _settle()
    assert seg.isCollapsed(), "the fixture's control did not collapse at 60 px"
    assert seg._collapsed.currentText() == "Bars"
    return seg


def test_a_bound_spec_shows_a_value_written_elsewhere_in_its_pop_up(qtbot):
    """The reviewer's path: the real ``Binder`` and ``render_rows`` in a narrow inspector column, the setting written
    as a restore writes it, then the binder's refresh. The pop-up reads *Violin*, not the *Bars* it collapsed on."""
    from ui.controls import spec as k
    from ui.controls.binding import Binder, MappingStore
    from ui.controls.build import ColumnRows, render_rows
    from ui.controls.spec import ControlSpec, Option

    store = MappingStore({"bar.show": "bars"})
    spec = ControlSpec(id="show", kind=k.SEGMENTED, label="Show", place=k.appearance("Display"), bind="bar.show",
                       options=(Option("bars", "Bars"), Option("beeswarm", "Beeswarm"), Option("violin", "Violin"),
                                Option("histogram", "Histogram")))
    binder = Binder(store)
    host = QWidget()
    qtbot.addWidget(host)
    column = QVBoxLayout(host)
    bound = render_rows(ColumnRows(host, column), [spec], binder)
    binder.refresh()
    host.resize(200, 200)
    host.show()
    _settle()
    seg = bound["show"].widget
    assert seg.isCollapsed(), "the fixture's control did not collapse in a 200 px row"
    assert seg._collapsed.currentText() == "Bars"

    binder.write("bar.show", "violin")
    _settle()
    assert seg.currentData() == "violin"
    assert seg._collapsed.currentText() == "Violin", \
        f"the pop-up reads {seg._collapsed.currentText()!r} while the setting is 'violin'"


def test_set_current_by_data_and_index_move_the_pop_up(qtbot):
    seg = _collapsed_control(qtbot)
    seg.setCurrentByData("histogram")
    assert seg._collapsed.currentText() == "Histogram", \
        f"the pop-up reads {seg._collapsed.currentText()!r} after setCurrentByData('histogram')"
    seg.setCurrentIndex(1)
    assert seg._collapsed.currentText() == "Beeswarm", \
        f"the pop-up reads {seg._collapsed.currentText()!r} after setCurrentIndex(1)"


def test_a_segment_greyed_by_code_is_greyed_in_the_pop_up(qtbot):
    seg = _collapsed_control(qtbot)
    seg.setSegmentEnabled(3, False)
    assert seg._collapsed.itemData(3, Qt.UserRole - 1) == _GREYED, "a greyed segment is still choosable in the pop-up"
    seg.setSegmentEnabled(3, True)
    assert seg._collapsed.itemData(3, Qt.UserRole - 1) == _ENABLED, "a segment enabled again stays greyed in the pop-up"


def test_a_segment_re_worded_by_code_is_re_worded_in_the_pop_up(qtbot):
    seg = _collapsed_control(qtbot)
    seg.setSegmentText(0, "Bars (3)")
    assert seg._collapsed.itemText(0) == "Bars (3)", \
        f"the pop-up's first entry reads {seg._collapsed.itemText(0)!r} after the segment became 'Bars (3)'"
    assert seg._collapsed.currentText() == "Bars (3)"
