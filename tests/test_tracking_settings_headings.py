"""Tracking's settings stand under headings in the inspector's Data tab.

The page is built by its own builder in the minimal shell, the Data tab opened with the band's tab group and each view
chosen on the view bar. The form is read top to bottom as it is laid out: the shown headings and the label of each
shown row. The band's row above the plot has no headings and keeps its order.
"""

from __future__ import annotations

import pytest

pytest.importorskip("PySide6")
pytest.importorskip("tifffile")

from PySide6.QtWidgets import QApplication, QComboBox, QLabel, QWidget  # noqa: E402

from review.core import inspector_service as svc  # noqa: E402
from review.core.band_fixed_actions import group_of  # noqa: E402
from review.features.tracking import controller  # noqa: E402
from review.features.tracking.state import VIEWS  # noqa: E402
from review.features.tracking.viewer_view import BAND_KEY, PHONE_SHOW_KEY  # noqa: E402
from tests._minimal_shell import build_page  # noqa: E402
from tests.fixtures.tracked_dataset import build_tracked_dataset  # noqa: E402
from tests.test_tracking_viewer import _focus  # noqa: E402
from tests.test_zstack_tracking_film import _open_volume, clean_memo  # noqa: E402, F401
from ui import theme  # noqa: E402
from widgets.control_band import ControlBand  # noqa: E402
from widgets.control_band_form import HEADING_PROPERTY  # noqa: E402

#: What the Data tab reads, top to bottom, on each view (the dataset's frame interval is known, so lengths are hours).
FORM = {
    "traces": ["MEASURE", "Channel", "Property", "AXIS", "Time axis", "WHICH TRACKS", "Tracks", "Shortest track (h)"],
    "cells": ["MEASURE", "Channel"],
    "lineage": ["MEASURE", "Channel", "Property", "Color by"],
    "divisions": ["WHICH TRACKS", "Shortest cycle counted (h)"],
    "motility": ["WHICH TRACKS", "Shortest track (h)", "DISPLACEMENT", "Shortest for displacement (h)",
                 "Displacement up to\u00a0(h)"],
    "table": ["WHICH TRACKS", "Start", "Fate", "Search"],
}


def _settle():
    for _ in range(4):
        QApplication.processEvents()


@pytest.fixture
def tracking(qtbot, tmp_path):
    ds = build_tracked_dataset(tmp_path / "ds", wells=("A01",), fovs=("001",), gap_fov=None)
    ctx, window, _frame, _bands = build_page(qtbot, "Tracking", ds.out_dir)
    window.show()
    qtbot.waitExposed(window)
    st = ctx.state.feature_slice("tracking")
    ctx.state.selection.selected_wells = {"A01"}
    controller.tr_on_selection_changed(ctx)                  # collect, so the lengths are known to be in hours
    qtbot.waitUntil(lambda: st.bridge is None and st.data is not None and "A01" in st.data, timeout=10000)
    svc.close(ctx)
    _settle()
    return ctx, ctx.widgets.get(BAND_KEY)


def _view(ctx, view):
    ctx.widgets.get("_tr_view_bar").setCurrentIndex(VIEWS.index(view))
    _settle()


def _open_data(ctx, band):
    group_of(band).segment("data").click()
    _settle()
    assert svc.is_open(ctx) and svc.inspector(ctx).currentTab() == "data"


def _read(band) -> list[str]:
    """The form's Data section as it is laid out, top to bottom."""
    box = band.form().section_box("Data")
    seen = [(h.y(), h.text()) for h in box.findChildren(QLabel, "ControlSheetSectionTitle")
            if h.parentWidget() is box and h.isVisible()]
    for row, _item in band.form().rows("Data"):
        if row.isVisible():
            (label,) = [w for w in row.findChildren(QLabel) if w.parentWidget() is row]
            seen.append((row.y(), label.text()))
    return [text for _y, text in sorted(seen)]


def test_each_view_reads_under_its_headings_and_follows_the_view_bar(tracking):
    ctx, band = tracking
    _view(ctx, "traces")
    _open_data(ctx, band)
    for view in (*VIEWS, "traces"):              # and back: a heading hidden for one view comes back
        _view(ctx, view)
        assert _read(band) == FORM[view], view


def test_every_setting_of_the_band_is_filed_under_its_heading(qtbot, tmp_path, clean_memo):
    """Every item the built band holds, the film's *Show* among them, has a heading: one with none reads under
    whichever heading comes before it. A group's last control looks the same with no heading of its own, so each is
    asked for its own."""
    ctx, _ds = _open_volume(qtbot, tmp_path)
    _focus(qtbot, ctx, "A01", 6, frames=4)                   # the film's Z bar puts its Show item in the band
    band, reg = ctx.widgets.get(BAND_KEY), ctx.widgets
    held = ["_tr_channel_cb", "_tr_metric_cb", "_tr_colour_by_seg", "_tr_tracks_cb", "_tr_min_steps_spin",
            "_tr_min_cycle_steps_spin", "_tr_table_start_cb", "_tr_table_fate_cb", "_tr_table_search", "_tr_x_seg",
            "_tr_msd_min_steps_spin", "_tr_max_lag_steps_spin"]

    def name(item):
        if item is reg.get(PHONE_SHOW_KEY):
            return PHONE_SHOW_KEY
        (key,) = [k for k in held if item.isAncestorOf(reg.get(k))]
        return key

    measure, which = "Measure", "Which tracks"
    assert {name(item): item.property(HEADING_PROPERTY) for item in band.scopeItems()} == {
        "_tr_channel_cb": measure, "_tr_metric_cb": measure, "_tr_colour_by_seg": measure,
        "_tr_tracks_cb": which, "_tr_min_steps_spin": which, "_tr_min_cycle_steps_spin": which,
        "_tr_table_start_cb": which, "_tr_table_fate_cb": which, "_tr_table_search": which,
        "_tr_x_seg": "Axis", "_tr_msd_min_steps_spin": "Displacement", "_tr_max_lag_steps_spin": "Displacement",
        PHONE_SHOW_KEY: "Track film"}


@pytest.mark.parametrize("view", VIEWS)
def test_the_form_fits_the_inspector_at_its_least_width(tracking, view):
    ctx, band = tracking
    ctx.window.setStyleSheet(theme.qss())                    # the widths the app's controls have
    _view(ctx, view)
    _open_data(ctx, band)
    insp = svc.inspector(ctx)
    insp.setFixedWidth(svc.MIN_WIDTH)
    _settle()
    assert insp.width() == svc.MIN_WIDTH
    page = band.form().host
    assert page.mapTo(insp, page.rect().topLeft()).x() + page.width() <= insp.width()
    shown = [w for w in page.findChildren(QWidget) if w.isVisible() and w.parentWidget() is not None
             and w.parentWidget().objectName() in ("ControlSheetSection", "ControlSheetRow")]
    assert len(shown) > len(FORM[view])
    for widget in shown:
        assert widget.mapTo(insp, widget.rect().topLeft()).x() + widget.width() <= insp.width(), widget


def test_the_search_field_gets_its_least_width_back_with_the_row(tracking):
    ctx, band = tracking
    _view(ctx, "table")
    search = ctx.widgets.get("_tr_table_search")
    least = search.minimumWidth()
    assert least > 100                                       # its placeholder's width, on the band's row
    _open_data(ctx, band)
    assert search.minimumWidth() == 0 and search.width() > 0
    svc.close(ctx)
    _settle()
    assert search.minimumWidth() == least


def test_the_form_reopened_on_another_view_reads_that_view(tracking):
    ctx, band = tracking
    _view(ctx, "motility")
    _open_data(ctx, band)
    assert _read(band) == FORM["motility"]
    svc.close(ctx)
    _settle()
    _view(ctx, "table")
    _open_data(ctx, band)
    assert _read(band) == FORM["table"]


def test_the_row_above_the_plot_has_no_headings_and_keeps_its_order(tracking):
    ctx, band = tracking
    reg = ctx.widgets
    order = ["_tr_channel_cb", "_tr_metric_cb", "_tr_x_seg", "_tr_tracks_cb", "_tr_min_steps_spin",
             "_tr_colour_by_seg", "_tr_min_cycle_steps_spin", "_tr_table_start_cb", "_tr_table_fate_cb",
             "_tr_table_search", "_tr_msd_min_steps_spin", "_tr_max_lag_steps_spin"]

    def positions():
        items = band.scopeItems()
        return [next(i for i, item in enumerate(items) if item.isAncestorOf(reg.get(key))) for key in order]

    before = positions()
    assert before == sorted(before) and len(set(before)) == len(order), "one flow item each, in this order"
    _open_data(ctx, band)
    svc.close(ctx)
    _settle()
    assert positions() == before
    assert band.findChildren(QLabel, "ControlSheetSectionTitle") == []


def test_a_phone_s_sheet_has_the_same_headings(tracking):
    from ui.controls.sheet import rebuild_for_sheet

    ctx, band = tracking
    _view(ctx, "motility")
    band.setForm(True, label_width=111, row_height=53, gap=9, rebuild=rebuild_for_sheet)
    _settle()
    assert _read(band) == FORM["motility"]
    _view(ctx, "traces")
    assert _read(band) == FORM["traces"]
    band.setForm(False)


def test_a_phone_sheet_s_own_search_field_keeps_its_placeholder_s_width(tracking):
    """The sheet builds its own field and has the room, so it does not give the width up as a moved one does."""
    from PySide6.QtWidgets import QLineEdit

    from ui.controls.sheet import rebuild_for_sheet
    from ui.metrics import text_width

    ctx, band = tracking
    _view(ctx, "table")
    band.setForm(True, label_width=111, row_height=53, gap=9, rebuild=rebuild_for_sheet)
    _settle()
    (field,) = [f for row, _item in band.form().rows("Data") if row.isVisible() for f in row.findChildren(QLineEdit)]
    assert field is not ctx.widgets.get("_tr_table_search")
    assert field.minimumWidth() == text_width(field, field.placeholderText()) > 100
    band.setForm(False)


def test_the_film_s_show_is_last_when_the_form_stood_as_it_was_built(qtbot, tmp_path, clean_memo):
    """The viewer builds its Z bar when a track is first followed, which can be with the Data tab open."""
    ctx, _ds = _open_volume(qtbot, tmp_path)
    band = ctx.widgets.get(BAND_KEY)
    assert ctx.widgets.get_or_none(PHONE_SHOW_KEY) is None
    band.setForm(True, label_width=111, row_height=30, gap=4)
    _focus(qtbot, ctx, "A01", 6, frames=4)
    show = ctx.widgets.get(PHONE_SHOW_KEY)
    band.setForm(False)
    assert band.scopeItems()[-1] is show and len(band.scopeItems()) > 1
    band.setForm(True, label_width=111, row_height=30, gap=4)
    assert band.form().rows("Data")[-1][1] is show
    band.setForm(False)


def test_the_displacement_up_to_tooltip_explains_lag(tracking):
    ctx, _band = tracking
    assert "The longest time difference (lag) the displacement is drawn to." in ctx.widgets.get(
        "_tr_max_lag_steps_spin").toolTip()


def test_a_heading_stands_over_each_run_of_shown_rows(qtbot):
    """A hidden row does not split a run; a row under no heading, or another one, does; a heading with every row
    hidden is not shown."""
    band = ControlBand()
    qtbot.addWidget(band)
    items = {}
    for name, title in (("a1", "One"), ("other", "Two"), ("a2", "One"), ("plain", ""), ("a3", "One")):
        items[name] = band.add_scope(name, QComboBox())
        if title:
            items[name].setProperty(HEADING_PROPERTY, title)
    items["other"].hide()
    band.show()
    band.setForm(True, label_width=100, row_height=30, gap=4)
    box = band.form().section_box("Data")
    built = len(box.findChildren(QLabel, "ControlSheetSectionTitle"))
    band.form().sync()                                   # a second look adds no second heading over a run
    assert len(box.findChildren(QLabel, "ControlSheetSectionTitle")) == built
    _settle()
    assert _read(band) == ["ONE", "a1", "a2", "plain", "ONE", "a3"]
    items["other"].show()
    _settle()
    assert _read(band) == ["ONE", "a1", "TWO", "other", "ONE", "a2", "plain", "ONE", "a3"]
    for name in ("a1", "a2", "a3", "other"):
        items[name].hide()
    _settle()
    assert _read(band) == ["plain"]
