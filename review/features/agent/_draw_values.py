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
from review.core.channel_state_controller import on_cut_not_set
from review.domain.cutoffs import get_all_fluor_gates, get_fluor_gate, on_cutoff_for_column
from review.core.lazy import lazy, lazy_names
from review.data.metric_labels import EVENTS_METRIC_KEY, FRACTION_METRIC_KEY
from review.domain.baseline_reliability import NONE_WEAK, weak_at
from review.domain.fold_change import PANEL_MEAN, bar_baselines_used, baseline_fallbacks, line_baselines_used
from review.domain.heatmap_metrics import METRIC_EVENTS, METRIC_FRACTION
from review.domain.plate_layout import WELL_COLORS
from review.domain.plot_members import member_wells, plot_replicate_sets, response_members
from review.domain.stats_compute import group_replicate_stats

from ._draw_words import channel_and_metric, normalization, spread, times, unit, value_is

_bar_items = lazy("review.features.barplot.collect", "collect_bar_items_for_app")
_bar_timepoints = lazy("review.features.barplot.collect", "resolve_bar_timepoints")
_line_series = lazy("review.features.lineplot.controller", "collect_line_series")
_dist_cells, _dist_timepoint, _dist_label = lazy_names(
    "review.features.distribution.controller", "_collect_cells", "shown_timepoint", "_display_label_for")
_dist_pooled = lazy("review.features.distribution._pooled", "pool_replicates")
_scatter_cells, _scatter_stats = lazy_names("review.features.scatter.controller", "cells_to_draw", "scatter_agg_stats")
_scatter_wells = lazy("review.features.scatter.collect", "collect_scatter_agg_data")
_axis_channel, _axis_metric = lazy_names("review.features.scatter._axes", "axis_channel", "axis_metric_key")
_heat_timepoint = lazy("review.features.heatmap.controller", "shown_timepoint")
_response_data, _response_timepoints, _response_col, _response_metric, _response_x, _response_empty = lazy_names(
    "review.features.response.controller", "response_data", "timepoints_for", "response_val_col", "response_metric_key",
    "selected_variable_id", "_empty_reason")

#: The metric a plot is of until a setting says another.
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
    metric: str = METRIC
    #: What the error bars are, ``None`` when none is drawn; and what the values were divided by.
    spread: str | None = None
    normalization: str | None = None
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


def _members(ctx) -> list[tuple[str, list[str]]]:
    return [(rs.name, list(rs.wells)) for rs in plot_replicate_sets(ctx)]


def _drawn_members(ctx, scope: str) -> list[tuple[str, list[str]]]:
    """The members in the order they are drawn, which are single wells when their replicates are not pooled."""
    return list(member_wells(ctx, scope).items())


def _means(ctx, kind: str, col: str, scope: str = "", fallback: tuple[int, int] | None = None, **words) -> dict:
    """What every figure of replicate means says of its numbers."""
    channel, metric = channel_and_metric(col)
    return {"channel": channel, "metric": metric, "replicate_unit": unit(ctx), "spread": spread(ctx, kind)[0],
            "normalization": normalization(ctx, scope, fallback) if scope else None, "value_is": value_is(ctx, kind, col, **words)}


class _Replicates:
    """``n`` for each group and timepoint, from the producer the bars and lines reduce."""

    def __init__(self, ctx, kind: str, col: str = "") -> None:
        self.ctx = ctx
        self.col = col or ctx.state.channel.active_val_col
        channel = None if col else ctx.state.channel.active_channel
        self.cutoff = on_cutoff_for_column(ctx, self.col, channel=channel)
        self.has_cut = not on_cut_not_set(ctx, self.col, channel=channel)
        self.scale = spread(ctx, kind)[1]
        self.gates = get_all_fluor_gates(ctx)

    def at(self, wells, tp: float) -> list:
        return group_replicate_stats(self.ctx, wells, tp, use_fov=bool(self.ctx.state.plot.use_fov_replicates),
                                     val_col=self.col, threshold=self.cutoff, fluor_gates=self.gates)

    def with_a_mean(self, wells, tp: float) -> int:
        """How many replicates the mean and its spread are over."""
        return sum(1 for r in self.at(wells, tp) if math.isfinite(r.mean))

    def on(self, wells, tp: float) -> dict:
        """How many of all these wells' cells are ON, and that as a share: whole counts, where ``fraction_on`` and
        ``cells_on`` are means over the replicates. By well whatever the replicate unit: a cell is counted once."""
        if not self.has_cut:
            return {"n_cells_on": None, "share_of_cells_on": None}
        reps = group_replicate_stats(self.ctx, wells, tp, use_fov=False, val_col=self.col, threshold=self.cutoff,
                                     fluor_gates=self.gates)
        cells, on = sum(r.n_total for r in reps), sum(r.n_above for r in reps)
        return {"n_cells_on": int(on), "share_of_cells_on": on / cells if cells else None}

    def row(self, group: str, wells, tp: float, item, weak=NONE_WEAK) -> dict:
        """One value row; *item* is what the renderer drew there, or ``None`` when it drew nothing."""
        reps = self.at(wells, tp)
        n = sum(1 for r in reps if math.isfinite(r.mean))
        row = {"group": group, "timepoint_h": tp, "n": n, "n_cells": sum(r.n_total for r in reps),
               "value": None, "spread": None, "fraction_on": None, "fraction_on_spread": None,
               "cells_on": None, "cells_on_spread": None, **self.on(wells, tp)}
        if item is None:
            return row
        if item.has_mean:
            row.update(value=number(item.mean), spread=times(number(item.spread), self.scale))
        if item.has_frac and self.has_cut:
            on, on_spread = _cells_on(item, self.ctx.state.plot.use_fov_replicates)
            row.update(fraction_on=number(item.frac), fraction_on_spread=times(number(item.frac_spread), self.scale),
                       cells_on=number(on), cells_on_spread=times(number(on_spread), self.scale))
        return row | _unreliable([name for name, flag in zip(("value", "fraction_on", "cells_on"), weak)
                                  if flag and row[name] is not None])


def _unreliable(names: list[str]) -> dict:
    """What a row says of values the figure marks: those divided by a baseline smaller than its own SEM."""
    return {"baseline_below_its_sem": names} if names else {}


def _cells_on(item, per_field: bool) -> tuple:
    """The Events panel's value and spread. A line keeps its per-field pair beside the well one."""
    if per_field and hasattr(item, "n_above_pf_mean"):
        return item.n_above_pf_mean, item.n_above_pf_spread
    return item.n_above, item.n_above_spread


def bars(ctx) -> Shown:
    tps = [t for t, _label in _bar_timepoints(ctx)]
    _grouped, items, _band = _bar_items(ctx, tps)
    reps, members, rows = _Replicates(ctx, "Bar Plots"), _drawn_members(ctx, "bar"), []
    for name, wells in members:
        for tp in tps:
            item = next((i for i in items if i.key == name and tp_close(i.tp, tp)), None)
            rows.append(reps.row(name, wells, tp, item, item.weak if item is not None else NONE_WEAK))
    said = _means(ctx, "Bar Plots", reps.col, "bar",
                  fallback=baseline_fallbacks(ctx, bar_baselines_used(items, PANEL_MEAN)))
    if cells := next((words for name, words in _CELL_BARS.items() if getattr(ctx.state.bar, name)), ""):
        said["value_is"] = f"{cells}. The rows give, for the same cells, {said['value_is']}"
    return Shown(timepoints=tps, groups=members, values=rows, **said)


#: What Bar Plots draws of each group's cells in place of a bar, by the switch of its state that says so.
_CELL_BARS = {"violin": "each group's cells as a violin", "swarm": "each group's cells as points",
              "histogram": "each group's cells as a histogram"}


def lines(ctx) -> Shown:
    from review.core.timepoint_sync import plottable_timepoints

    reps = _Replicates(ctx, "Line Graphs")
    series, _band = _line_series(ctx, threshold=reps.cutoff, use_sem=bool(ctx.state.plot.use_sem), include_cdf=False)
    drawn = {s.key: s for s in series}
    members, tps, rows = _drawn_members(ctx, "line"), plottable_timepoints(ctx), []
    for name, wells in members:
        points = drawn[name].points if name in drawn else []
        for tp in tps:
            rows.append(reps.row(name, wells, tp, next((p for p in points if tp_close(p.t, tp)), None),
                                 [weak_at(drawn[name], tp, panel) for panel in range(3)] if name in drawn else NONE_WEAK))
    used = line_baselines_used(series, PANEL_MEAN, per_fov=bool(ctx.state.plot.use_fov_replicates))
    said = _means(ctx, "Line Graphs", reps.col, "line", fallback=baseline_fallbacks(ctx, used))
    return Shown(timepoints=tps, groups=members, values=rows, **said)


def distribution(ctx) -> Shown:
    tp, col = _dist_timepoint(ctx), ctx.state.channel.active_val_col
    groups, exact, pool = _dist_cells(ctx, col, get_all_fluor_gates(ctx), ctx.state.channel.ratio_index, tp)
    try:
        # The figure leaves a group with no cells out, so rows are matched by the label it draws.
        labels = [label for label, _color, _vals in groups]
        members, rows, reps = _members(ctx), [], _Replicates(ctx, "Distribution")
        if not (pooled := _dist_pooled(ctx)):
            members = [(w, [w]) for w in dict.fromkeys(w for _name, wells in members for w in wells)]
        for name, wells in members:
            label = _dist_label(ctx, name)
            i = labels.index(label) if label in labels else None
            rows.append({"group": name, "timepoint_h": tp,
                         **_spread_of_cells(groups[i][2] if i is not None else (), exact[i] if exact and i is not None else None),
                         **reps.on(wells, tp)})
    finally:
        if pool is not None:
            pool.close()
    channel, metric = channel_and_metric(col)
    return Shown(channel=channel, metric=metric, timepoints=[tp], groups=members, replicate_unit=None, values=rows,
                 value_is="the distribution of the group's cells, its wells pooled" if pooled else
                 "the distribution of each well's cells")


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


def _scatter_metrics(channels, metrics) -> dict:
    """The property on each axis, which is one word when it is the same on both."""
    x, y = metrics
    return {"channel": channels[0], "channel_y": channels[1], "metric": x if x == y else f"{x} against {y}"}


def scatter(ctx) -> Shown:
    if ctx.state.scatter.mode == "aggregate":
        return _scatter_of_wells(ctx)
    cache = ctx.runtime.scatter.interaction_cache or {}
    col_x, col_y = str(cache.get("col_x") or ""), str(cache.get("col_y") or "")
    tps = [float(t) for t in cache.get("timepoints_h") or []]
    (ch_x, metric_x), (ch_y, metric_y) = channel_and_metric(col_x), channel_and_metric(col_y)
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
    return Shown(**_scatter_metrics((ch_x, ch_y), (metric_x, metric_y)), timepoints=tps, groups=members,
                 replicate_unit=None, values=rows,
                 value_is="one point per cell; each row gives how many and their medians",
                 extra={"sampled": sampled} if sampled else {})


def _scatter_of_wells(ctx) -> Shown:
    """Scatter Plot with one point for each group and timepoint."""
    chosen = ctx.runtime.scatter.agg_tp_selections or {}
    tps = sorted(float(tp) for tp, on in chosen.items() if on)
    stats = _scatter_stats(ctx)
    data = _scatter_wells(ctx, *stats, tps, well_colors=WELL_COLORS)
    members, rows = _members(ctx), []
    for name, _wells in members:
        for tp in tps:
            at = data.get(f"{name}_tp{tp}") or {}
            rows.append({"group": name, "timepoint_h": tp, **{
                key: number((at.get(held) or [None])[0])
                for key, held in (("value", "x"), ("value_y", "y"), ("spread", "x_err"), ("spread_y", "y_err"))}})
    label, _scale = spread(ctx, "Scatter Plot")
    return Shown(**_scatter_metrics([_axis_channel(ctx, axis, True).lower() for axis in "xy"],
                                     [_axis_metric(ctx, axis, True) for axis in "xy"]), timepoints=tps, groups=members,
                 replicate_unit=None, values=rows, spread=label,
                 value_is=f"one point per group and timepoint: value is {stats[0]} (x) and value_y is {stats[1]} (y); "
                          f"each spread is the {label} over the group's replicates")


def heat_map(ctx) -> Shown:
    held, tp = ctx.runtime.heatmap, _heat_timepoint(ctx)
    layout, array, errs = held.layout_active, held.array, held.spread
    rows = []
    reps, what = _Replicates(ctx, "Heat Map"), ctx.state.heatmap.aggregation
    label, _scale = spread(ctx, "Heat Map")
    for (r, c), wells in sorted(layout.cells.items()):
        value = number(array[r][c])
        n = reps.with_a_mean(wells, tp)
        rows.append({"wells": list(wells), "row": r, "column": c, "timepoint_h": tp, "n": n, "value": value,
                     "spread": number(errs[r][c]) if label else None})
    return Shown(timepoints=[tp], groups=None, values=rows, extra={"layout": layout.name},
                 **_means(ctx, "Heat Map", reps.col, of="the square's", what=what))


def response(ctx) -> Shown:
    data = _response_data(ctx)
    vset, x_id = ctx.state.selection.variables, _response_x(ctx)
    variable = vset.by_id(x_id) if x_id else None
    members = [(rs.name, list(rs.wells)) for rs in response_members(ctx)]
    tps, reps, rows = _response_timepoints(ctx), _Replicates(ctx, "Response Curves", _response_col(ctx)), []
    for curve in data.curves:
        for p in curve.points:
            # ``p.n`` counts wells whatever the replicate unit is, so it is not the n of the spread.
            n = reps.with_a_mean(dict(members)[p.member], curve.timepoint)
            rows.append({"group": p.member, "timepoint_h": curve.timepoint, "x": number(p.x), "x_label": p.label,
                         "n": n, "value": number(p.y), "spread": number(p.err)} | _unreliable(["value"] if p.weak else []))
    left_out = {m for m, _why in data.omitted} | set(data.non_numeric)
    # A group that has an x and nothing measured at a timepoint has no point on the curve; it gets a row saying so.
    there = {(row["group"], row["timepoint_h"]) for row in rows}
    rows += [{"group": name, "timepoint_h": tp, "x": None, "x_label": "", "n": 0, "value": None, "spread": None}
             for name, _wells in members for tp in tps if name not in left_out and (name, tp) not in there]
    extra = {"unit": data.unit}
    if data.omitted or data.non_numeric:
        extra["not_drawn"] = [{"group": m, "why": why} for m, why in data.omitted] + [
            {"group": m, "why": f"its {data.variable_name} is not a number"} for m in data.non_numeric]
    what = {FRACTION_METRIC_KEY: METRIC_FRACTION, EVENTS_METRIC_KEY: METRIC_EVENTS}.get(_response_metric(ctx), "")
    said = _means(ctx, "Response Curves", reps.col, "response", fallback=data.baseline_fallback, what=what) | {
        "replicate_unit": {"fov": "field"}.get(data.replicate_unit, data.replicate_unit)}
    if what:
        said["metric"] = _response_metric(ctx)
    return Shown(timepoints=tps, groups=members, values=rows, variable=variable.name if variable is not None else None,
                 empty=_response_empty(ctx, data), extra=extra, **said)


READERS: dict[str, Callable[[object], Shown]] = {
    "Bar Plots": bars, "Line Graphs": lines, "Distribution": distribution, "Scatter Plot": scatter,
    "Heat Map": heat_map, "Response Curves": response,
}
