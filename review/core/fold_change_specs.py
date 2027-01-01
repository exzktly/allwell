"""The controls of the Fold change panel as specs (``ui.controls``), shared by every page that carries it.

Every control of the panel is a spec over ``ctx.state.plot``: the **Control** and **Baseline** choices, the **operator**
of each axis (*Ratio (÷)* or *Subtract (−)*, for the control and for the baseline), the **Order** the two axes apply in,
the **render** choice for a sample that is itself another sample's control (shown only while per-sample controls are
on) and the *Per-sample control ›* row. Each page's binder holds them: the Bar and Response pages' stores resolve the
``fc.<scope>.<field>`` paths through :func:`read` and :func:`write`, and the Line page, which has no spec module of its
own yet, binds them on a small binder of its own (``fold_change_controls_view``). A write goes through
``set_fold_change_state``, which redraws and refreshes every page's binder, so the pages stay in lockstep without a
hand-written copy of the state in each widget.

* **Control.** Its entries are read from the state each time (*No control*, the per-sample entry, a separator, then the
  replicate sets and wells), and again each time its popup opens (``refresh_on_open``: they follow the selections and
  the dataset's wells, which are not plot state and fire no event). Its value is the reference itself, never its text;
  the per-sample marker stands for the mapping. A stored control that matches no entry is offered under a label saying
  so. Choosing the per-sample entry does two things in one write: it turns per-sample mode on and opens the pairing
  editor. Re-choosing the entry already shown fires no change, so the *Per-sample control ›* row (and the summary's
  *Edit…* link, built by the page) presses the same intent.
* **Baseline.** *No baseline*, *earliest* (each member's own first finite point) or a timepoint some well of the dataset
  has rows at, re-listed on open too (the timepoint cache is usually filled after the panel is built).
"""

from __future__ import annotations

from util.timepoint import label as timepoint_label
from typing import Any

from ui.controls import spec as k
from ui.controls.spec import ControlSpec, Option, separator

OP_TIP_CONTROL = ("How the control denominator is applied. 'Ratio' divides each value by the control; 'Subtract' "
                  "subtracts it. Independent of the baseline operator — you can subtract the control and divide "
                  "by t0 (or vice-versa).")
OP_TIP_BASELINE = ("How the baseline-tp denominator is applied. 'Ratio' divides each value by its own baseline; "
                   "'Subtract' subtracts it. Independent of the control operator.")
ORDER_TIP = ("Which fold-change axis applies first. ‘Control first’ (ΔΔCt-style): control is applied, then baseline "
             "normalises the result against its own post-control baseline. ‘Baseline first’: baseline is applied, "
             "then control is divided/subtracted against its own post-baseline control. Commutes when both axes use "
             "the same operator; matters with mixed ops.")
RENDER_TIP = ("What a sample that is itself another sample's control draws as. 'Normalize to itself' gives a flat "
              "1.0 bar (0 for subtract) with a propagated error bar; 'Hide from plot' leaves it out.")

CONTROL_TIP = ("Divide each bar / curve by the picked well or replicate set's "
               "mean at the same timepoint. No control turns this axis off.")
BASELINE_TIP = ("Normalise each bar / curve against its own value at the "
                "reference timepoint. No baseline turns this axis off.")
PAIRS_TIP = "Give each sample its own control, in a table."

#: The Baseline choice's two fixed entries; every other value is a timepoint string (``f"{t:.4g}"``).
BASELINE_OFF = "off"
BASELINE_EARLIEST = "earliest"

_OPS = (Option("ratio", "Ratio (÷)"), Option("subtract", "Subtract (−)"))
_ORDERS = (Option("ctrl_first", "Control first"), Option("t0_first", "Baseline first"))
_RENDERS = (Option("self", "Controls: normalize to self"), Option("hidden", "Controls: hide from plot"))

#: The state field each path names, and how it reads back (an unknown value reads as the field's default).
_FIELDS = {"op_ctrl": ("fc_op_ctrl", "ratio", ("ratio", "subtract")),
           "op_t0": ("fc_op_t0", "ratio", ("ratio", "subtract")),
           "order": ("fc_order", "ctrl_first", ("ctrl_first", "t0_first")),
           "render": ("fc_control_render", "self", None)}


def per_sample_on(ctx) -> bool:
    """Whether per-sample controls are in force: the render choice is offered then, and only then."""
    plot = ctx.state.plot
    return str(plot.fc_control_mode) == "per_member" and bool(
        plot.fc_vs_control_on)


def _ctx(store):
    return store.ctx


def control_options(ctx, scope: str) -> list[Option]:
    """What the Control choice offers: *No control*, the per-sample entry (which reads as the live summary while
    per-sample mode is on), a rule, then every replicate set and well. A stored control that matches nothing on offer
    is **not** dropped back to *No control*: it stays on offer, under a label saying so, because silently resetting
    the choice left the panel claiming no control while the plot went on dividing by one."""
    # heavy: would load PySide6
    from review.core import fold_change_controls_view as view

    entries = view._all_member_entries(ctx)
    saved = view._upgrade_saved_control(ctx)
    per_member = str(ctx.state.plot.fc_control_mode) == "per_member"
    options = [
        Option(None, view._NO_CONTROL_LABEL),
        Option(view.PER_SAMPLE, view.per_sample_combo_text(ctx, scope) if per_member else view._PER_SAMPLE_LABEL),
        separator(),
        *[Option(ref, text) for text, ref in entries],
    ]
    if saved is not None and not per_member and not any(ref == saved for _text, ref in entries):
        options.append(Option(saved, f"{saved.display_name} — not in current selections"))
    return options


def control_value(ctx):
    """The Control choice's value: the per-sample marker in per-sample mode, else the stored reference (``None`` for
    *No control*). Matched on the reference, never on the text, which carries a display-only suffix."""
    # heavy: would load PySide6
    from review.core import fold_change_controls_view as view

    saved = view._upgrade_saved_control(ctx)
    if str(ctx.state.plot.fc_control_mode) == "per_member":
        return view.PER_SAMPLE
    return saved


def baseline_options(ctx) -> list[Option]:
    """*No baseline*, *earliest*, then one entry per measured timepoint formatted as the Bar tab's picker is."""
    # heavy: would load PySide6
    from review.core import fold_change_controls_view as view

    return [Option(BASELINE_OFF, view._NO_BASELINE_LABEL), Option(BASELINE_EARLIEST, view._EARLIEST_LABEL),
            *[Option(tp, timepoint_label(tp)) for tp in view._available_timepoint_strs(ctx)]]


def baseline_value(ctx) -> str:
    """Off, a timepoint on offer, or *earliest* (each member's own first finite point). The stored timepoint is read as
    the number the calculation reads, so ``"24.0"`` in a saved view is the list's ``"24"``."""
    # heavy: would load PySide6
    from review.core import fold_change_controls_view as view
    # heavy: would load numpy, pandas
    from review.domain.fold_change import parse_baseline_tp

    if not bool(ctx.state.plot.fc_vs_t0_on):
        return BASELINE_OFF
    stored = parse_baseline_tp(ctx)
    chosen = "" if stored is None else f"{stored:.4g}"
    return chosen if chosen in view._available_timepoint_strs(ctx) else BASELINE_EARLIEST


def press_pairs(ctx, scope: str) -> None:
    """The *Per-sample control ›* row: turn per-sample mode on and open its page, or, already in it, open the page
    (choosing an entry already chosen changes nothing, so the choice alone could not be the way back in)."""
    # heavy: would load PySide6
    from review.core import fold_change_controls_view as view

    if control_value(ctx) is view.PER_SAMPLE:
        view.open_per_sample_editor(ctx, scope)
    else:
        write(ctx, f"fc.{scope}.control", view.PER_SAMPLE)


def specs_for(scope: str) -> dict[str, ControlSpec]:
    """The specs of *scope*'s panel, by field, registered under the names the sync helpers have always used
    (``_fc_op_ctrl_combo_<scope>`` and so on)."""
    place = k.card("Fold change")
    return {
        "control": ControlSpec(
            id="fc_control", kind=k.CHOICE, label="Control", place=place, bind=f"fc.{scope}.control",
            options=lambda s, sc=scope: control_options(_ctx(s), sc), tooltip=CONTROL_TIP,
            registry=f"_fc_ctrl_combo_{scope}", refresh_on_open=True),
        "baseline": ControlSpec(
            id="fc_baseline", kind=k.CHOICE, label="Baseline", place=place, bind=f"fc.{scope}.baseline",
            options=lambda s: baseline_options(_ctx(s)), tooltip=BASELINE_TIP,
            registry=f"_fc_baseline_combo_{scope}", refresh_on_open=True),
        "pairs": ControlSpec(
            id="fc_pairs", kind=k.ACTION, label="Per-sample control ›", place=place, button=k.DEFAULT,
            tooltip=PAIRS_TIP, on_press=lambda s, sc=scope: press_pairs(_ctx(s), sc)),
        "render": ControlSpec(
            id="fc_render", kind=k.CHOICE, label="Controls", place=place, bind=f"fc.{scope}.render", options=_RENDERS,
            visible=lambda s: per_sample_on(s.ctx), tooltip=RENDER_TIP, registry=f"_fc_render_combo_{scope}",
            label_hidden="a choice under the Control combo, named by its entries"),
        "op_ctrl": ControlSpec(
            id="fc_op_ctrl", kind=k.CHOICE, label="Control operator", place=place, bind=f"fc.{scope}.op_ctrl",
            options=_OPS, tooltip=OP_TIP_CONTROL, registry=f"_fc_op_ctrl_combo_{scope}",
            label_hidden="a choice under the Control combo, named by its entries"),
        "op_t0": ControlSpec(
            id="fc_op_t0", kind=k.CHOICE, label="Baseline operator", place=place, bind=f"fc.{scope}.op_t0",
            options=_OPS, tooltip=OP_TIP_BASELINE, registry=f"_fc_op_t0_combo_{scope}",
            label_hidden="a choice under the Baseline combo, named by its entries"),
        "order": ControlSpec(
            id="fc_order", kind=k.CHOICE, label="Order", place=place, bind=f"fc.{scope}.order", options=_ORDERS,
            tooltip=ORDER_TIP, registry=f"_fc_order_combo_{scope}"),
    }


def read(ctx, path: str) -> Any:
    """The value of ``fc.<scope>.<field>`` on ``ctx.state.plot``."""
    name = path.rsplit(".", 1)[1]
    if name == "control":
        return control_value(ctx)
    if name == "baseline":
        return baseline_value(ctx)
    field_name, default, allowed = _FIELDS[path.rsplit(".", 1)[1]]
    value = str(getattr(ctx.state.plot, field_name, default) or default)
    return value if allowed is None or value in allowed else default


def write(ctx, path: str, value) -> None:
    """Set ``fc.<scope>.<field>`` through the one entry point for fold-change changes, which redraws and refreshes
    every other page's controls."""
    # heavy: would load PySide6
    from review.core.fold_change_controls_view import set_fold_change_state

    _fc, scope, name = path.split(".")
    if name == "control":
        _write_control(ctx, scope, value)
        return
    if name == "baseline":
        _write_baseline(ctx, scope, str(value))
        return
    keyword = {"op_ctrl": "op_ctrl", "op_t0": "op_t0", "order": "order", "render": "control_render"}[name]
    set_fold_change_state(ctx, initiating_scope=scope, **{keyword: str(value)})


def _write_control(ctx, scope: str, ref) -> None:
    """A Control chosen: the per-sample entry turns per-sample mode on and then opens its page; *No control* clears the
    control; any other entry is the reference itself, never its text."""
    # heavy: would load PySide6
    from review.core import fold_change_controls_view as view

    if ref is view.PER_SAMPLE:
        view.set_fold_change_state(ctx, vs_control_on=True, control_mode="per_member", initiating_scope=scope)
        view.open_per_sample_editor(ctx, scope)
    elif ref is None:
        view.set_fold_change_state(ctx, vs_control_on=False, clear_control=True, control_mode="single",
                                   initiating_scope=scope)
    else:
        view.set_fold_change_state(ctx, vs_control_on=True, control=ref, control_mode="single",
                                   initiating_scope=scope)


def _write_baseline(ctx, scope: str, value: str) -> None:
    # heavy: would load PySide6
    from review.core.fold_change_controls_view import set_fold_change_state

    if value == BASELINE_OFF:
        set_fold_change_state(ctx, vs_t0_on=False, baseline_tp="", initiating_scope=scope)
    elif value == BASELINE_EARLIEST:
        set_fold_change_state(ctx, vs_t0_on=True, baseline_tp="", initiating_scope=scope)
    else:
        set_fold_change_state(ctx, vs_t0_on=True, baseline_tp=value, initiating_scope=scope)


class FoldChangeStore:
    """A store of just these controls, for a page with no spec module of its own (the Line Graphs page)."""

    def __init__(self, ctx) -> None:
        self.ctx = ctx

    def read(self, path: str) -> Any:
        return read(self.ctx, path)

    def write(self, path: str, value) -> None:
        write(self.ctx, path, value)
