"""A picker plate that becomes its run's progress display is locked, not veiled, and is on screen.

Reported: "Subset on mobile does not show filling pie as it performs copying". Three things hid it. An archive copied
whole reported nothing until it was done (``tests/test_datasets_containers.py`` holds that one); the plate was disabled
for the run, which lays a 62 % veil over the dials; and on a phone held sideways, pressing Run left one pixel row of
the plate in view. The last was true of every Datasets tool.
"""

from __future__ import annotations

from importlib import import_module
from types import SimpleNamespace

import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QScrollArea, QVBoxLayout, QWidget

from datasets.core.tool_page import RevealOnRun, reveal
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


def _ready(qtbot, tmp_path):
    from datasets.subset.controller import SubsetController

    build_dataset(tmp_path / "src", wells=["A01"], timepoints=["0h"])
    ctrl = SubsetController(on_open_in_review=lambda _p: None)
    page = ctrl.page
    qtbot.addWidget(page)
    page._src_field.set_path(str(tmp_path / "src"))
    page._on_source_changed()
    page._dest_field.set_path(str(tmp_path / "dest"))
    page._refresh_run_enabled()
    page.resize(700, 620)
    page.show()
    qtbot.waitExposed(page)
    qtbot.wait(50)
    return ctrl, page


class _HeldWorker:
    """A run that has started and done nothing yet: what a finished run writes moves the page again."""

    finished = SimpleNamespace(connect=lambda *_a: None)     # every worker is held until it says this

    def start(self) -> None:
        pass

    def isRunning(self) -> bool:
        return False


def _top(plate, area):
    return plate.mapTo(area.viewport(), QPoint(0, 0)).y()


#: Every Datasets tool whose run draws dials, by its controller.
TOOLS = [("subset", "SubsetController"), ("concatenate", "ConcatenateController"),
         ("merge_plates", "MergePlatesController"), ("import_loose", "ImportLooseController"),
         ("validate", "ValidateController"), ("ome_import", "OmeImportController"),
         ("czi_import", "CziImportController"), ("nd2_import", "Nd2ImportController")]


@pytest.mark.parametrize("package, name", TOOLS)
def test_a_run_brings_its_plate_into_view(qtbot, package, name):
    """Measured in the app on a phone, held either way: 0 px of the plate was on screen after Run on every tool but an
    upright Subset. The plate is above Run on two pages and in a dashboard below it on the others."""
    ctrl = getattr(import_module(f"datasets.{package}.controller"), name)()
    page = ctrl.page
    qtbot.addWidget(page)
    plate, panel = ctrl._run_plate()
    if panel is not None:
        panel.setVisible(True)
    page.resize(700, 330)
    page.show()
    qtbot.waitExposed(page)
    qtbot.wait(50)
    area = page.findChild(QScrollArea)
    room = area.viewport().height()
    bar = area.verticalScrollBar()
    bar.setValue(0 if panel is not None else bar.maximum())
    top = _top(plate, area)
    assert top < 0 or top + plate.height() > room, "the plate is in view already, so this measures nothing"
    ctrl._start_worker(_HeldWorker())
    qtbot.wait(50)
    top = _top(plate, area)
    assert top >= 0 and (top + plate.height() <= room or top == 0)
    ctrl.shutdown()


def test_every_tool_with_a_run_is_covered_here():
    from datasets.core.tool_controller import DatasetToolController

    for package in ("watch_folder", "demo_data", *(p for p, _n in TOOLS)):
        import_module(f"datasets.{package}.controller")
    found, todo = set(), [DatasetToolController]
    while todo:
        cls = todo.pop()
        todo += cls.__subclasses__()
        if not cls.__subclasses__() and cls.__module__.startswith("datasets."):
            found.add(cls.__name__)
    # Watch Folder waits for a folder to go quiet and draws no well; Sample Data shows its downloads on its cards.
    assert found == {name for _package, name in TOOLS} | {"WatchFolderController", "DemoDataController"}


def _scrolling_page(qtbot, *heights):
    area = QScrollArea()
    qtbot.addWidget(area)
    area.setWidgetResizable(True)
    content = QWidget()
    lay = QVBoxLayout(content)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(0)
    parts = []
    for h in heights:
        w = QWidget()
        w.setFixedHeight(h)
        lay.addWidget(w)
        parts.append(w)
    area.setWidget(content)
    area.setFrameShape(QScrollArea.NoFrame)
    area.resize(300, 300)
    area.show()
    qtbot.waitExposed(area)
    return area, parts


def test_a_widget_already_in_view_does_not_move(qtbot):
    area, (_above, widget, _below) = _scrolling_page(qtbot, 100, 150, 900)
    area.verticalScrollBar().setValue(40)
    reveal(widget)
    assert area.verticalScrollBar().value() == 40


def test_a_plate_nobody_is_shown_does_not_move_the_page(qtbot):
    """A queued job runs on a page that is not on show, or with its dashboard hidden."""
    area, (_above, widget, _below) = _scrolling_page(qtbot, 500, 150, 900)
    widget.hide()
    reveal(widget)
    assert area.verticalScrollBar().value() == 0


def test_the_panel_is_shown_from_its_top_while_the_plate_still_fits(qtbot):
    area, (_above, panel, _below) = _scrolling_page(qtbot, 500, 400, 900)
    inner = QWidget(panel)
    inner.setGeometry(0, 100, 200, 150)
    inner.show()
    reveal(inner, panel)
    assert area.verticalScrollBar().value() == 500
    area.verticalScrollBar().setValue(0)
    inner.setGeometry(0, 200, 200, 150)                  # 350 px down the panel, in a 300 px view
    reveal(inner, panel)
    assert area.verticalScrollBar().value() == 700


def test_a_page_that_grows_after_the_run_starts_is_followed_for_a_moment(qtbot, monkeypatch):
    """Phone layout restacks a dashboard over several turns after it is shown."""
    monkeypatch.setattr(RevealOnRun, "SETTLE_MS", 200)
    area, (above, widget, _below) = _scrolling_page(qtbot, 500, 150, 900)
    RevealOnRun(widget)
    qtbot.wait(30)
    assert _top(widget, area) == 0
    above.setFixedHeight(900)
    qtbot.wait(30)
    assert _top(widget, area) == 0
    qtbot.wait(300)
    above.setFixedHeight(1400)
    qtbot.wait(30)
    assert _top(widget, area) == 500, "the page is the user's again"


def test_the_plate_is_locked_for_the_run_and_given_back_after_it(qtbot, tmp_path):
    ctrl, page = _ready(qtbot, tmp_path)
    page._run_btn.click()
    assert page._plate._grid._locked and not page._plate.isEnabled()
    run_worker_to_completion(ctrl)
    assert page._plate.isEnabled() and not page._plate._grid._locked
    ctrl.shutdown()


def test_a_well_is_an_empty_dial_from_the_moment_it_starts(qtbot, tmp_path):
    ctrl, page = _ready(qtbot, tmp_path)
    ctrl._on_wells_planned(["A01"])
    key = _parse_well_id("A01")
    assert key not in page._plate._grid._fractions
    ctrl._on_well_stage("A01", "copying")
    assert page._plate._grid._fractions[key] == 0.0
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
