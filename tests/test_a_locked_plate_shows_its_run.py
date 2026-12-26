"""A picker plate that becomes its run's progress display is locked, not veiled, and is on screen.

Reported: "Subset on mobile does not show filling pie as it performs copying". Three things hid it. An archive copied
whole reported nothing until it was done (``tests/test_datasets_containers.py`` holds that one); the plate was disabled
for the run, which lays a 62 % veil over the dials; and on a phone held sideways, pressing Run left one pixel row of
the plate in view.
"""

from __future__ import annotations

import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QScrollArea

from tests._datasets_worker import run_worker_to_completion
from tests.fixtures.dataset_builder import build_dataset
from widgets import form_registry
from widgets.well_plate_selector import WellPlateSelector, _parse_well_id


@pytest.fixture
def plate(qtbot):
    w = WellPlateSelector()
    qtbot.addWidget(w)
    w.setColoredWellsLit(True)
    w.setWellColor("A01", "#B98CF7")
    w.setWellFraction("A01", 0.4)
    w.resize(420, 340)
    w.show()
    qtbot.waitExposed(w)
    return w


def _pixels(plate):
    return plate._grid.grab().toImage()


def test_a_locked_plate_is_drawn_as_an_enabled_one(plate):
    live = _pixels(plate)
    plate.setLocked(True)
    assert _pixels(plate) == live
    plate.setLocked(False)
    plate.setEnabled(False)
    assert _pixels(plate) != live, "a plate disabled for any other reason still wears the veil"


def test_a_locked_plate_takes_no_press_and_gives_its_drag_to_the_page(plate):
    plate.setSelectedWellIds(["B02"])
    plate.setLocked(True)
    for button in (plate._btn_all, plate._btn_invert, plate._btn_clear):
        QTest.mouseClick(button, Qt.LeftButton)
    QTest.mouseClick(plate._grid, Qt.LeftButton, Qt.NoModifier, plate._grid.rect().center())
    assert plate.selectedWellIds() == ["B02"]
    assert [form_registry.owns_drag(w) for w in (plate, plate._grid)] == [False, False]
    plate.setLocked(False)
    assert [form_registry.owns_drag(w) for w in (plate, plate._grid)] == [True, True]
    QTest.mouseClick(plate._btn_clear, Qt.LeftButton)
    assert plate.selectedWellIds() == []


def test_a_read_out_plate_does_not_take_its_drag_back_when_unlocked(plate):
    plate.setReportOnly(True)
    plate.setLocked(True)
    plate.setLocked(False)
    assert form_registry.owns_drag(plate) is False


def _ready(qtbot, tmp_path, height):
    from datasets.subset.controller import SubsetController

    build_dataset(tmp_path / "src", wells=["A01"], timepoints=["0h"])
    ctrl = SubsetController(on_open_in_review=lambda _p: None)
    page = ctrl.page
    qtbot.addWidget(page)
    page._src_field.set_path(str(tmp_path / "src"))
    page._on_source_changed()
    page._dest_field.set_path(str(tmp_path / "dest"))
    page._refresh_run_enabled()
    page.resize(700, height)
    page.show()
    qtbot.waitExposed(page)
    qtbot.wait(50)
    return ctrl, page, page.findChild(QScrollArea)


def _top(page, area):
    return page._plate.mapTo(area.viewport(), QPoint(0, 0)).y()


def test_pressing_run_brings_the_plate_into_view(qtbot, tmp_path, monkeypatch):
    ctrl, page, area = _ready(qtbot, tmp_path, 330)
    # Measured at the start of the run: the worker is held, since what a finished run writes moves the page again.
    monkeypatch.setattr(ctrl, "_start_worker", lambda _worker: None)
    area.ensureWidgetVisible(page._run_btn)
    assert _top(page, area) < 0, "the plate and Run fit together, so this measures nothing"
    page._run_btn.click()
    qtbot.wait(50)
    assert _top(page, area) == 0


def test_a_plate_already_in_view_does_not_move(qtbot, tmp_path, monkeypatch):
    ctrl, page, area = _ready(qtbot, tmp_path, 620)
    monkeypatch.setattr(ctrl, "_start_worker", lambda _worker: None)
    before, top = area.verticalScrollBar().value(), _top(page, area)
    if top + page._plate.height() > area.viewport().height():
        area.verticalScrollBar().setValue(before + 100)
        before, top = area.verticalScrollBar().value(), _top(page, area)
    assert 0 < top and top + page._plate.height() <= area.viewport().height()
    page._run_btn.click()
    qtbot.wait(50)
    assert area.verticalScrollBar().value() == before


def test_the_plate_is_locked_for_the_run_and_given_back_after_it(qtbot, tmp_path):
    ctrl, page, _area = _ready(qtbot, tmp_path, 620)
    page._run_btn.click()
    assert page._plate._grid._locked and not page._plate.isEnabled()
    run_worker_to_completion(ctrl)
    assert page._plate.isEnabled() and not page._plate._grid._locked
    ctrl.shutdown()


def test_a_well_is_an_empty_dial_from_the_moment_it_starts(qtbot, tmp_path):
    ctrl, page, _area = _ready(qtbot, tmp_path, 620)
    ctrl._on_wells_planned(["A01"])
    key = _parse_well_id("A01")
    assert key not in page._plate._grid._fractions
    ctrl._on_well_stage("A01", "copying")
    assert page._plate._grid._fractions[key] == 0.0
    QApplication.processEvents()
    ctrl.shutdown()


def test_the_ome_tiff_page_locks_its_acquisition_plate_the_same_way(qtbot):
    from datasets.ome_import.controller import OmeImportController

    ctrl = OmeImportController(on_open_in_analyze=lambda *_a: None)
    qtbot.addWidget(ctrl.page)
    ctrl.page.set_running(True)
    assert ctrl.page._plate._grid._locked and not ctrl.page._plate.isEnabled()
    ctrl.page.set_running(False)
    assert ctrl.page._plate.isEnabled() and not ctrl.page._plate._grid._locked
    ctrl.shutdown()
