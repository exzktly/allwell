"""In the Data tab, **Timepoints** is a list row like the other rows that open a page, not a boxed button.

The timepoint picker is a ``MultiSelectButton`` whose inner button the form draws (``widgets.control_band_form``),
and the form draws a list row only for a button marked as opening a page. Each page is built by the registry's own
builder in the minimal shell; the Data tab is opened with the band's tab group, the row is pressed, and a timepoint is
ticked off on the page that opens.
"""

from __future__ import annotations

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtWidgets import QApplication, QLabel  # noqa: E402

from review.core import inspector_service as svc  # noqa: E402
from review.core.band_fixed_actions import group_of  # noqa: E402
from review.core.ui_helpers import PLOTTING_BAND_KEY  # noqa: E402
from review.features.barplot import controls as bar_controls  # noqa: E402
from review.features.barplot.controller import update_bar_tp_menu  # noqa: E402
from tests._minimal_shell import build_page  # noqa: E402
from ui import theme  # noqa: E402
from widgets.list_row import LIST_ROW_PROPERTY, painter_of  # noqa: E402
from widgets.multi_select import MultiSelectButton  # noqa: E402

#: ``(page, the Scatter Plot mode or None)`` for every band that holds a Timepoints picker.
PAGES = [("Bar Plots", None), ("Scatter Plot", "cells"), ("Scatter Plot", "aggregate"), ("Response Curves", None)]


def _settle():
    for _ in range(4):
        QApplication.processEvents()


@pytest.fixture(params=PAGES, ids=["bar", "scatter-cells", "scatter-wells", "response"])
def built(request, qtbot, mini_dataset):
    name, mode = request.param
    ctx, window, _frame, _bands = build_page(qtbot, name, mini_dataset)
    ctx.state.selection.selected_wells = {"A01"}
    if name == "Bar Plots":                     # the page lists the timepoints, as on a visit
        update_bar_tp_menu(ctx)
        bar_controls.binder_for(ctx).refresh()
    else:
        ctx.features.get(name).on_activate(ctx)
    if mode == "aggregate":
        ctx.runtime.scatter.set_mode(mode)
    band = ctx.widgets.get(PLOTTING_BAND_KEY)
    svc.close(ctx)
    _settle()
    (picker,) = [p for p in window.findChildren(MultiSelectButton) if p.title() == "Timepoints" and p.isVisible()]
    assert picker.count() > 1, "one timepoint: ticking it off would not show the value following"
    return ctx, band, picker


def _open_data(ctx, band):
    group_of(band).segment("data").click()
    _settle()
    assert svc.is_open(ctx) and svc.inspector(ctx).currentTab() == "data"


def _row_of(band, face):
    ((row, _item),) = [(r, i) for r, i in band.form().rows("Data")
                       if getattr(i, "faceButton", None) is not None and i.faceButton() is face]
    (label,) = [w for w in row.findChildren(QLabel) if w.parentWidget() is row]
    return row, label


def _as_worded(picker) -> str:
    """The value the row should read: the page's "all 3" or "1 of 3"."""
    on, total = len(picker.checkedData()), picker.count()
    return f"all {total}" if on == total else f"{on} of {total}"


def _value(face) -> str:
    painter = painter_of(face)
    assert painter is not None, "drawn as a boxed button"
    caption, value = painter.parts(face)
    assert caption == "", "the row's label column already names it"
    return value


def test_timepoints_is_a_list_row_that_opens_its_page_and_follows_the_ticks(built, qtbot):
    ctx, band, picker = built
    face, total = picker.faceButton(), picker.count()
    _open_data(ctx, band)
    insp = svc.inspector(ctx)
    row, label = _row_of(band, face)
    assert label.text() == "Timepoints"
    on = len(picker.checkedData())
    assert on >= 1
    assert _value(face) == _as_worded(picker)
    assert face.property(LIST_ROW_PROPERTY) is True

    qtbot.mouseClick(label, Qt.LeftButton)          # the row's label presses it
    _settle()
    assert str(insp.currentKey()).endswith("timepoints"), insp.currentKey()
    page = insp.currentWidget()
    boxes = page.boxes()
    next(b for b in boxes if b.isChecked()).click()
    _settle()
    assert len(picker.checkedData()) == on - 1
    assert _value(face) == (f"{on - 1} of {total}")
    insp.popToRoot()
    _settle()

    qtbot.mouseClick(face, Qt.LeftButton)           # so does its value
    _settle()
    assert str(insp.currentKey()).endswith("timepoints"), insp.currentKey()


def test_the_row_is_whole_at_the_inspector_s_least_width(built):
    ctx, band, picker = built
    face = picker.faceButton()
    _open_data(ctx, band)
    insp = svc.inspector(ctx)
    insp.setFixedWidth(svc.MIN_WIDTH)
    _settle()
    assert insp.width() == svc.MIN_WIDTH
    value = _value(face)
    metrics = face.fontMetrics()
    # What the painter leaves the value: the button less its right margin, the chevron and the gap before it.
    room = face.width() - theme.Spacing.xs - metrics.horizontalAdvance("›") - theme.Spacing.sm
    assert metrics.horizontalAdvance(value) <= room, (value, room)
    top_left = face.mapTo(insp, face.rect().topLeft())
    assert top_left.x() + face.width() <= insp.width()


def test_closing_the_inspector_gives_the_band_its_button_back(built):
    ctx, band, picker = built
    face = picker.faceButton()

    def look():
        return (face.text(), face.sizePolicy().horizontalPolicy(), face.sizePolicy().verticalPolicy(),
                face.property(LIST_ROW_PROPERTY), painter_of(face), face.size(), face.grab().toImage())

    before = look()
    assert before[3] is None and before[4] is None
    _open_data(ctx, band)
    assert painter_of(face) is not None
    svc.close(ctx)
    _settle()
    after = look()
    assert after[:6] == before[:6]
    assert after[6] == before[6], "the band's button is drawn differently after the inspector"
    assert picker.parentWidget().caption().isVisible()


def test_a_phone_s_sheet_draws_it_as_a_list_row(built):
    """The sheet lays the band out with its own copies of the spec controls (``ui.controls.sheet``); the picker is
    the page's own widget and is moved, so it takes the same look."""
    from ui.controls.sheet import rebuild_for_sheet

    _ctx, band, picker = built
    face = picker.faceButton()
    band.setForm(True, label_width=111, row_height=53, gap=9, rebuild=rebuild_for_sheet)
    _settle()
    _row, label = _row_of(band, face)
    assert label.text() == "Timepoints"
    assert _value(face) == _as_worded(picker)
    band.setForm(False)
    _settle()
    assert painter_of(face) is None and face.property(LIST_ROW_PROPERTY) is None
