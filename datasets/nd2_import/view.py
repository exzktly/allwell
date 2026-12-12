"""Qt builder for the Convert ND2 page (the main viewer area).

A source ``.nd2`` picker and a destination-folder picker, the well-source
choice (the file's own position names, or the plate grid), the grid controls
that choice reveals, a per-channel role picker, a live readout of how the file
resolves into wells × FOVs × timepoints, and the Datasets status section — a
per-well plate map (:class:`~datasets.nd2_import.dashboard.Nd2ImportDashboard`)
with the raw log demoted to a collapsible checkbox, the same shape every other
tool page uses.

The plate is filled in from the *current* settings before a run starts, so the
mapping is on screen while it is still cheap to correct. That matters here for
the same reason it does on the CZI page and not on the OME-TIFF one: an ND2's
wells usually come out of the file, and a user has no other way to see what the
file said.

**Simpler than the CZI page in exactly one way**, and it is worth naming
because the two look alike otherwise: an ND2 is always one file. Nikon has no
equivalent of ZEN's *Split Scenes* export, so there is no folder of per-scene
files to discover, no second Browse button, and no "convert the whole folder"
tick-box — and the scan is a single stage rather than a cheap peek followed by
an expensive full read, because reading an ND2's layout means reading its
metadata chunks and its first position's frame times, which is bounded by the
timepoint count rather than by the plate size.

Pure view: it owns widgets and emits intent (``runRequested``,
``queueRequested``, ``openInAnalyzeRequested``); the worker wiring lives in
:mod:`~datasets.nd2_import.controller`. Colours and spacing come from the app
QSS and theme tokens — nothing hardcoded (CLAUDE.md §5).
"""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QFileDialog,
    QWidget,
)

from core.worker_bridge import run_off_thread
from datasets.core.channel_roles_row import ChannelRolesMixin
from datasets.core.import_form import FormStore
from datasets.core.packed_form import PackedFormState
from datasets.core.packed_page import PackedConverterPage
from datasets.nd2_import.controls import build_specs
from ui.controls.binding import Binder
from datasets.core.log_panel import LogPanelMixin
from datasets.nd2_import.dashboard import Nd2ImportDashboard
from datasets.nd2_import.nd2_import_compute import (
    ConversionParams,
    Nd2ImportError,
    RawFields,
    default_dest,
    destination_problem,
    plan_conversion,
    read_source,
    resolved_params,
    resume_state,
)
from pipeline.nd2_explode import timepoint_tokens
from pipeline.nd2_read import Nd2Layout
from datasets.core.tool_page import cards, tool_page
from widgets._support import set_variant
from widgets.path_field import folder_picker

#: What an ND2 is called on disk. A tuple rather than one string so the
#: extension test reads the same as the CZI page's, which really does have two.
_ND2_SUFFIXES = (".nd2",)

_WELL_SOURCE_LABELS = {
    "file": "The file's own position names",
    "grid": "A plate grid I set below",
}


def _nd2_source_problem(path) -> str:
    """``""`` if *path* is an ``.nd2`` file, else the reason it is not."""
    candidate = Path(str(path or "").strip())
    if not str(candidate).strip():
        return ""
    if not candidate.exists():
        return "No such file."
    if candidate.is_dir():
        return "Choose the .nd2 file itself, not a folder."
    if candidate.suffix.lower() not in _ND2_SUFFIXES:
        return "Not a .nd2 file."
    return ""


class Nd2ImportPage(PackedConverterPage, ChannelRolesMixin, LogPanelMixin, QWidget):
    """The Convert ND2 feature body."""

    _FORMAT = "ND2"
    _DASHBOARD = Nd2ImportDashboard

    runRequested = Signal()
    queueRequested = Signal()
    openInAnalyzeRequested = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._state = PackedFormState()
        self._binder = Binder(FormStore(
            self._state, "packed",
            intents={"open": lambda: self.openInAnalyzeRequested.emit(self._state.dest_root)}))
        self._specs = build_specs(pick_source=self._pick_source, source_rule=self._source_rule,
                                  pick_dest=folder_picker("Select destination folder"), dest_rule=self._dest_rule)
        self._dest_user_set = False
        self._running = False
        #: What the last scan was of. Just the source path: an ND2 is one file
        #: and no other field on this page changes which bytes a scan reads, so
        #: typing in the grid or experiment boxes must not cost a re-read of a
        #: multi-gigabyte file on a network share.
        self._scan_key: str | None = None
        #: The last completed read, rendered from until the key changes.
        self._layout: Nd2Layout | None = None
        #: Bumped by every new scan and by teardown. A scan that lands holding
        #: a stale number drops its result without touching a widget — which is
        #: what makes a slow share safe to type over, and what stops a result
        #: arriving after the page has gone.
        self._scan_generation = 0
        #: Every scan bridge still owed a delivery, keyed by generation. A
        #: bridge dropped between its worker's queued emit and the GUI thread's
        #: handling of it is collected, and the queued event then fires on a
        #: freed ``QObject`` — a segfault with no Python traceback. The worker
        #: thread keeps the bridge alive only until it emits, so the reference
        #: covering the rest of that gap has to be this one. Entries are
        #: released by :meth:`_begin_scan`, which runs on the GUI thread
        #: outside any handler, and never by a handler itself (releasing one
        #: from inside its own callback frees it underneath the ``disconnect``
        #: that follows).
        self._scan_bridges: dict[int, object] = {}
        self._scan_delivered: set[int] = set()
        self._scanning = False
        #: The source field's own verdict, and the path it was reached for.
        #: The validator runs on every ``revalidate``, which the readout calls
        #: on every keystroke, and answering it means stat-ing the path.
        self._source_problem = ""
        self._source_facts_for = None
        self.init_channel_roles()
        self._build_ui()
        self.refresh_readout()

    # ── construction ─────────────────────────────────────────────────────────
    def _build_ui(self) -> None:
        # Wrapped in a scroll area for the same reason every other Datasets
        # page is: the dashboard's plate map renders illegibly small at the
        # app's default window height otherwise.
        scroll, outer = tool_page(
            self, "Convert ND2",
            "Turn a Nikon <tt>.nd2</tt> plate scan into a dataset folder: one "
            "TIF per channel, well, field and timepoint, grouped into one "
            "archive per well — the layout Analyze reads.",
            more="Z stacks are kept whole unless you choose Max projection "
            "only, and each stage position is kept as its own field, "
            "never stitched. Wells normally come from the position names "
            "NIS-Elements saved with the acquisition; a file whose positions "
            "are unnamed can be laid over a plate grid instead.", rich=True)

        self._src_field = self._spec_widget("packed_source")
        self._src_field.changed.connect(self._on_source_changed)
        outer.addWidget(self._src_field)

        self._dest_field = self._spec_widget("packed_destination")
        self._dest_field.changed.connect(self._on_dest_changed)
        outer.addWidget(self._dest_field)

        self._build_params(outer)
        self._build_channels(outer)
        self._build_actions(outer)
        # The page's rows in cards, as the design language's tool page has them (datasets/core/tool_page.py).
        cards(outer, ("Folders", 1, 2), ("Plate", 3, 7), ("Channels", 10, 11))
        self._build_status_section(outer)

    # ── pickers ──────────────────────────────────────────────────────────────
    def _pick_source(self, current: str, parent: QWidget | None = None) -> str:
        """Pick an ``.nd2`` file — the Browse button beside the source field.

        A plain file dialog, and only that: unlike the CZI page there is no
        second folder button, because NIS-Elements writes a plate as one file.
        """
        chosen, _ = QFileDialog.getOpenFileName(
            parent or self, "Select ND2 file", current or "",
            "Nikon ND2 (*.nd2);;All files (*)",
        )
        return chosen or ""

    # ── field plumbing ───────────────────────────────────────────────────────
    def _on_source_changed(self) -> None:
        src = self._state.source
        # Always rescan, even onto the same path. The scan key carries no mtime
        # on purpose, so re-picking the source is the one moment a file
        # re-exported in place gets noticed. Without this the readout could
        # describe 48 wells while the run converted 96.
        self._scan_key = None
        self._refresh_source_facts()
        # Fill the destination in beside the source unless the user has
        # already chosen one — a default that overwrote their answer would be
        # worse than no default at all.
        if src and not self._dest_user_set:
            self._dest_field.set_path(str(default_dest(src)))
        self.refresh_readout()

    def _source_rule(self, root) -> str:
        """The source field's verdict, from facts gathered when it last changed.

        :func:`_nd2_source_problem` is still the rule; this is the page's cache
        of its answer. The field revalidates on every readout refresh, which a
        keystroke in the grid box triggers, and the rule has to touch the
        filesystem to answer.
        """
        if str(root) == str(self._source_facts_for):
            return self._source_problem
        return _nd2_source_problem(root)

    def _refresh_source_facts(self) -> None:
        """Re-answer what the selected path is, for the cached validator."""
        source = Path(self.source_path())
        self._source_facts_for = str(source)
        self._source_problem = _nd2_source_problem(source)

    def set_source_path(self, path: str) -> None:
        self._src_field.set_path(path or "")
        self._scan_key = None
        self._refresh_source_facts()
        self.refresh_readout()

    def raw_fields(self) -> RawFields:
        """The fields exactly as typed, for validation that can say what is missing."""
        return RawFields(
            well_source=self.well_source(),
            rows=self._state.rows,
            cols=self._state.cols,
            fovs=self._state.fovs,
            origin=self._state.origin,
            workers=self._state.workers,
            timepoint_stride=self._state.stride,
            timepoint_subset=self._timepoint_pick.subset() or (),
            timepoints_ticked=self._timepoint_pick.subset() is not None,
            direction=str(self._state.direction or "row"),
            serpentine=self._state.serpentine,
            experiment=self._state.experiment,
            well_subset=tuple(self._dashboard.selected_wells()),
            # Only a stacked source is asked: a two-dimensional one carries no choice into its params, so its run
            # marker has no key an earlier marker lacks and an interrupted run still resumes.
            z_import=self._state.z_import if self._state.z_offered else None,
            **self._plane_fields(),
        )

    def set_params(self, params: ConversionParams) -> None:
        """Repopulate every field from *params* — the Job Queue's edit path."""
        if params.well_source in ("file", "grid"):
            self._put("well_source", params.well_source)
        self._put("rows", str(params.grid_rows or ""))
        self._put("cols", str(params.grid_cols or ""))
        self._put("origin", params.origin or "A01")
        self._put("fovs", "" if params.fovs_per_well is None
                                else str(params.fovs_per_well))
        self._put("workers", str(params.workers or ""))
        self._put("stride",
            "" if params.timepoint_stride in (0, 1)
            else str(params.timepoint_stride))
        self._timepoint_pick.set_subset(params.timepoint_subset)
        if params.direction in ("row", "col"):
            self._put("direction", params.direction)
        self._put("serpentine", bool(params.serpentine))
        self._put("experiment", params.experiment or "")
        # A job that carries a Z choice came from a stacked source, so the choice stands before the scan has read
        # the file again (a queued job is shown and launched back to back).
        self._set_z_offered(params.z_import is not None)
        self._put("z_import", params.z_import or "kept")
        self._put("z_stride", "" if params.z_plane_stride in (0, 1) else str(params.z_plane_stride))
        self._plane_pick.set_subset(params.z_plane_indices)
        self._dashboard.set_selected_wells(params.well_subset)
        self._grid_host.setVisible(self.well_source() == "grid")
        self.refresh_readout()

    # ── run-state display ────────────────────────────────────────────────────

    def set_outcome(self, outcome: str, message: str = "") -> None:
        """Show how the run ended: ``done`` / ``failed`` / ``cancelled``."""
        if outcome == "done":
            self._dashboard.set_done(message)
        elif outcome == "cancelled":
            self._dashboard.set_cancelled(message)
        else:
            self._dashboard.set_failed(message)

    def set_progress(self, done: int, total: int) -> None:
        """Report the run's image count — as text, deliberately not as the bar.

        The dashboard's bar counts **wells**: that is what its plate draws and
        what its rail tallies, and it is what every other Datasets dashboard
        puts there. The worker reports *images*, which is a finer and more
        useful number but a different unit, and writing both to one bar is two
        writers with two denominators on one widget. Both numbers are worth
        having, so each goes where it means something.
        """
        if total <= 0:
            self._dashboard.set_status("")
            return
        self._dashboard.set_status(f"{done:,} of {total:,} images")

    def set_running(self, running: bool) -> None:
        self._running = bool(running)
        self._run_btn.setText("Converting…" if running else "Convert")
        self._run_btn.setEnabled(not running and self._can_convert())
        self._queue_btn.setEnabled(not running and self._can_convert())
        if running:
            self._state.dest_root = ""
            set_variant(self._run_btn, "primary")
        # The form's boxes are specs and say so through their disabled reasons; these are what the page built.
        for widget in (self._timepoint_pick, self._plane_pick):
            widget.setEnabled(not running)
        self._state.running = bool(running)
        self._binder.refresh()
        # Path fields lock rather than disable: ``setEnabled(False)`` dims the
        # path text too, which is the one piece of context someone watching a
        # long run most wants to read (see ``widgets/path_field.py``).
        self._dashboard.set_selection_enabled(not running)
        self._src_field.setLocked(running)
        self._dest_field.setLocked(running)

    # ── readout ──────────────────────────────────────────────────────────────

    def _dest_rule(self, root) -> str:
        """The destination rule *with* the run in view, so a resume is not a problem."""
        src = self.source_path()
        if not src:
            return destination_problem(root)
        params = self.params()
        # Only the layout of the file the page is now on: a layout left from the previous
        # source would resolve the Z choice against the wrong depth.
        if self._layout is not None and self._scan_key == src:
            params = resolved_params(params, self._layout)
        elif self._scan_key != src:
            # The row was offered for the previous file and the page has not yet started on this one: its choice
            # says nothing about this one. (Once the scan of this file is under way a queued job's own choice stands.)
            params = replace(params, z_import=None)
        return destination_problem(root, src, params)

    def _begin_scan(self, src: str) -> None:
        """Read the file's layout off the UI thread.

        One stage, not the CZI page's two. An ND2 states its whole layout in
        its metadata chunks, and the elapsed hours come from the *first*
        position's frame times, so the cost is bounded by the timepoint count
        rather than by the number of wells. There is no cheap half worth
        drawing a provisional plate from.

        It still goes to a worker thread: it is a file read, and on a network
        share a large file's chunk map is not free. Doing it in
        ``refresh_readout`` would freeze the window on a page whose whole job
        is to be looked at before a long run.
        """
        self._scan_generation += 1
        generation = self._scan_generation
        self._scanning = True
        self._scan_stage = "Reading the file…"
        # Release what has already been delivered. Safe here and nowhere else:
        # this runs from a GUI event, never from inside a handler.
        for key in list(self._scan_delivered):
            self._scan_bridges.pop(key, None)
            self._scan_delivered.discard(key)
        self._readout.setText("Reading the file…")
        self._set_reading(True)
        self._set_verdict("", "muted")
        self._update_run_gate(False)

        def _read(report):
            return read_source(src, report=report)

        self._scan_bridges[generation] = run_off_thread(
            _read,
            on_done=lambda layout: self._on_scanned(generation, layout),
            on_failed=lambda message: self._on_scan_failed(generation, message),
            on_stage=lambda name: self._on_scan_stage(generation, name),
            on_progress=lambda done, total: self._on_scan_progress(
                generation, done, total),
        )

    def _on_scan_stage(self, generation: int, name: str) -> None:
        """Say which part of the read is under way.

        One unchanging sentence for the whole read is indistinguishable from a
        page that has hung, and on a large file over a share the read is long
        enough for that to be the natural reading. These arrive on the GUI
        thread through the bridge's queued signal, so the worker never touches
        a widget.
        """
        if generation == self._scan_generation and self._scanning:
            self._scan_stage = name
            self._readout.setText(name)

    def _on_scan_progress(self, generation: int, done: int, total: int) -> None:
        """Add a count to the stage that has one, rather than replacing it."""
        if generation != self._scan_generation or not self._scanning:
            return
        stage = getattr(self, "_scan_stage", "Reading the file…")
        if total > 0:
            self._readout.setText(
                f"{stage.rstrip('… ')} ({done + 1} of {total})…")

    def _delivered(self, generation: int) -> None:
        """Note that this bridge has called back, so it may be released later.

        Recorded before the staleness check, because delivery is a fact about
        the bridge and happens whether or not the page still wants the answer.
        """
        self._scan_delivered.add(generation)

    def _on_scanned(self, generation: int, layout: Nd2Layout) -> None:
        self._delivered(generation)
        if generation != self._scan_generation:
            return
        self._scanning = False
        self._layout = layout
        self._set_z_offered(layout.size_z > 1)
        # The destination rule resolves the Z choice against this layout, so it is read
        # again now that the layout is in: before the scan landed it judged the folder
        # against the unresolved choice and disagreed with the hint drawn below.
        self._dest_field.revalidate()
        self._render(layout)

    def _on_scan_failed(self, generation: int, message: str) -> None:
        """A scan that raised.

        ``read_source`` reports rather than raises, so reaching here means
        something below it did — an unreadable share, a permission error — and
        answering "nothing to report" would be the fail-open the OME guard was
        fixed against.
        """
        self._delivered(generation)
        if generation != self._scan_generation:
            return
        self._scanning = False
        self._layout = None
        self._set_z_offered(False)
        # The key is deliberately **kept**. Clearing it here looks like the fix
        # for "a share that blinked leaves the page stuck", and it is a worse
        # bug: with no key, the next ``refresh_readout`` — which a keystroke in
        # the grid or experiment box triggers — starts another scan, which
        # fails, which clears it again: one scan per character typed. Recovery
        # is re-picking the source, which always rescans.
        self._readout.setText("")
        self._set_reading(False)
        self._set_verdict(f"Could not read the file: {message}", "error")
        self._dashboard.set_wells([])
        self._update_run_gate(False)

    def refresh_readout(self) -> None:
        """Recompute the readout, the plate preview and the Run gate.

        Reads no files itself. A new source starts a background scan;
        everything else renders from the scan already in hand, which is what
        lets a keystroke in the grid fields cost nothing on a network share.
        """
        self._src_field.revalidate()
        self._dest_field.revalidate()
        src = self.source_path()
        if not src:
            self._scan_key = None
            self._layout = None
            self._set_z_offered(False)
            self.stop_scanning()
            self._set_reading(False)
            self._readout.setText("Choose an ND2 file to see what it holds.")
            self._set_verdict("", "muted")
            self._rebuild_channels([])
            self._dashboard.set_wells([])
            self._update_run_gate(False)
            return

        if src != self._scan_key:
            self._scan_key = src
            self._layout = None
            # The previous file's depth says nothing about this one; the scan that lands decides.
            self._set_z_offered(False)
            self._begin_scan(src)
            return
        if self._layout is None:
            return          # a scan is in flight; it will render when it lands
        self._render(self._layout)

    def _render(self, layout: Nd2Layout) -> None:
        """Draw everything that follows from a file already read."""
        src = self.source_path()
        problems = self.raw_fields().problems()
        unreadable = layout.warnings and not layout.n_positions
        if unreadable:
            self._readout.setText("")
            self._set_reading(False)
            self._set_verdict(layout.warnings[0], "error")
            self._rebuild_channels([])
            self._dashboard.set_wells([])
            self._update_run_gate(False)
            return

        self._readout.setText(_describe(layout))
        self._rebuild_channels(list(layout.channel_names))
        # Listed from the read, not from the plan: a grid field or a well
        # mapping refused below is fixed on this page, and an empty picker
        # hid what the file held while the user did it.
        self._timepoint_pick.set_source_tokens(timepoint_tokens(layout)[0])
        self._plane_pick.set_source_keys(range(layout.size_z) if layout.size_z > 1 else ())
        if problems:
            self._set_verdict(" ".join(problems), "error")
            self._dashboard.set_wells([])
            self._update_run_gate(False)
            return
        try:
            plan = plan_conversion(layout, self.params())
        except Nd2ImportError as exc:
            self._set_verdict(str(exc), "error")
            self._dashboard.set_wells([])
            self._update_run_gate(False)
            return

        note = ""
        dest = self.destination_path()
        if dest:
            note = resume_state(dest, src, resolved_params(self.params(), layout)).hint()
        # The timepoint warning goes in the same line rather than a log the
        # user reads afterwards: a plate that lost its elapsed hours has no
        # time axis in Review, and now is when the source can still be
        # re-acquired or re-exported.
        parts = [plan.summary(), plan.timepoint_warning, note]
        self._set_verdict("  ".join(p for p in parts if p), "muted")
        # The plate shows the mapping *before* the run, which is the whole
        # point of drawing it: a well the file named wrongly is visible here
        # and nowhere else.
        #
        # Seeded mid-run too, but only onto a plate that is still **empty**.
        # A job started from the Job Queue calls ``show_job`` and ``_launch``
        # back to back while the source scan is still on its worker thread, so
        # the run begins with no wells on the plate — and every well-progress
        # signal for the whole conversion is then dropped by the dashboard,
        # which ignores wells it does not know. The run wrote its archives and
        # reported "done" above a plate reading "Pending: 0" with the bar at
        # zero. Bounded to the empty case because a mid-run reseed of a
        # *populated* plate would wipe the dials of the run in flight; settings
        # are disabled while running, so an empty plate is the only way the
        # mapping can arrive late.
        if not self._running or not self._dashboard.well_ids():
            self._dashboard.set_wells(plan.well_labels)
        self._update_run_gate(True)


def _describe(layout: Nd2Layout) -> str:
    """What the file holds, in the page's own words.

    The ND2 reader has no equivalent of :meth:`pipeline.czi_set.CziSet.describe`
    because there is no set to describe — one file, one layout — so the
    sentence is assembled here, where it is only ever shown.
    """
    shape = " × ".join([
        f"{layout.n_positions} position(s)",
        f"{max(1, layout.size_t)} timepoint(s)",
        f"{max(1, layout.size_c)} channel(s)",
    ])
    line = f"{shape} — {layout.width}×{layout.height} px, {layout.dtype}."
    if layout.warnings:
        line += "  " + "  ".join(layout.warnings)
    return line
