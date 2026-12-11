"""Qt builder for the Convert OME-TIFF page (the main viewer area).

A source OME-TIFF picker + a destination-folder picker, the de-interleave
controls (well grid, FOVs per well, origin, serpentine direction, and — for a
single-image packed file — the frame order), a live readout of how the file will
split into wells × FOVs × timepoints, and an Analyze-style status view (a
progress bar + a collapsible raw log). On success an "Open dataset in Analyze"
button appears.

Pure view: it owns widgets and emits intent (``runRequested``,
``openInAnalyzeRequested``); the worker wiring lives in
:mod:`~datasets.ome_import.controller`. Colours/spacing come from the app QSS and
theme tokens — nothing hardcoded (CLAUDE.md §5).
"""

from __future__ import annotations

# Names used only in annotations. Under ``from __future__ import
# annotations`` these are never evaluated, so importing them for real would
# add startup cost and, for several of these, an import cycle.
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from datasets.ome_import.ome_import_compute import OmeLayout

from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QVBoxLayout,
    QWidget,
)

from datasets.core.tool_page import cards, foot_row, tool_page
from widgets.form_grid import FormGrid
from widgets.overflow_row import OverflowRow
from ui import theme
from datasets.core.log_panel import LogPanelMixin
from util.plate_grid import block_well_labels
from widgets._support import set_variant
from widgets.plate_geometry import (
    PLATE_ALIGNMENT,
    PLATE_MAX_HEIGHT,
    PLATE_MAX_WIDTH,
    apply_plate_geometry,
)
from widgets.plate_order_editor import PlateOrderEditor
from widgets.well_plate_selector import WellPlateSelector
from widgets.stage_path_view import StagePathView
from widgets.plate_progress import apply_outcome, fraction_or_none
from ui import text_roles
from datasets.ome_import.ome_import_compute import (
    ConversionParams,
    OmeImportError,
    RawFields,
    default_dest,
    destination_problem,
    infer_layout,
    oriented,
    resolved_params,
    resume_state,
    z_planes_phrase,
    stage_path_cycles,
    stage_path_for,
    suggest_layout,
    plan_conversion,
    read_layout,
    selection_target,
)
from datasets.core.channel_roles_row import ChannelRolesMixin
from datasets.core.dataset_fields import promote_open_button
from datasets.core.import_form import FormStore, follow
from datasets.ome_import.controls import build_specs
from datasets.ome_import.state import OmeImportState
from ui.controls import spec as k
from ui.controls.binding import Binder
from ui.controls.binding import bound_of
from ui.controls.build import build_control, render_actions
from datasets.core.timepoint_picker import TimepointPicker
from datasets.core.z_plane_picker import ZPlanePicker, show_while_offered
from ui import buttons
from widgets.field_fit import fit_field_width

# Widths of the small numeric boxes. Named, not written at the call site, both
# because ARCHITECTURE §8 asks for it and because a literal passed through a
# helper's parameter is invisible to the pixel guard that enforces it.
_FIELD_W = 48
_ORIGIN_W = 56
#: The button under the stage path that does what double-clicking it does.
PATH_FIT_TEXT = "Fit whole path"

def _is_destination(root) -> str:
    """The destination rule with no run in view — see `OmeImportPage._dest_rule`.

    `PathField` validates a path on its own, so this cannot see the source or
    the settings and therefore cannot see a resume. The page rebinds it to
    `_dest_rule` at build time, which can; this stays as the honest answer for
    a `PathField` used without one.
    """
    return destination_problem(root)





class OmeImportPage(ChannelRolesMixin, LogPanelMixin, QWidget):
    """The Convert OME-TIFF feature body."""

    runRequested = Signal()
    queueRequested = Signal()
    openInAnalyzeRequested = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._state = OmeImportState()
        self._binder = Binder(FormStore(
            self._state, "ome",
            intents={"open": lambda: self.openInAnalyzeRequested.emit(self._state.dest_root)}))
        self._specs = build_specs(pick_source=self._pick_source, pick_dest=self._pick_dest,
                                  dest_rule=self._dest_rule)
        self._layout_cache: dict[tuple[str, float], object] = {}
        self._dest_user_set = False
        self._running = False
        self._suggestion = None
        self._inferred = None
        self._inferred_key = None
        self._auto_apply_key = None
        # True while the plate's path is the file's answer rather than the
        # user's clicks. The two look identical to the plate and must not be
        # treated alike: a hand-drawn path *replaces* the grid controls, while
        # a suggested one is still steerable by them — otherwise a wrong guess
        # at the starting well cannot be corrected without first knowing to
        # press Clear path.
        self._order_from_file = False
        self._oriented_key = None
        self._oriented_layout = None
        self._logged_keys_for = None
        self._build_ui()
        self.refresh_readout()

    @property
    def _flip_x(self) -> bool:
        """Which way the stage's axes run against the plate. Not inferable — see `stage_layout.mirrored` — so it is
        the user's answer, held on the state so everything downstream of `_read_layout` sees one coordinate frame."""
        return self._state.flip_x

    @property
    def _flip_y(self) -> bool:
        return self._state.flip_y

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
        """Set a form field from code (a suggestion, a queued job): the state, the control showing it, and — when it
        changed — the readout, as the box's own change signal used to."""
        path = f"ome.{name}"
        changed = self._binder.store.read(path) != value
        self._binder.write(path, value)
        if changed:
            self.refresh_readout()

    # ── build ────────────────────────────────────────────────────────────────
    def _build_ui(self) -> None:
        # Wrap in a scroll area — see datasets/concatenate/view.py's
        # _build_ui for why (the acquisition-order plate above the status
        # section used to get crushed into whatever space the growing
        # progress/log area left it, with no way to scroll down to see
        # both). Qt's layout.addWidget() reparents regardless of any
        # constructor-passed parent, so the widgets below can keep passing
        # ``self`` without needing a bulk rewrite.
        scroll, outer = tool_page(
            self, "Convert OME-TIFF",
            "De-interleave a single packed OME-TIFF (every well, channel, "
            "z-plane and timepoint in one file) into a normal dataset folder of "
            "per-well images.",
            more="Z stacks are kept whole unless you choose Max projection "
            "only. Enter the imaged well grid so each serpentine stage "
            "position gets its well label, then open the result in Analyze to "
            "process it.")

        self._src_field = self._spec_widget("ome_source")
        self._src_field.changed.connect(self._on_source_changed)
        outer.addWidget(self._src_field)
        self._dest_field = self._spec_widget("ome_destination")
        self._dest_field.changed.connect(self._on_dest_changed)
        outer.addWidget(self._dest_field)

        self._build_params(outer)
        self._build_channels(outer)

        # Two labels, not one: what the file holds and what to aim for is
        # neutral context, while the pass/fail line below it changes tone.
        self._readout = QLabel("", self)
        self._readout.setProperty("textRole", "help")
        self._readout.setWordWrap(True)
        outer.addWidget(self._readout)
        self._verdict = QLabel("", self)
        self._verdict.setProperty("textRole", "help")
        self._verdict.setWordWrap(True)
        self._verdict.setVisible(False)
        outer.addWidget(self._verdict)

        # Workers belongs beside the action, not among the settings that
        # describe the plate: it changes how fast the conversion runs and
        # nothing about what comes out of it. A line of its own just above the
        # foot, not in it: the foot is a row of commands kept to one line
        # (``widgets.overflow_row``), and with a setting's label and field in
        # it the row needed more than a phone's width.
        workers_lbl = QLabel("Workers", self)
        self._workers_edit = self._spec_widget("ome_workers", width=_FIELD_W)
        workers_line = QHBoxLayout()
        workers_line.setContentsMargins(0, 0, 0, 0)
        workers_line.addStretch(1)
        workers_line.addWidget(workers_lbl)
        workers_line.addWidget(self._workers_edit)
        outer.addLayout(workers_line)
        # The foot row (datasets/core/tool_page.py): why it cannot run yet, Add to queue, the primary last.
        self._action_row = foot_row(self, "Convert", on_run=self.runRequested, on_queue=self.queueRequested,
                                    queue_tip="Add this conversion to the Job Queue instead of running it now.")
        outer.addWidget(self._action_row)
        # The page's rows in cards, as the design language's tool page has them (datasets/core/tool_page.py).
        cards(outer, ("Folders", 1, 2), ("Plate", 3, 9), ("Channels", 10, 11))

        # The readout and Convert/Queue buttons sit above the acquisition plate, not
        # below it -- every other Datasets page puts its primary action above
        # a capped plate map, and an uncapped PlateOrderEditor (see _build_plate)
        # used to push both off the bottom of the fold.
        self._build_plate(outer)

        self._build_status_section(outer)

        (self._open_btn,) = render_actions([self._specs["ome_open"]], self._binder)
        outer.addWidget(self._open_btn, 0, Qt.AlignLeft)
        outer.addStretch(1)
        self._binder.refresh()

    def _sub_heading(self, text: str, outer: QVBoxLayout) -> QLabel:
        """A section title inside the form, matching the Import Loose page."""
        label = QLabel(text, self)
        label.setProperty("textRole", "sectionHeading")
        outer.addWidget(label)
        return label

    def _build_params(self, outer: QVBoxLayout) -> None:
        """The two questions the settings answer, asked one at a time.

        These controls used to sit on one unlabelled row that mixed three
        unrelated kinds of thing — which wells were imaged, how each was
        sampled, and how many threads to spend — so nothing on screen said
        which of them the wells on the plate below actually came from. They are
        split by the question they answer, and the grid group carries a live
        note saying when it is not the input in force.
        """
        self._sub_heading("Which wells did you image?", outer)

        # Two rows, not one. They answer different questions — *which* block of
        # wells, and *in what order* the stage crossed it — and five controls on
        # one line read as a single setting with five boxes. The pair is wrapped
        # in one widget so the run lock, the visibility rules and the "ignored
        # while hand-drawn" note keep addressing them as the group they are.
        self._grid_row = QWidget(self)
        grid_stack = QVBoxLayout(self._grid_row)
        grid_stack.setContentsMargins(0, 0, 0, 0)
        grid_stack.setSpacing(theme.Spacing.sm)

        block_row = QWidget(self._grid_row)
        hl = QHBoxLayout(block_row)
        hl.setContentsMargins(0, 0, 0, 0)
        hl.setSpacing(theme.Spacing.md)
        # Two parts, each a caption with its fields, so a phone too narrow for the row stacks the parts and keeps
        # "1 × 1" on one line with its caption (``ui.phone_fit`` stacks the outermost row that overflows); one row
        # of six widgets was stacked into six lines, "1", "×" and "1" each on its own (UX review U15).
        grid_part = QWidget(block_row)
        gl = QHBoxLayout(grid_part)
        gl.setContentsMargins(0, 0, 0, 0)
        gl.setSpacing(theme.Spacing.md)
        gl.addWidget(QLabel("Grid (rows × cols)", grid_part))
        self._rows_edit = self._spec_widget("ome_rows", width=_FIELD_W)
        gl.addWidget(self._rows_edit)
        gl.addWidget(QLabel("×", grid_part))
        self._cols_edit = self._spec_widget("ome_cols", width=_FIELD_W)
        gl.addWidget(self._cols_edit)
        hl.addWidget(grid_part)
        origin_part = QWidget(block_row)
        orl = QHBoxLayout(origin_part)
        orl.setContentsMargins(0, 0, 0, 0)
        orl.setSpacing(theme.Spacing.md)
        orl.addWidget(QLabel("Origin", origin_part))
        self._origin_edit = self._spec_widget("ome_origin", width=_ORIGIN_W)
        orl.addWidget(self._origin_edit)
        hl.addWidget(origin_part)
        hl.addStretch(1)
        grid_stack.addWidget(block_row)

        order_row = QWidget(self._grid_row)
        ol = QHBoxLayout(order_row)
        ol.setContentsMargins(0, 0, 0, 0)
        ol.setSpacing(theme.Spacing.md)
        # Two parts, as the row above: a column too narrow for the row stacks the parts and keeps "Sweep" beside its
        # choice.
        sweep_part = QWidget(order_row)
        sl = QHBoxLayout(sweep_part)
        sl.setContentsMargins(0, 0, 0, 0)
        sl.setSpacing(theme.Spacing.md)
        sl.addWidget(QLabel("Sweep", sweep_part))
        self._direction_cb = self._spec_widget("ome_direction")
        sl.addWidget(self._direction_cb)
        ol.addWidget(sweep_part)
        # What happens at the end of each line. A raster read as a snake labels
        # every second line backwards — the right well count, every other row
        # mirrored — so it has to be answerable rather than assumed. Ticked by
        # default because a snake is the commoner pattern, and because that is
        # the order this page generated before it could be asked.
        self._snake_cb = self._spec_widget("ome_snake")
        ol.addWidget(self._snake_cb)
        ol.addStretch(1)
        grid_stack.addWidget(order_row)
        outer.addWidget(self._grid_row)

        # What the file's own stage coordinates say the layout is. Offered
        # rather than applied on sight: the coordinates fix the *shape* of the
        # imaged block, never which physical well its corner is (a microscope's
        # origin is its own), so silently filling the grid would state a well
        # mapping the file does not actually make.
        self._suggest_row = QWidget(self)
        sl = QHBoxLayout(self._suggest_row)
        sl.setContentsMargins(0, 0, 0, 0)
        sl.setSpacing(theme.Spacing.sm)
        self._suggest_label = QLabel("", self._suggest_row)
        self._suggest_label.setProperty("textRole", "help")
        self._suggest_label.setWordWrap(True)
        sl.addWidget(self._suggest_label, 1)
        self._suggest_btn = buttons.default("Apply again", self._suggest_row)
        self._suggest_btn.setToolTip(
            "Fill the grid, FOVs per well, serpentine direction, frame order "
            "and — when the metadata names it — the starting well, from the "
            "file's own contents. Applied automatically on a form you have not "
            "answered; press this to re-apply after editing."
        )
        self._suggest_btn.clicked.connect(self._apply_suggestion)
        sl.addWidget(self._suggest_btn)
        self._suggest_row.setVisible(False)
        outer.addWidget(self._suggest_row)

        # Shown only while a clicked path is in force, when the three controls
        # above are disabled and would otherwise look merely broken.
        self._grid_note = QLabel(
            "Ignored while the acquisition path is hand-drawn — press "
            "“Clear path” to go back to the grid.", self)
        self._grid_note.setProperty("textRole", "help")
        self._grid_note.setWordWrap(True)
        self._grid_note.setVisible(False)
        outer.addWidget(self._grid_note)

        self._file_order_note = QLabel(
            "This order came from the file. Change the origin to move it to another "
            "well, or click the plate to draw your own.", self)
        self._file_order_note.setProperty("textRole", "help")
        self._file_order_note.setWordWrap(True)
        self._file_order_note.setVisible(False)
        outer.addWidget(self._file_order_note)

        self._sub_heading("How was each well sampled?", outer)

        # A form grid, one setting a row (widgets.form_grid): on one line they held the page wider than a tool
        # page's column (Metrics.tool_page_w).
        row2 = FormGrid(self)
        self._fovs_edit = self._spec_widget("ome_fovs", width=_FIELD_W)
        row2.add_row("FOVs/well", self._fovs_edit)
        self._stride_edit = self._spec_widget("ome_stride", width=_FIELD_W)
        row2.add_row("Keep every nth timepoint", self._stride_edit)
        # Lists the source's own tokens once a plan resolves; until then it
        # holds whatever selection was restored, which the plan then checks.
        self._timepoint_pick = TimepointPicker(row2)
        self._timepoint_pick.changed.connect(
            lambda: self.refresh_readout())
        row2.add_row("Timepoints", self._timepoint_pick)
        # Shown once the file holds a stack (``z_offered``): a file of one plane has no choice to make.
        self._z_import_cb = self._spec_widget("ome_z_import")
        self._z_label = row2.add_row("Z stacks", self._z_import_cb)
        self._binder.attach_group(self._z_label, [bound_of(self._z_import_cb)])
        self._z_stride_edit = self._spec_widget("ome_z_stride", width=_FIELD_W)
        self._z_stride_label = row2.add_row("Keep every nth Z-plane", self._z_stride_edit)
        self._binder.attach_group(self._z_stride_label, [bound_of(self._z_stride_edit)])
        # Planes are listed by number; the params carry their 0-based indices.
        self._plane_pick = ZPlanePicker(row2)
        self._plane_pick.changed.connect(lambda: self.refresh_readout())
        self._plane_label = row2.add_row("Z-planes", self._plane_pick)
        show_while_offered(self._binder, lambda: self._state.z_offered, self._plane_label, self._plane_pick)
        self._frame_order_cb = self._spec_widget("ome_frame_order")
        self._order_label = row2.add_row("Frame order", self._frame_order_cb)
        self._binder.attach_group(self._order_label, [bound_of(self._frame_order_cb)])
        outer.addWidget(row2)

    def _build_plate(self, outer: QVBoxLayout) -> None:
        caption = QLabel(
            "Acquisition path — the numbered wells and arrow show the order stage "
            "positions map onto the plate. Enter a grid above to seed a serpentine "
            "path, or click wells here, in visit order, to define an arbitrary "
            "(even non-rectangular) ordering.",
            self,
        )
        caption.setProperty("textRole", "help")
        caption.setWordWrap(True)
        outer.addWidget(caption)

        self._plate = PlateOrderEditor(self)
        self._plate.orderChanged.connect(self._on_plate_order_changed)
        # The one sizing and placement rule every plate map in the app goes
        # through. The "editor" role hides the built-in action row (this page
        # carries its own Generate/Clear buttons below the plate), keeps the
        # plate interactive, and takes the shared size caps rather than this
        # page restating them as literals — which is how it ended up the one
        # plate whose numbers had to be kept in step with plate_geometry.py by
        # hand.
        apply_plate_geometry(self._plate, role="editor")
        outer.addWidget(self._plate, 0, PLATE_ALIGNMENT)

        # The stage's own travel, under the plate and at the plate's scale. The
        # plate can only say which well a position belongs to; every field of
        # view inside one well is the same cell there, so the order the stage
        # took through them — and how far off-centre they sit — has nowhere else
        # to appear.
        self._path_caption = QLabel(
            "Stage path — one dot per image, joined in acquisition order, "
            "anchored at the well the scan starts in. The tight clusters are "
            "the fields of view within one well.", self)
        self._path_caption.setProperty("textRole", "help")
        self._path_caption.setWordWrap(True)
        self._path_caption.setVisible(False)
        outer.addWidget(self._path_caption)

        self._path_view = StagePathView(self)
        self._path_view.setPlate(self._plate)
        # The shared caps, applied directly: `apply_plate_geometry` speaks to a
        # `WellPlateSelector`'s action row and selection model, which this view
        # has neither of. What it must share is the *size*, so that its cells
        # land under the plate's own.
        self._path_view.setMaximumWidth(PLATE_MAX_WIDTH)
        self._path_view.setMaximumHeight(PLATE_MAX_HEIGHT)
        self._path_view.setVisible(False)
        outer.addWidget(self._path_view, 0, PLATE_ALIGNMENT)
        # What a double click on the path does, as a button a user can see:
        # back to the whole run. Enabled only while the path is zoomed in.
        self._path_fit_btn = buttons.default(PATH_FIT_TEXT, self)
        self._path_fit_btn.setToolTip("Show the whole stage path again "
                                      "(double-clicking the path does the same)")
        self._path_fit_btn.setEnabled(False)
        self._path_fit_btn.setVisible(False)
        self._path_fit_btn.clicked.connect(lambda _=False: self._path_view.resetView())
        self._path_view.zoomChanged.connect(
            lambda zoom: self._path_fit_btn.setEnabled(zoom > 1.0))
        outer.addWidget(self._path_fit_btn, 0, PLATE_ALIGNMENT)

        # Which way the stage's axes run against the plate. A scan that swept
        # left to right can be written with X decreasing, and read straight it
        # comes out mirrored — every count right, nothing on screen broken, and
        # each image written into the horizontally opposite well.
        self._mirror_row = QWidget(self)
        ml = QHBoxLayout(self._mirror_row)
        ml.setContentsMargins(0, 0, 0, 0)
        ml.setSpacing(theme.Spacing.sm)
        mirror_label = QLabel("Mirror the stage coordinates", self)
        mirror_label.setProperty("textRole", "help")
        ml.addWidget(mirror_label)
        self._flip_x_cb = self._spec_widget("ome_flip_x", after=self._on_mirror_changed)
        self._flip_y_cb = self._spec_widget("ome_flip_y", after=self._on_mirror_changed)
        for box in (self._flip_x_cb, self._flip_y_cb):
            ml.addWidget(box)
        ml.addStretch(1)
        self._mirror_row.setVisible(False)
        outer.addWidget(self._mirror_row)

        btn_row = OverflowRow(self)            # one line at any width, what does not fit in a ⋯ menu
        self._seed_btn = buttons.default("Generate path from grid", btn_row)
        self._seed_btn.setToolTip(
            "Fill the plate with the serpentine path of the grid above, as an "
            "editable starting point."
        )
        self._seed_btn.clicked.connect(self._generate_path)
        btn_row.add(self._seed_btn)
        self._clear_path_btn = buttons.default("Clear path", btn_row)
        self._clear_path_btn.setToolTip(
            "Clear the clicked ordering and return to the live grid preview."
        )
        self._clear_path_btn.clicked.connect(self._plate.clear)
        btn_row.add(self._clear_path_btn)
        outer.addWidget(btn_row)
        self._build_subset_plate(outer)

    def _build_subset_plate(self, outer: QVBoxLayout) -> None:
        """A **second** plate, for choosing which of the mapped wells to write.

        Separate from the order editor above rather than a mode on it, because
        the two answer different questions and a click cannot mean both. The
        editor's plate defines *which stage position is which well* — an
        ordering that must account for every position the file holds, so
        leaving wells out of it changes the mapping and fails the
        divisibility check. This one leaves the mapping untouched and only
        says which of the resolved wells this run writes.

        The CZI and ND2 pages need no equivalent: their status dashboard
        already draws the resolved mapping, so the subset is picked there.
        This page has no dashboard — it reports on the acquisition plate it
        already draws — which is exactly why the subset needs a surface of its
        own here.
        """
        caption = QLabel(
            "Wells to convert — click to convert only part of the plate, or "
            "leave empty to convert all of it. The wells shown are the ones "
            "the mapping above resolves to. Converting the rest later into "
            "the same folder tops it up rather than starting again.", self)
        caption.setProperty("textRole", "help")
        caption.setWordWrap(True)
        outer.addWidget(caption)

        self._subset_plate = WellPlateSelector(self)
        apply_plate_geometry(self._subset_plate, role="picker")
        self._subset_plate.setSelectionRim(True)
        self._subset_plate.selectionChanged.connect(
            lambda _=None: self.refresh_readout())
        outer.addWidget(self._subset_plate, 0, PLATE_ALIGNMENT)

    def selected_wells(self) -> list[str]:
        """The wells picked for conversion, or ``[]`` for the whole plate."""
        return list(self._subset_plate.selectedWellIds())

    def _on_plate_order_changed(self, _order=None) -> None:
        """A click on the plate makes the order the user's, not the file's."""
        self._order_from_file = False
        self.refresh_readout()

    def _generate_path(self) -> None:
        labels = self._serpentine_seed()
        if labels:
            self._plate.set_order(labels)
            self.refresh_readout()

    def _serpentine_seed(self) -> list[str]:
        """The grid's serpentine well labels, or ``[]`` if the grid is invalid."""
        rows = _as_int(self._state.rows)
        cols = _as_int(self._state.cols)
        if rows <= 0 or cols <= 0:
            return []
        try:
            return block_well_labels(
                rows, cols,
                origin=self._state.origin.strip() or "A01",
                direction=str(self._state.direction or "row"),
                serpentine=self._state.snake,
            )
        except ValueError:
            return []

    def _build_channels(self, outer: QVBoxLayout) -> None:
        self.init_channel_roles()
        self._channels_caption = QLabel(
            "Channel roles — assign each channel a role (seeded from its name). "
            "These pre-fill Analyze's channel tokens when you open the dataset "
            "there; the OME channel names are always written into the filenames.",
            self,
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



    def _build_status_section(self, outer: QVBoxLayout) -> None:
        self.build_log_header(outer, "Convert output")

        self._progress = QProgressBar(self)
        self._progress.setRange(0, 100)
        self._progress.setValue(0)
        # Hidden until a conversion actually starts. An idle bar reading 0%
        # from the moment the page loads describes a run that has not been
        # asked for — the same "reads as a stuck state" problem every other
        # Datasets page's status strip was fixed against.
        self._progress.setVisible(False)
        outer.addWidget(self._progress)

        # How a finished run says how it went. Every other Datasets tool has a
        # dashboard whose headline carries this; this page reports on the
        # acquisition plate it already draws, so it had a progress bar and
        # nothing else — a failed conversion changed nothing on screen and left
        # its only account in the raw log, which is hidden by default. That is a
        # run that failed looking exactly like a run that did not.
        self._outcome_label = QLabel("", self)
        self._outcome_label.setWordWrap(True)
        self._outcome_label.setVisible(False)
        outer.addWidget(self._outcome_label)

        self.build_log_tail(outer, placeholder="Status will appear here.")

    def _pick_source(self, current: str, parent: QWidget | None = None) -> str:
        f, _ = QFileDialog.getOpenFileName(
            parent or self, "Select OME-TIFF file", current or "",
            "OME-TIFF (*.ome.tif *.ome.tiff);;All files (*)",
        )
        return f

    def _pick_dest(self, current: str, parent: QWidget | None = None) -> str:
        return QFileDialog.getExistingDirectory(
            parent or self, "Select destination folder", current or "",
            QFileDialog.ShowDirsOnly | QFileDialog.DontResolveSymlinks,
        )

    def _on_source_changed(self) -> None:
        set_variant(self._run_btn, "primary")
        # Auto-fill the destination the first time (unless the user set one).
        if self._state.source and not self._dest_user_set:
            self._dest_field.set_path(str(default_dest(self._state.source)))
        self.refresh_readout()
        # Then, once, whatever the file itself answers — here rather than inside
        # ``refresh_readout``, which is re-entrant: applying a suggestion edits
        # fields that call it again, and the outer pass would finish by writing
        # a readout computed from the form as it stood *before* the apply.
        # A form the user has answered is never overwritten.
        layout = self._read_layout(self._state.source)
        if (self._suggestion is not None and layout is not None
                and self._auto_apply_key != id(layout) and self._untouched()):
            self._auto_apply_key = id(layout)
            self._apply_suggestion()

    def _on_dest_changed(self) -> None:
        self._dest_user_set = True
        self.refresh_readout()

    # ── public API used by the controller ────────────────────────────────────
    def source_path(self) -> str:
        return self._state.source

    def destination_path(self) -> str:
        return self._state.destination

    def set_source_path(self, path: str) -> None:
        """Programmatic set (job-queue ``show_job``) — unlike ``_browse()``,
        does not flip ``_dest_user_set``, so a later change still auto-fills
        the destination exactly as an interactive pick would."""
        self._src_field.set_path(path)
        self.refresh_readout()

    def set_destination_path(self, path: str) -> None:
        self._dest_user_set = True
        self._dest_field.set_path(path)
        self.refresh_readout()

    def raw_fields(self) -> RawFields:
        """The form exactly as typed. Every reading of it goes through here.

        ``well_order`` is populated **only** from a hand-drawn path. The plate
        also shows the grid's serpentine as a live preview, and that preview
        sits in the same path the user clicks into — reading it back as an input
        made the grid's own wells positions 1..n of an order the user thought
        they were defining from scratch.
        """
        plate = getattr(self, "_plate", None)
        hand_drawn = plate is not None and plate.is_dirty()
        return RawFields(
            rows=self._state.rows,
            cols=self._state.cols,
            fovs=self._state.fovs,
            timepoint_stride=self._state.stride,
            timepoint_subset=self._timepoint_pick.subset() or (),
            timepoints_ticked=self._timepoint_pick.subset() is not None,
            origin=self._state.origin,
            workers=self._state.workers,
            direction=str(self._state.direction or "row"),
            serpentine=self._state.snake,
            frame_order=str(self._state.frame_order or "single"),
            # Only a stacked file is asked: a flat one carries no choice into its params, so its run marker has no
            # key an earlier marker lacks and an interrupted run still resumes.
            z_import=self._state.z_import if self._state.z_offered else None,
            **self._plane_fields(),
            well_order=tuple(plate.order()) if hand_drawn else (),
            well_subset=tuple(self.selected_wells()),
        )

    def params(self) -> ConversionParams:
        return self.raw_fields().to_params()

    def set_params(self, params: ConversionParams) -> None:
        """Restores every field ``params()`` reads from — the job-queue
        counterpart to ``params()``, used by ``show_job`` to repopulate a
        queued conversion's settings."""
        self._put("rows", str(params.grid_rows))
        self._put("cols", str(params.grid_cols))
        self._put("origin", params.origin or "A01")
        if params.direction in ("row", "col"):
            self._put("direction", params.direction)
        self._put("fovs", str(params.fovs_per_well) if params.fovs_per_well else "")
        if params.frame_order in ("single", "pos_in_time", "time_in_pos"):
            self._put("frame_order", params.frame_order)
        self._put("workers", str(params.workers) if params.workers else "")
        # A job that carries a Z choice came from a stacked file, so the choice stands whatever the next readout says
        # (a queued job is shown and launched back to back).
        self._state.z_offered = params.z_import is not None
        self._put("z_import", params.z_import or "kept")
        self._put("z_stride", "" if params.z_plane_stride in (0, 1) else str(params.z_plane_stride))
        self._plane_pick.set_subset(params.z_plane_indices)
        self._put("stride", "" if params.timepoint_stride in (0, 1) else str(params.timepoint_stride))
        self._timepoint_pick.set_subset(params.timepoint_subset)
        if params.well_order:
            self._plate.set_order(list(params.well_order))
        else:
            self._plate.clear()
        self._subset_plate.setSelectedWellIds(list(params.well_subset))
        self.refresh_readout()

    def set_well_fraction(self, well_id: str, done: int, total: int) -> None:
        """Fill *well_id*'s dial on the acquisition plate.

        The plate that defines the visit order doubles as the progress view
        while a conversion runs, the same way Subset's well picker does — the
        wells on it are exactly the wells being written, so a second plate map
        would be a copy of this one.

        A finished well is recoloured, not merely filled. The dial paints its
        done wedge in the well's own state colour, and a well on the
        acquisition path is already lit in that same accent — so at 100% the
        two converge and a well that has just been written looks exactly like
        one that has not been started. Measured on the rendered plate: #6683f1
        against #627ee7. Green is the app's finished colour, and it is what the
        dial then draws itself in.
        """
        fraction = fraction_or_none(done, total)
        self._plate.setWellFraction(well_id, fraction)
        if fraction is not None and fraction >= 1.0:
            self._plate.setWellColor(well_id, theme.Colors.success)

    def clear_well_fractions(self) -> None:
        self._plate.clearWellFractions()
        # The finished-well colours go with them. They are this page's own
        # marks, set only by `set_well_fraction`, and a second run that opened
        # on a plate still green from the first would show every well done
        # before it had written anything.
        self._plate.clearWellColors()

    def set_outcome(self, outcome: str, message: str = "") -> None:
        """Show how the run ended: ``done`` / ``failed`` / ``cancelled``.

        Shares its wording and tone with every Datasets dashboard's headline
        (``widgets.plate_progress.apply_outcome``) so the same conversion
        reported here and in the Job Queue reads the same way.
        """
        apply_outcome(self._outcome_label, outcome, message)
        self._outcome_label.setVisible(True)
        if outcome != "done":
            # A run that never counted its planes left the bar indeterminate, so
            # it goes on sweeping after the run is over — the one thing on the
            # page still claiming work is happening. Land it empty and still.
            self._progress.setRange(0, 1)
            self._progress.setValue(0)
            # The last run's "N of M images" would otherwise stay painted over an empty bar.
            self._progress.resetFormat()

    def clear_outcome(self) -> None:
        """Drop the previous run's verdict — a new run has not ended yet."""
        self._outcome_label.setText("")
        self._outcome_label.setToolTip("")
        text_roles.set_tone(self._outcome_label, None)     # the verdict's tone, set by ``apply_outcome``
        self._outcome_label.setVisible(False)

    def set_progress(self, done: int, total: int) -> None:
        if total <= 0:
            self._progress.setRange(0, 0)  # indeterminate
            self._progress.resetFormat()
            return
        self._progress.setRange(0, total)
        self._progress.setValue(done)
        # Spelled out, not Qt's `%v`, which does not group digits: the count of images written reads the same
        # on all three converters' pages.
        self._progress.setFormat(f"{done:,} of {total:,} images")

    def set_running(self, running: bool) -> None:
        self._running = bool(running)
        self._run_btn.setText("Converting…" if running else "Convert")
        self._run_btn.setEnabled(not running and self._can_convert())
        self._queue_btn.setEnabled(not running and self._can_convert())
        # The bar appears with the run and stays afterwards to show the result;
        # what it must not do is sit at 0% before anything has been asked for.
        if running:
            self._progress.setVisible(True)
            self._state.dest_root = ""
            set_variant(self._run_btn, "primary")
        # Locked for the run's duration — the plate is the progress display
        # now, and a click would edit the very order being converted. Every
        # input that *redraws* that plate is locked with it: a grid edit
        # mid-run re-seeds the preview, so the plate would show wells that are
        # not being written, with their dials wiped, while the conversion
        # carries on against the order it actually started with.
        self._plate.setEnabled(not running)
        # The form's own boxes are specs and say so through their disabled reasons; these are what the page built.
        for w in (self._timepoint_pick, self._plane_pick, self._seed_btn, self._clear_path_btn, self._suggest_btn, self._mirror_row):
            w.setEnabled(not running)
        self._state.running = bool(running)
        self._binder.refresh()
        # Path fields lock rather than disable: `setEnabled(False)` dims the
        # path text too, which is the one piece of context someone watching a
        # long run most wants to read (see `widgets/path_field.py`).
        # Locked while running for the same reason the other two pages lock
        # theirs: a selection changed mid-run would describe a conversion
        # other than the one in flight.
        #
        # ``setEnabled`` rather than a passive selection mode, which leaves the
        # plate's own "All 96" and "Invert" buttons live — the existing lock
        # guard caught exactly that. Dimming is right here and wrong for the
        # plate above, because this one is not the progress display: nothing on
        # it needs reading while a run is in flight.
        self._subset_plate.setEnabled(not running)
        self._src_field.setLocked(running)
        self._dest_field.setLocked(running)

    def show_open_in_analyze(self, dest_root: str) -> None:
        self._state.dest_root = dest_root
        self._binder.refresh()
        promote_open_button(self._open_btn, self._run_btn)

    def _offer_z_choice(self) -> None:
        """Show the *Z stacks* row when the file's deepest position holds a stack, from the file itself.

        Before the form is read, because ``raw_fields`` carries the choice only while it is offered. A file that
        cannot be read leaves the row as it was (a queued job shown ahead of its file keeps its choice); no source
        hides it.
        """
        src = self._state.source if hasattr(self, "_src_field") else ""
        layout = self._read_layout(src) if src else None
        if not src:
            self._state.z_offered = False
        elif layout is not None:
            self._state.z_offered = layout.z_depths()[1] > 1

    def _plane_fields(self) -> dict:
        """The plane stride and pick, carried only while the *Z stacks* rows are offered (a flat file has none)."""
        if not self._state.z_offered:
            return {}
        pick = self._plane_pick.subset()
        return {"z_plane_stride": self._state.z_stride, "z_plane_indices": pick or (),
                "z_planes_ticked": pick is not None}

    def refresh_readout(self) -> None:
        """Recompute the readout, the live/dead field state and the Run gate."""
        # Keep the plate a live serpentine preview of the grid until the user
        # hand-draws an order (dirty); ``set_preview`` is a no-op once dirty, so
        # a clicked ordering is never clobbered by a grid edit. Never while a
        # conversion is running: the plate is the progress display then, and
        # re-seeding it would swap the wells being reported on for the ones the
        # grid fields currently describe, dials and all.
        if self._running:
            return
        self._reposition_file_order()
        self._offer_z_choice()
        fields = self.raw_fields()
        self._apply_order_source(fields.hand_drawn)
        if not self._plate.is_dirty():
            self._plate.set_preview(self._serpentine_seed())
        # The subset plate offers exactly the wells the mapping resolves to, so
        # a selection cannot name one the run will not produce. Enabling only
        # those also makes the plate a second statement of the mapping, which
        # is the check the CZI and ND2 dashboards give for free.
        mapped = (list(fields.well_order) if fields.hand_drawn
                  else self._serpentine_seed())
        self._subset_plate.setEnabledWells(mapped)
        src = self._state.source if hasattr(self, "_src_field") else ""
        single = False
        head = ""
        verdict = ""
        tone = None
        can = False
        layout = self._read_layout(src) if src else None
        if hasattr(self, "_channels_host"):
            self._rebuild_channels(layout.channel_names if layout else [])
        self._refresh_suggestion(layout)
        # A stack of positions names its timepoints itself, so they are listed
        # from the read rather than from the plan — a grid field refused below
        # is fixed on this page, and an empty picker hid what the file held
        # while the user did it. A single image's timepoints are frames split
        # by the grid, so only a plan can count those (``plan_conversion``).
        if layout is not None and not layout.single_image:
            self._timepoint_pick.set_source_tokens(layout.timepoint_tokens)
        shallowest, deepest = layout.z_depths() if layout is not None else (1, 1)
        # Every plane of the deepest position is listed; one a shallower position lacks is marked.
        self._plane_pick.set_source_keys(range(deepest) if deepest > 1 else (), partial=range(shallowest, deepest))
        problems = fields.problems()
        # The Z choice resolved against this file, as the run resolves it: the destination
        # verdict and the resume hint then judge the folder by what the run would write.
        run_params = fields.to_params()
        if layout is not None:
            run_params = resolved_params(run_params, layout)
        dest_problem = destination_problem(self._state.destination, src, run_params)
        resume = (
            resume_state(self._state.destination, src, run_params)
            if src and self._state.destination else None
        )
        if src and layout is None:
            verdict, tone = "Could not read this file as an OME-TIFF.", text_roles.FAILURE
        elif problems:
            # Malformed boxes are answered before the file is consulted: a plan
            # built on values the page had to guess at describes a run nobody
            # asked for.
            verdict, tone = "  ".join(problems), text_roles.ATTENTION
        elif src and layout is not None:
            single = layout.single_image
            params = fields.to_params()
            head = (
                f"single image: {layout.n_frames} frame(s)"
                if single else f"{layout.n_positions} position(s)"
            ) + f" · {layout.size_c} channel(s)"
            z_phrase = z_planes_phrase(layout)
            if z_phrase:
                head += f" · {z_phrase}"
            # Metadata-derived target: how many wells to place (read on load,
            # before any grid is entered) so the user is guided, not just
            # error-checked at the end.
            head += "\n" + selection_target(layout, params).hint()
            if resume is not None and resume.resumable:
                head += "\n" + resume.hint()
            try:
                plan = plan_conversion(layout, params)
                self._timepoint_pick.set_source_tokens(
                    plan.source_timepoint_tokens)
                # The timing note rides with the summary rather than waiting
                # for the run log: a plate whose timepoints lost their elapsed
                # hours is a dataset with no time axis in Review, and the
                # moment to find that out is while it can still be re-exported.
                verdict = "  ".join(
                    part for part in (plan.summary(), plan.timepoint_warning)
                    if part)
                tone = None
                can = bool(self._state.destination) and not dest_problem
            except OmeImportError as exc:
                if exc.source_timepoint_tokens:      # a ticked timepoint the source lacks is then marked missing
                    self._timepoint_pick.set_source_tokens(exc.source_timepoint_tokens)
                verdict, tone = str(exc), text_roles.FAILURE
        self._state.frame_order_offered = single
        self._binder.refresh()
        self._readout.setText(head)
        self._readout.setVisible(bool(head))
        self._set_verdict(verdict, tone)
        self._run_btn.setEnabled(can)
        self._queue_btn.setEnabled(can)

    def _inferred_for(self, layout) -> OmeLayout | None:
        """The stage-coordinate layout for *layout*, computed once per file.

        Keyed on the layout object, which ``_read_layout`` already caches per
        (path, mtime): the inference is a function of the file, while this
        page recomputes its readout on every keystroke in every box.
        """
        if layout is None:
            self._inferred_key = None
            return None
        # `!=`, not `is not`: `id()` returns a large int, and two equal large
        # ints are not the same object, so an identity test never matches and
        # the cache recomputes every time — which is what it is here to avoid.
        if self._inferred_key != id(layout):
            self._inferred_key = id(layout)
            self._inferred = infer_layout(layout)
        return self._inferred

    def _reposition_file_order(self) -> None:
        """Move the file's own order to the Origin the user has typed.

        The coordinates fix the scan's *shape* and, when they are stated in the
        plate's frame, its place too — but the place is the one thing they can
        get wrong (a scope-framed file that happens to look plate-framed), and
        only the user can see it. Editing Origin re-places the same order rather
        than being ignored, which is what a disabled box would amount to.
        """
        if not (self._order_from_file and self._plate.is_dirty()):
            return
        origin = self._state.origin.strip() or "A01"
        current = self._plate.order()
        if current and current[0] == origin:
            return
        layout = self._read_layout(self._state.source)
        if layout is None:
            return
        moved = suggest_layout(layout, origin, inferred=self._inferred_for(layout))
        if moved is None or not moved.well_order:
            return
        self._plate.set_order(list(moved.well_order))
        self._order_from_file = True

    def _dest_rule(self, root) -> str:
        """The destination field's own hint, aware of the run being set up.

        Bound rather than free (`_is_destination`) because the folder holding
        this conversion's own interrupted output is a resume, not a problem —
        and a red "choose an empty folder" under a readout that says the run
        will resume is the page contradicting itself.
        """
        source = self._state.source if hasattr(self, "_src_field") else ""
        if not source:
            return destination_problem(root)
        params = self.raw_fields().to_params()
        # Resolved against the file this source names (the layout cache is keyed on the path,
        # so it is never another file's), so the field and the verdict beside it judge an
        # interrupted stacked folder alike.
        layout = self._read_layout(source)
        if layout is not None:
            params = resolved_params(params, layout)
        return destination_problem(root, source, params)

    def _log_metadata_sample(self, layout) -> None:
        """Put the file's own metadata keys in the log, once per file.

        The one thing a user can send back when a file yields no layout: the
        keys are what say whether the coordinates are absent or merely spelled
        in a way nothing here matches yet.
        """
        if getattr(self, "_logged_keys_for", None) == id(layout):
            return
        self._logged_keys_for = id(layout)
        if not layout.metadata_key_sample:
            self.append_log("[ome] This file carries no key/value metadata "
                            "beyond its OME-XML.")
            return
        self.append_log("[ome] No stage coordinates found. A sample of the "
                        "metadata keys this file does carry:")
        for key in layout.metadata_key_sample:
            self.append_log(f"    {key}")

    def _refresh_suggestion(self, layout) -> None:
        """Offer the layout the file's stage coordinates describe, if any."""
        inferred = self._inferred_for(layout)
        # Drawn from the coordinates alone, so it survives an origin the
        # suggestion cannot place: the picture needs a scale, not a placement.
        self._refresh_path(layout)
        self._suggestion = (
            suggest_layout(layout, self._state.origin.strip() or "A01",
                           inferred=inferred)
            if layout is not None else None
        )
        if self._suggestion is None:
            # Say why nothing filled itself in. Without this the page simply
            # offers nothing, and a file that cannot be read this way looks the
            # same as one the feature forgot to look at.
            inferred = self._inferred_for(layout) if layout is not None else None
            if inferred is not None:
                # Coordinates were read and *did* describe a grid — one that
                # cannot be a 96-well plate, so `place` refused it and there is
                # nothing to offer. Saying nothing here is the worst of the
                # three: the path draws, overflows, and the form stays empty
                # with no account of why.
                self._suggest_label.setText(
                    f"↳ The stage coordinates describe a {inferred.rows}×"
                    f"{inferred.cols} block of {inferred.n_wells} positions, "
                    "which is not a 96-well plate — so the grid was not filled "
                    "in. The spacing read between wells is most likely the "
                    "spacing between fields of view instead. Enter the grid and "
                    "FOVs per well yourself; the path drawn below still shows "
                    "the shape of the run.")
                self._suggest_btn.setVisible(False)
                self._suggest_row.setVisible(True)
                return
            if layout is not None and layout.stage_positions:
                # Coordinates are in the file but do not describe a plate scan.
                # A shape with wells skipped is read and offered as a path, so
                # what is left here is a run whose wells hold *different*
                # numbers of fields — which no single FOVs-per-well setting can
                # express — or coordinates with no usable spacing at all.
                # Refusing to guess is right; refusing *silently* leaves a file
                # that clearly holds positions looking like one that holds none.
                self._suggest_label.setText(
                    f"↳ This file records {len(layout.stage_positions)} stage "
                    "position(s), but they do not describe a plate scan: its "
                    "wells hold different numbers of fields, its rows and "
                    "columns are not on one spacing, or the coordinates say "
                    "nothing about a well grid at all. A shape with wells "
                    "skipped is fine and would have been read — this is not "
                    "that. Enter the grid and FOVs per well below.")
                self._suggest_btn.setVisible(False)
                self._suggest_row.setVisible(True)
                return
            if layout is not None and not layout.stage_positions:
                held = ", ".join(f"{name} ({count})" for name, count
                                 in sorted(layout.metadata_blocks.items())) or "none"
                self._suggest_label.setText(
                    "↳ This file records no stage coordinates in either its OME "
                    "metadata or the instrument's own, so the well grid cannot be "
                    "read from it — enter the grid and FOVs per well below. "
                    f"Metadata it does carry: {held}. Open Show raw log for a "
                    "sample of its keys.")
                self._log_metadata_sample(layout)
                self._suggest_btn.setVisible(False)
                self._suggest_row.setVisible(True)
            else:
                self._suggest_row.setVisible(False)
            return
        self._suggest_btn.setVisible(True)
        self._suggest_label.setText(
            f"↳ Read from the file: {self._suggestion.describe()}."
        )
        self._suggest_row.setVisible(True)

    def _refresh_path(self, layout) -> None:
        """Redraw the stage path, anchored where the run will actually start.

        The anchor is the first well of whatever ordering is in force — the
        clicked path's first click, else the Origin field — because that is the
        well the user has said position 1 lands in, and the file's coordinates
        only fix the shape that follows from it.
        """
        order = self._plate.order() if self._plate.is_dirty() else []
        anchor = order[0] if order else (self._state.origin.strip() or "A01")
        points = (stage_path_for(layout, anchor,
                                 inferred=self._inferred_for(layout))
                  if layout is not None else [])
        self._path_view.setPath(points)
        self._path_view.setVisible(bool(points))
        self._path_caption.setVisible(bool(points))
        self._path_fit_btn.setVisible(bool(points))
        # The mirror control belongs to the drawing: with no coordinates there is
        # nothing to reflect, and a live control over an empty box invites the
        # user to answer a question the file never asked.
        self._mirror_row.setVisible(bool(points))
        if points:
            # The view falls back to fitting the whole path in its box when the
            # path does not fit a plate, which happens when the well pitch read
            # out of the coordinates is too small. Say so: a drawing that is no
            # longer one-cell-per-well must not be read as one, and the reason
            # it happened is usually the layout being wrong too.
            drawn, total = stage_path_cycles(layout)
            # A drawing that quietly shows a twelfth of the file's coordinates
            # must say so in the picture's own caption, not only in the code
            # that decided it.
            repeats = (f" The file holds {total} coordinates that repeat this "
                       f"route; only the first visit to each of the {drawn} "
                       "places is drawn, so this is one cycle of a timelapse "
                       "rather than every frame."
                       if total > drawn else "")
            self._path_caption.setText(
                "Stage path — one dot per image, joined in acquisition order. "
                + ("This run does not fit a 96-well plate at the well spacing "
                   "read from the file, so it is scaled to fit and a square is "
                   "no longer a well — check the grid and FOVs per well."
                   if self._path_view.isFitted() else
                   "The tight clusters are the fields of view within one well.")
                + repeats
                + " Scroll to zoom, drag to move, double-click to fit; the "
                  "positions number themselves once there is room.")

    def _apply_suggestion(self) -> None:
        """Fill every control the file's own metadata can answer.

        Channels and their names arrive from the OME-XML already; this fills the
        rest — grid, FOVs per well, sweep direction, how the frame sequence
        splits into positions and timepoints, and, when a ``StageLabel`` names
        it, the well the scan starts in. What is left for the user is the
        starting well on a file whose metadata does not name one, because
        nothing in an OME-TIFF says where on the *plate* the stage was.
        """
        suggestion = getattr(self, "_suggestion", None)
        if suggestion is None:
            return
        if suggestion.origin:
            self._put("origin", suggestion.origin)
            # Re-read at that origin before applying the rest: the order was
            # placed against whatever the box said a moment ago, and the box
            # has just been answered by the file.
            layout = self._read_layout(self._state.source)
            if layout is not None:
                suggestion = suggest_layout(
                    layout, suggestion.origin,
                    inferred=self._inferred_for(layout)) or suggestion
                self._suggestion = suggestion
        if suggestion.frame_order:
            if suggestion.frame_order in ("single", "pos_in_time", "time_in_pos"):
                self._put("frame_order", suggestion.frame_order)
        if suggestion.well_order:
            # A path the grid cannot express, handed over as an owned order —
            # but marked as the file's rather than the user's, so the grid and
            # Origin controls stay live over it.
            self._plate.set_order(list(suggestion.well_order))
            self._order_from_file = True
        else:
            self._plate.clear()
            self._order_from_file = False
            self._put("rows", str(suggestion.rows))
            self._put("cols", str(suggestion.cols))
            self._put("snake", bool(suggestion.serpentine))
            if suggestion.direction in ("row", "col"):
                self._put("direction", suggestion.direction)
        self._put("fovs", str(suggestion.fovs_per_well))
        self.refresh_readout()

    def _untouched(self) -> bool:
        """True while the form still holds only its defaults.

        A suggestion applies itself on a fresh file and never over an answer the
        user has given — the file's metadata is better than the defaults it
        would replace, and worse than anything typed on purpose.
        """
        return (
            self._state.rows.strip() in ("", "1")
            and self._state.cols.strip() in ("", "1")
            and not self._state.fovs.strip()
            and self._state.origin.strip() in ("", "A01")
            and not self._plate.is_dirty()
        )

    def _set_verdict(self, text: str, tone: str | None) -> None:
        """Show the pass/fail line as help text in its own tone: none, ``ATTENTION`` or ``FAILURE``.

        A refusal and a green ✓ used to be the same muted grey, differing by one
        glyph, while every sibling page paints a blocked run red. The tone is a
        property the application sheet reads (``ui/text_roles.py``), so the
        colours stay in the QSS where the rest of the app's are (CLAUDE.md §5).
        """
        self._verdict.setText(text)
        self._verdict.setVisible(bool(text))
        text_roles.set_role(self._verdict, text_roles.HELP, tone=tone)

    def _apply_order_source(self, hand_drawn: bool) -> None:
        """Grey out the grid controls when a clicked path is what will be used.

        The grid, origin and serpentine direction describe one way of producing
        the acquisition order and a hand-drawn path replaces all three. Left
        enabled they accept input and discard it, which is what made this row
        confusing: the user fills in a grid, clicks a path, and the fields keep
        showing values that no longer reach the conversion.
        """
        clicked = hand_drawn and not self._order_from_file
        # The grid, direction and origin say so through their disabled reason (``datasets.ome_import.controls``).
        # Origin stays live even for the file's own order: it is the one answer an inference can get wrong in a way
        # only the user can see, so it must always be correctable in place.
        self._state.path_clicked = clicked
        self._binder.refresh()
        self._grid_note.setVisible(clicked)
        self._file_order_note.setVisible(hand_drawn and self._order_from_file)

    # ── internals ────────────────────────────────────────────────────────────
    def _can_convert(self) -> bool:
        src = self._state.source
        if not src or not self._state.destination:
            return False
        layout = self._read_layout(src)
        if layout is None:
            return False
        try:
            plan_conversion(layout, self.params())
        except OmeImportError:
            return False
        return True

    def _read_layout(self, src: str) -> OmeLayout | None:
        try:
            key = (src, Path(src).stat().st_mtime)
        except OSError:
            return None
        if key in self._layout_cache:
            return self._oriented(self._layout_cache[key])
        try:
            layout = read_layout(src)
        except OmeImportError:
            layout = None
        self._layout_cache[key] = layout
        return self._oriented(layout)

    def _oriented(self, layout) -> OmeLayout | None:
        """*layout* in the coordinate frame the mirror checkboxes describe.

        Applied here, at the page's one read of the file, so the inference, the
        suggested grid, the frame order, the drawn map and the wells a run
        writes cannot disagree about which way the stage ran. Mirroring only the
        drawing would leave the picture the user checks the layout against
        contradicting the layout the conversion uses.

        Cached on ``(id(layout), flips)`` because `_inferred_for` keys its own
        far more expensive result on the identity of what this returns: a fresh
        object per call would defeat it and re-infer on every keystroke.
        """
        if layout is None:
            return None
        key = (id(layout), self._flip_x, self._flip_y)
        if self._oriented_key != key:
            self._oriented_key = key
            self._oriented_layout = oriented(layout, flip_x=self._flip_x,
                                             flip_y=self._flip_y)
        return self._oriented_layout

    def _on_mirror_changed(self) -> None:
        """Re-read the file in the new frame, and re-offer what it now says.

        The suggestion is re-applied rather than only re-computed whenever the
        form is still the file's own answer — untouched, or holding an order
        this page put there — because that is what the user is asking for by
        flipping the box: the wells they would convert into, the other way
        round. A form the user has typed into is left alone, and the suggestion
        row shows the new offer with its Apply button, as for any other change.
        """
        # Decided against the *old* suggestion, before the flip changes it:
        # the question is whether what is on the form now is the file's answer
        # or the user's, and only the pre-flip offer can say.
        was_the_files = self._untouched() or self._holds(self._suggestion)
        self.refresh_readout()
        if was_the_files and self._suggestion is not None:
            self._apply_suggestion()
            self.refresh_readout()

    def _holds(self, suggestion) -> bool:
        """True when the form still says exactly what *suggestion* filled in.

        `_untouched` cannot answer this: it asks whether the form is at its
        *defaults*, and a file whose metadata was applied on load has left it
        holding the file's answers instead. Read as "the user has answered",
        that skipped the re-apply on a mirror flip and left the plate ordering
        the run would use pointing one way while the picture beside it pointed
        the other — the disagreement the flip exists to remove.
        """
        if suggestion is None:
            return False
        if suggestion.well_order:
            return list(self._plate.order()) == list(suggestion.well_order)
        return (
            not self._plate.is_dirty()
            and self._state.rows.strip() == str(suggestion.rows)
            and self._state.cols.strip() == str(suggestion.cols)
            and self._state.fovs.strip() == str(suggestion.fovs_per_well)
            and self._state.direction == suggestion.direction
        )


def _as_int(text: str) -> int:
    try:
        return int(str(text).strip())
    except (TypeError, ValueError):
        return 0
