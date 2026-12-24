"""The Playground's controls dock as specs (``ui.controls``): the frame's Channel, Timepoint and FOV and the file-open
commands, the Correction (stage, flat-field, background and its parameters), Live StarDist and its two thresholds, and
the Display options (LUT range, binary threshold, QC bounds, Binary / Color cells / Outlines).

What each control is is written here once; ``tab_view.build_playground_tab`` renders the specs into the dock and one
:class:`ui.controls.binding.Binder` keeps them on ``PlaygroundState``. :class:`PlaygroundStore` is the only place that
knows how a path maps onto the state; a write sets the field and re-renders (``controller.playground_on_change``), the
way the dock's handlers always did, so the controller reads no widget for any of them.

Which parameter rows a method takes (``visible``) and which a stage reads at all (``disabled``, with the reason) are
predicates of the state, so a stage that ignores a control leaves it greyed and says why instead of looking live.

Not specs: the Colormap (a ``LutSelector``), the buttons that run and stop a segmentation, a threshold sweep and a
focus measurement (the controller drives their enabled and visible state by handle while a worker runs), the zoom
buttons, and the Nanowell array section (``nanowell_view``).
"""

from __future__ import annotations

import math
from typing import Any

from pipeline.background import BACKGROUND_METHODS
from pipeline.cli_args import FLATFIELD_MODES
from pipeline.stardist import NMS_THRESH_HELP, PROB_THRESH_HELP
from review.domain import side_views as sv
from review.features.image_browser.playground import _side_views as side
from review.features.image_browser.playground import controller as ctl
from ui.controls import spec as k
from ui.controls.spec import ControlSpec, Option
from util.timepoint import label as timepoint_label

STAGES = (("raw", "Raw"), ("flatfield", "Flat-field only"), ("corrected", "Corrected"))
STAGE_TIP = (
    "Which pipeline stage is computed and shown. The controls below apply "
    "only to the stage selected here:\n"
    "• Raw — the unprocessed frame; no correction runs, so nothing below "
    "has any effect.\n"
    "• Flat-field only — the flat-field is applied; the background method "
    "and its parameters are not used.\n"
    "• Corrected — flat-field + background, what a pipeline run produces.")
LOOSE_IMAGE = "An image file opened from disk is the frame: press Use dataset to choose one from the plate."
NOT_AT_RAW = "Raw runs no correction."
NOT_AT_FLATFIELD = "Flat-field only does not use the background method."
NO_LOOSE_IMAGE = "No image file is open."
LIVE_TIP = (
    "Show StarDist labels computed here, instead of the ones a pipeline run "
    "already produced.\n"
    "The first Segment of a session loads TensorFlow into the application "
    "(~10-30 s, and roughly 1-2 GB that stays in use until you quit); after "
    "that each frame takes a few seconds.")
OPEN_TIP = (
    "Load a single image file straight from disk, instead of a frame from "
    "the loaded dataset. Works with no dataset open at all — the intended "
    "way to tune segmentation before running a plate.")
THRESHOLD_TIP = (
    "Binary-mode threshold for THIS frame (cells whose mean corrected "
    "intensity exceeds it are shown). Local to the Playground — does not "
    "change the app-wide ThreshFracOn.")
BINARY_TIP = "Fill the cells the mask found, on black, instead of showing the image."
COLORS_TIP = (
    "In Binary mode, give every label its own color instead of painting "
    "them all white — two nuclei that touch are otherwise one white shape, "
    "and whether the segmentation split them is the thing you are looking "
    "for.\n"
    "The color is a fixed function of the label id, so it does not change "
    "between redraws. It has no effect where there is no usable mask: that "
    "fallback thresholds pixels, and pixels have no labels to color.")
OUTLINES_TIP = (
    "Draw cell outlines over the image. Which mask they come from is named "
    "in the status line:\n"
    "• pipeline mask — the mask a run already produced. It does NOT respond "
    "to the Correction controls, because changing a correction does not "
    "re-segment.\n"
    "• live StarDist — labels this tab computed; press Segment to refresh "
    "them after a change.")
LUT_TIP = "LUT minimum, maximum (a number, or auto) and a reset to the displayed frame's range."
AUTO_TIP = "Reset the LUT min/max to the displayed frame's range."

#: Widths of the LUT fields and their Auto button (``tab_view`` named them).
LUT_FIELD_W, LUT_AUTO_W = 56, 54

#: The number each text field of a parameter holds, and what its field shows.
_NUMBER_FIELDS = ("radius", "fft_small", "mesh_ratio", "mesh_sigma", "qc_min_area", "qc_max_area")
_TEXT_PATHS = {"playground.seg_prob_text": "seg_prob_text", "playground.seg_nms_text": "seg_nms_text"}


def number_text(value) -> str:
    return "" if value is None else f"{float(value):g}"


def number_from_text(text: str) -> float | None:
    """The number a parameter field names, or ``None`` for text that names none, which leaves the field's value as it
    was (and the field re-reads it)."""
    try:
        value = float((text or "").strip())
    except ValueError:
        return None
    return value if math.isfinite(value) else None


class PlaygroundStore:
    """The Playground dock's state as paths (``playground.<field>``)."""

    def __init__(self, ctx) -> None:
        self.ctx = ctx
        #: ``{"channel": [...], "timepoint": [...], "fov": [...]}`` — scans of the dataset, set by
        #: ``controller.playground_repopulate_dropdowns`` when the page is shown or a dataset loads.
        self.frame_options: dict[str, list[str]] = {"channel": [], "timepoint": [], "fov": []}

    @property
    def st(self):
        return self.ctx.state.playground

    # ── predicates ──────────────────────────────────────────────────────────
    def loose(self) -> bool:
        return bool(str(self.st.loose_image_path or "").strip())

    def enabled(self) -> dict[str, bool]:
        return ctl.correction_controls_enabled(self.st.source)

    def side_offered(self) -> bool:
        return side.offered(self.ctx)

    def side_on(self) -> bool:
        return side.offered(self.ctx) and self.st.side_views

    def background_takes(self, *methods: str) -> bool:
        return self.st.background_method in methods

    # ── paths ───────────────────────────────────────────────────────────────
    def read(self, path: str) -> Any | None:
        st = self.st
        name = path.split(".", 1)[1]
        if name == "threshold":
            return ctl._effective_threshold(self.ctx)
        if name == "background_well":
            return st.background_well or ""
        if name in ("channel", "timepoint", "fov"):
            return getattr(st, name)
        if name in ("side_views", "side_mode"):
            return getattr(st, name)
        if name in ("source", "flatfield_mode", "background_method", "seg_live", "binary_mask",
                    "binary_label_colors", "show_overlay", "lut_min_text", "lut_max_text", "seg_prob_text",
                    "seg_nms_text", *_NUMBER_FIELDS):
            return getattr(st, name)
        raise KeyError(path)

    def write(self, path: str, value) -> None:
        st = self.st
        name = path.split(".", 1)[1]
        if name == "source":
            self._set_source(str(value or "corrected"))
        elif name in _NUMBER_FIELDS:
            if value is None:
                return
            if name == "radius":
                st.radius_typed = st.radius_typed or int(value) != st.radius     # an unchanged box is not a typed radius
            setattr(st, name, int(value) if name == "radius" else float(value))
        elif name == "background_well":
            st.background_well = str(value or "").strip() or None
        elif name in ("channel", "timepoint", "fov"):
            if not value:
                return
            setattr(st, name, str(value))
        elif name in ("lut_min_text", "lut_max_text"):
            setattr(st, name, str(value))
            self._remember_lut()
        elif path in _TEXT_PATHS:
            setattr(st, name, str(value))
            ctl.apply_seg_texts(st)
        elif name == "threshold":
            st.threshold = float(value)
        elif name in ("flatfield_mode", "background_method"):
            setattr(st, name, str(value))
            ctl.settle_default_radius(self.ctx)       # the default radius follows the method (60 µm is Robust local mesh's)
        elif name in ("seg_live", "binary_mask", "binary_label_colors", "show_overlay", "side_views"):
            setattr(st, name, bool(value))
        elif name == "side_mode":
            st.side_mode = str(value or sv.CUT)
        else:
            raise KeyError(path)
        self.redraw()

    def redraw(self) -> None:
        """Correct and draw the frame with what was written. An agent's request writes several settings first and draws once
        (``_agent_try``)."""
        ctl.playground_on_change(self.ctx)

    # ── what one control does beyond writing its field ──────────────────────
    def _remember_lut(self) -> None:
        st = self.st
        st.lut_by_source[st.source] = (st.lut_min_text, st.lut_max_text)

    def _set_source(self, new_source: str) -> None:
        """Change the stage; each stage keeps the LUT range typed for it."""
        st = self.st
        if new_source != st.source:
            self._remember_lut()                          # save the stage we're leaving
            st.source = new_source
            st.lut_min_text, st.lut_max_text = st.lut_by_source.get(new_source, ("auto", "auto"))

    def set_lut(self, low: str, high: str) -> None:
        """Both limits at once, with one redraw: the range slider's release (design tracker P3)."""
        st = self.st
        st.lut_min_text, st.lut_max_text = str(low), str(high)
        self._remember_lut()
        self.redraw()

    def lut_auto(self) -> None:
        st = self.st
        st.lut_min_text = st.lut_max_text = "auto"
        self._remember_lut()
        self.redraw()

    def open_image(self) -> None:
        from PySide6.QtWidgets import QFileDialog

        path, _filt = QFileDialog.getOpenFileName(
            self.ctx.window, "Open an image to work on", "", "Images (*.tif *.tiff *.png *.jpg *.jpeg);;All files (*)")
        if path:
            ctl.playground_open_loose_image(self.ctx, path)
            ctl.refresh_controls(self.ctx)

    def use_dataset(self) -> None:
        ctl.playground_clear_loose_image(self.ctx)
        ctl.refresh_controls(self.ctx)


def _frame_options(which: str):
    def options(s: PlaygroundStore) -> list[Option]:
        values = list(s.frame_options.get(which) or [])
        name = timepoint_label if which == "timepoint" else str
        return [Option(v, name(v)) for v in values] if values else [Option(None, "—")]
    return options


def _frame_disabled(s: PlaygroundStore) -> str | None:
    return LOOSE_IMAGE if s.loose() else None


def _stage_disabled(key: str, reason_at_flatfield: str):
    """The reason a stage ignores a control, or ``None``: ``key`` is a ``correction_controls_enabled`` entry."""
    def disabled(s: PlaygroundStore) -> str | None:
        if s.enabled()[key]:
            return None
        return NOT_AT_RAW if s.st.source == "raw" else reason_at_flatfield
    return disabled


_BACKGROUND_PARAMS = ("top_hat", "sliding_disk", "robust_mesh", "fft_bandpass")
_params_off = _stage_disabled("background_params", NOT_AT_FLATFIELD)


def _param(id_, label, field, *, visible_for, tooltip=""):
    return ControlSpec(id=id_, kind=k.TEXT, label=label, place=k.card("Correction"), bind=f"playground.{field}",
                       to_text=number_text, from_text=number_from_text, max_width=70, tooltip=tooltip,
                       visible=lambda s, m=visible_for: s.background_takes(*m), disabled=_params_off,
                       registry=f"_playground_{id_}_edit")


SPECS: tuple[ControlSpec, ...] = (
    # ── the frame ───────────────────────────────────────────────────────────
    # The frame's well is chosen on the ever-present sidebar plate (single-well on this tab), so there is no well
    # control here.
    ControlSpec(id="channel", kind=k.CHOICE, label="Channel", place=k.card("Frame"), bind="playground.channel",
                options=_frame_options("channel"), disabled=_frame_disabled, registry="_playground_chan_cb"),
    ControlSpec(id="timepoint", kind=k.CHOICE, label="Timepoint", place=k.card("Frame"),
                bind="playground.timepoint", options=_frame_options("timepoint"), disabled=_frame_disabled,
                registry="_playground_tp_cb"),
    ControlSpec(id="fov", kind=k.CHOICE, label="FOV", place=k.card("Frame"), bind="playground.fov",
                options=_frame_options("fov"), disabled=_frame_disabled, registry="_playground_fov_cb"),
    # A second frame source: any image file on disk. The selectors above address a loaded dataset, so without this
    # the tab — and the StarDist preview — is unusable until a plate has been analysed.
    ControlSpec(id="open_image", kind=k.ACTION, label="Open image…", place=k.card("Frame"), button=k.DEFAULT,
                on_press=lambda s: s.open_image(), tooltip=OPEN_TIP),
    ControlSpec(id="use_dataset", kind=k.ACTION, label="Use dataset", place=k.card("Frame"), button=k.DEFAULT,
                on_press=lambda s: s.use_dataset(), tooltip="Go back to the frame selected above.",
                disabled=lambda s: None if s.loose() else NO_LOOSE_IMAGE),

    # ── the correction ──────────────────────────────────────────────────────
    # The master switch for everything below it: on Raw no correction runs, on Flat-field only the background half is
    # skipped. It carries a caption above it saying what it governs (the three segments need more room than a
    # label column leaves), so the control itself has none.
    ControlSpec(id="stage", kind=k.SEGMENTED, label="Correct up to", place=k.card("Stage"), bind="playground.source",
                options=tuple(Option(key, label) for key, label in STAGES), tooltip=STAGE_TIP,
                label_hidden="a caption above it says what it governs", registry="_playground_source_seg"),
    ControlSpec(id="flatfield", kind=k.CHOICE, label="Flat-field", place=k.card("Correction"),
                bind="playground.flatfield_mode", options=tuple(Option(m, m) for m in FLATFIELD_MODES),
                disabled=_stage_disabled("flatfield", NOT_AT_RAW), registry="_playground_ff_cb"),
    ControlSpec(id="background", kind=k.CHOICE, label="Background", place=k.card("Correction"),
                bind="playground.background_method", options=tuple(Option(m, m) for m in BACKGROUND_METHODS),
                disabled=_stage_disabled("background", NOT_AT_FLATFIELD), registry="_playground_bg_cb"),
    _param("radius", "Radius", "radius", visible_for=_BACKGROUND_PARAMS),
    _param("fft_small", "Small px", "fft_small", visible_for=("fft_bandpass",)),
    _param("mesh_ratio", "Mesh ratio", "mesh_ratio", visible_for=("robust_mesh",)),
    _param("mesh_sigma", "Mesh sigma", "mesh_sigma", visible_for=("robust_mesh",)),
    ControlSpec(id="bgwell", kind=k.TEXT, label="Bg well", place=k.card("Correction"),
                bind="playground.background_well", placeholder="e.g. H12",
                visible=lambda s: s.st.flatfield_mode in ("empty_well", "basic") or s.background_takes("empty_well"),
                disabled=_stage_disabled("background_well", NOT_AT_RAW), registry="_playground_bgwell_edit", extra={"sample": "H12"}),

    # ── the live segmentation ───────────────────────────────────────────────
    ControlSpec(id="seg_live", kind=k.CHECKBOX, label="Live StarDist", place=k.card("Segmentation"),
                bind="playground.seg_live", tooltip=LIVE_TIP, registry="_playground_seg_live_cb"),
    # One help text per threshold, defined in pipeline.stardist and shown by both panels that expose these numbers.
    ControlSpec(id="seg_prob", kind=k.TEXT, label="Probability", place=k.card("Segmentation"),
                bind="playground.seg_prob_text", placeholder="auto", max_width=70, tooltip=PROB_THRESH_HELP,
                registry="_playground_seg_prob_edit", extra={"sample": "0.4"}),
    ControlSpec(id="seg_nms", kind=k.TEXT, label="Overlap (NMS)", place=k.card("Segmentation"),
                bind="playground.seg_nms_text", placeholder="auto", max_width=70, tooltip=NMS_THRESH_HELP,
                registry="_playground_seg_nms_edit", extra={"sample": "0.3"}),

    # ── the display ─────────────────────────────────────────────────────────
    ControlSpec(id="lut_min", kind=k.TEXT, label="LUT min/max", place=k.card("LUT", "range"),
                bind="playground.lut_min_text", max_width=LUT_FIELD_W, tooltip=LUT_TIP,
                registry="_playground_lmin_entry", extra={"sample": "100"}),
    ControlSpec(id="lut_max", kind=k.TEXT, label="LUT max", place=k.card("LUT", "range"),
                bind="playground.lut_max_text", max_width=LUT_FIELD_W, tooltip=LUT_TIP,
                registry="_playground_lmax_entry", extra={"sample": "4000"}),
    ControlSpec(id="lut_auto", kind=k.ACTION, label="Auto", place=k.card("LUT", "range"), button=k.DEFAULT,
                on_press=lambda s: s.lut_auto(), tooltip=AUTO_TIP, max_width=LUT_AUTO_W),
    # Frame-local binary threshold — drives binary mode; defaults to the channel's app-wide ThreshFracOn but editing
    # it here never writes back.
    ControlSpec(id="threshold", kind=k.NUMBER, label="Threshold", place=k.card("Threshold"),
                bind="playground.threshold", minimum=0.0, maximum=1e9, step=1.0, decimals=1, tooltip=THRESHOLD_TIP,
                registry="_playground_threshold_stepper"),
    # QC size-based cleanup (px², 0 = no bound) — previews the pipeline's debris gate by dropping out-of-range mask
    # labels from the overlay / binary.
    ControlSpec(id="qc_min", kind=k.TEXT, label="QC min area", place=k.card("Threshold"),
                bind="playground.qc_min_area", to_text=number_text, from_text=number_from_text, max_width=70,
                registry="_playground_qc_min_area_edit"),
    ControlSpec(id="qc_max", kind=k.TEXT, label="QC max area", place=k.card("Threshold"),
                bind="playground.qc_max_area", to_text=number_text, from_text=number_from_text, max_width=70,
                registry="_playground_qc_max_area_edit"),
    ControlSpec(id="binary", kind=k.CHECKBOX, label="Binary", place=k.card("Toggles"),
                bind="playground.binary_mask", tooltip=BINARY_TIP, registry="_playground_binary_cb"),
    ControlSpec(id="colors", kind=k.CHECKBOX, label="Color cells", place=k.card("Toggles"),
                bind="playground.binary_label_colors", tooltip=COLORS_TIP, registry="_playground_binary_colors_cb"),
    ControlSpec(id="overlay", kind=k.CHECKBOX, label="Outlines", place=k.card("Toggles"),
                bind="playground.show_overlay", tooltip=OUTLINES_TIP, registry="_playground_overlay_cb"),
    # Side views: an XZ strip under the image and a YZ strip beside it, cut through a crosshair a click places. Offered for a frame
    # that is a stack; greyed with the Z bar's own sentence for a field of one plane.
    ControlSpec(id="side_views", kind=k.CHECKBOX, label="Side views", place=k.card("Toggles"),
                bind="playground.side_views", tooltip=side.TIP, registry="_playground_side_cb",
                visible=lambda s: s.side_offered(), disabled=lambda s: side.unavailable_reason(s.ctx)),
    ControlSpec(id="side_mode", kind=k.CHOICE, label="Side views show", place=k.card("Toggles"),
                bind="playground.side_mode", options=tuple(Option(mode, text) for mode, text in sv.MODES),
                visible=lambda s: s.side_on(), registry="_playground_side_mode_cb"),
)
