"""The Convert OME-TIFF form is specs on a typed state (``datasets/ome_import/controls.py``).

Driven through the page ``OmeImportController`` builds, and read at the boundary the run reads: ``page.params()`` and
``page.raw_fields()``, which read the state.
"""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtWidgets import QApplication

from datasets.ome_import.controller import OmeImportController
from datasets.ome_import.controls import PATH_CLICKED, RUNNING
from ui.controls.binding import bound_of


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def page(qapp):
    ctrl = OmeImportController(on_open_in_analyze=lambda *_a: None)
    yield ctrl.page
    ctrl.shutdown()


def test_every_form_control_is_rendered_from_its_spec(page):
    widgets = {
        "ome_source": page._src_field, "ome_destination": page._dest_field, "ome_rows": page._rows_edit,
        "ome_cols": page._cols_edit, "ome_origin": page._origin_edit, "ome_direction": page._direction_cb,
        "ome_snake": page._snake_cb, "ome_fovs": page._fovs_edit, "ome_stride": page._stride_edit,
        "ome_frame_order": page._frame_order_cb, "ome_flip_x": page._flip_x_cb, "ome_flip_y": page._flip_y_cb,
        "ome_workers": page._workers_edit, "ome_open": page._open_btn,
    }
    assert {name: bound_of(w).spec.id for name, w in widgets.items()} == {n: n for n in widgets}


def test_what_is_typed_is_what_the_run_reads(page):
    page._rows_edit.setText("2")
    page._cols_edit.setText("3")
    page._fovs_edit.setText("4")
    page._workers_edit.setText("5")
    page._stride_edit.setText("3")
    page._origin_edit.setText("B02")
    page._snake_cb.setChecked(False)
    page._direction_cb.setCurrentIndex(page._direction_cb.findData("col"))
    raw = page.raw_fields()
    assert (raw.rows, raw.cols, raw.fovs, raw.workers, raw.timepoint_stride, raw.origin) == (
        "2", "3", "4", "5", "3", "B02")
    assert raw.serpentine is False and raw.direction == "col"        # the defaults are True and "row"


def test_a_queued_job_shown_on_the_page_reaches_the_boxes_and_the_state(page):
    from datasets.ome_import.ome_import_compute import ConversionParams

    page.set_params(ConversionParams(grid_rows=3, grid_cols=8, origin="C03", direction="col", fovs_per_well=2,
                                     workers=4, timepoint_stride=5, frame_order="pos_in_time"))
    assert (page._rows_edit.text(), page._cols_edit.text(), page._origin_edit.text()) == ("3", "8", "C03")
    assert page._direction_cb.currentData() == "col" and page._frame_order_cb.currentData() == "pos_in_time"
    got = page.params()
    assert (got.grid_rows, got.grid_cols, got.origin, got.direction, got.fovs_per_well, got.workers,
            got.timepoint_stride, got.frame_order) == (3, 8, "C03", "col", 2, 4, 5, "pos_in_time")


def test_the_mirror_boxes_are_the_state_the_layout_is_read_in(page):
    page._flip_x_cb.setChecked(True)
    assert page._flip_x is True and page._flip_y is False


def test_a_running_conversion_locks_every_box_and_says_why(page):
    page.set_running(True)
    for w in (page._rows_edit, page._origin_edit, page._direction_cb, page._snake_cb, page._fovs_edit,
              page._stride_edit, page._workers_edit, page._flip_x_cb):
        assert not w.isEnabled() and RUNNING in w.toolTip(), w.property("specId")
    page.set_running(False)
    assert page._rows_edit.isEnabled() and page._workers_edit.isEnabled()


def test_a_clicked_path_greys_the_grid_but_not_the_snake_or_fovs(page):
    page._state.path_clicked = True
    page._binder.refresh()
    for w in (page._rows_edit, page._cols_edit, page._origin_edit, page._direction_cb):
        assert not w.isEnabled() and PATH_CLICKED in w.toolTip()
    assert page._fovs_edit.isEnabled() and page._snake_cb.isEnabled()


def test_the_open_button_opens_the_destination_of_the_conversion_that_finished(page, tmp_path):
    seen = []
    page.openInAnalyzeRequested.connect(seen.append)
    assert page._open_btn.isHidden()
    page.show_open_in_analyze(str(tmp_path))
    assert not page._open_btn.isHidden()
    page._open_btn.click()
    assert seen == [str(tmp_path)]
