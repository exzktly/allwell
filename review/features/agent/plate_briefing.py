"""``agent.plate_briefing``: what is known to be wrong with a plate, what looks odd, and what to look at first, in one answer.

Nothing is decided here. What went wrong is read from the pages that already say it (*QC Triage*, the Nanowells page's *QC*
view, the dataset's own description); what looks odd is worked out from the values the Statistics page would test
(``_replicates``). Each finding names its wells and the tool that shows it. **What could not be judged is said beside them**,
so that a short list is never read as a clean plate.

The answer about an open dataset is kept (``agent.briefings``), and *path* gives it back later without loading the plate,
as long as the results are what they were.
"""

from __future__ import annotations

import statistics
from pathlib import Path

from agent import briefings, lab_notes
from agent.protocol import PlateBriefing, Refused, jsonable
from review.core.lazy import lazy
from review.data.data_loading import df_included_mask, get_rows, get_timepoints_with_rows
from review.data.dataset_layout import resolve
from review.domain.batch_models import BarGroup
from review.domain.plate_map_values import names_a_blank, names_a_control
from util.timepoint import hours_label

from ._replicates import LEAST_FOLD, LEAST_WELLS, edge_effect, odd_wells
from .describe import describe

_replicates = lazy("review.features.stats.controller", "collect_group_replicates")

#: Timepoints that the replicates are compared at, spread over the run, and rows of a list in the answer.
MOST_TIMEPOINTS, MOST_ROWS = 6, 12
NOTHING_LEFT_OUT = ("These are suggestions of where to look. Nothing was changed or left out, and no well may be left out because it is odd: look at "
                    "its images first, and let the person decide.")
_URGENT, _LOOK, _KNOW = "deal with first", "look at", "know about"
_ORDER = (_URGENT, _LOOK, _KNOW)
#: Triage rows that another part of the briefing says, better.
_SAID_ELSEWHERE = ("nanowell_not_addressed", "record")


def plate_briefing(ctx, params: PlateBriefing) -> dict:
    """The briefing of the open dataset, or the kept one of ``params.path``."""
    if params.path is not None:
        out = resolve(Path(params.path)).out_dir
        if ctx is None or ctx.state.dataset.data_dir is None or Path(ctx.state.dataset.data_dir).resolve() != out.resolve():
            return _kept(out)
    elif ctx is None:
        raise Refused("No dataset is open. Give the path of one that was briefed before, or call open_dataset first.")
    out = Path(ctx.state.dataset.data_dir)
    state = briefings.state_of(out)
    made = jsonable(_brief(ctx))
    briefings.keep(out, state, made)
    return {**made, "from": "the open dataset", "lab_notes": lab_notes.every()}


def _kept(out: Path) -> dict:
    briefing, outdated = briefings.kept(out)
    if briefing is None:
        why = ("Its results or saved settings, or All-Well itself, changed since it was last briefed" if outdated
               else "It has not been briefed on this computer")
        raise Refused(f"There is no briefing to give without opening the dataset. {why}. Call open_dataset, and then plate_briefing.")
    return {**briefing, "from": "a kept briefing; the results are unchanged since. The dataset was not opened: call open_dataset before anything "
                                "that draws, tests or shows images", "lab_notes": lab_notes.every()}


def _brief(ctx) -> dict:
    about = describe(ctx)
    found: list[dict] = []
    not_judged: list[str] = []
    _what_went_wrong(ctx, about, found, not_judged)
    _nanowells(ctx, about, found)
    groups, basis = _compared(about)
    hours = _spread_out(get_timepoints_with_rows(ctx))
    table = _table(ctx, about, groups, hours)
    _odd(table, hours, basis, bool(about["groups"]), found, not_judged)
    _edges(table, hours, found, not_judged)
    _the_setup(ctx, about, found)
    found.sort(key=lambda f: _ORDER.index(f["how_much"]))
    return {
        "dataset": {"path": about["path"], "name": about["name"], "wells": len(about["wells"]), "cells": about["cells"],
                    "channels": [c["name"] for c in about["channels"] if c["kind"] in ("fluorescence", "phase", "ratio")],
                    "timepoints_h": about["timepoints_h"], "complete": about["complete"], "complete_note": about["complete_note"]},
        "look_first": found, "could_not_be_judged": list(dict.fromkeys(not_judged)),
        "groups": _group_rows(ctx, about, table, hours),
        "how_it_was_judged": {
            "compared_with": basis, "timepoints_h": hours, "values": "the mean of every counted cell of a well, and the number of counted cells",
            "odd": "farther from its replicates than 3.5 robust SDs of this plate's replicates, and by 1.25-fold or more; at most one well a group"},
        "gates": about["gates"], "quality_filters": about["quality_filters"], "notices": about["notices"], "note": NOTHING_LEFT_OUT}


def _finding(how_much: str, what: str, look_with: str, wells=(), **more) -> dict:
    wells = list(wells)
    return {"how_much": how_much, "what": what, "wells": wells[:MOST_ROWS],
            **({"more_wells": len(wells) - MOST_ROWS} if len(wells) > MOST_ROWS else {}), **more, "look_with": look_with}


# ── what the app already says ────────────────────────────────────────────────
def _what_went_wrong(ctx, about: dict, found: list, not_judged: list) -> None:
    if about["complete"] is False:
        found.append(_finding(_URGENT, f"The plate was not measured completely. {about['complete_note']}", "validate_dataset, then run_errors"))
    elif about["complete"] is None:
        not_judged.append(about["complete_note"])
    triage = ctx.features.query("agent.qc_triage", ctx, _all_wells("QcTriage"), default=None)
    if triage is None:
        not_judged.append("This build of All-Well has no QC Triage page, so failed and blurred fields are not said.")
        return
    kinds: dict[tuple[str, str], list[dict]] = {}
    for row in triage["rows"]:
        kind = row["finding"].split("|")[0]
        if row["decision"] == "open" and kind not in _SAID_ELSEWHERE:
            kinds.setdefault((kind, row["severity"]), []).append(row)
    for (kind, severity), rows in kinds.items():
        wells = sorted({r["well"] for r in rows if r["well"]})
        found.append(_finding(_URGENT if severity == "error" else _LOOK, f"{kind.replace('_', ' ')}: {rows[0]['problem']}", "qc_triage",
                              wells, findings=len(rows)))
    if triage["not_listed"]:
        not_judged.append("QC Triage has more findings than it lists at once; ask qc_triage by well for the rest.")


def _all_wells(name: str):
    from agent import protocol

    return getattr(protocol, name)()


def _nanowells(ctx, about: dict, found: list) -> None:
    if about["nanowells"] is None:
        return
    told = ctx.features.query("agent.nanowell_problems", ctx, _all_wells("NanowellProblems"), default=None)
    if told is None:
        return
    of: dict[str, list[dict]] = {}
    for row in told["problems"]:
        of.setdefault(row["problem"], []).append(row)
    for state, rows in of.items():
        count = told["counts"].get(state) or len(rows)
        found.append(_finding(_URGENT, f"{count} well-timepoints of the nanowell arrays are {state.replace('_', ' ')}: {rows[0]['is']}",
                              "nanowell_problems, then nanowell_anchor_view for the raw image", sorted({r["well"] for r in rows}),
                              well_timepoints=count))
    if told["wells_to_run_again"]:
        found.append(_finding(_URGENT, "Anchors were set that the results were not made with yet. These wells need running again.", "plan_run",
                              told["wells_to_run_again"]))


# ── what looks odd ───────────────────────────────────────────────────────────
def _compared(about: dict) -> tuple[dict[str, list[str]], str]:
    """The wells that are compared with each other, and in words why those."""
    groups = {g["name"]: g["wells"] for g in about["groups"] if len(g["wells"]) >= LEAST_WELLS and not g.get("hidden") and not names_a_blank(g["name"])}
    if groups:
        return groups, "the other wells of its saved group"
    return {"the whole plate": about["wells"]}, ("all other wells of the plate, because no saved group has three wells. A treatment that works looks "
                                                 "just as odd here")


def _spread_out(hours: list[float]) -> list[float]:
    if len(hours) <= MOST_TIMEPOINTS:
        return list(hours)
    last = len(hours) - 1
    return [hours[round(i * last / (MOST_TIMEPOINTS - 1))] for i in range(MOST_TIMEPOINTS)]


def _table(ctx, about: dict, compared: dict[str, list[str]], hours: list[float]) -> dict:
    """``{(channel or None for the number of cells, hour): {group: {well: value}}}``, of the groups compared and the saved ones."""
    groups = {**compared, **{g["name"]: g["wells"] for g in about["groups"] if g["wells"]}}
    channels = [c["name"] for c in about["channels"] if c["kind"] == "fluorescence" and "mean_intensity" in c["metrics"]]
    out: dict = {}
    for hour in hours:
        for name, wells in groups.items():
            for channel in channels:
                got = _replicates(ctx, BarGroup(name, solo_wells=list(wells)), hour, val_col=f"{channel}_mean_intensity", statistic="mean_all",
                                  use_fov=False)
                out.setdefault((channel, hour), {})[name] = {rep.well: value for rep, value in got}
                if channel == channels[0]:
                    out.setdefault((None, hour), {})[name] = {rep.well: float(rep.n_total) for rep, _value in got}
    return {"compared": list(compared), "values": out}


def _of_the_compared(table: dict, key) -> dict:
    return {name: wells for name, wells in table["values"].get(key, {}).items() if name in table["compared"]}


def _names(channel: str | None) -> str:
    return "number of cells" if channel is None else f"mean {channel}"


def _odd(table: dict, hours: list[float], basis: str, grouped: bool, found: list, not_judged: list) -> None:
    for channel in dict.fromkeys(c for c, _hour in table["values"]):
        at: dict[str, list] = {}
        why = ""
        for hour in hours:
            odd, said = odd_wells(_of_the_compared(table, (channel, hour)))
            why = why or said
            for one in odd:
                at.setdefault(one.well, []).append((hour, one))
        if not at and why:
            not_judged.append(f"Whether a well's {_names(channel)} is odd: {why}.")
        rows = sorted(at.items(), key=lambda item: (-len(item[1]), -max(o.robust_sds for _h, o in item[1])))
        for well, times in rows[:MOST_ROWS]:
            hour, worst = max(times, key=lambda t: t[1].robust_sds)
            found.append(_finding(
                _LOOK if grouped else _KNOW,
                f"The {_names(channel)} of {well} is {worst.fold:.2g} times that of {basis.split(',')[0]} ({worst.value:.4g} against {worst.others:.4g} "
                f"at {hours_label(hour)}), at {len(times)} of {len(hours)} timepoints compared.",
                "explain_value" if channel else "field_image", [well], group=worst.group, timepoint_h=hour, channel=channel,
                fold=round(worst.fold, 3), robust_sds=round(worst.robust_sds, 1)))
        if len(rows) > MOST_ROWS:
            not_judged.append(f"{len(rows) - MOST_ROWS} more wells have an odd {_names(channel)}; only the {MOST_ROWS} most often odd are listed.")


def _edges(table: dict, hours: list[float], found: list, not_judged: list) -> None:
    for channel in dict.fromkeys(c for c, _hour in table["values"]):
        told = [(hour, *edge_effect(_of_the_compared(table, (channel, hour)))) for hour in hours]
        strong = [(hour, edge) for hour, edge, _why in told
                  if edge is not None and max(edge.fold, 1 / edge.fold) >= LEAST_FOLD and edge.agree >= 0.8 * edge.groups]
        if strong:
            hour, edge = max(strong, key=lambda t: max(t[1].fold, 1 / t[1].fold))
            found.append(_finding(_LOOK, f"Edge effect: the {_names(channel)} of outer wells is {edge.fold:.2g} times that of inner wells of the same group "
                                         f"at {hours_label(hour)}, in {edge.agree} of {edge.groups} groups that have both.", 'draw_plot with kind "Heat Map"',
                                  timepoint_h=hour, channel=channel))
        elif all(edge is None for _hour, edge, _why in told) and told:
            not_judged.append(f"Edge effects: {told[0][2]}.")


def _the_setup(ctx, about: dict, found: list) -> None:
    """What of the plate's description limits what can be concluded from it."""
    groups = about["groups"]
    if not groups:
        found.append(_finding(_KNOW, "No replicate groups are saved, so nothing says which wells belong together. Ask for the plate map.",
                              "read_plate_map, then save_groups"))
    few = [g["name"] for g in groups if len(g["wells"]) < LEAST_WELLS and not g.get("hidden")]
    if few:
        found.append(_finding(_KNOW, f"{len(few)} group(s) have fewer than {LEAST_WELLS} wells, which is little to test a difference with: "
                                     f"{', '.join(few[:MOST_ROWS])}{' and more' if len(few) > MOST_ROWS else ''}.", "describe_dataset"))
    if groups and not any(names_a_control(g["name"]) for g in groups):
        found.append(_finding(_KNOW, "No group is named like a control. Ask which one is.", "describe_dataset"))
    measured = kept = 0
    for well in about["wells"]:
        rows = get_rows(ctx, well)
        measured += len(rows)
        kept += int(df_included_mask(rows).sum())
    if measured and kept < measured:
        share = 1 - kept / measured
        found.append(_finding(_LOOK if share > 0.2 else _KNOW, f"The gates and quality filters in force leave out {share:.0%} of all measured cells "
                                                               f"({measured - kept} of {measured}).", "describe_dataset", share_left_out=round(share, 4)))


def _group_rows(ctx, about: dict, table: dict, hours: list[float]) -> dict:
    """The saved groups at the last timepoint: n, mean and how far apart the wells lie."""
    if not about["groups"] or not hours:
        return {"timepoint_h": None, "rows": []}
    rows = []
    for group in about["groups"]:
        values = {}
        for (channel, hour), of in table["values"].items():
            held = [v for v in of.get(group["name"], {}).values() if v is not None]
            if hour == hours[-1] and held:
                mean = statistics.fmean(held)
                values[channel or "cells"] = {"n_wells": len(held), "mean": mean,
                                              "cv": statistics.stdev(held) / mean if len(held) > 1 and mean > 0 else None}
        rows.append({"name": group["name"], "looks_like_a_control": names_a_control(group["name"]), "values": values})
    return {"timepoint_h": hours[-1], "rows": rows, "cv_is": "the SD of the wells over their mean; null when there is one well"}
