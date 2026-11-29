"""The Watch folder page's controls are specs on a typed state (``datasets/watch_folder/controls.py``).

Driven through the real page the controller builds, and read at the boundary the queue reads: the job spec
``collect_spec`` returns, never a widget.
"""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtWidgets import QApplication

from datasets.watch_folder.controller import WatchFolderController
from datasets.watch_folder.controls import RUNNING_REASON, SPECS
from datasets.watch_folder.state import WatchFolderState
from ui.controls.binding import bound_of


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def page(qapp):
    controller = WatchFolderController()
    yield controller, controller.page
    controller.page.deleteLater()


def test_the_checkbox_is_rendered_from_its_spec(page):
    _controller, p = page
    bound = bound_of(p._require_change_cb)
    assert bound is not None and bound.spec.id == "watch_require_change"
    assert p._require_change_cb.text() == "Wait for new files before counting"
    assert p._require_change_cb.isChecked() is True


def test_unticking_the_checkbox_reaches_the_queued_spec(page):
    controller, p = page
    p._require_change_cb.click()
    assert p._state.require_change is False
    assert controller.collect_spec()["require_change"] is False


def test_a_queued_job_shown_on_the_page_fills_every_control_from_its_settings(page):
    controller, p = page
    controller.show_job({"folder": "", "quiet_minutes": 12.5, "require_change": False, "give_up_hours": 6.0})
    assert p._require_change_cb.isChecked() is False          # the default is on: a page that ignored it fails
    assert p._quiet_spin.value() == 12.5
    assert p._give_up_spin.value() == 6.0
    spec = controller.collect_spec()
    assert (spec["quiet_minutes"], spec["require_change"], spec["give_up_hours"]) == (12.5, False, 6.0)


def test_a_number_box_edit_reaches_the_queued_spec(page):
    controller, p = page
    p._quiet_spin.setValue(30.0)
    p._give_up_spin.setValue(2.5)
    spec = controller.collect_spec()
    assert spec["quiet_minutes"] == 30.0 and spec["give_up_hours"] == 2.5


def test_a_queued_value_is_held_as_the_box_always_held_it():
    st = WatchFolderState()
    st.set_quiet_minutes(0.3 / 60)          # below the box's floor of 0.1
    st.set_give_up_hours(0.26)              # one decimal
    assert (st.quiet_minutes, st.give_up_hours) == (0.1, 0.3)


def test_a_running_watch_locks_its_settings_and_says_why(page):
    _controller, p = page
    p.set_running(True)
    assert not p._require_change_cb.isEnabled()
    assert RUNNING_REASON in p._require_change_cb.toolTip()
    assert not p._quiet_spin.isEnabled() and not p._give_up_spin.isEnabled()
    p.set_running(False)
    assert p._require_change_cb.isEnabled()
    assert p._quiet_spin.isEnabled() and p._give_up_spin.isEnabled()


def test_every_setting_is_rendered_from_a_spec(page):
    _controller, p = page
    got = {bound_of(w).spec.id for w in (p._folder_field, p._quiet_spin, p._require_change_cb, p._give_up_spin)}
    assert got == {s.id for s in SPECS}


def test_the_folder_reaches_the_queued_spec_however_it_was_set(page, tmp_path):
    controller, p = page
    p.set_folder_path(str(tmp_path))
    assert p._folder_field.path() == str(tmp_path)
    assert controller.collect_spec()["folder"] == str(tmp_path)
    other = tmp_path / "later"
    p._folder_field.set_path(str(other))                    # a path set on the field itself, as Browse does
    assert controller.collect_spec()["folder"] == str(other)


def test_a_file_is_refused_as_a_watch_folder(page, tmp_path):
    _controller, p = page
    f = tmp_path / "a.txt"
    f.write_text("x")
    p.set_folder_path(str(f))
    assert p._folder_field.message() == "This is a file, not a folder."
