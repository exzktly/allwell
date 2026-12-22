"""What a drawn figure shows, read from the state its renderer read and the collectors its renderer calls.

Nothing here measures anything a second way. Each kind has one reader, returning a :class:`Shown`: the channel,
timepoints and groups as the renderer held them, for :mod:`review.features.agent.draw` to compare with the request, and
the values as rows. A quantity that was not computed is ``None``, never 0: a well with no cells has no mean, and one
replicate has no spread.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass, field

import numpy as np

from domain.tp_match import tp_close, tp_close_mask
from review.core.channel_state_controller import get_all_fluor_gates, get_fluor_gate, on_cut_not_set, on_cutoff_for_column
from review.core.lazy import lazy, lazy_names
from review.domain.plate_layout import WELL_COLORS
from review.domain.plot_members import plot_replicate_sets
from review.domain.stats_compute import group_replicate_stats

_bar_items = lazy("review.features.barplot.collect", "collect_bar_items_for_app")
_bar_timepoints = lazy("review.features.barplot.renderer", "resolve_bar_timepoints")
_line_series = lazy("review.features.lineplot.controller", "collect_line_series")
_dist_cells, _dist_timepoint, _dist_label = lazy_names(
    "review.features.distribution.controller", "_collect_cells", "shown_timepoint", "_display_label_for")
_scatter_cells = lazy("review.features.scatter.controller", "cells_to_draw")
_heat_timepoint = lazy("review.features.heatmap.controller", "shown_timepoint")
_response_data, _response_timepoints, _response_channel, _response_x, _response_empty = lazy_names(
    "review.features.response.controller", "response_data", "timepoints_for", "response_channel_key",
    "selected_variable_id", "_empty_reason")

#: The app's metric this service draws; the request has no other.
METRIC = "mean_intensity"


@dataclass
class Shown:
    """One figure as its renderer had it."""

    channel: str
    timepoints: list[float]
    #: ``(name, wells)`` of each member drawn, in order; ``None`` for a plot that has no groups.
    groups: list[tuple[str, list[str]]] | None
    #: ``well`` or ``field``; ``None`` where cells are pooled and no spread is stated.
    replicate_unit: str | None
    values: list[dict]
    #: What a value and its spread are, in words.
    value_is: str
    channel_y: str | None = None
    variable: str | None = None
    #: The app's own sentence for a figure with nothing on it, where the kind has one of its own.
    empty: str = ""
    extra: dict = field(default_factory=dict)


def number(value) -> float | None:
    """*value* as a float, or ``None`` when it was not computed."""
    try:
        out = float(value)
    except (TypeError, ValueError):
        return None
    return out if math.isfinite(out) else None


def _channel_of(col: str) -> str:
    return col[: -len(METRIC) - 1] if str(col).endswith(f"_{METRIC}") else str(col)


def _members(ctx) -> list[tuple[str, list[str]]]:
    return [(rs.name, list(rs.wells)) for rs in plot_replicate_sets(ctx)]


def _unit(ctx) -> str:
    return "field" if ctx.state.plot.use_fov_replicates else "well"


def _mean_is(ctx) -> str:
    col = ctx.state.channel.active_val_col
    cells = "every included cell" if on_cut_not_set(ctx, col) else "the ON cells"
    return (f"the mean, over the group's {_unit(ctx)}s, of each {_unit(ctx)}'s mean of {cells}; "
            f"spread is the SEM of those {_unit(ctx)} means")


class _Replicates:
    """``n`` for each group and timepoint, from the producer the bars and lines reduce."""

    def __init__(self, ctx) -> None:
        self.ctx = ctx
        self.col = ctx.state.channel.active_val_col
        self.cutoff = on_cutoff_for_column(ctx, self.col, channel=ctx.state.channel.active_channel)
        self.has_cut = not on_cut_not_set(ctx, self.col, channel=ctx.state.channel.active_channel)
        self.gates = get_all_fluor_gates(ctx)

    def at(self, wells, tp: float) -> list:
        return group_replicate_stats(self.ctx, wells, tp, use_fov=bool(self.ctx.state.plot.use_fov_replicates),
                                     val_col=self.col, threshold=self.cutoff, fluor_gates=self.gates)

    def with_a_mean(self, wells, tp: float) -> int:
        """How many replicates the mean and its spread are over."""
        return sum(1 for r in self.at(wells, tp) if math.isfinite(r.mean))

    def row(self, group: str, wells, tp: float, item) -> dict:
        """One value row; *item* is what the renderer drew there, or ``None`` when it drew nothing."""
        reps = self.at(wells, tp)
        n = sum(1 for r in reps if math.isfinite(r.mean))
        n_all = sum(1 for r in reps if math.isfinite(r.frac))
        row = {"group": group, "timepoint_h": tp, "n": n, "n_cells": sum(r.n_total for r in reps),
               "value": None, "spread": None, "fraction_on": None, "fraction_on_spread": None,
               "cells_on": None, "cells_on_spread": None}
        if item is None:
            return row
        if item.has_mean:
            row.update(value=number(item.mean), spread=number(item.spread) if n > 1 else None)
        if item.has_frac and self.has_cut:
            on, on_spread = _cells_on(item, self.ctx.state.plot.use_fov_replicates)
            row.update(fraction_on=number(item.frac), fraction_on_spread=number(item.frac_spread) if n_all > 1 else None,
                       cells_on=number(on), cells_on_spread=number(on_spread) if n_all > 1 else None)
        return row


def _cells_on(item, per_field: bool) -> tuple:
    """The Events panel's value and spread. A line keeps its per-field pair beside the well one."""
    if per_field and hasattr(item, "n_above_pf_mean"):
        return item.n_above_pf_mean, item.n_above_pf_spread
    return item.n_above, item.n_above_spread


def bars(ctx) -> Shown:
    tps = [t for t, _label in _bar_timepoints(ctx)]
    _grouped, items, _band = _bar_items(ctx, tps)
    reps, members, rows = _Replicates(ctx), _members(ctx), []
    for name, wells in members:
        for tp in tps:
            item = next((i for i in items if i.key == name and tp_close(i.tp, tp)), None)
            rows.append(reps.row(name, wells, tp, item))
    return Shown(channel=_channel_of(reps.col), timepoints=tps, groups=members, replicate_unit=_unit(ctx),
                 values=rows, value_is=_mean_is(ctx))


def lines(ctx) -> Shown:
    from review.core.timepoint_sync import plottable_timepoints

    reps = _Replicates(ctx)
    series, _band = _line_series(ctx, threshold=reps.cutoff, use_sem=bool(ctx.state.plot.use_sem), include_cdf=False)
    drawn = {s.key: s for s in series}
    members, tps, rows = _members(ctx), plottable_timepoints(ctx), []
    for name, wells in members:
        points = drawn[name].points if name in drawn else []
        for tp in tps:
            rows.append(reps.row(name, wells, tp, next((p for p in points if tp_close(p.t, tp)), None)))
    return Shown(channel=_channel_of(reps.col), timepoints=tps, groups=members, replicate_unit=_unit(ctx),
                 values=rows, value_is=_mean_is(ctx))


def distribution(ctx) -> Shown:
    tp, col = _dist_timepoint(ctx), ctx.state.channel.active_val_col
    groups, exact, pool = _dist_cells(ctx, col, get_all_fluor_gates(ctx), ctx.state.channel.ratio_index, tp)
    try:
        # The figure leaves a group with no cells out, so rows are matched by the label it draws.
        labels = [label for label, _color, _vals in groups]
        members, rows = _members(ctx), []
        for name, _wells in members:
            label = _dist_label(ctx, name)
            i = labels.index(label) if label in labels else None
            rows.append({"group": name, "timepoint_h": tp,
                         **_spread_of_cells(groups[i][2] if i is not None else (), exact[i] if exact and i is not None else None)})
    finally:
        if pool is not None:
            pool.close()
    return Shown(channel=_channel_of(col), timepoints=[tp], groups=members, replicate_unit=None, values=rows,
                 value_is="the distribution of the group's cells, its wells pooled")


def _spread_of_cells(values, exact) -> dict:
    """What a reader takes from a distribution. *exact* is over every value when *values* is a sample of them."""
    vals = np.asarray(values, dtype=float)
    vals = vals[np.isfinite(vals)]
    if not vals.size:
        return {"n_cells": 0, "median": None, "q1": None, "q3": None, "min": None, "max": None}
    q1, median, q3 = (float(q) for q in np.percentile(vals, [25, 50, 75]))
    row = {"n_cells": int(vals.size), "median": median, "q1": q1, "q3": q3,
           "min": float(vals.min()), "max": float(vals.max())}
    if exact is not None:
        row.update(n_cells=int(exact.n), median=number(exact.median), min=number(exact.lo), max=number(exact.hi),
                   quartiles_from_a_sample_of=int(vals.size))
    return row


def scatter(ctx) -> Shown:
    cache = ctx.runtime.scatter.interaction_cache or {}
    col_x, col_y = str(cache.get("col_x") or ""), str(cache.get("col_y") or "")
    tps = [float(t) for t in cache.get("timepoints_h") or []]
    ch_x, ch_y = _channel_of(col_x), _channel_of(col_y)
    members, rows, sampled = _members(ctx), [], {}
    data = {}
    if col_x and tps:
        data = _scatter_cells(ctx, col_x, col_y, tps, well_colors=WELL_COLORS,
                              fluor_gate_x=get_fluor_gate(ctx, ch_x), fluor_gate_y=get_fluor_gate(ctx, ch_y))
    for name, _wells in members:
        got = data.get(name) or {"x": (), "y": (), "tp": ()}
        if got.get("n_total"):
            sampled[name] = {"n_cells": int(got["n_total"]), "points_drawn": int(got["n_drawn"])}
        x, y, at = (np.asarray(got[k], dtype=float) for k in ("x", "y", "tp"))
        for tp in tps:
            here = tp_close_mask(at, tp) if at.size else np.zeros(0, dtype=bool)
            rows.append({"group": name, "timepoint_h": tp, "points": int(here.sum()),
                         "x_median": number(np.median(x[here])) if here.any() else None,
                         "y_median": number(np.median(y[here])) if here.any() else None})
    return Shown(channel=ch_x, channel_y=ch_y, timepoints=tps, groups=members, replicate_unit=None, values=rows,
                 value_is="one point per cell; each row gives how many and their medians",
                 extra={"sampled": sampled} if sampled else {})


def heat_map(ctx) -> Shown:
    held, tp = ctx.runtime.heatmap, _heat_timepoint(ctx)
    layout, array, spread = held.layout_active, held.array, held.spread
    rows = []
    reps = _Replicates(ctx)
    for (r, c), wells in sorted(layout.cells.items()):
        value = number(array[r][c])
        n = reps.with_a_mean(wells, tp)
        rows.append({"wells": list(wells), "row": r, "column": c, "timepoint_h": tp, "n": n, "value": value,
                     "spread": number(spread[r][c]) if n > 1 else None})
    return Shown(channel=_channel_of(reps.col), timepoints=[tp], groups=None, replicate_unit=_unit(ctx),
                 values=rows, value_is=_mean_is(ctx).replace("the group's", "the square's"),
                 extra={"layout": layout.name})


def response(ctx) -> Shown:
    data = _response_data(ctx)
    vset, x_id = ctx.state.selection.variables, _response_x(ctx)
    variable = vset.by_id(x_id) if x_id else None
    members, tps, reps, rows = _members(ctx), _response_timepoints(ctx), _Replicates(ctx), []
    for curve in data.curves:
        for p in curve.points:
            # ``p.n`` counts wells whatever the replicate unit is, so it is not the n of the spread.
            n = reps.with_a_mean(dict(members)[p.member], curve.timepoint)
            rows.append({"group": p.member, "timepoint_h": curve.timepoint, "x": number(p.x), "x_label": p.label,
                         "n": n, "value": number(p.y), "spread": number(p.err) if n > 1 else None})
    left_out = {m for m, _why in data.omitted} | set(data.non_numeric)
    # A group that has an x and nothing measured at a timepoint has no point on the curve; it gets a row saying so.
    there = {(row["group"], row["timepoint_h"]) for row in rows}
    rows += [{"group": name, "timepoint_h": tp, "x": None, "x_label": "", "n": 0, "value": None, "spread": None}
             for name, _wells in members for tp in tps if name not in left_out and (name, tp) not in there]
    extra = {"unit": data.unit}
    if data.omitted or data.non_numeric:
        extra["not_drawn"] = [{"group": m, "why": why} for m, why in data.omitted] + [
            {"group": m, "why": f"its {data.variable_name} is not a number"} for m in data.non_numeric]
    return Shown(channel=_response_channel(ctx), timepoints=tps, groups=members,
                 replicate_unit={"fov": "field"}.get(data.replicate_unit, data.replicate_unit), values=rows,
                 value_is=_mean_is(ctx), variable=variable.name if variable is not None else None,
                 empty=_response_empty(ctx, data), extra=extra)


READERS: dict[str, Callable[[object], Shown]] = {
    "Bar Plots": bars, "Line Graphs": lines, "Distribution": distribution, "Scatter Plot": scatter,
    "Heat Map": heat_map, "Response Curves": response,
}
