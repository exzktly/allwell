"""The run's per-well state (``analyze/domain/run_wells.py``), driven without a window."""
from __future__ import annotations

import pytest

from analyze.domain.run_wells import Reanchor, RunWells, Tone


def test_a_well_the_run_has_said_nothing_about_is_blank_and_stays_unrecorded():
    run = RunWells()
    assert (run.tone("A01"), run.fraction("A01"), run.glyph("A01"), run.done_wells("group")) == (None, None, None, set())
    assert run.partial_count() == 0 and run.count("group") == 0


def test_a_remote_well_is_done_only_once_it_is_downloaded():
    run = RunWells(remote=True)
    for stage in ("group", "upload", "process", "threshold"):
        run.set_stage("A01", stage)
    assert run.tone("A01") is Tone.ON_SERVER
    run.set_stage("A01", "download")
    assert run.tone("A01") is Tone.DONE and run.count("download") == 1


def test_the_same_stages_make_a_local_well_done_at_threshold():
    run = RunWells()
    for stage in ("group", "process", "threshold"):
        run.set_stage("A01", stage)
    assert run.tone("A01") is Tone.DONE


def test_a_reanchored_remote_well_is_computing_then_waiting_to_be_pulled():
    run = RunWells(remote=True)
    for well in ("A01", "A02"):
        for stage in ("process", "download"):
            run.set_stage(well, stage)
    run.set_reanchor("A01", Reanchor.START, "T05")
    assert (run.tone("A01"), run.count("process"), run.count("download")) == (Tone.PROCESSING, 1, 1)
    run.set_reanchor("A01", Reanchor.DONE)
    assert (run.tone("A01"), run.count("process"), run.count("download")) == (Tone.ON_SERVER, 2, 1)


def test_the_fraction_counts_the_nanowells_of_the_step_the_well_is_in():
    run = RunWells()
    run.set_stage("A01", "active")
    run.set_fov("A01", 1, 4, "step")
    run.set_sites("A01", "T02", 1, 2)
    assert run.fraction("A01") == pytest.approx(1.5 / 4)
    run.set_fov("A01", 2, 4, "step")
    assert run.fraction("A01") == pytest.approx(2 / 4), "a completed step ends the count filling it"


def test_a_run_that_ends_settles_the_well_still_processing_and_the_held_one():
    run = RunWells(remote=True)
    run.set_stage("A01", "active")
    run.set_stage("A02", "process")
    run.set_reanchor("A02", Reanchor.HELD, "T05")
    assert run.finish() == ["A01"]
    assert run.settle_reanchoring() == ["A02"]
    assert (run.tone("A01"), run.glyph("A01"), run.partial_count()) == (Tone.PROBLEM, "!", 1)
    assert "the run ended before its re-anchoring did" in run.detail("A02")


def test_a_failed_well_is_counted_failed_and_not_partial_or_untracked():
    run = RunWells(tracking=True)
    run.set_partial("A01", "3 FOVs failed")
    run.set_not_tracked_because("A01", "no environment")
    run.set_partial("A02", "3 FOVs failed")
    run.set_stage("A01", "error")
    assert (run.partial_count(), run.untracked_count()) == (1, 0)
    assert run.tooltip("A01", "A01") == "A01: failed"
