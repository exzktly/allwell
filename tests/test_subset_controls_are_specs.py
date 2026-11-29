"""The Subset page's folder, schema, Edit in place and Open controls are specs on a typed state
(``datasets/subset/controls.py``). Driven through the page ``SubsetController`` builds, on the same in-only and
analysed sources the page's own tests use.
"""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtWidgets import QApplication

from datasets.subset.controls import FINISHING, RUNNING, SPECS
from tests.test_subset_raw import _raw
from tests.test_subset_raw_page import _page_for
from ui.controls.binding import bound_of


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


def test_every_control_is_rendered_from_its_spec(qapp, tmp_path):
    ctrl, page = _page_for(_raw(tmp_path / "src"))
    widgets = (page._src_field, page._schema_edit, page._sep_edit, page._in_place_cb, page._dest_field, page._open_btn)
    assert [bound_of(w).spec for w in widgets] == list(SPECS)
    ctrl.shutdown()


def test_the_folders_reach_the_state_the_controller_reads(qapp, tmp_path):
    ctrl, page = _page_for(_raw(tmp_path / "src"))
    page.set_destination_path(str(tmp_path / "dest"))
    assert page.source_path() == str(tmp_path / "src") and page.destination_path() == str(tmp_path / "dest")
    page._dest_field.set_path(str(tmp_path / "other"))              # a path set on the field, as Browse does
    assert page.destination_path() == str(tmp_path / "other")
    ctrl.shutdown()


def test_a_typed_schema_and_separator_reach_the_run_only_through_the_state(qapp, tmp_path):
    ctrl, page = _page_for(_raw(tmp_path / "src"))
    page._schema_edit.setText("well:timepoint:channel:fov")
    page._schema_edit.editingFinished.emit()
    assert page.typed_schema() == "well:timepoint:channel:fov"
    page._sep_edit.setText("-")
    page._sep_edit.editingFinished.emit()
    assert page.typed_separator() == "-"                              # not the default the box started with
    ctrl.shutdown()


def test_ticking_edit_in_place_hides_the_destination_and_unticking_brings_it_back(qapp, tmp_path):
    ctrl, page = _page_for(_raw(tmp_path / "src"))
    assert not page._dest_field.isHidden()
    page._in_place_cb.click()
    assert page.in_place() and page._dest_field.isHidden()
    page._in_place_cb.click()
    assert not page.in_place() and not page._dest_field.isHidden()
    ctrl.shutdown()


def test_a_running_subset_locks_the_schema_and_says_why(qapp, tmp_path):
    ctrl, page = _page_for(_raw(tmp_path / "src"))
    page.set_running(True)
    assert not page._schema_edit.isEnabled() and not page._in_place_cb.isEnabled()
    assert RUNNING in page._in_place_cb.toolTip()
    page.set_running(False)
    assert page._schema_edit.isEnabled() and page._in_place_cb.isEnabled()
    ctrl.shutdown()


def test_an_interrupted_edit_locks_edit_in_place_with_its_reason(qapp, tmp_path):
    ctrl, page = _page_for(_raw(tmp_path / "src"))
    page._state.interrupted = {}               # a marker that cannot be read: still an interrupted edit
    page._apply_interrupted_state()
    assert page._state.in_place and not page._in_place_cb.isEnabled()
    assert FINISHING in page._in_place_cb.toolTip()
    ctrl.shutdown()


def test_the_open_button_follows_the_last_run_and_is_never_offered_for_an_unanalysed_plate(qapp, tmp_path):
    from tests.fixtures.dataset_builder import build_dataset

    analysed = tmp_path / "analysed"
    build_dataset(analysed, wells=["A01"], timepoints=["0h"])
    ctrl, page = _page_for(analysed)
    seen = []
    page.openInReviewRequested.connect(seen.append)
    assert page._open_btn.isHidden()
    page.show_open_in_review(str(tmp_path / "dest"))
    assert not page._open_btn.isHidden()
    page._open_btn.click()
    assert seen == [str(tmp_path / "dest")]
    page.set_running(True)
    assert page._open_btn.isHidden()
    ctrl.shutdown()

    ctrl, raw_page = _page_for(_raw(tmp_path / "raw"))
    raw_page.show_open_in_review(str(tmp_path / "dest"))
    assert raw_page._open_btn.isHidden()
    ctrl.shutdown()
