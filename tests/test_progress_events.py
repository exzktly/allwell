"""A run's progress events: the pair they read as, and the method that draws each kind."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from analyze.progress import AnalyzeProgressMixin
from services import progress_events as pe
from services.pipeline_runner import ProgressTracker


@pytest.mark.parametrize("event, pair", [
    (pe.Stage("upload"), ("stage", "upload")),
    (pe.WellStage("A01", "active"), ("well_stage", ("A01", "active"))),
    (pe.WellStage("A01", "process", "empty"), ("well_stage", ("A01", "process", "empty"))),
    (pe.WellFov("A01", 0, 4), ("well_fov", ("A01", 0, 4))),
    (pe.WellFov("A01", 1, 4, "step"), ("well_fov", ("A01", 1, 4, "step"))),
    (pe.SlurmJob("closed", {}), ("slurm_job", ("closed", {}))),
])
def test_an_event_reads_as_its_pair_and_is_rebuilt_from_it(event, pair):
    kind, payload = event
    assert (kind, payload) == pair == (event[0], event[1]) and event == pair
    again = pe.event_from(*pair)
    assert type(again) is type(event) and again == event


def test_events_differ_by_their_fields_and_from_what_is_no_pair():
    assert pe.Stage("upload") != pe.Stage("download")
    assert pe.Stage("upload") != pe.Status("upload")
    assert pe.Stage("upload") != "stage"
    assert pe.Stage("upload") != ("stage", "download")


def test_a_kind_that_is_no_progress_event_has_none():
    assert pe.event_from("finished", None) is None


def test_every_kind_is_drawn_by_the_method_for_it_or_by_nobody():
    drawn = AnalyzeProgressMixin._EVENT_HANDLERS
    assert set(pe._BY_KIND.values()) - set(drawn) == {pe.Workers, pe.StageTotal, pe.RemoteXfer}
    assert drawn == {cls: f"_show_{cls.KIND}" for cls in drawn}
    assert all(callable(getattr(AnalyzeProgressMixin, name)) for name in drawn.values())


def test_the_tracker_returns_event_classes():
    events = ProgressTracker().parse("Zip mode: 3 well(s) to process, 2 worker(s).")
    assert [type(e) for e in events] == [pe.WellTotal, pe.Stage]


class _Host(AnalyzeProgressMixin):
    """The mixin with a dashboard and a journal that only note what reaches them."""

    def __init__(self) -> None:
        self.said: list = []
        self._dashboard = SimpleNamespace(
            set_well_stage=lambda *a: None, set_transfer=lambda *a: None,
            set_well_fov=lambda *a, unit: self.said.append(("fov", unit)))

    def _render_headline(self) -> None: ...
    def _set_compute_phase(self) -> None: ...
    def _stop_scheduler_timer(self) -> None: ...
    def _clear_scheduler_status(self) -> None: ...

    def _journal_well(self, well, state, *, reason=""):
        self.said.append(("record", state))

    def _journal_well_stage(self, well, stage):
        self.said.append(("stage", stage))


def test_a_completion_is_journalled_in_its_own_words_and_a_bare_stage_by_its_stage():
    host = _Host()
    host._apply_progress_event("well_stage", ("A01", "process", "empty"))
    host._apply_progress_event("well_stage", ("A02", "active"))
    assert host.said == [("record", "empty"), ("stage", "active")]


def test_the_dashboard_is_told_what_a_well_counts():
    host = _Host()
    host._apply_progress_event("well_fov", ("A01", 1, 4))
    host._apply_progress_event("well_fov", ("A01", 1, 4, "step"))
    assert host.said == [("fov", "FOV"), ("fov", "step")]


def test_a_well_that_is_not_tracked_means_the_transfer_is_over():
    host = _Host()
    host._dashboard = SimpleNamespace(set_transfer=lambda *a: host.said.append(("transfer", a)),
                                      set_well_not_tracked=lambda well, fields: host.said.append(("untracked", well, fields)))
    host._apply_progress_event("well_untracked", ("A01", 2))
    assert host.said == [("transfer", (None,)), ("untracked", "A01", 2)]


def test_a_payload_that_cannot_hold_the_fields_is_refused():
    """A two-letter string has two items, and would otherwise build a transfer out of its letters."""
    with pytest.raises(TypeError):
        pe.event_from("remote_xfer", "up")
    assert pe.event_from("remote_xfer", ["up", 0.5]) == pe.RemoteXfer("up", 0.5)


@pytest.mark.parametrize("payload", [
    5,                  # not a tuple of the fields: TypeError from the event
    ("up",),            # one field short: TypeError
    ("up", None),       # float(None): TypeError
    ("up", "half"),     # float("half"): ValueError
])
def test_a_transfer_payload_that_cannot_be_read_moves_nothing(payload):
    host = _Host()
    host._dashboard = SimpleNamespace(set_transfer=lambda *a: host.said.append(("transfer", a)))
    host._on_remote_xfer(payload)
    assert host.said == []
    host._on_remote_xfer(("down", 0.25))
    assert host.said == [("transfer", (0.25, "down"))]
