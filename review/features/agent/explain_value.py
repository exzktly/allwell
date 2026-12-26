"""``agent.explain_value``: why one well has the value it has: its fields, its cells, what is known to be wrong there, and the cells
themselves in one picture.

The value and the ones it is compared with are the Statistics page's (``compare``), so the number explained is the number a plot
shows. What is worked out beside it answers one question each: does one field make it, do a few cells make it, are the cells of
another size, are there fewer of them. No cause is stated: a cause is seen in the images, by whoever looks at them.
"""

from __future__ import annotations

import math
import statistics

import numpy as np
import pandas as pd

from agent.protocol import (
    CellAddress, CellChannel, CellImages, CompareGroups, ExplainValue, Group, NanowellAnchorView, NanowellProblems, QcTriage, Refused, jsonable, need)
from domain.text_columns import fov_text
from domain.tp_match import tp_close_mask
from review.core.channel_state_controller import get_all_fluor_gates
from review.data.data_loading import get_rows
from review.domain.batch_models import BarGroup
from review.domain.qc_params import is_nanowell_run
from review.domain.size_classes import is_class_ratio_column
from review.domain.stats_compute import _extra_inputs

from ._cell_rules import for_this_request, said
from ._stats_page import channel_entries, choose
from .compare import _cutoff, _group, _settings, _value_is
from .describe import _gates, _notices, _quality_filters

#: Cells of each kind in the picture, and the share of the cells that "a few cells" is.
EACH, FEW = 6, 0.05
_ANY_TEST = "t-test (Welch, unequal var)"
LOOK = ("Say what the images show, and which of these numbers it explains. If they show nothing wrong, say that: an odd value can be real. Leave nothing "
        "out on this alone.")


def explain_value(ctx, params: ExplainValue) -> dict:
    """The value of ``params.well`` taken apart, with the picture of the cells behind it where there is one."""
    if ctx.features.get("Statistics") is None:
        raise Refused("This build of All-Well cannot explain a value: it has no Statistics page.")
    wells = sorted(ctx.state.dataset.well_paths)
    need(params.well, wells, "well")
    need(params.channel, channel_entries(ctx), "channel")
    others, beside = _others(ctx, params, wells)
    with for_this_request(ctx, params.cells, [params.channel]):
        return _explained(ctx, params, others, beside)


def _others(ctx, params: ExplainValue, wells: list[str]) -> tuple[list[str], str]:
    if params.compare_with:
        for well in params.compare_with:
            need(well, wells, "well in compare_with")
        if params.well in params.compare_with:
            raise Refused(f"compare_with names {params.well}, the well to explain. Name the others.")
        return list(dict.fromkeys(params.compare_with)), "the wells asked for"
    for saved in ctx.state.selection.selections:
        mates = [w for w in saved.get("wells") or [] if w in wells and w != params.well]
        if params.well in (saved.get("wells") or []) and mates:
            return mates, f"the other wells of its group {saved.get('name')!r}"
    others = [w for w in wells if w != params.well]
    if not others:
        raise Refused(f"{params.well} is the only well, so there is nothing to compare it with.")
    return others, "all other wells of the plate, because it is in no saved group with others: a treatment makes it differ too"


def _explained(ctx, params: ExplainValue, others: list[str], beside: str) -> dict:
    asked = CompareGroups([Group(params.well, [params.well]), Group("others", others)], params.channel, params.timepoint_h, _ANY_TEST, "well",
                          params.statistic, params.cells, params.settings)
    chosen = choose(ctx, asked, [BarGroup(g.name, solo_wells=list(g.wells)) for g in asked.groups])
    if is_class_ratio_column(chosen.value.column):
        raise Refused(f"{chosen.value.words} is one number for a whole well, made of no cell's value, so it cannot be taken apart.")
    settings = _settings(ctx, asked, chosen.value)
    this, rest = (_group(ctx, BarGroup(g.name, solo_wells=list(g.wells)), settings) for g in asked.groups)
    if this["mean"] is None:
        raise Refused(f"{params.well} has no value to explain: {this['without_a_value'][0]['why']}.")
    if rest["mean"] is None:
        raise Refused(f"None of the wells it would be compared with has a value: {rest['without_a_value'][0]['why']}.")
    value, middle = this["mean"], statistics.median(r["value"] for r in rest["replicates"])
    cells = {well: _cells(ctx, well, settings) for well in [params.well, *(r["well"] for r in rest["replicates"])]}
    mine = cells.pop(params.well)
    answer = {
        "well": params.well, "timepoint_h": settings.timepoint, "channel": chosen.value.channel, "metric": chosen.value.metric,
        "statistic": params.statistic, "statistic_is": _value_is(ctx, settings), "value": value,
        "compared_with": {"are": beside, "median": middle, "times_the_median": value / middle if middle > 0 and value > 0 else None,
                          "values": {r["well"]: r["value"] for r in rest["replicates"]}, "without_a_value": rest["without_a_value"]},
        "its_place": f"{1 + sum(r['value'] > value for r in rest['replicates'])} of {rest['n'] + 1}, highest first",
        "by_field": _fields(ctx, params.well, settings), "a_few_cells": _few(mine), "cells": _cells_beside(mine, cells),
        "known_problems": _problems(ctx, params.well),
        "gates": _gates(ctx), "quality_filters": _quality_filters(ctx), "cutoff": _cutoff(ctx, settings),
        **({"for_this_request": rules} if (rules := said(ctx)) else {}), "settings_in_force": chosen.in_force, "what_to_do": LOOK}
    picture, notes = _picture(ctx, params, settings, value >= middle, mine, cells, middle) if params.picture else ({}, [])
    drawn = picture.pop("drawn", None)
    return {**picture, "drawn": jsonable({**answer, "picture": drawn, "notes": [*notes, *_notices(ctx.state.dataset)]})}


# ── the numbers ──────────────────────────────────────────────────────────────
def _cells(ctx, well: str, settings) -> pd.DataFrame:
    """The counted cells of *well* at the timepoint, whatever the ON cutoff: their value, size and address."""
    rows = get_rows(ctx, well)
    inputs = _extra_inputs(rows, settings.val_col, get_all_fluor_gates(ctx), ctx.state.channel.ratio_index, None)
    if inputs is None:
        return pd.DataFrame(columns=["value", "area", "fov", "cell"])
    mask, tp, values, _on = inputs
    keep = mask & tp_close_mask(tp, settings.timepoint)
    held = rows[keep]
    return pd.DataFrame({"value": values[keep], "area": pd.to_numeric(held["area_px"], errors="coerce").to_numpy(),
                         "fov": fov_text(held).to_numpy(), "cell": pd.to_numeric(held.get("nucleus_id"), errors="coerce").to_numpy()})


def _fields(ctx, well: str, settings) -> dict:
    """Each field's own value, and the well's without it, which shows a field that makes the value alone."""
    from dataclasses import replace

    got = _group(ctx, BarGroup(well, solo_wells=[well]), replace(settings, use_fov=True))
    held = _cells(ctx, well, settings)
    rows = [{"field": r["field"], "value": r["value"], "cells": r["cells"],
             **({"mean_of_the_well_without_it": float(held.value[held.fov != r["field"]].mean()) if (held.fov != r["field"]).any() else None}
                if settings.statistic == "mean_all" else {})} for r in got["replicates"]]
    return {"fields": rows, "without_a_value": got["without_a_value"]}


def _few(cells: pd.DataFrame) -> dict:
    """How much of the mean the brightest cells make."""
    count = max(1, math.ceil(FEW * len(cells)))
    ordered = np.sort(cells.value.to_numpy())
    total = float(ordered.sum())
    return {"brightest_cells": count, "are_this_share_of_the_cells": count / len(ordered),
            "hold_this_share_of_the_summed_value": float(ordered[-count:].sum()) / total if total > 0 and ordered[0] >= 0 else None,
            "mean_of_all_cells": float(ordered.mean()), "mean_without_them": float(ordered[:-count].mean()) if len(ordered) > count else None,
            "median_of_all_cells": float(np.median(ordered))}


def _cells_beside(mine: pd.DataFrame, others: dict[str, pd.DataFrame]) -> dict:
    """The cells of the well beside those of a middling other well: how many, how large, and where their values lie."""
    def of(cells: pd.DataFrame) -> dict:
        low, middle, high = np.percentile(cells.value, [10, 50, 90])
        return {"cells": len(cells), "median_area_px": float(cells.area.median()), "value_p10": float(low), "value_median": float(middle),
                "value_p90": float(high)}

    rows = [of(cells) for cells in others.values() if len(cells)]
    return {"this_well": of(mine), "others_median_well": {key: statistics.median(r[key] for r in rows) for key in rows[0]} if rows else None}


def _problems(ctx, well: str) -> dict:
    """What the app already knows to be wrong with the well."""
    triage = ctx.features.query("agent.qc_triage", ctx, QcTriage([well]), default=None)
    out = {"qc_triage": [{k: row[k] for k in ("finding", "field", "timepoint", "problem", "decision")} for row in (triage or {"rows": []})["rows"]]}
    if is_nanowell_run(ctx.state.dataset.pipeline_info):
        try:
            told = ctx.features.query("agent.nanowell_problems", ctx, NanowellProblems([well]), default=None)
            out["nanowell_arrays"] = told["problems"] if told else []
        except Refused as exc:
            out["nanowell_arrays"] = str(exc)
    return out


# ── the picture ──────────────────────────────────────────────────────────────
def _picture(ctx, params: ExplainValue, settings, high: bool, mine: pd.DataFrame, others: dict, middle: float) -> tuple[dict, list[str]]:
    """``(what to show, notes)``. A dataset without images, or with none for these cells, still has its numbers explained."""
    try:
        if is_nanowell_run(ctx.state.dataset.pipeline_info):
            got = ctx.features.query("agent.nanowell_anchor_view", ctx, NanowellAnchorView(params.well, settings.timepoint))
            return got, ["The picture is the middle of the well's stitched phase image. nanowell_image shows single nanowells with their cells."]
        return _strip(ctx, params, settings, high, mine, others, middle), []
    except Refused as exc:
        return {}, [f"There is no picture: {exc}"]


def _strip(ctx, params: ExplainValue, settings, high: bool, mine: pd.DataFrame, others: dict, middle: float) -> dict:
    """The cells that pull the well away from the others, its typical ones, and the typical ones of the most middling other well."""
    named = mine[mine.cell.notna()]
    if named.empty:
        raise Refused("the table does not number its cells")
    outward = named.sort_values("value", ascending=not high).head(EACH)
    rest = named.drop(outward.index)
    kinds = [(params.well, outward, f"the {'highest' if high else 'lowest'} cells of {params.well}"),
             (params.well, _typical(rest), f"typical cells of {params.well}")]
    usable = {w: c[c.cell.notna()] for w, c in others.items() if c.cell.notna().any()}
    if usable:
        peer = min(usable, key=lambda w: (abs(usable[w].value.mean() - middle), w))
        kinds.append((peer, _typical(usable[peer]), f"typical cells of {peer}, one of the others"))
    cells, shown = [], []
    for well, held, words in kinds:
        if len(held):
            shown.append({"cells": f"{len(cells) + 1} to {len(cells) + len(held)}", "are": words})
            cells += [CellAddress(well, str(r.fov), settings.timepoint, int(r.cell)) for r in held.itertuples()]
    channel = settings.value.channel
    channels, values = [], []
    if channel in ctx.state.channel.fluor_channels and settings.value.metric == "mean_intensity":
        top = float(np.percentile(pd.concat([held.value for _w, held, _s in kinds]), 90))
        # One window for all of them, or a dim cell looks as bright as a bright one.
        channels = [CellChannel(channel, "corrected", 0.0, 2 * top)] if top > 0 else [CellChannel(channel)]
        values = [settings.val_col]
    got = ctx.features.query("agent.cell_images", ctx, CellImages(channels=channels, cells=cells, values=values, count=len(cells)))
    return {"png": got["png"], "drawn": {"which_cells": shown, **got["drawn"]}}


def _typical(cells: pd.DataFrame) -> pd.DataFrame:
    if cells.empty:
        return cells
    return cells.iloc[(cells.value - cells.value.median()).abs().argsort(kind="stable").iloc[:EACH]]
