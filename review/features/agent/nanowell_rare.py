"""``agent.test_nanowells``: the Nanowells page's Rare responders test, whose Exceedance test decides the verdict.

Do more of a treatment's nanowells pass the control's cutoff than the control's own do? The wells are the units. The
analysis, the figure and every sentence are the page's (``_rare_controller.compose``, ``rare_report_compute``,
``rare_export_compute``), called with every setting as an argument on a figure made here (``_nanowell_data``). The page
computes on a worker thread and draws whatever its store holds when that ends; here the computation runs in the call,
into a store of its own, so there is nothing to wait for and no other request's result to pick up.

With few wells the answer is often "cannot be decided with these wells", however strong the effect. :func:`design` says
so from the numbers of wells alone, before anything is run.
"""

from __future__ import annotations

import base64
import io
import math

from agent.protocol import NanowellTest, NanowellTestDesign, Refused, jsonable, need

from . import _nanowell_data as nd

#: The figure's width; its height is what the page asks for at that width.
_WIDTH_IN = 10.0
#: The tallest a picture may be: a reader scales a taller one down until its type is lost.
_PART_IN = 10.0
NO_DONOR = "none"


def rare_responders(ctx, params: NanowellTest) -> dict:
    """The test *params* asks for as ``png``, ``more_png`` and ``drawn``, or :class:`Refused`."""
    from review.features.nanowell.distribution_compute import metric_column

    _need_control(params)
    plate = nd.read_plate(ctx, params)
    channel, timepoint = nd.check_metric(plate, params)
    donor, donor_said = _donor(ctx, params, plate)
    fig, result = _run(ctx, plate, params, channel, timepoint, donor)
    column = metric_column(params.metric, channel)
    _compare(plate, params, timepoint, result, column)
    pictures, shows = _pictures(fig, params.dpi)
    drawn = {
        "kind": "Nanowells, Statistics, Rare responders", "deciding_test": "Exceedance test",
        "verdicts": [{"treatment": unit.treatment, "verdict": unit.interpretation} for unit in result.units],
        "metric": params.metric, "metric_is": result.prepared.value_label, "channel": channel,
        "timepoint": None if timepoint is None else nd.timepoint_said(plate.data, timepoint),
        "direction": result.prepared.params.direction, "control": result.prepared.params.control,
        "replicate_unit": "well", "donor": donor_said,
        "treatments": [_treatment(result, unit) for unit in result.units],
        "nanowells_tested": _tested(plate, result),
        "warnings": list(result.warnings), "report": _report(result), "pictures": shows,
        **nd.common(ctx, plate, params, column),
    }
    if not plate.base.is_active():
        drawn["warnings"].insert(0, nd.LIFTED)
    return jsonable({"png": pictures[0], "more_png": pictures[1:], "drawn": drawn})


def _need_control(params: NanowellTest) -> None:
    names = [g.name for g in params.groups]
    if len(names) < 2:
        raise Refused(f"The test needs a control group and at least one treatment group, not {len(names)} group(s).")
    need(params.control, names, "control group")


def _donor(ctx, params: NanowellTest, plate) -> tuple[str, dict]:
    """The page's Donor choice for the request's, and what it comes to."""
    from review.features.nanowell import rare_donor_compute as donors

    variables = ctx.state.selection.variables
    by_name = {v.name: v.id for v in donors.donor_variables(variables)}
    if params.donor is None:
        choice = donors.AUTO
    elif params.donor == NO_DONOR:
        choice = donors.OFF
    else:
        need(params.donor, [*by_name, NO_DONOR], "donor variable")
        choice = by_name[params.donor]
    plan = donors.plan(variables, plate.groups, params.control, donors.resolve(variables, choice),
                       chosen_none=choice == donors.OFF)
    if plan.problem or plan.refused:
        raise Refused(" ".join([plan.problem, *plan.refused]).strip() + f' Or set donor to "{NO_DONOR}" to test every group '
                      "against the one control.")
    said = donors.single_donor_note(plan, params.control).removeprefix("⚠ ")
    if plan.split:
        said = f"Each {plan.variable}'s groups are tested against that {plan.variable}'s own control."
    return choice, {"variable": plan.variable or None, "is": said or "Not split by donor, as asked."}


def _run(ctx, plate, params: NanowellTest, channel, timepoint, donor: str):
    """The page's figure of the result, as tall as it asks to be, and the result."""
    from review.features.nanowell import controller as nwc
    from review.features.nanowell._rare_render import needed_height

    store: dict = {}
    rare = {"store": store, "request": lambda key, job: store.setdefault(key, job()), "direction": params.direction,
            "variables": ctx.state.selection.variables, "donor": donor}
    fig = nd.page_figure(_WIDTH_IN, _PART_IN)

    def draw():
        return nwc.draw_view(fig, "statistics", plate.added, plate.data, axis="wells", control=params.control,
                             stats_test="rare", rare=rare,
                             **nd.draw_arguments(plate, params, channel, timepoint))[1]

    draw()                      # computes into the store
    result = draw()
    if result is None:
        raise Refused(f"The test could not be run. {nd.said_instead(fig)}")
    fig.set_figheight(needed_height(fig))
    return fig, draw()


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


def _values(plate, timepoint, column: str) -> dict:
    """Per well: the kept nanowells' values of the metric at *timepoint*, in order of size."""
    from review.features.nanowell.subset_compute import SITE_KEY

    rows = plate.kept.drop_duplicates(SITE_KEY) if timepoint is None else plate.kept[plate.kept["timepoint"] == timepoint]
    rows = rows[rows[column].notna()]
    return {str(w): sorted(map(float, mine[column])) for w, mine in rows.groupby("well")}


def _values_tested(prepared) -> dict:
    return {str(w): sorted(map(float, mine["fc"])) for w, mine in prepared.kept.groupby("well_id")}


# ── the answer ───────────────────────────────────────────────────────────────
def _treatment(result, unit) -> dict:
    from review.features.nanowell import rare_export_compute as rx

    params, primary = result.prepared.params, unit.primary
    past, total, control_past, control_total = rx.counts_of(unit)
    n_units = len(result.units)
    group_of = {**dict.fromkeys((w.key for w in unit.treated), unit.treatment),
                **dict.fromkeys((w.key for w in unit.controls), unit.control_name)}
    return {
        "name": unit.treatment, "against": unit.control_name, "donor": unit.family or None,
        "verdict": unit.interpretation, "says": rx.unit_text(result, unit)["headline"],
        "wells": {"treatment": len(unit.treated), "control": len(unit.controls)},
        "could_be_detected": _reach(result, unit),
        "cutoff": {"value": unit.sign * unit.thresholds["all"] if unit.thresholds else None,
                   "is": f"{rx.cutoff_name(params)}, of all control wells together. Each control well is counted against "
                         "the cutoff of the other control wells."},
        "past_cutoff": {"treatment": {"past": past, "nanowells": total},
                        "control": {"past": control_past, "nanowells": control_total}},
        "by_well": [{"well": c.key.split(":", 1)[1], "group": group_of[c.key], "past": c.k, "nanowells": c.n,
                     "p_against_control_wells": c.empirical_p if c.treated else None} for c in primary.counts],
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
    return _reach_said(len(unit.controls), [len(u.treated) for u in family], family.index(unit), result.prepared.params)


def _tested(plate, result) -> list[dict]:
    """Per well: the kept nanowells tested, and why the others had no value."""
    from review.features.nanowell.rare_data_compute import exclusion_counts

    prepared, group_of = result.prepared, {w: n for n, wells in plate.groups.items() for w in wells}
    out = {str(r.well_id): int(r.n_kept) for r in prepared.wells.itertuples()}
    lost = prepared.exclusions
    return [{"group": group_of[w], "well": w, "tested": out.get(w, 0),
             "without_a_value": exclusion_counts(lost[lost["well_id"] == w])} for w in plate.wells]


def _report(result) -> list[str]:
    from review.features.nanowell.rare_export_compute import report_lines

    return report_lines(result)


# ── the pictures ─────────────────────────────────────────────────────────────
def _pictures(fig, dpi: int) -> tuple[list[str], list[dict]]:
    """The page as pictures short enough to be read, cut only between its parts: the verdicts with the test that decides
    them first, and the supporting tests after."""
    from matplotlib.transforms import Bbox

    width, height = fig.get_size_inches()
    parts: list[list] = []           # [what it shows, top, bottom], inches from the page's top
    before = ""
    for name, top, bottom in _segments(fig, height):
        ends = before == _BLOCKS["exceedance"] != name
        if not parts or ends or bottom - parts[-1][1] > _PART_IN:
            parts.append([[], top, bottom])
        parts[-1][0].append(name)
        parts[-1][2] = bottom
        before = name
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


# ── the design, before a test ────────────────────────────────────────────────
def design(params: NanowellTestDesign) -> dict:
    """Whether a "detected" verdict is possible with these numbers of wells. Reads no dataset."""
    from review.features.registry import build_feature_registry

    if build_feature_registry().get("Nanowells") is None:
        raise Refused("This build of All-Well cannot test nanowells: it has no Nanowells page.")
    if not params.treatment_wells:
        raise Refused("treatment_wells needs the number of wells of at least one treatment group.")
    if params.control_wells < 1 or min(params.treatment_wells) < 1:
        raise Refused("Every group needs at least one well.")
    return {"control_wells": params.control_wells,
            "treatments": [{"wells": n, **_reach_said(params.control_wells, params.treatment_wells, i)}
                           for i, n in enumerate(params.treatment_wells)],
            "is": "From the numbers of wells alone: the best result the design allows, not a prediction."}


def _reach_said(control_wells: int, treated: list[int], i: int, params=None) -> dict:
    from review.features.nanowell.rare_reach_compute import controls_needed, reach
    from review.features.nanowell.rare_report_compute import DETECTED, UNDECIDED

    got = reach(control_wells, treated, params)[i]
    wells = f"{control_wells} control and {got.wells} treated wells"
    if got.possible_alone:
        why = f"With {wells} the verdict can be \"{DETECTED}\"."
    else:
        if got.possible:
            why = (f"With {wells} the verdict can be \"{DETECTED}\" only if several of the {len(treated)} treatment groups "
                   "respond: a single one is lost in the correction over the groups.")
        elif got.needs_relabeling:
            why = (f"With {wells} the verdict cannot be \"{DETECTED}\", however strong the effect: relabeling the wells gives p "
                   f"no lower than {got.lowest_p:.3g}. The most it can say is \"{UNDECIDED}\".")
        else:
            why = f"With {wells} the verdict cannot be \"{DETECTED}\": the deciding test needs more wells."
        more = controls_needed(treated, i, params)
        why += (f" {more} control wells would be enough for this group on its own." if more is not None
                else " More control wells would not change that; more treated wells would.")
    return {"possible": got.possible, "possible_if_only_this_group_responds": got.possible_alone,
            "lowest_possible_relabeling_p": got.lowest_p, "says": why}
