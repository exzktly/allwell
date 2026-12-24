"""``agent.compare_groups``: do groups of wells differ in one channel at one timepoint, by a named test.

The samples, the tests, the adjustment and the effect sizes are the Statistics tab's own functions, called with their
settings as arguments, so nothing of the app's state has to be written and put back. Two things a request can give are the
exception, and each puts back what it wrote: rules of its own for which cells count (``_cell_rules``), and the page's other
settings (``_stats_page``). The answer is written from the settings the functions were given (:class:`_Settings`) and
from what they returned, never from the request.

**Which cells a value is of.** The dataset's own gates and ON cutoffs apply and are stated. A readout channel with no
cutoff saved starts at 50 in the app, which is All-Well's number and not the dataset's, so here it is cut nowhere: the
mean is then the tab's *Mean (all cells)*, and a fraction above the cutoff is refused. A ratio is tested as the page tests
it, through the page's own ``threshold_for_val_col``: on the cells where the ratio itself is above one fixed number.

**What could not be computed is ``None`` with a reason beside it**, and a well or field that gave no value is named: a
test on three of four wells must not read like one on all four.
"""

from __future__ import annotations

import math
import statistics as _pystats
from dataclasses import dataclass

import numpy as np
import pandas as pd

from agent.protocol import CompareGroups, Refused, need
from domain.text_columns import fov_text
from domain.tp_match import tp_close, tp_close_mask
from review.core.lazy import lazy, lazy_names
from review.data.data_loading import get_rows, get_timepoints_with_rows, resolve_value_series
from review.domain.batch_models import BarGroup
from review.domain.qc_params import is_nanowell_run
from review.domain.significance import p_phrase
from review.domain.size_classes import class_ratio_not_per_cell, is_class_ratio_column
from review.domain.stats_compute import _thresh_on_col
from review.domain.time_rescale import rescale_for, why_not_a_filename_hour
from review.domain.time_rescale import stated as both_hours
from util.timepoint import label as timepoint_label

from ._cell_rules import asked, for_this_request, said
from ._cutoffs import own_cutoff, starting_cutoff
from ._other_tests import answer as _other_test
from ._stats_page import Chosen, Value, channel_entries, choose
from .describe import _gates, _not_used_in_words, _notices, _quality_filters, _selected_gates, _unused_gates

_test_labels, _test_spec, _per_cell, _replicates, _pair_tests, _adjust, _effects = lazy_names(
    "review.features.stats.controller", "test_labels", "test_spec", "collect_group_per_cell_values",
    "collect_group_replicates", "_run_pair_tests", "_bh_adjust", "_pair_effect_sizes")
_omnibus = lazy("review.domain.stats_tests", "omnibus")

#: The request's statistics as the Statistics tab knows them: its key, and its label in the tab's list.
_WITH_CUTOFF = {"mean": ("mean", "Mean (above threshold)"), "median": ("median", "Median (above threshold)"),
                "fraction_on": ("fraction", "Fraction above threshold"), "mean_all": ("mean_all", "Mean (all cells)")}
#: The same where every counted cell is used. The tab has no median of all cells.
_ALL_CELLS = {"mean": ("mean_all", "Mean (all cells)"), "median": ("median", None), "mean_all": ("mean_all", "Mean (all cells)")}

FIELDS_ARE_NOT_SAMPLES = (
    "Each field counts as one sample here, but fields of one well are not independent samples: they share the well's "
    "cells, treatment and handling. These p-values are therefore smaller than the experiment supports. Compare wells to "
    "ask whether the treatment has an effect.")
CELLS_ARE_NOT_SAMPLES = (
    "Each cell counts as one sample here, but cells of one well are not independent samples. This test says whether two wells' cells "
    "are spread differently, not whether a treatment has an effect.")
NO_GATES = "This dataset has no gates, so none were applied."
NOT_BY_NANOWELL = ("This is a nanowell run. The values are of all counted cells of a well, whichever nanowell they are in; "
                   "the Nanowells page's Subset was not applied. test_nanowells and draw_nanowells work by nanowell.")
#: How many silent wells or fields a refusal names; an answer names them all.
MAX_REASONS = 12
_INTERVALS = {"t": "Welch's t interval", "bootstrap": "percentile bootstrap"}


@dataclass(frozen=True)
class _Settings:
    """What the computation is given."""

    test: str
    parametric: bool
    statistic: str
    label: str | None
    val_col: str
    #: ``-inf`` where no cutoff applies.
    cutoff: float
    timepoint: float
    use_fov: bool
    value: Value

    @property
    def kind(self) -> str:
        return _test_spec(self.test)["kind"]

    @property
    def unit(self) -> str:
        return "field" if self.use_fov else "well"


def compare_groups(ctx, params: CompareGroups) -> dict:
    """The comparison *params* asks for, or :class:`Refused`."""
    if ctx.features.get("Statistics") is None:
        raise Refused("This build of All-Well cannot compare groups: it has no Statistics page.")
    _check_test(params.test)
    _check_groups(params.groups, sorted(ctx.state.dataset.well_paths))
    need(params.channel, channel_entries(ctx), "channel")
    with for_this_request(ctx, params.cells, [params.channel]):
        return _compare(ctx, params)


def _compare(ctx, params: CompareGroups) -> dict:
    """The comparison of a request whose names are known, with the rules it gave in force."""
    groups = [BarGroup(g.name, solo_wells=list(g.wells)) for g in params.groups]
    chosen = choose(ctx, params, groups)
    settings = _settings(ctx, params, chosen.value)
    if settings.kind == "ks":
        return _of_two_wells(ctx, params, settings, groups, chosen)
    stated = [_group(ctx, group, settings) for group in groups]
    _refuse_too_few(stated, settings)
    samples = [(g["name"], [r["value"] for r in g["replicates"]]) for g in stated]
    if settings.kind != "pairwise":
        done = _other_test(ctx, spec=_test_spec(settings.test), groups=groups, samples=samples, chosen=chosen,
                           wells=[w for g in groups for w in g.wells], target_t=settings.timepoint, val_col=settings.val_col,
                           threshold=settings.cutoff, statistic=settings.statistic, use_fov=settings.use_fov)
        return {**_stated(ctx, params, settings, chosen), "groups": stated, **done, "notes": _notes(ctx, settings)}
    results = _pair_tests(samples, settings.test, False)
    adjusted = _adjust(results)
    return {
        **_stated(ctx, params, settings, chosen),
        "groups": stated,
        "overall_test": _overall(samples, settings),
        "comparisons": _comparisons(results, adjusted, samples),
        "adjustment": _adjustment(adjusted, results),
        "notes": _notes(ctx, settings),
    }


def _comparisons(results, adjusted: dict, samples) -> list[dict]:
    return [_comparison(result, adjusted.get(i), effect, dict(samples))
            for i, (result, effect) in enumerate(zip(results, _effects(samples), strict=True))]


def _of_two_wells(ctx, params: CompareGroups, settings: _Settings, groups: list[BarGroup], chosen: Chosen) -> dict:
    """The Kolmogorov-Smirnov test, whose samples are the cells of two wells and not replicates."""
    if len(groups) != 2 or any(len(g.wells) != 1 for g in groups):
        raise Refused(f"{settings.test} compares the cells of one well with those of another, so it takes two groups of one well "
                      f"each, not {', '.join(f'{g.name!r} of {len(g.wells)}' for g in groups)}.")
    if params.statistic != "mean":
        raise Refused(f"{settings.test} compares the cells' own values, so statistic changes nothing. Leave it out.")
    if is_class_ratio_column(settings.val_col):
        raise Refused(class_ratio_not_per_cell(settings.val_col))
    samples = [(g.name, _per_cell(ctx, g, settings.timepoint, val_col=settings.val_col, threshold=settings.cutoff)) for g in groups]
    for group, (name, values) in zip(groups, samples, strict=True):
        if not values:
            raise Refused(f"Group {name!r} has no cell to compare: {_why_silent(ctx, get_rows(ctx, group.wells[0]), settings)}.")
    ((a, b, name, statistic, p, why),) = _pair_tests(samples, settings.test, True)
    row = {"a": a, "b": b, "statistic_name": name, "statistic": statistic, "p": p, "p_adjusted": None, "in_words": p_phrase(p)}
    if p is None:
        row["not_computed"] = why
    return {**_stated(ctx, params, settings, chosen), "replicate_unit": None, "statistic": None, "statistics_page_setting": None,
            "statistic_is": f"the {chosen.value.words} of each {'ON' if _on_applies(ctx, settings) else 'counted'} cell",
            "groups": [{"name": n, "wells": g.wells, "n_cells": len(v), "median": _pystats.median(v)}
                       for g, (n, v) in zip(groups, samples, strict=True)],
            "comparisons": [row], "adjustment": _adjustment({}, [(a, b, name, statistic, p, why)]),
            "notes": [CELLS_ARE_NOT_SAMPLES, *_notes(ctx, settings)]}


def _stated(ctx, params: CompareGroups, settings: _Settings, chosen: Chosen) -> dict:
    """What was tested, on which cells."""
    channel, metric = chosen.value.channel, chosen.value.metric
    return {
        "test": settings.test,
        "statistic": params.statistic,
        "statistic_is": _value_is(ctx, settings),
        "statistics_page_setting": settings.label,
        "channel": channel, "metric": metric, "timepoint_h": settings.timepoint,
        "time_correction": both_hours([settings.timepoint], rescale_for(ctx.state.plot)),
        "replicate_unit": settings.unit,
        "gates": _gates(ctx), "quality_filters": _quality_filters(ctx), "cutoff": _cutoff(ctx, settings),
        **({"for_this_request": rules} if (rules := said(ctx)) else {}),
        "spread": "SD of the replicate values",
        "settings_in_force": chosen.in_force,
    }


# ── what may be asked ────────────────────────────────────────────────────────
def _check_test(test: str) -> None:
    need(test, _test_labels(), "test")


def _check_groups(groups, wells: list[str]) -> None:
    if len(groups) < 2:
        raise Refused(f"A comparison needs two or more groups, not {len(groups)}.")
    holder: dict[str, str] = {}
    names: set[str] = set()
    for i, group in enumerate(groups):
        if not group.name.strip():
            raise Refused(f"groups[{i}] needs a name.")
        if group.name in names:
            raise Refused(f"Two groups are named {group.name!r}. Give each its own name.")
        names.add(group.name)
        if not group.wells:
            raise Refused(f"Group {group.name!r} has no wells.")
        for well in group.wells:
            need(well, wells, f"well in group {group.name!r}")
            if holder.get(well) == group.name:
                raise Refused(f"Group {group.name!r} lists {well} more than once.")
            if well in holder:
                raise Refused(f"{well} is in two groups, {holder[well]!r} and {group.name!r}. A well can be in one.")
            holder[well] = group.name


def timepoint_of(ctx, hours: float) -> float:
    """The dataset's own timepoint at *hours*, or :class:`Refused` with those it has."""
    offered = get_timepoints_with_rows(ctx)
    timepoint = next((t for t in offered if tp_close(t, hours)), None)
    if timepoint is None:
        if why := why_not_a_filename_hour(hours, offered, rescale_for(ctx.state.plot)):
            raise Refused(why, list(offered))
        need(hours, offered, "timepoint in hours")
    return timepoint


def _settings(ctx, params: CompareGroups, value: Value) -> _Settings:
    timepoint = timepoint_of(ctx, params.timepoint_h)
    cutoff = value.cutoff
    in_use = _WITH_CUTOFF if cutoff is not None or _thresh_on_col(ctx) else _ALL_CELLS
    for name in ("on_cutoffs", "spot_cutoffs", "spot_cutoffs_3d"):
        if name != value.cut_by and params.cells is not None and getattr(params.cells, name):
            raise Refused(f"{name} changes nothing in a test of {value.column}: " + (
                f"{value.cut_by} says which of its cells are ON." if value.cut_by else "it has no ON cutoff."))
    if params.statistic not in in_use:
        give = f"Give one in cells as {value.cut_by}, or ask" if value.cut_by else "Ask"
        raise Refused(f"{params.statistic} needs a cutoff that says when a cell is ON, and this dataset has none saved for "
                      f"{params.channel}. {give} for another statistic. "
                      f"Available: {', '.join(in_use)}.", list(in_use))
    if is_class_ratio_column(value.column) and params.statistic != "mean":
        raise Refused(f"{value.words} is one number for each {params.replicate_unit}, so statistic changes nothing. Leave it out.")
    statistic, label = in_use[params.statistic]
    return _Settings(test=params.test, parametric=_test_spec(params.test)["parametric"], statistic=statistic, label=label,
                     val_col=value.column, value=value, cutoff=-math.inf if cutoff is None else cutoff, timepoint=timepoint,
                     use_fov=params.replicate_unit == "field")


# ── the samples ──────────────────────────────────────────────────────────────
def _group(ctx, group: BarGroup, settings: _Settings) -> dict:
    """One group as the test sees it: its samples, where each came from, and what gave none."""
    replicates, none, seen = [], [], set()
    for rep, value in _replicates(ctx, group, settings.timepoint, val_col=settings.val_col, threshold=settings.cutoff,
                                  statistic=settings.statistic, use_fov=settings.use_fov):
        source = _source(rep.well, rep.fov, settings)
        seen.add((rep.well, rep.fov))
        if value is None:
            none.append({**source, "why": f"none of its {rep.n_total} counted cells at {timepoint_label(settings.timepoint)} is ON"})
            continue
        row = {**source, "value": value, "cells": rep.n_total}
        if _on_applies(ctx, settings):
            row["cells_on"] = rep.n_above
        replicates.append(row)
    for well in group.wells:
        none += _silent(ctx, well, seen, settings)
    values = [r["value"] for r in replicates]
    return {"name": group.name, "wells": group.wells, "n": len(values),
            "mean": sum(values) / len(values) if values else None,
            "spread": _pystats.stdev(values) if len(values) > 1 else None,
            "replicates": replicates, "without_a_value": none}


def _on_applies(ctx, settings: _Settings) -> bool:
    return math.isfinite(settings.cutoff) or _thresh_on_col(ctx) is not None


def _source(well: str, fov: str, settings: _Settings) -> dict:
    return {"well": well, "field": fov or None} if settings.use_fov else {"well": well}


def _silent(ctx, well: str, seen: set[tuple[str, str]], settings: _Settings) -> list[dict]:
    """The well, or each field of it, that has no counted cell at the timepoint, with the reason."""
    if (well, "") in seen:
        return []
    rows = get_rows(ctx, well)
    fields = fov_text(rows).to_numpy()
    if not settings.use_fov:
        return [{"well": well, "why": _why_silent(ctx, rows, settings)}]
    return [{"well": well, "field": str(f), "why": _why_silent(ctx, rows[fields == f], settings)}
            for f in pd.unique(fields) if (well, str(f)) not in seen]


def _why_silent(ctx, rows: pd.DataFrame, settings: _Settings) -> str:
    at = f"at {timepoint_label(settings.timepoint)}"
    here = rows[tp_close_mask(pd.to_numeric(rows["timepoint_hours"], errors="coerce"), settings.timepoint)]
    if here.empty:
        return f"no cell was measured {at}"
    channel = settings.value.channel
    if not np.isfinite(resolve_value_series(here, settings.val_col, ctx.state.channel.ratio_index)).any():
        return f"its {len(here)} cells {at} have no {channel} value"
    return f"the gates and filters in force leave out all of its {len(here)} cells {at}"


def _refuse_too_few(stated: list[dict], settings: _Settings) -> None:
    if all(g["n"] >= 2 for g in stated):
        return
    counts = ", ".join(f"{g['name']!r} n = {g['n']}" for g in stated)
    every = (f" {_sentence(_pages_own(settings.value))} Ask for mean_all to use every counted cell."
             if settings.value.fixed and settings.statistic != "mean_all" else "")
    none = [f"{' field '.join(str(v) for k, v in row.items() if k != 'why' and v)}: {row['why']}"
            for g in stated for row in g["without_a_value"]]
    more = f"; and {len(none) - MAX_REASONS} more" if len(none) > MAX_REASONS else ""
    said = f" No value from {'; '.join(none[:MAX_REASONS])}{more}." if none else ""
    raise Refused(f"Every group needs at least 2 replicates, and with {settings.unit}s as replicates they have: {counts}."
                  f"{said}{every}")


# ── the answer ───────────────────────────────────────────────────────────────
def _pages_own(value: Value) -> str:
    return (f"the Statistics page tests a ratio on the cells where it is above {value.cutoff:g}, a fixed number and not a cutoff of "
            "either channel")


def _sentence(words: str) -> str:
    return f"{words[0].upper()}{words[1:]}."


def _cutoff(ctx, settings: _Settings) -> dict:
    """When a cell counts as ON, in number and words."""
    if _thresh_on_col(ctx):
        gating = ctx.state.cell_gating
        names = [str(g.get("name") or "") for g in _selected_gates(gating, gating.thresh_choices)]
        return {"on_above": None, "on_inside_gates": names,
                "is": f"A cell is ON when it lies inside a scatter gate: {', '.join(names)}."}
    if math.isfinite(settings.cutoff):
        said = f"A cell is ON when its {settings.value.words} is above {settings.cutoff:g}."
        if settings.value.fixed:
            said = f"{said} {_sentence(_pages_own(settings.value))}"
            if (own := own_cutoff(ctx, settings.value.channel)) is not None:
                said += f" The cutoff that Cell Gating has saved for this ratio, {own:g}, is not used here."
        return {"on_above": settings.cutoff, "is": said}
    channel, by = settings.value.words, settings.value.cut_by
    if not by:
        return {"on_above": None, "is": f"{channel} has no ON cutoff: every counted cell is used."}
    if (own := asked(ctx)) is not None and any(c["rule"] == by for c in own.changes):
        return {"on_above": None, "is": f"No ON cutoff was applied for {channel}: every counted cell is used."}
    none = f"This dataset has no cutoff of its own for {channel}, so none was applied: every counted cell is used."
    if by != "on_cutoffs":
        return {"on_above": None, "is": none}
    return {"on_above": None, "is": f"{none} All-Well's starting cutoff ({starting_cutoff(ctx, settings.value.channel):g}) "
                                    "was not applied either."}


def _value_is(ctx, settings: _Settings) -> str:
    if is_class_ratio_column(settings.val_col):
        return f"{settings.value.words} of each {settings.unit}: its cells of one class divided by those of the other"
    if settings.statistic == "fraction":
        return f"the fraction of each {settings.unit}'s counted cells that are ON"
    cells = "ON cells" if _on_applies(ctx, settings) else "counted cells"
    return f"the {'median' if settings.statistic == 'median' else 'mean'} {settings.value.words} of each {settings.unit}'s {cells}"


def _comparison(result, p_adjusted: float | None, effect, samples: dict[str, list[float]]) -> dict:
    a, b, name, statistic, p, why = result
    row = {"a": a, "b": b, "statistic_name": name, "statistic": statistic, "p": p, "p_adjusted": p_adjusted,
           "in_words": "   ".join(filter(None, (p_phrase(p), p_phrase(p_adjusted, adjusted=True)))),
           "effect_size": {"name": "Hedges' g", "value": effect.g},
           "difference_of_means": {"is": "a minus b", "value": effect.diff, "low": effect.lo, "high": effect.hi,
                                   "interval": f"{effect.level:g}% {_INTERVALS.get(effect.method, 'interval')}"},
           "direction": _direction(a, b, samples)}
    if p is None:
        row["not_computed"] = why
    elif math.isinf(statistic):
        row["statistic_note"] = f"{name} is infinite: each group holds one constant value, and they differ."
    if effect.g is None:
        row["effect_size"]["not_computed"] = effect.g_undefined or effect.undefined
    return row


def _direction(a: str, b: str, samples: dict[str, list[float]]) -> str:
    mean_a, mean_b = (sum(samples[g]) / len(samples[g]) for g in (a, b))
    if mean_a == mean_b:
        return f"the means of {a} and {b} are equal"
    high, low = (a, b) if mean_a > mean_b else (b, a)
    return f"the mean of {high} is higher than that of {low}"


def _adjustment(adjusted: dict, results: list) -> dict:
    if adjusted:
        return {"applied": True, "method": "Benjamini-Hochberg (false discovery rate)", "p_values": len(adjusted)}
    computed = sum(r[4] is not None for r in results)
    return {"applied": False, "method": None,
            "why": f"No adjustment was applied: {computed} of {len(results)} comparisons gave a p-value, and an adjustment "
                   "needs two."}


def _overall(samples, settings: _Settings) -> dict | None:
    """Whether anything differs among three or more groups, which the Statistics page states above the pairs."""
    if len(samples) < 3:
        return None
    got = _omnibus(samples, parametric=settings.parametric)
    row = {"test": got.name or None, "statistic_name": got.stat_name or None, "statistic": got.stat, "p": got.p,
           "df_between": got.df_between, "df_within": got.df_within}
    return {**row, "not_computed": got.undefined} if got.undefined else row


def _notes(ctx, settings: _Settings) -> list[str]:
    """What a reader must know before quoting the numbers."""
    out = [FIELDS_ARE_NOT_SAMPLES] if settings.use_fov else []
    if not _gates(ctx) and asked(ctx) is None:
        unused = _unused_gates(ctx)
        out.append(f"No gates were applied. {_not_used_in_words(unused)}" if unused else NO_GATES)
    if is_nanowell_run(ctx.state.dataset.pipeline_info):
        out.append(NOT_BY_NANOWELL)
    return out + _notices(ctx.state.dataset)
