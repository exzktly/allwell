"""The Convert CZI and Convert ND2 forms are specs on a typed state (``datasets/core/packed_form.py``).

Driven through the pages the two controllers build, and read at the boundary the run reads: ``raw_fields()`` and
``params()``, which read the state.
"""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtWidgets import QApplication

from datasets.core.packed_form import RUNNING
from ui.controls.binding import bound_of


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture(params=["czi", "nd2"])
def page(request, qapp):
    if request.param == "czi":
        from datasets.czi_import.controller import CziImportController as Controller
        from datasets.czi_import.czi_import_compute import ConversionParams
    else:
        from datasets.nd2_import.controller import Nd2ImportController as Controller
        from datasets.nd2_import.nd2_import_compute import ConversionParams
    ctrl = Controller(on_open_in_analyze=lambda *_a: None, on_add_to_queue=lambda *_a: None)
    ctrl.page._params_type = ConversionParams          # each tool's own parameters, which set_params restores
    yield ctrl.page
    ctrl.shutdown()


def test_every_form_control_is_rendered_from_its_spec(page):
    widgets = {
        "packed_source": page._src_field, "packed_destination": page._dest_field,
        "packed_well_source": page._well_source_cb, "packed_rows": page._rows_edit, "packed_cols": page._cols_edit,
        "packed_origin": page._origin_edit, "packed_direction": page._direction_cb,
        "packed_serpentine": page._serpentine_cb, "packed_experiment": page._experiment_edit,
        "packed_fovs": page._fovs_edit, "packed_stride": page._stride_edit, "packed_workers": page._workers_edit,
        "packed_open": page._open_btn,
    }
    assert {name: bound_of(w).spec.id for name, w in widgets.items()} == {n: n for n in widgets}


def test_what_is_typed_is_what_the_run_reads(page):
    page._well_source_cb.setCurrentIndex(page._well_source_cb.findData("grid"))
    page._rows_edit.setText("2")
    page._cols_edit.setText("3")
    page._origin_edit.setText("B02")
    page._fovs_edit.setText("4")
    page._stride_edit.setText("3")
    page._workers_edit.setText("5")
    page._experiment_edit.setText("exp1")
    page._serpentine_cb.setChecked(False)
    page._direction_cb.setCurrentIndex(page._direction_cb.findData("col"))
    raw = page.raw_fields()
    assert raw.well_source == "grid" and (raw.rows, raw.cols, raw.origin) == ("2", "3", "B02")
    assert (raw.fovs, raw.timepoint_stride, raw.workers, raw.experiment) == ("4", "3", "5", "exp1")
    assert raw.serpentine is False and raw.direction == "col"        # the defaults are True and "row"


def test_a_queued_job_shown_on_the_page_reaches_the_boxes_and_the_state(page):
    page.set_params(page._params_type(well_source="grid", grid_rows=3, grid_cols=8, origin="C03", direction="col",
                                     serpentine=False, fovs_per_well=2, workers=4, timepoint_stride=5,
                                     experiment="e"))
    assert (page._rows_edit.text(), page._cols_edit.text(), page._origin_edit.text()) == ("3", "8", "C03")
    got = page.params()
    assert (got.well_source, got.grid_rows, got.grid_cols, got.origin, got.direction, got.serpentine,
            got.fovs_per_well, got.workers, got.timepoint_stride, got.experiment) == (
        "grid", 3, 8, "C03", "col", False, 2, 4, 5, "e")


def test_a_running_conversion_locks_every_box_and_says_why(page):
    page.set_running(True)
    for w in (page._well_source_cb, page._rows_edit, page._origin_edit, page._direction_cb, page._serpentine_cb,
              page._experiment_edit, page._fovs_edit, page._stride_edit, page._workers_edit):
        assert not w.isEnabled() and RUNNING in w.toolTip(), w.property("specId")
    page.set_running(False)
    assert page._rows_edit.isEnabled() and page._well_source_cb.isEnabled()


def test_the_open_button_opens_the_destination_of_the_conversion_that_finished(page, tmp_path):
    seen = []
    page.openInAnalyzeRequested.connect(seen.append)
    assert page._open_btn.isHidden()
    page.show_open_in_analyze(str(tmp_path))
    assert not page._open_btn.isHidden()
    page._open_btn.click()
    assert seen == [str(tmp_path)]
