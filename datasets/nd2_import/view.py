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
    QHBoxLayout,
    QLabel,
    QVBoxLayout,
    QWidget,
)

from core.safe import swallow
from core.worker_bridge import run_off_thread
from datasets.core.channel_roles_row import ChannelRolesMixin
from datasets.core.import_form import FormStore, follow
from datasets.core.packed_form import PackedFormState
from datasets.nd2_import.controls import build_specs
from ui.controls import spec as k
from ui.controls.binding import Binder, bound_of
from ui.controls.build import build_control, render_actions
from datasets.core.dataset_fields import promote_open_button
from datasets.core.log_panel import LogPanelMixin
from datasets.core.timepoint_picker import TimepointPicker
from datasets.core.z_plane_picker import ZPlanePicker, show_while_offered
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
from datasets.core.tool_page import cards, foot_row, tool_page
from widgets.form_grid import FormGrid
from ui import theme
from widgets._support import set_variant
from widgets.path_field import folder_picker
from ui import text_roles
from widgets.field_fit import fit_field_width

#: Widths of the small numeric boxes. Named rather than written at the call
#: site, both because ARCHITECTURE §8 asks for it and because a literal passed
#: through a helper's parameter is invisible to the pixel guard that enforces it.
_FIELD_W = 48
_ORIGIN_W = 56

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


class Nd2ImportPage(ChannelRolesMixin, LogPanelMixin, QWidget):
    """The Convert ND2 feature body."""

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

    def _spec_widget(self, spec_id: str, *, after=None, width: int = 0):
        """The widget for the spec *spec_id*, bound to the page's binder and followed into the state on every
        change (a path field reports its own through ``stateChanged``)."""
        spec = self._specs[spec_id]
        widget, adapter = build_control(spec, None, store=self._binder.store)
        bound = self._binder.attach(spec, widget, adapter, home=spec.place.home)
        name = spec.bind.split(".", 1)[1]
        if spec.kind == k.PATH:
            widget.stateChanged.connect(lambda: setattr(self._state, name, widget.path()))
        else:
            follow(bound, self._binder.store, after or self.refresh_readout)
        if width:
            fit_field_width(widget, width)      # no narrower than "auto" or its value needs, at any text size
        return widget

    def _put(self, name: str, value) -> None:
        """Set a form field from code (a queued job being shown): the state, the control showing it, and — when it
        changed — the readout, as the box's own change signal used to."""
        path = f"packed.{name}"
        changed = self._binder.store.read(path) != value
        self._binder.write(path, value)
        if changed:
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

    def _sub_heading(self, text: str, outer: QVBoxLayout) -> QLabel:
        label = QLabel(text, self)
        label.setProperty("textRole", "sectionHeading")
        outer.addWidget(label)
        return label

    def _build_params(self, outer: QVBoxLayout) -> None:
        self._sub_heading("Which well is which?", outer)

        source_row = QWidget(self)
        source_layout = QHBoxLayout(source_row)
        source_layout.setContentsMargins(0, 0, 0, 0)
        source_layout.setSpacing(theme.Spacing.sm)
        source_layout.addWidget(QLabel("Well labels from", source_row))
        self._well_source_cb = self._spec_widget("packed_well_source", after=self._on_well_source_changed)
        source_layout.addWidget(self._well_source_cb)
        source_layout.addStretch(1)
        outer.addWidget(source_row)

        # Everything below this point is the grid fallback, hidden while the
        # wells are coming out of the file. Hidden rather than merely disabled:
        # a row of greyed-out grid boxes reads as settings that apply and are
        # locked, which is the opposite of what is true.
        self._grid_host = QWidget(self)
        grid_outer = QVBoxLayout(self._grid_host)
        grid_outer.setContentsMargins(0, 0, 0, 0)
        grid_outer.setSpacing(theme.Spacing.sm)

        grid_hint = QLabel(
            "The acquisition order is laid over this block of the plate: the "
            "first stage position becomes the origin well, and the scan snakes "
            "or rasters from there.", self._grid_host)
        grid_hint.setProperty("textRole", "help")
        grid_hint.setWordWrap(True)
        grid_outer.addWidget(grid_hint)

        self._grid_row = QWidget(self._grid_host)
        grid = QHBoxLayout(self._grid_row)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setSpacing(theme.Spacing.sm)
        grid.addWidget(QLabel("Rows", self._grid_row))
        self._rows_edit = self._spec_widget("packed_rows", width=_FIELD_W)
        grid.addWidget(self._rows_edit)
        grid.addWidget(QLabel("Columns", self._grid_row))
        self._cols_edit = self._spec_widget("packed_cols", width=_FIELD_W)
        grid.addWidget(self._cols_edit)
        grid.addWidget(QLabel("Origin well", self._grid_row))
        self._origin_edit = self._spec_widget("packed_origin", width=_ORIGIN_W)
        grid.addWidget(self._origin_edit)
        grid.addWidget(QLabel("Order", self._grid_row))
        self._direction_cb = self._spec_widget("packed_direction")
        grid.addWidget(self._direction_cb)
        self._serpentine_cb = self._spec_widget("packed_serpentine")
        grid.addWidget(self._serpentine_cb)
        grid.addStretch(1)
        grid_outer.addWidget(self._grid_row)
        outer.addWidget(self._grid_host)
        # Hidden from the first paint, not only once the choice changes:
        # the well source starts at "file", so a visible grid on a fresh
        # page offers settings that do not apply to the run it would start.
        self._grid_host.setVisible(self.well_source() == "grid")

        self._sub_heading("Conversion options", outer)
        # A form grid, one setting a row (widgets.form_grid): beside each other in one line they held the page
        # wider than a tool page's column (Metrics.tool_page_w).
        options = FormGrid(self)
        self._experiment_edit = self._spec_widget("packed_experiment")
        options.add_row("Experiment name", self._experiment_edit)
        self._fovs_edit = self._spec_widget("packed_fovs", width=_FIELD_W)
        options.add_row("FOVs per well", self._fovs_edit)
        self._stride_edit = self._spec_widget("packed_stride", width=_FIELD_W)
        options.add_row("Keep every nth timepoint", self._stride_edit)
        # Lists the source's own tokens once a plan resolves; until then it
        # holds whatever selection was restored, which the plan then checks.
        self._timepoint_pick = TimepointPicker(options)
        self._timepoint_pick.changed.connect(self._on_readout_input_changed)
        options.add_row("Timepoints", self._timepoint_pick)
        # Shown once a scan finds a stack (``z_offered``): a source of one plane has no choice to make.
        self._z_import_cb = self._spec_widget("packed_z_import")
        self._z_label = options.add_row("Z stacks", self._z_import_cb)
        self._binder.attach_group(self._z_label, [bound_of(self._z_import_cb)])
        self._z_stride_edit = self._spec_widget("packed_z_stride", width=_FIELD_W)
        self._z_stride_label = options.add_row("Keep every nth Z-plane", self._z_stride_edit)
        self._binder.attach_group(self._z_stride_label, [bound_of(self._z_stride_edit)])
        # Planes are listed by number; the params carry their 0-based indices.
        self._plane_pick = ZPlanePicker(options)
        self._plane_pick.changed.connect(self._on_readout_input_changed)
        self._plane_label = options.add_row("Z-planes", self._plane_pick)
        show_while_offered(self._binder, lambda: self._state.z_offered, self._plane_label, self._plane_pick)
        self._workers_edit = self._spec_widget("packed_workers", width=_FIELD_W)
        options.add_row("Worker threads", self._workers_edit)
        outer.addWidget(options)

        self._readout = QLabel("", self)
        self._readout.setProperty("textRole", "help")
        self._readout.setWordWrap(True)
        outer.addWidget(self._readout)

        self._verdict = QLabel("", self)
        self._verdict.setWordWrap(True)
        self._verdict.setVisible(False)
        outer.addWidget(self._verdict)

    def _build_channels(self, outer: QVBoxLayout) -> None:
        self._channels_caption = QLabel(
            "Channel roles — assign each channel a role (seeded from its "
            "name). These pre-fill Analyze's channel tokens when you open the "
            "dataset there; the ND2's channel names are always what goes into "
            "the filenames.", self,
        )
        self._channels_caption.setProperty("textRole", "help")
        self._channels_caption.setWordWrap(True)
        self._channels_caption.setVisible(False)
        outer.addWidget(self._channels_caption)
        self._channels_host = QWidget(self)
        self._channels_lay = QVBoxLayout(self._channels_host)
        self._channels_lay.setContentsMargins(0, 0, 0, 0)
        self._channels_lay.setSpacing(theme.Spacing.xs)
        outer.addWidget(self._channels_host)
        self._channels_host.setVisible(False)       # shown with its rows, once a file is read

    def _build_actions(self, outer: QVBoxLayout) -> None:
        # The foot row (datasets/core/tool_page.py): why it cannot convert yet, Add to queue, then Convert last;
        # "Open dataset in Analyze", shown once a conversion has finished, sits between them.
        (self._open_btn,) = render_actions([self._specs["packed_open"]], self._binder)
        self._action_row = foot_row(self, "Convert", on_run=self.runRequested.emit, on_queue=self.queueRequested.emit,
                                    queue_tip="Add this conversion to the Job Queue instead of running it now",
                                    after=(self._open_btn,))
        outer.addWidget(self._action_row)
        self._binder.refresh()

    def _build_status_section(self, outer: QVBoxLayout) -> None:
        self.build_log_header(outer, "Convert ND2 output")
        self._dashboard = Nd2ImportDashboard(self)
        # Picking wells on the plate is how a subset conversion is chosen. It
        # already shows the mapping the settings resolve to, so a selection
        # cannot name a well the source does not have. Nothing selected is the
        # whole plate.
        self._dashboard.wellsSelected.connect(self._on_readout_input_changed)
        outer.addWidget(self._dashboard)
        self.build_log_tail(outer, placeholder="Status will appear here.")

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

    def _on_dest_changed(self) -> None:
        self._dest_user_set = bool(self._state.destination.strip())
        self.refresh_readout()

    def _on_readout_input_changed(self, *_args) -> None:
        self.refresh_readout()

    def _on_well_source_changed(self, *_args) -> None:
        self._grid_host.setVisible(self.well_source() == "grid")
        self.refresh_readout()

    def well_source(self) -> str:
        return str(self._state.well_source or "file")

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

    def planned_wells(self) -> list[str]:
        """The wells the plate map shows the conversion writing, or ``[]``
        before the source has been read. Recorded on a queued job so the
        next step can offer them (``PackedConverterController.collect_spec``).
        """
        return list(self._dashboard.well_ids())

    def source_path(self) -> str:
        return self._state.source.strip()

    def destination_path(self) -> str:
        return self._state.destination.strip()

    def set_source_path(self, path: str) -> None:
        self._src_field.set_path(path or "")
        self._scan_key = None
        self._refresh_source_facts()
        self.refresh_readout()

    def set_destination_path(self, path: str) -> None:
        self._dest_field.set_path(path or "")
        self._dest_user_set = bool((path or "").strip())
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

    def _plane_fields(self) -> dict:
        """The plane stride and pick, carried only while the *Z stacks* rows are offered (a flat source has none)."""
        if not self._state.z_offered:
            return {}
        pick = self._plane_pick.subset()
        return {"z_plane_stride": self._state.z_stride, "z_plane_indices": pick or (),
                "z_planes_ticked": pick is not None}

    def params(self) -> ConversionParams:
        return self.raw_fields().to_params()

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
    def set_well_fraction(self, well_id: str, done: int, total: int) -> None:
        self._dashboard.set_well_progress(well_id, done, total)

    def clear_well_fractions(self) -> None:
        self._dashboard.reset()

    def set_outcome(self, outcome: str, message: str = "") -> None:
        """Show how the run ended: ``done`` / ``failed`` / ``cancelled``."""
        if outcome == "done":
            self._dashboard.set_done(message)
        elif outcome == "cancelled":
            self._dashboard.set_cancelled(message)
        else:
            self._dashboard.set_failed(message)

    def clear_outcome(self) -> None:
        self._dashboard.clear_outcome()

    def set_progress(self, done: int, total: int) -> None:
        """Report the run's plane count — as text, deliberately not as the bar.

        The dashboard's bar counts **wells**: that is what its plate draws and
        what its rail tallies, and it is what every other Datasets dashboard
        puts there. The worker reports *planes*, which is a finer and more
        useful number but a different unit, and writing both to one bar is two
        writers with two denominators on one widget. Both numbers are worth
        having, so each goes where it means something.
        """
        if total <= 0:
            self._dashboard.set_status("")
            return
        self._dashboard.set_status(f"{done:,} of {total:,} image(s)")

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

    def show_open_in_analyze(self, dest_root: str) -> None:
        self._state.dest_root = dest_root
        self._binder.refresh()
        promote_open_button(self._open_btn, self._run_btn)

    # ── readout ──────────────────────────────────────────────────────────────
    def _set_reading(self, reading: bool) -> None:
        """Tell both pickers the source is being read (or no longer is)."""
        self._timepoint_pick.set_reading(reading)
        self._plane_pick.set_reading(reading)

    def _set_z_offered(self, offered: bool) -> None:
        """Show the *Z stacks* row when the file holds a stack, hide it when it does not."""
        if self._state.z_offered != offered:
            self._state.z_offered = offered
            self._binder.refresh()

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

    def is_scanning(self) -> bool:
        """True while a background source scan has yet to land.

        Public because a caller that drives this page — a test, or anything
        that wants to know whether the readout is settled — otherwise has to
        guess at a duration, and a guess is either a flake or a delay.
        """
        return self._scanning

    def stop_scanning(self) -> None:
        """Make any scan in flight land on the floor instead of on a widget.

        Bumps the generation, which every handler checks before it touches
        anything, and **keeps** the bridges: dropping them here is what the
        dict above exists to prevent, and a result that arrives after teardown
        must be free to arrive and be ignored rather than free the object it
        arrives on.
        """
        self._scan_generation += 1
        self._scanning = False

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

    def _set_verdict(self, text: str, tone: str) -> None:
        self._verdict.setText(text)
        text_roles.set_role(self._verdict, text_roles.HELP, tone=text_roles.FAILURE if tone == "error" else None)
        self._verdict.setVisible(bool(text))
        # Re-polish: an object name set after the widget is shown does not
        # repaint on its own, so the second verdict would wear the first's tone.
        with swallow("nd2 verdict restyle"):
            self._verdict.style().unpolish(self._verdict)
            self._verdict.style().polish(self._verdict)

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

    def _update_run_gate(self, ready: bool) -> None:
        # The destination is part of "can this run", not merely a hint under
        # its own field. Without this the buttons stayed live for a folder
        # already holding a converted plate, for a finished dataset, and for a
        # resume whose settings had changed — the run then refused on the
        # worker thread, and **Add to queue** put a job in the queue that was
        # guaranteed to fail. The OME-TIFF page has always gated on it.
        if ready and self._dest_rule(self.destination_path()):
            ready = False
        self._ready = bool(ready)
        enabled = ready and not self._running
        self._run_btn.setEnabled(enabled)
        self._queue_btn.setEnabled(enabled)

    def _can_convert(self) -> bool:
        return bool(getattr(self, "_ready", False))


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
