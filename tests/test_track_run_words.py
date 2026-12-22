"""The words a tracked run ends with: the completion headline counts the wells that were measured and not tracked.

These drive the runner's real line parser and the real Analyze form, and assert the headline the dashboard was given.
"""

from __future__ import annotations

import pytest

pytest.importorskip("PySide6")

from pipeline.tracking import PROGRESS_DONE  # noqa: E402
from services.pipeline_runner import ProgressTracker  # noqa: E402
from tests._analyze_tab import tab  # noqa: E402, F401


def _feed(tab, lines):
    tracker = ProgressTracker()
    for line in lines:
        for kind, payload in tracker.parse(line):
            tab._apply_progress_event(kind, payload)


def _finish(tab) -> str:
    tab._on_run_done("Pipeline completed successfully.\n", [])
    return tab._dashboard.headline_text()


_TRACKING_FAILED = "Well {w}: tracking failed (torch crashed). Measurements are complete."
_NOT_TRACKED = "Well {w}: not tracked (cell tracking is not ready on this host)."


def test_the_headline_counts_every_untracked_well(tab):
    tab._dashboard.reset(tracking=True, total=6)
    _feed(tab, [
        "Zip mode: 6 well(s) to process, 1 worker(s).",
        _TRACKING_FAILED.format(w="A01"), "Well A01 — done.",
        _NOT_TRACKED.format(w="A02"), "Well A02 — done.",
        PROGRESS_DONE.format(well="A03", k=0, n=2), "Well A03 — done.",
        PROGRESS_DONE.format(well="A04", k=1, n=2), "Well A04 — done.",
        PROGRESS_DONE.format(well="A05", k=2, n=2), "Well A05 — done.",
        "Well A06 — PARTIAL: 1 of 2 FOV-group(s) FAILED", "Well A06 — done.",
    ])
    assert _finish(tab) == (
        "Complete — 6 well(s) processed; 1 partial or unfinished (marked ! on the plate); 3 measured, not tracked")


def test_an_untracked_well_alone_is_named_without_a_partial_part(tab):
    tab._dashboard.reset(tracking=True, total=1)
    _feed(tab, ["Zip mode: 1 well(s) to process, 1 worker(s).", _NOT_TRACKED.format(w="A01"), "Well A01 — done."])
    assert _finish(tab) == "Complete — 1 well(s) processed; 1 measured, not tracked"


def test_a_run_that_tracked_everything_says_nothing_of_tracking(tab):
    tab._dashboard.reset(tracking=True, total=1)
    _feed(tab, ["Zip mode: 1 well(s) to process, 1 worker(s).",
                PROGRESS_DONE.format(well="A01", k=2, n=2), "Well A01 — done."])
    assert _finish(tab) == "Complete — 1 well(s) processed"


def test_a_run_short_of_wells_still_counts_the_untracked_ones(tab):
    tab._dashboard.reset(tracking=True, total=2)
    _feed(tab, ["Zip mode: 2 well(s) to process, 1 worker(s).", _NOT_TRACKED.format(w="A01"), "Well A01 — done."])
    assert _finish(tab) == (
        "Complete — 1 of 2 well(s) processed; 1 never reported completion; 1 measured, not tracked")


def test_the_next_run_starts_its_count_again(tab):
    tab._dashboard.reset(tracking=True, total=2)
    _feed(tab, [_NOT_TRACKED.format(w="A01"), PROGRESS_DONE.format(well="A02", k=0, n=2)])
    assert tab._dashboard.untracked_count() == 2
    tab._dashboard.reset(tracking=True, total=2)
    assert tab._dashboard.untracked_count() == 0


def test_a_failed_well_is_not_counted_twice(tab):
    tab._dashboard.reset(tracking=True, total=3)
    _feed(tab, [_NOT_TRACKED.format(w="A01"), PROGRESS_DONE.format(well="A02", k=0, n=2),
                _NOT_TRACKED.format(w="A03")])
    tab._dashboard.set_well_stage("A01", "error")
    tab._dashboard.set_well_stage("A02", "error")
    assert tab._dashboard.untracked_count() == 1


def test_a_well_with_both_kinds_of_line_is_counted_once(tab):
    tab._dashboard.reset(tracking=True, total=1)
    _feed(tab, [PROGRESS_DONE.format(well="A01", k=0, n=2), _TRACKING_FAILED.format(w="A01")])
    assert tab._dashboard.untracked_count() == 1
