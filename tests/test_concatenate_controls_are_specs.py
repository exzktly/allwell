"""The Concatenate page's folders, gap, undo and Open controls are specs on a typed state
(``datasets/concatenate/controls.py``). Driven through the page ``ConcatenateController`` builds, and read at the
boundary the run reads: the page's own accessors, which read the state.
"""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtWidgets import QApplication

from datasets.concatenate.controller import ConcatenateController
from datasets.concatenate.controls import NO_DESTINATION, RUNNING, SPECS, UNDO_RUNNING
from ui.controls.binding import bound_of


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def ctrl(qapp):
    c = ConcatenateController()
    yield c
    c.shutdown()


def test_every_control_is_rendered_from_its_spec(ctrl):
    p = ctrl.page
    widgets = (p._ds1_field, p._ds2_field, p._dest_field, p._gap_edit, p._undo_btn, p._open_btn)
    assert [bound_of(w).spec for w in widgets] == list(SPECS)


def test_the_folders_reach_the_state_however_they_were_set(ctrl, tmp_path):
    p = ctrl.page
    p.set_dataset1_path(str(tmp_path / "a"))
    p._ds2_field.set_path(str(tmp_path / "b"))                       # on the field, as Browse does
    p.set_destination_path(str(tmp_path / "c"))
    assert (p.dataset1_path(), p.dataset2_path(), p.destination_path()) == tuple(str(tmp_path / x) for x in "abc")
    assert p._ds1_field.path() == str(tmp_path / "a")


def test_a_typed_gap_is_the_gap_the_run_reads_and_the_default_is_no_entry(ctrl):
    p = ctrl.page
    p._gap_edit.setText("36h")
    assert p.gap_text_if_entered() == "36h"
    p._gap_default_text = "24h"
    p.set_gap_text("")                                               # puts the default back: "no entry"
    assert p._gap_edit.text() == "24h" and p.gap_text_if_entered() == ""


def test_adding_in_place_greys_the_destination_and_says_why(ctrl):
    p = ctrl.page
    p._mode_in_place.setEnabled(True)
    p._mode_in_place.click()
    assert p.in_place()
    assert not p._dest_field.isEnabled() and NO_DESTINATION in p._dest_field.toolTip()
    p._mode_new.click()
    assert not p.in_place() and p._dest_field.isEnabled()


def test_a_running_concatenation_locks_the_gap_and_says_why(ctrl):
    p = ctrl.page
    p.set_running(True)
    assert not p._gap_edit.isEnabled() and RUNNING in p._gap_edit.toolTip()
    p.set_running(False)
    assert p._gap_edit.isEnabled()


def test_the_undo_offer_names_the_root_it_undoes_and_greys_while_it_runs(ctrl, tmp_path, monkeypatch):
    from PySide6.QtWidgets import QMessageBox

    # The controller asks before undoing anything; the answer a person would give here is No.
    monkeypatch.setattr(QMessageBox, "question", lambda *_a, **_k: QMessageBox.No)
    p = ctrl.page
    seen = []
    p.undoAppendRequested.connect(seen.append)
    p._state.undo_root = str(tmp_path)
    p._binder.refresh()
    assert p._undo_row.isVisibleTo(p) or not p._undo_row.isHidden()
    p._undo_btn.click()
    assert seen == [str(tmp_path)]
    p.set_undo_busy(True)
    assert not p._undo_btn.isEnabled() and UNDO_RUNNING in p._undo_btn.toolTip()
    p.set_undo_busy(False)
    assert p._undo_btn.isEnabled()
    p.set_running(True)
    assert p._undo_row.isHidden()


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
    assert p._open_btn.isHidden()
