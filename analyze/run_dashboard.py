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
:meth:`set_active_stage`, and the headline/eta/status setters. What each well
has done, and what that says about it, is ``analyze/domain/run_wells.py``
(Qt-free); this module turns it into colours, dials and a rail.

Built on :class:`~widgets.plate_progress.PlateProgress`, which owns the
header/headline/overall-bar/plate chrome shared with
:class:`~datasets.concatenate.dashboard.ConcatDashboard` and draws the legend
from the rows a subclass names; this class supplies only the stage rail,
Analyze's well colours and the legend rows the run's kind implies.
"""

from __future__ import annotations

from typing import NamedTuple

from PySide6.QtWidgets import QHBoxLayout, QLabel, QProgressBar, QWidget

from analyze.domain.run_wells import (
    FAILED_GLYPH, NOT_TRACKED_GLYPH, PARTIAL_GLYPH, STAGE_KEYS, XFER_DOWN, XFER_UP, Reanchor, RunWells, Tone,
    canon_well,
)
from ui import text_roles, theme
from widgets.plate_progress import PlateProgress, scaled_px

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

# Rail rows in the order they actually happen. Remote: the server thresholds
# before the client downloads, so Download is the LAST (terminal, local) step.
_RAIL_LOCAL = [("group", "Ready"), ("process", "Process"), ("threshold", "Threshold")]
_RAIL_REMOTE = [("group", "Ready"), ("upload", "Upload"), ("process", "Process"),
                ("threshold", "Threshold"), ("download", "Download")]
# The row a run with tracking on gains, directly after Process. Tracking is not in ``run_wells.COMPUTED_STAGES`` (reaching it
# does not settle the dial: the well's ``— done.`` still follows) and not in the host's stage phases (it overlaps the
# wells still being processed). While a well is in the step its dial follows the fields linked (``RunWells.fraction``).
_RAIL_TRACK = ("track", "Tracking")

#: The ``theme.Colors`` token each well state is painted in. Named rather than looked up once: a theme change rebinds
#: the class attributes.
_TONE_COLOR = {
    Tone.PENDING: "run_pending", Tone.UPLOADED: "run_uploaded", Tone.PROCESSING: "run_processing",
    Tone.ON_SERVER: "run_on_server", Tone.DONE: "run_done", Tone.PROBLEM: "run_problem",
}


class RunDashboard(PlateProgress):
    """At-a-glance per-well run view. Driven entirely by the host."""

    def __init__(self, parent: QWidget | None = None, *, title: str = "Run progress") -> None:
        self._run = RunWells()
        self._total = 0
        # Per-stage overrides for the rail's denominator. A remote run's stages
        # do not all count the same population: Group sees every well on the
        # plate, while Upload/Process/Threshold only ever see the subset the
        # incremental split decided to send. One shared total made every row
        # divide by whichever population happened to set it last, which is how
        # the rail came to read "Group 40/6" and "Download 34/6" — numerators
        # counting the plate against a denominator counting the run.
        self._stage_totals: dict[str, int] = {}
        self._active_stage = ""
        # Plate-wide transfer, as a fraction, while one is in flight — None
        # when there is not one. State rather than a formatted string because
        # two different objects drive this dashboard (analyze.tab handles the
        # runner's own events, analyze.progress the pipeline's), and a label
        # that one of them writes and neither retracts is exactly how it came
        # to sit on "Transferring… 92%" for the whole compute phase.
        self._transfer: float | None = None
        self._transfer_direction = XFER_UP
        self._rail: dict[str, _StageRow] = {}
        super().__init__(title, parent)
        self.setObjectName("RunDashboard")

    # ── host-facing API ─────────────────────────────────────────────────────
    def reset(self, *, remote: bool = False, total: int = 0, tracking: bool = False) -> None:
        # Inherited from PlateProgress along with the outcome setters:
        # without this a finished run's terminal state would survive into
        # the next one.
        self.clear_outcome()
        self._run = RunWells(remote=remote, tracking=tracking)
        self._total = total
        self._stage_totals = {}
        self._active_stage = ""
        self._transfer = None
        self._transfer_direction = XFER_UP
        self._bar.setRange(0, 100); self._bar.setValue(0)
        self._plate.clearWellColors()
        self._plate.clearWellMarkers()
        self.clear_well_fractions()
        self._plate.setEnabledWells(None)
        self._build_rail(); self._build_legend()
        self._headline.setText("Preparing…")
        self.set_eta(""); self._status.setText("")

    def set_transfer(self, pct: float | None, direction: str = XFER_UP) -> None:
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
        verb = "Downloading" if direction == XFER_DOWN else "Uploading"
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
        if stage in STAGE_KEYS:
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
        return self._run.count(stage), self._stage_total(stage)

    @property
    def run(self) -> RunWells:
        """What the wells of the run on the dashboard have done."""
        return self._run

    def set_well_stage(self, well_id: str, stage: str) -> None:
        """Record that *well_id* reached *stage* (the main driver). Each stage is
        tracked independently — reaching one does not imply any other."""
        w = canon_well(well_id)
        if not w or stage not in STAGE_KEYS and stage != "error":
            return
        self._run.set_stage(w, stage)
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
        self._run.set_tracking(w, field, fields)
        self._repaint(w)

    def set_well_not_tracked(self, well_id: str, fields: int) -> None:
        """Record that the tracking step finished *well_id* with none of its *fields* tracked."""
        w = canon_well(well_id)
        if w:
            self._run.set_untracked(w, fields)
            self._repaint(w)

    def set_well_not_tracked_because(self, well_id: str, why: str) -> None:
        """Mark *well_id* as measured and not tracked, and say why.

        Driven by the two lines the launcher prints when a tracked run does not track a well: the step failed, or the
        host's tracking environment is not ready. Both come *before* the well's ``— done.``, which repaints the well
        and must not clear this: the mark is state read by the glyph and the tooltip, not a one-off push. The fill is
        unchanged (the well's numbers are whole, and the lifecycle colour still says where its data is); the plate
        gets the ``∅`` glyph, the legend a row for it, and the hover text the reason.
        """
        w = canon_well(well_id)
        if not w:
            return
        self._run.set_not_tracked_because(w, why)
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
        self._run.set_partial(w, why)
        self._repaint(w)

    def set_well_not_started(self, well_id: str) -> None:
        """A suspend reached *well_id* before it did any work: it is not
        computing, and it has nothing to show, so it goes back to waiting."""
        w = canon_well(well_id)
        if not w:
            return
        self._run.set_not_started(w)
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
        for w in self._run.finish():
            self._repaint(w)
        self._on_outcome_changed()
        self.set_transfer(None)
        self.set_status("")
        self.set_eta("")

    def partial_count(self) -> int:
        """Wells that finished with less output than input, or never finished."""
        return self._run.partial_count()

    def untracked_count(self) -> int:
        """Wells that were measured and not tracked (:meth:`RunWells.untracked_count`)."""
        return self._run.untracked_count()

    def _repaint(self, w: str) -> None:
        """Push one well's colour, dial and glyph to the plate — all three,
        every time, so no state change can update one and leave the others."""
        self._plate.setWellColor(w, self._well_color(w))
        self.set_well_fraction(w, self._well_fraction(w))
        glyph = self._run.glyph(w)
        self._plate.setWellMarker(w, glyph, theme.Colors.run_failed_mark if glyph == FAILED_GLYPH else None)

    def set_well_fov(self, well_id: str, done: int, total: int, *, unit: str = "FOV") -> None:
        """Per-well sub-progress for the well(s) currently computing: FOV·timepoint
        groups (one group = one FOV × timepoint), or for a nanowell well its
        steps (``unit="step"``: each timepoint located, then measured). A step
        completed ends whatever nanowell count was filling it."""
        w = canon_well(well_id)
        if not w:
            return
        self._run.set_fov(w, done, total, unit)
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
        self._run.set_sites(w, timepoint, done, total)
        self.set_well_fraction(w, self._well_fraction(w))

    def set_well_reanchor(self, well_id: str, what: str, timepoints: str = "") -> None:
        """A finished nanowell well that the end-of-run re-anchoring runs again.

        *what* is a :class:`~analyze.domain.run_wells.Reanchor` value: ``"start"``
        (with the *timepoints* it re-runs), ``"done"`` (a timepoint was placed,
        so a remote well is pulled again), ``"unchanged"`` (none was),
        ``"failed"``, ``"fetched"`` (the second pull landed) or ``"short"`` (it
        did not all arrive). From the start until it is done — and, on a remote
        run, until its output is pulled again — the well is shown computing,
        then on the server, not in the state it had reached: its tables are
        being rewritten, and a well painted "downloaded" meanwhile was
        indistinguishable from a finished one while the log counted its
        nanowells again. A re-run that placed nothing or failed leaves the well
        as it was, and a short second pull leaves it on the server; the hover
        text says which.
        """
        w = canon_well(well_id)
        if not w:
            return
        try:
            stage = Reanchor(what)
        except ValueError:
            return
        self._run.set_reanchor(w, stage, timepoints)
        self._repaint(w)

    def set_well_transfer(self, well_id: str, direction: str,
                          fraction: float) -> None:
        """Per-well upload (``"up"``) or download (``"down"``) progress, 0..1.

        **Repaints the well as well as filling its dial.** A transfer changes
        which state the well is in — a download is painted in the colour it is
        travelling *toward* — so pushing only the fraction would compute that
        colour and discard it. What a finished transfer does to the entry is
        :meth:`RunWells.set_transfer`.
        """
        w = canon_well(well_id)
        if not w or direction not in (XFER_UP, XFER_DOWN):
            return
        self._run.set_transfer(w, direction, fraction)
        self._repaint(w)

    def _well_fraction(self, well: str) -> float | None:
        """:meth:`RunWells.fraction`."""
        return self._run.fraction(well)

    def set_active_stage(self, name: str) -> None:
        """Highlight the rail row for the coarse phase the run is in."""
        key = "threshold" if name == "finalize" else name
        if key == self._active_stage:
            return
        self._active_stage = key
        self._refresh_rail()

    # ── internals ───────────────────────────────────────────────────────────
    def _well_color(self, w: str) -> str | None:
        """Plate colour for a well (:meth:`RunWells.tone`)."""
        tone = self._run.tone(w)
        return None if tone is None else getattr(theme.Colors, _TONE_COLOR[tone])

    def _on_outcome_changed(self) -> None:
        """The run ended — finished, failed or stopped. A well still being
        re-anchored never finished it, so it goes back to what it was and says
        so, instead of staying amber "processing again" on a run that is over."""
        for w in self._run.settle_reanchoring():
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
        rows = list(_RAIL_REMOTE if self._run.remote else _RAIL_LOCAL)
        if self._run.tracking:
            at = [key for key, _label in rows].index("process") + 1
            rows.insert(at, _RAIL_TRACK)
        return rows

    def _refresh_rail(self) -> None:
        for key, label in self._rail_rows():
            widgets = self._rail.get(key)
            if not widgets:
                continue
            nm, bar, cnt = widgets
            done = self._run.count(key)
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
        if self._run.remote:
            items.append((theme.Colors.run_uploaded, "Uploaded"))
        items.append((theme.Colors.run_processing, "Processing"))
        items.append((theme.Colors.run_on_server, "On server" if self._run.remote else "Processed"))
        items.append((theme.Colors.run_done, "Downloaded" if self._run.remote else "Complete"))
        items.append((theme.Colors.run_problem, "Partial / unfinished", PARTIAL_GLYPH, None))
        items.append((theme.Colors.run_problem, "Failed", FAILED_GLYPH, theme.Colors.run_failed_mark))
        if self._run.tracking:
            items.append((theme.Colors.run_done, "Measured, not tracked", NOT_TRACKED_GLYPH, None))
        return "Wells", items

    def _well_tooltip(self, well_id: str) -> str:
        return self._run.tooltip(canon_well(well_id), well_id)
