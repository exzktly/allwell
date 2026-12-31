"""Run-progress rendering for the Analyze pane.

The pipeline reports progress as a stream of events parsed out of its stdout by
:class:`services.pipeline_runner.ProgressTracker`; this module turns those
events into what the user sees — the dashboard headline, the overall bar, the
per-well plate map, and the ETA.

Held as a mixin rather than added to ``analyze/tab.py`` for the same reason
``AnalyzeSuspendMixin`` is: that file sits against its line budget, and the
rendering of run progress is a self-contained job with one entry point
(:meth:`AnalyzeProgressMixin._apply_progress_event`) rather than something the
tab's other behaviour reaches into.

The rule the whole module answers to: what it draws must never overstate what
the run achieved. A bar at 100% and a headline reading "N / N wells" are the
only signal the user has that a plate finished, so a count that can be reached
while wells are still outstanding is a lie the rest of the window cannot
correct. Hence the shortfall branches — a run that ends with fewer wells than
it announced says so in the headline and in the log, and a well announcing
completion twice is reported rather than folded into the count.
"""

from __future__ import annotations

import time as _time
from typing import ClassVar

from PySide6.QtCore import QTimer

from analyze.domain.run_progress import PHASE_PREPARE as _PHASE_PREPARE, RunProgress
from services import run_journal
from services.progress_events import (
    RemoteXfer,
    Scheduler,
    SlurmJob,
    Stage,
    StageTotal,
    Status,
    WellDone,
    WellFov,
    WellNotStarted,
    WellNotTracked,
    WellPartial,
    WellReanchor,
    WellRepeat,
    WellSites,
    WellStage,
    WellTotal,
    WellTrack,
    WellUntracked,
    WellXfer,
    XferEnd,
    event_from,
    event_of,
)
from core.safe import swallow


def _fmt_secs(secs: float) -> str:
    """A duration for a label: ``42s``, ``7m03s``, ``2h15m``.

    Module-level because two live clocks render into this pane — the ETA
    counting down and the scheduler wait counting up — and two spellings of the
    same duration in the same window is how they come to disagree.
    """
    secs = int(round(max(0.0, secs)))
    if secs >= 3600:
        return f"{secs // 3600}h{(secs % 3600) // 60:02d}m"
    if secs >= 60:
        return f"{secs // 60}m{secs % 60:02d}s"
    return f"{secs}s"


#: The phases a run passes through, named for what the headline says while the
#: run is in each. A run is in exactly one of them at a time.
_PHASE_GROUP = "group"
_PHASE_GROUPED = "grouped"
_PHASE_CHECK_TRACKING = "check_tracking"
_PHASE_UPLOAD = "upload"
_PHASE_QUEUED = "queued"
_PHASE_LAUNCH = "launch"
_PHASE_PROCESS = "process"
_PHASE_FINALIZE = "finalize"

#: Which phase a coarse ``("stage", name)`` event puts the run into.
#:
#: ``download`` is deliberately absent. The fetcher pulls a finished well's
#: output while the wells after it are still computing, so a download event says
#: nothing about which phase the *run* is in — honouring it would flip the
#: headline between "Downloading" and "Processing" for the length of a plate.
#: What the downloads are doing is on the status line and in the Download rail
#: row; once the last well is computed, the finalize phase covers the drain.
_STAGE_PHASES = {
    "upload": _PHASE_UPLOAD,
    "process": _PHASE_PROCESS,
    "finalize": _PHASE_FINALIZE,
}

#: The two stage events around a local tracked run's check of its tracking environment. They are not rail stages,
#: so they set only the phase: the check, then back to the launch that the grouping phase was waiting for.
_TRACKING_CHECK_PHASES = {
    "check_tracking": _PHASE_CHECK_TRACKING,
    "check_done": _PHASE_GROUPED,
}


def _counted(verb: str, done: int, total: int, noun: str = "wells") -> str:
    """``"Uploading 3 / 40 wells  (7%)"`` — one spelling for every counted phase.

    A total of zero means the phase's population is not known yet rather than
    that it is empty, so the phrase counts up without a denominator instead of
    dividing by it — and says only what it is doing when nothing has been
    counted at all.
    """
    if total <= 0:
        return f"{verb} {noun}…" if done <= 0 else f"{verb} {done} {noun}…"
    return f"{verb} {done} / {total} {noun}  ({int(done / total * 100)}%)"


class AnalyzeProgressMixin:
    """Progress-event rendering for ``AnalyzeTab``.

    Expects the host to provide ``_dashboard``, ``_log_line``, ``_running``, ``_runner`` and ``_run_progress``
    (:class:`analyze.domain.run_progress.RunProgress`), made in the host's ``__init__``.
    """

    #: How often the log repeats what the run is waiting for while a scheduler
    #: queues it. A queue wait can run to hours and is *normal*, so the status
    #: line carries the live clock and the log gets a breadcrumb at this
    #: interval — often enough that scrolling back explains the gap, rarely
    #: enough that it does not bury the run's real events.
    _SCHED_BREADCRUMB_S = 120.0

    #: The ``well_stage`` values that mean a well reached a terminal state, and
    #: what the run journal should record for each — for the events that state
    #: only a stage. A completion names its own record state as a third element
    #: and never comes through here, so ``"process"`` is deliberately absent:
    #: keeping it as an unreachable row made ``analysed`` appear *only* in this
    #: dict, and `tests/test_run_journal.py::test_every_well_state_is_written_by
    #: _some_caller` reads dict values — so the roster's liveness check passed
    #: on an entry nothing could reach (CLAUDE.md §7.5 #10).
    _JOURNAL_STAGES = {"error": "failed"}

    #: The reason recorded beside a completion whose journal word is not
    #: ``analysed``: a skip names why nothing was computed, and the one
    #: completion recorded as failed is a well with no image groups.
    _JOURNAL_REASONS = {"skipped": "already up to date", "failed": "no image groups found"}

    #: The redraw timers of the silent-stream check, the scheduler wait and the ETA, each made when first needed.
    _silence_timer: QTimer | None = None
    _sched_timer: QTimer | None = None
    _eta_timer: QTimer | None = None

    def _now(self) -> float:
        """The clock the ETA and the queue wait are counted on. A host that is told of events later than they happened
        (``analyze.run_window``) answers with the time of the event."""
        return _time.monotonic()

    # ── the headline: one phase, one writer ─────────────────────────────────
    # The headline had several writers and none of them owned it. Each wrote a
    # string when its own phase started, and that string stayed on screen until
    # some *other* phase happened to write another — so every phase that wrote
    # nothing inherited whatever the previous one had said. A remote plate sat
    # on "Grouped — pipeline (segmentation + zipping)…" for the whole staging
    # step, the whole upload and the whole scheduler queue wait, describing work
    # that had already finished and naming the one thing that was not happening.
    #
    # So the headline is derived, never pushed: an event moves the run into a
    # phase and the phase decides the sentence. A phase that has nothing to say
    # leaves the label alone rather than blanking it, which is what keeps the
    # run's terminal states (Complete / Failed / Cancelled, written by the tab)
    # from being overwritten by a late progress event.

    def _reset_run_phase(self, *, remote: bool) -> None:
        """Put the run back in its pre-flight phase, for the run about to start.

        ``remote`` decides only what the phases *say* — a local run is starting
        a pipeline where a remote one is preparing an upload — so it is recorded
        here rather than re-derived per phase.
        """
        # A new object, so nothing of the last run is left. The Ready count alone is carried: ``_on_run_done``
        # falls back to it for a run that reports no finished well and announces no wells of its own.
        self._run_progress = RunProgress(remote=bool(remote), zipper_done=self._run_progress.zipper_done)
        self._render_headline()
        if self._run_progress.remote:
            self._arm_stream_watch()

    # ── a remote stream gone silent (tracker C1) ────────────────────────────
    #: How long a remote run may say nothing before the pane says so. Twenty
    #: minutes, because a healthy run is never quiet that long: a field-by-field
    #: well prints every FOV-group it finishes, a nanowell well every step and
    #: every tenth of a timepoint's nanowells, a batched run its driver's
    #: "still running" tick, and a transfer a line a second. The longest quiet
    #: stretch in a healthy run is one long step — locating a large nanowell
    #: timepoint, one heavy FOV-group under a CPU segmenter — which is minutes,
    #: not tens of them. And the warning says "no output", never "failed", and
    #: asks the host before suggesting anything, so a run that is merely slow is
    #: told it is alive. A scheduler queue wait is exempt: it is silent by
    #: design and already has its own clock.
    _SILENCE_WARN_S = 20 * 60.0
    #: How often the check looks.
    _SILENCE_CHECK_MS = 30_000

    def _arm_stream_watch(self) -> None:
        timer = self._silence_timer
        if timer is None:
            timer = QTimer(self)
            timer.setInterval(self._SILENCE_CHECK_MS)
            timer.timeout.connect(self._check_stream)
            self._silence_timer = timer
        if not timer.isActive():
            timer.start()

    def _check_stream(self) -> None:
        """Warn, once per silence (and again every threshold after), when a
        remote run outside a queue wait has said nothing for too long."""
        runner = self._runner
        if not self._running:
            timer = self._silence_timer
            if timer is not None:
                timer.stop()
            return
        # Read with a default: a stand-in runner may have no stream to be silent.
        age = getattr(runner, "seconds_since_output", None)
        if age is None or self._run_progress.sched_since is not None:
            return
        if getattr(runner, "waiting_for_granted_node", False):
            # A wait for the granted node is a queue wait too, and nothing is launched until it ends, so the host
            # has no pid or job of this run to find: asking it would report the run gone (see the property).
            return
        if age < self._SILENCE_WARN_S:
            # Talking again: retract the warning if it is still what is shown.
            if self._run_progress.silence_warned_at is not None:
                self._run_progress.silence_warned_at = None
                if self._run_progress.silence_status == self._dashboard.status_text():
                    self._dashboard.set_status("")
            return
        warned = self._run_progress.silence_warned_at
        if warned is not None and age - warned < self._SILENCE_WARN_S:
            return
        self._run_progress.silence_warned_at = age
        host = getattr(runner, "remote_name", "") or "the remote host"
        last = getattr(runner, "last_output_line", "") or "(nothing yet)"
        self._run_progress.silence_status = f"No output from {host} for {_fmt_secs(age)} — checking it is still running…"
        self._dashboard.set_status(self._run_progress.silence_status)
        self._log_line(
            f"[warn] No output from {host} for {_fmt_secs(age)}; the last line was: {last}\n"
            f"[warn] That is not by itself a failure — one long step can be quiet — so the app is "
            f"asking the host whether the run is still alive. If it has ended there, press Stop, "
            f"then Resume from the Analyze banner to download the wells it finished and run the "
            f"rest.\n", "WARNING")
        with swallow("asking the host whether a silent run is alive"):
            runner.probe_silence()

    def _end_run_phase(self) -> None:
        """The run is over; its terminal state owns the headline from here.

        For the *success* headline, which the tab writes as plain text rather
        than through :meth:`~widgets.plate_progress.PlateProgress.set_done` —
        a run that finished short of the wells it announced says so there, and
        painting that green would be the shortfall dressed as a clean plate.
        Failures and cancels record an outcome the dashboard can be asked for,
        so they need no latch of their own.
        """
        self._run_progress.ended = True

    def _set_run_phase(self, phase: str) -> None:
        """Move the run into *phase* and repaint the headline from it."""
        self._run_progress.phase = phase
        self._render_headline()

    def _refused_by_the_tracking_check(self) -> bool:
        """Whether the run that has just ended got no further than the local tracking check and was not stopped by
        the person: the runner announced the check and never that it passed. Read from the phase, not from the words of
        the refusal."""
        return (self._run_progress.phase == _PHASE_CHECK_TRACKING and not self._run_progress.ok
                and not self._runner.was_stopped)

    def _set_compute_phase(self) -> None:
        """Processing, or the finalize that follows the last well.

        The pipeline is still busy after the final well — the auto-threshold
        pass, and on a remote run the download drain and the remote cleanup —
        and a headline reading "Processing 40 / 40 wells  (100%)" throughout
        named the one thing the run had finished doing.
        """
        total, done = int(self._run_progress.well_total), int(self._run_progress.well_done)
        self._set_run_phase(_PHASE_FINALIZE if 0 < total <= done
                            else _PHASE_PROCESS)

    def _render_headline(self) -> None:
        """Write the current phase's sentence, if it has one and it changed.

        Nothing is written once the run has ended. A remote run keeps talking
        after it dies — ``verify_and_cleanup`` fetches what it can and logs it,
        so per-well events arrive after the failure has been painted — and a
        phase sentence written over the reason a run failed would replace the
        one thing the user needs with a description of a phase that is no
        longer running.

        What is written is compared against the label rather than against a
        remembered string: the tab writes the run's terminal states straight to
        the dashboard, so a cached copy here would go stale the moment a run
        ended and the comparison would then be against something nobody could
        see.
        """
        if self._run_progress.ended or self._dashboard.outcome():
            return
        text = self._phase_headline()
        if text and text != self._dashboard.headline_text():
            self._dashboard.set_headline(text)

    def _phase_headline(self) -> str:
        """The sentence for the phase the run is in; ``""`` if it has none."""
        phase = self._run_progress.phase
        if phase == _PHASE_PREPARE:
            return "Preparing…"
        if phase == _PHASE_GROUP:
            return _counted("Reading", int(self._run_progress.zipper_done),
                            self._dashboard.overall_maximum())
        if phase == _PHASE_CHECK_TRACKING:
            return "Checking local tracking…"
        if phase == _PHASE_GROUPED:
            # Staging rewrites every archive before the first byte is sent, and
            # on a large plate that is minutes — so the remote wording names the
            # upload it is preparing rather than a pipeline that will not start
            # until the scheduler says so.
            return ("Ready — preparing the upload…"
                    if self._run_progress.remote
                    else "Ready — starting the pipeline…")
        if phase == _PHASE_UPLOAD:
            done, total = self._dashboard.stage_progress("upload")
            return _counted("Uploading", done, total)
        if phase == _PHASE_QUEUED:
            # The wait's own clock and the job id are on the status line, which
            # ticks; saying the elapsed time twice in two places is how the two
            # come to disagree.
            return "Queued on the scheduler — waiting for a node…"
        if phase == _PHASE_LAUNCH:
            return "Starting the pipeline on the remote…"
        if phase == _PHASE_PROCESS:
            total, done = int(self._run_progress.well_total), int(self._run_progress.well_done)
            return _counted("Processing",
                            min(done, total) if total > 0 else done, total)
        if phase == _PHASE_FINALIZE:
            return f"Processed {int(self._run_progress.well_done)} well(s) — finalizing…"
        return ""

    def _partial_note(self) -> str:
        """``"; 3 partial or unfinished (marked ! on the plate); 2 measured, not tracked"`` for a run's completion
        headline; each part appears only when its count is not zero. A run whose wells all said "— done." can still
        have left some of them short or without tracks; the headline is the one line a user reads to decide whether
        the plate is finished, so it says so."""
        n = self._dashboard.partial_count()
        note = f"; {n} partial or unfinished (marked ! on the plate)" if n else ""
        untracked = self._dashboard.untracked_count()
        return note + (f"; {untracked} measured, not tracked" if untracked else "")

    def _journal_well_stage(self, well: str, stage: str) -> None:
        """Record a terminal well stage in the output directory's run journal.

        For the stage-only events. ``ProgressTracker._count_well_done`` — the
        method that decides a well has finished — states the record's word in
        the event itself, so completions do not pass through this mapping.

        Hung off the same event the dashboard paints from, so what the record
        says and what the user saw cannot disagree — and written as it happens,
        which is the point: a local run that is killed has already recorded
        every well it finished, and nothing else on disk distinguishes those
        from wells it never started.

        Best-effort. A run whose journal cannot be written still runs, and its
        outputs remain the authoritative account of what it produced.
        """
        state = self._JOURNAL_STAGES.get(stage)
        if state is None:
            return
        self._journal_well(well, state)

    def _journal_well(self, well: str, state: str, *, reason: str = "") -> None:
        """Write one well's state into this run's journal, best-effort."""
        out_dir = self._runner.last_output_dir
        if out_dir is None:
            return
        # The token this run was opened with. It is what lets a completion line
        # still queued when the worker thread closed the record be accepted
        # anyway — these are parsed here, on the GUI thread, in bounded slices,
        # so the tail of every plate lands after the run has ended.
        token = self._runner.journal_token
        if token is None:
            return
        with swallow(f"journalling {well} as {state}"):
            run_journal.record_well(out_dir, well, state, run_token=token,
                                    reason=reason)

    def _on_scheduler(self, state: str, job_id: str, launcher: str) -> None:
        """A scheduler queued this run, or has just granted it a node.

        The reported symptom this answers: after "launching pipeline" the run
        went silent with the status still reading ``Transferring… 100%``, and
        nothing said it was queued. Two separate causes — the batched launcher
        announced nothing, and ``set_transfer(None)`` fires only on a *compute*
        event, which by definition has not happened yet while the job waits.

        A job asked for before staging (``waiting-early``) is waited for while
        the run is still being prepared here, so its clock runs on the status
        line but the run is not moved into the queued or launch phase until the
        run is handed to it (``handed``): until then the headline says what this
        machine is doing. ``early-ended`` is that job given back unused.
        """
        if state in ("waiting-early", "handed", "early-ended") or (
                self._run_progress.sched_early and state != "granted"):
            self._on_early_scheduler(state, job_id, launcher)
            return
        if state == "granted" and self._run_progress.sched_early:
            self._stop_scheduler_timer()
            self._run_progress.sched_granted_job = job_id or "?"
            self._set_scheduler_status(
                f"Allocation granted{f' — job {job_id}' if job_id else ''}; "
                f"the node waits while this machine prepares the run…")
            return
        if state == "granted":
            self._stop_scheduler_timer()
            self._set_scheduler_status(
                f"Allocation granted{f' — job {job_id}' if job_id else ''}; "
                f"starting the pipeline…")
            self._set_run_phase(_PHASE_LAUNCH)
            return
        # The upload is over and the pipeline has not begun. Retract the
        # transfer label here rather than waiting for a compute event, which is
        # exactly what never arrives during a queue wait.
        self._dashboard.set_transfer(None)
        self._set_run_phase(_PHASE_QUEUED)
        self._run_progress.start_wait(self._now())
        # "allocated" is Slurm picking a node that may still have to boot. The
        # wait goes on — the boot can fail and the wrapper then asks again — so
        # the clock keeps counting from the first request.
        self._run_progress.sched_booting = state == "allocated"
        # "queued" carries the job id, "waiting" the launcher; each arrives in
        # its own line, so keep whichever we have rather than overwriting one
        # with the other's blank.
        if job_id:
            self._run_progress.sched_job = job_id
        if launcher:
            self._run_progress.sched_launcher = launcher
        self._render_scheduler()
        timer = self._sched_timer
        if timer is None:
            timer = QTimer(self)
            timer.setInterval(1000)
            timer.timeout.connect(self._render_scheduler)
            self._sched_timer = timer
        if not timer.isActive():
            timer.start()

    def _on_early_scheduler(self, state: str, job_id: str, launcher: str) -> None:
        """The job queued before staging: count its wait without changing the run's phase (see
        :meth:`_on_scheduler`), and move the run into the scheduler's phases once it is handed the run."""
        if state == "early-ended":
            self._run_progress.sched_early = False
            self._run_progress.sched_granted_job = ""
            self._stop_scheduler_timer()
            self._clear_scheduler_status()
            return
        if state == "handed":
            self._run_progress.sched_early = False
            granted, self._run_progress.sched_granted_job = self._run_progress.sched_granted_job, ""
            if granted:
                self._on_scheduler("granted", "" if granted == "?" else granted, "")
            else:
                # Still waiting — and if Slurm had picked the node and was booting it, still booting.
                self._on_scheduler("allocated" if self._run_progress.sched_booting else "waiting", "", "")
            return
        # "waiting-early", or a request the job's own launcher repeated while it waits (a node that failed to boot).
        self._run_progress.sched_early = True
        self._run_progress.sched_booting = state == "allocated"
        self._run_progress.start_wait(self._now())
        if job_id:
            self._run_progress.sched_job = job_id
        if launcher:
            self._run_progress.sched_launcher = launcher
        self._render_scheduler()
        timer = self._sched_timer
        if timer is None:
            timer = QTimer(self)
            timer.setInterval(1000)
            timer.timeout.connect(self._render_scheduler)
            self._sched_timer = timer
        if not timer.isActive():
            timer.start()

    def _render_scheduler(self) -> None:
        """Write the live wait to the status line; breadcrumb it periodically."""
        since = self._run_progress.sched_since
        if since is None:
            return
        waited = self._now() - since
        job = self._run_progress.sched_job
        what = ("Node allocated, waiting for it to boot" if self._run_progress.sched_booting
                else "Waiting for the scheduler")
        self._set_scheduler_status(
            f"{what} — {_fmt_secs(waited)}"
            f"{f' (job {job})' if job else ''}")
        last = self._run_progress.sched_breadcrumb_at
        if waited > 0 and self._now() - last >= self._SCHED_BREADCRUMB_S:
            self._run_progress.sched_breadcrumb_at = self._now()
            launcher = self._run_progress.sched_launcher
            # The request goes in the breadcrumb because an unsatisfiable one —
            # a partition that does not exist, a --gres the cluster cannot
            # honour, a --time past the queue's limit — is the usual reason a
            # job queues indefinitely, and seeing it beside the elapsed time is
            # what lets the user recognise that without leaving the app.
            self._log_line(
                f"[info] still waiting for the scheduler after "
                f"{_fmt_secs(waited)}"
                f"{f' (job {job})' if job else ''}"
                f"{f'; requested: {launcher}' if launcher else ''}\n",
                "INFO",
            )

    def _set_scheduler_status(self, text: str) -> None:
        """Write the status line and remember that this text is ours.

        The status line has several writers (the finalize phase, the plate-wide
        transfer). Recording ownership is what lets the scheduler message be
        retracted when the wait ends without stomping a line somebody else put
        there in the meantime.
        """
        self._run_progress.sched_status_owned = True
        self._dashboard.set_status(text)

    def _clear_scheduler_status(self) -> None:
        """Drop the scheduler message once, if it is still the one on screen."""
        if self._run_progress.sched_status_owned:
            self._run_progress.sched_status_owned = False
            self._dashboard.set_status("")

    def _stop_scheduler_timer(self) -> None:
        timer = self._sched_timer
        if timer is not None and timer.isActive():
            timer.stop()
        self._run_progress.stop_wait()

    def _update_eta(self, done: int, total: int) -> None:
        # Remember the latest progress snapshot so the tick timer can
        # re-render the ETA against live ``_time.monotonic()`` between
        # well_done events.
        self._run_progress.eta_done = int(done)
        self._run_progress.eta_total = int(total)
        # Lock in a deadline at this event using the cumulative per-well
        # wall-clock rate. The tick timer between events just renders
        # ``deadline - now`` — never recomputing from elapsed, which would
        # make the displayed remaining grow while waiting for the next
        # well to complete.
        started = self._run_progress.pipeline_started_at
        if (
            started is not None
            and self._run_progress.eta_done > 0
            and self._run_progress.eta_total > 0
            and self._run_progress.eta_done < self._run_progress.eta_total
        ):
            elapsed = self._now() - started
            if elapsed > 0.0:
                per_well_rate = elapsed / self._run_progress.eta_done
                remaining_wells = self._run_progress.eta_total - self._run_progress.eta_done
                self._run_progress.eta_deadline = self._now() + remaining_wells * per_well_rate
        self._render_eta()
        # Start the 1-Hz tick timer the first time we get usable progress
        # so the label counts down even when no new well_done arrives.
        timer = self._eta_timer
        if timer is None:
            timer = QTimer(self)
            timer.setInterval(1000)
            timer.timeout.connect(self._render_eta)
            self._eta_timer = timer
        if done > 0 and total > 0 and done < total and not timer.isActive():
            timer.start()

    def _render_eta(self) -> None:
        started = self._run_progress.pipeline_started_at
        done = int(self._run_progress.eta_done)
        total = int(self._run_progress.eta_total)
        if started is None:
            self._dashboard.set_eta("")
            return
        if total > 0 and done >= total:
            # All wells finished. The pipeline still has post-well work
            # (write pipeline_info.json, run the auto-threshold pass)
            # before the "finished" event fires; surface that state
            # explicitly so the user doesn't see a stale ETA / blank
            # while the progress bar sits at 100%.
            self._dashboard.set_eta("Finalizing…")
            return
        deadline = self._run_progress.eta_deadline
        if deadline is None:
            # Pipeline is running but no well has completed yet — show a
            # placeholder so the user sees the timer is alive.
            self._dashboard.set_eta("ETA")
            return
        remaining = deadline - self._now()
        self._dashboard.set_eta(f"ETA {_fmt_secs(remaining)}")

    def _stop_eta_timer(self) -> None:
        timer = self._eta_timer
        if timer is not None and timer.isActive():
            timer.stop()
        self._run_progress.eta_done = 0
        self._run_progress.eta_total = 0
        self._run_progress.eta_deadline = None
        # Called at the phase boundaries and at the end of a run. Nothing is
        # queued at any of them, and a scheduler clock still ticking after the
        # run finished would be the same false "still waiting" this change
        # exists to remove. A later hand-off restarts it.
        self._stop_scheduler_timer()

    def _apply_grouping_event(self, kind: str, payload: object) -> None:
        """Render the Ready stage's events onto the dashboard.

        Nothing is grouped: the input is already one archive per well. The
        events keep their historical ``zipper_*`` names and announce the wells
        the resolved input holds — ``zipper_start`` opens the Ready stage with
        the well count, ``zipper_well`` marks one well ready, and
        ``zipper_done`` hands the run to the pipeline. ``stage_total`` gives one
        rail row a denominator of its own, for a stage whose population differs
        from the run's (see
        :meth:`widgets.run_dashboard.RunDashboard.set_stage_total`) — on a
        remote run Ready and Download span the whole plate while the stages
        between them only ever see the wells the upload split sent.

        All of them, and the runner's own ``stage`` events around the local
        tracking check, live here rather than in the tab's polling loop because
        they write the headline, and every writer of that label is in this module.
        """
        if kind == "zipper_start":
            n = payload or 96
            self._run_progress.zipper_done = 0
            self._dashboard.set_total(n)
            self._dashboard.set_overall_range(n)
            self._dashboard.set_overall(0)
            self._dashboard.set_active_stage("group")
            self._set_run_phase(_PHASE_GROUP)
        elif kind == "zipper_well":
            self._run_progress.zipper_done = int(self._run_progress.zipper_done) + 1
            self._dashboard.set_overall(self._run_progress.zipper_done)
            self._update_eta(self._run_progress.zipper_done,
                             self._dashboard.overall_maximum() or 96)
            self._dashboard.set_active_stage("group")
            if payload:
                self._dashboard.set_well_stage(str(payload), "group")
            self._set_run_phase(_PHASE_GROUP)
        elif kind == "zipper_done":
            self._dashboard.set_overall_range(100)
            self._dashboard.set_overall(0)
            self._run_progress.well_total = 0
            self._run_progress.well_done = 0
            self._set_run_phase(_PHASE_GROUPED)
            self._stop_eta_timer()
            self._dashboard.set_eta("ETA")
            # Reset the per-phase clock so the pipeline-phase ETA isn't biased
            # by the (typically short) grouping phase.
            self._run_progress.pipeline_started_at = self._now()
        elif kind == "stage_total":
            count = event_of(StageTotal, payload)
            self._dashboard.set_stage_total(str(count.stage), int(count.total))
        elif kind == "stage":
            # The runner's own, around the local tracking check: every other ``stage`` event is parsed out of the
            # pipeline's lines and goes straight to ``_apply_progress_event``.
            self._apply_progress_event(kind, payload)

    #: Events that only ever arrive once the pipeline is actually computing.
    #: Any one of them means a remote transfer, if there was one, is over — so
    #: the transfer label goes with it. Keyed off the pipeline's own progress
    #: rather than off rsync reaching exactly 100%, which it need not do: the
    #: last tick before rsync exits can be any value, and in batched mode it is
    #: scaled per batch. The label used to be left holding whatever that last
    #: number was for the whole compute phase.
    _COMPUTE_PHASE_EVENTS = (WellTotal, WellDone, WellFov, WellSites, WellTrack, WellUntracked)

    def _on_remote_xfer(self, payload: object) -> None:
        """The plate-wide transfer moved: ``("up"|"down", fraction)``.

        The dashboard owns the label, so the phase that follows can retract it,
        and says which transfer it is. A payload that cannot be read moves
        nothing rather than writing a guessed figure.
        """
        try:
            xfer = event_of(RemoteXfer, payload)
            fraction = float(xfer.fraction)
        except (TypeError, ValueError):
            return
        self._dashboard.set_transfer(fraction, str(xfer.direction))

    #: Which method draws each event. A kind with no entry is drawn by nobody.
    _EVENT_HANDLERS: ClassVar[dict[type, str]] = {
        Scheduler: "_show_sched",
        SlurmJob: "_show_slurm_job",
        WellTotal: "_show_well_total",
        WellDone: "_show_well_done",
        WellRepeat: "_show_well_repeat",
        Stage: "_show_stage",
        WellStage: "_show_well_stage",
        WellPartial: "_show_well_partial",
        WellNotStarted: "_show_well_not_started",
        WellFov: "_show_well_fov",
        WellSites: "_show_well_sites",
        WellTrack: "_show_well_track",
        WellNotTracked: "_show_well_not_tracked",
        WellUntracked: "_show_well_untracked",
        WellReanchor: "_show_well_reanchor",
        WellXfer: "_show_well_xfer",
        XferEnd: "_show_xfer_end",
        Status: "_show_status",
    }

    def _apply_progress_event(self, kind: str, payload: object) -> None:
        """Render a progress event from :class:`ProgressTracker`, given as its ``(kind, payload)`` pair."""
        event = event_from(kind, payload)
        if event is None:
            return
        if isinstance(event, self._COMPUTE_PHASE_EVENTS):
            self._dashboard.set_transfer(None)
            # The pipeline is demonstrably running, so whatever it was queued
            # behind is over. A backstop for a host whose launcher announces
            # nothing on the way out of the queue: without it the clock would
            # keep counting a wait that had already ended, and the "allocation
            # granted" line would sit there while wells were computing.
            self._stop_scheduler_timer()
            self._clear_scheduler_status()
        handler = self._EVENT_HANDLERS.get(type(event))
        if handler is not None:
            getattr(self, handler)(event)

    def _show_sched(self, event: Scheduler) -> None:
        self._on_scheduler(event.state, event.job_id, event.launcher)
        # The form builds the indicator; a host assembled without the form
        # (the progress tests' stub) simply has none to update.
        indicator = getattr(self, "_slurm_indicator", None)
        if indicator is not None:
            indicator.on_sched(event.state, event.job_id)

    def _show_slurm_job(self, event: SlurmJob) -> None:
        indicator = getattr(self, "_slurm_indicator", None)
        if indicator is not None:
            indicator.on_slurm_job(event.what, dict(event.specs))

    def _show_well_total(self, event: WellTotal) -> None:
        # Announced once at the start of the run, and again if more wells
        # finish than were announced (the tracker treats its total as a
        # floor). Carry the running count across rather than resetting to
        # zero, so a re-announcement corrects the denominator without
        # rewinding the bar.
        total = int(event.total)
        self._run_progress.well_total = total
        done = min(self._run_progress.well_done, total)
        self._dashboard.set_total(total)
        self._dashboard.set_overall_range(total)
        self._dashboard.set_overall(done)
        self._set_compute_phase()

    def _show_well_done(self, event: WellDone) -> None:
        total = event.total
        self._run_progress.well_done = int(event.done)
        self._dashboard.set_overall(self._run_progress.well_done)
        self._update_eta(self._run_progress.well_done, total)
        self._set_compute_phase()
        # The auto-threshold pass runs *after* the last well — show
        # an explicit finalizing state so the user doesn't see the
        # progress bar pinned at 100% with nothing happening.
        if total > 0 and self._run_progress.well_done >= total:
            self._dashboard.set_status("Finalizing…")

    def _show_well_repeat(self, event: WellRepeat) -> None:
        # The same well announced completion twice. It is counted once, so
        # the headline stays honest; say what happened, because a repeat
        # means the well was processed (or skipped) a second time and that
        # is worth knowing — on a batched remote run it points at an input
        # zip that outlived its batch.
        self._run_progress.well_repeats += 1
        self._log_line(
            f"[warn] {event.well} reported completion more than once — "
            f"counted once. The well was processed or skipped again "
            f"(repeat {self._run_progress.well_repeats} this run).\n",
            "WARNING",
        )

    def _show_stage(self, event: Stage) -> None:
        name = event.name
        if name in _TRACKING_CHECK_PHASES:
            self._set_run_phase(_TRACKING_CHECK_PHASES[name])
            return
        self._dashboard.set_active_stage(name)
        phase = _STAGE_PHASES.get(name)
        if phase == _PHASE_PROCESS:
            self._set_compute_phase()
        elif phase is not None:
            self._set_run_phase(phase)

    def _show_well_stage(self, event: WellStage) -> None:
        well, stage = event.well, event.stage
        self._dashboard.set_well_stage(well, stage)
        # A well reaching a stage is what moves that stage's count, and a
        # counting phase spells its count into the headline — so the
        # sentence is re-derived here rather than only when the *phase*
        # changes. Without it the upload phase froze at "Uploading 0 / 6"
        # for the whole upload: the phase was entered once, at the first
        # `("stage", "upload")` event, and every well that landed after it
        # moved the rail and nothing else.
        self._render_headline()
        if event.record is not None:
            # The completion event carries the journal's word for what
            # happened, because the plate's word for it is deliberately
            # lossy: three different markers all paint "process". A run
            # that printed "up to date" (an incremental well with no new
            # FOVs) or "SKIP … output already exists" (a re-run without
            # --force) computed nothing, and recording those as
            # ``analysed`` claims work that did not happen — an
            # incremental run that touched 6 of 96 wells then read "It
            # recorded 96 finished". The journal has had a ``skipped``
            # state for exactly this since it was written; the local path
            # never wrote it.
            state = event.record
            self._journal_well(
                well, state, reason=self._JOURNAL_REASONS.get(state, ""))
        else:
            self._journal_well_stage(well, stage)

    def _show_well_partial(self, event: WellPartial) -> None:
        # The well's output is short of its input; the pipeline's marker
        # says how. It arrives before the well's "— done.", which on its own
        # paints the well like a whole one.
        self._dashboard.set_well_partial(event.well, event.why)

    def _show_well_not_started(self, event: WellNotStarted) -> None:
        self._dashboard.set_well_not_started(event.well)

    def _show_well_fov(self, event: WellFov) -> None:
        self._dashboard.set_well_fov(event.well, event.done, event.total, unit=event.unit or "FOV")
        # A field measured is a well computing, whatever the run announced
        # on its way here — the backstop for a host whose scheduler
        # hand-off went unannounced, matching the transfer/clock retraction
        # above.
        self._set_compute_phase()

    def _show_well_sites(self, event: WellSites) -> None:
        self._dashboard.set_well_sites(event.well, event.timepoint, event.done, event.total)

    def _show_well_track(self, event: WellTrack) -> None:
        self._dashboard.set_well_tracking(event.well, event.field, event.fields)

    def _show_well_not_tracked(self, event: WellNotTracked) -> None:
        self._dashboard.set_well_not_tracked_because(event.well, event.why)

    def _show_well_untracked(self, event: WellUntracked) -> None:
        self._dashboard.set_well_not_tracked(event.well, event.fields)

    def _show_well_reanchor(self, event: WellReanchor) -> None:
        self._dashboard.set_well_reanchor(event.well, event.what, event.timepoints)

    def _show_well_xfer(self, event: WellXfer) -> None:
        self._dashboard.set_well_transfer(event.well, event.direction, event.fraction)

    def _show_xfer_end(self, event: XferEnd) -> None:
        # The uploader said its upload is over. What follows — the
        # hand-off, a scheduler queue, the compute — writes nothing to the
        # status line until it starts, and the last rsync tick sat there
        # for the whole wait (incident 1: 79 % for an hour).
        self._dashboard.end_transfer(event.direction)

    def _show_status(self, event: Status) -> None:
        # Descriptive finalize-phase status (auto-threshold / remote drain
        # / cleanup) so the post-well work doesn't read as a hang.
        self._dashboard.set_status(event.text)
