"""The Zip Loose Folder page's folders, Group in place and Open controls are specs on a typed state
(``datasets/import_loose/controls.py``). Driven through the page ``ImportLooseController`` builds.
"""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtWidgets import QApplication

from datasets.import_loose.controller import ImportLooseController
from datasets.import_loose.controls import IN_PLACE, RUNNING
from ui.controls.binding import bound_of


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def page(qapp):
    ctrl = ImportLooseController(on_open_in_analyze=lambda *_a: None, on_add_to_queue=lambda *_a: None)
    yield ctrl.page
    ctrl.shutdown()


def test_every_control_is_rendered_from_its_spec(page):
    widgets = {"loose_source": page._src_field, "loose_destination": page._dest_field,
               "loose_in_place": page._in_place_cb, "loose_open": page._open_btn}
    assert {name: bound_of(w).spec.id for name, w in widgets.items()} == {n: n for n in widgets}


def test_the_folders_reach_the_state_however_they_were_set(page, tmp_path):
    page.set_source_path(str(tmp_path / "a"))
    page._dest_field.set_path(str(tmp_path / "b"))                   # on the field, as Browse does
    assert (page.source_path(), page.destination_path()) == (str(tmp_path / "a"), str(tmp_path / "b"))


def test_ticking_group_in_place_is_what_the_run_reads_and_greys_the_destination_with_its_reason(page):
    assert page.in_place() is False and page._dest_field.isEnabled()
    page._in_place_cb.click()
    assert page.in_place() is True
    assert not page._dest_field.isEnabled() and IN_PLACE in page._dest_field.toolTip()
    page.set_in_place(False)
    assert not page._in_place_cb.isChecked() and page._dest_field.isEnabled()


def test_a_running_zip_locks_group_in_place_and_says_why(page):
    page.set_running(True)
    assert not page._in_place_cb.isEnabled() and RUNNING in page._in_place_cb.toolTip()
    page.set_running(False)
    assert page._in_place_cb.isEnabled()


def test_the_open_button_opens_the_folder_the_run_wrote_and_hides_with_an_empty_one(page, tmp_path):
    seen = []
    page.openInAnalyzeRequested.connect(seen.append)
    assert page._open_btn.isHidden()
    page.show_open_in_analyze(str(tmp_path))
    page._open_btn.click()
    assert seen == [str(tmp_path)]
    page.show_open_in_analyze("")
    assert page._open_btn.isHidden()
