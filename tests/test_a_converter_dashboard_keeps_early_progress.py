"""Progress reported before the plate is filled is kept, not dropped.

A conversion started from the Job Queue begins while the source scan is still on its worker thread, so the first
well-progress signals can arrive before ``set_wells`` has put any well on the plate. The dashboard ignored a well it
did not know, so under load a converted well went on reading "pending" after the run reported done
(CI: ``test_nd2_import_page.py::test_a_job_started_from_the_queue_reports_on_a_plate_that_shows_the_run``).
"""
from __future__ import annotations

from datasets.nd2_import.dashboard import Nd2ImportDashboard


def _counts(dash):
    return {state: n for state, _label, n in dash._counts()}


def test_a_well_finished_before_the_plate_was_filled_reads_converted(qapp):
    dash = Nd2ImportDashboard()
    dash.reset()                                     # what a launch does: an empty plate
    dash.set_well_progress("C07", 3, 3)              # the worker finished C07 before the scan landed
    dash.set_wells(["A02", "C07"])
    assert _counts(dash) == {"pending": 1, "converting": 0, "converted": 1}
    dash.set_well_progress("A02", 3, 3)
    assert _counts(dash) == {"pending": 0, "converting": 0, "converted": 2}


def test_a_new_run_does_not_inherit_held_progress(qapp):
    dash = Nd2ImportDashboard()
    dash.set_well_progress("C07", 3, 3)
    dash.reset()
    dash.set_wells(["C07"])
    assert _counts(dash) == {"pending": 1, "converting": 0, "converted": 0}


def test_a_well_outside_the_plate_is_still_ignored(qapp):
    dash = Nd2ImportDashboard()
    dash.set_wells(["A02"])
    dash.set_well_progress("H12", 3, 3)
    assert _counts(dash) == {"pending": 1, "converting": 0, "converted": 0}
