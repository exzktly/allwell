"""``agent.draw_nanowells``: a group's nanowells well by well, as the Nanowells page's Distribution view draws them.

The page's own draw function (``nanowell.controller.draw_view``) is called on a figure made here, with every setting as an
argument, so nothing of the page is changed (``_agent_data``). What the request leaves out is the page's. What it drew is then read from the model it returns and
held against the request and against the rules' own count, and a figure that differs or shows nothing is refused.
"""

from __future__ import annotations

import base64
import io
from dataclasses import dataclass, replace

import numpy as np

from agent.protocol import DrawNanowells, Refused, jsonable

from . import _agent_data as nd
from . import controller as nwc
from ._agent_keep import keep_figure
from .decorate_compute import decoration_for, order_groups
from .distribution_compute import PER_NANOWELL_LABEL, metric_column, wells_summary
from .summary_compute import group_summary, well_statistic

#: The most rows an answer carries; ``values_cut`` says how many were left out.
MAX_ROWS = 400

_SIZE_IN = (10.0, 6.5)
#: What the renderer names each kind of mark (``nanowell.renderer``), and the request's word for it.
_MARKS = {"nw-dots": "beeswarm", "nw-density": "violin", "nw-histogram": "histogram"}


def draw_nanowells(ctx, params: DrawNanowells) -> dict:
    """The figure *params* asks for as ``png`` (base64), ``drawn`` and ``figure_id``, or :class:`Refused`."""
    tables = nd.Tables()
    made = _figure(ctx, params, tables)
    plate, model, params_in, params = made.plate, made.model, params, made.plate.params
    plate.force.find_idle(lambda settings: _figure(ctx, replace(params_in, settings=settings), tables).png, made.png)
    column = metric_column(params.metric, made.channel)
    marks = _marks(made.fig)
    rows = _values(plate, model, made.summary, params)
    drawn = {
        "kind": "Nanowells, Distribution", "observation": "nanowell", "metric": model.metric, "metric_is": model.label,
        "channel": made.channel, "axis": model.axis,
        "timepoint": nd.timepoint_said(plate.data, model.timepoint) if model.timepoint else None,
        "style": params.style, "marks_drawn": marks,
        # A slot too narrow for all of its dots shows "+N" under it.
        "dots_not_shown": model.n_used - sum(len(e[1]) for e in made.hits.entries) if marks == ["beeswarm"] else None,
        "groups": _groups(plate, params, column, made.summary),
        "group_value_is": "The mean over the group's wells of each well's own value, each well counted once, with a 95% "
                          "Student-t interval over the wells (null with fewer than two).",
        "responding_above": model.responding_above,
        "values": rows[:MAX_ROWS], "values_cut": max(0, len(rows) - MAX_ROWS),
        **nd.common(ctx, plate),
    }
    return jsonable({"png": base64.b64encode(made.png).decode("ascii"), "drawn": drawn,
                     "figure_id": keep_figure(ctx, made.fig, drawn)})


@dataclass
class _Made:
    plate: object
    channel: str | None
    fig: object
    hits: object
    model: object
    summary: object
    png: bytes


def _figure(ctx, params: DrawNanowells, tables) -> _Made:
    """The page's figure of *params*, held against them."""
    plate = nd.read_plate(ctx, params, "distribution", tables)
    channel, timepoint = nd.check_metric(plate, params)
    params = plate.params
    fig = plate.page.takes(nd.page_figure(*_SIZE_IN))
    decoration = decoration_for(plate.page, plate.groups)
    hits, model = nwc.draw_view(
        fig, "distribution", plate.added, plate.data, axis=params.axis, dist_style=params.style,
        violin_smooth=plate.asked.violin_smooth, hist_bins=plate.asked.hist_bins, decoration=decoration,
        hist_log=nwc._y_log_drawn(plate.page, fig),
        responding_above=params.responding_above, **nd.draw_arguments(plate, channel, timepoint))
    if hits is None:
        raise Refused(f"Nothing could be drawn. {nd.said_instead(fig)}")
    summary = summary_of(plate, params, channel, timepoint, params.responding_above)
    _compare(plate, params, timepoint, model, hits, summary, order_groups(plate.groups, decoration))
    plate.page.style(fig)
    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=params.dpi, facecolor=fig.get_facecolor())
    return _Made(plate, channel, fig, hits, model, summary, buf.getvalue())


def summary_of(plate, params, channel, timepoint, responding_above: float | None = None):
    """The page's per-well summary of the kept nanowells, at the timepoints drawn."""
    table = wells_summary(plate.kept, plate.wells, params.metric, channels=plate.data.channels, channel=channel,
                          responding_above=responding_above, **nd.averaging(plate))
    return table if timepoint is None else table[table["timepoint"] == timepoint]


def _compare(plate, params, timepoint, model, hits, summary, groups_drawn: dict) -> None:
    """Refuse a figure that is not the one asked for, or that shows nothing."""
    if len(hits.panels) < len(model.panels):
        raise Refused(f'With axis "time" each group has its own panel and {len(hits.panels)} fit, not {len(model.panels)}. '
                      "Ask for fewer groups.")
    groups: dict = {}
    used: dict = {}
    quartiles: dict = {}
    for swarm in model.swarms():
        wells = groups.setdefault(swarm.group, [])
        if swarm.well not in wells:
            wells.append(swarm.well)
        at = model.timepoint if model.axis == "wells" else swarm.label
        used[(swarm.well, at)] = len(swarm.values)
        if len(swarm.values):
            quartiles[(swarm.well, at)] = tuple(map(nine, np.quantile(np.asarray(swarm.values, dtype=float), [0.25, 0.75])))
    with_rows = set(summary["well"])
    asked = {name: [w for w in wells if w in with_rows] for name, wells in groups_drawn.items()}
    want = {(w, "" if tp == PER_NANOWELL_LABEL else tp): n
            for w, tp, n in zip(summary["well"], summary["timepoint"], summary["n_used"])}
    pairs = (("metric", params.metric, model.metric), ("axis", params.axis, model.axis),
             ("timepoint", timepoint or "", model.timepoint), ("first timepoint", plate.baseline, model.baseline),
             ("groups", [(n, w) for n, w in asked.items() if w], list(groups.items())),
             ("nanowells per well", want, {k: n for k, n in used.items() if k in want or n}),
             # The values themselves: an average over other timepoints than asked can leave as many nanowells.
             ("values", {(w, "" if tp == PER_NANOWELL_LABEL else tp): (nine(q1), nine(q3)) for w, tp, n, q1, q3 in zip(
                 *(summary[c] for c in ("well", "timepoint", "n_used", "q1", "q3"))) if n}, quartiles))
    for what, wanted, got in pairs:
        if wanted != got:
            raise Refused(f"The app drew other {what} than asked: wanted {wanted!r}, drew {got!r}.")
    if not model.n_used:
        raise Refused(f"No nanowell has a value of {model.label} there, so there is nothing to draw. Why: "
                      f"{', '.join(f'{k} ({n})' for k, n in model.excluded().items()) or 'no nanowell was measured'}.")


def nine(value: float) -> float:
    """*value* to nine digits, which two ways of working out one quartile agree on."""
    return float(f"{value:.9g}")


def _marks(fig) -> list[str]:
    seen = {a.get_gid() for ax in fig.axes for a in [*ax.collections, *ax.patches]}
    return [name for gid, name in _MARKS.items() if gid in seen]


def _values(plate, model, summary, params) -> list[dict]:
    """One row per well and timepoint, of the values on the figure."""
    by_key = {(r["well"], r["timepoint"]): r for r in summary.to_dict("records")}
    rows = []
    for swarm in model.swarms():
        name = model.timepoint if model.axis == "wells" else swarm.label
        said = by_key.get((swarm.well, name)) if name else next((r for (w, _tp), r in by_key.items() if w == swarm.well), None)
        if said is None:
            continue            # a panel holds a slot for a well with no row at this timepoint
        values = np.asarray(swarm.values, dtype=float)
        row = {"group": swarm.group, "well": swarm.well, "timepoint_h": nd.hours_of(plate.data, name) if name else None,
               "nanowells": int(said["n_used"]), "well_value": said["median"],
               "median": float(np.median(values)) if len(values) else None,
               "q1": said["q1"], "q3": said["q3"], "min": values.min() if len(values) else None,
               "max": values.max() if len(values) else None, "without_a_value": swarm.excluded}
        if params.responding_above is not None:
            row["fraction_responding"] = said["fraction_responding"]
        rows.append(row)
    return rows


def _groups(plate, params, column: str, summary) -> list[dict]:
    """Per group: its wells, and its value over them at each timepoint drawn."""
    table = group_summary(summary, plate.groups)
    out = []
    for name, wells in plate.groups.items():
        values = []
        for r in table[table["group"] == name].to_dict("records"):
            values.append({
                "timepoint_h": None if r["timepoint"] == PER_NANOWELL_LABEL else nd.hours_of(plate.data, r["timepoint"]),
                "wells": r["n_wells"], "nanowells": r["n_sites_used"], "value": r["centre"], "ci_low": r["ci_low"],
                "ci_high": r["ci_high"], "wells_without_a_value": r["wells_without_value"],
                **({} if params.responding_above is None else {"fraction_responding": r["fraction_responding"]})})
        out.append({"name": name, "wells": wells, "well_value_is": f"the {well_statistic(column)} of the well's nanowells",
                    "values": values})
    return out
