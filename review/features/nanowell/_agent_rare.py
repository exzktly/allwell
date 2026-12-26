"""``agent.test_nanowells``: the Nanowells page's Rare responders test, whose Exceedance test decides the verdict.

Do more of a treatment's nanowells pass the control's cutoff than the control's own do? The wells are the units. The
analysis, the figure and every sentence are the page's (``_rare_controller.compose``, ``rare_report_compute``,
``rare_export_compute``), called with every setting as an argument on a figure made here (``_agent_data``). The page
computes on a worker thread and draws whatever its store holds when that ends; here the computation runs in the call,
into a store of its own, so there is nothing to wait for and no other request's result to pick up.

With few wells the answer is often "cannot be decided with these wells", however strong the effect. ``rare_reach_compute.design``
says so from the numbers of wells alone, before anything is run.
"""

from __future__ import annotations

import base64
import io
import math
from dataclasses import dataclass, replace

from agent.protocol import NanowellTest, Refused, jsonable, need

from . import _agent_data as nd
from . import _rare_controller as rc
from . import controller as nwc
from . import rare_strata_compute as strata
from . import rare_export_compute as rx
from . import statistics_compute as sc
from ._agent_keep import keep_figure
from ._rare_render import needed_height
from .distribution_compute import metric_column
from .rare_data_compute import ALL, exclusion_counts
from .rare_reach_compute import reach_said
from .renderer import site_name
from .subset_compute import SITE_KEY

#: The figure's width; its height is what the page asks for at that width.
_WIDTH_IN = 10.0
#: The tallest a picture may be: a reader scales a taller one down until its type is lost.
_PART_IN = 10.0
#: What ``stratify_by`` is given for "do not stratify".
NO_STRATA = "none"
#: How many nanowells past the cutoff an answer names, over all its treatments, and the fewest it does for each.
MAX_LISTED, MIN_LISTED = 60, 10
#: What a verdict is about. It is of one direction, and nothing else in the answer says that the other was left out.
DIRECTION_IS = {one: f"Only nanowells {one} than the control's cutoff were counted. Whether a treatment has more nanowells that are "
                     f"{other} was not tested, and no verdict here is about that. It is a test of its own, with direction "
                     f"\"{other}\"; if both are run, say so beside each result."
                for one, other in (("higher", "lower"), ("lower", "higher"))}


def rare_responders(ctx, params: NanowellTest, tables: nd.Tables) -> dict:
    """The test *params* asks for as ``png``, ``more_png``, ``drawn`` and ``figure_id``, or :class:`Refused`. *tables* is what
    was read to know that it is this test."""
    asked = _asked(ctx, params, tables)
    plate, channel, timepoint, strata_said = asked.plate, asked.channel, asked.timepoint, asked.strata_said
    # What a result is computed from is known before it is computed, so a setting without effect costs no second test.
    key = _key(ctx, asked)
    plate.force.find_idle(lambda settings: _key(ctx, _asked(ctx, replace(params, settings=settings), tables)), key)
    params = asked.params
    fig, result = _run(ctx, asked)
    column = metric_column(params.metric, channel)
    _compare(plate, params, timepoint, result, column)
    if guessed := plate.asked.control_guessed:
        plate.notes.append(rc.guessed_note(guessed))            # the figure has it already, among what it says of the test
    pictures, shows = _pictures(fig, params.dpi)
    drawn = {
        "kind": "Nanowells, Statistics, Rare responders", "deciding_test": "Exceedance test",
        "verdicts": [{"treatment": unit.treatment, "verdict": rx.verdict(unit, result.prepared.params)} for unit in result.units],
        "metric": params.metric, "metric_is": result.prepared.value_label, "channel": channel,
        "timepoint": None if timepoint is None else nd.timepoint_said(plate.data, timepoint),
        "direction": result.prepared.params.direction, "direction_is": DIRECTION_IS[result.prepared.params.direction],
        "control": result.prepared.params.control, "control_guessed": bool(guessed),
        "replicate_unit": "well", "stratify_by": strata_said, "values_are": result.page_notes[0],
        "treatments": [_treatment(plate, result, unit, timepoint) for unit in result.units],
        "nanowells_tested": _tested(plate, result),
        "warnings": list(result.warnings), "report": rx.report_lines(result), "pictures": shows,
        **nd.common(ctx, plate),
    }
    if plate.lifted:
        drawn["warnings"].insert(0, nd.LIFTED)
    return jsonable({"png": pictures[0], "more_png": pictures[1:], "drawn": drawn,
                     "figure_id": keep_figure(ctx, fig, drawn)})


def _need_control(plate) -> None:
    """In the page's own words, where it says what is missing."""
    names, control = list(plate.groups), plate.asked.control
    if len(names) < 2:
        raise Refused(f"The test needs a control group and at least one treatment group, not {len(names)} group(s).")
    if not control:
        raise Refused(f"{rc.NO_CONTROL} Name it in control.", names)
    need(control, names, "control group")


def _strata(ctx, params: NanowellTest, plate) -> tuple[str, dict]:
    """The page's *Stratify by* choice, the request's where it names one, and what it comes to."""
    variables = ctx.state.selection.variables
    by_name = {v.name: v.id for v in strata.strata_variables(variables)}
    if params.stratify_by is None:
        choice = plate.asked.rare_strata
    elif params.stratify_by == NO_STRATA:
        choice = strata.OFF
    else:
        need(params.stratify_by, [*by_name, NO_STRATA], "sample variable to stratify by")
        choice = by_name[params.stratify_by]
    plan = strata.plan(variables, plate.groups, params.control, strata.resolve(variables, choice))
    if plan.problem or plan.refused:
        raise Refused(" ".join([plan.problem, *plan.refused]).strip() + f' Or set stratify_by to "{NO_STRATA}" to test '
                      "every group against the one control.")
    said = strata.unstratified_note(plan, params.control).removeprefix("⚠ ")
    if plan.split:
        said = f"Each {plan.variable}'s groups are tested against that {plan.variable}'s own control."
    return choice, {"variable": plan.variable or None, "is": said or "Not stratified: every group is tested against the one control."}


@dataclass
class _Asked:
    """One test, as the page would be given it."""

    params: NanowellTest
    plate: object
    channel: str | None
    timepoint: str | None
    stratify_by: str
    strata_said: dict


def _asked(ctx, params: NanowellTest, tables) -> _Asked:
    plate = nd.read_plate(ctx, params, "statistics", tables)
    _need_control(plate)
    if plate.asked.cohort:
        plate.notes.append(rc.NOT_APPLIED)          # as the page says in Details, which takes the box all the same
    channel, timepoint = nd.check_metric(plate, params)
    params = plate.params
    return _Asked(params, plate, channel, timepoint, *_strata(ctx, params, plate))


def _on_the_page(ctx, asked: _Asked, fig, store: dict, request):
    plate, params = asked.plate, asked.params
    rare = {"store": store, "request": request, "direction": params.direction, "guessed": plate.asked.control_guessed,
            "variables": ctx.state.selection.variables, "stratify_by": asked.stratify_by}
    return nwc.draw_view(fig, "statistics", plate.added, plate.data, axis="wells", stats_test="rare", stats_unit=sc.WELLS,
                         rare=rare, **nd.draw_arguments(plate, asked.channel, asked.timepoint))[1]


def _key(ctx, asked: _Asked):
    """What the page would know this result by: a digest of every value tested, and the test's parameters."""
    keys: list = []
    fig = nd.page_figure(_WIDTH_IN, _PART_IN)
    _on_the_page(ctx, asked, fig, {}, lambda key, _job: keys.append(key))
    return keys[0] if keys else nd.said_instead(fig)


def _run(ctx, asked: _Asked):
    """The page's figure of the result, as tall as it asks to be, and the result."""
    store: dict = {}
    fig = asked.plate.page.takes(nd.page_figure(_WIDTH_IN, _PART_IN))

    def draw():
        return _on_the_page(ctx, asked, fig, store, lambda key, job: store.setdefault(key, job()))

    draw()                      # computes into the store
    result = draw()
    if result is None:
        raise Refused(f"The test could not be run. {nd.said_instead(fig)}")
    fig.set_figheight(needed_height(fig))
    result = draw()
    asked.plate.page.style(fig)
    return fig, result


def _wells_of(units) -> list[str]:
    return [w.key.split(":", 1)[1] for w in units]


def _compare(plate, params: NanowellTest, timepoint, result, column: str) -> None:
    """Refuse a result of other groups, wells, control or values than those asked for. The result does not carry its
    timepoint, first timepoint or metric, so its values are held against the kept nanowells' own."""
    tested = {}
    for unit in result.units:
        tested[unit.treatment] = sorted(_wells_of(unit.treated))
        tested[unit.control_name] = sorted(_wells_of(unit.controls))
    kept = set(result.prepared.kept["well_id"])
    empty = [name for name, wells in plate.groups.items() if not kept & set(wells)]
    if empty:
        raise Refused(f"No nanowell of {', '.join(empty)} has a value to test, so the test is not the one asked for. "
                      f"{' '.join(result.warnings)}".strip())
    asked = {name: sorted(w for w in wells if w in kept) for name, wells in plate.groups.items()}
    prepared = result.prepared
    pairs = [("groups", asked, tested), ("control", params.control, prepared.params.control),
             ("direction", params.direction, prepared.params.direction),
             ("nanowell values", _values(plate, timepoint, column), _values_tested(prepared))]
    for what, wanted, got in pairs:
        if wanted != got:
            raise Refused(f"The app tested other {what} than asked: wanted {str(wanted)[:300]}, tested {str(got)[:300]}.")


def _rows_at(plate, timepoint):
    """The kept nanowells at *timepoint*, or each once, at its earliest, for a metric that is one value per nanowell."""
    return plate.kept.drop_duplicates(SITE_KEY) if timepoint is None else plate.kept[plate.kept["timepoint"] == timepoint]


def _values(plate, timepoint, column: str) -> dict:
    """Per well: the kept nanowells' values of the metric at *timepoint*, in order of size."""
    rows = _rows_at(plate, timepoint)
    if timepoint is not None:
        how = nd.averaging(plate)
        averaged = rc.windowed(plate.kept, plate.wells, column, moving=how["moving"], baseline_moving=how["baseline_moving"],
                               moving_centred=how["moving_centred"])[0]
        rows = averaged[averaged["timepoint"] == timepoint]
    rows = rows[rows[column].notna()]
    return {str(w): sorted(map(float, mine[column])) for w, mine in rows.groupby("well")}


def _values_tested(prepared) -> dict:
    return {str(w): sorted(map(float, mine["fc"])) for w, mine in prepared.kept.groupby("well_id")}


# ── the answer ───────────────────────────────────────────────────────────────
def _treatment(plate, result, unit, timepoint) -> dict:
    params, primary = result.prepared.params, unit.primary
    past, total, control_past, control_total = rx.counts_of(unit)
    n_units = len(result.units)
    group_of = {**dict.fromkeys((w.key for w in unit.treated), unit.treatment),
                **dict.fromkeys((w.key for w in unit.controls), unit.control_name)}
    return {
        "name": unit.treatment, "against": unit.control_name, "stratum": unit.family or None,
        "verdict": rx.verdict(unit, params), "says": rx.unit_text(result, unit)["headline"],
        "wells": {"treatment": len(unit.treated), "control": len(unit.controls)},
        "could_be_detected": _reach(result, unit),
        "cutoff": {"value": unit.sign * unit.thresholds["all"] if unit.thresholds else None,
                   "is": f"{rx.cutoff_name(params)}, of all control wells together. Each control well is counted against "
                         "the cutoff of the other control wells."},
        "past_cutoff": {"treatment": {"past": past, "nanowells": total},
                        "control": {"past": control_past, "nanowells": control_total}},
        "by_well": [{"well": c.key.split(":", 1)[1], "group": group_of[c.key], "past": c.k, "nanowells": c.n,
                     "cutoff": unit.sign * c.thresholds[ALL] if ALL in c.thresholds else None,
                     "p_against_control_wells": c.empirical_p if c.treated else None} for c in primary.counts],
        "nanowells_past_cutoff": _past_cutoff(plate, result, unit, group_of, timepoint),
        "exceedance": {"p": primary.p, "q": unit.q.get("exceedance"), "says": rx.test_p(unit, "exceedance", params, n_units),
                       "odds_ratio": primary.odds_ratio, "odds_ratio_low": primary.ci[0], "odds_ratio_high": primary.ci[1],
                       "odds_ratio_is_unbounded": primary.odds_ratio == math.inf},
        "relabeling": _relabeled(primary.perm, unit.q.get("relabel"),
                                 "" if primary.perm else "not run: it accompanies the regression, which has no p here"),
        "supporting": {
            "is": "These never decide the verdict.",
            "higher_criticism": _relabeled(unit.hc_perm, unit.q.get("hc"), rx.test_p(unit, "hc", params, n_units)),
            "upper_tail_shape": _relabeled(unit.a2_perm, unit.q.get("ad"), rx.test_p(unit, "shape", params, n_units)),
            "pooled_shape": {"p": unit.scholz[1], "says": rx.test_p(unit, "pooled", params, n_units),
                             "is": "Every nanowell is treated as independent, so this p is a description, not evidence."}},
        "caveats": rx.unit_text(result, unit)["caveats"],
    }


def _past_cutoff(plate, result, unit, group_of: dict, timepoint) -> dict:
    """The nanowells ``by_well`` counts as past the cutoff, by address: the treatment's first, the furthest past it first."""
    table = result.prepared.kept
    at = _rows_at(plate, timepoint)
    known = {(r.well, int(r.nw_q), int(r.nw_r)): (r.n0, r.owner) for r in at.itertuples()}
    found = []
    for c in unit.primary.counts:
        past = table[(table["well_key"] == c.key) & (table["value"] > table["stratum"].map(c.thresholds))]
        if len(past) != c.k:
            raise Refused(f"The app counted {c.k} nanowells of {c.key} past the cutoff and {len(past)} were found, so they are "
                          "not named and the count is not to be relied on. This is a defect in All-Well.")
        found += [(not c.treated, -row.value, c.key, row) for row in past.itertuples()]
    listed = []
    for _control, _by, key, row in sorted(found, key=lambda f: f[:3])[:max(MIN_LISTED, MAX_LISTED // len(result.units))]:
        q, r = map(int, row.nanowell_id.split(","))
        n0, tile = known[row.well_id, q, r]
        listed.append({"well": row.well_id, "q": q, "r": r, "name": site_name((row.well_id, q, r)), "group": group_of[key],
                       "value": row.fc, "starting_cells": n0, "tile": nd.tile_named(tile)})
    earliest = "" if timepoint else "; it is the one at the well's earliest timepoint"
    return {"is": "Each nanowell counted as past the cutoff, for nanowell_image. A tile is a field, for field_image" + earliest + ".",
            "nanowells": len(found), "listed": listed, "not_listed": len(found) - len(listed)}


def _relabeled(perm, q, says: str = "") -> dict:
    """A p from relabeling whole wells, with the lowest these wells could give. A null p has its reason in ``says``."""
    if perm is None:
        return {"p": None, "q": None, "lowest_possible_p": None, "relabelings": None, "says": says}
    how = f"{'every way' if perm.exhaustive else 'a random sample of the ways'} to exchange the wells' labels"
    return {"p": perm.p, "q": q, "lowest_possible_p": perm.min_p, "relabelings": perm.n_labelings,
            "says": "; ".join(filter(None, [says, perm.reason, how]))}


def _reach(result, unit) -> dict:
    """What this many wells could show, for *unit* among the groups corrected with it."""
    family = [u for u in result.units if u.family == unit.family]
    return reach_said(len(unit.controls), [len(u.treated) for u in family], family.index(unit), result.prepared.params)


def _tested(plate, result) -> list[dict]:
    """Per well: the kept nanowells tested, and why the others had no value."""
    prepared, group_of = result.prepared, {w: n for n, wells in plate.groups.items() for w in wells}
    out = {str(r.well_id): int(r.n_kept) for r in prepared.wells.itertuples()}
    lost = prepared.exclusions
    return [{"group": group_of[w], "well": w, "tested": out.get(w, 0),
             "without_a_value": exclusion_counts(lost[lost["well_id"] == w])} for w in plate.wells]


# ── the pictures ─────────────────────────────────────────────────────────────
def _pictures(fig, dpi: int) -> tuple[list[str], list[dict]]:
    """The page as pictures short enough to be read, cut only between its parts (:func:`_segments`)."""
    from matplotlib.transforms import Bbox

    width, height = fig.get_size_inches()
    parts: list[list] = []           # [what it shows, top, bottom], inches from the page's top
    for name, top, bottom in _segments(fig, height):
        if not parts or bottom - parts[-1][1] > _PART_IN:
            parts.append([[], top, bottom])
        parts[-1][0].append(name)
        parts[-1][2] = bottom
    pictures, shows = [], []
    for i, (names, top, bottom) in enumerate(parts):
        buf = io.BytesIO()
        fig.savefig(buf, format="png", dpi=dpi, facecolor=fig.get_facecolor(),
                    bbox_inches=Bbox([[0, height - bottom], [width, height - top]]), pad_inches=0)
        pictures.append(base64.b64encode(buf.getvalue()).decode("ascii"))
        shows.append({"picture": i + 1, "shows": list(dict.fromkeys(names))})
    return pictures, shows


_BLOCKS = {"exceedance": "exceedance test", "hc": "Higher Criticism", "shape": "upper-tail shape test",
           "pooled": "pooled shape test"}
#: Room left above a comparison's caption where the page is cut over it.
_ABOVE_IN = 0.08


def _segments(fig, height: float) -> list[tuple[str, float, float]]:
    """What must stay whole, from the top: ``(what it is, top, bottom)``. A test's block is cut above each row of its
    comparisons, which start at their captions."""
    blocks = sorted(((p.get_gid().split(":")[1], *_down(p, height)) for p in fig.patches
                     if str(p.get_gid() or "").startswith("nw-rare-block:")), key=lambda b: b[1])
    captions = [(t.get_gid().split(":")[1], (1 - t.get_position()[1]) * height - _ABOVE_IN) for t in fig.texts
                if str(t.get_gid() or "").startswith("nw-rare-comparison:")]
    # A test with no panel of all comparisons keeps its first row with its heading, which would stand alone.
    shared = {str(ax.get_gid()).split(":")[1] for ax in fig.axes if str(ax.get_gid() or "").startswith("nw-rare-shared:")}
    starts = [("verdict", 0.0)]
    above = 0.0
    for i, (key, top, bottom) in enumerate(blocks):
        starts.append((_BLOCKS[key], (above + top) / 2 if i else top - _ABOVE_IN))
        starts += [(_BLOCKS[key], y) for y in sorted({y for of, y in captions if of == key})[key not in shared:]]
        above = bottom
    starts.append(("caveats", above + _ABOVE_IN))
    return [(name, top, end) for (name, top), end in zip(starts, [*(y for _n, y in starts[1:]), height])]


def _down(patch, height: float) -> tuple[float, float]:
    """The patch's top and bottom in inches from the figure's top."""
    return (1 - patch.get_y() - patch.get_height()) * height, (1 - patch.get_y()) * height
