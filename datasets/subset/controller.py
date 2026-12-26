"""Wires the Subset / Split page to its background worker.

Same shape as ``datasets.concatenate.controller.ConcatenateController``, with
one difference: Subset's page already has an interactive well-plate selector
for choosing the input wells, so this controller paints run progress directly
onto that same widget (``page._plate``) instead of driving a second, separate
status plate — ``SubsetDashboard`` (``PlateProgress(show_plate=False)``)
carries only the headline, overall bar and counts rail.

That difference reaches every kind of per-well progress, not just colour. The
sibling controllers connect their worker's ``wellFraction`` signal straight to
``dashboard.set_well_progress``; here that call would land on a dashboard with
no plate behind it and silently do nothing, so the fractions are routed to
``page._plate.setWellFraction`` instead. Same dial, same rule for what a
non-positive total means (``widgets.plate_progress.fraction_or_none``), drawn
on the plate this page actually shows.
"""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import QObject

from util.aw_safe import swallowed
from util.well_token import canonical_well_label
from widgets.plate_progress import canon_well, fraction_or_none
from datasets.core.dataset_paths import preview_wells, shorten_headline
from datasets.subset.dashboard import well_color, well_tooltip_label
from datasets.subset.subset_compute import (
    SubsetFilter,
    destination_has_marker,
    missing_from_source,
)
from datasets.subset.view import SubsetPage
from datasets.subset.worker import SubsetWorker
from datasets.core.tool_controller import DestinationToolController


class SubsetController(DestinationToolController):
    """Behaviour for the Subset / Split Dataset feature."""

    _shutdown_label = "subset"
    _destination_has_marker = staticmethod(destination_has_marker)


    def __init__(
        self,
        *,
        on_open_in_review: Callable[[str], None] | None = None,
        on_add_to_queue: Callable[[str, dict], None] | None = None,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._on_open_in_review = on_open_in_review
        self._on_add_to_queue = on_add_to_queue
        self._worker: SubsetWorker | None = None
        self._last_result: tuple[bool, str, str] = (False, "", "")
        self._well_stage: dict[str, str] = {}

        self.page = SubsetPage()
        self.page._plate.setColoredWellsLit(True)
        self.page._plate.setWellTooltipProvider(self._well_tooltip)
        self.page.runRequested.connect(self._on_run)
        self.page.queueRequested.connect(self._on_queue_requested)
        self.page.openInReviewRequested.connect(self._on_open_in_review_requested)
        self.page.sourceChanged.connect(self._on_source_changed)

    def _run_plate(self):
        return self.page._plate, None       # the picker itself; the dashboard below Run has none

    def _launch(self) -> None:
        if self._worker is not None and self._worker.isRunning():
            return
        dest_path = self.page.destination_path()
        wells = frozenset(w for w in (canonical_well_label(w) for w in self.page.selected_wells()) if w)
        tps = None if self.page.all_timepoints_selected() else frozenset(self.page.selected_timepoints())
        fovs = None if self.page.all_fovs_selected() else frozenset(self.page.selected_fovs())
        channels = None if self.page.all_channels_selected() else frozenset(self.page.selected_channels())
        planes = None if self.page.all_planes_selected() else frozenset(self.page.selected_plane_indices())
        filt = SubsetFilter(wells=wells or None, timepoint_labels=tps, fovs=fovs, channels=channels,
                            plane_indices=planes)
        in_place = self.page.in_place()
        schema, separator = self.page.typed_schema(), self.page.typed_separator()
        if self.page.interrupted_edit() is not None:
            # Finishing an interrupted in-place edit: the filter it recorded, never one read off the pickers. Its
            # archives are partly cut, and any other filter would delete images that edit meant to keep.
            recorded = self.page.interrupted_filter()
            if recorded is None:
                # An unreadable record: the page says so and offers no run. A queued job that reached here is still
                # told it ended, or the queue would wait on it for the rest of the session.
                message = ("This dataset holds an interrupted in-place edit whose record can't be read; nothing was "
                           "run.")
                self.page.append_log(f"✗ {message}")
                self.jobFinished.emit(False, message, "")
                return
            marker = self.page.interrupted_edit()
            filt, in_place = recorded, True
            schema, separator = str(marker.get("schema") or ""), str(marker.get("separator") or "")

        self.page.clear_log()
        self.page.dashboard.reset()
        self.page.dashboard.set_headline("Validating…")
        self.page.dashboard.setVisible(True)
        self._well_stage = {}
        self.page._plate.clearWellColors()
        self.page._plate.clearWellMarkers()
        # Dials too, not just colours and markers: a second run that kept the
        # first one's fractions would start with every well already part-full.
        self.page._plate.clearWellFractions()
        # Lock the picker for the duration of the run — it's about to become
        # the progress display for exactly the selection it holds right now.
        # Locked, not disabled: a disabled plate is veiled, dials and all.
        self.page._plate.setLocked(True)
        self.page.set_running(True)

        worker = SubsetWorker(self.page.source_path(), "" if in_place else dest_path, filt,
                              schema=schema, separator=separator, in_place=in_place)
        worker.logLine.connect(self.page.append_log)
        worker.wellsPlanned.connect(self._on_wells_planned)
        worker.wellStage.connect(self._on_well_stage)
        worker.wellFraction.connect(self._on_well_fraction)
        worker.succeeded.connect(self._on_succeeded)
        worker.failed.connect(self._on_failed)
        worker.finished.connect(self._on_finished)
        self._start_worker(worker)

    # ── job queue ────────────────────────────────────────────────────────────
    def collect_spec(self) -> dict:
        return {
            "source": self.page.source_path(),
            # An in-place edit writes into its source; a destination left in the hidden field would name a
            # folder the job never touches, and the queue would link later jobs to it.
            "destination": "" if self.page.in_place() else self.page.destination_path(),
            "wells": self.page.wells_for_spec(),
            "timepoint_labels": (
                None if self.page.all_timepoints_selected() else self.page.selected_timepoints()
            ),
            "fovs": None if self.page.all_fovs_selected() else self.page.selected_fovs(),
            # The three below apply to a source holding only in/; on an analysed one they are empty.
            "channels": None if self.page.all_channels_selected() else self.page.selected_channels(),
            # Original 0-based indices, as the filter holds them (the page's boxes read plane numbers).
            "plane_indices": None if self.page.all_planes_selected() else sorted(self.page.selected_plane_indices()),
            "schema": self.page.typed_schema(),
            "separator": self.page.typed_separator(),
            "in_place": self.page.in_place(),
        }

    def _on_queue_requested(self) -> None:
        if self._on_add_to_queue is not None:
            self._on_add_to_queue("subset", self.collect_spec())

    def show_job(self, spec: dict) -> None:
        self.page.set_source_path(spec.get("source", ""))
        # Before the pickers: a typed schema decides which timepoints, FOVs and channels they offer, and
        # setting it rebuilds them.
        self.page.set_schema(spec.get("schema") or "", spec.get("separator"))
        self.page.set_destination_path(spec.get("destination", ""))
        self.page.set_selected_wells(spec.get("wells"))
        self.page.set_selected_timepoints(spec.get("timepoint_labels"))
        self.page.set_selected_fovs(spec.get("fovs"))
        self.page.set_selected_channels(spec.get("channels"))
        self.page.set_selected_plane_indices(spec.get("plane_indices"))
        self.page.set_in_place(bool(spec.get("in_place")))

    def set_pending_inputs(self, pending: dict, projection: dict | None = None) -> None:
        """Show inputs that are queued jobs' outputs not written yet
        (``QueueBridge.show_pending``). Its pickers are built from *projection*, what that job is expected to write."""
        self.page.set_pending_inputs(pending, projection)

    def start_from_queue(self, spec: dict) -> None:
        self.show_job(spec)
        planes = spec.get("plane_indices")
        refusal = self.page.plane_refusal() if planes is not None else ""
        if refusal:
            # An analysed source has no Z-plane boxes, so the filter built from the page would carry no cut and
            # the job would run as a plain copy that looks complete.
            self.page.append_log(f"✗ {refusal}")
            self.page.dashboard.set_headline(refusal)
            self.page.dashboard.setVisible(True)
            self.jobFinished.emit(False, refusal, "")
            return
        shortfall = missing_from_source(
            wells=spec.get("wells"),
            timepoints=spec.get("timepoint_labels"),
            fovs=spec.get("fovs"),
            source_wells=preview_wells(self.page.source_path()),
            source_timepoints=self.page.available_timepoints(),
            source_fovs=self.page.available_fovs(),
            channels=spec.get("channels"),
            source_channels=self.page.available_channels(),
            plane_indices=planes,
            source_plane_indices=self.page.source_plane_indices() if self.page.is_raw_source() else None,
        )
        if shortfall:
            # Running would keep less than the job names and look complete.
            message = ("The source doesn't hold everything this job keeps — no "
                       + "; ".join(shortfall) + ". Nothing was copied; edit the "
                       "job to choose from what the source holds.")
            self.page.append_log(f"✗ {message}")
            self.page.dashboard.set_headline(message)
            self.page.dashboard.setVisible(True)
            self.jobFinished.emit(False, message, "")
            return
        self._launch()

    def _on_source_changed(self) -> None:
        self._well_stage = {}
        self.page._plate.clearWellColors()
        self.page._plate.clearWellMarkers()
        self.page._plate.clearWellFractions()

    def _on_wells_planned(self, wells: list) -> None:
        self.page.dashboard.set_wells(wells)
        self.page.dashboard.set_headline(f"Copying {len(wells)} well(s)…")
        self._well_stage = dict.fromkeys((canon_well(w) for w in wells), "pending")
        for w in self._well_stage:
            self.page._plate.setWellColor(w, well_color("pending"))

    def _on_well_stage(self, well_id: str, stage: str) -> None:
        self.page.dashboard.set_well_stage(well_id, stage)
        w = canon_well(well_id)
        if not w:
            return
        self._well_stage[w] = stage
        self.page._plate.setWellColor(w, well_color(stage))
        # Terminal states carry a marker too, not just colour (accessibility
        # — colour alone is unreadable to anyone who can't distinguish
        # success-green from accent-lilac). A *copying* well carries none: it
        # is drawn as a dial, and a glyph would sit in the middle of exactly
        # the area the dial fills while the fill and the colour already say
        # the well is working. Every plate map in the app follows that rule.
        marker = {"done": "✓", "empty": "!"}.get(stage)
        self.page._plate.setWellMarker(w, marker)
        # Make the terminal states definite rather than trusting the last
        # sub-progress tick to have arrived: a copied well reads as a full
        # circle, and a well nothing matched has no copy progress to describe
        # — a part-filled dial beside its "!" would suggest it is still going.
        if stage == "done":
            self.page._plate.setWellFraction(w, 1.0)
        elif stage == "empty":
            self.page._plate.setWellFraction(w, None)
        elif stage == "copying":
            # An empty dial from the moment the well starts, so a well whose first report is slow to come already
            # reads as under way rather than as a finished disc.
            self.page._plate.setWellFraction(w, 0.0)

    def _on_well_fraction(self, well_id: str, done: int, total: int) -> None:
        """Fill *well_id*'s dial on the picker plate to ``done / total``.

        The sibling Datasets controllers hand this signal to their dashboard's
        ``set_well_progress``; ``SubsetDashboard`` has no plate of its own, so
        the fraction goes to the page's picker — the plate this page actually
        shows. See this module's docstring.
        """
        w = canon_well(well_id)
        if not w:
            return
        self.page._plate.setWellFraction(w, fraction_or_none(done, total))

    def _well_tooltip(self, well_id: str) -> str:
        w = canon_well(well_id)
        stage = self._well_stage.get(w)
        if not w or stage is None:
            return ""
        return f"{w}: {well_tooltip_label(stage)}"

    def _on_succeeded(self, dest_root: str, summary: str) -> None:
        self.page.append_log(f"✓ {summary}")
        self.page.dashboard.set_done(shorten_headline(summary, dest_root), tooltip=summary)
        self.page.show_open_in_review(dest_root)
        self._last_result = (True, summary, dest_root)

    def _on_failed(self, message: str) -> None:
        self.page.append_log(f"✗ {message}")
        if message.startswith("Cancelled"):
            self.page.dashboard.set_cancelled(message)
        else:
            self.page.dashboard.set_failed(message)
        self._last_result = (False, message, "")

    def _on_finished(self) -> None:
        self.page.set_running(False)
        self.page._plate.setLocked(False)
        # A cancelled or failed in-place run leaves an interrupted edit, and a finished one removes it.
        self.page.refresh_interrupted_edit()
        self.page.revalidate_fields()
        ok, message, dest_root = self._last_result
        try:
            self.jobFinished.emit(ok, message, dest_root)
        except Exception:
            swallowed()

