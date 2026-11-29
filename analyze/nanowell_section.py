"""The Analyze form's **Nanowells** section: its widgets, their rules, and the Test detection button.

One section of the form in its own module, like :mod:`analyze.qc_section` and :mod:`analyze.schema_section`,
because ``analyze/tab.py`` has no headroom and ``analyze/form.py`` very little. What the fields mean and what
makes them wrong is Qt-free, in :mod:`analyze.domain.nanowell_fields`; the argv they become is
``services.pipeline_service._emit_nanowell_flags``. The widgets land on the ``AnalyzeTab`` under
``self._nanowell_*``, which is what ``analyze/pinfo.py`` restores by name and what the job-edit round trip
reads back.

Turning the section on is a statement about the whole plate (every well is processed as tiled arrays, not as
fields), so nothing here is enabled by default, and the section's last control is the check that makes the
statement safe: **Test detection** runs registration and detection on one well at one timepoint, off the GUI
thread, and shows the addresses land before anyone starts a plate.
"""

from __future__ import annotations

from analyze.form_controls import follow_nanowell_choice, follow_nanowell_text

from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QFileDialog, QLabel, QLineEdit, QSizePolicy, QWidget,
)

from analyze.domain.nanowell_fields import (
    CELLPOSE_MODEL_CHOICES, CUSTOM_FORMAT, DEFAULTS, PLACEHOLDERS, PREFILLED, GEOMETRY_CHOICES, LEGACY_CELLPOSE_MODEL,
    FLUOR_BACKGROUND_CHOICES, PLATE_FORMAT_CHOICES, LEGACY_SEGMENT_ON, LEGACY_SEGMENT_SCOPE, REGISTRATION_FROM_KEY, RESIZE_CHOICES, SEGMENT_ON_CHOICES,
    SEGMENT_SCOPE_CHOICES, SCAN_CHOICES,
    nanowell_enabled, nanowell_option_errors,
)
from analyze.domain.well_list import incremental_is_moot
from ui import buttons

_FLUOR_BACKGROUND_TIP = (
    "What every fluorescence number of a nanowell is measured above — cell fluorescence (mean per cell) and nanowell fluorescence "
    "alike.\n"
    "This well's nanowell floor: the bare floor between and under the cells of the same tile. It needs nothing "
    "else, but nanowells crowded with cells leave little bare floor to read it from.\n"
    "Empty reference well: the floor of the Empty reference well's nanowells at the same timepoint, which no cell "
    "of the measured well can raise. Where that well has no level for a channel (no image in it, or it was not "
    "measured), that channel's fluorescence is left blank with the reason, never measured above something else.\n"
    "A nanowell run applies no Image correction (flat-field or background subtraction); that section is hidden "
    "while Nanowell array is chosen.")
_REGISTRATION_TIP = (
    "An earlier nanowell run's output folder whose result this run takes as it is: every timepoint's tile "
    "positions, lattice, central square and nanowell addresses, so a second analysis with other segmentation or "
    "measurement settings goes straight to counting cells.\n"
    "Choose the folder that holds the nanowells folder: for a dataset laid out as in and out, that is its out "
    "folder (<dataset>/out). Not the dataset folder above it, and not nanowells itself. It must hold "
    "nanowells/<well>_located.npz for every well this run analyses, which every nanowell run writes.\n"
    "The run stops before any well starts unless that file has a result for every timepoint of every well, over "
    "the same tiles. Blank: the output folder's own earlier registration (its nanowells/<well>_grid.json) is "
    "reused only where it was made from exactly this run's images and settings.")

#: field key -> (row label, edit attribute, tooltip). The edits' placeholders are the pipeline's defaults.
_FIELDS = (
    ("nanowell_cell_diameter_um", "Cell diameter (µm)", "_nanowell_cell_diameter_edit",
     "The scale the cell count looks for cells at: Cellpose resizes each image so a cell of this diameter becomes its "
     "own 30 px. 30 × the pixel size (19.5 µm at 0.65 µm/px, the starting value) means no resize, the fastest; the "
     "cells' real diameter has them enlarged to that scale, which is slower. Resize: None skips the resize at any "
     "pixel size. Blank: 15 µm."),
    ("nanowell_flow_threshold", "Flow threshold", "_nanowell_flow_thr_edit",
     "How far a cell's outline may disagree with the flows Cellpose predicted before the cell count throws it "
     "away. Turn it up (0.8 to 1.0) to keep irregular cells that are found and then rejected; 0 keeps every mask. "
     "Blank: Cellpose's 0.4."),
    ("nanowell_cellprob_threshold", "Cell-prob threshold", "_nanowell_cellprob_thr_edit",
     "How confident Cellpose must be that a pixel belongs to a cell, from -6 to 6. Turn it down (-1, then -2) when "
     "the count misses real cells outright: faint or low-contrast ones, such as large dendritic cells in brightfield "
     "beside well-counted T cells. Too low and background comes back as cells, so compare counts on one well. "
     "Blank: Cellpose's 0."),
    ("nanowell_margin_um", "Margin (µm)", "_nanowell_margin_edit",
     "How far inside a tile a nanowell must lie for that tile to own it, and so for its cells to be counted "
     "from that tile. Blank: a tenth of the nanowell diameter."),
    ("nanowell_square_edge_deg", "Square edge angle (°)", "_nanowell_square_edit",
     "Angle of the central square nanowell's edges to a lattice row. It is how a lattice fitted a sixth of a "
     "turn off is caught. 0 is assumed: the square is cut parallel to a row."),
    ("nanowell_occluded_below", "Occlusion threshold", "_nanowell_occluded_edit",
     "A nanowell visible in less than this share (0 to 1) is occluded, and carries its state but no cell count."),
    ("nanowell_clipped_below", "Clipping threshold", "_nanowell_clipped_edit",
     "A nanowell imaged in less than this share (0 to 1) of its disk, because the edge of the tiles cuts it, is "
     "clipped, and carries its state but no cell count."),
    ("nanowell_empty_well", "Empty reference well", "_nanowell_empty_well_edit",
     "A plate well that holds no cells (e.g. H12). Confluence is texture against an empty nanowell, so it is read, "
     "at every timepoint, against this well's empty nanowells imaged at that timepoint; it is measured before the "
     "other wells. It is believed empty whatever the cell count finds in it: debris counted as cells is noted, "
     "never a reason to drop it. Blank: no well has a confluence (blank, never 0)."),
)


#: The fields of :data:`_FIELDS` that set the cell count, built with the count's other settings in the Segmentation
#: section (:meth:`AnalyzeNanowellSectionMixin._build_nanowell_count_rows`) rather than here.
_COUNT_FIELDS = ("nanowell_cell_diameter_um", "nanowell_flow_threshold", "nanowell_cellprob_threshold")


#: A custom format's geometry (tracker A7), shown only while the format is Custom.
_CUSTOM_FIELDS = (
    ("nanowell_diameter_um", "Nanowell diameter (µm)", "_nanowell_diameter_edit",
     "The nanowells' diameter on this plate."),
    ("nanowell_pitch_um", "Lattice pitch (µm)", "_nanowell_pitch_edit",
     "Centre-to-centre distance between neighbouring nanowells. A starting value: the run measures the pitch on "
     "the tiles, from half to twice this."),
)

#: The tile grid for a dataset with no acquisition record (tracker P15, A8). The scan order is a combo, apart.
_GRID_FIELDS = (
    ("nanowell_grid", "Tile grid", "_nanowell_grid_edit",
     "Only for a dataset with no acquisition record: the tiles of a well as ROWSxCOLUMNS (e.g. 5x5). Fields are "
     "taken in the order of their names, numerically, along the scan order. A record, when there is one, wins."),
    ("nanowell_overlap_percent", "Tile overlap (%)", "_nanowell_overlap_edit",
     "Only with a tile grid: the overlap set in the acquisition software."),
    ("nanowell_pixel_size_um", "Pixel size (µm)", "_nanowell_pixel_edit",
     "Only with a tile grid: the images' pixel size."),
)


def _scan_label(value: str) -> str:
    """``"top-left-row-serpentine"`` as a person reads it: ``"Top-left corner, by row, serpentine"``."""
    parts = value.split("-")
    corner, major = f"{parts[0]}-{parts[1]}", parts[2]
    serpentine = ", serpentine" if len(parts) > 3 else ""
    return f"{corner.capitalize()} corner, by {major}{serpentine}"


def settings_from_opts(opts: dict):
    """The pipeline's ``NanowellSettings`` for the form's run options (blank numeric fields take the defaults)."""
    from pipeline.nanowell_run import COUNT_CELLPROB_THRESHOLD, COUNT_FLOW_THRESHOLD, NanowellSettings

    def number(key: str, default: float | None) -> float | None:
        text = str(opts.get(key) or "").strip()
        return float(text) if text else default

    plate_format = str(opts["nanowell_format"])
    custom = ((number("nanowell_pitch_um", None), number("nanowell_diameter_um", None))
              if plate_format == CUSTOM_FORMAT else None)
    return NanowellSettings(
        plate_format, number("nanowell_margin_um", None), number("nanowell_cell_diameter_um", 15.0),
        number("nanowell_square_edge_deg", 0.0), number("nanowell_occluded_below", 0.5),
        number("nanowell_clipped_below", 0.5), custom,
        str(opts.get("nanowell_geometry") or GEOMETRY_CHOICES[0][0]),
        str(opts.get("nanowell_cellpose_model") or CELLPOSE_MODEL_CHOICES[0][0]),
        str(opts.get("nanowell_segment_on") or SEGMENT_ON_CHOICES[0][0]),
        str(opts.get("nanowell_segment_scope") or SEGMENT_SCOPE_CHOICES[0][0]),
        # No control on the form: a run takes the command line's default, and Test detection the same.
        str(opts.get("nanowell_segment_scale") or "levelled"),
        str(opts.get("nanowell_resize") or RESIZE_CHOICES[0][0]),
        flow_threshold=number("nanowell_flow_threshold", COUNT_FLOW_THRESHOLD),
        cellprob_threshold=number("nanowell_cellprob_threshold", COUNT_CELLPROB_THRESHOLD))


class AnalyzeNanowellSectionMixin:
    """The Nanowells section's builders and rules. Binds to the ``AnalyzeTab``."""

    def _build_plate_type_row(self, sec: QWidget) -> None:
        """"Plate type: Standard plate | Nanowell array" at the head of Channels.

        Nanowell mode is a statement about the whole plate, and turning it on
        changes the Segmentation section and the channels a run needs, so it is
        chosen where those are — not inside a folded section at the foot of the
        form, where it used to be a checkbox that rewrote controls a screen
        away. ``_nanowell_cb`` stays the mode's one state (a checkbox nothing
        shows), so everything that reads or sets the mode — the sidecar
        restore, the job-edit round trip, the run options — is unchanged; the
        segmented control is a view of it, kept in step both ways.
        """
        from widgets.segmented_control import SegmentedControl

        row = self._row(sec, "Plate type")
        self._plate_type_seg = SegmentedControl(row)
        self._plate_type_seg.addSegment("Standard plate", data=False)
        self._plate_type_seg.addSegment("Nanowell array", data=True)
        row.layout().addWidget(self._plate_type_seg, 1)
        self._nanowell_cb = QCheckBox("Nanowell array", row)
        self._nanowell_cb.setToolTip("Process each well at each timepoint as a tiled array of nanowells.")
        self._nanowell_cb.hide()
        self._nanowell_cb.toggled.connect(lambda on: setattr(self._form_state, "nanowell_on", bool(on)))
        self._plate_type_seg.currentChanged.connect(
            lambda _i: self._nanowell_cb.setChecked(bool(self._plate_type_seg.currentData())))
        self._nanowell_cb.toggled.connect(
            lambda on: self._plate_type_seg.setCurrentIndex(1 if on else 0))
        self._nanowell_cb.toggled.connect(lambda _on: self._refresh_section_summary("Channels"))

    def _build_nanowell_section(self, parent: QWidget) -> None:
        sec = self._section(
            parent, "Nanowell array",
            info="Analyse tiled phase images of a nanowell array: each well at each timepoint is processed as one "
                 "unit (every tile together), nanowells are addressed on the lattice and measured label-free, with "
                 "fluorescence where present. Needs the dataset's acquisition record (written by the converters) "
                 "and a Phase channel. Use Test detection before a plate-wide run.")
        self._nanowell_section = sec.parentWidget()
        if not hasattr(self, "_nanowell_cb"):
            # A form without a Channels plate-type row (none today) still gets
            # the mode's state, as the checkbox it always was.
            self._nanowell_cb = QCheckBox("Nanowell array", sec)
            self._nanowell_cb.toggled.connect(lambda on: setattr(self._form_state, "nanowell_on", bool(on)))
            sec.layout().addWidget(self._nanowell_cb)

        row = self._row(sec, "Plate format")
        self._nanowell_format_cb = QComboBox(row)
        follow_nanowell_choice(self, "nanowell_format", self._nanowell_format_cb)
        for value, label in PLATE_FORMAT_CHOICES:
            self._nanowell_format_cb.addItem(label, userData=value)
        self._nanowell_format_cb.setToolTip("Fixes the lattice pitch and the nanowell diameter the array is found with "
                                            "(with an inferred array geometry, what is measured is compared with).")
        row.layout().addWidget(self._nanowell_format_cb)
        row.layout().addStretch(1)

        self._nanowell_field_rows = [row.parentWidget()]
        row = self._row(sec, "Array geometry", tooltip=(
            "Hexagonal lattice in a circle: the array is found at the plate format's diameter, as a hexagonal "
            "lattice inside a circular outline. Infer from the image: the nanowells are found by their contrast "
            "(light wells on a dark lattice) and the lattice kind (hexagonal or square), pitch, orientation and the "
            "array's outline are read from where they are; the format's pitch and diameter are only compared with "
            "what is measured, and a disagreement is reported."))
        self._nanowell_geometry_cb = QComboBox(row)
        follow_nanowell_choice(self, "nanowell_geometry", self._nanowell_geometry_cb)
        for value, label in GEOMETRY_CHOICES:
            self._nanowell_geometry_cb.addItem(label, userData=value)
        # As the scan combo: sized to a short prefix, so the longest label does not widen the narrow sidebar.
        self._nanowell_geometry_cb.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self._nanowell_geometry_cb.setMinimumContentsLength(12)
        row.layout().addWidget(self._nanowell_geometry_cb)
        row.layout().addStretch(1)
        self._nanowell_field_rows.append(row.parentWidget())
        self._build_nanowell_count_rows(sec)
        self._nanowell_custom_rows = []
        for key, label, attr, tip in _CUSTOM_FIELDS:
            self._nanowell_custom_rows.append(self._nanowell_edit_row(sec, key, label, attr, tip))
        for key, label, attr, tip in _FIELDS:
            if key not in _COUNT_FIELDS:                # the count's own rows sit with segmentation (above)
                self._nanowell_field_rows.append(self._nanowell_edit_row(sec, key, label, attr, tip))
        self._nanowell_field_rows.append(self._build_nanowell_fluor_background_row(sec))
        row = self._row(sec, "Scan order", tooltip="Only with a tile grid: where the stage started and how it ran.")
        self._nanowell_scan_cb = QComboBox(row)
        follow_nanowell_choice(self, "nanowell_scan", self._nanowell_scan_cb)
        for value in SCAN_CHOICES:
            self._nanowell_scan_cb.addItem(_scan_label(value), userData=value)
        # "bottom right column serpentine" is wider than the sidebar's field column: the closed combo elides
        # it, the list shows it whole, and the tooltip names the current choice.
        self._nanowell_scan_cb.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self._nanowell_scan_cb.setMinimumContentsLength(12)
        self._nanowell_scan_cb.currentIndexChanged.connect(
            lambda _i: self._nanowell_scan_cb.setToolTip(self._nanowell_scan_cb.currentText()))
        row.layout().addWidget(self._nanowell_scan_cb, 1)
        grid_rows = [self._nanowell_edit_row(sec, *spec) for spec in _GRID_FIELDS[:1]]
        grid_rows.append(row.parentWidget())
        grid_rows += [self._nanowell_edit_row(sec, *spec) for spec in _GRID_FIELDS[1:]]
        self._nanowell_field_rows += grid_rows
        self._nanowell_field_rows.append(self._build_nanowell_registration_row(sec))
        self._nanowell_format_cb.currentIndexChanged.connect(lambda _i: self._refresh_nanowell_custom())

        row = self._row(sec, "Check")
        self._nanowell_preview_btn = buttons.default("Test detection…", row)
        self._nanowell_preview_btn.setToolTip(
            "Run registration and detection on one well at one timepoint and show the montage with every nanowell "
            "labelled, before starting a plate-wide run.")
        self._nanowell_preview_btn.clicked.connect(lambda _=False: self._on_nanowell_preview())
        row.layout().addWidget(self._nanowell_preview_btn)
        row.layout().addStretch(1)
        self._nanowell_status = QLabel("", sec)
        self._nanowell_status.setProperty("textRole", "help")
        self._nanowell_status.setWordWrap(True)
        sec.layout().addWidget(self._nanowell_status)
        self._nanowell_field_rows.append(row.parentWidget())
        self._nanowell_previous_method: int | None = None
        self._nanowell_logged: set[str] = set()
        if self._nanowell_label_free_index() < 0:
            # A build without Cellpose (a profile that leaves it out) cannot segment label-free, which is the
            # only segmentation nanowell mode has: say so instead of offering a mode that cannot run.
            self._nanowell_cb.setEnabled(False)
            reason = "Nanowell mode needs label-free (Cellpose) segmentation, which this build does not include."
            self._nanowell_status.setText(reason)
            seg = getattr(self, "_plate_type_seg", None)
            if seg is not None:
                seg.setSegmentEnabled(1, False)
                seg.setToolTip(reason)
        self._nanowell_cb.toggled.connect(self._refresh_nanowell_enabled)
        self._refresh_nanowell_enabled()

    def _build_nanowell_registration_row(self, sec) -> QWidget:
        """The folder an earlier run's registration is reused from: a path and a Browse button."""
        row = self._row(sec, "Reuse registration", tooltip=_REGISTRATION_TIP)
        layout = row.layout()
        self._nanowell_registration_edit = QLineEdit(row)
        follow_nanowell_text(self, REGISTRATION_FROM_KEY, self._nanowell_registration_edit)
        self._nanowell_registration_edit.setPlaceholderText("(the output folder's own)")
        self._nanowell_registration_edit.setMinimumWidth(0)
        self._nanowell_registration_edit.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        layout.addWidget(self._nanowell_registration_edit, 1)
        self._nanowell_registration_btn = buttons.default("Browse…", row)
        self._nanowell_registration_btn.clicked.connect(lambda _=False: self._browse_nanowell_registration())
        layout.addWidget(self._nanowell_registration_btn)
        return row.parentWidget()

    def _browse_nanowell_registration(self) -> None:
        folder = QFileDialog.getExistingDirectory(
            self, "Select an earlier nanowell run's output folder (the one holding nanowells/)", self._nanowell_registration_edit.text().strip(),
            QFileDialog.ShowDirsOnly | QFileDialog.DontResolveSymlinks)
        if folder:
            self._nanowell_registration_edit.setText(folder)

    def _build_nanowell_count_rows(self, sec: QWidget) -> None:
        """The cell count's own settings — its Cellpose model, what that model is given, and the cell size — in the
        Segmentation section's label-free page (``seg_params._nanowell_count_box``), which shows them in nanowell
        mode in place of the settings the count does not read. In a form without that page they stay here."""
        box = getattr(self, "_nanowell_count_box", None) or sec
        # Stands where the method selector stood: in nanowell mode that selector is hidden
        # (``_nanowell_pin_segmentation``), so this is the form's one Segmentation entry.
        row = self._row(box, "Method", tooltip=(
            "A nanowell run does not run the per-image segmentation the methods above choose between: it counts the "
            "cells in each nanowell with its own Cellpose call, on the channel marked 'Phase', with the settings "
            "below."))
        heading = QLabel("Nanowell cell count (Cellpose, on the “Phase” channel)", row)
        heading.setWordWrap(True)
        row.layout().addWidget(heading, 1)
        row = self._row(box, "Cellpose model", tooltip=(
            "The model the cell count segments with. cpsam: Cellpose-SAM, Cellpose 4's model, which the app "
            "installs. cyto3: Cellpose 3's generalist. livecell_cp3: the Cellpose 3 model trained on phase-contrast "
            "images of eight cell lines (LIVECell). cyto3 and livecell_cp3 run only where Cellpose 3 is installed; "
            "on Cellpose 4 the run refuses them by name rather than segmenting with another model. Compare them on "
            "your plate with Test detection, whose crops show the run's own segmentation. Weights download on first "
            "use."))
        self._nanowell_model_cb = QComboBox(row)
        follow_nanowell_choice(self, "nanowell_cellpose_model", self._nanowell_model_cb)
        for value, label in CELLPOSE_MODEL_CHOICES:
            self._nanowell_model_cb.addItem(label, userData=value)
        self._nanowell_model_cb.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self._nanowell_model_cb.setMinimumContentsLength(12)
        row.layout().addWidget(self._nanowell_model_cb)
        row.layout().addStretch(1)
        self._nanowell_field_rows.append(row.parentWidget())
        row = self._row(box, "Segment on", tooltip=(
            "What the cell count's model is given. Raw image: each tile as imaged, what Cellpose's models were "
            "trained on; only a cell centred inside a nanowell is counted. Rim-removed: each nanowell divided by the "
            "empty-nanowell picture, which removes the rim but is a ratio image no model was trained on. Compare the "
            "two on one well with Test detection."))
        self._nanowell_segment_on_cb = QComboBox(row)
        follow_nanowell_choice(self, "nanowell_segment_on", self._nanowell_segment_on_cb)
        for value, label in SEGMENT_ON_CHOICES:
            self._nanowell_segment_on_cb.addItem(label, userData=value)
        self._nanowell_segment_on_cb.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self._nanowell_segment_on_cb.setMinimumContentsLength(12)
        row.layout().addWidget(self._nanowell_segment_on_cb)
        row.layout().addStretch(1)
        self._nanowell_field_rows.append(row.parentWidget())
        row = self._row(box, "Segment", tooltip=(
            "How much of each tile the model is given. Each nanowell: one call per nanowell, on a crop just larger "
            "than it, scaled with its whole tile's brightness range, so the lattice between nanowells is never "
            "segmented — much faster with Cellpose-SAM. Whole tile: one call on the whole tile, which is how earlier "
            "runs counted. Only a cell whose centre lies inside a nanowell is counted either way. Compare the two on "
            "one well with Test detection."))
        self._nanowell_segment_scope_cb = QComboBox(row)
        follow_nanowell_choice(self, "nanowell_segment_scope", self._nanowell_segment_scope_cb)
        for value, label in SEGMENT_SCOPE_CHOICES:
            self._nanowell_segment_scope_cb.addItem(label, userData=value)
        self._nanowell_segment_scope_cb.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self._nanowell_segment_scope_cb.setMinimumContentsLength(12)
        row.layout().addWidget(self._nanowell_segment_scope_cb)
        row.layout().addStretch(1)
        self._nanowell_field_rows.append(row.parentWidget())
        row = self._row(box, "Resize", tooltip=(
            "Whether Cellpose resizes each image before segmenting it. To the cell diameter: by 30 ÷ the cell "
            "diameter in pixels, so a cell reaches the 30 pixels Cellpose's models work at — for cells smaller than "
            "that, an enlargement that multiplies the pixels the network runs on (x2 is four times the work). "
            "None: each image is segmented as imaged, much faster for small cells, at whatever the model makes of "
            "cells at that size. Compare the two counts on one well before a plate-wide run."))
        self._nanowell_resize_cb = QComboBox(row)
        follow_nanowell_choice(self, "nanowell_resize", self._nanowell_resize_cb)
        for value, label in RESIZE_CHOICES:
            self._nanowell_resize_cb.addItem(label, userData=value)
        self._nanowell_resize_cb.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self._nanowell_resize_cb.setMinimumContentsLength(12)
        row.layout().addWidget(self._nanowell_resize_cb)
        row.layout().addStretch(1)
        self._nanowell_field_rows.append(row.parentWidget())
        for key, label, attr, tip in _FIELDS:
            if key in _COUNT_FIELDS:
                self._nanowell_field_rows.append(self._nanowell_edit_row(box, key, label, attr, tip))
        # Where the size came from, when it was carried over from the pixel diameter above (_carry_cellpose_diameter).
        self._nanowell_size_note = QLabel("", box)
        self._nanowell_size_note.setProperty("textRole", "help")
        self._nanowell_size_note.setWordWrap(True)
        self._nanowell_size_note.setVisible(False)
        box.layout().addWidget(self._nanowell_size_note)
        # Whether someone typed in the size, which the carry-over must then leave alone even when it reads as the
        # prefilled value; textEdited fires on typing only, never on setText (a restore, the carry-over itself).
        self._nanowell_size_typed = False
        size_edit = self._nanowell_cell_diameter_edit
        size_edit.textEdited.connect(lambda _t: setattr(self, "_nanowell_size_typed", True))
        # A note about where the size came from stops being true once anything else sets it.
        size_edit.textChanged.connect(lambda _t: self._nanowell_size_note.setVisible(False))
        self._nanowell_resize_cb.currentIndexChanged.connect(lambda _i: self._sync_cell_diameter_to_resize())

    def _nanowell_edit_row(self, sec, key, label, attr, tip):
        r = self._row(sec, label, tooltip=tip)
        edit = self._entry(r, PREFILLED.get(key, ""), width=70)
        edit.setPlaceholderText(PLACEHOLDERS.get(key) or DEFAULTS[key] or "default")
        setattr(self, attr, edit)
        follow_nanowell_text(self, key, edit)
        r.layout().addStretch(1)
        return r.parentWidget()

    def _build_nanowell_fluor_background_row(self, sec: QWidget) -> QWidget:
        """What every fluorescence number of a nanowell is measured above: the row beside the empty reference well,
        since one of its two answers is that well. The Image correction section, which a nanowell run does not
        apply, is hidden in nanowell mode (``form._hide_corrections_for_nanowells``), so this is the only background
        the form offers for one."""
        row = self._row(sec, "Fluorescence background", tooltip=_FLUOR_BACKGROUND_TIP)
        self._nanowell_fluor_background_cb = QComboBox(row)
        follow_nanowell_choice(self, "nanowell_fluor_background", self._nanowell_fluor_background_cb)
        for value, label in FLUOR_BACKGROUND_CHOICES:
            self._nanowell_fluor_background_cb.addItem(label, userData=value)
        row.layout().addWidget(self._nanowell_fluor_background_cb)
        row.layout().addStretch(1)
        return row.parentWidget()

    def _refresh_nanowell_custom(self) -> None:
        """The diameter and pitch rows belong to a custom format only: shown for it, hidden otherwise."""
        custom = self._nanowell_format_cb.currentData() == CUSTOM_FORMAT
        for row in self._nanowell_custom_rows:
            row.setVisible(custom)

    def _refresh_nanowell_enabled(self, *_: object) -> None:
        """The section is shown only for a nanowell plate: its controls mean nothing on a standard one, and greyed
        out they were all but indistinguishable from live ones. They are also disabled while hidden, so nothing that
        reads ``isEnabled`` treats a standard plate's form as carrying nanowell settings."""
        on = self._form_state.nanowell_on
        section = getattr(self, "_nanowell_section", None)
        if section is not None:
            section.setVisible(on)
        self._nanowell_format_cb.setEnabled(on)
        self._nanowell_geometry_cb.setEnabled(on)
        self._nanowell_model_cb.setEnabled(on)
        self._nanowell_segment_on_cb.setEnabled(on)
        self._nanowell_segment_scope_cb.setEnabled(on)
        self._nanowell_resize_cb.setEnabled(on)
        self._nanowell_fluor_background_cb.setEnabled(on)
        self._hide_corrections_for_nanowells(on)
        # The count's rows live on the Segmentation section's label-free page: shown in nanowell mode, and the
        # page's own note (and its pixel diameter, which the count does not read) hidden then.
        box = getattr(self, "_nanowell_count_box", None)
        if box is not None:
            box.setVisible(on)
            self._labelfree_note.setVisible(not on)
            self._sync_cellpose_diameter_row()
            self._collapse_seg_param_stack()
        for _key, _label, attr, _tip in _FIELDS + _CUSTOM_FIELDS + _GRID_FIELDS:
            getattr(self, attr).setEnabled(on)
        self._nanowell_scan_cb.setEnabled(on)
        self._nanowell_registration_edit.setEnabled(on)
        self._nanowell_registration_btn.setEnabled(on)
        self._nanowell_preview_btn.setEnabled(on)
        self._nanowell_pin_segmentation(on)
        self._refresh_nanowell_custom()
        self._carry_cellpose_diameter()
        self._sync_cell_diameter_to_resize()

    def _sync_cell_diameter_to_resize(self) -> None:
        """With Resize: None the count tells Cellpose no diameter (``NanowellSettings.segmenter_diameter_px`` is 0),
        so the cell diameter changes nothing: the field is disabled then, and its tooltip says why, rather than
        asking for a value it does not use."""
        edit = getattr(self, "_nanowell_cell_diameter_edit", None)
        if edit is None:
            return
        unused = self._nanowell_resize_cb.currentData() == "none"
        edit.setEnabled(self._form_state.nanowell_on and not unused)
        edit.setToolTip("Not used with Resize: None — Cellpose segments each image as imaged, at any pixel size."
                        if unused else "")

    def _carry_cellpose_diameter(self) -> None:
        """Turning nanowell mode on with a cell diameter in pixels set above and none set in µm here: convert it.

        The count takes its cell size in micrometres, because a plate's pixel size can differ between timepoints,
        so it never reads the pixel diameter above; and an empty size here means its default. A size someone had
        set above therefore seemed to vanish when the mode was turned on. It is carried over, converted with the
        pixel size the dataset's acquisition record gives, and the note says so; without a record that gives one
        the note says the size above is not used. A size already set here is never overwritten; the form's prefilled
        size (``PREFILLED``) counts as set only once someone has typed in the field."""
        note = getattr(self, "_nanowell_size_note", None)
        top = getattr(self, "_cellpose_diameter_edit", None)
        size_edit = self._nanowell_cell_diameter_edit
        current = size_edit.text().strip()
        untouched = not current or (current == PREFILLED["nanowell_cell_diameter_um"]
                                    and not getattr(self, "_nanowell_size_typed", False))
        if note is None or top is None or not self._form_state.nanowell_on or not untouched:
            return
        try:
            px = float(top.text().strip() or 0)
        except ValueError:
            return
        if not (px > 0):
            return
        from analyze.nanowell_preflight import record_pixel_size_um

        pixel = record_pixel_size_um(self._form_state.input_dir.strip())
        if pixel is None:
            note.setText(f"The {px:g} px cell diameter set for Cellpose is not used in nanowell mode, which takes the "
                         "cell size in µm: enter it here (no acquisition record giving the pixel size was found to "
                         "convert it).")
        else:
            size_edit.setText(f"{px * pixel:.3g}")
            note.setText(f"Converted from the {px:g} px cell diameter set for Cellpose, at the acquisition record's "
                         f"{pixel:g} µm per pixel.")
        note.setVisible(True)

    def _nanowell_label_free_index(self) -> int:
        return self._seg_method_cb.findData("cellpose_labelfree")

    def _nanowell_pin_segmentation(self, on: bool) -> None:
        """Nanowell mode segments its own way, so the method selector is set to label-free, locked and hidden.

        A nanowell run never runs the per-image segmentation the selector chooses between: each well goes to
        ``pipeline.nanowell_task.run_zip_task``, whose cell count is its own Cellpose call with the settings in
        the label-free page's count box, and ``pipeline.cli_args`` sets the method to label-free itself. The
        selector is still set — the form's own checks (a StarDist tile size, a watershed cytoplasm channel)
        would otherwise refuse a run over a setting the run ignores — but it is hidden, because a second,
        locked "Method" entry above the count's own read as two segmentations to configure. The count box
        carries the section's one "Method" row in this mode. The user's choice is put back, and the selector
        shown, when the mode is switched off.
        """
        # ``_row`` puts the selector in the row's right-hand cell; the label is in that cell's parent, so the parent
        # is the row to hide — hiding the cell alone would strand the word "Method".
        cell = self._seg_method_cb.parentWidget()
        row = cell.parentWidget() if cell is not None else None
        if row is not None and row.objectName() == "AnalyzeFormRow":
            row.setVisible(not on)
        index = self._nanowell_label_free_index()
        if on and index >= 0:
            if self._nanowell_previous_method is None:
                self._nanowell_previous_method = self._seg_method_cb.currentIndex()
            self._seg_method_cb.setCurrentIndex(index)
            self._form_state.method_locked = True
            self._form_binder.refresh()          # the picker greys itself, with its reason
        elif not on and self._nanowell_previous_method is not None:
            self._seg_method_cb.setCurrentIndex(self._nanowell_previous_method)
            self._form_state.method_locked = False
            self._form_binder.refresh()
            self._nanowell_previous_method = None
        # The hint below the section names the selected method; in nanowell mode there is none to name.
        self._refresh_segmentation_hints()

    def _nanowell_option_values(self) -> dict:
        """The section's run options: every key present, the format empty while the mode is off."""
        on = self._form_state.nanowell_on
        values = self._form_state.nanowell
        out = {"nanowell_format": values.get("nanowell_format") if on else ""}
        for key, _label, _attr, _tip in _FIELDS + _CUSTOM_FIELDS + _GRID_FIELDS:
            out[key] = str(values.get(key, "")).strip()
        out["nanowell_scan"] = values.get("nanowell_scan") or SCAN_CHOICES[0]
        out["nanowell_geometry"] = values.get("nanowell_geometry") or GEOMETRY_CHOICES[0][0]
        out["nanowell_cellpose_model"] = values.get("nanowell_cellpose_model") or CELLPOSE_MODEL_CHOICES[0][0]
        out["nanowell_segment_on"] = values.get("nanowell_segment_on") or SEGMENT_ON_CHOICES[0][0]
        out["nanowell_segment_scope"] = values.get("nanowell_segment_scope") or SEGMENT_SCOPE_CHOICES[0][0]
        out["nanowell_resize"] = values.get("nanowell_resize") or RESIZE_CHOICES[0][0]
        out["nanowell_fluor_background"] = (values.get("nanowell_fluor_background")
                                            or FLUOR_BACKGROUND_CHOICES[0][0])
        out[REGISTRATION_FROM_KEY] = str(values.get(REGISTRATION_FROM_KEY, "")).strip()
        return out

    def _apply_nanowell_settings(self, d: dict) -> None:
        """Restore the section from argparse-style keys (a sidecar's ``execution_options``, or a job's ``opts``).

        An absent ``nanowell_format`` key leaves the section alone (the sidecar predates it); a present one,
        even ``None``, is a statement about this dataset, so the mode is switched off for a dataset that
        was not analysed as arrays rather than left on from the previous one.
        """
        if "nanowell_format" not in d or not hasattr(self, "_nanowell_cb"):
            return
        plate_format = str(d.get("nanowell_format") or "").strip()
        index = self._nanowell_format_cb.findData(plate_format)
        known = index >= 0 and self._nanowell_cb.isEnabled()
        # The method the dataset states is the one to put back when the mode goes off, not the one the user
        # had before switching it on: the restore already set the selector, and switching the mode off below
        # would otherwise overwrite it (roll-up review X7).
        stated = self._seg_method_cb.findData(d.get("segmentation_method"))
        if self._nanowell_previous_method is not None and stated >= 0 and stated != self._nanowell_label_free_index():
            self._nanowell_previous_method = stated
        self._nanowell_cb.setChecked(known)
        if known:
            self._nanowell_pin_segmentation(True)   # already on: the restore moved the locked selector
        self._nanowell_status.setText(
            "" if known or not plate_format else
            f"This dataset was analysed with plate format {plate_format!r}, which this version does not know: "
            "nanowell mode is off.")
        if known:
            self._nanowell_format_cb.setCurrentIndex(index)
        for key, _label, attr, _tip in _FIELDS + _CUSTOM_FIELDS + _GRID_FIELDS:
            # A key the dataset does not state is blank, not whatever the previous dataset left in the box: a nanowell
            # run that stated none used the pipeline's default. A dataset that was no nanowell run states nothing about
            # them, so a field the form prefills goes back to that.
            value = d.get(key)
            blank = "" if plate_format else PREFILLED.get(key, "")
            getattr(self, attr).setText(blank if value is None else f"{value:.12g}" if isinstance(value, float)
                                        else str(value))
        scan = self._nanowell_scan_cb.findData(str(d.get("nanowell_scan") or SCAN_CHOICES[0]))
        self._nanowell_scan_cb.setCurrentIndex(max(scan, 0))
        # Absent or None is a run that did not choose: the format's hexagonal lattice in a circle.
        geometry = self._nanowell_geometry_cb.findData(str(d.get("nanowell_geometry") or GEOMETRY_CHOICES[0][0]))
        self._nanowell_geometry_cb.setCurrentIndex(max(geometry, 0))
        # A run that named no model ran cyto3, and shows it; a new form starts on the default.
        named = d.get("nanowell_cellpose_model") if "nanowell_cellpose_model" in d else CELLPOSE_MODEL_CHOICES[0][0]
        model = self._nanowell_model_cb.findData(str(named or LEGACY_CELLPOSE_MODEL))
        self._nanowell_model_cb.setCurrentIndex(max(model, 0))
        # The same for the segmenter's input: a run that named none segmented the rim-removed image.
        named = d.get("nanowell_segment_on") if "nanowell_segment_on" in d else SEGMENT_ON_CHOICES[0][0]
        self._nanowell_segment_on_cb.setCurrentIndex(
            max(self._nanowell_segment_on_cb.findData(str(named or LEGACY_SEGMENT_ON)), 0))
        # And for how much of a tile it is given: a nanowell run that named none segmented whole tiles. The flag
        # was born defaulting to "nanowells", so every run since records it and an absent key is an older run;
        # only a dataset that was not analysed as arrays starts on the default.
        named = (d.get("nanowell_segment_scope") or LEGACY_SEGMENT_SCOPE if plate_format
                 else SEGMENT_SCOPE_CHOICES[0][0])
        self._nanowell_segment_scope_cb.setCurrentIndex(
            max(self._nanowell_segment_scope_cb.findData(str(named or LEGACY_SEGMENT_SCOPE)), 0))
        # And for the resize: absent or None is a run that resized to the cell diameter, every run's default.
        self._nanowell_resize_cb.setCurrentIndex(
            max(self._nanowell_resize_cb.findData(str(d.get("nanowell_resize") or RESIZE_CHOICES[0][0])), 0))
        # And for the fluorescence background: absent or None is a run that measured above each tile's own floor.
        self._nanowell_fluor_background_cb.setCurrentIndex(max(self._nanowell_fluor_background_cb.findData(
            str(d.get("nanowell_fluor_background") or FLUOR_BACKGROUND_CHOICES[0][0])), 0))
        self._nanowell_registration_edit.setText(self._restorable_registration(d))
        if d.get("nanowell_cell_diameter_um") not in (None, ""):
            # A size the dataset states is a size already set: the carry-over from the pixel diameter must not
            # replace it, even when it reads as the prefilled value.
            self._nanowell_size_typed = True
        self._refresh_nanowell_custom()

    def _restorable_registration(self, d: dict) -> str:
        """The Reuse registration folder to restore from *d*: the one it names, unless only a remote host was given it.

        A remote run's host reads the registration from its own copy, ``<run_dir>/reg``, and is told so with
        ``nanowell_registration_carried`` or ``nanowell_registration_identity`` — options no run on this computer
        takes. Its sidecar comes back as the dataset's, and a dataset fetched before the fetch put this computer's
        folder back (``services.remote_registration.localize_recorded_registration``) still names the host's path:
        restored, it filled the field with a folder this computer does not have, and the run was refused for it.
        Such a folder is left out, and the log says so, since a named folder is then not taken as it was."""
        folder = str(d.get(REGISTRATION_FROM_KEY) or "").strip()
        if folder and (d.get("nanowell_registration_carried") or d.get("nanowell_registration_identity")):
            self._nanowell_log_once(f"Reuse registration from was left empty: the dataset's record names {folder}, "
                                    "the remote host's copy of its registration, which is not a folder on this "
                                    "computer. The output folder's own registration is still reused where it fits.")
            return ""
        return folder

    def _nanowell_validation_error(self, *, check_input: bool, for_run: bool = True) -> str | None:
        """What stops a nanowell run before it starts, or ``None``: bad fields, no Phase channel, no record, no tiles.

        The checks that read the input (the acquisition record, the tiles, the overlap) need a folder that
        exists and a schema detection is not about to replace, so *check_input* gates them, as for the other
        sections' validators.
        """
        opts = self._collect_run_options()
        if not nanowell_enabled(opts):
            return None
        problems = nanowell_option_errors(opts, need_phase=not self._auto_detect_on())
        # Only for a run: Test detection runs on this computer whatever host the run would go to (X30).
        remote = for_run and self._remote_cb.currentData() is not None
        # Not when every well the run touches is forced: Incremental then changes nothing, and the run drops it
        # before the remote sees it (``run_spec._nanowell_remote_resume_by_well``).
        if (remote and self._existing_output_cb.value() == "incremental"
                and not incremental_is_moot(opts)):
            from services.remote_run_state import NANOWELL_REMOTE_INCREMENTAL_REFUSAL

            problems.append(NANOWELL_REMOTE_INCREMENTAL_REFUSAL)
        if remote and str(opts.get(REGISTRATION_FROM_KEY) or "").strip():
            self._nanowell_log_once("Reuse registration names a folder on this computer: its wells' located "
                                    "timepoints are sent to the host, which takes them as they are.")
        if not problems and check_input:
            from analyze.nanowell_preflight import nanowell_input_report

            problems, warnings = nanowell_input_report(self._form_state.input_dir.strip(), opts)
            for warning in warnings:                # said, not refused: the run goes on, so say it where the run logs
                self._nanowell_log_once(warning)
        return "\n".join(problems) if problems else None

    def _nanowell_log_once(self, warning: str) -> None:
        """Log a finding that does not stop the run, once per distinct finding rather than once per validation."""
        if warning not in self._nanowell_logged:
            self._nanowell_logged.add(warning)
            self._log_line(f"Nanowells: {warning}", "WARNING")

    def _on_nanowell_preview(self) -> None:
        """Open the Test detection window for the form's current input and settings."""
        from analyze.nanowell_preview import open_preview

        open_preview(self)
