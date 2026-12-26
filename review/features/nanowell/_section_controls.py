"""The Nanowells page's section controls as specs: the Display page's Plot section (**Show**, **Smoothing**, **Bins**)
the Data page's Statistics section (**Compare**, **Test**, the Rare responders tail, Stratify by and flagged crops, and
**vs**), its Cohort section's **Rim focus** and its Wells section's **Exclude**.

Written in the same shape as ``controls.py`` — whose :data:`SPECS` this module's :data:`SECTION_SPECS` joins, and whose
:class:`NanowellStore` reads and writes them through :func:`read` and :func:`write` — and kept apart only to keep each
file inside its line budget. Every control writes ``NanowellState`` through the controller's setter, which saves,
refreshes the page's controls and redraws.
"""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QHBoxLayout, QLabel, QWidget

from review.features.nanowell import _rare_controller as rc
from review.domain import nanowell_rim_focus as rfc
from review.features.nanowell import _anchor_queue as aq
from review.features.nanowell import _identity_check as icheck
from review.features.nanowell.state import EXTREMES_MAX_N
from review.features.nanowell import _goto_controller as gtc
from review.features.nanowell import goto_view as gv
from review.features.nanowell.identity_focus_compute import FOCUS_MODES
from review.features.nanowell import _qc_controller as qcc
from review.features.nanowell import _window_controller as wnc
from review.features.nanowell import controller as nwc
from review.features.nanowell import display_range_view as drv
from review.features.nanowell.state import IDENTITY_COLOURS, IDENTITY_MODES, POPOUT_LAYOUTS
from review.features.nanowell import identity_view as iv
from review.features.nanowell import full_montage_compute as fmc
from review.features.nanowell import qc_compute as qc
from review.features.nanowell import qc_view as qv
from review.features.nanowell import resolve_compute as rc_walk
from review.features.nanowell import exclude_view as ev
from review.features.nanowell import rim_focus_view as rv
from review.features.nanowell import distribution_style_compute as dsc
from review.features.nanowell import rare_strata_compute as strata
from review.features.nanowell import starting_cells_compute as scc
from review.features.nanowell import statistics_compute as sc
from review.features.nanowell import statistics_view as sv
from review.features.nanowell import subset_compute as ss
from review.features.nanowell import subset_view as sbv
from ui import theme
from ui.controls import spec as k
from ui.controls.build import adopt
from ui.controls.spec import ControlSpec, Option
from widgets.styled_slider import StyledSlider

# ── Plot: how the Distribution view draws its nanowells ──────────────────────

SHOW_TIP = (
    "How each well's nanowells are drawn.\n\n"
    "Auto: dots (a beeswarm) while a column holds four wells or fewer, violins past that, where a slot is too "
    "narrow for readable dots.\n"
    "Beeswarm: always dots, one per nanowell; a crowded slot draws what fits and writes +N under it for the rest.\n"
    "Violin: always a violin per well with a tick at its median (or mean, for a metric averaged per well). No dots "
    "are drawn, so single nanowells cannot be clicked.\n"
    "Histogram: always a histogram per well, mirrored about its slot, with the same tick. Every well's bars sum to 1 "
    "and all wells share one set of bins and one width scale, so widths compare across wells. No dots are drawn.")
BINS_TIP = (
    "How many bins the histograms split the figure's range into. An integer metric (a cell count) bins on whole "
    "numbers, one bin per value when the range fits.")
SMOOTH_TIP = (
    "How smooth the violins are: their kernel bandwidth as a multiple of the automatic one (Scott's rule). 1.00× is "
    "the automatic bandwidth; lower follows the data more closely, higher smooths more. Saved figures state any "
    "setting other than 1.00×.")

QUEUE_TIP = ("Step through every timepoint of the class chosen under Problem. Each opens where it is fixed, with a "
             "card above the figure saying what is wrong, what to click and where, and what happens next — for an "
             "anchor, click the central square and the next one opens. Back, Skip, One per well and Stop sit on the "
             "card and at the left of the view's controls while it runs (← → Esc), and you come back here at the "
             "end, with the selection it started with restored.")


PER_WELL_TIP = ("Only each well's first waiting timepoint. One anchor per well is usually enough: the re-run addresses "
                 "the well's other timepoints from it through the rest of the plate, and any it still cannot address "
                 "says so and waits for the next queue.")


def _distribution(s) -> bool:
    return s.st is not None and s.view == "distribution"


def _style_name(s) -> str:
    return dict(dsc.STYLES)[dsc.style_or_default(s.st.dist_style)]


def _smooth_disabled(s) -> str | None:
    return None if dsc.smooths(s.st.dist_style) else f"Show is {_style_name(s)}, which draws no violins."


def _bins_disabled(s) -> str | None:
    return None if dsc.style_or_default(s.st.dist_style) == dsc.HISTOGRAM else (
        f"Show is {_style_name(s)}, which draws no histograms.")


SECTION_SPECS: tuple[ControlSpec, ...] = (
    ControlSpec(id="dist_show", kind=k.SEGMENTED, label="Show", place=k.appearance("Plot"), bind="nanowell.dist_style",
                options=tuple(Option(key, label) for key, label in dsc.STYLES), visible=_distribution,
                tooltip=SHOW_TIP, registry="_nw_dist_style_seg"),
    # A slider, which the specs have no kind for: the page builds it (with its live readout) and ``adopt`` binds it.
    ControlSpec(id="dist_smooth", kind=k.NUMBER, label="Smoothing", place=k.appearance("Plot"),
                bind="nanowell.violin_smooth", minimum=dsc.SMOOTH_MIN, maximum=dsc.SMOOTH_MAX,
                visible=_distribution, disabled=_smooth_disabled, tooltip=SMOOTH_TIP,
                registry="_nw_violin_smooth_slider"),
    ControlSpec(id="dist_bins", kind=k.NUMBER, label="Bins", place=k.appearance("Plot"), bind="nanowell.hist_bins",
                minimum=dsc.BINS_MIN, maximum=dsc.BINS_MAX, visible=_distribution, disabled=_bins_disabled,
                tooltip=BINS_TIP, registry="_nw_hist_bins_spin"),
)


def build_smoothing_row(ctx, section, binder) -> None:
    """The Smoothing slider and its readout as one scope of *section*, the slider bound to its spec."""
    spec = next(s for s in SECTION_SPECS if s.id == "dist_smooth")
    holder = QWidget()
    row = QHBoxLayout(holder)
    row.setContentsMargins(0, 0, 0, 0)
    slider = StyledSlider(Qt.Horizontal, holder)
    slider.setRange(dsc.SMOOTH_MIN, dsc.SMOOTH_MAX)
    slider.setFixedWidth(theme.Metrics.num_field_w_lg)
    slider.setTracking(False)                     # one write on release, not one per pixel of the drag
    readout = QLabel(dsc.smooth_text(dsc.SMOOTH_DEFAULT), holder)
    slider.sliderMoved.connect(lambda value: readout.setText(dsc.smooth_text(value)))     # live while dragging
    row.addWidget(slider)
    row.addWidget(readout)
    group = section.add_scope(spec.label, holder)
    adopt(spec, slider, binder, item=group, registry=ctx.widgets)
    ctx.widgets.register("_nw_violin_smooth_label", readout)

    def follow() -> None:
        readout.setText(dsc.smooth_text(slider.value()))
        readout.setEnabled(slider.isEnabled())
        readout.setToolTip(slider.toolTip())

    binder.after_refresh(follow)


# ── Statistics: what the Statistics view compares, and how ───────────────────

#: The control combo's caption: "vs" beside a comparison of samples, **Control** for the Rare responders test, whose
#: every message asks for "the control group" — a two-letter "vs" was easy to miss and named it differently.
CONTROL_CAPTION = "Control"
VS_CAPTION = "vs"
CONTROL_TIP = ("The group every other group is tested against on the Statistics view, with wells as the replicate "
               "unit.")
DIRECTIONS, DIRECTION_TIP, STRATA_TIP, STRATA_NONE = sv.DIRECTIONS, sv._DIRECTION_TIP, sv._STRATA_TIP, sv.STRATA_NONE


def _statistics_view(s) -> bool:
    return s.st is not None and s.view == "statistics"


def _rare(s) -> bool:
    return sc.test_spec(s.st.stats_test)["kind"] == "rare"


def _on_statistics(s) -> bool:
    return _statistics_view(s) and not _rare(s)


def _on_rare(s) -> bool:
    return _statistics_view(s) and _rare(s)


def _strata_variables(s):
    return strata.strata_variables(getattr(s.ctx.state.selection, "variables", None))


def _strata_options(s) -> list[Option]:
    return [Option(strata.OFF, STRATA_NONE)] + [Option(v.id, v.name) for v in _strata_variables(s)]


def _control_options(s) -> list[Option]:
    """The *vs* list: none, then the groups (the Distribution view's comparison with a control) or, on the Statistics
    view, the samples of its unit."""
    names = ([] if s.st.data is None else control_choices(s.ctx, s.st) if s.view == "statistics"
             else list(nwc.page_groups(s.ctx)))
    return [Option("", "— none")] + [Option(name, name) for name in names]


def control_choices(ctx, st) -> list[str]:
    """What the *vs* list offers on the Statistics view: the samples of its unit — the wells drawn, or the groups."""
    if st.stats_unit == sc.NANOWELLS and sc.test_spec(st.stats_test)["kind"] != "rare":
        return nwc.page_wells(ctx)
    return list(nwc.page_groups(ctx))


def _flagged_reason(s) -> str | None:
    if s.st.rare_flagged:
        return None
    return (sv.FLAGGED_NONE_TIP if s.st.rare_footer is not None else
            sv.FLAGGED_RUNNING_TIP if s.st.control else sv.FLAGGED_NOT_RUN_TIP)


STATISTICS_SPECS: tuple[ControlSpec, ...] = (
    # One row, "Compare": what one value of a sample is, the test, and — for Rare responders — the tail and the
    # review of the flagged nanowells. Each control appears only where it applies, hidden rather than greyed.
    ControlSpec(id="stats_unit", kind=k.CHOICE, label="Compare", place=k.data("Statistics", "compare"),
                bind="nanowell.stats_unit", options=tuple(Option(key, sc.UNIT_LABELS[key]) for key in sc.UNITS),
                visible=_on_statistics, tooltip=sv._UNIT_TIP, registry="_nw_stats_unit_cb"),
    ControlSpec(id="stats_test", kind=k.CHOICE, label="Test", place=k.data("Statistics", "compare"),
                bind="nanowell.stats_test", options=tuple(Option(e["key"], e["label"]) for e in sc.TESTS),
                visible=_statistics_view, tooltip=sv._TEST_TIP, registry="_nw_stats_test_cb",
                label_hidden="it shares the Compare row's caption"),
    ControlSpec(id="rare_direction", kind=k.CHOICE, label="Responders", place=k.data("Statistics", "compare"),
                bind="nanowell.rare_direction", options=tuple(Option(key, label) for label, key in DIRECTIONS),
                visible=_on_rare, tooltip=DIRECTION_TIP, registry="_nw_rare_direction_cb",
                label_hidden="its entries name it: Responders higher or lower"),
    ControlSpec(id="rare_flagged", kind=k.ACTION, label="Review flagged crops", place=k.data("Statistics", "compare"),
                button=k.DEFAULT, visible=_on_rare, disabled=_flagged_reason,
                tooltip=lambda s: sv._FLAGGED_TIP if s.st.rare_flagged else "",
                on_press=lambda s: rc.open_flagged_popout(s.ctx), registry="_nw_stats_flagged_btn"),
    # Below it, for Rare responders, the sample variable that stratifies the test (a donor, a patient, a batch).
    ControlSpec(id="rare_strata", kind=k.CHOICE, label="Stratify by", place=k.data("Statistics"),
                bind="nanowell.rare_strata", options=_strata_options,
                visible=lambda s: _on_rare(s) and bool(_strata_variables(s)),
                tooltip=STRATA_TIP, compact=True, registry="_nw_rare_strata_cb"),
    # "vs" beside a comparison of samples, "Control" for the Rare responders test: a label that follows the state.
    ControlSpec(id="control", kind=k.CHOICE, label=lambda s: CONTROL_CAPTION if _on_rare(s) else VS_CAPTION,
                place=k.data("Statistics"), bind="nanowell.control", options=_control_options,
                visible=_statistics_view,
                tooltip=lambda s: sv.STATS_CONTROL_TIP if s.view == "statistics" else CONTROL_TIP,
                registry="_nw_control_cb"),
)
SECTION_SPECS = SECTION_SPECS + STATISTICS_SPECS


# ── Cohort: the rim focus rule; Wells: leaving a well out ────────────────────

NO_WELL = "No well is chosen to leave out."
RIM_OFF = "Turn on Rim focus first: the percentage is how sharp a rim must be to stay in."


def _draws_values(s) -> bool:
    return s.st is not None and s.draws_values


def _rim_pct_disabled(s) -> str | None:
    return None if nwc.focus_rule(s.ctx).enabled else RIM_OFF


def _exclude_visible(s) -> bool:
    return s.st is not None and s.shows_well() and not s.walking()


RIM_AND_WELLS_SPECS: tuple[ControlSpec, ...] = (
    # A mirror of the Cell Gating panel's nanowell focus switch, never a setting of its own: both write the dataset's QC
    # parameters, so the cells of an out-of-focus nanowell leave every tab. Shown on every view that draws values.
    ControlSpec(id="rim_focus", kind=k.CHECKBOX, label="Rim focus", place=k.data("Cohort", "rim"),
                bind="nanowell.rim_focus", visible=_draws_values, tooltip=rv.RIM_FOCUS_TIP,
                registry="_nw_rim_focus_box"),
    # A bare number, no suffix: Qt's spin box refuses typing and Backspace while the cursor sits in a suffix.
    ControlSpec(id="rim_pct", kind=k.NUMBER, label="Rim focus percentage", place=k.data("Cohort", "rim"),
                bind="nanowell.rim_focus_pct", minimum=int(round(100 * rfc.MIN_FRACTION)),
                maximum=int(round(100 * rfc.MAX_FRACTION)), visible=_draws_values, disabled=_rim_pct_disabled,
                tooltip=rv.RIM_FOCUS_TIP, registry="_nw_rim_focus_spin",
                label_hidden="a number on the Rim focus row, beside the switch that names it"),
    # Exclude takes the chosen well out of the page: a narrowing like the Subset. Shown exactly when the Well is.
    ControlSpec(id="exclude", kind=k.ACTION, label="Exclude", place=k.data("Wells"), button=k.DEFAULT,
                visible=_exclude_visible, disabled=lambda s: None if s.read("nanowell.well") else NO_WELL,
                tooltip=ev.EXCLUDE_TIP,
                on_press=lambda s: nwc.set_well_excluded(s.ctx, s.read("nanowell.well") or "", True),
                registry="_nw_exclude_well_btn"),
)
SECTION_SPECS = SECTION_SPECS + RIM_AND_WELLS_SPECS


# ── QC: which wells get a row, and the walk's settings and command ──────────

def _qc(s) -> bool:
    return s.st is not None and s.view == "qc"


def _walk(s):
    """``(matrix, the classes Resolve walks)`` for the plate as the QC view reads it."""
    matrix = qcc.matrix(s.ctx)
    return matrix, rc_walk.walk_states(matrix, s.st.anchor_queue_states)


def _queue_label(s) -> str:
    matrix, states = _walk(s)
    return qc.queue_label(matrix, s.st.anchor_queue_per_well, states)


def _queue_reason(s) -> str | None:
    why = qc.queue_tip(*_walk(s))
    if why:
        return why
    return "A walk is already running." if aq.active_queue(s.ctx) is not None else None


def _rerun_reason(s) -> str | None:
    anchored = bool(fmc.wells_to_rerun(s.st.data)) if s.st.data is not None else False
    return None if anchored else qv.RERUN_NONE


QC_SPECS: tuple[ControlSpec, ...] = (
    # "Show", not "Wells": it filters the list the view draws, and "Wells" read as the Well control beside it.
    ControlSpec(id="qc_wells", kind=k.SEGMENTED, label="Show", place=k.appearance("QC"), bind="nanowell.qc_wells",
                options=tuple(Option(key, label) for key, label in qv._WELLS), visible=_qc, tooltip=qv.WELLS_TIP,
                registry="_nw_qc_wells_seg"),
    # An option of the walk, not an action: a checkbox, which no one presses expecting a walk to start.
    ControlSpec(id="qc_per_well", kind=k.CHECKBOX, label="One per well", place=k.appearance("QC", "walk"),
                bind="nanowell.anchor_queue_per_well", visible=_qc, tooltip=PER_WELL_TIP,
                registry="_nw_qc_per_well_btn"),
    ControlSpec(id="qc_rerun", kind=k.ACTION, label="Re-run anchored wells…", place=k.appearance("QC", "walk"),
                button=k.DEFAULT, visible=_qc, disabled=_rerun_reason, tooltip=qv.RERUN_TIP,
                on_press=lambda s: nwc.rerun_anchored(s.ctx), registry="_nw_qc_rerun_btn"),
    # The page's one action: primary, and saying what it walks, so the option beside it visibly changes something.
    ControlSpec(id="queue", kind=k.ACTION, label=_queue_label, place=k.band(), button=k.PRIMARY, visible=_qc,
                disabled=_queue_reason, tooltip=QUEUE_TIP, on_press=lambda s: aq.start(s.ctx),
                registry="_nw_queue_btn"),
)
SECTION_SPECS = SECTION_SPECS + QC_SPECS


# ── Run identity check: offered on Identity and QC while a well's timepoints are unchecked ──────────────────────

def _offers_check(s, view: str) -> bool:
    """Shown on *view* while a well is unchecked or the check is running: a dataset the pipeline checked has nothing
    for it to do, and a button greyed for good would be one more thing to read past."""
    return (s.st is not None and s.view == view
            and (icheck.checking(s.ctx) or bool(icheck.unchecked_wells(s.ctx))))


def _check_spec(view: str, place) -> ControlSpec:
    prefix = "" if view == "identity" else f"{view}_"
    return ControlSpec(id=f"{prefix}identity_check", kind=k.ACTION, label=lambda s: icheck.label(s.ctx), place=place,
                       button=k.DEFAULT, visible=lambda s: _offers_check(s, view),
                       disabled=lambda s: icheck.disabled_reason(s.ctx), tooltip=icheck.TIP,
                       on_press=lambda s: icheck.run(s.ctx), registry=f"_nw_{prefix}identity_check_btn")


SECTION_SPECS = SECTION_SPECS + (_check_spec("qc", k.appearance("QC", "walk")),
                                 _check_spec("identity", k.appearance("Identity")))


# ── Identity: what the view compares and how the distance map is coloured ────

def _identity(s) -> bool:
    return s.st is not None and s.view == "identity"


def _identity_mode(s) -> str:
    return s.st.identity_mode if s.st.identity_mode in IDENTITY_MODES else IDENTITY_MODES[0]


IDENTITY_SPECS: tuple[ControlSpec, ...] = (
    ControlSpec(id="identity_mode", kind=k.SEGMENTED, label="Compare", place=k.appearance("Identity"),
                bind="nanowell.identity_mode", options=tuple(Option(key, label) for key, label in iv.MODES),
                visible=_identity, tooltip=iv.MODE_TIP, registry="_nw_identity_mode_seg"),
    # The colouring is the Distance map's only.
    ControlSpec(id="identity_colour", kind=k.SEGMENTED, label="Color", place=k.appearance("Identity"),
                bind="nanowell.identity_colour", options=tuple(Option(key, label) for key, label in iv.COLOURS),
                visible=lambda s: _identity(s) and _identity_mode(s) == "distance", tooltip=iv.COLOUR_TIP,
                registry="_nw_identity_colour_seg"),
    ControlSpec(id="identity_reset", kind=k.ACTION, label=iv.RESET_ZOOM_TEXT, place=k.appearance("Identity"),
                button=k.DEFAULT, visible=_identity, on_press=lambda s: iv.reset_zoom(s.ctx),
                tooltip="Show the whole of every panel again (double-clicking a panel does the same for that panel)",
                registry="_nw_identity_reset_zoom_btn"),
)
SECTION_SPECS = SECTION_SPECS + IDENTITY_SPECS


# ── Go to a nanowell: one box, one place, on every view that draws single nanowells ──────────────────────────

def _goes(s) -> bool:
    return s.st is not None and s.view not in gtc.NO_GOTO_VIEWS


def _goto_tip(s) -> str:
    zooms = s.view != "identity" or s.st.identity_mode in FOCUS_MODES
    return gv.TIP if zooms else gv.DIAGNOSTICS_TIP


GOTO_SPECS: tuple[ControlSpec, ...] = (
    # Enter goes, leaving the box does not: a command, not a setting (``commit="enter"``). The box shows the address last
    # gone to, unless the reader is typing in it (``read``).
    ControlSpec(id="goto", kind=k.TEXT, label="Nanowell", place=k.appearance("Go to a nanowell", "goto"),
                bind="nanowell.goto", placeholder="q,r", commit="enter", visible=_goes, tooltip=_goto_tip,
                registry="_nw_goto_edit", extra={"sample": "0,0"}),
    ControlSpec(id="goto_origin", kind=k.ACTION, label="Origin", place=k.appearance("Go to a nanowell", "goto"),
                button=k.DEFAULT, visible=_goes, tooltip=gv.ORIGIN_TIP, on_press=lambda s: _go_to_origin(s.ctx),
                registry="_nw_goto_origin_btn"),
)
SECTION_SPECS = SECTION_SPECS + GOTO_SPECS


def _go_to_origin(ctx) -> None:
    gtc.go_to_nanowell(ctx, "0,0")
    nwc._call(ctx, "_nw_refresh_controls")             # the box shows the address gone to


# ── Crops: the settings shared by the strip, the Extremes view, the pop-out and the Array view ──────────────

EXTREMES_TIP = ("How many nanowells each block shows: this many with the largest fold change and this many with the "
                 "smallest. A well with fewer shares them between the blocks, never showing one twice.")
IMAGE_CHANNEL_TIP = ("The channel the crops are cut from — the site detail's strip, Pop out, the Extremes montage — "
                      "and the Array view's Full resolution montage: the phase image, or a fluorescence channel the run "
                      "read. One setting wherever it is offered. The run montage is phase only.")
CROP_METRICS_TIP = ("Write each crop's numbers on it: its fold change in the corner and a line of its metrics along "
                     "its foot. Off leaves the crops bare; the row labels still give each nanowell's rank and value.")
POPOUT_METRICS_TIP = ("Write each crop's measurements under it — the same setting as the Extremes view's Metrics. "
                       "Here they end with the rim's focus as a percentage of its well's sharpest rims at that "
                       "timepoint, on the same scale as the Rim focus threshold.")
POPOUT_LABELS_TIP = ("Write each crop's timepoint over it and the line under the figure saying where the crops were "
                      "cut from and on what brightness scale. Off leaves the crops bare; the title still names the "
                      "nanowell and channel.")
CROP_CELLS_TIP = ("Draw the outline of each cell the run counted in the crop's own nanowell on every crop — the "
                   "strip, the pop-out and the Extremes montage. A cell the run kept no outline of (a plate analysed "
                   "before outlines were kept) is a dot at its centre. Cells of the neighbouring nanowells that the "
                   "crop's margin takes in are not drawn.")
LATTICE_REASON = "Lattice positions have no image under them: choose Positions ▸ Measured."
NO_FLUORESCENCE = "The run read no fluorescence channel: phase is all there is."
MONTAGE_IS_PHASE = "The run montage is the phase image only: choose Image ▸ Full resolution to draw a channel."


def _image_channel_options(s) -> list[Option]:
    """The phase image, then the run's fluorescence channels."""
    data = s.st.data if s.st is not None else None
    channels = list(getattr(data, "image_channels", None) or []) if data is not None else []
    phase = (getattr(data, "phase_token", "") or "") if data is not None else ""
    return [Option("", f"Phase ({phase})" if phase else "Phase")] + [Option(c, c) for c in channels]


def _no_channels(s) -> bool:
    data = s.st.data if s.st is not None else None
    return not (getattr(data, "image_channels", None) if data is not None else None)


def _image_channel_reason(s) -> str | None:
    return NO_FLUORESCENCE if _no_channels(s) else None


def _array_image_channel_reason(s) -> str | None:
    """The Array view's own greying of the image channel: the lattice frame and Image Off have no image, the run montage
    is phase only, and a run with no fluorescence has nothing to choose."""
    layers = s.st.layers
    if layers.lattice():
        return LATTICE_REASON
    if layers.image == "off":
        return "Image is Off."
    if layers.image == "montage":
        return MONTAGE_IS_PHASE
    return _image_channel_reason(s)


CROP_SPECS: tuple[ControlSpec, ...] = (
    # Each of these is ONE setting offered in several homes (the strip beside the site detail, the Extremes view, the
    # pop-out, the Array view): the spec is rendered once per home (``render_setting``) and the binder keeps every widget
    # on the state. The first home's registry name is the spec's; the other homes register theirs by hand.
    ControlSpec(id="crop_cells", kind=k.CHECKBOX, label="Cells", place=k.appearance("Crops"), bind="nanowell.crop_cells",
                tooltip=CROP_CELLS_TIP, registry="_nw_strip_cells_box"),
    ControlSpec(id="crop_metrics", kind=k.CHECKBOX, label="Metrics", place=k.appearance("Extremes"),
                bind="nanowell.crop_metrics", tooltip=CROP_METRICS_TIP, registry="_nw_extremes_metrics_box"),
    # The same setting as Metrics on the Extremes view, with its own wording: its tooltip says what the pop-out adds.
    ControlSpec(id="popout_metrics", kind=k.CHECKBOX, label="Metrics", place=k.appearance("Pop-out"),
                bind="nanowell.crop_metrics", tooltip=POPOUT_METRICS_TIP, registry="_nw_popout_metrics_box",
                visible=lambda s: not _popout_hex(s)),
    ControlSpec(id="popout_labels", kind=k.CHECKBOX, label="Labels", place=k.appearance("Pop-out"),
                bind="nanowell.popout_labels", tooltip=POPOUT_LABELS_TIP, registry="_nw_popout_labels_box"),
    ControlSpec(id="image_channel", kind=k.CHOICE, label="Image channel", place=k.appearance("Crops"),
                bind="nanowell.image_channel", options=_image_channel_options, disabled=_image_channel_reason,
                tooltip=IMAGE_CHANNEL_TIP, registry="_nw_strip_image_channel_cb",
                label_hidden="its entries name it: Phase or a channel"),
    # The Array view's own copy, greyed also where that view draws no image to choose a channel of.
    ControlSpec(id="array_image_channel", kind=k.CHOICE, label="Image channel", place=k.appearance("Array"),
                bind="nanowell.image_channel", options=_image_channel_options, disabled=_array_image_channel_reason,
                tooltip=IMAGE_CHANNEL_TIP, registry="_nw_array_image_channel_cb",
                label_hidden="its entries name it: Phase or a channel"),
    ControlSpec(id="extremes_n", kind=k.NUMBER, label="Largest & smallest", place=k.appearance("Extremes"),
                bind="nanowell.extremes_n", minimum=1, maximum=EXTREMES_MAX_N, tooltip=EXTREMES_TIP,
                registry="_nw_extremes_spin"),
)
SECTION_SPECS = SECTION_SPECS + CROP_SPECS


class _Capture:
    """A rows host that hands the widget back, for a home whose layout the caller owns. *inspector*: the home is an
    inspector row, so a single on/off setting is built as a switch (``ui.controls.build.render_rows``)."""

    def __init__(self, inspector: bool = False) -> None:
        self.inspector = inspector

    def add_row(self, caption, *widgets):
        self.widgets = widgets
        return widgets[0]


def render_setting(ctx, spec_id: str, name: str, *, inspector: bool = False):
    """Render the spec *spec_id* once, for one home, and register its widget under *name* (that home's registry name).
    Returns the widget, which the caller places in its own layout: a setting's state is one, its widgets many, and the
    page's binder keeps every one on it. *inspector*: the caller puts it in an inspector row (the crops pop-out's
    panel), where an on/off setting is a switch."""
    from ui.controls.build import render_rows

    spec = next(s for s in SECTION_SPECS if s.id == spec_id)
    bound = render_rows(_Capture(inspector), [spec], ctx.widgets.get("_nw_binder"))[spec_id]
    ctx.widgets.register(name, bound.widget)
    return bound.widget


# ── Pictures: the one Display range row ───────────────────────────────────────────────────────────────────────

DISPLAY_SPECS: tuple[ControlSpec, ...] = (
    ControlSpec(id="display_range", kind=k.PAGE_ROW, label=drv.RANGE_TITLE, place=k.appearance("Pictures"),
                summary=lambda s: drv.summary(s.ctx), tooltip=drv.RANGE_TIP,
                on_press=lambda s: drv.open_display_range(s.ctx, s.ctx.widgets.get("_nw_display_range_btn")),
                registry="_nw_display_range_btn"),
)
SECTION_SPECS = SECTION_SPECS + DISPLAY_SPECS


# ── Array: how the picture is drawn, and the commands on the anchor ──────────────────────────────────────────
#
# **Set anchor** is not a spec, on purpose: it is a tool that arms a pointer mode (while it is pressed in, the next click
# on the picture sets the anchor), which the design language keeps apart from settings — a default tool button that
# stays pressed (``ui.buttons.mode_tool``), never a switch or a checkbox — and no control kind is added for it. Clear
# anchor and Re-run wells below are commands, so they are specs beside it.

IMAGES = (("off", "Off"), ("montage", "Run montage"), ("tiles", "Full resolution"))
POSITIONS = (("measured", "Measured"), ("lattice", "Lattice"))
NOTES_VIEWS = ("array",)
NOTES_TIP = ("How to read the array — the positions, the fill and outlines, the tile colors — under the array, in room kept for it so the array never moves. "
              "Off, the footer keeps the counts and anything that went wrong. The same switch as Layers → Notes.")
IMAGE_TIP = ("What the Array view draws under the nanowells (measured positions only).\n"
              "Run montage: the downsampled montage the run kept.\n"
              "Full resolution: the raw tiles where the run placed them, read as you zoom in — drag to pan, the "
              "wheel zooms.")
POSITIONS_TIP = ("Measured: where the run found each nanowell, over the image, tiles and anchor.\n"
                  "Lattice: each nanowell at its address on an ideal lattice, so it keeps its place from one "
                  "timepoint to the next even when the plate was put back rotated.")
OVERLAYS_TIP = ("Show or hide every colored overlay at once — the nanowells, the tiles, the anchor and the cells — to see the "
                 "image beneath. The Layers menu's choices are kept: showing them again restores exactly those.")
CLEAR_ANCHOR_TIP = "Remove this well's anchor at this timepoint."
RERUN_TIP = ("Re-run anchored wells: open Analyze on this dataset, limited to the wells whose anchors no run has used "
              "yet (set, moved or cleared since the well's last run), each run again in full so its timepoints are "
              "located with the anchor.")
ONE_TIP = "One image pixel per screen pixel, about the centre of the view."
NO_ANCHOR_HERE = "No anchor is set for this well at this timepoint."
NO_RERUN = "No well has an anchor that no run has used yet."
NO_IMAGE_PIXEL = "No image is drawn (Image Off, or Lattice positions): there is no image pixel to match."


def _array(s) -> bool:
    return s.st is not None and s.view == "array"


def _image_reason(s) -> str | None:
    return LATTICE_REASON if s.st.layers.lattice() else None


def _clear_anchor_reason(s) -> str | None:
    can_set, can_clear, _rerun = nwc.anchor_controls(s.ctx)
    if can_clear:
        return None
    return (nwc.anchor_unavailable_reason(s.ctx) if not can_set else None) or NO_ANCHOR_HERE


def _rerun_reason(s) -> str | None:
    return None if nwc.anchor_controls(s.ctx)[2] else NO_RERUN


ARRAY_SPECS: tuple[ControlSpec, ...] = (
    ControlSpec(id="array_positions", kind=k.SEGMENTED, label="Positions", place=k.appearance("Array"),
                bind="nanowell.layer_positions", options=tuple(Option(key, label) for key, label in POSITIONS),
                visible=_array, tooltip=POSITIONS_TIP, registry="_nw_positions_seg"),
    ControlSpec(id="array_image", kind=k.CHOICE, label="Image", place=k.appearance("Array"),
                bind="nanowell.layer_image", options=tuple(Option(key, label) for key, label in IMAGES),
                visible=_array, disabled=_image_reason, tooltip=IMAGE_TIP, registry="_nw_image_cb"),
    # Two settings of the figure, each acting at once: switches named for what is true when on, placed in the canvas
    # toolbar by the page.
    ControlSpec(id="array_overlays", kind=k.SWITCH, label="Show overlays", place=k.appearance("Array"),
                bind="nanowell.overlays_shown", visible=_array, tooltip=OVERLAYS_TIP, registry="_nw_overlays_btn"),
    ControlSpec(id="array_notes", kind=k.SWITCH, label="Show notes", place=k.appearance("Array"),
                bind="nanowell.layer_notes", visible=lambda s: s.st is not None and s.view in NOTES_VIEWS,
                tooltip=NOTES_TIP, registry="_nw_notes_btn"),
    ControlSpec(id="array_clear_anchor", kind=k.ACTION, label="Clear anchor", place=k.appearance("Array"),
                button=k.DEFAULT, visible=_array, disabled=_clear_anchor_reason, tooltip=CLEAR_ANCHOR_TIP,
                on_press=lambda s: nwc.clear_anchor(s.ctx), registry="_nw_clear_anchor_btn"),
    # Shorter here than on the QC view, where it has room: every button beside it already says "anchor". Hidden, not
    # greyed, during a walk: a plate-wide re-run in the middle of one means nothing.
    ControlSpec(id="array_rerun", kind=k.ACTION, label="Re-run wells…", place=k.appearance("Array"), button=k.DEFAULT,
                visible=lambda s: _array(s) and aq.active_queue(s.ctx) is None, disabled=_rerun_reason,
                tooltip=RERUN_TIP, on_press=lambda s: nwc.rerun_anchored(s.ctx), registry="_nw_rerun_btn"),
    ControlSpec(id="array_one", kind=k.ACTION, label="1:1", place=k.appearance("Array"), button=k.DEFAULT,
                visible=_array, disabled=lambda s: None if nwc.array_um_per_px(s.ctx) is not None else NO_IMAGE_PIXEL,
                tooltip=ONE_TIP, on_press=lambda s: nwc.array_one_to_one(s.ctx), registry="_nw_one_btn"),
)
SECTION_SPECS = SECTION_SPECS + ARRAY_SPECS


# ── The Resolve walk's own band group (Skip, Stop, One per well; Back is an icon and the position a label) ─────
QUEUE_SPECS: tuple[ControlSpec, ...] = (
    ControlSpec(id="queue_skip", kind=k.ACTION, label="Skip", place=k.appearance("Queue"), button=k.DEFAULT,
                tooltip="Leave this timepoint without an anchor and show the next one (\u2192).",
                on_press=lambda s: aq.step(s.ctx, +1), registry="_nw_queue_skip_btn"),
    ControlSpec(id="queue_stop", kind=k.ACTION, label="Stop", place=k.appearance("Queue"), button=k.DEFAULT,
                tooltip="End the queue here and restore the selection it started with (Esc).",
                on_press=lambda s: aq.stop(s.ctx), registry="_nw_queue_stop_btn"),
    # The same setting as the QC view's switch, in the walk's group: one state, its widgets two.
    ControlSpec(id="queue_per_well", kind=k.SWITCH, label="One per well", place=k.appearance("Queue"),
                bind="nanowell.anchor_queue_per_well", tooltip=PER_WELL_TIP, registry="_nw_queue_per_well_btn"),
)
SECTION_SPECS = SECTION_SPECS + QUEUE_SPECS


# ── Subset: the list of presets, saved subsets and Custom subset… (the conditions' editor stays hand-built) ──


def _subset_options(s) -> list[Option]:
    """Every nanowell, the default, the Starting cells presets, the subsets saved in this dataset by name, then Custom subset…."""
    saved = list(s.st.saved_subsets) if s.st is not None else []
    everything, *counts = [Option(key, sbv._PRESET_LABELS[key]) for key, _label, _lo, _hi in scc.PRESETS]
    return ([everything, Option(sbv.DEFAULT_KEY, ss.DEFAULT_LABEL), *counts]
            + [Option(sbv.SAVED_PREFIX + name, name) for name in saved]
            + [Option(scc.CUSTOM, sbv.CUSTOM_LABEL)])


def _subset_tip(s) -> str:
    subset = s.st.subset if s.st is not None else None
    now = "" if subset is None or not subset.is_active() else f"\n\nNow: {subset.label()}"
    return sbv._SUBSET_TIP + now


def _subset_choice(ctx, st) -> str:
    """The list's entry for the subset in force. *Custom subset…* stays chosen while its editor is open on no subset
    yet (choosing it changes nothing but shows the editor)."""
    name = ss.saved_name_of(st.saved_subsets, st.subset)
    preset = sbv.SAVED_PREFIX + name if name else sbv.preset_of(st.subset)
    combo = ctx.widgets.get_or_none("_nw_subset_cb")
    if combo is not None and combo.currentData() == scc.CUSTOM and preset == "any" and not st.subset.is_active():
        return scc.CUSTOM
    return preset


def _choose_subset(ctx, key) -> None:
    if isinstance(key, str) and key.startswith(sbv.SAVED_PREFIX):
        nwc.apply_saved_subset(ctx, key[len(sbv.SAVED_PREFIX):])
    elif key == sbv.DEFAULT_KEY:
        nwc.set_subset(ctx, ss.DEFAULT)
    elif key == scc.CUSTOM:
        ctx.widgets.get("_nw_subset_show_editor")(True)     # shows the subset that is set, changing nothing
    else:
        _key, _label, lo, hi = next(p for p in scc.PRESETS if p[0] == key)
        nwc.set_starting_cells(ctx, lo, hi)


SUBSET_SPECS: tuple[ControlSpec, ...] = (
    ControlSpec(id="subset_choice", kind=k.CHOICE, label="Subset", place=k.data("Subset"),
                bind="nanowell.subset_choice", options=_subset_options, tooltip=_subset_tip,
                registry="_nw_subset_cb",
                label_hidden="the eyebrow of its section, SUBSET, names it: the list is that section's one setting"),
)
SECTION_SPECS = SECTION_SPECS + SUBSET_SPECS


# ── The pop-out window's own controls: what it shows, how it is laid out, and its two commands ─────────────────

GO_TO_TIP = ("Show this nanowell on Identity ▸ Blink: its well's two montages alternating, zoomed onto it, with its "
              "address ringed — to see whether its address names the same nanowell over time.")
SOURCE_TIP = ("What the pop-out shows: the selected nanowell over time, the nanowells inside the Distribution window, "
               "or the nanowells the Statistics view's Rare responders test flagged, for review by eye.")
LAYOUT_TIP = ("How the window's nanowells are laid out: one row of crops over time for each (Rows), or all at once "
               "as an artificial hex array, a patch for each source well, once per timepoint chosen in Timepoints, side by "
               "side (Hex).")
LAYOUT_NAMES = {"rows": "Rows", "hex": "Hex"}
SORT_TIP = ("The order the hex composite's tiles are placed in, filling each well's patch row by row from its top "
             "left: the window's rank, or a metric's value at the first timepoint shown. The title says which.")
ORDER_TIP = "Largest first (descending) or smallest first (ascending)."
CORNER_TIP = ("A metric written in each tile's top-left corner, at the timepoint of the panel it is in (a dash where "
              "the nanowell has no value). Zoom in to read it on a full page.")
COLOUR_TIP = ("What the stripe under each tile of the hex composite says, keyed under the title: the tile's source "
               "well, its well's value of a sample variable (the same colors that variable has on every plot), or "
               "nothing.")


RESET_ZOOM_TIP = ("Back to the whole composite: undoes the wheel's zoom and a drag's pan. Greyed while the view is "
                   "already whole; the Hex layout only.")


def _pop_in_window(s) -> bool:
    return s.st is not None and s.st.popout_source == "window"


def _pop_hex(s) -> bool:
    return _pop_in_window(s) and s.st.popout_layout == "hex"


def _pop_many(s) -> bool:
    """Rows of many nanowells, paged."""
    return s.st is not None and s.st.popout_source in ("window", "responders")


def _source_options(s) -> list[Option]:
    st = s.st
    result = wnc.current(st)[1] if st is not None else None
    return [Option("selected", "This nanowell"),
            Option("window", f"Window ({len(result.rows):,})" if result is not None and result.rows else "Window"),
            Option("responders", f"Flagged ({len(st.rare_flagged):,})" if st is not None and st.rare_flagged
                   else "Flagged (rare responders)")]


def _popout_place(group: str = ""):
    return k.appearance("Pop-out", group)


def _popout_hex(s) -> bool:
    """The pop-out draws the hex composite: the image channel alone, on tiles too small for a line of numbers, so
    Metrics would change nothing there and is not offered."""
    st = s.st
    return st is not None and st.popout_source == "window" and st.popout_layout == "hex"


POPOUT_WINDOW_SPECS: tuple[ControlSpec, ...] = (
    ControlSpec(id="popout_source", kind=k.CHOICE, label="Show", place=_popout_place(), bind="nanowell.popout_source",
                options=_source_options, tooltip=SOURCE_TIP, registry="_nw_popout_source_cb"),
    ControlSpec(id="popout_layout", kind=k.CHOICE, label="Layout", place=_popout_place(),
                bind="nanowell.popout_layout", options=tuple(Option(key, LAYOUT_NAMES[key]) for key in POPOUT_LAYOUTS),
                visible=_pop_in_window, tooltip=LAYOUT_TIP, registry="_nw_popout_layout_cb"),
    ControlSpec(id="popout_colour", kind=k.CHOICE, label="Color", place=_popout_place(),
                bind="nanowell.popout_colour",
                options=lambda s: [Option(key, label) for label, key in wnc.composite_colour_choices(s.ctx)],
                visible=_pop_hex, tooltip=COLOUR_TIP, registry="_nw_popout_colour_cb"),
    ControlSpec(id="popout_sort", kind=k.CHOICE, label="Sort", place=_popout_place(), bind="nanowell.composite_sort",
                options=lambda s: [Option(key, label) for label, key in wnc.composite_sort_choices(getattr(s.st, "data", None))],
                visible=_pop_hex, tooltip=SORT_TIP, registry="_nw_popout_sort_cb"),
    ControlSpec(id="popout_order", kind=k.CHOICE, label="Order", place=_popout_place(),
                bind="nanowell.composite_desc", options=(Option(True, "Descending"), Option(False, "Ascending")),
                visible=_pop_hex, tooltip=ORDER_TIP, registry="_nw_popout_order_cb",
                label_hidden="its entries name it: Descending or Ascending, beside Sort"),
    ControlSpec(id="popout_corner", kind=k.CHOICE, label="Corner", place=_popout_place(),
                bind="nanowell.composite_label",
                options=lambda s: [Option(key, label) for label, key in wnc.composite_label_choices(getattr(s.st, "data", None))],
                visible=_pop_hex, tooltip=CORNER_TIP, registry="_nw_popout_label_cb"),
    # Go to nanowell is one nanowell's button, in two homes: the crops strip and the pop-out (hidden there over many).
    ControlSpec(id="go_to_strip", kind=k.ACTION, label="Go to nanowell", place=k.appearance("Crops"),
                button=k.DEFAULT, tooltip=GO_TO_TIP, on_press=lambda s: nwc.go_to_site_in_blink(s.ctx),
                registry="_nw_strip_go_to_btn"),
    ControlSpec(id="go_to_popout", kind=k.ACTION, label="Go to nanowell", place=_popout_place(),
                button=k.DEFAULT, visible=lambda s: not _pop_many(s), tooltip=GO_TO_TIP,
                on_press=lambda s: nwc.go_to_site_in_blink(s.ctx), registry="_nw_popout_go_to_btn"),
    ControlSpec(id="popout_reset_zoom", kind=k.ACTION, label="Reset zoom", place=_popout_place(), button=k.DEFAULT,
                visible=_pop_hex, disabled=lambda s: None if s.st.composite_view is not None else "The view is already whole.",
                tooltip=RESET_ZOOM_TIP, on_press=lambda s: wnc.reset_composite_zoom(s.ctx),
                registry="_nw_popout_reset_zoom_btn"),
)
SECTION_SPECS = SECTION_SPECS + POPOUT_WINDOW_SPECS


# ── the store's half ─────────────────────────────────────────────────────────

def _set_per_well(ctx, on: bool) -> None:
    aq.set_per_well(ctx, on)
    nwc._call(ctx, "_nw_refresh_controls")             # the button's count follows the choice


def read(store, path: str) -> Any:
    st = store.st
    if path == "nanowell.dist_style":
        return dsc.style_or_default(st.dist_style)
    if path == "nanowell.violin_smooth":
        return dsc.clamp_smooth(st.violin_smooth)
    if path == "nanowell.hist_bins":
        return dsc.clamp_bins(st.hist_bins)
    if path == "nanowell.stats_unit":
        return st.stats_unit
    if path == "nanowell.stats_test":
        return st.stats_test
    if path == "nanowell.rare_direction":
        return st.rare_direction
    if path == "nanowell.rare_strata":
        return strata.resolve(getattr(store.ctx.state.selection, "variables", None), st.rare_strata) or strata.OFF
    if path == "nanowell.control":
        return st.control
    if path == "nanowell.subset_choice":
        return _subset_choice(store.ctx, st)
    if path == "nanowell.popout_source":
        return st.popout_source
    if path == "nanowell.popout_layout":
        return st.popout_layout
    if path == "nanowell.popout_colour":
        return wnc.composite_colour_key(store.ctx, st)
    if path == "nanowell.composite_sort":
        return st.composite_sort
    if path == "nanowell.composite_desc":
        return bool(st.composite_desc)
    if path == "nanowell.composite_label":
        return st.composite_label
    if path == "nanowell.layer_positions":
        return st.layers.positions
    if path == "nanowell.layer_image":
        return st.layers.image
    if path == "nanowell.overlays_shown":
        return not st.overlays_hidden
    if path == "nanowell.layer_notes":
        return bool(st.layers.notes)
    if path == "nanowell.crop_cells":
        return bool(st.crop_cells)
    if path == "nanowell.crop_metrics":
        return bool(st.crop_metrics)
    if path == "nanowell.popout_labels":
        return bool(st.popout_labels)
    if path == "nanowell.image_channel":
        return nwc.page_image_channel(st)
    if path == "nanowell.extremes_n":
        return int(st.extremes_n)
    if path == "nanowell.goto":
        # The reader's typing is never overwritten: while the box has focus it shows what it holds.
        edit = store.ctx.widgets.get_or_none("_nw_goto_edit")
        return edit.text() if edit is not None and edit.hasFocus() else st.identity_focus
    if path == "nanowell.identity_mode":
        return _identity_mode(store)
    if path == "nanowell.identity_colour":
        return st.identity_colour if st.identity_colour in IDENTITY_COLOURS else IDENTITY_COLOURS[0]
    if path == "nanowell.qc_wells":
        return st.qc_wells
    if path == "nanowell.anchor_queue_per_well":
        return bool(st.anchor_queue_per_well)
    if path == "nanowell.rim_focus":
        return bool(nwc.focus_rule(store.ctx).enabled)
    if path == "nanowell.rim_focus_pct":
        return int(round(100 * nwc.focus_rule(store.ctx).fraction))
    raise KeyError(path)


def write(store, path: str, value) -> None:
    ctx = store.ctx
    {
        "nanowell.dist_style": lambda v: nwc.set_dist_style(ctx, v),
        "nanowell.violin_smooth": lambda v: nwc.set_violin_smooth(ctx, v),
        "nanowell.hist_bins": lambda v: nwc.set_hist_bins(ctx, v),
        "nanowell.stats_unit": lambda v: nwc.set_stats_unit(ctx, v or sc.NANOWELLS),
        "nanowell.stats_test": lambda v: nwc.set_stats_test(ctx, v or sc.TEST_KEYS[0]),
        "nanowell.rare_direction": lambda v: nwc.set_rare_direction(ctx, v or "higher"),
        "nanowell.rare_strata": lambda v: nwc.set_rare_strata(ctx, v or strata.OFF),
        "nanowell.control": lambda v: nwc.set_control(ctx, v or ""),
        "nanowell.subset_choice": lambda v: _choose_subset(ctx, v),
        "nanowell.popout_source": lambda v: wnc.set_popout_source(ctx, v),
        "nanowell.popout_layout": lambda v: wnc.set_popout_layout(ctx, v),
        "nanowell.popout_colour": lambda v: wnc.set_composite_colour(ctx, v),
        "nanowell.composite_sort": lambda v: wnc.set_composite_sort(ctx, v),
        "nanowell.composite_desc": lambda v: wnc.set_composite_desc(ctx, bool(v)),
        "nanowell.composite_label": lambda v: wnc.set_composite_label(ctx, v),
        "nanowell.layer_positions": lambda v: nwc.set_layer(ctx, "positions", v),
        "nanowell.layer_image": lambda v: nwc.set_layer(ctx, "image", v or "off"),
        "nanowell.overlays_shown": lambda v: nwc.set_overlays(ctx, bool(v)),
        "nanowell.layer_notes": lambda v: nwc.set_layer(ctx, "notes", bool(v)),
        "nanowell.crop_cells": lambda v: nwc.set_crop_cells(ctx, bool(v)),
        "nanowell.crop_metrics": lambda v: nwc.set_crop_metrics(ctx, bool(v)),
        "nanowell.popout_labels": lambda v: nwc.set_popout_labels(ctx, bool(v)),
        "nanowell.image_channel": lambda v: nwc.set_image_channel(ctx, v or ""),
        "nanowell.extremes_n": lambda v: nwc.set_extremes_n(ctx, v),
        "nanowell.goto": lambda v: gtc.go_to_nanowell(ctx, v),
        "nanowell.identity_mode": lambda v: nwc.set_identity_mode(ctx, v),
        "nanowell.identity_colour": lambda v: nwc.set_identity_colour(ctx, v),
        "nanowell.qc_wells": lambda v: qcc.set_wells(ctx, v),
        "nanowell.anchor_queue_per_well": lambda v: _set_per_well(ctx, bool(v)),
        "nanowell.rim_focus": lambda v: nwc.set_rim_focus(ctx, on=bool(v)),
        "nanowell.rim_focus_pct": lambda v: nwc.set_rim_focus(ctx, fraction=v / 100.0),
    }[path](value)
