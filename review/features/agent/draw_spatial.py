"""``agent.draw_spatial``: a view of the Spatial page, drawn by the page and answered with what is on it.

The page finds each well's cells, computes and draws a panel a well (``features/spatial``), at most twelve. What is answered
is each panel's own numbers, checked against what the panel shows, and for a group the average of its wells' values. A panel
that holds a message in place of a plot is named with that message.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

import numpy as np

from agent.protocol import DrawSpatial, ListSettings, Refused
from agent.settings import _unknown
from review.core.cell_picking import cells_of
from review.core.lazy import lazy, lazy_names
from review.core.timepoint_sync import plottable_timepoints
from review.data.data_loading import df_included_mask, get_rows
from review.domain.plot_members import plot_replicate_sets
from util.timepoint import hours_label

from ._page_figure import (
    VIEW_NOTE, About, PageFigure, a_few_wells, check_groups, common, message_on, need_page, over_wells, page_figure, said_on,
    the_timepoint, view_to_list,
)

_recompute, _refresh, _frame_wells, _summary_wells = lazy_names(
    "review.features.spatial.controller", "sp_recompute", "refresh_pickers", "_frame_wells", "_summary_wells")
_render = lazy("review.features.spatial.renderer", "render_spatial")
_metrics, _position_columns, _hours_of, _positions = lazy_names(
    "review.features.spatial.collect", "available_metric_columns", "position_columns", "_hours", "positions")
_label = lazy("review.features.multivariate.collect", "column_display_label")

#: More cells than this in the wells drawn take longer than a request may.
MAX_CELLS = 400_000
#: Cells of one field that single-linkage is given: it holds a number for each pair.
MAX_LINKED = 10_000
#: Pairs of cells Ripley's L is given, each field's cells squared: twice as many were measured at 75 s, and a setting makes it work twice.
MAX_PAIRS = 120_000_000
#: Colonies a request draws one by one: 1,260 were measured at 59 s.
MAX_COLONIES = 1_500
#: Rows of numbers in the answer of a Summary. The rest are counted, not sent.
MAX_ROWS = 400
NO_POSITIONS = "Its table has no cell positions. They are measured with the shape features of a run."


_NEEDS, _TAKES = "needs", "takes"


@dataclass(frozen=True)
class View:
    """One view: the page's level and what it shows there, by the page's own words (``spatial/state.py``)."""

    level: str
    viz: str
    #: ``"needs"`` a metric, ``"takes"`` one, or why it uses none.
    metric: str = _TAKES


_STRUCTURE = "it measures where the cells are, not a value they have"
VIEWS = {
    "Cell map": View("cell", "spatial_map"),
    "Nearest neighbour": View("cell", "nnd_histogram", _STRUCTURE),
    "Ripley": View("cell", "ripley_l", _STRUCTURE),
    "Colony map": View("colony", "spatial_map"),
    "Colony size": View("colony", "colony_size", _STRUCTURE),
    "Colony distribution": View("colony", "colony_metric_dist", _NEEDS),
    "Intra-colony map": View("intra", "spatial_map", "it colors each cell by where in its colony it is"),
    "Radial profile": View("intra", "radial_profile", _NEEDS),
    "Boundary vs interior": View("intra", "boundary_interior", _NEEDS),
    "Summary": View("summary", "summary_panel"),
}
_SIZE_NOTE = ("Cells that are fewer in the same area lie further apart whatever else is true of them, so read a distance beside the "
              "number of cells of its well.")


def _view_of(state) -> str:
    return next((name for name, v in VIEWS.items() if (v.level, v.viz) == (state.level, state.viz)), "this one")


def _why_hidden(state, spec) -> str:
    if spec.id == "distances":
        return "only a dataset measured as whole Z volumes has distances in 3-D."
    of = {"boundary": ["Boundary vs interior"], "summary_metric": ["Summary"], "summary_display": ["Summary"]}.get(
        spec.id, [name for name, v in VIEWS.items() if v.level != "cell"])
    return f"it is of the view{'s' if len(of) > 1 else ''} {', '.join(of)}, and this one is {_view_of(state)}."


def _no_use(state, spec) -> str:
    if spec.id == "min_samples" and state.colony_method == "single_linkage":
        return "single-linkage never leaves a cell out of a colony, so it has no such number."
    return ""


ABOUT = About(
    kind="Spatial", slice="spatial", prefix="_sp", style="spatial", controls="review.features.spatial.controls", store="SpatialStore",
    recompute=_recompute, render=_render, refresh_inputs=_refresh, fields={"level": "view", "viz": "view", "metric": "metric", "timepoint": "timepoint_h"},
    load=lambda _ctx: None,             # nothing is saved for this page: it opens at its defaults
    why_hidden=_why_hidden, no_use=_no_use)


def draw_spatial(ctx, params: DrawSpatial) -> dict:
    """The view as ``png`` (base64), ``drawn`` and the ``figure_id`` it can be saved by, or :class:`Refused`."""
    need_page(ctx, ABOUT.kind)
    check_groups(ctx, params)
    the_timepoint(ctx, None)
    with page_figure(ctx, ABOUT, params, params.groups) as page:
        name = params.view or _view_of(page.state)
        view = VIEWS[name]
        summary = view.level == "summary"
        if summary and params.timepoint_h is not None:
            raise Refused("Summary draws every timepoint, so it takes no timepoint_h. Its values name their timepoints.")
        timepoint = the_timepoint(ctx, params.timepoint_h)
        metric = metric_asked(ctx, params.metric, name) if params.metric is not None or not page.state.metric_col else None
        page.groups = [(g.name, list(g.wells)) for g in params.groups] or _groups_shown(ctx, summary)
        placed = _placed(ctx, page.groups)
        _need_few_enough(ctx, placed, summary)
        page.from_the_page = [field for field, left in (
            ("groups", not params.groups), ("view", params.view is None), ("timepoint_h", timepoint is None and not summary),
            ("metric", params.metric is None and view.metric in (_NEEDS, _TAKES))) if left]

        def put(st) -> None:
            st.level, st.viz = view.level, view.viz
            if metric is not None:
                st.metric_col = metric
            if timepoint is not None:
                st.timepoint = timepoint

        def allow(st) -> None:
            _need_few_in_a_field(ctx, placed, st)
            _need_few_colonies(ctx, placed, st)

        page.put, page.allow = put, allow
        page.draw(params.settings)
        if page.state.last_error or not page.state.frames and message_on(page.figure):
            raise Refused(f"{name} has nothing on it. {page.state.last_error or message_on(page.figure)}")
        if summary:
            return page.answer(params.dpi, *_read_summary(page, name, placed))
        panels, not_drawn = _panels(page, placed)
        if not panels:
            why = "; ".join(dict.fromkeys(row["why"] for row in not_drawn))
            raise Refused(f"{name} has nothing on it. {why}")
        _need_as_asked(page, panels, page.state.timepoint)
        drawn = common(page, name, sorted({p.payload["timepoint"] for p in panels}))
        drawn["metric"] = page.state.metric_col or None if view.metric in (_NEEDS, _TAKES) else None
        if page.state.timepoint is None:
            drawn["notes"].append("Each well is drawn at its first timepoint, as the page does when none is chosen.")
        numbers, said = _READ[name](page, panels, drawn["notes"])
        _say_fields(page, panels, drawn["notes"])
        return page.answer(params.dpi, drawn | {"wells_not_drawn": not_drawn} | numbers, said)


def settings_of(ctx, params: ListSettings) -> dict:
    """The page's settings, and the measurements a request can name as its metric."""
    need_page(ctx, ABOUT.kind)
    name, given = view_to_list(params, VIEWS)
    metrics = _metrics(ctx)
    every = [("every well", sorted(ctx.state.dataset.well_paths or {}))]
    few = DrawSpatial(groups=a_few_wells(ctx, _placed(ctx, every)))
    the_timepoint(ctx, None)

    with page_figure(ctx, ABOUT, few, few.groups) as page:
        name = name or _view_of(page.state)
        view = VIEWS[name]
        page.groups = [(g.name, g.wells) for g in few.groups]

        def put(st) -> None:
            st.level, st.viz, st.timepoint = view.level, view.viz, plottable_timepoints(ctx)[0]
            if metrics and view.metric == _NEEDS and not st.metric_col:
                st.metric_col = metrics[0]

        page.put = put
        out = {"kind": params.kind, "view": name, **page.listed(params.group, given), "view_note": VIEW_NOTE}
    return out if params.group else out | {"metrics": metrics}


# ── checking ───────────────────────────────────────────────────────────────

def _groups_shown(ctx, summary: bool) -> list[tuple[str, list[str]]]:
    """The wells the page has on it now, by the dataset's groups; a well of none is a group of its own."""
    wells = _summary_wells(ctx) if summary else _frame_wells(ctx, None)
    groups = [(rset.name, here) for rset in plot_replicate_sets(ctx) if (here := [w for w in rset.wells if w in wells])]
    grouped = {w for _name, ws in groups for w in ws}
    return groups + [(w, [w]) for w in wells if w not in grouped]


def _hour(state, hours: np.ndarray) -> float:
    """The timepoint a well of these *hours* is drawn at: with none chosen, its first."""
    return float(np.nanmin(hours)) if state.timepoint is None else state.timepoint


def metric_asked(ctx, asked: str | None, view: str) -> str:
    """The column *asked* names, or ``""``."""
    uses = VIEWS[view].metric
    offered = _metrics(ctx)
    if asked is None:
        if uses == _NEEDS:
            raise Refused(f"{view} compares a measurement of the cells, so metric must name one. Available: {', '.join(offered)}.", offered)
        return ""
    if uses not in (_NEEDS, _TAKES):
        raise Refused(f"{view} does not use metric: {uses}. Leave it out.")
    hit = next((c for c in offered if asked == c), None) or next(
        (c for c in offered if _label(ctx, c).casefold() == asked.strip().casefold()), None)
    if hit is None:
        raise _unknown("metric", asked, offered)
    return hit


def _placed(ctx, groups) -> set[str]:
    """The wells whose table says where its cells are."""
    wells = {w for _name, ws in groups for w in ws}
    placed = {w for w in wells if _position_columns(_Columns(ctx.state.dataset.summaries[w].columns)) is not None}
    if not placed:
        raise Refused(f"None of these wells can be placed. {NO_POSITIONS}")
    return placed


@dataclass
class _Columns:
    """A table's column names, for a question that asks only those."""

    columns: list[str]


def _need_few_enough(ctx, wells: set[str], every_timepoint: bool) -> None:
    from review.features.spatial.controller import _MAX_FRAME_PANELS

    rows = sorted((ctx.state.dataset.summaries[w].n_rows for w in wells), reverse=True)
    about = sum(rows) if every_timepoint else sum(rows[:_MAX_FRAME_PANELS]) / max(1, len(plottable_timepoints(ctx)))
    if about > MAX_CELLS:
        raise Refused(f"These wells have about {about:,.0f} cells{'' if every_timepoint else ' at that timepoint'}, and at most "
                      f"{MAX_CELLS:,} can be drawn in one request. Name fewer wells.")


def _need_few_in_a_field(ctx, wells: set[str], state) -> None:
    """Two of the page's methods take each pair of cells of a field: single-linkage holds a number for it, and Ripley's L counts it
    in the field and in 20 random ones."""
    if state.viz == "ripley_l":
        from review.features.spatial.controller import _MAX_FRAME_PANELS

        pairs = sum(n * n for well in sorted(wells)[:_MAX_FRAME_PANELS] for n in _in_a_field(ctx, well, state))
        if pairs > MAX_PAIRS:
            raise Refused(f"Ripley compares each cell with every other of its field, and these wells have {pairs / MAX_PAIRS:.1f} times as many "
                          "pairs as one request can take. Name fewer wells, or count fewer fields with fields in cells.")
    if state.colony_method == "single_linkage" and state.level != "cell":
        for well in sorted(wells):
            if (most := max(_in_a_field(ctx, well, state), default=0)) > MAX_LINKED:
                raise Refused(f"A field of {well} has {most:,} cells, and single-linkage can take at most {MAX_LINKED:,} here. Use DBSCAN, the "
                              "page's own way of finding colonies.")


def _in_a_field(ctx, well: str, state) -> list[int]:
    """How many cells count in each field of *well*, at each timepoint the view draws."""
    from domain.tp_match import tp_close_mask

    table = get_rows(ctx, well)
    hours = _hours_of(table)
    here = df_included_mask(table, include_gate=True).to_numpy(copy=True)
    if state.level != "summary":
        here &= tp_close_mask(hours, _hour(state, hours))
    fields = table["fov"].astype(str).to_numpy() if "fov" in table else np.full(len(table), "")
    return [int(n) for n in table[here].groupby([hours[here], fields[here]]).size()]


def _need_few_colonies(ctx, wells: set[str], state) -> None:
    """A map or a distribution draws each colony on its own, so the page is asked how many there are by the view that only counts them."""
    if state.level not in ("colony", "intra") or state.viz not in ("spatial_map", "colony_metric_dist"):
        return
    least = 1 if state.colony_method == "single_linkage" else max(1, state.colony_min_samples)
    if sum(_counted(ctx, w, _hour(state, _hours_of(get_rows(ctx, w)))) for w in wells) / least <= MAX_COLONIES:
        return
    level, viz = state.level, state.viz
    state.level, state.viz = "colony", "colony_size"
    _recompute(ctx)
    found = sum(frame.get("colony_n", 0) for frame in state.frames)
    state.level, state.viz = level, viz
    if found > MAX_COLONIES:
        raise Refused(f"These settings make {found:,} colonies, and at most {MAX_COLONIES:,} can be drawn one by one in a request. Ask for "
                      "Colony size, which counts them, name fewer wells, or give a larger eps or min_samples.")


# ── reading back ───────────────────────────────────────────────────────────

@dataclass
class Panel:
    """One well's panel: what the page computed for it, and the axes it is drawn on."""

    well: str
    payload: dict
    ax: object
    #: Counted cells that have no position, so are not on it.
    no_position: int


def _panels(page: PageFigure, placed: set[str]) -> tuple[list[Panel], list[dict]]:
    """The panels with a plot on them, and every well asked for that has none, with why."""
    state = page.state
    axes = [ax for ax in page.figure.axes if not getattr(ax, "_aw_colorbar", False)]
    if len(axes) != len(state.frames):
        raise RuntimeError(f"the page computed {len(state.frames)} wells and drew {len(axes)} panels")
    panels, missing = [], []
    for payload, ax in zip(state.frames, axes, strict=True):
        well = payload["well"]
        if message := said_on(ax):
            missing.append({"well": well, "why": NO_POSITIONS if well not in placed else _why_empty(page.ctx, payload) or message})
        else:
            panels.append(Panel(well, payload, ax, _counted(page.ctx, well, payload["timepoint"]) - payload["n_cells"]))
    computed = {payload["well"] for payload in state.frames}
    if len(computed) - len(state.frames) + state.frames_truncated > 0:
        over = sorted({w for _name, wells in page.groups for w in wells} - computed)
        missing += [{"well": w, "why": f"The page draws {len(computed)} wells at a time. Ask for this one in another request."} for w in over]
    return panels, missing


def _why_empty(ctx, payload: dict) -> str:
    """For a well with cells of which none counts, which the page says as it says that there are none."""
    from domain.tp_match import tp_close_mask

    there = int(np.count_nonzero(tp_close_mask(_hours_of(get_rows(ctx, payload["well"])), payload["timepoint"])))
    if there and not _counted(ctx, payload["well"], payload["timepoint"]):
        return f"None of its {there} cells at that timepoint counts, by the rules in cells_counted."
    return ""


def _counted(ctx, well: str, timepoint: float) -> int:
    """The cells of *well* that count at *timepoint*, placed or not."""
    from domain.tp_match import tp_close_mask

    table = get_rows(ctx, well)
    return int(np.count_nonzero(df_included_mask(table, include_gate=True).to_numpy() & tp_close_mask(_hours_of(table), timepoint)))


def _need_as_asked(page: PageFigure, panels: list[Panel], timepoint: float | None) -> None:
    from domain.tp_match import tp_close

    asked = {w for _name, wells in page.groups for w in wells}
    for panel in panels:
        if panel.well not in asked or timepoint is not None and not tp_close(panel.payload["timepoint"], timepoint):
            raise Refused(f"The app drew something else: {panel.well} at {hours_label(panel.payload['timepoint'])}.")
        if panel.well not in panel.ax.get_title():
            raise RuntimeError(f"the panel of {panel.well} is titled {panel.ax.get_title()!r}")


def _say_fields(page: PageFigure, panels: list[Panel], notes: list[str]) -> None:
    several = [p for p in panels if len(set(map(str, p.payload["fov"]))) > 1 and (
        p.payload["distances"] == "3d" or _positions(get_rows(page.ctx, p.well))[2])]
    if several:
        notes.append("A position is within its field, so distances are only between cells of one field."
                     + (" The fields of a well are drawn over each other." if page.state.viz == "spatial_map" else ""))


def _finite(values) -> np.ndarray:
    values = np.asarray(values, dtype=float)
    return values[np.isfinite(values)]


def _median(values) -> float | None:
    have = _finite(values)
    return float(np.median(have)) if len(have) else None


def _rows(page: PageFigure, panels: list[Panel], read: Callable[[Panel], dict], over: dict[str, Callable[[dict], float | None]]) -> dict:
    """A row a well from *read*, in the groups' order, and for each group each of *over* across its wells."""
    of = {panel.well: panel for panel in panels}
    apart = len({panel.payload["timepoint"] for panel in panels}) > 1
    made = {well: {"well": well, **({"timepoint_h": panel.payload["timepoint"]} if apart else {}), "cells": panel.payload["n_cells"],
                   **({"counted_without_a_position": panel.no_position} if panel.no_position else {}), **read(panel)}
            for well, panel in of.items()}
    rows, groups = [], []
    for name, wells in page.groups:
        here = [made[w] for w in wells if w in made]
        rows += [{"group": name, **row} for row in here]
        groups.append({"group": name, "wells_drawn": len(here), "wells_asked": len(wells),
                       **{what: over_wells([value(row) for row in here]) for what, value in over.items()}})
    note = panels[0].payload["distances_note"]
    return {"unit": panels[0].payload["unit"], **({"distances": note} if note else {}), "wells": rows, "groups_are": groups}


def _neighbours(panel: Panel) -> dict:
    distances = np.asarray(panel.payload["nnd"], dtype=float)
    have = _finite(distances)
    low, high = np.percentile(have, [25, 75]) if len(have) else (None, None)
    alone = len(distances) - len(have)
    return {"nearest_neighbour": {"median": _median(have), "quartile_1": low, "quartile_3": high, "cells": len(have)},
            **({"cells_alone_in_their_field": alone} if alone else {})}


def _nearest(row: dict) -> float | None:
    return row["nearest_neighbour"]["median"]


def _read_nearest(page: PageFigure, panels: list[Panel], notes: list[str]) -> tuple[dict, list[str]]:
    def read(panel: Panel) -> dict:
        out = _neighbours(panel)
        median = float(panel.ax.lines[0].get_xdata()[0])
        if not np.isclose(median, out["nearest_neighbour"]["median"]):
            raise RuntimeError(f"{panel.well}'s line is at {median}, not at the median of its cells")
        bars = panel.ax.patches
        out["histogram"] = {"from": float(bars[0].get_x()), "bin_width": float(bars[0].get_width()), "cells_in_bin": [int(b.get_height()) for b in bars]}
        return out

    notes.append(_SIZE_NOTE)
    out = _rows(page, panels, read, {"median_nearest_neighbour": _nearest})
    return {**out, "randomness": _NO_CHANCE}, [f"The distance from each cell to the nearest other cell of its field, in {out['unit']}"]


_NO_CHANCE = "None: the same request gives the same answer."


def _read_map(page: PageFigure, panels: list[Panel], notes: list[str]) -> tuple[dict, list[str]]:
    metric = page.state.metric_col

    def read(panel: Panel) -> dict:
        points = cells_of(panel.ax)
        if points is None or len(points.xs) != panel.payload["n_cells"]:
            raise RuntimeError(f"{panel.well}'s map does not hold its cells")
        return {**_neighbours(panel), **(_measured(panel) if metric else {})}

    notes.append(f"The map shows where the cells are. The nearest-neighbour distances beside it are not drawn on it. {_SIZE_NOTE}")
    _say_scales(page, panels, notes)
    out = _rows(page, panels, read, {"median_nearest_neighbour": _nearest} | (
        {"median_metric": lambda row: row["metric"]["median"]} if metric else {}))
    return ({**out, "randomness": _NO_CHANCE, "coloured_by": metric or "nothing"},
            [f"Each cell where it is in its field, in {out['unit']}" + (f", colored by {metric}" if metric else "")])


def _say_scales(page: PageFigure, panels: list[Panel], notes: list[str]) -> None:
    scales = {tuple(np.round(panel.ax.collections[0].get_clim(), 9)) for panel in panels if panel.ax.collections[0].get_array() is not None}
    if len(scales) > 1:
        notes.append("Each well has a color scale of its own, so one color is not the same value in two wells. Compare the numbers.")


def _unmeasured(panel: Panel) -> dict:
    without = int(np.count_nonzero(~np.isfinite(np.asarray(panel.payload["metric"], dtype=float))))
    return {"cells_without_a_value": without} if without else {}


def _measured(panel: Panel) -> dict:
    """The metric of a panel's cells. One without a value has no colour, so is not on the picture."""
    values = np.asarray(panel.payload["metric"], dtype=float)
    have = _finite(values)
    return {"metric": {"median": _median(have), "lowest": float(have.min()) if len(have) else None,
                       "highest": float(have.max()) if len(have) else None, "cells": len(have)}, **_unmeasured(panel)}


def _read_summary(page: PageFigure, view: str, placed: set[str]) -> tuple[dict, list[str]]:
    """Every timepoint of every well, a number each: the page's matrix, checked against what is drawn of it."""
    from review.domain.spatial_compute import SUMMARY_METRICS, summary_units

    state, payload = page.state, page.state.last_result
    key, wells, hours, summaries = state.summary_metric_key, payload["wells"], payload["timepoints"], payload["summaries"]
    asked = {w for _name, ws in page.groups for w in ws}
    if not set(wells) <= asked:
        raise Refused(f"The app drew other wells: asked for {sorted(asked)}, drew {wells}.")
    values = np.array([[np.nan if s is None else float(getattr(s, key)) for s in row] for row in summaries], dtype=float)
    if key == "icc" and not state.metric_col:
        raise Refused("ICC compares a measurement of the cells within and between colonies, so metric must name one. Available: "
                      f"{', '.join(_metrics(page.ctx))}.", _metrics(page.ctx))
    if not np.isfinite(values).any():
        raise Refused("Summary has nothing on it: no well has enough counted cells for this number at any timepoint.")
    ax = page.figure.axes[0]
    if state.summary_display == "heatmap" and not np.allclose(np.ma.filled(ax.images[0].get_array().astype(float), np.nan), values, equal_nan=True):
        raise RuntimeError("the heat map does not hold the numbers computed")
    label, units = next((label, units) for name, label, units in SUMMARY_METRICS if name == key)
    drawn = common(page, view, hours, prints_corrected=True)
    of = {w: i for i, w in enumerate(wells)}
    rows, groups = [], []
    for name, members in page.groups:
        here = [w for w in members if w in of]
        rows += [{"group": name, "well": w, "timepoint_h": h, "value": values[of[w], j],
                  "cells": getattr(summaries[of[w], j], "n_cells", None)} for w in here for j, h in enumerate(hours)]
        groups += [{"group": name, "timepoint_h": h, **over_wells([values[of[w], j] for w in here])} for j, h in enumerate(hours)]
    why = {w: NO_POSITIONS for w in asked - placed} | {w: "None of its cells counts." for w in asked - set(wells)}
    if bare := payload.get("no_z_wells"):
        why |= {w: "Its cells have no Z position, and these distances are in 3-D." for w in bare}
    if state.metric_col and key != "icc":
        drawn["notes"].append("metric is used by ICC alone, and this figure shows another number.")
    if any(row["value"] is None or not np.isfinite(row["value"]) for row in rows):
        drawn["notes"].append("A value of null could not be worked out: no counted cell there, or too few. It is not zero.")
    drawn["notes"].append(_SIZE_NOTE)
    if key in ("n_colonies", "n_colonies_with_hull", "colony_size_mean", "hull_area_median", "packing_density_median", "icc"):
        drawn["notes"].append(_what_a_colony_is(state))
    per = 3 if payload["distances"] == "3d" else 2
    unit = summary_units(key, units, per).replace("px", payload.get("unit") or "px")
    note = payload["distances_note"]
    drawn |= {"metric": state.metric_col or None, "value_is": label, "unit": unit or None, **({"distances": note} if note else {}),
              "wells_not_drawn": [{"well": w, "why": why[w]} for w in sorted(why)], "values": rows[:MAX_ROWS],
              "values_cut": max(0, len(rows) - MAX_ROWS), "groups_are": groups[:MAX_ROWS], "groups_cut": max(0, len(groups) - MAX_ROWS),
              "randomness": _NO_CHANCE}
    return drawn, [f"{label} of each well at each timepoint{f', in {unit}' if unit else ''}"]


#: Of Ripley's 40 distances, every so many are answered; the picture has them all.
_EVERY = 4


def _read_ripley(page: PageFigure, panels: list[Panel], notes: list[str]) -> tuple[dict, list[str]]:
    def read(panel: Panel) -> dict:
        r, value = (np.asarray(v, dtype=float) for v in panel.ax.lines[0].get_data())
        ripley = panel.payload["ripley"]
        if not np.allclose(value, ripley.L_minus_r, equal_nan=True):
            raise RuntimeError(f"{panel.well}'s curve is not the one computed")
        low, high = np.asarray(ripley.csr_lo), np.asarray(ripley.csr_hi)
        top = int(np.nanargmax(value))
        return {"clustered_at": _stretches(r, value > high), "dispersed_at": _stretches(r, value < low),
                "highest": {"value": float(value[top]), "at_distance": float(r[top])},
                "curve": [{"distance": float(r[i]), "value": float(value[i]), "random_low": float(low[i]), "random_high": float(high[i])}
                          for i in range(_EVERY - 1, len(r), _EVERY)]}

    notes += ["Above the band of random patterns the cells are clustered at that distance, below it they are spread out. The band is "
              "from 20 random patterns with as many cells, distance by distance, so it is a guide and no test.",
              "No correction is made for the edge of the field, and always in X and Y. A field with empty stretches reads as clustered "
              "too: cells on the part of it that is covered are closer than cells spread over all of it."]
    out = _rows(page, panels, read, {"highest_value": lambda row: row["highest"]["value"]})
    return ({**out, "curve_is": f"every {_EVERY}th of the 40 distances drawn",
             "randomness": "The random patterns are drawn with the fixed seed 0: the same request gives the same answer."},
            [f"Ripley's L(r) - r of each well, in {out['unit']}, with the band of random patterns"])


def _stretches(r: np.ndarray, where: np.ndarray) -> list[list[float]]:
    """``[[from, to]]`` of each run of distances where *where* holds."""
    edges = np.flatnonzero(np.diff(np.concatenate([[False], where, [False]]).astype(int)))
    return [[float(r[a]), float(r[b - 1])] for a, b in zip(edges[::2], edges[1::2], strict=True)]


def _colonies(page: PageFigure, panel: Panel) -> dict:
    """The colonies of a well, as every colony view of the page finds them."""
    labels, stats = panel.payload["colony_labels"], panel.payload.get("colony_stats")
    out: dict = {"colonies": panel.payload["colony_n"], "cells_in_no_colony": int(np.count_nonzero(labels < 0)),
                 "joined_within": float(panel.payload["colony_eps"])}
    if stats is not None:
        hulls = _finite(stats.hull_area)
        out |= {"cells_per_colony": {"median": _median(stats.size), "mean": float(np.mean(stats.size)), "largest": int(stats.size.max())},
                "median_area": _median(stats.hull_area), "colonies_with_an_area": len(hulls),
                "median_cells_per_area": _median(stats.packing_density)}
    return out


def _what_a_colony_is(state) -> str:
    least = "" if state.colony_method == "single_linkage" else f", from {state.colony_min_samples} cells"
    return (f"A colony is what the settings make one: cells within {state.colony_eps_mult:g} times the well's own median nearest-neighbour "
            f"distance are joined{least}. Other settings give other colonies, and the distance differs from well to well.")


def _say_colonies(page: PageFigure, panels: list[Panel], notes: list[str]) -> None:
    notes.append(_what_a_colony_is(page.state))
    if page.state.viz == "spatial_map" and not page.state.metric_col and any(p.payload["colony_n"] > 20 for p in panels):
        notes.append("The picture has 20 colors, so some colonies of one well share a color.")


_COLONY_OVER: dict[str, Callable[[dict], float | None]] = {
    "colonies": lambda row: row["colonies"],
    "median_cells_per_colony": lambda row: row.get("cells_per_colony", {}).get("median"),
}


def _read_colony_map(page: PageFigure, panels: list[Panel], notes: list[str]) -> tuple[dict, list[str]]:
    metric = page.state.metric_col
    _say_colonies(page, panels, notes)
    _say_scales(page, panels, notes)
    if not metric:
        notes.append("Cells in no colony are gray.")
    out = _rows(page, panels, lambda panel: {**_colonies(page, panel), **(_measured(panel) if metric else {})}, _COLONY_OVER)
    return ({**out, "randomness": _NO_CHANCE, "coloured_by": metric or "colony"},
            [f"The colonies of each well, outlined, in {out['unit']}" + (f", colored by {metric}" if metric else "")])


def _read_colony_size(page: PageFigure, panels: list[Panel], notes: list[str]) -> tuple[dict, list[str]]:
    def read(panel: Panel) -> dict:
        bars = panel.ax.patches
        out = _colonies(page, panel)
        if sum(b.get_height() for b in bars) != out["colonies"]:
            raise RuntimeError(f"{panel.well}'s bars do not hold its colonies")
        return {**out, "histogram": {"from": float(bars[0].get_x()), "bin_width": float(bars[0].get_width()),
                                     "colonies_in_bin": [int(b.get_height()) for b in bars]}}

    _say_colonies(page, panels, notes)
    out = _rows(page, panels, read, _COLONY_OVER)
    return {**out, "randomness": _NO_CHANCE}, ["How many cells each colony has"]


#: Colonies of one well whose own values are answered; the picture has them all.
_COLONIES_LISTED = 30


def _read_colony_distribution(page: PageFigure, panels: list[Panel], notes: list[str]) -> tuple[dict, list[str]]:
    def read(panel: Panel) -> dict:
        values, labels, split = np.asarray(panel.payload["metric"], dtype=float), panel.payload["colony_labels"], panel.payload["variance_decomp"]
        rows = [{"colony": int(c), "cells": len(mine), "median": float(np.median(mine))}
                for c in np.unique(labels[labels >= 0]) if len(mine := _finite(values[labels == c]))]
        rows.sort(key=lambda row: row["median"])
        return {**_colonies(page, panel), **_unmeasured(panel), "icc": split.icc, "variance_between_colonies": split.sigma2_between,
                "variance_within_colonies": split.sigma2_within, "colony_values": rows[:_COLONIES_LISTED],
                "colony_values_cut": max(0, len(rows) - _COLONIES_LISTED)}

    _say_colonies(page, panels, notes)
    notes.append("icc is near 1 when the cells of a colony are alike and colonies differ, and near 0 when the colony says nothing about a cell. It "
                 "is null where it cannot be worked out: fewer than two colonies, or none with two cells.")
    out = _rows(page, panels, read, {"icc": lambda row: row["icc"], **_COLONY_OVER})
    return {**out, "randomness": _NO_CHANCE}, [f"{page.state.metric_col} of the cells of each colony, colonies in order of their median"]


_PLANE = "Distances within a colony are measured in X and Y."


def _read_intra_map(page: PageFigure, panels: list[Panel], notes: list[str]) -> tuple[dict, list[str]]:
    _say_colonies(page, panels, notes)
    notes.append(f"A cell's color is its distance from the middle of its colony: 0 there, 1 at the colony's outermost cell. {_PLANE} A cell in no "
                 "colony has no color, so is not on the picture.")
    out = _rows(page, panels, lambda panel: _colonies(page, panel), _COLONY_OVER)
    return ({**out, "randomness": _NO_CHANCE, "coloured_by": "distance from the middle of the colony, 0 to 1"},
            [f"Where each cell is in its colony, in {out['unit']}"])


def _read_radial(page: PageFigure, panels: list[Panel], notes: list[str]) -> tuple[dict, list[str]]:
    def read(panel: Panel) -> dict:
        profile = panel.payload["radial_profile"]
        x, y = panel.ax.lines[0].get_data()
        if not np.allclose(np.ma.filled(np.ma.asarray(y, dtype=float), np.nan), profile.mean, equal_nan=True):
            raise RuntimeError(f"{panel.well}'s curve is not the one computed")
        return {**_colonies(page, panel), **_unmeasured(panel), "profile": [
            {"position": round(float(c), 3), "mean": float(m), "sem_of_cells": float(s), "cells": int(n)}
            for c, m, s, n in zip(x, y, profile.sem, profile.n_per_bin, strict=True)]}

    _say_colonies(page, panels, notes)
    notes.append("position is a cell's distance from the middle of its colony, 0 there and 1 at the outermost cell; the cells of all colonies of a "
                 f"well are together. {_PLANE} The error bars are over cells, so they say nothing of how wells differ.")
    centres = [round(float(c), 3) for c in panels[0].payload["radial_profile"].bin_centres]
    out = _rows(page, panels, read, {f"mean_at_{c:g}": lambda row, i=i: row["profile"][i]["mean"] for i, c in enumerate(centres)})
    return {**out, "randomness": _NO_CHANCE}, [f"{page.state.metric_col} by distance from the middle of the colony, with the SEM over cells"]


def _read_boundary(page: PageFigure, panels: list[Panel], notes: list[str]) -> tuple[dict, list[str]]:
    loose = 0

    def read(panel: Panel) -> dict:
        nonlocal loose
        values, edge = np.asarray(panel.payload["metric"], dtype=float), panel.payload["intra_geom"].is_boundary
        alone = panel.payload["colony_labels"] < 0
        loose += int(np.count_nonzero(alone))
        parts = {name: _finite(values[mask]) for name, mask in (("boundary", edge), ("interior", ~edge))}
        means = {name: float(v.mean()) if len(v) else None for name, v in parts.items()}
        both = None not in means.values()
        return {**_colonies(page, panel), **_unmeasured(panel), **{name: {"mean": means[name], "cells": len(v)} for name, v in parts.items()},
                "boundary_minus_interior": means["boundary"] - means["interior"] if both else None}

    out = _rows(page, panels, read, {"boundary_minus_interior": lambda row: row["boundary_minus_interior"]})
    _say_colonies(page, panels, notes)
    notes.append(f"The boundary of a colony is the cells nearest its outline, {page.state.boundary_pct:g}% of them or more when several are equally near. "
                 f"{_PLANE}")
    if loose:
        notes.append(f"The page counts the cells in no colony as interior: {loose} here (cells_in_no_colony has each well's).")
    return {**out, "randomness": _NO_CHANCE}, [f"{page.state.metric_col} of the cells at the edge of a colony and of the others"]


_READ = {"Colony map": _read_colony_map, "Colony size": _read_colony_size, "Colony distribution": _read_colony_distribution,
         "Intra-colony map": _read_intra_map, "Radial profile": _read_radial, "Boundary vs interior": _read_boundary,
         "Cell map": _read_map, "Nearest neighbour": _read_nearest, "Ripley": _read_ripley}
