"""The ThreshFracOn optimizer, in its own window (Qt).

Twelve controls that answer one occasional question — which cut best separates
two wells — used to sit permanently between the gating controls and the CDFs
they are read against, pushing the plot roughly 700px below the numbers it
explains. It is a tool, not tab state, so it lives in a window the tab opens on
request.

The window is **non-modal**: the point of running the optimizer is to compare
its answer against the distributions on the tab behind it, which a modal dialog
would hide. It is built once, hidden, when the tab builds — so every widget
handle registers at the same moment as before and the refreshers that repopulate
these combos on a data change (``_cell_gating_refresh_optimizer_controls`` and
friends) need no build-state guard.

* :func:`build_optimizer_window` — construct it hidden; returns the window.
* :func:`show_optimizer_window` — raise it, building nothing.
"""

from __future__ import annotations

from PySide6.QtWidgets import (
    QDialog, QLabel, QVBoxLayout, QWidget,
)

from widgets.flow_layout import FlowLayout, flow_group
from review.core.ui_helpers import build_section_header
from pipeline.threshold_optimize import (
    DEFAULT_MAX_CANDIDATES,
    DEFAULT_SPECIFICITY_WEIGHT,
)
from review.features.home.cell_gating.controller import (
    _cell_gating_autofill_opt_range,
    _cell_gating_on_opt_scope_changed,
    cell_gating_optimize_thresh_frac_on,
)
from ui import theme
from ui.controls import spec as k
from ui.controls.binding import Binder
from ui.controls.build import render_foot, render_rows
from ui.controls.spec import ControlSpec, Option, Placement
from ui.dialog_store import DialogState

# Pixel geometry for this module's controls (ARCHITECTURE §8: named once, never
# written inline at a call site).
_FC_BASELINE_MIN_W = 110
_OPT_TP_MIN_W = 110
_OPT_WELL_A_MIN_W = 90
_OPT_WELL_B_MIN_W = 90
_WINDOW_MIN_W = 640


WEIGHT_TIP = (
    "How much a cell counted ON in Well B costs relative to a cell missed "
    "in Well A, in the score being maximised (TPR − w × FPR).\n\n"
    "1 is the textbook ROC cut point and treats the two errors alike. "
    "Raise it when Well B is a negative control whose background-on "
    "contaminates every other well's fraction-on readout \u2014 it buys a "
    "cleaner floor and costs a few points of Well A: on one overlapping "
    "pair, 1 left 0.70% of Well B above the cut, 3 left 0.50% and 10 left "
    "0.30%, with Well A at 68.9%, 68.6% and 66.5% in turn."
)
STEPS_TIP = (
    "A CEILING on how many thresholds are scanned — not the number "
    "scanned, and not a step size.\n\n"
    "Fraction-on is a step function of the threshold, so the scan already "
    "evaluates every cut the data can tell apart: one candidate between "
    "each pair of neighbouring cell values, which is usually far fewer "
    "than this cap. Two wells of 100,000 cells would offer ~200,000 "
    "candidates and the cap subsamples those evenly. The whole scan takes "
    "well under a second either way."
)
OPTIMIZE_TIP = (
    "Scan every distinguishable threshold between Min and Max for the "
    "selected channel and apply the one whose separation between the two "
    "wells survives its own 95% confidence interval — so a cut that "
    "looks perfect only because almost no cell is left above it does not "
    "win.\n\n"
    "Well A is the positive arm: the score is TPR(A) − w × "
    "FPR(B), so the two wells are not interchangeable, and a pair passed "
    "the wrong way round is refused rather than optimised backwards."
)
NO_SCOPE = "Choose a channel and two wells first."
_OPERATORS = (Option("ratio", "Ratio"), Option("subtract", "Subtract"))
_CARD = k.card("Optimizer")


def _can_optimize(s) -> str | None:
    """The scan needs a channel and two wells; the controller lists them on the window's state."""
    ready = s.context.get("channel_options") and len(s.context.get("well_options") or ()) >= 2
    return None if ready else NO_SCOPE


TIMEPOINT_TIP = (
    "Restrict the fraction-on comparison to one timepoint, or pool all "
    "timepoints. Pooling across timepoints where the wells are both 'off' "
    "early dilutes the difference, so picking the relevant timepoint gives a "
    "sharper threshold."
)
CONTROL_TIP = (
    "Divide (or subtract) each well's fraction-on by a control well / "
    "replicate set's fraction-on at the same scanned threshold. \"—\" "
    "optimises over the raw fraction-on (the original behaviour).\n\n"
    "Note: with the Ratio operator a shared control cancels in the "
    "relative gap, so it only narrows the scan to where the control still "
    "has signal — use Subtract, or a Baseline, to actually reshape the "
    "A-vs-B separation."
)
BASELINE_TIP = (
    "Divide (or subtract) each well's fraction-on by its own fraction-on at "
    "a baseline timepoint. \"t0\" uses each well's earliest timepoint."
)


def _listed(key: str):
    """The options the controller last wrote under *key* of the window's state (``cell_gating.controller``)."""
    return lambda s: s.context.get(key, [])


#: The optimizer's fields. What the controller lists and fits — the channel, the two wells, the timepoint, Min, Max, the
#: fold-change Control and Baseline — are bound to the window's state, which the controller writes (the option lists
#: under ``context``, the chosen values under ``opt.*``) and reads; the widgets are the binder's. The rest — what is
#: typed and the three operators — nothing repopulates.
FIELD_SPECS: tuple[ControlSpec, ...] = (
    ControlSpec(id="opt_channel", kind=k.CHOICE, label="Channel", place=_CARD, bind="opt.channel",
                options=_listed("channel_options"), registry="_cell_gating_opt_channel_combo"),
    ControlSpec(id="opt_well_a", kind=k.CHOICE, label="Well A", place=_CARD, bind="opt.well_a",
                options=_listed("well_options"), registry="_cell_gating_opt_well_a_combo"),
    ControlSpec(id="opt_well_b", kind=k.CHOICE, label="Well B", place=_CARD, bind="opt.well_b",
                options=_listed("well_options"), registry="_cell_gating_opt_well_b_combo"),
    ControlSpec(id="opt_timepoint", kind=k.CHOICE, label="Timepoint", place=_CARD, bind="opt.timepoint",
                options=_listed("timepoint_options"), tooltip=TIMEPOINT_TIP,
                registry="_cell_gating_opt_timepoint_combo"),
    ControlSpec(id="opt_min", kind=k.TEXT, label="Min", place=_CARD, bind="opt.min", commit="change",
                registry="_cell_gating_opt_min_edit"),
    ControlSpec(id="opt_max", kind=k.TEXT, label="Max", place=_CARD, bind="opt.max", commit="change",
                registry="_cell_gating_opt_max_edit"),
    ControlSpec(id="opt_control", kind=k.CHOICE, label="Control", place=_CARD, bind="opt.fc_control",
                options=_listed("control_options"), tooltip=CONTROL_TIP,
                registry="_cell_gating_opt_fc_control_combo"),
    ControlSpec(id="opt_baseline", kind=k.CHOICE, label="Baseline", place=_CARD, bind="opt.fc_baseline",
                options=_listed("baseline_options"), tooltip=BASELINE_TIP,
                registry="_cell_gating_opt_fc_baseline_combo"),
    ControlSpec(id="opt_weight", kind=k.TEXT, label="Spec. weight", place=_CARD, bind="opt.weight", commit="change",
                tooltip=WEIGHT_TIP, max_width=theme.Metrics.short_field_w, registry="_cell_gating_opt_weight_edit"),
    ControlSpec(id="opt_steps", kind=k.TEXT, label="Max points", place=_CARD, bind="opt.steps", commit="change",
                tooltip=STEPS_TIP, max_width=theme.Metrics.short_field_w, registry="_cell_gating_opt_steps_edit"),
    ControlSpec(id="opt_ctrl_op", kind=k.CHOICE, label="Control operator", place=_CARD, bind="opt.op_ctrl",
                options=_OPERATORS, registry="_cell_gating_opt_fc_ctrl_op_combo",
                label_hidden="its entries name it: Ratio or Subtract, beside the control"),
    ControlSpec(id="opt_t0_op", kind=k.CHOICE, label="Baseline operator", place=_CARD, bind="opt.op_t0",
                options=_OPERATORS, registry="_cell_gating_opt_fc_t0_op_combo",
                label_hidden="its entries name it: Ratio or Subtract, beside the baseline"),
    ControlSpec(id="opt_order", kind=k.CHOICE, label="Order", place=_CARD, bind="opt.order",
                options=(Option("ctrl_first", "Control first"), Option("t0_first", "Baseline first")),
                registry="_cell_gating_opt_fc_order_combo"),
)


def _foot_specs(ctx) -> tuple[ControlSpec, ...]:
    return (ControlSpec(id="optimize", kind=k.ACTION, label="Optimize ThreshFracOn",
                        place=Placement(k.DIALOG_FOOT), button=k.PRIMARY, disabled=_can_optimize,
                        tooltip=OPTIMIZE_TIP, on_press=lambda s: cell_gating_optimize_thresh_frac_on(ctx),
                        registry="_cell_gating_opt_btn"),)


class _Capture:
    """A rows host that hands the widgets back, for a row this window lays out itself."""

    def add_row(self, caption, *widgets):
        self.widgets = widgets
        return widgets[0]


def _field(binder, reg, spec_id: str, *, minimum: int = 0, fixed: int = 0):
    spec = next(s for s in FIELD_SPECS if s.id == spec_id)
    widget = render_rows(_Capture(), [spec], binder, registry=reg)[spec_id].widget
    if spec.max_width:
        widget.setMaximumWidth(spec.max_width)
    if minimum:
        widget.setMinimumWidth(minimum)
    if fixed:
        widget.setFixedWidth(fixed)
    return widget


def build_optimizer_window(ctx, parent: QWidget) -> QDialog:
    """Build the optimizer window, hidden, and register its widget handles."""
    reg = ctx.widgets

    win = QDialog(parent)
    win.setWindowTitle("Optimize ON cutoff (ThreshFracOn)")
    win.setModal(False)
    win.setMinimumWidth(_WINDOW_MIN_W)
    # Changing the channel or either well re-derives the available timepoints and auto-fills Min/Max from the data
    # range (so the scan actually spans the values — the hardcoded 0–100 default sits below typical MFI data, which is
    # why a fresh Optimize used to return the range minimum). Changing only the timepoint just re-derives the range.
    # Only a person's choice reaches this: the controller sets its own changes on ``state.values``.
    def written(path: str, _value) -> None:
        if path in ("opt.channel", "opt.well_a", "opt.well_b"):
            _cell_gating_on_opt_scope_changed(ctx)
        elif path == "opt.timepoint":
            _cell_gating_autofill_opt_range(ctx)

    state = DialogState({"opt.weight": f"{DEFAULT_SPECIFICITY_WEIGHT:g}", "opt.steps": f"{DEFAULT_MAX_CANDIDATES}",
                         "opt.op_ctrl": "ratio", "opt.op_t0": "ratio", "opt.order": "ctrl_first",
                         "opt.channel": None, "opt.well_a": "", "opt.well_b": "", "opt.timepoint": None,
                         "opt.min": "0.0", "opt.max": "100.0", "opt.fc_control": "—", "opt.fc_baseline": None},
                        on_write=written, ctx=ctx).attach(win)
    binder = Binder(state)
    reg.register("_cell_gating_opt_binder", binder)
    reg.register("_cell_gating_opt_state", state)
    opt_layout = QVBoxLayout(win)

    opt_layout.addWidget(build_section_header(
        win, "Optimize ThreshFracOn between two wells",
        hint="Scans thresholds across a range and applies the one whose "
             "separation between the two wells is best supported by the "
             "cells behind it.",
    ))

    opt_row = QWidget(win)
    # FlowLayout + flow_group: each label stays glued to its control, and the row
    # wraps onto extra lines at narrow width instead of clipping controls off-edge.
    opt_row_layout = FlowLayout(opt_row)
    opt_row_layout.setContentsMargins(0, 0, 0, 0)
    opt_channel = _field(binder, reg, "opt_channel", minimum=theme.Metrics.combo_min_w)
    opt_row_layout.addWidget(flow_group(opt_row, "Channel", opt_channel))
    opt_well_a = _field(binder, reg, "opt_well_a", minimum=_OPT_WELL_A_MIN_W)
    opt_row_layout.addWidget(flow_group(opt_row, "Well A:", opt_well_a))
    opt_well_b = _field(binder, reg, "opt_well_b", minimum=_OPT_WELL_B_MIN_W)
    opt_row_layout.addWidget(flow_group(opt_row, "Well B:", opt_well_b))
    opt_tp = _field(binder, reg, "opt_timepoint", minimum=_OPT_TP_MIN_W)
    opt_row_layout.addWidget(flow_group(opt_row, "Timepoint:", opt_tp))
    opt_min = _field(binder, reg, "opt_min", fixed=theme.Metrics.num_field_w_lg)
    opt_row_layout.addWidget(flow_group(opt_row, "Min:", opt_min))
    opt_max = _field(binder, reg, "opt_max", fixed=theme.Metrics.num_field_w_lg)
    opt_row_layout.addWidget(flow_group(opt_row, "Max:", opt_max))
    opt_weight = _field(binder, reg, "opt_weight")
    opt_row_layout.addWidget(flow_group(opt_row, "Spec. weight:", opt_weight))
    opt_steps = _field(binder, reg, "opt_steps")
    opt_row_layout.addWidget(flow_group(opt_row, "Max points:", opt_steps))
    opt_row_layout.addStretch(1)
    opt_layout.addWidget(opt_row)

    # Optional fold-change row: optimise over a fold-change-adjusted fraction-on
    # (the same vs-control / vs-t0 normalisation the plot tabs use), so the
    # threshold that best separates A and B is chosen on the *normalised* metric.
    # These controls are INDEPENDENT of the plotting tabs' fold-change state —
    # they live only here and are read at optimise time, so configuring them
    # never disturbs the Bar / Line plots.
    fc_row = QWidget(win)
    fc_row_layout = FlowLayout(fc_row)
    fc_row_layout.setContentsMargins(0, 0, 0, 0)
    fc_control = _field(binder, reg, "opt_control", minimum=theme.Metrics.combo_min_w_sm)
    fc_ctrl_op = _field(binder, reg, "opt_ctrl_op")
    fc_row_layout.addWidget(flow_group(fc_row, "Fold change —  Control:", fc_control, fc_ctrl_op))
    fc_baseline = _field(binder, reg, "opt_baseline", minimum=_FC_BASELINE_MIN_W)
    fc_t0_op = _field(binder, reg, "opt_t0_op")
    fc_row_layout.addWidget(flow_group(fc_row, "Baseline:", fc_baseline, fc_t0_op))
    fc_order = _field(binder, reg, "opt_order")
    fc_row_layout.addWidget(flow_group(fc_row, "Order:", fc_order))
    fc_row_layout.addStretch(1)
    opt_layout.addWidget(fc_row)

    opt_result_label = reg.register("_cell_gating_opt_result_label", QLabel(
        "Choose two wells and a threshold range, then optimize.", win))
    opt_result_label.setProperty("textRole", "help")
    opt_result_label.setWordWrap(True)
    opt_layout.addWidget(opt_result_label)
    opt_layout.addStretch(1)
    # The one command is the window's primary: the default, so Enter runs it.
    foot, _built = render_foot(win, _foot_specs(ctx), binder, registry=reg)
    opt_layout.addWidget(foot)
    binder.refresh()

    win.hide()
    return win


def show_optimizer_window(ctx) -> None:
    """Raise the already-built optimizer window. No-op before the tab is built."""
    win = ctx.runtime.cell_gating.optimizer_window
    if win is None:
        return
    win.show()
    win.raise_()
    win.activateWindow()
