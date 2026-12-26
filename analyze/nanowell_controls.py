"""The Analyze form's Nanowells controls, as control specs on the typed state.

The Nanowells section's boxes are specs over ``AnalyzeFormState.nanowell`` (the section's values by run-option key,
the boxes as typed and the choices by their data) and ``AnalyzeFormState.nanowell_on`` (the mode): the plate type and
the mode's one state, the plate format, geometry, scan order, the count's Cellpose model, input, scope and resize, the
fluorescence background, every numeric box, the Reuse registration folder with its *Browse…*, and *Test detection…*.
They are rendered into the rows ``analyze.nanowell_section`` builds, and the binder keeps each on its state in both
directions, so a run reads the state and a restore that sets a box from code (a sidecar, a preset, a queued job)
reaches the state through the same change signal it always raised.

A control of the section is greyed while the mode is off, and the section is hidden then: the rule is each spec's
``disabled`` (its reason, :data:`MODE_OFF`, is seen only if the section is shown). *Cell diameter* alone says why it is greyed with Resize: None, in the tooltip it has always shown.

The fields' tables (the row labels, tooltips and the boxes' attribute names) are here, beside the specs made from them;
the section reads them. The domain rules (what is blank, what is wrong) are ``analyze.domain.nanowell_fields``. The
module ships with the Nanowells feature (``profiles/full.toml``).

Hand-built and why: the section's help paragraphs, status line and the cell-count note are labels with no value, and the
*Plate type* row's check box stays hidden, as it was, as the mode's one widget the restore and the tests set (it is a
spec bound to the same state as the segmented control, so the two cannot disagree).
"""

from __future__ import annotations

from analyze.domain.nanowell_fields import (
    CELLPOSE_MODEL_CHOICES, DEFAULTS, FLUOR_BACKGROUND_CHOICES, GEOMETRY_CHOICES, LEGACY_CELLPOSE_MODEL, LEGACY_SEGMENT_ON,
    LEGACY_SEGMENT_SCOPE, PLACEHOLDERS, PLATE_FORMAT_CHOICES,
    PREFILLED, REGISTRATION_FROM_KEY, RESIZE_CHOICES, SCAN_CHOICES, SEGMENT_ON_CHOICES, SEGMENT_SCOPE_CHOICES,
)
from analyze.form_controls import options, row_check, row_choice, row_text
from ui.controls import spec as k
from ui.controls.spec import ControlSpec, Option

FLUOR_BACKGROUND_TIP = (
    "What every fluorescence number of a nanowell is measured above — cell fluorescence (mean per cell) and nanowell fluorescence "
    "alike.\n"
    "This well's nanowell floor: the bare floor between and under the cells of the same tile. It needs nothing "
    "else, but nanowells crowded with cells leave little bare floor to read it from.\n"
    "Empty reference well: the floor of the Empty reference well's nanowells at the same timepoint, which no cell "
    "of the measured well can raise. Where that well has no level for a channel (no image in it, or it was not "
    "measured), that channel's fluorescence is left blank with the reason, never measured above something else.\n"
    "A nanowell run applies no Image correction (flat-field or background subtraction); that section is hidden "
    "while Nanowell array is chosen.")
REGISTRATION_TIP = (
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
FIELDS = (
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


#: The fields of :data:`FIELDS` that set the cell count, built with the count's other settings in the Segmentation
#: section (:meth:`AnalyzeNanowellSectionMixin._build_nanowell_count_rows`) rather than in the section's own rows.
COUNT_FIELDS = ("nanowell_cell_diameter_um", "nanowell_flow_threshold", "nanowell_cellprob_threshold")


#: A custom format's geometry (tracker A7), shown only while the format is Custom.
CUSTOM_FIELDS = (
    ("nanowell_diameter_um", "Nanowell diameter (µm)", "_nanowell_diameter_edit",
     "The nanowells' diameter on this plate."),
    ("nanowell_pitch_um", "Lattice pitch (µm)", "_nanowell_pitch_edit",
     "Centre-to-centre distance between neighbouring nanowells. A starting value: the run measures the pitch on "
     "the tiles, from half to twice this."),
)

#: The tile grid for a dataset with no acquisition record (tracker P15, A8). The scan order is a combo, apart.
GRID_FIELDS = (
    ("nanowell_grid", "Tile grid", "_nanowell_grid_edit",
     "Only for a dataset with no acquisition record: the tiles of a well as ROWSxCOLUMNS (e.g. 5x5). Fields are "
     "taken in the order of their names, numerically, along the scan order. A record, when there is one, wins."),
    ("nanowell_overlap_percent", "Tile overlap (%)", "_nanowell_overlap_edit",
     "Only with a tile grid: the overlap set in the acquisition software."),
    ("nanowell_pixel_size_um", "Pixel size (µm)", "_nanowell_pixel_edit",
     "Only with a tile grid: the images' pixel size."),
)


def scan_label(value: str) -> str:
    """``"top-left-row-serpentine"`` as a person reads it: ``"Top-left corner, by row, serpentine"``."""
    parts = value.split("-")
    corner, major = f"{parts[0]}-{parts[1]}", parts[2]
    serpentine = ", serpentine" if len(parts) > 3 else ""
    return f"{corner.capitalize()} corner, by {major}{serpentine}"


# ── what decides when the controls act ──────────────────────────────────────

def nanowell_on(store) -> bool:
    """Whether the form is in nanowell mode (Plate type: Nanowell array)."""
    return bool(store.read("analyze.nanowell_on"))


def nanowell_path(key: str) -> str:
    """The state path of the section's value *key* (a run-option key)."""
    return f"analyze.nanowell.{key}"


MODE_OFF = "Turn on Nanowells mode to set this"


def _off(store) -> str | None:
    """Greyed while the mode is off (the section is hidden then), with the reason."""
    return None if nanowell_on(store) else MODE_OFF


def label_free_available(store) -> bool:
    """Whether this build can segment label-free: nanowell mode is label-free only, and a profile without Cellpose has none."""
    return bool(store.read("analyze.nanowell_available"))


NO_LABEL_FREE = "Nanowell mode needs label-free (Cellpose) segmentation, which this build does not include."
CELL_DIAMETER_UNUSED = "Not used with Resize: None — Cellpose segments each image as imaged, at any pixel size."


def _mode_unavailable(store) -> str | None:
    return None if label_free_available(store) else NO_LABEL_FREE


_CHANNELS = k.card("Channels")
_NW = k.card("Nanowell array")

# ── the mode: Plate type, and its one state ─────────────────────────────────

#: The mode as a check box nothing shows: the one widget everything that sets the mode (the sidecar restore, the job
#: edit, the tests) reaches, bound to the same state as the segmented control that shows it.
NANOWELL_MODE = row_check(
    "analyze_nanowell_mode", "Nanowell array", "analyze.nanowell_on", _CHANNELS,
    tooltip="Process each well at each timepoint as a tiled array of nanowells.", disabled=_mode_unavailable)


def _plate_type_options(store) -> list[Option]:
    return [Option(False, "Standard plate"), Option(True, "Nanowell array", enabled=label_free_available(store))]


PLATE_TYPE = ControlSpec(
    id="analyze_plate_type", kind=k.SEGMENTED, label="Plate type", place=_CHANNELS, bind="analyze.nanowell_on",
    options=_plate_type_options, label_hidden="the row's own label names it",
    tooltip=lambda store: "" if label_free_available(store) else NO_LABEL_FREE)

# ── pop-ups ─────────────────────────────────────────────────────────────────

PLATE_FORMAT = row_choice(
    "analyze_nanowell_format", "Plate format", nanowell_path("nanowell_format"), _NW, options(PLATE_FORMAT_CHOICES),
    disabled=_off,
    tooltip=("Fixes the lattice pitch and the nanowell diameter the array is found with "
             "(with an inferred array geometry, what is measured is compared with)."))
GEOMETRY = row_choice("analyze_nanowell_geometry", "Array geometry", nanowell_path("nanowell_geometry"), _NW,
                      options(GEOMETRY_CHOICES), disabled=_off)
CELLPOSE_MODEL = row_choice("analyze_nanowell_model", "Cellpose model", nanowell_path("nanowell_cellpose_model"), _NW,
                            options(CELLPOSE_MODEL_CHOICES), disabled=_off)
SEGMENT_ON = row_choice("analyze_nanowell_segment_on", "Segment on", nanowell_path("nanowell_segment_on"), _NW,
                        options(SEGMENT_ON_CHOICES), disabled=_off)
SEGMENT_SCOPE = row_choice("analyze_nanowell_segment_scope", "Segment", nanowell_path("nanowell_segment_scope"), _NW,
                           options(SEGMENT_SCOPE_CHOICES), disabled=_off)
RESIZE = row_choice("analyze_nanowell_resize", "Resize", nanowell_path("nanowell_resize"), _NW,
                    options(RESIZE_CHOICES), disabled=_off)
FLUOR_BACKGROUND = row_choice("analyze_nanowell_fluor_background", "Fluorescence background",
                              nanowell_path("nanowell_fluor_background"), _NW, options(FLUOR_BACKGROUND_CHOICES),
                              disabled=_off)
# "bottom right column serpentine" is wider than the sidebar's field column: the closed combo elides it, the list shows
# it whole, and the tooltip names the current choice.
SCAN_ORDER = row_choice(
    "analyze_nanowell_scan", "Scan order", nanowell_path("nanowell_scan"), _NW,
    options((value, scan_label(value)) for value in SCAN_CHOICES), disabled=_off,
    tooltip=lambda store: scan_label(store.read(nanowell_path("nanowell_scan")) or SCAN_CHOICES[0]))

# ── the numeric boxes ───────────────────────────────────────────────────────


def _diameter_disabled(store) -> str | None:
    """The cell diameter changes nothing with Resize: None (the count tells Cellpose no diameter, so it is not asked for)."""
    if store.read(nanowell_path("nanowell_resize")) == "none":
        return CELL_DIAMETER_UNUSED
    return _off(store)


def field_spec(key: str, label: str) -> ControlSpec:
    """The text box of one numeric field: seeded as the form prefills it, its placeholder the pipeline's default."""
    return row_text(f"analyze_{key}", label, nanowell_path(key), _NW, width=70,
                    placeholder=PLACEHOLDERS.get(key) or DEFAULTS[key] or "default",
                    disabled=_diameter_disabled if key == "nanowell_cell_diameter_um" else _off)


FIELD_SPECS = {key: field_spec(key, label) for key, label, _attr, _tip in FIELDS + CUSTOM_FIELDS + GRID_FIELDS}

REGISTRATION = row_text("analyze_nanowell_registration", "Reuse registration", nanowell_path(REGISTRATION_FROM_KEY), _NW,
                        placeholder="(the output folder's own)", disabled=_off)
REGISTRATION_BROWSE = ControlSpec(
    id="analyze_nanowell_registration_browse", kind=k.ACTION, label="Browse…", button=k.DEFAULT, place=_NW,
    disabled=_off, on_press=lambda store: store.press("browse_nanowell_registration"))
TEST_DETECTION = ControlSpec(
    id="analyze_nanowell_preview", kind=k.ACTION, label="Test detection…", button=k.DEFAULT, place=_NW, disabled=_off,
    on_press=lambda store: store.press("nanowell_preview"),
    tooltip=("Run registration and detection on one well at one timepoint and show the montage with every nanowell "
             "labelled, before starting a plate-wide run."))


#: What a row says of its control where the row, and not the control, carries the tooltip, by the control's id.
ROW_HELP: dict[str, str] = {
    GEOMETRY.id: (
        "Hexagonal lattice in a circle: the array is found at the plate format's diameter, as a hexagonal "
        "lattice inside a circular outline. Infer from the image: the nanowells are found by their contrast "
        "(light wells on a dark lattice) and the lattice kind (hexagonal or square), pitch, orientation and "
        "the array's outline are read from where they are; the format's pitch and diameter are only compared "
        "with what is measured, and a disagreement is reported."),
    SCAN_ORDER.id: (
        "Only with a tile grid: where the stage started and how it ran."),
    CELLPOSE_MODEL.id: (
        "The model the cell count segments with. cpsam: Cellpose-SAM, Cellpose 4's model, which the app "
        "installs. cyto3: Cellpose 3's generalist. livecell_cp3: the Cellpose 3 model trained on "
        "phase-contrast images of eight cell lines (LIVECell). cyto3 and livecell_cp3 run only where "
        "Cellpose 3 is installed; on Cellpose 4 the run refuses them by name rather than segmenting with "
        "another model. Compare them on your plate with Test detection, whose crops show the run's own "
        "segmentation. Weights download on first use."),
    SEGMENT_ON.id: (
        "What the cell count's model is given. Raw image: each tile as imaged, what Cellpose's models were "
        "trained on; only a cell centred inside a nanowell is counted. Rim-removed: each nanowell divided by "
        "the empty-nanowell picture, which removes the rim but is a ratio image no model was trained on. "
        "Compare the two on one well with Test detection."),
    SEGMENT_SCOPE.id: (
        "How much of each tile the model is given. Each nanowell: one call per nanowell, on a crop just "
        "larger than it, scaled with its whole tile's brightness range, so the lattice between nanowells is "
        "never segmented — much faster with Cellpose-SAM. Whole tile: one call on the whole tile, which is "
        "how earlier runs counted. Only a cell whose centre lies inside a nanowell is counted either way. "
        "Compare the two on one well with Test detection."),
    RESIZE.id: (
        "Whether Cellpose resizes each image before segmenting it. To the cell diameter: by 30 ÷ the cell "
        "diameter in pixels, so a cell reaches the 30 pixels Cellpose's models work at — for cells smaller "
        "than that, an enlargement that multiplies the pixels the network runs on (x2 is four times the "
        "work). None: each image is segmented as imaged, much faster for small cells, at whatever the model "
        "makes of cells at that size. Compare the two counts on one well before a plate-wide run."),
    FLUOR_BACKGROUND.id: FLUOR_BACKGROUND_TIP,
    REGISTRATION.id: REGISTRATION_TIP,
    **{FIELD_SPECS[key].id: tip for key, _label, _attr, tip in FIELDS + CUSTOM_FIELDS + GRID_FIELDS},
}


def default_values() -> dict:
    """What the section's state holds on a fresh form: each pop-up on its first choice, each numeric box as the form
    prefills it (``PREFILLED``, else blank), no registration folder."""
    out: dict = {key: PREFILLED.get(key, "") for key in FIELD_SPECS}
    out.update({
        "nanowell_format": PLATE_FORMAT_CHOICES[0][0], "nanowell_geometry": GEOMETRY_CHOICES[0][0],
        "nanowell_cellpose_model": CELLPOSE_MODEL_CHOICES[0][0], "nanowell_segment_on": SEGMENT_ON_CHOICES[0][0],
        "nanowell_segment_scope": SEGMENT_SCOPE_CHOICES[0][0], "nanowell_resize": RESIZE_CHOICES[0][0],
        "nanowell_fluor_background": FLUOR_BACKGROUND_CHOICES[0][0], "nanowell_scan": SCAN_CHOICES[0],
        REGISTRATION_FROM_KEY: ""})
    return out


def recorded_values(d: dict) -> dict:
    """What the section holds once a dataset's own options are put back on it: *d* is argparse-style (a sidecar's
    ``execution_options``, or a job's ``opts``). The page shows these and an agent's re-run is made of them."""
    plate_format = str(d.get("nanowell_format") or "").strip()
    # A key the dataset does not state is blank, not whatever the previous dataset left in the box: a nanowell run that stated
    # none used the pipeline's default. A dataset that was no nanowell run states nothing about them, so a field the form
    # prefills goes back to that.
    out: dict = {"nanowell_format": plate_format}
    for key in FIELD_SPECS:
        value = d.get(key)
        blank = "" if plate_format else PREFILLED.get(key, "")
        out[key] = blank if value is None else f"{value:.12g}" if isinstance(value, float) else str(value)
    out["nanowell_scan"] = str(d.get("nanowell_scan") or SCAN_CHOICES[0])
    # Absent or None is a run that did not choose: the format's hexagonal lattice in a circle.
    out["nanowell_geometry"] = str(d.get("nanowell_geometry") or GEOMETRY_CHOICES[0][0])
    # A run that named no model ran cyto3, and shows it; a new form starts on the default.
    named = d.get("nanowell_cellpose_model") if "nanowell_cellpose_model" in d else CELLPOSE_MODEL_CHOICES[0][0]
    out["nanowell_cellpose_model"] = str(named or LEGACY_CELLPOSE_MODEL)
    # The same for the segmenter's input: a run that named none segmented the rim-removed image.
    named = d.get("nanowell_segment_on") if "nanowell_segment_on" in d else SEGMENT_ON_CHOICES[0][0]
    out["nanowell_segment_on"] = str(named or LEGACY_SEGMENT_ON)
    # And for how much of a tile it is given: a nanowell run that named none segmented whole tiles. The flag was born
    # defaulting to "nanowells", so every run since records it and an absent key is an older run; only a dataset that was not
    # analysed as arrays starts on the default.
    named = d.get("nanowell_segment_scope") or LEGACY_SEGMENT_SCOPE if plate_format else SEGMENT_SCOPE_CHOICES[0][0]
    out["nanowell_segment_scope"] = str(named or LEGACY_SEGMENT_SCOPE)
    # And for the resize: absent or None is a run that resized to the cell diameter, every run's default.
    out["nanowell_resize"] = str(d.get("nanowell_resize") or RESIZE_CHOICES[0][0])
    # And for the fluorescence background: absent or None is a run that measured above each tile's own floor.
    out["nanowell_fluor_background"] = str(d.get("nanowell_fluor_background") or FLUOR_BACKGROUND_CHOICES[0][0])
    out[REGISTRATION_FROM_KEY] = str(d.get(REGISTRATION_FROM_KEY) or "").strip()
    return out


def option_values(state) -> dict:
    """The section's run options: every key present, the format empty while the mode is off."""
    values = state.nanowell
    out = {"nanowell_format": values.get("nanowell_format") if state.nanowell_on else ""}
    for key, _label, _attr, _tip in FIELDS + CUSTOM_FIELDS + GRID_FIELDS:
        out[key] = str(values.get(key, "")).strip()
    out["nanowell_scan"] = values.get("nanowell_scan") or SCAN_CHOICES[0]
    out["nanowell_geometry"] = values.get("nanowell_geometry") or GEOMETRY_CHOICES[0][0]
    out["nanowell_cellpose_model"] = values.get("nanowell_cellpose_model") or CELLPOSE_MODEL_CHOICES[0][0]
    out["nanowell_segment_on"] = values.get("nanowell_segment_on") or SEGMENT_ON_CHOICES[0][0]
    out["nanowell_segment_scope"] = values.get("nanowell_segment_scope") or SEGMENT_SCOPE_CHOICES[0][0]
    out["nanowell_resize"] = values.get("nanowell_resize") or RESIZE_CHOICES[0][0]
    out["nanowell_fluor_background"] = values.get("nanowell_fluor_background") or FLUOR_BACKGROUND_CHOICES[0][0]
    out[REGISTRATION_FROM_KEY] = str(values.get(REGISTRATION_FROM_KEY, "")).strip()
    return out


SPECS: tuple[ControlSpec, ...] = (
    NANOWELL_MODE, PLATE_TYPE, PLATE_FORMAT, GEOMETRY, CELLPOSE_MODEL, SEGMENT_ON, SEGMENT_SCOPE, RESIZE,
    FLUOR_BACKGROUND, SCAN_ORDER, *FIELD_SPECS.values(), REGISTRATION, REGISTRATION_BROWSE, TEST_DETECTION)
