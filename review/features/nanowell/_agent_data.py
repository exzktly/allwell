"""The nanowells an agent's figure or test is of: read, filtered by the rules in force, and counted.

**The rules.** The nanowells are those of the page's own *Subset*, as it is saved with the dataset. A dataset with none
saved opens on All-Well's base rules (``subset_compute.DEFAULT``: ring at most 21, more than 5 starting cells). The request's
conditions are added to it, each set judged on its own and then combined, so nothing in one can let a nanowell in that
another leaves out: an "any of these" subset joined to the rest as one list would. Only the request can lift the base rules
where they are in force, and the answer, its first warning and the figure then say so.

**Nothing of the page is written or waited for.** The tables are read here, on the calling thread, by the calls the
page's own load makes, and handed to the page's draw function with every setting as an argument. A request has a copy of the
page as the dataset has it saved (``_agent_page``). What the request names is put on it, and what that page then holds is
what is handed over (:attr:`Plate.params`). So there is no setting to put back and no earlier result to mistake for this one.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field, replace
from pathlib import Path

import pandas as pd

from agent.protocol import NanowellCondition, NanowellRules, Refused, need
from domain.image_identity import normalize_fov
from domain.tp_match import tp_close
from review.core.lazy import lazy_names
from review.domain import nanowell_rim_focus as rim
from review.domain.qc_params import is_nanowell_run
from review.domain.time_rescale import TimeRescale, rescale_for, stated, why_not_a_filename_hour
from util.timepoint import hours_label, parse_hours

from . import _agent_look as look
from . import _agent_page as ap
from . import cell_gate_compute as cg
from . import controller as nwc
from . import distribution_compute as dc
from . import moving_compute as mvc
from . import subset_compute as ss
from . import statistics_compute as sc
from .collect import is_volume, load_nanowell_data, nanowell_dir, nanowell_wells
from .series_compute import baseline_at, baseline_timepoint

#: What every answer to an agent checks and states alike. The Agent feature is removable, so it is reached when called.
_check_dpi, _check_groups = lazy_names("review.features.agent._draw_params", "check_dpi", "_check_groups")
_gates, _notices, _quality_filters = lazy_names("review.features.agent.describe", "_gates", "_notices", "_quality_filters")

#: ``{what a request compares: the page's unit}``, by what the page's *Compare* list calls the samples.
UNITS = {"groups": sc.WELLS, "wells": sc.NANOWELLS}
#: The request's words for a condition's timepoint, as ``subset_compute.ATS`` keys.
_AT = {"first": "baseline"}
LIFTED = ("The base rules were LIFTED because the request said so: nanowells at every ring and with any number of starting "
          "cells are used.")


@dataclass
class RuleSet:
    """One set of conditions, and where it came from."""

    source: str
    subset: object
    name: str | None = None


@dataclass
class Plate:
    """The nanowells of the request's wells, and which of them are used."""

    data: object
    gate: object
    groups: dict[str, list[str]]
    #: ``series_compute.site_metrics`` of every nanowell of the wells.
    metrics: pd.DataFrame
    #: Those that pass every rule but the page's Subset, which the page's draw function applies itself.
    added: pd.DataFrame
    #: Those that pass every rule: what a figure or test must turn out to be of.
    kept: pd.DataFrame
    #: The page's Subset in force: the dataset's own, or no conditions where the request lifted the base rules.
    base: object
    #: What the request adds to it.
    rules: list[RuleSet]
    baseline: str
    first_h: float | None
    sizes: object
    #: One row per nanowell: ``well`` and its ``verdict``, 1 kept, 0 left out, NaN no value for a rule.
    verdicts: pd.DataFrame
    #: The correction of the dataset's hours in force (``time_rescale``).
    rescale: TimeRescale
    #: The rim focus rule the metrics were made under.
    focus: object
    #: The request's own page, and its settings as they were put on it.
    page: ap.AskedPage
    force: ap.InForce
    #: The request with every field it did not name as the page has it.
    params: object
    notes: list[str] = field(default_factory=list)

    @property
    def asked(self) -> object:
        """What the request's page holds (``state.NanowellState``)."""
        return self.page.st

    @property
    def own(self) -> RuleSet | None:
        """The dataset's own Subset where it is another than the base rules All-Well starts with."""
        return own_subset(self.page)

    @property
    def lifted(self) -> bool:
        return self.own is None and not self.base.is_active()

    @property
    def wells(self) -> list[str]:
        return [w for wells in self.groups.values() for w in wells]


@dataclass
class Tables:
    """What was read for one request, for each time its figure is made: with its settings, and with one of them left out."""

    data: object = None
    #: The groups the page shows, once a request has named none, and the selected wells that have no table.
    shown: dict = field(default_factory=dict)
    without: list[str] = field(default_factory=list)
    gates: dict = field(default_factory=dict)
    metrics: dict = field(default_factory=dict)


# ── reading ──────────────────────────────────────────────────────────────────
def read_plate(ctx, params, view: str = "distribution", tables: Tables | None = None) -> Plate:
    """The nanowells of ``params.groups``, or of the groups the page shows, under the rules and settings in force, or
    :class:`Refused`."""
    _check_dpi(params.dpi)
    tables = tables or Tables()
    if params.groups:
        groups = _groups(ctx, params.groups)
    else:
        need_nanowell_run(ctx)
        groups = tables.shown = tables.shown or pages_groups(ctx, view, tables)
    plate = judged(ctx, params, groups, view, tables)
    _need_nanowells(plate, plate.kept, "that passes the rules")
    if tables.without:
        plate.notes.append(f"Selected without a nanowell table, so not in the result: {', '.join(tables.without)}.")
    return plate


def pages_groups(ctx, view: str, tables: Tables) -> dict[str, list[str]]:
    """The groups the page shows when a person opens the dataset, or :class:`Refused` in the page's words for none."""
    page = ap.AskedPage(ctx, ap.saved_state(ctx, None, None, view), view)
    folder = nanowell_dir(Path(ctx.state.dataset.data_dir))
    have = set() if folder is None else set(nanowell_wells(folder))
    active = nwc.active_wells(page)
    tables.without = [w for w in active if w not in have]
    wells = [w for w in active if w in have]
    page.st.data = tables.data = read_tables(ctx, wells or sorted(have & set(ctx.state.dataset.well_paths)))
    groups = nwc.replicate_groups(page, wells) if wells else {}
    if groups and nwc.page_groups(page):
        return groups
    why = nwc.nanowell_empty_reason(page)
    raise Refused(f"No groups were named, and the Nanowells page of this dataset shows none. {why.title} {why.hint}")


def judged(ctx, params, groups: dict[str, list[str]], view: str = "distribution", tables: Tables | None = None) -> Plate:
    """Every nanowell of *groups* with what the rules in force decide about it, whether or not any passes."""
    tables = tables or Tables()
    if tables.data is None:
        tables.data = read_tables(ctx, [w for members in groups.values() for w in members])
    data = tables.data
    rescale = rescale_for(ctx.state.plot)
    page = ap.AskedPage(ctx, ap.saved_state(ctx, data, groups, view), view)
    named = _put(page, ctx, params, rescale)
    force = ap.InForce.put(page, getattr(params, "settings", {}), named)
    page.names_groups = bool(getattr(params, "groups", True))
    groups = _groups_left(page, groups, page.names_groups)
    params = _filled(page, params)
    baseline, focus = page.st.baseline, nwc.focus_rule(page)
    first = baseline_timepoint(baseline)
    sizes = nwc.size_rule(ctx)
    base, rules = _rules(page, params.rules, data, sizes)
    # A rule on a gate drawn on nanowell metrics judges a nanowell on the counts that gate itself was judged on.
    gated = any(ss.is_gate(c.field) for subset in (base, *(rule.subset for rule in rules)) for c in subset.conditions)
    if not tables.gates:
        tables.gates = {"gate": nwc.gate_tally(ctx, data, sizes=sizes),
                        "ungated": nwc.gate_tally(ctx, data, scatter_gates=False, sizes=sizes) if gated else None}
    gate = tables.gates["gate"]
    key = (baseline, focus.key())
    if key not in tables.metrics:
        tables.metrics[key] = nwc._metrics_of(data, baseline, gate, focus, tables.gates["ungated"])
    metrics = tables.metrics[key]
    wells = [w for members in groups.values() for w in members]
    metrics = metrics[metrics["well"].isin(wells)]
    passes = pd.concat([ss.decisions(metrics, rule.subset, data) for rule in rules] or [pd.Series(1.0, index=metrics.index)],
                       axis=1)
    verdict = ss.combined(pd.concat([passes, ss.decisions(metrics, base, data)], axis=1))
    sites = metrics[ss.SITE_KEY].assign(verdict=verdict).drop_duplicates(ss.SITE_KEY)
    plate = Plate(data=data, gate=gate, groups=groups, metrics=metrics, added=metrics[ss.combined(passes) == 1],
                  kept=metrics[verdict == 1], base=base, rules=rules, baseline=baseline,
                  first_h=None if first is None else hours_of(data, first), sizes=sizes, verdicts=sites,
                  rescale=rescale, focus=focus, page=page, force=force, params=params)
    plate.notes = [n for n in (_rules_note(plate), page.metric_note, _excluded_note(plate), cg.note(gate),
                               rim.note(metrics, focus, wells)) if n]
    return plate


def _put(page: ap.AskedPage, ctx, params, rescale: TimeRescale) -> list[str]:
    """What *params* names on its page, by the page's own setters. Returns the names in ``_agent_page.OWN_IF_NAMED`` it uses.

    What can be set besides depends on these, so they come first. A part of the page that is shown only under another choice
    is reached by that choice: naming a timepoint for the Distribution view chooses *Along x: Wells*, and naming a direction
    or a variable to stratify by chooses the Rare responders test."""
    st, data, named = page.st, page.st.data, []
    page.lift_asked = params.rules.lift_base_rules
    if params.first_timepoint_h is not None:
        st.baseline = baseline_at(timepoint_named(data, params.first_timepoint_h, rescale, "first timepoint"))
        named.append("first_timepoint_h")
    if getattr(params, "well", None):
        st.well = params.well
    if hasattr(params, "metric"):
        _put_metric(ctx, page, params, rescale)
    if hasattr(params, "axis"):
        st.axis = params.axis or ("wells" if params.timepoint_h is not None or st.metric in dc.PER_NANOWELL else st.axis)
        st.dist_style = params.style or st.dist_style
        if params.responding_above is not None:
            st.thresholds[nwc.drawn_metric_column(page)] = params.responding_above
            named.append("responding_above")
    if hasattr(params, "test"):
        _put_test(page, params)
    if page.about in look.PICTURES:
        look.put_on(page, ctx, params)
    return named


def metric_named(ctx, asked: str, volume) -> str:
    """The page's metric *asked* is, by its key or by the name the page gives it, which holds the person's own names for their size
    classes: "T cells count fold change". A name that is neither is refused with both of each."""
    names = dc.metric_labels(nwc.size_rule(ctx), volume)
    if asked in names:
        return asked
    found = [key for key, label in names.items() if _plain(label) == _plain(asked)]
    if len(found) == 1:
        return found[0]
    raise Refused(f"Unknown nanowell metric {asked!r}. Available: "
                  f"{', '.join(f'{key} ({label})' for key, label in names.items())}.", list(names))


def _plain(name: str) -> str:
    return " ".join(re.findall(r"\w+", name.casefold()))


def _put_metric(ctx, page: ap.AskedPage, params, rescale: TimeRescale) -> None:
    st, data = page.st, page.st.data
    if params.metric is None:
        st.metric, _channel, page.metric_note = nwc.resolve_metric(
            st.view, st.metric, nwc.page_channel_name(page), data.channels, is_volume(data))
    else:
        st.metric = metric_named(ctx, params.metric, is_volume(data))
    st.channel = measured_channel(page, params) or st.channel
    if params.timepoint_h is not None:
        st.timepoint = timepoint_named(data, params.timepoint_h, rescale)


def _put_test(page: ap.AskedPage, params) -> None:
    st = page.st
    if params.control is not None:
        nwc.set_control(page, params.control)
    if (test := params.test or ("rare" if params.direction or params.stratify_by else None)) is not None:
        nwc.set_stats_test(page, test)          # which takes a group named as a control for one where none is chosen
    st.stats_unit = UNITS.get(params.compare, st.stats_unit)
    st.rare_direction = params.direction or st.rare_direction


def _filled(page: ap.AskedPage, params):
    """*params* with each field it leaves out as the page has it."""
    st = page.st
    if not hasattr(params, "metric"):
        return params
    column = nwc.drawn_metric_column(page)
    every = {"metric": st.metric, "channel": measured_channel(page, params), "axis": st.axis, "style": st.dist_style,
             "responding_above": st.thresholds.get(column), "test": st.stats_test, "control": st.control,
             "compare": next(word for word, unit in UNITS.items() if unit == st.stats_unit), "direction": st.rare_direction}
    return replace(params, **{name: value for name, value in every.items() if hasattr(params, name)})


def _groups_left(page: ap.AskedPage, groups: dict[str, list[str]], named: bool) -> dict[str, list[str]]:
    """*groups* without the wells excluded on the page, in the order they came. One *named* in the request that has none
    left is refused; one of the page's own is not shown there either."""
    left = nwc.page_groups(page)
    if (gone := [name for name in groups if name not in left]) and named:
        raise Refused(f"Every well of {', '.join(map(repr, gone))} is excluded on the Nanowells page (excluded_wells). Leave the "
                      "group out, or give excluded_wells in settings.")
    return left


def _excluded_note(plate: Plate) -> str:
    given = plate.page.st.given_groups
    wells = [w for w in plate.asked.excluded_wells if any(w in of for of in given.values())]
    how = "as asked" if "excluded_wells" in plate.force.given else "as saved on the Nanowells page"
    return f"Excluded, {how}: {', '.join(wells)}." if wells else ""


def _need_nanowells(plate: Plate, rows: pd.DataFrame, which: str) -> None:
    """Refuse a group of the request with no nanowell in *rows*, and note a well with none: the page draws neither and says
    nothing. A group of the page's own that has none is left out with its wells, unless nothing is left."""
    have, without = set(rows["well"]), plate.wells
    empty = [name for name, wells in plate.groups.items() if not have & set(wells)]
    if empty and (plate.page.names_groups or len(empty) == len(plate.groups)):
        raise Refused(f"Group {empty[0]!r} has no nanowell {which}. {_all_rules_text(plate)}")
    plate.groups = {name: wells for name, wells in plate.groups.items() if name not in empty}
    without = [w for w in without if w not in have]
    note = f"No nanowell {which} in {', '.join(without)}, so {'it is' if len(without) == 1 else 'they are'} not in the result."
    if without and note not in plate.notes:
        plate.notes.append(note)


def need_nanowell_run(ctx, instead: str = "draw_plot and compare_groups") -> None:
    if not is_nanowell_run(ctx.state.dataset.pipeline_info):
        raise Refused(f"This dataset has no nanowells: it was not measured as a nanowell plate. Use {instead} for it.")


def _groups(ctx, asked) -> dict[str, list[str]]:
    need_nanowell_run(ctx)
    if not asked:
        raise Refused("Name at least one group of wells.")
    _check_groups(asked)
    held: dict[str, str] = {}
    for group in asked:
        for well in group.wells:
            need(well, sorted(ctx.state.dataset.well_paths), f"well in group {group.name!r}")
            if well in held:
                raise Refused(f"{well} is in two groups, {held[well]!r} and {group.name!r}. A well can be in one.")
            held[well] = group.name
    return {g.name: list(g.wells) for g in asked}


def read_tables(ctx, wells: list[str]):
    try:
        data = load_nanowell_data(Path(ctx.state.dataset.data_dir), wells=sorted(wells))
    except ValueError as exc:       # a layout this version cannot read
        raise Refused(f"The nanowell tables could not be read: {exc}") from exc
    if data is None:
        raise Refused("This dataset has no nanowell tables (out/nanowells).")
    without = [w for w in wells if w not in data.available]
    if without:
        raise Refused(f"No nanowell table was made for {', '.join(without)}. Leave them out. Wells with one: "
                      f"{', '.join(data.available) or 'none'}.", list(data.available))
    if data.problems:
        raise Refused(f"Not every nanowell table asked for can be used. {' '.join(data.problems)}")
    return data


# ── timepoints ───────────────────────────────────────────────────────────────
def hours_of(data, timepoint: str) -> float | None:
    """*timepoint* in the hours ``describe_dataset`` lists: what its name says, else when it was recorded."""
    named = parse_hours(timepoint)
    return data.times_h.get(timepoint) if named is None else named


def timepoint_named(data, hours: float, rescale: TimeRescale, what: str = "timepoint") -> str:
    offered = {tp: hours_of(data, tp) for tp in data.timepoints()}
    found = [tp for tp, h in offered.items() if h is not None and tp_close(h, hours)]
    if len(found) > 1:
        raise Refused(f"{hours_label(hours)} is the name of {len(found)} timepoints here ({', '.join(found)}), so it does not "
                      f"say which one the {what} is.")
    if not found:
        if why := why_not_a_filename_hour(hours, _hours(data), rescale):
            raise Refused(why, _hours(data))
        need(hours, [h for h in offered.values() if h is not None], f"{what} in hours")
    return found[0]


def tile_named(owner) -> str | None:
    """The tile a nanowell was measured on as a field's name; ``None`` where no one tile holds it."""
    return normalize_fov(owner) if isinstance(owner, str) and owner else None


def timepoint_said(data, timepoint: str) -> dict:
    return {"h": hours_of(data, timepoint), "name": timepoint, "recorded_h": data.times_h.get(timepoint)}


def first_said(plate: Plate) -> dict:
    """The first timepoint as it was used, and who chose it."""
    named = baseline_timepoint(plate.baseline)
    if named is not None:
        asked = getattr(plate.params, "first_timepoint_h", None) is not None or "baseline" in plate.force.given
        return {**timepoint_said(plate.data, named),
                "is": "the first timepoint asked for" if asked else "the Baseline saved on the Nanowells page"}
    if words := ap.baseline_words(plate.baseline):
        return {"h": None, "name": None, "is": words}
    earliest = {w: (plate.data.timepoints(w) or [None])[0] for w in plate.wells}
    if len(set(earliest.values())) == 1 and None not in earliest.values():
        return {**timepoint_said(plate.data, next(iter(earliest.values()))), "is": "the earliest timepoint of every well"}
    return {"h": None, "name": None, "is": "each well's own earliest timepoint, which differs between these wells",
            "by_well": {w: hours_of(plate.data, tp) if tp else None for w, tp in earliest.items()}}


# ── metric and channel ───────────────────────────────────────────────────────
def measured_channel(page: ap.AskedPage, params) -> str | None:
    """The channel of the page's metric as the tables spell it: the request's, else the page's. ``None`` for a metric that has
    none. The page would take another channel than one the plate lacks; here that is refused."""
    metric, data = page.st.metric, page.st.data
    need(metric, dc.available_metrics(data), "nanowell metric")
    if not dc.METRICS[metric][1]:
        if params.channel is not None:
            raise Refused(f"{metric} has no channel, so channel does not apply to it.")
        return None
    if params.channel is None and (own := nwc.page_channel(page)) is not None:
        return own
    channel = dc.match_channel(params.channel or "", data.channels)
    if channel is None:
        need(params.channel, data.channels, "channel with nanowell measurements")
    return channel


def check_metric(plate: Plate, asked) -> tuple[str | None, str | None]:
    """``(channel, timepoint)`` of what is drawn: the timepoint the request names, else the page's. *asked* is the request as
    it came. A timepoint the metric has no use for is refused, because the page does not show the control there."""
    params, data = plate.params, plate.data
    metric, channel = params.metric, params.channel
    along_time = getattr(params, "axis", "wells") == "time"
    if metric in dc.PER_NANOWELL:
        if params.timepoint_h is not None or getattr(asked, "axis", None) == "time":
            what = 'axis "time"' if along_time else "timepoint_h"
            raise Refused(f"{metric} is one value per nanowell, not one per timepoint, so {what} does not apply to it.")
        return channel, None
    if along_time:
        if params.timepoint_h is not None:
            raise Refused('With axis "time" every timepoint is drawn, so timepoint_h does not apply.')
        return channel, None
    timepoint = nwc.shown_timepoint(plate.page)[1]
    if metric in dc.BASELINE_METRICS and timepoint == (first := first_said(plate))["name"]:
        plate.notes.append(f"{said_of(data, timepoint)} is {first['is']}, which {metric} is measured from, so it says nothing "
                           "there. A later timepoint does.")
    _need_nanowells(plate, plate.kept[plate.kept["timepoint"] == timepoint], f"that passes the rules at {said_of(data, timepoint)}")
    return channel, timepoint


def said_of(data, timepoint: str) -> str:
    """*timepoint* in hours, or by its name where that says none."""
    hours = hours_of(data, timepoint)
    return timepoint if hours is None else hours_label(hours)


def _hours(data) -> list[float]:
    return [h for h in map(lambda tp: hours_of(data, tp), data.timepoints()) if h is not None]


# ── the rules ────────────────────────────────────────────────────────────────
def own_subset(page: ap.AskedPage) -> RuleSet | None:
    """The dataset's own Subset, ``None`` where it is the base rules All-Well starts with. One with no conditions is the
    page's *All nanowells*."""
    st = page.st
    own = nwc.page_subset(page, st)
    return None if own == ss.DEFAULT else RuleSet("dataset", own, ss.saved_name_of(st.saved_subsets, st.subset) or None)


def _rules(page: ap.AskedPage, asked: NanowellRules, data, sizes) -> tuple[object, list[RuleSet]]:
    """The page's Subset in force, and what the request adds to it."""
    ctx, st, rules = page, page.st, []
    own = own_subset(page)
    for name in asked.saved:
        need(name, sorted(st.saved_subsets), "saved subset in rules.saved")
        if asked.saved.count(name) > 1:
            raise Refused(f"rules.saved names {name!r} twice.")
        rules.append(RuleSet("saved", st.saved_subsets[name], name))
    if asked.conditions:
        gates = ctx.state.cell_gating.scatter_gates or []
        names = [name for name, _box in ss.nanowell_gates(gates)]
        conditions = tuple(_condition(c, f"rules.conditions[{i}]", data, names, sizes, rescale_for(ctx.state.plot)) for i, c in enumerate(asked.conditions))
        try:
            subset = ss.Subset(conditions, asked.match).validated()
        except ValueError as exc:
            raise Refused(f"rules: {exc}.") from exc
        rules.append(RuleSet("request", ss.bind_gates(subset, gates)))
    elif asked.match != "all":
        raise Refused("rules.match says how conditions combine, and there are none.")
    if own is not None:
        return own.subset, rules
    return (ss.Subset() if asked.lift_base_rules else ss.DEFAULT), rules


def _condition(c: NanowellCondition, where: str, data, gates: list[str], sizes, rescale: TimeRescale):
    """*c* as the page's own condition. A part the field does not use is refused: the page drops it without a word."""
    need(c.field, [f for f, _l, _g in ss.field_choices(data.channels, gates=bool(gates), sizes=sizes, volume=is_volume(data))],
         f"field in {where}")
    need(c.op, ss.ops_for(c.field), f"op for {c.field} in {where}")
    listed = ss.is_category(c.field) or ss.is_gate(c.field)
    uses = {"a": not listed and not ss.is_flag(c.field), "b": c.op in ("between", "outside"), "values": listed,
            "at": ss.per_timepoint(c.field), "at_timepoint_h": ss.per_timepoint(c.field)}
    given = {"a": c.a is not None, "b": c.b is not None, "values": bool(c.values), "at": c.at is not None,
             "at_timepoint_h": c.at_timepoint_h is not None}
    extra = [k for k in uses if given[k] and not uses[k]]
    if extra:
        raise Refused(f"{where}: {c.field} {c.op} does not use {', '.join(extra)}.")
    short = [k for k in ("a", "b", "values") if uses[k] and not given[k]]
    if short:
        raise Refused(f"{where}: {c.field} {c.op} needs {', '.join(short)}.")
    if given["at"] and given["at_timepoint_h"]:
        raise Refused(f"{where}: give at or at_timepoint_h, not both.")
    if listed:
        choices = {ss.GATE: gates, ss.IDENTITY: list(ss.IDENTITY_VERDICTS)}.get(
            c.field, sorted({str(v) for v in data.sites[ss.TILE].dropna()} if ss.TILE in data.sites else set()))
        for value in c.values:
            need(value, choices, f"value for {c.field} in {where}")
    at = _AT.get(c.at, c.at) or ""
    if given["at_timepoint_h"]:
        at = ss.TP_PREFIX + timepoint_named(data, c.at_timepoint_h, rescale, f"timepoint in {where}")
    try:
        return ss.Condition(c.field, c.op, c.a, c.b, at, tuple(c.values)).validated()
    except ValueError as exc:
        raise Refused(f"{where}: {exc}.") from exc


def _texts(plate: Plate, subset) -> list[str]:
    return [plate.sizes.name(c.text()) for c in subset.conditions]


def judgement(plate: Plate, rows: pd.DataFrame) -> dict:
    """What each set of rules says of the one nanowell *rows* is of, and which conditions it fails or has no value for. The
    base rules are answered for also when they were lifted, and are ``None`` where the dataset has a Subset of its own."""
    def of(subset) -> dict:
        each = {plate.sizes.name(c.text()): ss.decisions(rows, ss.Subset((c,)), plate.data).iloc[0] for c in subset.conditions}
        return {"passes": _yes_no(ss.decisions(rows, subset, plate.data).iloc[0]),
                "fails": [text for text, verdict in each.items() if verdict == 0],
                "no_value_for": [text for text, verdict in each.items() if pd.isna(verdict)]}

    v = plate.verdicts
    mine = (v["well"] == rows["well"].iloc[0]) & (v["nw_q"] == rows["nw_q"].iloc[0]) & (v["nw_r"] == rows["nw_r"].iloc[0])
    own = plate.own
    return {"passes_every_rule": _yes_no(v.loc[mine, "verdict"].iloc[0]), "base": of(ss.DEFAULT) if own is None else None,
            **({"dataset": of(own.subset)} if own is not None else {}),
            **{rule.source: of(rule.subset) for rule in plate.rules if rule.source != "saved"},
            **({"saved": saved} if (saved := {rule.name: of(rule.subset) for rule in plate.rules if rule.source == "saved"}) else {})}


def _yes_no(verdict: float) -> bool | None:
    """``None``: a rule has no value to judge by, so the nanowell is not used either."""
    return None if pd.isna(verdict) else bool(verdict)


def _joined(plate: Plate, subset) -> str:
    return (" and " if subset.match == "all" else " or ").join(_texts(plate, subset))


ALL_NANOWELLS = "All nanowells, the Subset saved with this dataset"


def _all_rules_text(plate: Plate) -> str:
    if plate.own is not None:
        said = [f"The dataset's own Subset: {_joined(plate, plate.base)}." if plate.base.is_active() else f"{ALL_NANOWELLS}."]
    else:
        said = [LIFTED if plate.lifted else f"Base rules: {_joined(plate, plate.base)}."]
    said += [f"By {_whose(rule)}: {_joined(plate, rule.subset)}." for rule in plate.rules]
    return " ".join(said)


def _whose(rule: RuleSet) -> str:
    return f"the saved subset {rule.name!r}" if rule.source == "saved" else f"the {rule.source}'s rule"


def _rules_note(plate: Plate) -> str:
    """The figure's sentence about what the request added to the page's Subset, or that it lifted the base rules."""
    said = [LIFTED] if plate.lifted else []
    if plate.page.lift_asked and not plate.lifted:
        said.append("There were no base rules to lift: this dataset has a Subset of its own, which was used.")
    if plate.rules:
        total, kept = len(plate.verdicts), int((plate.verdicts["verdict"] == 1).sum())
        also = "; ".join(f"{_joined(plate, r.subset)} ({_whose(r)})" for r in plate.rules)
        said.append(f"Kept only if also: {also}. In all, {kept:,} of {total:,} nanowells are used.")
    return " ".join(said)


def subset_label(plate: Plate) -> str:
    """The line at the figure's top left: every rule the nanowells passed."""
    own = "Base rules lifted on request" if plate.lifted else nwc.page_subset_label(plate.asked)
    return "; also ".join(filter(None, [own, *(_joined(plate, rule.subset) for rule in plate.rules)]))


def rules_said(plate: Plate) -> dict:
    """Every rule in force, in the app's words."""
    def said(rule: RuleSet | None) -> dict | None:
        if rule is None:
            return None
        return {"conditions": _texts(plate, rule.subset), "match": rule.subset.match,
                **({"name": rule.name} if rule.source != "request" else {})}

    by = {rule.source: rule for rule in plate.rules}
    own = plate.own
    return {"is": "A nanowell is used only if it passes the Subset of the dataset's Nanowells page and the request's rules. "
                  "The base rules are the Subset of a dataset with none of its own.",
            "first_timepoint": first_said(plate),
            "base": {"applied": own is None and not plate.lifted, "lifted": plate.lifted, "conditions": _texts(plate, ss.DEFAULT)},
            "dataset": said(own) if own is None or own.subset.is_active() else {**said(own), "name": "All nanowells"}, "request": said(by.get("request")),
            "saved": [said(rule) for rule in plate.rules if rule.source == "saved"]}


# ── counting ─────────────────────────────────────────────────────────────────
def nanowells_said(plate: Plate) -> list[dict]:
    """Per group and well: how many nanowells the rules kept, left out, and could not judge for want of a value."""
    def counted(wells: list[str]) -> dict:
        v = plate.verdicts.loc[plate.verdicts["well"].isin(wells), "verdict"]
        return {"nanowells": len(v), "kept": int((v == 1).sum()), "left_out": int((v == 0).sum()),
                "no_value_for_a_rule": int(v.isna().sum())}

    return [{"group": name, **counted(wells), "wells": [{"well": w, **counted([w])} for w in wells]}
            for name, wells in plate.groups.items()]


# ── what every answer states ──────────────────────────────────────────────────
def time_correction(plate: Plate) -> dict | None:
    """Both hours of each timepoint, where the dataset's Interval and Offset correct those of the file names."""
    return stated(_hours(plate.data), plate.rescale)


def common(ctx, plate: Plate) -> dict:
    """What both answers state about the nanowells and settings behind them."""
    return {"time_correction": time_correction(plate),
            "rules": rules_said(plate), "nanowells": nanowells_said(plate),
            "gates": _gates(ctx), "quality_filters": _quality_filters(ctx),
            "settings_in_force": plate.force.said(),
            "notes": [*plate.notes, *_notices(ctx.state.dataset)]}


def averaging(plate: Plate) -> dict:
    """The keywords that say how a nanowell's value is taken from its values over time, as every view takes them."""
    st = plate.asked
    return {"cohort": st.cohort, "moving": st.moving, "moving_centred": st.moving_centred,
            "baseline_moving": mvc.baseline_window_for(st.moving, st.baseline_moving, plate.baseline, st.moving_centred)}


def draw_arguments(plate: Plate, channel: str | None, timepoint: str | None) -> dict:
    """The keywords of ``controller.draw_view`` that say which nanowells and values are drawn, and how they are named."""
    st, page = plate.asked, plate.page
    return {"subset_label": subset_label(plate), "subset": plate.base, "groups": plate.groups, "metric": plate.params.metric,
            "channel": channel, "timepoint": timepoint or "", "baseline": plate.baseline, **averaging(plate),
            "control": st.control, "names": nwc._page_names(page, st.view, st.well), "swarm_spacing": nwc.swarm_spacing_of(page),
            "selected": [tuple(site) for site in st.selected_sites], "well": "", "well_timepoint": "", "gate": plate.gate, "sizes": plate.sizes, "note": " ".join(plate.notes)}


def page_figure(width: float, height: float):
    """An empty figure in the app's publication colors, which a picture on a page needs."""
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    from matplotlib.figure import Figure

    from ui.theme import CPub

    fig = Figure(figsize=(width, height), facecolor=CPub.bg)
    FigureCanvasAgg(fig)
    return fig


def said_instead(fig) -> str:
    """What the page wrote in place of a figure."""
    return " ".join(" ".join(t.get_text() for t in [*fig.texts, *(t for ax in fig.axes for t in ax.texts)]).split())
