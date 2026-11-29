"""The Nanowells page's section controls as specs: the Display page's Plot section (**Show**, **Smoothing**, **Bins**)
the Data page's Statistics section (**Compare**, **Test**, the Rare responders tail, donor and flagged crops, and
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
from review.features.nanowell import _goto_controller as gtc
from review.features.nanowell import goto_view as gv
from review.features.nanowell.identity_focus_compute import FOCUS_MODES
from review.features.nanowell import _qc_controller as qcc
from review.features.nanowell import controller as nwc
from review.features.nanowell.state import IDENTITY_COLOURS, IDENTITY_MODES
from review.features.nanowell import identity_view as iv
from review.features.nanowell import full_montage_compute as fmc
from review.features.nanowell import qc_compute as qc
from review.features.nanowell import qc_view as qv
from review.features.nanowell import resolve_compute as rc_walk
from review.features.nanowell.anchor_queue_view import PER_WELL_TIP, QUEUE_TIP
from review.features.nanowell import exclude_view as ev
from review.features.nanowell import rim_focus_view as rv
from review.features.nanowell import distribution_style_compute as dsc
from review.features.nanowell import rare_donor_compute as donors
from review.features.nanowell import statistics_compute as sc
from review.features.nanowell import statistics_view as sv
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
DIRECTIONS, DIRECTION_TIP, DONOR_TIP, DONOR_NONE = sv.DIRECTIONS, sv._DIRECTION_TIP, sv._DONOR_TIP, sv.DONOR_NONE


def _statistics_view(s) -> bool:
    return s.st is not None and s.view == "statistics"


def _rare(s) -> bool:
    return sc.test_spec(s.st.stats_test)["kind"] == "rare"


def _on_statistics(s) -> bool:
    return _statistics_view(s) and not _rare(s)


def _on_rare(s) -> bool:
    return _statistics_view(s) and _rare(s)


def _donor_variables(s):
    return donors.donor_variables(getattr(s.ctx.state.selection, "variables", None))


def _donor_options(s) -> list[Option]:
    return [Option(donors.OFF, DONOR_NONE)] + [Option(v.id, v.name) for v in _donor_variables(s)]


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
    # One row, "Compare": what one value of a sample is, the test, and — for Rare responders — the tail, the donor and the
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
    ControlSpec(id="rare_donor", kind=k.CHOICE, label="Donor", place=k.data("Statistics"), bind="nanowell.rare_donor",
                options=_donor_options, visible=lambda s: _on_rare(s) and bool(_donor_variables(s)),
                tooltip=DONOR_TIP, compact=True, registry="_nw_rare_donor_cb"),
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
                label_hidden="a bare number beside the Rim focus box, which names it"),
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
    if path == "nanowell.rare_donor":
        return donors.resolve(getattr(store.ctx.state.selection, "variables", None), st.rare_donor) or donors.OFF
    if path == "nanowell.control":
        return st.control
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
        "nanowell.rare_donor": lambda v: nwc.set_rare_donor(ctx, v or donors.OFF),
        "nanowell.control": lambda v: nwc.set_control(ctx, v or ""),
        "nanowell.goto": lambda v: gtc.go_to_nanowell(ctx, v),
        "nanowell.identity_mode": lambda v: nwc.set_identity_mode(ctx, v),
        "nanowell.identity_colour": lambda v: nwc.set_identity_colour(ctx, v),
        "nanowell.qc_wells": lambda v: qcc.set_wells(ctx, v),
        "nanowell.anchor_queue_per_well": lambda v: _set_per_well(ctx, bool(v)),
        "nanowell.rim_focus": lambda v: nwc.set_rim_focus(ctx, on=bool(v)),
        "nanowell.rim_focus_pct": lambda v: nwc.set_rim_focus(ctx, fraction=v / 100.0),
    }[path](value)
