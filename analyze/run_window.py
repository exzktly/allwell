"""The window of an analysis that an AI agent started: the Analyze page's own plate, headline, time left and stages.

It draws with :class:`analyze.progress.AnalyzeProgressMixin` over a :class:`widgets.run_dashboard.RunDashboard`, so a run looks as it
does on the page. ``agent/job_window.py`` is what it shares with the other work an agent starts.
"""

from __future__ import annotations

import time
from pathlib import Path
from types import SimpleNamespace

from PySide6.QtWidgets import QWidget

from agent import jobs
from agent.job_window import JobWindow
from analyze.progress import AnalyzeProgressMixin
from widgets.run_dashboard import RunDashboard

_GROUPING = ("zipper_start", "zipper_well", "zipper_done", "stage_total", "stage")


class RunWindow(AnalyzeProgressMixin, JobWindow):
    WORK = "run"

    def __init__(self, folder: Path, parent: QWidget | None = None) -> None:
        # What the page's own state would say. No runner: the journal is the run's own to write, not this window's.
        self._runner = SimpleNamespace(last_output_dir=None, journal_token=None, was_stopped=False)
        self._running = False
        self._well_total = self._well_done = self._well_repeats = self._zipper_done = 0
        self._pipeline_started_at: float | None = None
        super().__init__(folder, parent)

    def make_dashboard(self) -> RunDashboard:
        dashboard = RunDashboard(self, title="")
        dashboard.reset()
        return dashboard

    def _now(self) -> float:
        """The time of the event being drawn, on the clock that runs on: a window opened late counts from when things happened."""
        return time.monotonic() - max(0.0, time.time() - self._event_at)

    def _log_line(self, *_a, **_k) -> None:
        """The page's log. The job has its own."""

    def draw(self, kind: str, what: object) -> None:
        if kind == "begin":
            self._begun = True
            self._dashboard.reset(remote=what["remote"], tracking=what["tracking"])
            self._reset_run_phase(remote=what["remote"])
        elif kind in _GROUPING and kind != "stage":
            self._apply_grouping_event(kind, what)
        elif kind == "remote_xfer":
            self._on_remote_xfer(what)
        else:
            self._apply_progress_event(kind, what)

    def settle(self) -> None:
        self._end_run_phase()
        self._dashboard.finish_run()
        self._stop_eta_timer()

    def draw_end(self, state: str, result: dict) -> None:
        measured = len(result.get("wells_measured") or ())
        if state == jobs.DONE:
            self._dashboard.set_overall(self._dashboard.overall_maximum() or 100)
            self._dashboard.set_done(f"Complete: {measured} well(s) measured{self._partial_note()}")
        else:
            self._dashboard.set_headline(f"Ended short: {measured} well(s) complete{self._partial_note()}")
