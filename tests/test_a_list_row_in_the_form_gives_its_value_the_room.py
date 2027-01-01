"""A list row of the form gives its value what its short name leaves: the value is drawn at the right edge, so the
name takes its own width, not the whole label column, and a value still too long for the row is readable in the
tooltip (``widgets.control_band_form``). Driven through the band's ``setForm`` under the application's sheet."""

from __future__ import annotations

import pytest

pytest.importorskip("PySide6")

from PySide6.QtWidgets import QLabel, QVBoxLayout, QWidget  # noqa: E402

from review.core.inspector_panels import make_popover_button  # noqa: E402
from ui import theme  # noqa: E402
from widgets import summary_button  # noqa: E402
from widgets.control_band import ControlBand  # noqa: E402
from widgets.list_row import painter_of, text_width  # noqa: E402

COLUMN = 110
VALUE = "X GFP · Y Nanowell ▸ Cells"
OWN_TIP = "What each axis plots"


def _form(qtbot, name: str, value: str = VALUE):
    host = QWidget()
    qtbot.addWidget(host)
    host.setStyleSheet(theme.qss())
    band = ControlBand(host)
    QVBoxLayout(host).addWidget(band)
    button = make_popover_button(name, band, tab="data")[0]
    summary_button.set_summary(button, name, value)
    button.setToolTip(OWN_TIP)
    band.add_scope("", button)
    band.setForm(True, label_width=COLUMN, row_height=28, gap=8)
    row, _item = band.form().rows("Data")[0]
    cap = row.findChild(QLabel, "ControlSheetLabel")
    if len(name) < 8:
        assert cap.maximumWidth() == text_width(cap.font(), name), "not fitted before the row is shown"
    host.show()
    return host, band, button, row, cap


def _width(qtbot, host, row, wide: int) -> None:
    """Make the row *wide* px: the host is what the test can size."""
    host.resize(wide + host.width() - row.width(), 300)
    qtbot.waitUntil(lambda: row.width() == wide)


def _needed(button, name_width: int) -> int:
    """The narrowest row that draws the whole value beside a name *name_width* wide."""
    chevron = button.fontMetrics().horizontalAdvance(summary_button.CHEVRON)
    return name_width + 8 + text_width(button.font(), VALUE) + theme.Spacing.sm + chevron + theme.Spacing.xs


def test_a_short_name_leaves_its_room_to_the_value(qtbot):
    """Wrong implementation: the name held to the label column, which cuts the value in a row this wide."""
    host, _band, button, row, cap = _form(qtbot, "Axes")
    name = text_width(cap.font(), "Axes")
    assert name < COLUMN - 40, "the fixture's name is not short"
    _width(qtbot, host, row, _needed(button, name) + 2)
    assert cap.width() == name
    assert cap.height() < 2 * cap.fontMetrics().height(), "the name wrapped"
    assert not painter_of(button).value_cut(button)
    _width(qtbot, host, row, _needed(button, name) - 2)     # and the › and its gap are not the value's room
    assert painter_of(button).value_cut(button)
    _width(qtbot, host, row, _needed(button, name) + 2)
    assert button.width() >= _needed(button, name) - name - 8
    assert button.toolTip() == OWN_TIP and not button.property("elidesText")


def test_the_name_follows_a_change_of_type(qtbot):
    host, _band, _button, _row, cap = _form(qtbot, "Axes")
    before = cap.width()
    host.setStyleSheet(theme.qss() + "QWidget#ControlBandForm QLabel#ControlSheetLabel { font-size: 24px; }")
    qtbot.waitUntil(lambda: cap.font().pixelSize() == 24)
    assert cap.width() == text_width(cap.font(), "Axes") > before


@pytest.mark.parametrize("name", ["Color & split", "Fold change", "ON threshold", "Observations"])
def test_a_name_that_fits_stays_on_one_line(qtbot, name):
    """Wrong implementation: a wrapping label held to exactly its text's width, which Qt breaks in two."""
    _host, _band, _button, row, cap = _form(qtbot, name)
    qtbot.waitUntil(cap.isVisible)
    assert not cap.wordWrap()
    assert cap.sizeHint().height() < 2 * cap.fontMetrics().height() and cap.sizeHint().width() <= cap.width()


def test_a_name_that_outgrows_the_column_wraps_in_it(qtbot):
    host, _band, _button, _row, cap = _form(qtbot, "Observations")
    assert not cap.wordWrap()
    host.setStyleSheet(theme.qss() + "QWidget#ControlBandForm QLabel#ControlSheetLabel { font-size: 24px; }")
    qtbot.waitUntil(lambda: cap.font().pixelSize() == 24)
    assert text_width(cap.font(), "Observations") > COLUMN, "the fixture's type is not large enough"
    assert cap.width() == COLUMN and cap.wordWrap()


def test_a_long_name_still_stops_at_the_label_column(qtbot):
    _host, _band, _button, _row, cap = _form(qtbot, "A name far longer than the label column")
    assert cap.width() == COLUMN and cap.wordWrap()


def test_a_value_the_row_cannot_hold_is_whole_in_the_tooltip_until_it_fits(qtbot):
    host, band, button, row, cap = _form(qtbot, "Axes")
    narrow = _needed(button, text_width(cap.font(), "Axes")) - 30
    _width(qtbot, host, row, narrow)
    assert painter_of(button).value_cut(button)
    qtbot.waitUntil(lambda: button.property("elidesText") is True)
    assert button.toolTip() == f"{button.text()}\n\n{OWN_TIP}"
    button.setToolTip("Another tip")                          # the page rewrites its own
    assert button.toolTip() == f"{button.text()}\n\nAnother tip"
    summary_button.set_summary(button, "Axes", "X GFP")       # and its value, to one that fits
    qtbot.waitUntil(lambda: button.toolTip() == "Another tip")
    assert not button.property("elidesText")
    summary_button.set_summary(button, "Axes", VALUE)
    qtbot.waitUntil(lambda: button.property("elidesText") is True)
    band.setForm(False)
    assert button.toolTip() == "Another tip" and button.property("elidesText") is None
    qtbot.wait(1)                                             # the row's watch goes with the form
    assert not [c for c in button.children() if type(c).__name__ == "_CutValue"]


def test_an_ampersand_in_a_cut_value_reads_once_in_the_tooltip(qtbot):
    host, _band, button, row, cap = _form(qtbot, "Axes", "Drug A & B with a very long name")
    _width(qtbot, host, row, _needed(button, text_width(cap.font(), "Axes")) - 30)
    qtbot.waitUntil(lambda: button.property("elidesText") is True)
    assert button.toolTip() == f"Drug A & B with a very long name ›\n\n{OWN_TIP}"


def test_the_row_asks_for_no_width_however_long_its_value(qtbot):
    """The inspector's column is 280 px: a long value must not widen the form."""
    host, band, _button, row, _cap = _form(qtbot, "Axes", VALUE * 4)
    assert band.form().host.minimumSizeHint().width() <= 280
