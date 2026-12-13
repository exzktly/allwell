"""Subset's page and queue cut Z-planes: the tick list, the run gate, the job spec and the queue's refusals (I11c).

Every test builds the page through ``SubsetController`` (the constructor the Datasets pane calls) and drives the
real boxes. The 6-plane source is ``tests/test_zstack_subset_raw._raw``: two wells holding a six-plane GFP stack
and a 2-D brightfield image, with the acquisition record a converter writes.
"""

from __future__ import annotations

import pytest

from datasets.subset import controller as controller_module
from datasets.subset.apply import execute_plan
from datasets.subset import subset_compute as sc
from datasets.subset import view as view_module
from datasets.subset.controller import SubsetController
from tests.fixtures.dataset_builder import build_dataset
from tests.test_subset_raw import _raw as _raw_2d
from tests.test_zstack_subset_raw import _raw as _raw_stacks


def _page_for(src, dest=None):
    ctrl = SubsetController(on_open_in_review=lambda _p: None)
    page = ctrl.page
    page._src_field.set_path(str(src))
    page._on_source_changed()
    if dest is not None:
        page._dest_field.set_path(str(dest))
        page._dest_field.changed.emit()          # as a Browse does; setting the path from code does not
    return ctrl, page


def _box(page, label):
    (box,) = [cb for cb in page._z_checks.values() if cb.text() == label]
    return box


def test_the_planes_section_appears_for_a_stacked_source_only(qapp, tmp_path):
    ctrl, page = _page_for(_raw_2d(tmp_path / "flat"))
    assert page.is_raw_source()
    assert page.available_plane_indices() == []
    assert page._z_heading.isHidden() and page._z_host.isHidden() and page._z_hint.isHidden()

    page.set_source_path(str(_raw_stacks(tmp_path / "stacked")))
    assert not page._z_heading.isHidden()
    assert [cb.text() for cb in page._z_checks.values()] == ["1", "2", "3", "4", "5", "6"]
    assert page.available_plane_indices() == [0, 1, 2, 3, 4, 5]
    assert page._z_hint.isHidden()
    assert page.all_planes_selected()
    ctrl.shutdown()


def test_the_section_asks_for_a_source_before_there_is_one(qapp):
    ctrl = SubsetController(on_open_in_review=lambda _p: None)
    page = ctrl.page
    assert not page._z_heading.isHidden()
    assert page._z_hint.text() == "Pick a source dataset to preview Z-planes."
    ctrl.shutdown()


def test_unticking_a_plane_reaches_the_filter(qapp, tmp_path, monkeypatch):
    seen = {}

    class _Stub:
        def __init__(self, src, dest, filt, **kwargs):
            seen["filt"] = filt

        def __getattr__(self, name):                 # signals the controller connects to
            class _Sig:
                def connect(self, *_a):
                    pass
            return _Sig()

        def isRunning(self):
            return False

    monkeypatch.setattr(controller_module, "SubsetWorker", _Stub)
    monkeypatch.setattr(SubsetController, "_start_worker", lambda self, worker: None)
    ctrl, page = _page_for(_raw_stacks(tmp_path / "src"), tmp_path / "dest")
    _box(page, "2").click()
    assert page._run_btn.isEnabled()
    page._run_btn.click()
    got = seen["filt"].plane_indices
    assert got == frozenset({0, 2, 3, 4, 5}), f"filter kept {sorted(got)}, expected [0, 2, 3, 4, 5]"
    ctrl.shutdown()


def test_the_filter_holds_indices_when_the_planes_offered_are_a_cut_stacks(qapp, tmp_path):
    """A source whose planes are 1, 3, 5 of the original stack: the boxes read 2, 4, 6 and hold 1, 3, 5."""
    from datasets.subset.apply import execute_plan

    cut = tmp_path / "cut"
    execute_plan(sc.build_subset_plan(_raw_stacks(tmp_path / "src"), cut, sc.SubsetFilter(plane_indices=frozenset({1, 3, 5}))))
    ctrl, page = _page_for(cut)
    assert [cb.text() for cb in page._z_checks.values()] == ["2", "4", "6"]
    _box(page, "4").setChecked(False)
    assert page.selected_plane_indices() == [1, 5]
    assert ctrl.collect_spec()["plane_indices"] == [1, 5]
    ctrl.shutdown()


def test_none_ticked_blocks_the_run(qapp, tmp_path):
    ctrl, page = _page_for(_raw_stacks(tmp_path / "src"), tmp_path / "dest")
    assert page._run_btn.isEnabled()
    for index in page.available_plane_indices():
        page._z_checks[index].setChecked(False)
    assert not page._run_btn.isEnabled()
    assert page._queue_btn is not None and not page._queue_btn.isEnabled()
    assert page._action_row.reason() == "Tick at least one Z-plane."
    _box(page, "3").setChecked(True)
    assert page._run_btn.isEnabled()
    assert page._action_row.reason() == ""
    ctrl.shutdown()


def test_unticking_every_plane_of_a_queued_jobs_own_list_keeps_every_plane(qapp, tmp_path):
    """Over a pending input the boxes are the job's own list, and the hint says "untick all to keep every
    Z-plane": the queue stays open, no plane reason is shown, and the spec carries no cut."""
    ctrl = SubsetController(on_open_in_review=lambda _p: None)
    page = ctrl.page
    page._src_field.set_path(str(tmp_path / "not_yet"))
    page._dest_field.set_path(str(tmp_path))
    ctrl.show_job({"source": str(tmp_path / "not_yet"), "destination": str(tmp_path), "plane_indices": [1, 4]})
    ctrl.set_pending_inputs({"source": "⧗ Output of queued job “x”"}, {"wells": ["A01"], "timepoints": ["0h"],
                                                                      "fovs": ["f0"]})
    assert len(page._z_checks) == 2
    for cb in page._z_checks.values():
        cb.setChecked(False)
    assert page._queue_btn.isEnabled()
    assert page._action_row.reason() != view_module._NO_PLANE_TICKED
    assert ctrl.collect_spec()["plane_indices"] is None
    ctrl.shutdown()


def test_the_plane_reason_survives_a_field_changing_from_code(qapp, tmp_path):
    ctrl, page = _page_for(_raw_stacks(tmp_path / "src"), tmp_path / "dest")
    for index in page.available_plane_indices():
        page._z_checks[index].setChecked(False)
    assert page._action_row.reason() == "Tick at least one Z-plane."
    page.set_destination_path("")
    page.set_destination_path(str(tmp_path / "other"))
    assert page._action_row.reason() == "Tick at least one Z-plane."
    assert not page._run_btn.isEnabled()
    assert not page._queue_btn.isEnabled()
    ctrl.shutdown()


def test_an_analysed_source_states_the_refusal(qapp, tmp_path):
    z = {"handling": "max", "planes_total": 11, "range_index": [0, 10], "step_every": 1, "page0_wells": []}
    src = tmp_path / "src"
    build_dataset(src, wells=["A01"], timepoints=["0h"], info_extra={"z": z})
    ctrl, page = _page_for(src)
    assert not page.is_raw_source()
    assert page._z_checks == {}
    assert not page._z_hint.isHidden()
    assert page._z_hint.text() == (
        "These results were measured on a max projection of planes 1 to 11. Planes cannot be removed from "
        "under them. Subset the unanalysed dataset, or re-run after cutting.")
    ctrl.shutdown()


def test_an_analysed_source_without_stacks_shows_no_section(qapp, tmp_path):
    src = tmp_path / "src"
    build_dataset(src, wells=["A01"], timepoints=["0h"])
    ctrl, page = _page_for(src)
    assert page._z_heading.isHidden() and page._z_hint.isHidden()
    ctrl.shutdown()


def test_a_pending_input_says_planes_are_unknown(qapp, tmp_path):
    ctrl = SubsetController(on_open_in_review=lambda _p: None)
    page = ctrl.page
    page._src_field.set_path(str(tmp_path / "not_yet"))
    ctrl.set_pending_inputs({"source": "⧗ Output of queued job “x”"}, {"wells": ["A01"], "timepoints": ["0h"]})
    assert page._z_checks == {}
    assert not page._z_hint.isHidden()
    assert page._z_hint.text() == view_module._Z_UNKNOWN == (
        "All Z-planes — how many the earlier job writes is known only when it runs.")
    ctrl.shutdown()


def test_an_edited_job_over_a_pending_input_keeps_its_planes(qapp, tmp_path):
    ctrl = SubsetController(on_open_in_review=lambda _p: None)
    page = ctrl.page
    page._src_field.set_path(str(tmp_path / "not_yet"))
    ctrl.show_job({"source": str(tmp_path / "not_yet"), "plane_indices": [1, 4]})
    ctrl.set_pending_inputs({"source": "⧗ Output of queued job “x”"}, {"wells": ["A01"]})
    assert [cb.text() for cb in page._z_checks.values()] == ["2", "5"]
    assert page._z_hint.text() == view_module._ONLY_THESE_PLANES
    assert ctrl.collect_spec()["plane_indices"] == [1, 4]
    ctrl.shutdown()


def test_the_job_spec_round_trips(qapp, tmp_path):
    ctrl, page = _page_for(_raw_stacks(tmp_path / "src"), tmp_path / "dest")
    _box(page, "1").setChecked(False)
    _box(page, "6").setChecked(False)
    spec = ctrl.collect_spec()
    assert spec["plane_indices"] == [1, 2, 3, 4]
    page.set_source_path("")
    ctrl.show_job(spec)
    assert page.selected_plane_indices() == [1, 2, 3, 4]
    assert ctrl.collect_spec()["plane_indices"] == [1, 2, 3, 4]
    ctrl.shutdown()


def test_an_untouched_page_queues_all_planes_as_none(qapp, tmp_path):
    ctrl, page = _page_for(_raw_stacks(tmp_path / "src"), tmp_path / "dest")
    assert ctrl.collect_spec()["plane_indices"] is None
    ctrl.shutdown()


def test_an_older_spec_without_planes_restores_all(qapp, tmp_path):
    ctrl, page = _page_for(_raw_stacks(tmp_path / "src"), tmp_path / "dest")
    _box(page, "2").setChecked(False)
    spec = ctrl.collect_spec()
    del spec["plane_indices"]
    page.set_source_path("")
    ctrl.show_job(spec)
    assert page.selected_plane_indices() == [0, 1, 2, 3, 4, 5]
    assert page.all_planes_selected()
    ctrl.shutdown()


def test_a_queued_job_naming_planes_its_input_lacks_is_refused(qapp, tmp_path):
    ctrl, page = _page_for(_raw_stacks(tmp_path / "src"), tmp_path / "dest")
    finished = []
    ctrl.jobFinished.connect(lambda ok, message, root: finished.append((ok, message)))
    spec = ctrl.collect_spec()
    spec["plane_indices"] = [6, 7]
    ctrl.start_from_queue(spec)
    assert finished == [(False, "The source doesn't hold everything this job keeps — no Z-planes 7 to 8 (the source "
                                "has planes 1 to 6). Nothing was copied; edit the job to choose from what the "
                                "source holds.")]
    assert ctrl._worker is None
    ctrl.shutdown()


def test_a_queued_job_is_judged_against_the_planes_the_source_lists_not_its_boxes(qapp, tmp_path):
    """A source cut down to one plane offers no box, yet it holds that plane: a job naming it runs, one naming
    another is refused with what the source has."""
    full = _raw_stacks(tmp_path / "full")
    execute_plan(sc.build_subset_plan(full, tmp_path / "one", sc.SubsetFilter(plane_indices=frozenset({1}))))
    ctrl, page = _page_for(tmp_path / "one", tmp_path / "dest")
    assert page._z_checks == {} and page.source_plane_indices() == [1]
    launched = []
    monkey_launch = ctrl._launch
    ctrl._launch = lambda: launched.append(True)
    finished = []
    ctrl.jobFinished.connect(lambda ok, message, root: finished.append((ok, message)))
    spec = ctrl.collect_spec()
    spec["plane_indices"] = [1]
    ctrl.start_from_queue(spec)
    assert launched == [True] and finished == []
    spec["plane_indices"] = [0]
    ctrl.start_from_queue(spec)
    assert launched == [True]
    assert finished == [(False, "The source doesn't hold everything this job keeps — no Z-planes 1 (the source "
                                "has plane 2). Nothing was copied; edit the job to choose from what the source "
                                "holds.")]
    ctrl._launch = monkey_launch
    ctrl.shutdown()


def test_a_queued_job_cutting_planes_from_an_analysed_source_is_refused(qapp, tmp_path):
    z = {"handling": "plane", "planes_total": 5, "plane_index": 2, "page0_wells": []}
    src = tmp_path / "src"
    build_dataset(src, wells=["A01"], timepoints=["0h"], info_extra={"z": z})
    ctrl, page = _page_for(src, tmp_path / "dest")
    finished = []
    ctrl.jobFinished.connect(lambda ok, message, root: finished.append((ok, message)))
    spec = ctrl.collect_spec()
    spec["plane_indices"] = [0, 1]
    ctrl.start_from_queue(spec)
    assert finished == [(False, sc.analysed_plane_refusal({"z": z}))]
    assert finished[0][1].startswith("These results were measured on plane 3.")
    assert ctrl._worker is None
    ctrl.shutdown()


def test_missing_from_source_names_planes_by_number():
    base = dict(wells=None, timepoints=None, fovs=None, source_wells=[], source_timepoints=[], source_fovs=[])
    assert sc.missing_from_source(**base, plane_indices=[1, 6], source_plane_indices=[0, 1, 2, 3, 4, 5]) == [
        "Z-planes 7 (the source has planes 1 to 6)"]
    assert sc.missing_from_source(**base, plane_indices=[0], source_plane_indices=[0, 2, 4]) == []
    assert sc.missing_from_source(**base, plane_indices=[1], source_plane_indices=[0, 2, 4]) == [
        "Z-planes 2 (the source has planes 1, 3, 5)"]
    assert sc.missing_from_source(**base, plane_indices=[1], source_plane_indices=[]) == [
        "Z-planes 2 (the source has no Z-planes listed)"]
    assert sc.missing_from_source(**base, plane_indices=[1], source_plane_indices=None) == []
    assert sc.missing_from_source(**base, plane_indices=None, source_plane_indices=[0]) == []


def test_the_blurb_and_warning(qapp):
    from PySide6.QtWidgets import QLabel

    ctrl = SubsetController(on_open_in_review=lambda _p: None)
    page = ctrl.page
    texts = [label.text() for label in page.findChildren(QLabel)]
    blurb = ("Copy a filtered slice of a dataset — chosen wells, timepoints, FOVs and/or Z-planes — into a new "
             "folder, leaving the source untouched.")
    assert blurb in texts
    # The second sentence is the page's "more" text (tool_page(..., more=...)): a help line opens short.
    assert ("Timepoints keep their original hours and planes their original numbers; nothing is relabelled."
            in texts)
    assert page._in_place_warning.text() == (
        "Edit in place removes every unticked well, timepoint, FOV, channel and Z-plane from this dataset's own "
        "archives. Nothing removed is kept anywhere, and it cannot be undone. Each well is rewritten on its own, "
        "so it needs only that well's room on disk.")
    ctrl.shutdown()


def test_the_planes_fit_a_phone(qapp, tmp_path):
    ctrl, page = _page_for(_raw_stacks(tmp_path / "src"))
    page.resize(432, 900)
    page.show()
    qapp.processEvents()
    host = page._z_host
    assert host.isVisible()
    width = page.width()
    for cb in page._z_checks.values():
        right = cb.mapTo(page, cb.rect().topRight()).x()
        assert 0 <= cb.mapTo(page, cb.rect().topLeft()).x() and right <= width, (cb.text(), right, width)
    page.hide()
    ctrl.shutdown()


@pytest.mark.parametrize("which", ["2-D", "stacked"])
def test_every_source_still_runs_without_a_plane_cut(qapp, tmp_path, which):
    from tests._datasets_worker import run_worker_to_completion

    src = _raw_2d(tmp_path / "src") if which == "2-D" else _raw_stacks(tmp_path / "src")
    ctrl, page = _page_for(src, tmp_path / "dest")
    page._run_btn.click()
    run_worker_to_completion(ctrl)
    assert ctrl._last_result[0], ctrl._last_result
    ctrl.shutdown()
