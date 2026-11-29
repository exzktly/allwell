"""The plain controls of the Fold change panel as specs (``ui.controls``), shared by every page that carries it.

Four of the panel's controls are plain choices over fields of ``ctx.state.plot`` and are specs here: the **operator** of
each axis (*Ratio (÷)* or *Subtract (−)*, for the control and for the baseline), the **Order** the two axes apply in,
and the **render** choice for a sample that is itself another sample's control (shown only while per-sample controls
are on). Each page's binder holds them: the Bar and Response pages' stores resolve the ``fc.<scope>.<field>`` paths
through :func:`read` and :func:`write`, and the Line page, which has no spec module of its own yet, binds them on a
small binder of their own (``fold_change_controls_view.install_fold_change_controls``). A write goes through
``set_fold_change_state``, which redraws and refreshes every other page's binder, so the pages stay in lockstep without
a hand-written copy of the state in each widget.

The other three controls of the panel stay hand-built, each for a reason a spec cannot yet state:

* **Control combo.** It lists *No control*, the per-sample entry, a **separator row**, then the members; a choice's
  entries cannot be a separator. It also re-lists its entries **each time its popup opens** (they follow the
  selections and the dataset's wells, which are not plot state and fire no event), and choosing the per-sample entry
  has a **side effect** (it opens the pairing editor) that re-choosing the entry already showing does not repeat.
* **The summary and its Edit… link.** A hidden rich-text label with a link, which no spec kind is; it is the way back
  into the editor for exactly the case the Control combo's re-choosing cannot reach.
* **Baseline combo.** It re-lists the dataset's timepoints on every popup too (the cache it reads is usually filled
  after the panel is built), and reads back by its words (*No baseline*, *earliest*, a timepoint's text).
"""

from __future__ import annotations

from typing import Any

from ui.controls import spec as k
from ui.controls.spec import ControlSpec, Option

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
    return str(getattr(plot, "fc_control_mode", "single")) == "per_member" and bool(
        getattr(plot, "fc_vs_control_on", False))


def specs_for(scope: str) -> dict[str, ControlSpec]:
    """The four specs of *scope*'s panel, by field, registered under the names the sync helpers have always used
    (``_fc_op_ctrl_combo_<scope>`` and so on)."""
    place = k.card("Fold change")
    return {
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
    field_name, default, allowed = _FIELDS[path.rsplit(".", 1)[1]]
    value = str(getattr(ctx.state.plot, field_name, default) or default)
    return value if allowed is None or value in allowed else default


def write(ctx, path: str, value) -> None:
    """Set ``fc.<scope>.<field>`` through the one entry point for fold-change changes, which redraws and refreshes
    every other page's controls."""
    from review.core.fold_change_controls_view import set_fold_change_state

    _fc, scope, name = path.split(".")
    keyword = {"op_ctrl": "op_ctrl", "op_t0": "op_t0", "order": "order", "render": "control_render"}[name]
    set_fold_change_state(ctx, initiating_scope=scope, **{keyword: str(value)})


class FoldChangeStore:
    """A store of just these controls, for a page with no spec module of its own (the Line Graphs page)."""

    def __init__(self, ctx) -> None:
        self.ctx = ctx

    def read(self, path: str) -> Any:
        return read(self.ctx, path)

    def write(self, path: str, value) -> None:
        write(self.ctx, path, value)
