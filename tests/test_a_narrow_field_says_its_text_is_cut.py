"""A field narrower than its text says the text is cut: an ellipsis on a combo, a header kept whole, and a check that
finds the fields that do neither (UX review U5).

A ``QComboBox`` clips its chosen entry at the field's edge with no ellipsis, so a band's Property combo held at 112 px
wrote "Mean Intens" — a cut word that reads as a different one. ``widgets.elided_combo.elide_text`` and
``LabeledComboBox`` (whose docstring always promised it) now draw the entry shortened with "…". Each is held to
the exact pixels of a plain combo showing the expected elided string, so a combo that clips, or elides to some
other width, fails. ``widgets.header_fit.keep_labels_whole`` holds a stretched column at least as wide as its label;
``tests/_layout_checks.clipped_fields`` is what the every-page tour uses to find all three kinds.
"""

from __future__ import annotations

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtWidgets import (  # noqa: E402
    QApplication, QComboBox, QHeaderView, QLineEdit, QStyle, QStyleOptionComboBox, QTableWidget, QVBoxLayout, QWidget,
)

from tests._layout_checks import clipped_fields  # noqa: E402
from ui import theme  # noqa: E402
from widgets.elided_combo import elide_text  # noqa: E402
from widgets.header_fit import keep_labels_whole  # noqa: E402
from widgets.labeled_combo import unlabelled  # noqa: E402

LONG = "Mean Intensity (above threshold)"
WIDTH = 112


@pytest.fixture(autouse=True)
def _themed(qapp):
    before = qapp.styleSheet()
    qapp.setStyleSheet(theme.qss())
    yield
    qapp.setStyleSheet(before)


def _shown(qtbot, box: QComboBox, text: str) -> QComboBox:
    box.addItem(text)
    # One size for every box compared: a LabeledComboBox sizes itself 2 px shorter than a plain combo.
    box.setFixedSize(WIDTH, QComboBox().sizeHint().height())
    qtbot.addWidget(box)
    box.show()
    qtbot.waitExposed(box)
    return box


def _expected_elision(box: QComboBox) -> str:
    opt = QStyleOptionComboBox()
    opt.initFrom(box)
    field = box.style().subControlRect(QStyle.CC_ComboBox, opt, QStyle.SC_ComboBoxEditField, box)
    return box.fontMetrics().elidedText(box.currentText(), Qt.ElideRight, field.width())


def _pixels(box: QWidget):
    return box.grab().toImage()


@pytest.mark.parametrize("make", [lambda: elide_text(QComboBox()), lambda: unlabelled("Property")],
                         ids=["elide_text", "LabeledComboBox"])
def test_a_narrow_combo_draws_its_entry_shortened_with_an_ellipsis(qtbot, make):
    box = _shown(qtbot, make(), LONG)
    said = _expected_elision(box)
    assert said.endswith("…") and said != LONG                   # the fixture is narrow enough to cut it
    plain = _shown(qtbot, QComboBox(), said)                      # what the combo must look like, drawn by Qt itself
    assert _pixels(box) == _pixels(plain)
    clipped = _shown(qtbot, QComboBox(), LONG)                    # and what it must not: Qt's own clip
    assert _pixels(box) != _pixels(clipped)


def test_a_combo_wide_enough_draws_its_entry_as_qt_does(qtbot):
    box = elide_text(QComboBox())
    box.addItem("GFP")
    plain = QComboBox()
    plain.addItem("GFP")
    for b in (box, plain):
        b.setFixedSize(WIDTH, QComboBox().sizeHint().height())
        qtbot.addWidget(b)
        b.show()
        qtbot.waitExposed(b)
    assert _pixels(box) == _pixels(plain)


def test_a_column_squeezed_below_its_label_is_held_at_the_label(qtbot):
    # A phone's layout left Triage's stretched Problem column 50 px of the 78 its label needs. Squeezed directly
    # here: Qt clamps a section to the header's minimum, which is what keep_labels_whole sets.
    table = QTableWidget(1, 6)
    table.setHorizontalHeaderLabels(["Stage", "Well", "Field", "Time", "Problem", "Decision"])
    header = table.horizontalHeader()
    header.setSectionResizeMode(QHeaderView.Interactive)
    keep_labels_whole(header)
    qtbot.addWidget(table)
    table.show()
    qtbot.waitExposed(table)
    header.resizeSection(4, 20)
    QApplication.processEvents()
    assert header.sectionSize(4) >= header.sectionSizeHint(4) > 20


def _window(qtbot, *widgets) -> QWidget:
    host = QWidget()
    lay = QVBoxLayout(host)
    for w in widgets:
        lay.addWidget(w)
    qtbot.addWidget(host)
    host.show()
    qtbot.waitExposed(host)
    return host


def test_the_check_finds_a_clipped_combo_and_leaves_an_eliding_one(qtbot):
    clipped, eliding = QComboBox(), elide_text(QComboBox())
    for box in (clipped, eliding):
        box.addItem(LONG)
        box.setFixedWidth(WIDTH)
    found = clipped_fields(_window(qtbot, clipped, eliding))
    assert [f.check for f in found] == ["field"] and LONG[:20] in found[0].detail


def test_the_check_finds_a_cut_placeholder_and_a_cut_header(qtbot):
    edit = QLineEdit()
    edit.setPlaceholderText("Name of the selected set")
    edit.setFixedWidth(122)
    table = QTableWidget(1, 5)
    table.setHorizontalHeaderLabels(["Name", "Axes", "Wells", "Cells inside", "In use"])
    table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
    table.setFixedWidth(380)
    found = clipped_fields(_window(qtbot, edit, table))
    details = " ".join(f.detail for f in found)
    assert "placeholder" in details and "'Name of the selected set'" in details
    assert "header" in details and "'Cells inside'" in details


def test_a_header_grown_after_it_was_fitted_is_measured_again(qtbot):
    # The page tour, phone upright: Statistics' "Effect size" was held to the 98 px its heading needed in the desk's
    # type, then drawn 107 px wide once a phone's touch scaling enlarged the type, and cut. A style change (what the
    # phone's scaling makes) has the labels measured again.
    table = QTableWidget(1, 3)
    table.setHorizontalHeaderLabels(["Comparison", "p", "Effect size"])
    header = table.horizontalHeader()
    keep_labels_whole(header)
    qtbot.addWidget(table)
    table.show()
    qtbot.waitExposed(table)
    before = header.minimumSectionSize()
    table.setStyleSheet("QHeaderView::section { font-size: 22pt; }")
    qtbot.waitUntil(lambda: header.minimumSectionSize() > before, timeout=2000)
    assert header.minimumSectionSize() >= max(header.sectionSizeHint(i) for i in range(header.count()))
