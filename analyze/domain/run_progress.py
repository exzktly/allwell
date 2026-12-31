"""The state of the run an Analyze host is drawing.

``analyze.progress.AnalyzeProgressMixin`` draws a run from :class:`RunProgress`; the two hosts, ``analyze.tab`` and
``analyze.run_window``, each make one in ``__init__``. Qt-free: the timers that redraw from it stay on the host.
Read and written on the UI thread only: a worker thread only puts events on a queue.
"""
from __future__ import annotations

from dataclasses import dataclass

#: The phase of a run that has said nothing yet (the others are ``analyze.progress``'s).
PHASE_PREPARE = "prepare"


@dataclass
class RunProgress:
    """One run's counters, clocks and outcome. ``AnalyzeProgressMixin._reset_run_phase`` replaces it for the next."""

    #: A run on a remote host, which changes only what the phases say.
    remote: bool = False
    phase: str = PHASE_PREPARE
    #: The run is over, and its terminal state owns the headline.
    ended: bool = False
    #: The latch ``runFinished`` reports: a clean end, and the first error message.
    ok: bool = False
    error: str | None = None

    well_total: int = 0
    well_done: int = 0
    #: Wells that announced completion more than once: counted apart, so ``well_done`` cannot read as a whole plate
    #: while wells are still outstanding.
    well_repeats: int = 0
    #: Wells the Ready stage has marked.
    zipper_done: int = 0

    #: When the run, then its pipeline phase, began, on the host's clock.
    pipeline_started_at: float | None = None
    eta_done: int = 0
    eta_total: int = 0
    eta_deadline: float | None = None

    #: A node asked for before staging is being waited for while the run is prepared here.
    sched_early: bool = False
    #: The job id granted during that wait (``"?"`` when it named none), until the run is handed to it.
    sched_granted_job: str = ""
    #: When the scheduler wait began; ``None`` when nothing is waited for.
    sched_since: float | None = None
    sched_breadcrumb_at: float | None = None
    #: A node is picked and booting.
    sched_booting: bool = False
    sched_job: str = ""
    sched_launcher: str = ""
    #: The status line shows a scheduler message of ours.
    sched_status_owned: bool = False

    #: The silence, in seconds, last warned about, and the status text that warning wrote.
    silence_warned_at: float | None = None
    silence_status: str = ""

    def start_wait(self, now: float) -> None:
        """Start the scheduler wait's clock, unless it is already running."""
        if self.sched_since is None:
            self.sched_since = self.sched_breadcrumb_at = now

    def stop_wait(self) -> None:
        """Nothing is waited for any more."""
        self.sched_since = None
        self.sched_job = self.sched_launcher = ""
        self.sched_booting = False


@dataclass
class IdleRunner:
    """The runner of a host that only draws a run another process owns (``analyze.run_window``): no output folder,
    so nothing is written to the run journal, which is that run's own to write."""

    last_output_dir: None = None
    journal_token: None = None
    was_stopped: bool = False
