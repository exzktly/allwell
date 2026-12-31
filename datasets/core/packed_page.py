"""The half of a packed-file converter's page that the Convert CZI and Convert ND2 pages build the same way.

Hashing each method's normalised AST across ``datasets/czi_import/view.py`` and ``datasets/nd2_import/view.py`` found
twenty-eight methods byte-identical or identical but for the format's name in a string: the *Which well is which?* and
*Conversion options* blocks (``_build_params``, 96 lines), the channel-role block, the foot row, the status section, the
bound-control helpers, the Z-stack rows' two switches and the run gate. Each Z-stack row (planes picker, stride, the
plane fields of the params) was edited in both copies. They live here once, as a mixin the two pages list before their
other bases; what the pages still write themselves is what really differs: the scan (two stages for CZI, one for ND2),
the source rule and picker, CZI's *whole folder* box, and the readout.

A page names its format with two class attributes: ``_FORMAT`` (``"CZI"``, ``"ND2"``: the word the channel caption, the
log header and the verdict's suppression label use) and ``_DASHBOARD`` (its per-well plate map). A page must also
provide what the shared methods read: ``_state`` (a :class:`~datasets.core.packed_form.PackedFormState`), ``_binder``,
``_specs``, the signals ``runRequested`` / ``queueRequested``, ``refresh_readout`` and ``_dest_field`` / ``_source_field``.

The two pages' behaviour is exactly what it was before the extraction; ``tests/test_zstack_shared_converter_helpers.py`` holds that
both build through these methods.
"""

from __future__ import annotations

from typing import Any

from PySide6.QtWidgets import QHBoxLayout, QLabel, QVBoxLayout, QWidget

from core.safe import swallow
from datasets.core.tool_page import foot_row
from datasets.core.timepoint_picker import TimepointPicker
from datasets.core.z_plane_picker import ZPlanePicker, show_while_offered
from datasets.core.z_rows_page import ZRowsMixin
from ui import text_roles, theme
from ui.controls.binding import bound_of
from ui.controls.build import render_actions
from widgets._support import set_variant
from widgets.form_grid import FormGrid

#: Widths of the small numeric boxes. Named rather than written at the call site, both because ARCHITECTURE §8 asks for
#: it and because a literal passed through a helper's parameter is invisible to the pixel guard that enforces it.
_FIELD_W = 48
_ORIGIN_W = 56


class PackedConverterPage(ZRowsMixin):
    """The shared methods of a packed-file converter's page (see the module docstring for what a page supplies)."""

    _BIND = "packed"
    #: The format's name as the user reads it, set by each page.
    _FORMAT = ""
    #: The page's per-well plate map class, set by each page.
    _DASHBOARD: type
    #: The format's ``RawFields`` (each tool's own compute module defines it), set by each page.
    _RAW_FIELDS: type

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
            f"dataset there; the {self._FORMAT}'s channel names are always what goes into "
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
        self.build_log_header(outer, f"Convert {self._FORMAT} output")
        self._dashboard = self._DASHBOARD(self)
        # Picking wells on the plate is how a subset conversion is chosen. It
        # already shows the mapping the settings resolve to, so a selection
        # cannot name a well the source does not have. Nothing selected is the
        # whole plate.
        self._dashboard.wellsSelected.connect(self._on_readout_input_changed)
        outer.addWidget(self._dashboard)
        self.build_log_tail(outer, placeholder="Status will appear here.")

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

    def set_destination_path(self, path: str) -> None:
        self._dest_field.set_path(path or "")
        self._dest_user_set = bool((path or "").strip())
        self.refresh_readout()

    def raw_fields(self) -> Any:
        """The fields exactly as typed, for validation that can say what is missing."""
        return self._RAW_FIELDS(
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
            **self._extra_raw_fields(),
        )

    def _extra_raw_fields(self) -> dict:
        """What a page adds to its ``RawFields`` beyond the shared set (CZI's whole-folder box)."""
        return {}

    def set_params(self, params: Any) -> None:
        """Repopulate every field from *params* — the Job Queue's edit path."""
        if params.well_source in ("file", "grid"):
            self._put("well_source", params.well_source)
        self._put("rows", str(params.grid_rows or ""))
        self._put("cols", str(params.grid_cols or ""))
        self._put("origin", params.origin or "A01")
        self._put("fovs", "" if params.fovs_per_well is None
                                else str(params.fovs_per_well))
        self._put("workers", str(params.workers or ""))
        self._restore_timepoints(params)
        if params.direction in ("row", "col"):
            self._put("direction", params.direction)
        self._put("serpentine", bool(params.serpentine))
        self._put("experiment", params.experiment or "")
        self._restore_z_rows(params)
        self._dashboard.set_selected_wells(params.well_subset)
        self._restore_extra(params)
        self._grid_host.setVisible(self.well_source() == "grid")
        self.refresh_readout()

    def _restore_extra(self, params: Any) -> None:
        """What a page puts back beyond the shared set (CZI's whole-folder box)."""

    def run_plate(self):
        """The plate a conversion fills, and the dashboard holding it (``DatasetToolController._run_plate``)."""
        return self._dashboard.plate(), self._dashboard

    def set_well_fraction(self, well_id: str, done: int, total: int) -> None:
        self._dashboard.set_well_progress(well_id, done, total)

    def clear_well_fractions(self) -> None:
        self._dashboard.reset()

    def clear_outcome(self) -> None:
        self._dashboard.clear_outcome()

    def _set_reading(self, reading: bool) -> None:
        """Tell both pickers the source is being read (or no longer is)."""
        self._timepoint_pick.set_reading(reading)
        self._plane_pick.set_reading(reading)

    def _set_verdict(self, text: str, tone: str) -> None:
        self._verdict.setText(text)
        text_roles.set_role(self._verdict, text_roles.HELP, tone=text_roles.FAILURE if tone == "error" else None)
        self._verdict.setVisible(bool(text))
        # Re-polish: an object name set after the widget is shown does not
        # repaint on its own, so the second verdict would wear the first's tone.
        with swallow(f"{self._FORMAT.lower()} verdict restyle"):
            self._verdict.style().unpolish(self._verdict)
            self._verdict.style().polish(self._verdict)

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

    def set_running(self, running: bool) -> None:
        self._running = bool(running)
        self._run_btn.setText("Converting…" if running else "Convert")
        self._run_btn.setEnabled(not running and self._can_convert())
        self._queue_btn.setEnabled(not running and self._can_convert())
        if running:
            self._state.dest_root = ""
            set_variant(self._run_btn, "primary")
        # The form's boxes are specs and say so through their disabled reasons; these are what the page built.
        for widget in (*self._run_locked_widgets(), self._timepoint_pick, self._plane_pick):
            widget.setEnabled(not running)
        self._state.running = bool(running)
        self._binder.refresh()
        # Path fields lock rather than disable: ``setEnabled(False)`` dims the
        # path text too, which is the one piece of context someone watching a
        # long run most wants to read (see ``widgets/path_field.py``).
        self._dashboard.set_selection_enabled(not running)
        self._src_field.setLocked(running)
        self._dest_field.setLocked(running)

    def _run_locked_widgets(self) -> tuple[QWidget, ...]:
        """What a page adds to the widgets a run disables (CZI's whole-folder box and folder button)."""
        return ()

    def set_progress(self, done: int, total: int) -> None:
        """Report the run's image count — as text, deliberately not as the bar.

        The dashboard's bar counts **wells**: that is what its plate draws and
        what its rail tallies, and it is what every other Datasets dashboard
        puts there. The worker reports *images*, which is a finer and more
        useful number but a different unit, and writing both to one bar is two
        writers with two denominators on one widget — it reads "2 / 4" at the
        end of a two-well run that wrote four images, which is either number
        being wrong depending on which label is assumed. Both numbers are worth
        having, so each goes where it means something.
        """
        if total <= 0:
            self._dashboard.set_status("")
            return
        self._dashboard.set_status(f"{done:,} of {total:,} images")

    def _open_scan(self) -> int:
        """Start a new source scan and return its generation; a callback carrying an older one is ignored."""
        self._scan_generation += 1
        self._scanning = True
        # Release what has already been delivered. Safe here and nowhere else:
        # this runs from a GUI event, never from inside a handler.
        for key in list(self._scan_delivered):
            self._scan_bridges.pop(key, None)
            self._scan_delivered.discard(key)
        return self._scan_generation

    def _show_scan_failure(self, verdict: str) -> None:
        """Show that the current scan raised, after the page has dropped what it held of the last one.

        The scan key is deliberately **kept**. Clearing it looks like the fix for "a share that blinked leaves the
        page stuck", and it is a worse bug: with no key, the next ``refresh_readout`` — which a keystroke in the grid
        or experiment box triggers — starts another scan, which fails, which clears it again: one scan per character
        typed. Recovery is re-picking the source, which always rescans; a keystroke is not a request to go back to a
        filer that just refused.
        """
        self._scanning = False
        self._set_z_offered(False)
        self._readout.setText("")
        self._set_reading(False)
        self._set_verdict(verdict, "error")
        self._dashboard.set_wells([])
        self._update_run_gate(False)

    def _can_convert(self) -> bool:
        return bool(getattr(self, "_ready", False))

