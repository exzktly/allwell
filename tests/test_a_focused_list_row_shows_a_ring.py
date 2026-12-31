"""A list row with keyboard focus shows a ring.

A list row is painted by hand (``widgets.list_row``), so the style sheet's ``QPushButton:focus`` edge never showed on
it: a focused row looked like every other.
"""

from __future__ import annotations

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtGui import QColor, QImage  # noqa: E402
from PySide6.QtWidgets import QApplication, QLabel, QPushButton, QVBoxLayout, QWidget  # noqa: E402

from ui import theme  # noqa: E402
from widgets.control_band import ControlBand  # noqa: E402
from widgets.control_band_form import PANEL_PROPERTY, PANEL_ROW  # noqa: E402
from widgets.list_row import make_list_row, make_two_line_row  # noqa: E402
from widgets.summary_button import set_summary  # noqa: E402


def _settle():
    for _ in range(4):
        QApplication.processEvents()


def _shown(qtbot, *widgets):
    host = QWidget()
    qtbot.addWidget(host)
    column = QVBoxLayout(host)
    for widget in widgets:
        column.addWidget(widget)
    host.resize(240, 160)
    host.show()
    host.activateWindow()
    qtbot.waitExposed(host)
    return host


def _focus(qtbot, widget):
    widget.setFocus(Qt.TabFocusReason)
    qtbot.waitUntil(widget.hasFocus)
    _settle()


def _picture(widget, scale) -> QImage:
    image = QImage(widget.size() * scale, QImage.Format_ARGB32)
    image.setDevicePixelRatio(scale)
    widget.render(image)
    return image


def _depths(image) -> list[int]:
    """How many pixels deep the accent runs in from the middle of each edge: left, right, top, bottom."""
    accent, w, h = QColor(theme.Colors.accent), image.width(), image.height()

    def deep(points):
        count = 0
        for x, y in points:
            if image.pixelColor(x, y) != accent:
                break
            count += 1
        return count

    return [deep((i, h // 2) for i in range(8)), deep((w - 1 - i, h // 2) for i in range(8)),
            deep((w // 3, i) for i in range(8)), deep((w // 3, h - 1 - i) for i in range(8))]


def _text_from(image) -> int:
    """The leftmost column, right of the ring's own, holding anything but the row's background."""
    ring = int(theme.Metrics.hairline * image.devicePixelRatio())
    ground = image.pixelColor(image.width() // 2, 2)
    return next(x for x in range(ring, image.width())
                if any(image.pixelColor(x, y) != ground for y in range(3, image.height() - 3)))


ROWS = [lambda b: make_list_row(b, hairline=False),
        lambda b: make_two_line_row(b, "What it shows", hairline=False)]


@pytest.mark.parametrize("make", ROWS, ids=["list-row", "two-line-row"])
@pytest.mark.parametrize("scale", [1, 2])
def test_a_focused_list_row_has_an_even_hairline_ring_and_its_text_stands_clear(qtbot, make, scale):
    other, row = QPushButton("elsewhere"), QPushButton("Fit ›")
    make(row)
    host = _shown(qtbot, other, row)  # noqa: F841  (held: dropped, the host takes its buttons with it)
    _focus(qtbot, other)
    plain, at = _picture(row, scale), row.geometry()
    _focus(qtbot, row)
    ringed = _picture(row, scale)
    assert row.geometry() == at
    assert _depths(ringed) == [theme.Metrics.hairline * scale] * 4
    assert _depths(plain) == [0] * 4
    gap = theme.Spacing.xs * scale
    assert _text_from(plain) < gap <= _text_from(ringed)
    _focus(qtbot, other)
    assert _picture(row, scale) == plain


def test_a_two_line_row_s_second_line_stands_clear_of_the_ring(qtbot):
    other, row = QPushButton("elsewhere"), QPushButton("Viridis")
    make_two_line_row(row, "What it shows", hairline=False)
    host = _shown(qtbot, other, row)  # noqa: F841  (held: dropped, the host takes its buttons with it)
    (label,) = row.findChildren(QLabel)
    _focus(qtbot, row)
    assert label.x() == theme.Spacing.xs and label.geometry().right() < row.width() - 1
    _focus(qtbot, other)
    assert label.x() == 0


def test_a_row_of_the_band_s_form_is_ringed_whole_with_its_caption(qtbot):
    """The caption is in the form's column, so a ring round the button alone boxed the value like a text field."""
    band = ControlBand()
    face = QPushButton("Fold change: vs DMSO ›")
    set_summary(face, "Fold change", "vs DMSO")
    face.setProperty(PANEL_PROPERTY, PANEL_ROW)
    band.add_action(face)
    other = QPushButton("elsewhere")
    host = _shown(qtbot, other, band)
    band.setForm(True, label_width=100, row_height=30, gap=4)
    _settle()
    ((row, _item),) = band.form().rows("Data")
    (caption,) = [w for w in row.findChildren(QLabel) if w.parentWidget() is row]
    _focus(qtbot, other)
    plain, at = _picture(row, 1), (caption.x(), row.geometry())
    assert _depths(plain)[:2] == [0, 0]
    _focus(qtbot, face)
    ringed = _picture(row, 1)
    assert _depths(ringed) == [theme.Metrics.hairline] * 4
    assert caption.x() == theme.Spacing.xs and row.geometry() == at[1]
    assert _depths(_picture(face, 1))[0] == 0, "the value is not boxed by itself"
    assert row.childAt(face.mapTo(row, face.rect().center())) is face, "the ring takes no press from the row's button"
    face.setDown(True)                                       # the pressed row's fill does not cover the ring
    assert _depths(_picture(row, 1)) == [theme.Metrics.hairline] * 4
    face.setDown(False)
    host.resize(300, 160)
    _settle()
    assert _depths(_picture(row, 1)) == [theme.Metrics.hairline] * 4, "the ring follows the row's width"
    _focus(qtbot, other)
    assert caption.x() == at[0] == 0
    _focus(qtbot, face)
    band.setForm(False)
    assert face.property("ringOnRow") is None
    margins = row.layout().contentsMargins()                 # the discarded row, before it is deleted
    _focus(qtbot, other)
    _focus(qtbot, face)
    assert row.layout().contentsMargins() == margins, "the button still drives the row it left"
    _focus(qtbot, other)
    _settle()
    make_list_row(face)                                      # a list row again, as on an inspector page
    face.setParent(host)
    face.setGeometry(0, 0, 200, 30)
    face.show()
    _focus(qtbot, face)
    assert _depths(_picture(face, 1))[0] == theme.Metrics.hairline, "with no row round it, it rings itself"
