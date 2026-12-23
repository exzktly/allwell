"""The nanowells an agent's figure or test is of: read, filtered by the rules in force, and counted.

**The rules.** The app's own base rules (``subset_compute.DEFAULT``: ring at most 21, more than 5 starting cells) always
apply. The dataset's active subset and the request's conditions are added to them, each judged on its own and then
combined, so nothing in either can let a nanowell in that the base rules leave out: an "any of these" subset joined to
the base rules as one list would. Only the request can lift the base rules, and the answer, its first warning and the
figure then say so.

**Nothing of the page is written or waited for.** The tables are read here, on the calling thread, by the calls the
page's own load makes, and handed to the page's draw function with every setting as an argument. The settings a request
gives are put on a page of its own (``_agent_page``), and what that page then holds is what is handed over. So there is no
setting to put back, no earlier result to mistake for this one, and no choice of a person's in an answer that is not named
in it: :func:`settings_left_out` lists what the page has saved and this did not use.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import pandas as pd

from agent.protocol import NanowellCondition, NanowellRules, Refused, need
from domain.image_identity import normalize_fov
from domain.tp_match import tp_close
from review.core import decoration_specs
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
from .collect import is_volume, load_nanowell_data
from .distribution_style_compute import AUTO
from .series_compute import EARLIEST, baseline_at, baseline_text, baseline_timepoint

#: What every answer to an agent checks and states alike. The Agent feature is removable, so it is reached when called.
_check_dpi, _check_groups = lazy_names("review.features.agent._draw_params", "check_dpi", "_check_groups")
_gates, _notices, _quality_filters = lazy_names("review.features.agent.describe", "_gates", "_notices", "_quality_filters")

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
    #: Those that pass every rule but the base ones, which the page's draw function applies itself.
    added: pd.DataFrame
    #: Those that pass every rule: what a figure or test must turn out to be of.
    kept: pd.DataFrame
    base: object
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
    notes: list[str] = field(default_factory=list)

    @property
    def asked(self) -> object:
        """What the request's page holds (``state.NanowellState``)."""
        return self.page.st

    @property
    def wells(self) -> list[str]:
        return [w for wells in self.groups.values() for w in wells]


@dataclass
class Tables:
    """What was read for one request, for each time its figure is made: with its settings, and with one of them left out."""

    data: object = None
    gates: dict = field(default_factory=dict)
    metrics: dict = field(default_factory=dict)


# ── reading ──────────────────────────────────────────────────────────────────
def read_plate(ctx, params, view: str = "distribution", tables: Tables | None = None) -> Plate:
    """The nanowells of ``params.groups`` under the rules and settings in force, or :class:`Refused`."""
    _check_dpi(params.dpi)
    plate = judged(ctx, params, _groups(ctx, params.groups), view, tables)
    _need_nanowells(plate, plate.kept, "that passes the rules")
    return plate


def judged(ctx, params, groups: dict[str, list[str]], view: str = "distribution", tables: Tables | None = None) -> Plate:
    """Every nanowell of *groups* with what the rules in force decide about it, whether or not any passes."""
    tables = tables or Tables()
    if tables.data is None:
        tables.data = read_tables(ctx, [w for members in groups.values() for w in members])
    data = tables.data
    rescale = rescale_for(ctx.state.plot)
    first = None if params.first_timepoint_h is None else timepoint_named(data, params.first_timepoint_h, rescale, "first timepoint")
    page = _page(ctx, params, data, groups, view, EARLIEST if first is None else baseline_at(first), rescale)
    force = ap.InForce.put(page, getattr(params, "settings", {}), own_baseline=first is not None)
    groups = _groups_left(page, groups)
    baseline, focus = page.st.baseline, nwc.focus_rule(page)
    first = baseline_timepoint(baseline)
    sizes = nwc.size_rule(ctx)
    base, rules = _rules(ctx, params.rules, data, sizes)
    # A rule on a gate drawn on nanowell metrics judges a nanowell on the counts that gate itself was judged on.
    gated = any(ss.is_gate(c.field) for rule in rules for c in rule.subset.conditions)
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
                  rescale=rescale, focus=focus, page=page, force=force)
    plate.notes = [n for n in (_rules_note(plate), _excluded_note(plate), cg.note(gate), rim.note(metrics, focus, wells)) if n]
    return plate


def _page(ctx, params, data, groups, view: str, baseline: str, rescale: TimeRescale) -> ap.AskedPage:
    """The page as All-Well starts it, with the request's own fields on it: what can be set depends on them."""
    metric = getattr(params, "metric", "n")
    chosen = {"metric": metric, "baseline": baseline, "axis": getattr(params, "axis", "wells"),
              "dist_style": getattr(params, "style", AUTO), "control": getattr(params, "control", None) or ""}
    if hasattr(params, "test"):
        chosen["stats_test"] = params.test
    if hasattr(params, "metric"):
        chosen["channel"] = measured_channel(data, params) or ""
        if params.timepoint_h is not None:
            chosen["timepoint"] = timepoint_named(data, params.timepoint_h, rescale)
    if getattr(params, "well", None):
        chosen["well"] = params.well
    page = ap.AskedPage(ctx, ap.fresh_state(data, groups, view, **chosen), view)
    if view in look.PICTURES:
        look.put_on(page, ctx, params)
    return page


def _groups_left(page: ap.AskedPage, groups: dict[str, list[str]]) -> dict[str, list[str]]:
    """*groups* without the wells the request excludes, in the order it named them."""
    left = nwc.page_groups(page)
    if gone := [name for name in groups if name not in left]:
        raise Refused(f"excluded_wells leaves no well of {', '.join(map(repr, gone))}. Leave the group out, or exclude fewer.")
    return left


def _excluded_note(plate: Plate) -> str:
    wells = plate.asked.excluded_wells
    return f"Excluded, as asked: {', '.join(wells)}." if wells else ""


def _need_nanowells(plate: Plate, rows: pd.DataFrame, which: str) -> None:
    """Refuse a group with no nanowell in *rows*, and note a well with none: the page draws neither and says nothing."""
    have = set(rows["well"])
    for name, wells in plate.groups.items():
        if not have & set(wells):
            raise Refused(f"Group {name!r} has no nanowell {which}. {_all_rules_text(plate)}")
    without = [w for w in plate.wells if w not in have]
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
    """The first timepoint as it was used: one, or with none asked for each well's own earliest."""
    named = baseline_timepoint(plate.baseline)
    if named is not None:
        return {**timepoint_said(plate.data, named), "is": "the first timepoint asked for"}
    if words := ap.baseline_words(plate.baseline):
        return {"h": None, "name": None, "is": words}
    earliest = {w: (plate.data.timepoints(w) or [None])[0] for w in plate.wells}
    if len(set(earliest.values())) == 1 and None not in earliest.values():
        return {**timepoint_said(plate.data, next(iter(earliest.values()))), "is": "the earliest timepoint of every well"}
    return {"h": None, "name": None, "is": "each well's own earliest timepoint, which differs between these wells",
            "by_well": {w: hours_of(plate.data, tp) if tp else None for w, tp in earliest.items()}}


# ── metric and channel ───────────────────────────────────────────────────────
def measured_channel(data, params) -> str | None:
    """The request's channel as the tables spell it, or ``None`` for a metric that has none. The page would take another
    channel than one the plate lacks; here that is refused."""
    metric = params.metric
    need(metric, dc.available_metrics(data), "nanowell metric")
    if not dc.METRICS[metric][1]:
        if params.channel is not None:
            raise Refused(f"{metric} has no channel, so channel does not apply to it.")
        return None
    if params.channel is None:
        raise Refused(f"{metric} is measured per channel, so name one. Available: {', '.join(data.channels) or 'none'}.",
                      list(data.channels))
    channel = dc.match_channel(params.channel, data.channels)
    if channel is None:
        need(params.channel, data.channels, "channel with nanowell measurements")
    return channel


def check_metric(plate: Plate, params) -> tuple[str | None, str | None]:
    """``(channel, timepoint)`` for the request's metric. The page would take another timepoint than one the metric has no
    value at; here that is refused."""
    metric, data = params.metric, plate.data
    channel = measured_channel(data, params)
    along_time = getattr(params, "axis", "wells") == "time"
    if metric in dc.PER_NANOWELL:
        if params.timepoint_h is not None or along_time:
            what = 'axis "time"' if along_time else "timepoint_h"
            raise Refused(f"{metric} is one value per nanowell, not one per timepoint, so {what} does not apply to it.")
        return channel, None
    if along_time:
        if params.timepoint_h is not None:
            raise Refused('With axis "time" every timepoint is drawn, so timepoint_h does not apply.')
        return channel, None
    if params.timepoint_h is None:
        raise Refused(f"Name a timepoint_h. Available: {', '.join(hours_label(h) for h in _hours(data))}.", _hours(data))
    timepoint = timepoint_named(data, params.timepoint_h, plate.rescale)
    if plate.first_h is not None and hours_of(data, timepoint) < plate.first_h:
        raise Refused(f"The first timepoint asked for ({hours_label(plate.first_h)}) is after timepoint_h "
                      f"({hours_label(params.timepoint_h)}).")
    if metric in dc.BASELINE_METRICS and timepoint == first_said(plate)["name"]:
        raise Refused(f"{hours_label(params.timepoint_h)} is the first timepoint, which {metric} is measured from, so it "
                      "says nothing there. Choose a later timepoint_h.")
    _need_nanowells(plate, plate.kept[plate.kept["timepoint"] == timepoint], f"that passes the rules at {hours_label(params.timepoint_h)}")
    return channel, timepoint


def _hours(data) -> list[float]:
    return [h for h in map(lambda tp: hours_of(data, tp), data.timepoints()) if h is not None]


# ── the rules ────────────────────────────────────────────────────────────────
def _rules(ctx, asked: NanowellRules, data, sizes) -> tuple[object, list[RuleSet]]:
    """The base rules in force, and what is added to them."""
    st = ctx.state.feature_slice("nanowell")
    rules = []
    own = nwc.page_subset(ctx, st)
    if own.is_active() and own != ss.DEFAULT:
        rules.append(RuleSet("dataset", own, ss.saved_name_of(st.saved_subsets, st.subset) or None))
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
    base rules are answered for also when they were lifted."""
    def of(subset) -> dict:
        each = {plate.sizes.name(c.text()): ss.decisions(rows, ss.Subset((c,)), plate.data).iloc[0] for c in subset.conditions}
        return {"passes": _yes_no(ss.decisions(rows, subset, plate.data).iloc[0]),
                "fails": [text for text, verdict in each.items() if verdict == 0],
                "no_value_for": [text for text, verdict in each.items() if pd.isna(verdict)]}

    v = plate.verdicts
    mine = (v["well"] == rows["well"].iloc[0]) & (v["nw_q"] == rows["nw_q"].iloc[0]) & (v["nw_r"] == rows["nw_r"].iloc[0])
    return {"passes_every_rule": _yes_no(v.loc[mine, "verdict"].iloc[0]), "base": of(ss.DEFAULT),
            **{rule.source: of(rule.subset) for rule in plate.rules if rule.source != "saved"},
            **({"saved": saved} if (saved := {rule.name: of(rule.subset) for rule in plate.rules if rule.source == "saved"}) else {})}


def _yes_no(verdict: float) -> bool | None:
    """``None``: a rule has no value to judge by, so the nanowell is not used either."""
    return None if pd.isna(verdict) else bool(verdict)


def _joined(plate: Plate, subset) -> str:
    return (" and " if subset.match == "all" else " or ").join(_texts(plate, subset))


def _all_rules_text(plate: Plate) -> str:
    said = [f"Base rules: {_joined(plate, plate.base)}." if plate.base.is_active() else LIFTED]
    said += [f"Rules of {_whose(rule)}: {_joined(plate, rule.subset)}." for rule in plate.rules]
    return " ".join(said)


def _whose(rule: RuleSet) -> str:
    return f"the saved subset {rule.name!r}" if rule.source == "saved" else f"the {rule.source}"


def _rules_note(plate: Plate) -> str:
    """The figure's sentence about what was added to the base rules, or that they were lifted."""
    said = [] if plate.base.is_active() else [LIFTED]
    if plate.rules:
        total, kept = len(plate.verdicts), int((plate.verdicts["verdict"] == 1).sum())
        also = "; ".join(f"{_joined(plate, r.subset)} ({_whose(r)}'s rule)" for r in plate.rules)
        said.append(f"Kept only if also: {also}. In all, {kept:,} of {total:,} nanowells are used.")
    return " ".join(said)


def subset_label(plate: Plate) -> str:
    """The line at the figure's top left: every rule the nanowells passed."""
    base = ss.figure_label(plate.base) if plate.base.is_active() else "Base rules lifted on request"
    return "; also ".join([base, *(_joined(plate, rule.subset) for rule in plate.rules)])


def rules_said(plate: Plate) -> dict:
    """Every rule in force, in the app's words."""
    def said(rule: RuleSet | None) -> dict | None:
        if rule is None:
            return None
        return {"conditions": _texts(plate, rule.subset), "match": rule.subset.match,
                **({"name": rule.name} if rule.source != "request" else {})}

    by = {rule.source: rule for rule in plate.rules}
    return {"is": "A nanowell is used only if it passes the base rules, the dataset's own and the request's.",
            "first_timepoint": first_said(plate),
            "base": {"applied": plate.base.is_active(), "conditions": _texts(plate, ss.DEFAULT)},
            "dataset": said(by.get("dataset")), "request": said(by.get("request")),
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


# ── what a person's page holds that was not used ─────────────────────────────
def settings_left_out(ctx, plate: Plate, params, column: str) -> list[str]:
    """The Nanowells page's saved choices that would have changed this figure or test, in the page's words: those that
    differ from what the request's own page holds."""
    st, own, plot = ctx.state.feature_slice("nanowell"), plate.asked, ctx.state.plot
    left_out = [w for w in st.excluded_wells if w in plate.wells]
    drawn = {name: getattr(plate.page.state.plot, name) for name in decoration_specs.FIELDS}
    pairs = [
        (st.baseline not in (plate.baseline, EARLIEST), f"Baseline: {baseline_text(st.baseline)}"),
        (st.moving >= 2 and (st.moving, st.moving_centred) != (own.moving, own.moving_centred),
         f"Moving average over {st.moving} timepoints{', centered' if st.moving_centred else ''}"),
        (st.baseline_moving >= 2 and st.baseline_moving != own.baseline_moving,
         f"Baseline window of {st.baseline_moving} timepoints"),
        (st.cohort and not own.cohort, "Fixed cohort"),
        (bool(st.control) and st.control != own.control, f"Control: {st.control}"),
        (bool(left_out), f"Exclude well: {', '.join(left_out)} (used here, because the request names them)")]
    if hasattr(params, "style"):
        above = st.thresholds.get(column)
        pairs += [(getattr(plot, name) not in ("", drawn[name]), decoration_specs.TITLES[name])
                  for name in decoration_specs.FIELDS]
        pairs += [(above is not None and above != params.responding_above, f"Responding above: {above}"),
                  (st.dist_style not in (AUTO, params.style), f"Show: {st.dist_style}"),
                  (params.style == "violin" and st.violin_smooth != own.violin_smooth, "Violin smoothing"),
                  (params.style == "histogram" and st.hist_bins != own.hist_bins, "Histogram bins")]
    else:
        rare = getattr(params, "test", None) == "rare"
        pairs += [(rare and st.rare_direction != params.direction, f"Responders {st.rare_direction}"), (rare and bool(st.rare_donor), "Donor")]
    return [text for on, text in pairs if on]


def time_correction(plate: Plate) -> dict | None:
    """Both hours of each timepoint, where the dataset's Interval and Offset correct those of the file names."""
    return stated(_hours(plate.data), plate.rescale)


def common(ctx, plate: Plate, params, column: str) -> dict:
    """What both answers state about the nanowells and settings behind them."""
    return {"time_correction": time_correction(plate),
            "rules": rules_said(plate), "nanowells": nanowells_said(plate),
            "gates": _gates(ctx), "quality_filters": _quality_filters(ctx),
            "settings_in_force": plate.force.said(),
            "saved_page_settings_not_applied": settings_left_out(ctx, plate, params, column),
            "notes": [*plate.notes, *_notices(ctx.state.dataset)]}


def averaging(plate: Plate) -> dict:
    """The keywords that say how a nanowell's value is taken from its values over time, as every view takes them."""
    st = plate.asked
    return {"cohort": st.cohort, "moving": st.moving, "moving_centred": st.moving_centred,
            "baseline_moving": mvc.baseline_window_for(st.moving, st.baseline_moving, plate.baseline, st.moving_centred)}


def draw_arguments(plate: Plate, params, channel: str | None, timepoint: str | None) -> dict:
    """The keywords of ``controller.draw_view`` that say which nanowells and values are drawn, every one stated."""
    return {"subset_label": subset_label(plate), "subset": plate.base, "groups": plate.groups, "metric": params.metric,
            "channel": channel, "timepoint": timepoint or "", "baseline": plate.baseline, **averaging(plate),
            "well": "", "well_timepoint": "", "gate": plate.gate, "sizes": plate.sizes, "note": " ".join(plate.notes)}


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
