"""The Scatter Plot page's controls as specs (``ui.controls``): the per-cell scatter's *Cells* (all of them, or only
those inside the gate boxes) on the band, and its Layout and Color by time on its Appearance page.

The page has two modes — one point per cell, one point per well — which share the page and the band, each with its
own slot. A control's mode is a predicate of the store (:meth:`ScatterStore.in_mode`), so a mode change is a state
change like any other and the binder re-reads which controls the page offers (``tab_view._set_mode``).

The eight axis pickers (each page's X and Y channel and property) are specs too, over ``_axes``'s lists and
``ScatterState``'s ``ch_x`` … ``agg_metric_y``, hidden while Observations: Nanowells swaps in the nanowell metric
pair. Still built by hand: that nanowell pair and its Subset and Baseline (``_observations``), the timepoint
pickers, and *Highlight saved cells*.
"""

from __future__ import annotations

from review.core.multi_pickers import set_ticks, ticked, timepoint_options
from typing import Any

from review.core import channel_state_controller as csc
from review.core.observation_band import effective_observations
from review.domain.observation import NANOWELLS
from review.features.scatter import _axes
from review.features.scatter.controller import (
    on_scatter_agg_axis_change, on_scatter_axis_change, redraw_scatter_agg_orchestrate, redraw_scatter_orchestrate,
    update_scatter_tp_selection_display, update_tp_selection_display,
)
from ui.controls.binding import Binder
from ui.controls import spec as k
from ui.controls.spec import ControlSpec, Option

CELLS = "cells"
AGGREGATE = "aggregate"
#: The per-cell scatter's Layout: every group on one axis (interactive), or one group per axis stacked below the
#: other (a view-only comparison) — the Distribution page's Overlay / Faceted choice.
LAYOUTS = ("Overlay", "Separate axes")

GATED_TIP = ("All: the full cloud, with the gate boxes drawn over it, so you can see and resize what you selected.\n"
             "In gates: plot only the cells inside the gate boxes shown on this plot; the plot's title says "
             "\"gate-filtered\".\n"
             "This filters the view only — it does not change which cells any other tab counts. That is the Cell "
             "Gating tab's job.")
COLOR_BY_TIME_TIP = "Color each point by its timepoint. With multiple wells selected, wells are shown as stacked panels."


#: ``path -> (kind, axis, aggregate page)`` of the eight axis pickers.
AXIS_PATHS = {f"scatter.{'agg_' if agg else ''}{kind}_{axis}": (kind, axis, agg)
              for agg in (False, True) for kind in ("ch", "metric") for axis in ("x", "y")}


def _channel_options(agg: bool):
    return lambda s: list(_axes.channel_options(s.ctx, agg))


def _metric_options(axis: str, agg: bool):
    return lambda s: list(_axes.metric_options(s.ctx, axis, agg))


def _metric_disabled(axis: str, agg: bool):
    return lambda s: csc.metric_disabled_reason(s.ctx, channel_entry=_axes.axis_channel(s.ctx, axis, agg))


#: The eight pickers' registry names, written out: a name built by an f-string is invisible to the guard that checks
#: every ``_attr`` a test names exists somewhere in the app.
_REGISTRY = {
    (False, "ch", "x"): "_scatter_ch_x_cb", (False, "ch", "y"): "_scatter_ch_y_cb",
    (False, "metric", "x"): "_scatter_metric_x_cb", (False, "metric", "y"): "_scatter_metric_y_cb",
    (True, "ch", "x"): "_scatter_agg_ch_x_cb", (True, "ch", "y"): "_scatter_agg_ch_y_cb",
    (True, "metric", "x"): "_scatter_agg_metric_x_cb", (True, "metric", "y"): "_scatter_agg_metric_y_cb",
}


def _axis_specs() -> tuple[ControlSpec, ...]:
    """The four pickers of each page, on its Axes page: each axis's Channel and Property. Hidden under Observations:
    Nanowells, which swaps in the nanowell metric pair (``_observations``). The Property greys, with its reason, for a
    channel that has no property choice."""
    out = []
    for agg in (False, True):
        for axis in ("x", "y"):
            prefix = "agg_" if agg else ""
            out.append(ControlSpec(
                id=f"{prefix}ch_{axis}", kind=k.CHOICE, label=f"{axis.upper()} channel", place=k.data("Axes"),
                bind=f"scatter.{prefix}ch_{axis}", options=_channel_options(agg),
                visible=lambda s: not s.nanowells(), registry=_REGISTRY[(agg, "ch", axis)]))
            out.append(ControlSpec(
                id=f"{prefix}metric_{axis}", kind=k.CHOICE, label=f"{axis.upper()} property", place=k.data("Axes"),
                bind=f"scatter.{prefix}metric_{axis}", options=_metric_options(axis, agg),
                disabled=_metric_disabled(axis, agg), visible=lambda s: not s.nanowells(),
                registry=_REGISTRY[(agg, "metric", axis)]))
    return tuple(out)


def binder_for(ctx) -> Binder:
    """The page's one binder (``_scatter_binder``), made on first ask: the Cells and the Wells page each build into it."""
    binder = ctx.widgets.get_or_none("_scatter_binder")
    if binder is None:
        binder = ctx.widgets.register("_scatter_binder", Binder(ScatterStore(ctx)))
    return binder


class ScatterStore:
    """The Scatter page's state as paths."""

    def __init__(self, ctx) -> None:
        self.ctx = ctx

    @property
    def st(self):
        return self.ctx.state.scatter

    def nanowells(self) -> bool:
        """Whether the Scatter leaf is drawing nanowell observations: the cell axis pickers give way to the nanowell
        metric pair (``_observations``)."""
        return effective_observations(self.ctx, "Scatter Plot") == NANOWELLS

    def in_mode(self, mode: str) -> bool:
        return (self.st.mode or CELLS) == mode

    def read(self, path: str) -> Any | None:
        if path in AXIS_PATHS:
            kind, axis, agg = AXIS_PATHS[path]
            if kind == "ch":
                return _axes.axis_channel(self.ctx, axis, agg)
            return _axes.axis_metric_label(self.ctx, axis, agg)
        if path in TP_PATHS:
            return ticked(self.tp_selections(path))
        if path == "scatter.layout":
            return self.st.layout
        if path == "scatter.color_by_tp":
            return bool(self.st.color_by_tp)
        if path == "scatter.apply_gates_to_points":
            return bool(self.st.apply_gates_to_points)
        raise KeyError(path)

    def tp_selections(self, path: str) -> dict:
        """The ``{timepoint: bool}`` dict a timepoint path is over — the runtime's, which a well click replaces."""
        scatter = self.ctx.runtime.scatter
        return (scatter.agg_tp_selections if path == "scatter.agg_tp" else scatter.tp_selections) or {}

    def write(self, path: str, value) -> None:
        if path in TP_PATHS:
            agg = path == "scatter.agg_tp"
            set_ticks(self.tp_selections(path), value or [])
            (update_tp_selection_display if agg else update_scatter_tp_selection_display)(self.ctx)
            (redraw_scatter_agg_orchestrate if agg else redraw_scatter_orchestrate)(self.ctx)
            return
        setattr(self.st, path.split(".", 1)[1], value)
        if path in AXIS_PATHS:
            kind, axis, agg = AXIS_PATHS[path]
            if kind == "ch":
                (on_scatter_agg_axis_change if agg else on_scatter_axis_change)(self.ctx, axis)
            else:
                (redraw_scatter_agg_orchestrate if agg else redraw_scatter_orchestrate)(self.ctx)
            return
        redraw_scatter_orchestrate(self.ctx)


#: The two timepoint pickers' paths: the per-cell tab's and the aggregate tab's.
TP_PATHS = ("scatter.tp", "scatter.agg_tp")

SPECS: tuple[ControlSpec, ...] = (
    # Buttons the tabs build and adopt (``review.core.multi_pickers``): the binder lists their timepoints and keeps their
    # ticks on the runtime's selection dicts; their sections are their own, so no band or form renders them inline.
    ControlSpec(id="timepoints", kind=k.MULTI, label="Timepoints", place=k.data("Timepoints"), bind="scatter.tp",
                options=lambda s: timepoint_options(s.tp_selections("scatter.tp")), registry="_scatter_tp_button"),
    ControlSpec(id="agg_timepoints", kind=k.MULTI, label="Timepoints", place=k.data("Aggregate timepoints"),
                bind="scatter.agg_tp", options=lambda s: timepoint_options(s.tp_selections("scatter.agg_tp")),
                registry="_scatter_agg_tp_button"),
    ControlSpec(id="gated", kind=k.SEGMENTED, label="Cells", place=k.band(), bind="scatter.apply_gates_to_points",
                options=(Option(False, "All"), Option(True, "In gates")), visible=lambda s: s.in_mode(CELLS),
                tooltip=GATED_TIP, registry="_scatter_apply_gates_btn"),
    ControlSpec(id="layout", kind=k.CHOICE, label="Layout", place=k.appearance("Display"), bind="scatter.layout",
                options=tuple(Option(v, v) for v in LAYOUTS), visible=lambda s: s.in_mode(CELLS),
                registry="_scatter_layout_cb"),
    # A switch, acting at once, named for what is true when on (ARCHITECTURE.md §8, *Choosing a control*). With more
    # than one well selected the view stacks one panel per well: overlaid time-coloured clouds are unreadable.
    ControlSpec(id="color_by_tp", kind=k.SWITCH, label="Color by time", place=k.appearance("Display"),
                bind="scatter.color_by_tp", visible=lambda s: s.in_mode(CELLS), tooltip=COLOR_BY_TIME_TIP,
                registry="_scatter_color_by_tp_btn"),
)

SPECS = SPECS + _axis_specs()
