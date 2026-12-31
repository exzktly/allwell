"""The Analyze form's Image correction and Measurements & filters sections, as control specs.

Every box of the two sections is a spec over :class:`~analyze.form_state.AnalyzeFormState` and is rendered into the row
the section builds for it (``analyze.qc_section``): the flat-field and background pop-ups, the Background well, the
radii and their *Disable* boxes, the FFT and mesh settings, the shape metrics, the debris gate and the focus
measurement. The binder keeps each on its state, so a run reads the state and nothing reads a box, and a restore that
sets a box from code (a sidecar, a preset, a queued job) reaches the state through the same change signal it always
raised.

What decides when a row is on screen is in the spec (``visible``), not in a function that hides rows: a radius row is
offered for the methods that take a radius, the FFT cut-offs for FFT band-pass, the mesh settings for Robust local
mesh, the debris bounds while debris removal is ticked and the focus cut while the measurement is on. The Background
well is the one control that stays in its row and greys instead (``disabled``): it is hidden by the section with its
*Required* note, and a box a run does not read is not enabled either way, which the form's tests read.

Hand-built and why: the help paragraphs under the FFT, mesh and focus rows and the two notes about the Background well
and a typed focus cut are labels with no value, so they are the section's, shown by :func:`sync_hints` after every
refresh with the same predicates the specs use.
"""

from __future__ import annotations

from analyze.form_controls import options, row_check, row_choice, row_text
from pipeline.background import DEFAULT_BACKGROUND_METHOD, default_background_radius
from ui import text_roles
from ui.controls import spec as k
from ui.controls.spec import ControlSpec

#: Flat-field choices, ``(pipeline value, label)``. The value is the ``--flatfield`` argument and what
#: ``pipeline_info.json`` records; the label is what the form shows. ``none`` leads because it is the default.
FLATFIELD_OPTIONS = (
    ("none", "None"),
    ("empty_well", "From blank well(s)"),
    ("gaussian", "Self (Gaussian blur)"),
    ("basic", "Whole plate (BaSiC)"),
)

#: Background-subtraction choices, ``(pipeline value, label)``, as above.
BACKGROUND_OPTIONS = (
    ("none", "None"),
    ("robust_mesh", "Robust local mesh"),
    ("sliding_disk", "Rolling disk"),
    ("top_hat", "Top-hat"),
    ("fov_median", "Field median"),
    ("empty_well", "From blank well(s)"),
    ("fft_bandpass", "FFT band-pass"),
)

#: What a fresh form runs with: the command line's own defaults, so a run started here and one started from
#: ``process_microscopy.py`` with no flags correct the same way — no flat-field, and a robust-local-mesh background. Neither
#: needs a blank well; the flat-field default used to be ``empty_well``, which refused to run until one was named, in a
#: section a new user had never opened.
DEFAULT_FLATFIELD = "none"
DEFAULT_BACKGROUND = DEFAULT_BACKGROUND_METHOD

_CORRECTION = k.card("Image correction")
_MEASURE = k.card("Measurements & filters")


# ── what decides which rows are offered ──────────────────────────────────────

def _background(store) -> str:
    return store.read("analyze.background")


def uses_blank_well(store) -> bool:
    """Whether a correction reads the Background well: the flat-field or the background method is *From blank well(s)*."""
    return "empty_well" in (store.read("analyze.flatfield"), _background(store))


def radius_wanted(store) -> bool:
    """The radius is the background scale for the morphological and sliding-disk methods, the tile size for robust mesh
    and the large-structure cut-off for FFT band-pass."""
    return _background(store) in ("top_hat", "sliding_disk", "robust_mesh", "fft_bandpass")


def disable_wanted(store) -> bool:
    """A *Disable* box skips the background step, so it is offered for every method that has one, *From blank well(s)* and
    *Field median* included: a ticked box applies to the run, so it must be on screen."""
    return _background(store) != "none"


def blank_background(store) -> bool:
    """Whether the background method is *From blank well(s)*, under which the *Disable* boxes carry their note."""
    return _background(store) == "empty_well"


def fft_wanted(store) -> bool:
    return _background(store) == "fft_bandpass"


def mesh_wanted(store) -> bool:
    return _background(store) == "robust_mesh"


def debris_wanted(store) -> bool:
    return bool(store.read("analyze.qc_remove_debris"))


def focus_wanted(store) -> bool:
    return bool(store.read("analyze.measure_focus"))


def focus_cut_dropped(store) -> bool:
    """A cut was typed while the measurement it belongs to is off, so the run would drop it."""
    return not focus_wanted(store) and bool(str(store.read("analyze.focus_min")).strip())


def blank_well_missing(store) -> bool:
    return uses_blank_well(store) and not str(store.read("analyze.background_well")).strip()


BLANK_WELL_UNUSED = "Used only by a From blank well(s) correction."

# ── Image correction ─────────────────────────────────────────────────────────

FLATFIELD = row_choice(
    "analyze_flatfield", "Flat-field correction", "analyze.flatfield", _CORRECTION, options(FLATFIELD_OPTIONS),
    tooltip=("Evens out uneven illumination by dividing each channel by a "
             "smooth, mean-1 field, before background subtraction.\n"
             "• None — no correction (the default).\n"
             "• From blank well(s) — the field is the Background well's own "
             "intensity. Needs a Background well.\n"
             "• Self (Gaussian blur) — each image's own heavy blur; no reference.\n"
             "• Whole plate (BaSiC) — the median of a sample across the plate, "
             "one field per channel."))

BACKGROUND = row_choice(
    "analyze_background", "Background subtraction", "analyze.background", _CORRECTION, options(BACKGROUND_OPTIONS),
    tooltip=("How a baseline is removed from each channel:\n"
             "• None — nothing removed.\n"
             "• Robust local mesh — a sigma-clipped background on a coarse grid; "
             "best on uneven background with bright or confluent objects "
             "(the default).\n"
             "• Rolling disk — a smooth disk baseline.\n"
             "• Top-hat — fast, but leaves square halos on uneven background.\n"
             "• Field median — one number per image; does not flatten gradients.\n"
             "• From blank well(s) — the Background well's measured background.\n"
             "• FFT band-pass — removes low frequencies whatever the object size.\n"
             "The radius below sets each method's scale."))


def radius_hint(method: str, pixel_size_um) -> str:
    """What a blank radius box runs with, as the box's placeholder: ``60 µm (297 px)`` where the radius is scaled from a known
    pixel size (:func:`pipeline.background.default_background_radius`), else ``100 px``."""
    pixels, micrometres = default_background_radius(method, pixel_size_um)
    return f"{micrometres:g} µm ({pixels} px)" if micrometres is not None else f"{pixels} px"


RADIUS_NIR = row_text("analyze_tophat_radius_nir", "Segmentation-channel radius", "analyze.tophat_radius_nir",
                      _CORRECTION, width=60, visible=radius_wanted)
NO_TOPHAT_NIR = row_check("analyze_no_tophat_nir", "Disable", "analyze.no_tophat_nir", _CORRECTION,
                          visible=disable_wanted)
RADIUS_FLUOR = row_text("analyze_tophat_radius_fluor", "Other channels' radius", "analyze.tophat_radius_fluor",
                        _CORRECTION, width=60, visible=radius_wanted)
NO_TOPHAT_FLUOR = row_check("analyze_no_tophat_fluor", "Disable", "analyze.no_tophat_fluor", _CORRECTION,
                            visible=disable_wanted)

#: The two rows' labels: with a radius box, and without one (*From blank well(s)* and *Field median* take no radius).
RADIUS_ROW_LABELS = ("Segmentation-channel radius", "Other channels' radius")
PLAIN_ROW_LABELS = ("Segmentation channel", "Other channels")
#: Beside the *Disable* boxes under *From blank well(s)*: which image each box covers, and what else goes with it.
BLANK_DISABLE_NOTE = ("Disable beside Segmentation channel applies to the image of that channel that nuclei or cells "
                      "are found on. Under seeded watershed only the nuclei are found there: cells are grown from them "
                      "on the cytoplasm channel's image, which it does not change. Disable beside Other channels applies "
                      "to the saved and measured image of each channel, the segmentation channel's too. A Phase channel "
                      "is never corrected, whatever is ticked. With Flat-field correction also From blank well(s), a "
                      "disabled step leaves out the flat-field too.")

RADIUS_HELP = ("Radius = background scale (px); the second radius applies to every "
               "channel other than the segmentation channel. For FFT band-pass it is "
               "the large-structure (low-frequency) cutoff; for Robust local mesh it "
               "is the tile size. Blank: 100 px, except for Robust local mesh when the "
               "pixel size is known (the input's acquisition record, or Pixel size for a "
               "whole-volume run), where it is 60 µm converted to pixels. A radius you "
               "type is used as typed.")

FFT_SMALL_NIR = row_text("analyze_fft_small_nir", "Segmentation small px", "analyze.fft_small_nir", _CORRECTION,
                         width=60, visible=fft_wanted)
FFT_SMALL_FLUOR = row_text("analyze_fft_small_fluor", "Other small px", "analyze.fft_small_fluor", _CORRECTION,
                           width=60, visible=fft_wanted)
FFT_HINT = ("Small-structure cutoff (px): 0 = high-pass only "
            "(no denoise); >1 attenuates features smaller than "
            "this for a true band-pass.")

MESH_RATIO = row_text("analyze_mesh_ratio", "Mesh tile ratio", "analyze.mesh_ratio", _CORRECTION, width=60,
                      visible=mesh_wanted)
MESH_SIGMA = row_text("analyze_mesh_sigma", "Mesh sigma-clip", "analyze.mesh_sigma", _CORRECTION, width=60,
                      visible=mesh_wanted)
MESH_HINT = ("Tile = radius / ratio (larger → coarser, smoother "
             "background). Sigma-clip threshold: smaller rejects "
             "bright object pixels more aggressively on crowded "
             "fields. Defaults 3.0 / 3.0.")

BACKGROUND_WELL = row_text(
    "analyze_background_well", "Background well", "analyze.background_well", _CORRECTION, width=160,
    placeholder="H12, G12 or H01:H12",
    tooltip=("The empty well(s) a From blank well(s) correction reads: one (H12), "
             "several (H12, G12) or a block (H01:H12), mixed freely. Several are "
             "pooled, per timepoint, unless Pair blanks… gives each its own "
             "wells."),
    disabled=lambda store: None if uses_blank_well(store) else BLANK_WELL_UNUSED)
BLANK_WELL_NEEDED = "Required — name the blank well(s) this correction reads."

# ── Measurements & filters ───────────────────────────────────────────────────

SHAPE_METRICS_TIP = ("Per-cell morphology features to measure, written as shape_… "
                     "columns. Cell centroids are always recorded.")


def shape_options(_store) -> list:
    """The shape metrics the pipeline can write, by their labels. Read from the pipeline when the form is built:
    importing it at module scope would pull scikit-image into the form's import cost."""
    import pipeline.shape_features as sfc
    from ui.controls.spec import Option

    return [Option(key, sfc.BY_KEY[key].label) for key in sfc.SELECTABLE_KEYS]


SHAPE_METRICS = ControlSpec(
    id="analyze_shape_metrics", kind=k.MULTI, label="Shape metrics", place=_MEASURE, bind="analyze.shape_features",
    options=shape_options, label_hidden="the row's own label names it")

REMOVE_DEBRIS = row_check(
    "analyze_qc_remove_debris", "Remove debris (drop regions outside the size / solidity bounds)",
    "analyze.qc_remove_debris", _MEASURE)
QC_MIN_AREA = row_text("analyze_qc_min_area", "Min / max area (px)", "analyze.qc_min_area", _MEASURE, width=80,
                       visible=debris_wanted)
QC_MAX_AREA = row_text("analyze_qc_max_area", "Min / max area (px)", "analyze.qc_max_area", _MEASURE, width=80,
                       visible=debris_wanted)
QC_MIN_SOLIDITY = row_text("analyze_qc_min_solidity", "Min solidity (0-1)", "analyze.qc_min_solidity", _MEASURE,
                           width=80, visible=debris_wanted)

MEASURE_FOCUS = row_check(
    "analyze_measure_focus", "Measure per-cell focus (boundary sharpness)", "analyze.measure_focus", _MEASURE,
    tooltip=("Adds one column per cell: how sharp the nucleus's own boundary is, "
             "in pixels, so it compares across cells, fields and plates and can "
             "flag a soft part of a field. Costs a few percent of the run; off, "
             "the dataset carries no focus evidence and asking later needs a "
             "re-run.\n\nStandard pipeline only: a nanowell run does not read "
             "this box. It measures every nanowell's rim focus regardless, and "
             "Review's Nanowells page judges focus from that."))
FOCUS_MIN = row_text(
    "analyze_focus_min", "Out of focus below", "analyze.focus_min", _MEASURE, width=80,
    placeholder=text_roles.NOT_SET, visible=focus_wanted,
    tooltip=("The focus value below which a cell is out of focus. Recorded with "
             "the dataset, not applied here: Review's Cell Gating excludes the "
             "cells and can undo it. Leave blank unless you have measured one — "
             "it depends mostly on the microscope, though clipping is the "
             "exception (a saturated nucleus reads sharper), and Review ▸ Cell "
             "Gating shows where to cut.\n\nStandard pipeline only: a nanowell "
             "run does not use this number. Its nanowells are judged by their "
             "rim focus against their own well's sharp rims, on Review's "
             "Nanowells page (Rim focus)."))
FOCUS_HINT = ("Recorded with the dataset, not applied here — Review's Cell Gating "
              "tab excludes the cells and can undo it. Find your number in "
              "Review ▸ Image Browser ▸ Playground.")
FOCUS_DROPPED = ("The threshold you typed is not being recorded, because the "
                 "measurement above is switched off. Tick it to keep the number "
                 "with the dataset.")

#: What the form writes beside or under a control instead of in its tooltip, by the control's id.
ROW_HELP: dict[str, str] = {
    RADIUS_NIR.id: RADIUS_HELP, RADIUS_FLUOR.id: RADIUS_HELP, FFT_SMALL_NIR.id: FFT_HINT, FFT_SMALL_FLUOR.id: FFT_HINT,
    MESH_RATIO.id: MESH_HINT, MESH_SIGMA.id: MESH_HINT, SHAPE_METRICS.id: SHAPE_METRICS_TIP}

SPECS: tuple[ControlSpec, ...] = (
    FLATFIELD, BACKGROUND, RADIUS_NIR, NO_TOPHAT_NIR, RADIUS_FLUOR, NO_TOPHAT_FLUOR, FFT_SMALL_NIR, FFT_SMALL_FLUOR,
    MESH_RATIO, MESH_SIGMA, BACKGROUND_WELL, SHAPE_METRICS, REMOVE_DEBRIS, QC_MIN_AREA, QC_MAX_AREA, QC_MIN_SOLIDITY,
    MEASURE_FOCUS, FOCUS_MIN)


def sync_hints(page) -> None:
    """Show the help paragraphs and notes that belong with a row, from the state: run after every refresh of the form's
    binder, with the predicates the specs use."""
    store = page._form_binder.store
    uses_blank = uses_blank_well(store)
    page._background_well_row.setVisible(uses_blank)
    page._background_well_needed_lbl.setVisible(blank_well_missing(store))
    radius = radius_wanted(store)
    for label, text in zip(page._bg_radius_labels, RADIUS_ROW_LABELS if radius else PLAIN_ROW_LABELS):
        label.setText(text)
    page._radius_help_icon.setVisible(radius)
    page._disable_note_lbl.setVisible(blank_background(store))
    for widget in page._fft_small_rows[2:]:
        widget.setVisible(fft_wanted(store))
    for widget in page._mesh_param_rows[2:]:
        widget.setVisible(mesh_wanted(store))
    for widget in page._focus_rows[1:]:
        widget.setVisible(focus_wanted(store))
    page._focus_dropped_hint.setVisible(focus_cut_dropped(store))
