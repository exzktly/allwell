"""The Merge Plates page's controls are specs on a typed state (``datasets/merge_plates/controls.py``).

Driven through the real page the controller builds, and read at the boundary the queue reads: the job spec
``collect_spec`` returns.
"""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtWidgets import QApplication

from datasets.merge_plates.controller import MergePlatesController
from datasets.merge_plates.controls import NEEDS_REMAP, RUNNING, SPECS
from ui.controls.binding import bound_of


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def ctrl(qapp):
    c = MergePlatesController()
    yield c
    c.shutdown()


def test_every_control_is_rendered_from_its_spec(ctrl):
    p = ctrl.page
    widgets = (p._ds1_field, p._ds2_field, p._dest_field, p._remap_cb, p._remap_origin_edit, p._open_btn)
    assert [bound_of(w).spec for w in widgets] == list(SPECS)


def test_a_queued_job_shown_on_the_page_fills_every_control(ctrl, tmp_path):
    ctrl.show_job({"dataset1": str(tmp_path / "a"), "dataset2": str(tmp_path / "b"),
                   "destination": str(tmp_path / "c"), "remap_enabled": True, "remap_origin": "C03"})
    p = ctrl.page
    assert (p._ds1_field.path(), p._ds2_field.path(), p._dest_field.path()) == tuple(
        str(tmp_path / x) for x in "abc")
    assert p._remap_cb.isChecked() and p._remap_origin_edit.text() == "C03"
    assert ctrl.collect_spec()["remap_origin"] == "C03"


def test_ticking_and_typing_reach_the_queued_spec(ctrl):
    p = ctrl.page
    assert ctrl.collect_spec()["remap_enabled"] is False
    p._remap_cb.click()
    p._remap_origin_edit.setText(" D04 ")
    p._remap_origin_edit.textEdited.emit(" D04 ")
    spec = ctrl.collect_spec()
    assert spec["remap_enabled"] is True and spec["remap_origin"] == "D04"      # E01 is the default: D04 is typed


def test_the_origin_is_greyed_with_its_reason_until_the_box_is_ticked(ctrl):
    p = ctrl.page
    assert not p._remap_origin_edit.isEnabled()
    assert NEEDS_REMAP in p._remap_origin_edit.toolTip()
    p._remap_cb.click()
    assert p._remap_origin_edit.isEnabled()


def test_a_running_merge_locks_the_remap_and_says_why(ctrl):
    p = ctrl.page
    p.set_remap_enabled(True)
    p.set_running(True)
    assert not p._remap_cb.isEnabled() and not p._remap_origin_edit.isEnabled()
    assert RUNNING in p._remap_cb.toolTip()
    p.set_running(False)
    assert p._remap_cb.isEnabled() and p._remap_origin_edit.isEnabled()


def test_the_open_button_opens_the_destination_of_the_run_that_finished(ctrl, tmp_path):
    p = ctrl.page
    seen = []
    p.openInReviewRequested.connect(seen.append)
    assert p._open_btn.isHidden()
    p.show_open_in_review(str(tmp_path))
    assert not p._open_btn.isHidden()
    p._open_btn.click()
    assert seen == [str(tmp_path)]
    p.set_running(True)
    assert p._open_btn.isHidden() and p._state.dest_root == ""
