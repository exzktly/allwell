"""The Job Queue pages' header, the Recipes page's Open-result box and the Runs page's filter are specs on typed
states (``datasets/job_queue/controls.py``). Driven through the real pages, and read at the boundary the controller
reads: the signals each page emits.
"""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtWidgets import QApplication

from datasets.job_queue.controls import NO_ANALYZE_STEP, NO_JOB_RUNNING, NOTHING_TO_CLEAR, QUEUE_SPECS
from datasets.job_queue.recipes_view import RecipesPage
from datasets.job_queue.runs_view import ALL_RECIPES, RunsPage
from datasets.job_queue.view import JobQueuePage
from services.job_queue import JobState
from ui.controls.binding import bound_of


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


def test_every_header_button_is_rendered_from_its_spec(qapp):
    page = JobQueuePage()
    widgets = {"queue_recipes": page._recipes_btn, "queue_clear_completed": page._clear_btn,
               "queue_clear_all": page._clear_all_btn, "queue_add": page._add_btn, "queue_stop": page._stop_btn,
               "queue_start": page._start_btn, "queue_add_empty": page._empty_add_btn}
    assert {name: bound_of(w).spec for name, w in widgets.items()} == QUEUE_SPECS


def test_each_header_button_raises_its_own_intent(qapp):
    page = JobQueuePage()
    seen = []
    for name in ("startToggled", "stopRequested", "clearCompletedRequested", "clearAllRequested"):
        getattr(page, name).connect(lambda *_a, n=name: seen.append(n))
    page.set_job_running(1)
    page.set_summary({JobState.PENDING: 1})
    for button in (page._start_btn, page._stop_btn, page._clear_btn, page._clear_all_btn):
        button.click()
    assert seen == ["startToggled", "stopRequested", "clearCompletedRequested", "clearAllRequested"]


def test_clear_all_and_stop_say_why_they_are_greyed(qapp):
    page = JobQueuePage()
    assert not page._clear_all_btn.isEnabled() and NOTHING_TO_CLEAR in page._clear_all_btn.toolTip()
    page.set_summary({JobState.RUNNING: 1})
    assert not page._clear_all_btn.isEnabled()                     # only a running job: it is left alone
    page.set_summary({JobState.RUNNING: 1, JobState.PENDING: 1})
    assert page._clear_all_btn.isEnabled()
    assert page._stop_btn.isHidden() and not page._stop_btn.isEnabled() and NO_JOB_RUNNING in page._stop_btn.toolTip()
    page.set_job_running(2)
    assert not page._stop_btn.isHidden() and page._stop_btn.isEnabled() and page._stop_btn.text() == "Stop both jobs"


def test_the_open_result_box_reports_a_person_s_toggle_and_never_a_shown_state(qapp):
    page = RecipesPage()
    seen = []
    page.openResultToggled.connect(lambda name, on: seen.append((name, on)))
    page._current = "Nightly"
    page.set_open_result(True, True)
    assert page.open_result_box().isChecked() and seen == []        # shown, not echoed
    page.open_result_box().click()
    assert seen == [("Nightly", False)]
    page.set_open_result(True, False)
    assert not page.open_result_box().isChecked() and not page.open_result_box().isEnabled()
    assert NO_ANALYZE_STEP in page.open_result_box().toolTip()


def test_the_runs_filter_offers_the_recipes_and_reports_a_person_s_choice(qapp):
    page = RunsPage()
    seen = []
    page.filterChanged.connect(seen.append)
    page.set_filters(["Nightly", "Weekly"], select="Weekly")
    assert page.current_filter() == "Weekly" and seen == []        # shown, not echoed
    assert [page._filter.itemText(i) for i in range(page._filter.count())] == [ALL_RECIPES, "Nightly", "Weekly"]
    page._filter.setCurrentIndex(page._filter.findText("Nightly"))
    assert seen == ["Nightly"] and page.current_filter() == "Nightly"
    page.set_filter("Weekly")                                       # from code: reported, as it always was
    assert seen == ["Nightly", "Weekly"]
    page.set_filter("No such recipe")
    assert page.current_filter() == ALL_RECIPES


def test_the_primary_and_stop_read_their_labels_from_the_state(qapp):
    page = JobQueuePage()
    assert page._start_btn.text() == "Start queue" and page._stop_btn.text() == "Stop job"
    page.set_started(True)
    assert page._start_btn.text() == "Pause queue"
    page.set_job_running(2)
    assert page._stop_btn.text() == "Stop both jobs"
    page.set_job_running(1)
    assert page._stop_btn.text() == "Stop job"
