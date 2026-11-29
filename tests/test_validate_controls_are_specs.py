"""The Validate & Repair page's follow-up actions are specs on a typed state (``datasets/validate/controls.py``).

Driven through the real page the controller builds. What is asserted is what reaches the page's intents (the signals
the controller listens to) and what the buttons show for the state a report leaves.
"""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtWidgets import QApplication

from datasets.validate.controller import ValidateController
from datasets.validate.controls import NOT_REPAIRABLE, NOTHING_TO_REPAIR, SPECS
from datasets.validate.validate_compute import DatasetReport, Finding
from ui.controls.binding import bound_of


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def page(qapp):
    ctrl = ValidateController(on_open_in_analyze=lambda *_a, **_k: None)
    yield ctrl.page
    ctrl.shutdown()


def test_both_follow_ups_are_rendered_from_their_specs(page):
    assert [bound_of(w).spec for w in (page._repair_btn, page._complete_btn)] == list(SPECS)


def test_nothing_is_offered_before_a_check(page):
    assert not page._repair_btn.isEnabled()
    assert NOTHING_TO_REPAIR in page._repair_btn.toolTip()
    assert page._complete_btn.isHidden()


def test_a_report_with_findings_that_cannot_be_repaired_greys_the_button_and_says_why(page, tmp_path):
    page.show_report(DatasetReport(root=tmp_path, findings=(
        Finding(severity="error", code="missing_fov", message="A01 missing 2 FOVs"),)))
    assert not page._repair_btn.isEnabled()
    assert page._repair_btn.toolTip() == NOT_REPAIRABLE        # not the "nothing to repair" reason a clean one gets


def test_pressing_apply_repairs_raises_the_intent_only_while_a_report_offers_it(page, tmp_path):
    sent = []
    page.applyRepairsRequested.connect(lambda: sent.append("apply"))
    page._repair_btn.click()                       # disabled: a click on a disabled button does nothing
    assert sent == []
    page._state.repairable = True
    page._binder.refresh()
    page._repair_btn.click()
    assert sent == ["apply"]


def test_complete_run_hands_the_checked_dataset_root_not_the_field_s_current_text(page, tmp_path):
    seen = []
    page.completeRunRequested.connect(seen.append)
    page._state.root = str(tmp_path / "checked")
    page._state.needs_completion = True
    page._binder.refresh()
    assert not page._complete_btn.isHidden()
    page._complete_btn.click()
    assert seen == [str(tmp_path / "checked")]


def test_a_failed_check_withdraws_both_offers_and_the_root(page, tmp_path):
    page._state.root = str(tmp_path)
    page._state.repairable = True
    page._state.needs_completion = True
    page._binder.refresh()
    page.show_failure("sidecar unreadable")
    assert not page._repair_btn.isEnabled()
    assert page._complete_btn.isHidden()
    assert page._state.root == ""


def test_starting_a_run_greys_apply_repairs_but_keeps_the_completion_offer(page):
    page._state.repairable = True
    page._state.needs_completion = True
    page._binder.refresh()
    page.set_running(True)
    assert not page._repair_btn.isEnabled()
    assert not page._complete_btn.isHidden()


def test_the_dataset_folder_is_a_spec_and_follows_the_field(page, tmp_path):
    from datasets.validate.controls import DATASET
    assert bound_of(page._dataset_field).spec is DATASET
    page.set_dataset_path(str(tmp_path))
    assert page._state.dataset == str(tmp_path) and page.dataset_path() == str(tmp_path)
    page._dataset_field.set_path(str(tmp_path / "x"))        # set on the field, as Browse does
    assert page._state.dataset == str(tmp_path / "x")
    assert page._dataset_field.message() == "Needs an 'in' and an 'out' folder."
