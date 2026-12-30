"""Visual run dashboard for the Analyze pipeline.

An at-a-glance, per-well view of a pipeline run that sits above the raw log:

* a **stage rail** (left) — every lifecycle stage (Group → Upload → Process →
  Download → Threshold) with a live per-well ``done/total`` count + mini-bar, the
  active stage highlighted. Upload/Download appear only for remote runs;
* a **live plate map** (centre) — an 8×12 :class:`WellPlateSelector` coloured by
  each well's lifecycle stage, each well drawn as a dial filled with its
  progress through whichever stage it is currently inside (bytes while it
  transfers, FOV-groups while it computes), a glyph on failures, and a per-well
  hover tooltip;
* a **legend** (right) explaining the colours.

The widget is a pure view: the host (``AnalyzeTab``) drives it from the same
progress events as the bar, via :meth:`reset`, :meth:`set_well_stage`,
:meth:`set_active_stage`, and the headline/eta/status setters.

Built on :class:`~widgets.plate_progress.PlateProgress`, which owns the
header/headline/overall-bar/plate chrome shared with
:class:`~datasets.concatenate.dashboard.ConcatDashboard` and draws the legend
from the rows a subclass names; this class supplies only the stage rail,
Analyze's remote/local well-colour rules, and the legend rows those rules
imply.
"""

from __future__ import annotations

from typing import NamedTuple

from PySide6.QtWidgets import QHBoxLayout, QLabel, QProgressBar, QWidget

from ui import text_roles, theme
from widgets.plate_progress import PlateProgress, scaled_px, canon_well

# Pixel geometry for this module's controls. Named rather than written
# inline so the number is stated once and a reader can see what it sizes
# (ARCHITECTURE §8: never hardcode a pixel size at a call site).
_BAR_W = 86
_BAR_H = 6
_CNT_W = 40
_NM_W = 74
#: Gap between a stage row's name, bar and count. Off the 4-px scale on purpose,
#: like the 6 px in ``plate_progress``: these rows are a fixed-width rail whose
#: density decides how many fit, so rounding to a scale step is a design
#: decision rather than a lint fix. Named so the number is stated once.
_STAGE_ROW_SPACING_PX = 7


class _StageRow(NamedTuple):
    """One row of the stage rail: the stage's name, its bar, and its ``done/total`` count.

    No coloured dot. A stage dot used to be painted from the plate's state
    palette (complete, active, started, pending), so the same colours meant
    two things a few pixels apart: a stage dot turned the "complete" green
    when the Process stage finished while every processed well sat in the
    "on server" blue. The bar and the count already say how far a stage is,
    and the bold name says which one is running."""

    name: QLabel
    bar: QProgressBar
    count: QLabel

# Per-well transfer directions, as they arrive on a ``well_xfer`` event.
_XFER_UP = "up"
_XFER_DOWN = "down"

# Per-well completed milestones. Stages are tracked INDEPENDENTLY (not as a
# single "furthest" rank) because the order differs local vs remote: on a remote
# run the auto-threshold pass runs on the server *before* the local download, so
# "threshold" must not imply "download" (that made the Download count hit N/N
# before any file was fetched).
_LABELS = {"group": "ready", "upload": "uploaded", "active": "processing",
           "process": "processed", "track": "tracked", "download": "fetched locally",
           "threshold": "thresholded", "error": "failed"}
_STAGE_KEYS = ("group", "upload", "active", "process", "track", "threshold", "download")

# Rail rows in the order they actually happen. Remote: the server thresholds
# before the client downloads, so Download is the LAST (terminal, local) step.
_RAIL_LOCAL = [("group", "Ready"), ("process", "Process"), ("threshold", "Threshold")]
_RAIL_REMOTE = [("group", "Ready"), ("upload", "Upload"), ("process", "Process"),
                ("threshold", "Threshold"), ("download", "Download")]
# The row a run with tracking on gains, directly after Process. Tracking is not in ``_COMPUTED_STAGES`` (reaching it
# does not settle the dial: the well's ``— done.`` still follows) and not in the host's stage phases (it overlaps the
# wells still being processed). While a well is in the step its dial follows the fields linked (``_well_fraction``).
_RAIL_TRACK = ("track", "Tracking")

# Reaching one of these means the well's FOV-groups are all measured, so as far
# as *computing* goes its dial is full. ``group`` and ``upload`` deliberately
# are not here: a remote well reaches both before any of its images have been
# looked at. Reaching one of these does not settle the dial on its own either —
# a well that has computed still has its output to fetch, and while that fetch
# is in flight the dial shows the fetch.
_COMPUTED_STAGES = ("process", "threshold", "download")

# What a well's hover text says when its end-of-run re-anchoring left it as it
# was, keyed by the outcome that did it.
_REANCHOR_LEFT_AS_IT_WAS = {
    "failed": "re-anchoring failed; its unaddressed timepoints stay unaddressed",
    "unchanged": "re-anchoring placed none of its unaddressed timepoints; the result here stands",
    "unfinished": "the run ended before its re-anchoring did; its unaddressed timepoints stay unaddressed",
}

#: A well with a problem — it failed, or it finished with less output than it
#: had input (FOV-groups failed or never attempted, timepoints without rows,
#: nothing measured at all), or the run ended under it — is white, and its
#: glyph says which problem: a red ✕ for failed, a dark "!" for partial or
#: unfinished. One fill for every well that needs a look, which no other state
#: takes, and a glyph to tell the two apart. Failed used to have a red fill of
#: its own, which a red/green deficient viewer saw as the same muted tone as
#: the run's other wells, set apart by nothing but its ✕.
#: The glyph a partial or unfinished well carries, beside the failed ✕.
_PARTIAL_GLYPH = "!"
_FAILED_GLYPH = "✕"
#: The glyph of a well that was measured and not tracked (``set_well_not_tracked_because``). The well keeps the fill its
#: lifecycle gives it, because its numbers are whole; only the mark and the hover text say it was not tracked.
_NOT_TRACKED_GLYPH = "∅"
#: What a well's hover text says when the run ended while it was still going.
_UNFINISHED_NOTE = "the run ended before this well finished; it has no complete output"


class RunDashboard(PlateProgress):
    """At-a-glance per-well run view. Driven entirely by the host."""

    def __init__(self, parent: QWidget | None = None, *, title: str = "Run progress") -> None:
        self._remote = False
        self._total = 0
        # Per-stage overrides for the rail's denominator. A remote run's stages
        # do not all count the same population: Group sees every well on the
        # plate, while Upload/Process/Threshold only ever see the subset the
        # incremental split decided to send. One shared total made every row
        # divide by whichever population happened to set it last, which is how
        # the rail came to read "Group 40/6" and "Download 34/6" — numerators
        # counting the plate against a denominator counting the run.
        self._stage_totals: dict[str, int] = {}
        self._done: dict[str, set] = {}          # stage -> set of wells completed
        self._active: set = set()                # wells currently processing
        self._errored: set = set()
        self._fov: dict[str, tuple] = {}         # well -> (done, total) FOV-groups
        self._fov_unit: dict[str, str] = {}      # well -> "FOV" or "step": what _fov counts
        # well -> (timepoint, done, total): the nanowells segmented so far in the
        # step a nanowell well is in, which fills its dial within that step.
        self._sites: dict[str, tuple] = {}
        # well -> (direction, fraction) for a transfer in flight right now.
        # Entries are added when a transfer starts and dropped when it reaches
        # 1.0, so membership *is* "this well is moving bytes at the moment".
        self._xfer: dict[str, tuple] = {}
        # A nanowell well the end-of-run re-anchoring is re-running, after it
        # finished: well -> the timepoints it names. Then, on a remote run, one
        # re-anchored on the server whose output has not been pulled again.
        # Both outrank every stage the well reached before: its data on disk is
        # about to be replaced, and a well shown "downloaded" meanwhile looked
        # exactly like one that was done (``set_well_reanchor``).
        self._reanchoring: dict[str, str] = {}
        self._refetch: set = set()
        # well -> why its re-anchoring left it as it was (failed, placed nothing,
        # did not finish) or why its new output is not here (a short pull), for
        # its hover text.
        self._reanchor_note: dict[str, str] = {}
        # Wells a batch left to the run's final re-anchoring pass, not yet re-run.
        self._held: set = set()
        # well -> what its output is missing, in the pipeline's own words
        # (``set_well_partial``); and wells the run ended under, unfinished.
        self._partial: dict[str, list[str]] = {}
        self._unfinished: set = set()
        # Whether the run tracks cells (a Tracking row on the rail), and well -> (field, fields) the tracking step
        # is on, for its hover text until the well's ``track`` stage arrives.
        self._tracking = False
        self._tracking_field: dict[str, tuple] = {}
        # well -> how many fields the tracking step ran over when none came out tracked.
        self._untracked: dict[str, int] = {}
        # well -> why it was measured and not tracked, in the launcher's own words (``set_well_not_tracked_because``).
        self._not_tracked: dict[str, str] = {}
        self._active_stage = ""
        # Plate-wide transfer, as a fraction, while one is in flight — None
        # when there is not one. State rather than a formatted string because
        # two different objects drive this dashboard (analyze.tab handles the
        # runner's own events, analyze.progress the pipeline's), and a label
        # that one of them writes and neither retracts is exactly how it came
        # to sit on "Transferring… 92%" for the whole compute phase.
        self._transfer: float | None = None
        self._transfer_direction = _XFER_UP
        self._rail: dict[str, _StageRow] = {}
        super().__init__(title, parent)
        self.setObjectName("RunDashboard")

    # ── host-facing API ─────────────────────────────────────────────────────
    def reset(self, *, remote: bool = False, total: int = 0, tracking: bool = False) -> None:
        # Inherited from PlateProgress along with the outcome setters:
        # without this a finished run's terminal state would survive into
        # the next one.
        self.clear_outcome()
        self._remote = remote
        self._total = total
        self._stage_totals = {}
        self._done = {}
        self._active = set()
        self._errored = set()
        self._fov = {}
        self._fov_unit = {}
        self._sites = {}
        self._xfer = {}
        self._reanchoring = {}
        self._refetch = set()
        self._reanchor_note = {}
        self._held = set()
        self._partial = {}
        self._unfinished = set()
        self._tracking = tracking
        self._tracking_field = {}
        self._untracked = {}
        self._not_tracked = {}
        self._active_stage = ""
        self._transfer = None
        self._transfer_direction = _XFER_UP
        self._bar.setRange(0, 100); self._bar.setValue(0)
        self._plate.clearWellColors()
        self._plate.clearWellMarkers()
        self.clear_well_fractions()
        self._plate.setEnabledWells(None)
        self._build_rail(); self._build_legend()
        self._headline.setText("Preparing…")
        self.set_eta(""); self._status.setText("")

    def set_transfer(self, pct: float | None, direction: str = _XFER_UP) -> None:
        """Show (or clear) the plate-wide transfer percentage on the status line.

        ``None`` ends the transfer. Callers do not have to know whether rsync's
        last tick happened to be 100% — whoever observes the run moving on says
        so, and the label goes with it.

        *direction* says which transfer it is, and the label says it in words:
        ``Uploading… 42%`` is the upload's bytes, ``Downloading… 42%`` the share
        of the run's wells fetched back. Both used to read "Transferring…", fed
        by the uploader and the Fetcher alike, so the figure on screen could be
        either and a reader could not tell a stalled upload from a slow fetch
        (tracker D5).
        """
        if pct is None:
            if self._transfer is None:
                return
            self._transfer = None
            self.set_status("")
            return
        self._transfer = max(0.0, min(1.0, float(pct)))
        self._transfer_direction = direction
        verb = "Downloading" if direction == _XFER_DOWN else "Uploading"
        self.set_status(f"{verb}… {int(self._transfer * 100)}%")

    def end_transfer(self, direction: str) -> None:
        """A transfer in *direction* is over: retract its label, and only its."""
        if self._transfer is not None and self._transfer_direction == direction:
            self.set_transfer(None)

    def transfer(self) -> float | None:
        return self._transfer

    def status_text(self) -> str:
        """What the status line says now, for a writer that retracts only its own text."""
        return self._status.text()

    def set_total(self, total: int) -> None:
        self._total = int(total)
        self._refresh_rail()

    def set_stage_total(self, stage: str, total: int) -> None:
        """Give one rail row its own denominator, overriding :attr:`_total`.

        For the stages whose population differs from the run's: on a remote run
        Group counts every well the plate holds, while the stages after the
        upload split only ever see the wells actually sent.
        """
        if stage in _STAGE_KEYS:
            self._stage_totals[stage] = int(total)
            self._refresh_rail()

    def _stage_total(self, stage: str) -> int:
        return self._stage_totals.get(stage, self._total)

    def stage_progress(self, stage: str) -> tuple[int, int]:
        """``(done, total)`` for one rail row — the numbers the rail draws.

        For a host that names a stage in the headline as well: the rail is
        collapsible, so the headline is sometimes the only place those counts
        are visible, and reading them from here is what stops the two saying
        different things about the same stage.
        """
        return self._count(stage), self._stage_total(stage)

    def set_well_stage(self, well_id: str, stage: str) -> None:
        """Record that *well_id* reached *stage* (the main driver). Each stage is
        tracked independently — reaching one does not imply any other."""
        w = canon_well(well_id)
        if not w or stage not in _STAGE_KEYS and stage != "error":
            return
        if stage in ("process", "error"):
            # The well is over: a field the step was last heard on is not one it is still on (it died mid-well).
            self._tracking_field.pop(w, None)
        if stage == "error":
            self._errored.add(w)
            self._active.discard(w)
        elif stage == "active":
            if w not in self._errored:
                self._active.add(w)
                self._unfinished.discard(w)
        else:
            if stage == "download" and w not in self._reanchoring:
                # A fetch after the re-run ended — the end-of-run retry of a
                # well whose first download failed — brought the re-anchored
                # output, so nothing is owed any more.
                self._refetch.discard(w)
            self._done.setdefault(stage, set()).add(w)
            self._active.discard(w)
            if stage == "download":
                # The well is fetched, so the frozen download ring has done its
                # job. Both _well_color and _well_fraction already ignore a
                # transfer once this stage is set; dropping it keeps the dict
                # from carrying an entry that can no longer be read.
                self._xfer.pop(w, None)
        # Only the error and partial marks survive. A computing well used to
        # carry a ⚙, which sat in the middle of what is now its dial — the fill
        # and the colour already say it is working, and the glyph only hid them.
        self._repaint(w)
        self._refresh_rail()

    def set_well_tracking(self, well_id: str, field: int, fields: int) -> None:
        """Record that the tracking step is on field *field* of *fields* of *well_id*.

        The step prints the line as field *field* starts, so ``field - 1`` fields are linked. Tracking runs inside the
        well's task once all its fields are measured, which left the dial full and still for however long linking took
        (minutes a field on a dense movie): the well looked stuck. The dial now follows the fields linked, as it follows
        the fields measured while computing, until the well's ``track`` stage arrives; the hover text names the field.
        """
        w = canon_well(well_id)
        if not w:
            return
        self._tracking_field[w] = (int(field), int(fields))
        self._repaint(w)

    def set_well_not_tracked(self, well_id: str, fields: int) -> None:
        """Record that the tracking step finished *well_id* with none of its *fields* tracked."""
        w = canon_well(well_id)
        if w:
            self._tracking_field.pop(w, None)
            self._untracked[w] = int(fields)
            self._repaint(w)

    def set_well_not_tracked_because(self, well_id: str, why: str) -> None:
        """Mark *well_id* as measured and not tracked, and say why.

        Driven by the two lines the launcher prints when a tracked run does not track a well: the step failed, or the
        host's tracking environment is not ready. Both come *before* the well's ``— done.``, which repaints the well
        and must not clear this: the mark is state read by ``_glyph`` and the tooltip, not a one-off push. The fill is
        unchanged (the well's numbers are whole, and the lifecycle colour still says where its data is); the plate
        gets the ``∅`` glyph, the legend a row for it, and the hover text the reason.
        """
        w = canon_well(well_id)
        if not w:
            return
        self._not_tracked[w] = str(why)
        self._tracking_field.pop(w, None)
        self._repaint(w)

    def set_well_partial(self, well_id: str, why: str) -> None:
        """Record that *well_id*'s output is short of its input, and why.

        Driven by the pipeline's own per-well markers (``PARTIAL``, ``NOT
        ATTEMPTED``, a storage failure, "no records produced", "no image groups
        found", a nanowell well's "N without rows", a well whose Z stacks were
        read at plane 1 only), every one of which arrives
        *before* the well's "— done.". That line still fires, because the well
        wrote a CSV and an out.zip from what it had, and on its own it painted
        the well exactly like a whole one. From here the well carries the
        partial glyph, and once it has computed it takes the partial colour in
        place of the finished one; its hover text names each shortfall.
        """
        w = canon_well(well_id)
        if not w:
            return
        reasons = self._partial.setdefault(w, [])
        if why and why not in reasons:
            reasons.append(why)
        self._repaint(w)

    def set_well_not_started(self, well_id: str) -> None:
        """A suspend reached *well_id* before it did any work: it is not
        computing, and it has nothing to show, so it goes back to waiting."""
        w = canon_well(well_id)
        if not w:
            return
        self._active.discard(w)
        self._fov.pop(w, None)
        self._sites.pop(w, None)
        self._repaint(w)
        self._refresh_rail()

    def finish_run(self) -> None:
        """The run is over, however it ended: settle every well still in flight.

        A well still "processing" when the run ends never finished — the run
        crashed, was stopped, lost its connection or was killed under it — and
        leaving it amber said it was still being worked on, on a plate whose
        run had ended. It becomes *unfinished*: the partial colour and glyph,
        its dial left where it got to, and hover text saying the run ended
        before it did. A transfer still recorded as in flight is dropped for
        the same reason, so the well is described by the stages it reached.
        Also clears the status and ETA, which describe a run in progress.
        """
        for w in list(self._active):
            self._active.discard(w)
            self._unfinished.add(w)
            self._repaint(w)
        for w in list(self._xfer):
            self._xfer.pop(w, None)
            self._repaint(w)
        self._on_outcome_changed()
        self.set_transfer(None)
        self.set_status("")
        self.set_eta("")

    def partial_count(self) -> int:
        """Wells that finished with less output than input, or never finished."""
        return len((set(self._partial) | self._unfinished) - self._errored)

    def untracked_count(self) -> int:
        """Wells that were measured and not tracked: the step could not run for them, or it ran and tracked none of
        their fields. A well with some fields tracked is not counted, and a failed well is counted as failed only."""
        return len((set(self._not_tracked) | set(self._untracked)) - self._errored)

    def _repaint(self, w: str) -> None:
        """Push one well's colour, dial and glyph to the plate — all three,
        every time, so no state change can update one and leave the others."""
        self._plate.setWellColor(w, self._well_color(w))
        self.set_well_fraction(w, self._well_fraction(w))
        glyph = self._glyph(w)
        self._plate.setWellMarker(w, glyph, theme.Colors.run_failed_mark if glyph == _FAILED_GLYPH else None)

    def _glyph(self, w: str) -> str | None:
        if w in self._errored:
            return _FAILED_GLYPH
        if w in self._partial or w in self._unfinished:
            return _PARTIAL_GLYPH
        if w in self._not_tracked:
            return _NOT_TRACKED_GLYPH
        return None

    def _is_partial(self, w: str) -> bool:
        """Whether the well is to be *painted* partial: short of its input and
        finished computing (a partial well still computing is computing), or
        left unfinished by the end of the run."""
        if w in self._unfinished:
            return True
        return w in self._partial and any(self._has(s, w) for s in _COMPUTED_STAGES)

    def set_well_fov(self, well_id: str, done: int, total: int, *, unit: str = "FOV") -> None:
        """Per-well sub-progress for the well(s) currently computing: FOV·timepoint
        groups (one group = one FOV × timepoint), or for a nanowell well its
        steps (``unit="step"``: each timepoint located, then measured). A step
        completed ends whatever nanowell count was filling it."""
        w = canon_well(well_id)
        if not w:
            return
        if self._fov.get(w, (None,))[0] != int(done):
            self._sites.pop(w, None)
        self._fov[w] = (int(done), int(total))
        self._fov_unit[w] = unit
        self.set_well_fraction(w, self._well_fraction(w))

    def set_well_sites(self, well_id: str, timepoint: str, done: int, total: int) -> None:
        """How many of the nanowells of the timepoint a nanowell well is
        measuring are segmented so far. It fills the dial within the current
        step — a measure step is most of a nanowell well's time, and without it
        the dial sat still for the whole of one — and its hover text names the
        count."""
        w = canon_well(well_id)
        if not w or int(total) <= 0:
            return
        self._sites[w] = (str(timepoint), int(done), int(total))
        self.set_well_fraction(w, self._well_fraction(w))

    def set_well_reanchor(self, well_id: str, what: str, timepoints: str = "") -> None:
        """A finished nanowell well that the end-of-run re-anchoring runs again.

        *what* is ``"start"`` (with the *timepoints* it re-runs), ``"done"`` (a
        timepoint was placed, so a remote well is pulled again), ``"unchanged"``
        (none was), ``"failed"``, ``"fetched"`` (the second pull landed) or
        ``"short"`` (it did not all arrive). From the start until it is done —
        and, on a remote run, until its output is pulled again — the well is
        shown computing, then on the server, not in the state it had reached:
        its tables are being rewritten, and a well painted "downloaded"
        meanwhile was indistinguishable from a finished one while the log
        counted its nanowells again. A re-run that placed nothing or failed
        leaves the well as it was, and a short second pull leaves it on the
        server; the hover text says which.
        """
        w = canon_well(well_id)
        if not w:
            return
        if what == "held":
            # Its results are here and stand; its unaddressed timepoints wait for the last batch.
            self._held.add(w)
            waiting = timepoints or "its unaddressed timepoints"
            self._reanchor_note[w] = f"held for the end-of-run re-anchoring: {waiting} re-run once the last batch is done"
        elif what == "unplaced":
            # The pass found no anchor for this timepoint from the plate; it says why, per timepoint.
            self._held.discard(w)
            earlier = self._reanchor_note.get(w, "") if w not in self._reanchoring else ""
            prefix = earlier + "; " if earlier.startswith("re-anchoring could not place") else ""
            self._reanchor_note[w] = (prefix or "re-anchoring could not place ") + timepoints
        elif what == "start":
            self._held.discard(w)
            self._reanchoring[w] = timepoints
            self._reanchor_note.pop(w, None)
            self._fov.pop(w, None)          # the re-run reports its own steps
            self._sites.pop(w, None)
        elif what == "done":
            if self._reanchoring.pop(w, None) is not None and self._remote:
                self._refetch.add(w)
        elif what in _REANCHOR_LEFT_AS_IT_WAS:
            self._reanchoring.pop(w, None)
            self._reanchor_note[w] = _REANCHOR_LEFT_AS_IT_WAS[what]
        elif what == "fetched":
            self._refetch.discard(w)
            self._reanchor_note.pop(w, None)
        elif what == "short":
            self._reanchor_note[w] = ("its re-anchored output did not all arrive; the copy here predates "
                                      "the re-anchoring, and the remote keeps the new one")
        else:
            return
        self._repaint(w)

    def set_well_transfer(self, well_id: str, direction: str,
                          fraction: float) -> None:
        """Per-well upload (``"up"``) or download (``"down"``) progress, 0..1.

        **Repaints the well as well as filling its dial.** A transfer changes
        which state the well is in, and :meth:`_well_color` says so — a download
        is painted in the colour it is travelling *toward*. Pushing only the
        fraction left that colour computed and discarded, so a downloading well
        kept the blue of the last stage change and filled blue-into-blue: the
        arrival, the one thing the colour exists to show, never happened on
        screen. Every write here goes through both calls for that reason.

        An **upload** reaching 1.0 ends the transfer: the entry is dropped and
        the well goes back to being described by the stages it has reached. A
        well is marked ``upload`` as rsync *starts* sending it, so holding the
        dial full afterwards would claim progress for a well that has not begun
        computing.

        A **download** reaching 1.0 does not end anything, because the well's
        zip is only the first of two transfers — its CSVs follow, and only when
        both have landed is the well fetched. The closing 1.0 is *ignored*: the
        ring freezes at the last fraction actually measured, so the well stays
        green and visibly short of full through the CSV pull, and only
        :meth:`set_well_stage` marking it ``download`` fills it. Two rejected
        alternatives, for the record — dropping the entry returned the well to a
        *full ring in the computed blue*, indistinguishable from one that had
        not started downloading (the reported bug), and storing the 1.0 fills
        the ring green, indistinguishable from one already fetched. A frozen
        near-full ring is the only rendering that is true of both halves.

        The freeze needs a fraction to freeze *at*, so a closing 1.0 with no
        prior tick creates nothing: a well whose size probe failed never had a
        dial, and inventing one at the end would report progress never measured.
        """
        w = canon_well(well_id)
        if not w or direction not in (_XFER_UP, _XFER_DOWN):
            return
        frac = max(0.0, min(1.0, float(fraction)))
        if frac >= 1.0:
            if direction == _XFER_UP:
                self._xfer.pop(w, None)
            # else: a finished download holds its last measured fraction.
        else:
            self._xfer[w] = (direction, frac)
        self._repaint(w)

    def _well_fraction(self, well: str) -> float | None:
        """How far through its current stage this well is, for the plate's dial.

        The hue says which stage the well is in; it cannot say how far through
        that stage it is, so a well on its first FOV-group and one on its last
        looked identical for however long the well took — which on a timelapse
        plate is most of the run. The dial answers that, and it answers it for
        whichever stage the well is actually inside:

        * a transfer in flight (``well_xfer``) — bytes sent of the well's input
          zip while it uploads, bytes landed of its output zip while it
          downloads. A download outranks everything else the well has done,
          because a well being fetched has by definition already computed;
        * computing (``well_fov``) — FOV-groups measured out of the well's
          total, which the pipeline has always reported;
        * anything else it has reached — full once computed, empty once it has
          entered a stage without finishing any of it.

        An earlier version treated *any* completed stage as done, which on a
        remote run is wrong for every well on the plate: each one reaches
        ``upload`` long before it computes, so every well showed a full dial
        from the moment its zip landed and the feature did nothing precisely
        where the wait is longest. Rendering the dashboard is what caught it —
        the unit tests drove ``active``/``process`` directly and never sent an
        ``upload``, so they all passed.

        ``None`` means no dial at all, and covers exactly two cases: a well
        that has not started (nothing but grouping done, or not even that), and
        one that errored — a partial ring beside the ✕ would suggest it is
        still going.
        """
        if well in self._errored:
            return None
        if well in self._reanchoring:
            # Its own steps and nanowells, as any computing well's — not the
            # full dial of the stages it had reached before the re-run.
            done, total = self._fov.get(well, (0, 0))
            if total <= 0:
                return 0.0
            _tp, seg, of = self._sites.get(well, ("", 0, 1))
            return max(0.0, min(1.0, (done + seg / of) / total))
        if well in self._refetch:
            return 1.0                      # computed again, on the server
        xfer = self._xfer.get(well)
        if xfer is not None:
            direction, frac = xfer
            # A download in flight describes the well better than any earlier
            # stage does: the compute is over, and the fetch is the wait.
            if direction == _XFER_DOWN and not self._has("download", well):
                return frac
            # An upload only speaks for a well that has not moved past it.
            if (direction == _XFER_UP and well not in self._active
                    and not any(self._has(s, well) for s in _COMPUTED_STAGES)):
                return frac
        tracking = self._tracking_field.get(well)
        if tracking is not None and well in self._active:
            # In the tracking step: fields linked of the well's fields. The line names the field starting, so the
            # fields before it are the ones done. Every stage ``set_well_stage`` records, ``track`` and ``process``
            # included, takes the well out of ``_active``, so a well past the step falls through to its full dial, as
            # does one whose step ended with none tracked (``set_well_not_tracked`` drops the entry). A step never
            # prints a field line for a well of no fields; the guard only keeps a malformed line from dividing by zero.
            field, fields = tracking
            return max(0.0, min(1.0, (field - 1) / fields)) if fields > 0 else 0.0
        if any(well in self._done.get(stage, ()) for stage in _COMPUTED_STAGES):
            # Full regardless of the last FOV count. A well that finished with
            # some groups failed stops at, say, 3/12, and leaving the dial
            # there would read as still-running forever — the shortfall is
            # reported as a partial well elsewhere, which is where it belongs.
            return 1.0
        done, total = self._fov.get(well, (0, 0))
        if total > 0:
            _tp, seg, of = self._sites.get(well, ("", 0, 1))
            return max(0.0, min(1.0, (done + seg / of) / total))
        # Computing, with no group finished yet: an empty dial, not a plain
        # disc. Drawing it as a solid well made the part of the plate that is
        # actively being worked on say nothing about how far in it was.
        if well in self._active:
            return 0.0
        # Uploaded and waiting its turn: a *full* dial. Its archive is on the
        # remote in full, and the dial has just spent the whole upload filling
        # with the bytes sent — ``set_well_transfer`` drops the transfer entry
        # at 1.0, so returning 0.0 here emptied the well at the exact instant
        # the upload completed, which reads as the transfer undoing itself.
        # What the well is waiting for is its turn, not more transfer.
        #
        # A full dial therefore means "uploaded" or "computed" depending on the
        # well's colour, which is the accepted cost of never running backwards.
        if self._has("upload", well):
            return 1.0
        return None

    def set_active_stage(self, name: str) -> None:
        """Highlight the rail row for the coarse phase the run is in."""
        key = "threshold" if name == "finalize" else name
        if key == self._active_stage:
            return
        self._active_stage = key
        self._refresh_rail()

    # ── internals ───────────────────────────────────────────────────────────
    def _has(self, stage: str, w: str) -> bool:
        return w in self._done.get(stage, ())

    def _well_color(self, w: str) -> str | None:
        """Plate colour for a well, honouring the remote vs local lifecycle.

        Green means "done with the data on your machine": for a remote run that
        is the *download*, not the (server-side) threshold; for a local run it is
        the threshold. Blue is "computed but the data isn't local yet"."""
        if w in self._errored:
            return theme.Colors.run_problem
        if w in self._reanchoring:
            return theme.Colors.run_processing                       # computing again
        if w in self._refetch:
            return theme.Colors.run_on_server                     # re-anchored on the server, not pulled again yet
        if self._is_partial(w) and not (self._remote and w in self._xfer):
            # Finished short of its input, or left unfinished — painted so,
            # never in the colour a whole well takes. A download in flight
            # still shows the download, which is what the well is doing.
            return theme.Colors.run_problem
        if self._remote:
            # A transfer in flight is painted in the colour of the state it is
            # travelling TOWARD, not the one the well is leaving. The dial fills
            # from a light tint of its colour to the full one, so painting a
            # download in the "on server" blue it is leaving made the well fill
            # blue-into-blue — light meaning "not yet", against a plate where
            # light is how an unstarted dial looks. It also left no moment at
            # which the well simply *was* blue: it went dark blue, then pale
            # blue, then green. Now it holds blue while it waits on the server
            # and fills green as it lands, so the colour change is the arrival.
            xfer = self._xfer.get(w)
            if xfer is not None and not self._has("download", w):
                direction, _frac = xfer
                if direction == _XFER_DOWN:
                    return theme.Colors.run_done           # filling toward local
                if direction == _XFER_UP and w not in self._active:
                    return theme.Colors.run_uploaded           # filling toward the remote
            if self._has("download", w):
                return theme.Colors.run_done               # fetched locally — done
            if self._has("process", w) or self._has("threshold", w):
                return theme.Colors.run_on_server                # computed on server, awaiting fetch
            if w in self._active:
                return theme.Colors.run_processing                   # computing right now
            if self._has("upload", w):
                # On the remote, waiting its turn. Not the computing amber: a
                # plate mid-run would then be a solid block of one colour that
                # said nothing about which wells were actually being worked on.
                # ``run_uploaded`` is a pale lavender beside the deep
                # ``run_on_server`` blue: both mean "it is over there", so the
                # pair reads as one family, and they differ in lightness so
                # the two stay apart under protanopia, where their hues merge.
                return theme.Colors.run_uploaded
            if self._has("group", w):
                return theme.Colors.run_pending             # grouped, queued for processing
            return None
        # local
        if self._has("threshold", w):
            return theme.Colors.run_done
        if self._has("process", w):
            return theme.Colors.run_on_server
        if w in self._active:
            return theme.Colors.run_processing                       # actively computing
        if self._has("group", w):
            return theme.Colors.run_pending                 # grouped, queued for processing
        return None

    def _count(self, stage: str) -> int:
        """Wells that reached *stage* — not counting, for the stages after
        computing, a well being re-anchored (it is computing again) or, for the
        download, one whose re-anchored output is not here yet. The rail used to
        read "Download N/N" over a plate showing those wells amber and blue."""
        wells = self._done.get(stage, set())
        if stage in _COMPUTED_STAGES:
            wells = wells - set(self._reanchoring)
        if stage == "download":
            wells = wells - self._refetch
        return len(wells)

    def _on_outcome_changed(self) -> None:
        """The run ended — finished, failed or stopped. A well still being
        re-anchored never finished it, so it goes back to what it was and says
        so, instead of staying amber "processing again" on a run that is over."""
        for w in [*self._reanchoring, *self._held]:
            self._reanchoring.pop(w, None)
            self._held.discard(w)
            self._reanchor_note[w] = _REANCHOR_LEFT_AS_IT_WAS["unfinished"]
            self._repaint(w)
        self._refresh_rail()

    def setRailBeside(self, beside: bool) -> None:
        for row in getattr(self, "_rail", {}).values():
            row.bar.setVisible(not beside)
        super().setRailBeside(beside)

    def _build_rail(self) -> None:
        self._clear(self._rail_lay)
        self._rail = {}
        head = QLabel("STAGES", self._rail_host)
        head.setObjectName("StageRailHead")
        head.setVisible(not self.isStacked())
        head.setProperty("textRole", "eyebrow")
        self._rail_lay.addWidget(head)
        for key, label in self._rail_rows():
            row_w = QWidget(self._rail_host)
            row = QHBoxLayout(row_w); row.setContentsMargins(0, 0, 0, 0)
            row.setSpacing(_STAGE_ROW_SPACING_PX)
            nm = text_roles.body(label, row_w); nm.setFixedWidth(scaled_px(_NM_W))
            row.addWidget(nm)
            bar = QProgressBar(row_w)
            bar.setRange(0, max(1, self._total)); bar.setValue(0)
            bar.setTextVisible(False); bar.setFixedSize(scaled_px(_BAR_W), _BAR_H)
            # Beside the plate (phone layout sideways) the bar goes: the count
            # says the same, and the plate needs the width.
            bar.setVisible(not self.isRailBeside())
            row.addWidget(bar)
            cnt = QLabel("0/0", row_w); cnt.setFixedWidth(scaled_px(_CNT_W))
            cnt.setProperty("textRole", "label")
            row.addWidget(cnt)
            row.addStretch(1)
            self._rail_lay.addWidget(row_w)
            self._rail[key] = _StageRow(nm, bar, cnt)
        self._rail_lay.addStretch(1)
        self._refresh_rail()

    def _rail_rows(self) -> list[tuple[str, str]]:
        """The rail's rows for this run: Ready to Threshold, with Tracking after Process when the run tracks cells."""
        rows = list(_RAIL_REMOTE if self._remote else _RAIL_LOCAL)
        if self._tracking:
            at = [key for key, _label in rows].index("process") + 1
            rows.insert(at, _RAIL_TRACK)
        return rows

    def _refresh_rail(self) -> None:
        for key, label in self._rail_rows():
            widgets = self._rail.get(key)
            if not widgets:
                continue
            nm, bar, cnt = widgets
            done = self._count(key)
            stage_total = self._stage_total(key)
            bar.setRange(0, max(1, stage_total)); bar.setValue(done)
            cnt.setText(f"{done}/{stage_total}")
            active = key == self._active_stage
            text_roles.set_selected(nm, active)

    def _legend_items(self):
        """The only legend here whose rows are decided at run time: a remote
        run gains an Upload stage and renames the two that follow it, since
        "processed" happens on the server and "complete" means fetched back."""
        # Sentence case: each row is a label of its own (ARCHITECTURE.md §8, *Seven rules*, rule 7).
        items = [(theme.Colors.run_pending, "Pending")]
        if self._remote:
            items.append((theme.Colors.run_uploaded, "Uploaded"))
        items.append((theme.Colors.run_processing, "Processing"))
        items.append((theme.Colors.run_on_server, "On server" if self._remote else "Processed"))
        items.append((theme.Colors.run_done, "Downloaded" if self._remote else "Complete"))
        items.append((theme.Colors.run_problem, "Partial / unfinished", _PARTIAL_GLYPH, None))
        items.append((theme.Colors.run_problem, "Failed", _FAILED_GLYPH, theme.Colors.run_failed_mark))
        if self._tracking:
            items.append((theme.Colors.run_done, "Measured, not tracked", _NOT_TRACKED_GLYPH, None))
        return "Wells", items

    def _detail(self, w: str) -> str:
        """The numbers behind a well's dial, for its hover text.

        The dial is a proportion, and a proportion cannot be counted off a
        circle — this is where the counts live now that the per-well progress
        bars beneath the plate are gone.
        """
        if w in self._reanchoring:
            done, total = self._fov.get(w, (0, 0))
            sites = self._sites.get(w)
            count = (f", {sites[0]}: {sites[1]}/{sites[2]} nanowells segmented" if sites is not None
                     else (f", step {done}/{total}" if total else ""))
            return (f" — re-anchoring {self._reanchoring[w] or 'its unaddressed timepoints'} "
                    f"from the plate's other wells{count}")
        if w in self._reanchor_note:
            return f" — {self._reanchor_note[w]}"
        if w in self._refetch:
            return (" — re-anchored on the server; its output is downloaded again when its batch or the "
                    "run ends")
        xfer = self._xfer.get(w)
        if xfer is not None:
            direction, frac = xfer
            verb = "uploading" if direction == _XFER_UP else "downloading"
            return f" — {verb} {int(round(frac * 100))}%"
        if w in self._untracked:
            return f" — not tracked (0 of {self._untracked[w]} fields)"
        tracking = self._tracking_field.get(w)
        if tracking is not None and not self._has("track", w):
            return f" — tracking field {tracking[0]}/{tracking[1]}"
        done, total = self._fov.get(w, (0, 0))
        if total > 0 and not any(self._has(s, w) for s in _COMPUTED_STAGES):
            sites = self._sites.get(w)
            if sites is not None:
                return f" — step {done + 1}/{total}, {sites[0]}: {sites[1]}/{sites[2]} nanowells segmented"
            return f" — {self._fov_unit.get(w, 'FOV')} {done}/{total}"
        return ""

    def _well_tooltip(self, well_id: str) -> str:
        w = canon_well(well_id)
        if w in self._errored:
            state = "failed"
        elif w in self._reanchoring:
            state = "processing again"
        elif w in self._refetch:
            state = "on server"
        elif self._remote and self._has("download", w):
            state = "fetched locally"
        elif self._has("threshold", w):
            state = "thresholded" + ("" if self._remote else " — complete")
        elif self._has("process", w):
            state = "processed"
        elif w in self._active:
            state = "processing"
        elif self._has("upload", w):
            state = "uploaded"
        elif self._has("group", w):
            state = "grouped"
        else:
            state = "pending"
        if w in self._errored:
            return f"{w or well_id}: {state}"
        not_tracked = f" — not tracked: {self._not_tracked[w]}" if w in self._not_tracked else ""
        if w in self._unfinished:
            done, total = self._fov.get(w, (0, 0))
            got = f" ({self._fov_unit.get(w, 'FOV')} {done}/{total} reached)" if total else ""
            return f"{w}: unfinished — {_UNFINISHED_NOTE}{got}{not_tracked}"
        if self._is_partial(w):
            # Where the well is, then what its output is missing — every
            # shortfall the pipeline named, in its own words.
            where = "" if not self._remote else (", fetched locally" if self._has("download", w) else ", on server")
            return f"{w}: partial{where} — {'; '.join(self._partial[w])}{not_tracked}"
        missing = f" — {'; '.join(self._partial[w])}" if w in self._partial else ""
        return f"{w or well_id}: {state}{self._detail(w)}{missing}{not_tracked}"
