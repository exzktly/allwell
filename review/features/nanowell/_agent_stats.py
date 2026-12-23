"""``agent.test_nanowells``: the Statistics view's tests for a request.

Rare responders is ``_agent_rare``'s. The others compare samples: groups by one value a well, or wells by their nanowells'
values. The page keeps which of the two from its last use; an answer cannot, because the two say different things, so the
request must name it. The samples compared are held against the request's own summary of its nanowells before they are
answered.
"""

from __future__ import annotations

import base64
import io
import math
from dataclasses import replace

from agent.protocol import NanowellTest, Refused, jsonable, need

from . import _agent_data as nd
from . import controller as nwc
from . import statistics_compute as sc
from ._agent_draw import nine, summary_of
from ._agent_keep import keep_figure
from ._agent_rare import rare_responders
from .distribution_compute import metric_column

RARE = "rare"
#: ``{what a request compares: the page's unit}``, by what the page's *Compare* list calls the samples.
UNITS = {"groups": sc.WELLS, "wells": sc.NANOWELLS}
_SIZE_IN = (11.0, 7.5)


def nanowell_test(ctx, params: NanowellTest) -> dict:
    """The test *params* names as ``png``, ``drawn`` and ``figure_id``, or :class:`Refused`."""
    if params.test == RARE:
        if params.compare is not None:
            raise Refused("The Rare responders test always counts wells as its replicates, so compare does not apply to it.")
        if params.direction is None:
            raise Refused('Name a direction: whether a responding nanowell is "higher" or "lower" than the control\'s. Only '
                          "that one is tested.", ["higher", "lower"])
        if params.control is None:
            raise Refused("Name the control group. The test compares every other group with it.", [g.name for g in params.groups])
        return rare_responders(ctx, params)
    _need_its_own(params)
    tables = nd.Tables()
    plate, channel, result, fig, png = _run(ctx, params, tables)
    plate.force.find_idle(lambda settings: _run(ctx, replace(params, settings=settings), tables)[-1], png)
    drawn = {
        "kind": "Nanowells, Statistics", "test": result.test["label"], "metric": params.metric, "metric_is": result.label,
        "channel": channel, "timepoint": nd.timepoint_said(plate.data, result.timepoint) if result.timepoint else None,
        "compares": params.compare, "replicate_unit": "well" if result.unit == sc.WELLS else "nanowell",
        "values_are": sc.unit_sentence(result.unit, result.statistic), "control": result.control or None,
        "samples": [_sample(s) for s in result.samples], "omnibus": _omnibus(result.omnibus),
        "comparisons": [_comparison(c) for c in result.comparisons], "p_values_are": sc.family_text(result),
        "report": [text for _gid, text in sc.report_lines(result)],
        **nd.common(ctx, plate, params, metric_column(params.metric, channel)),
    }
    return jsonable({"png": base64.b64encode(png).decode("ascii"), "drawn": drawn, "figure_id": keep_figure(ctx, fig, drawn)})


def _need_its_own(params: NanowellTest) -> None:
    name = sc.test_spec(params.test)["label"]
    if params.compare is None:
        raise Refused(f'{name} needs compare. "groups" compares the groups with one value for each well, and says something of the '
                      'treatments. "wells" compares single wells by their nanowells, which are not independent samples, and '
                      "says nothing of the treatments.", list(UNITS))
    for what in ("direction", "donor"):
        if getattr(params, what) is not None:
            raise Refused(f"{what} is of the Rare responders test. {name} does not use it.")


def _run(ctx, params: NanowellTest, tables) -> tuple:
    plate = nd.read_plate(ctx, params, "statistics", tables)
    channel, timepoint = nd.check_metric(plate, params)
    unit = UNITS[params.compare]
    samples = list(plate.groups) if unit == sc.WELLS else plate.wells
    if params.control is not None:
        need(params.control, samples, "control group" if unit == sc.WELLS else "control well")
    fig = nd.page_figure(*_SIZE_IN)
    _hits, result = nwc.draw_view(
        fig, "statistics", plate.added, plate.data, axis="wells", control=params.control or "", stats_unit=unit,
        stats_test=params.test, **nd.draw_arguments(plate, params, channel, timepoint))
    if result is None:
        raise Refused(f"The test could not be run. {nd.said_instead(fig)}")
    if result.undefined:
        raise Refused(f"The test was not run: {result.undefined}")
    _hold_against(plate, params, result, channel, timepoint, unit)
    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=params.dpi, facecolor=fig.get_facecolor())
    return plate, channel, result, fig, buf.getvalue()


def _hold_against(plate, params: NanowellTest, result, channel, timepoint, unit: str) -> None:
    """Refuse a result of another test, control or values than those asked for."""
    summary = summary_of(plate, params, channel, timepoint)
    rows = {r["well"]: r for r in summary.to_dict("records") if r["n_used"]}
    if unit == sc.WELLS:
        want = {name: sorted(nine(rows[w]["median"]) for w in wells if w in rows) for name, wells in plate.groups.items()}
        got = {s.name: sorted(map(nine, s.values)) for s in result.samples}
    else:
        want = {w: (int(rows[w]["n_used"]), nine(rows[w]["q1"]), nine(rows[w]["q3"])) for w in plate.wells if w in rows}
        got = {s.name: (s.n, *map(nine, s.quartiles())) for s in result.samples if s.n}
    for what, wanted, tested in (("test", params.test, result.test["key"]), ("control", params.control or "", result.control),
                                 ("unit", unit, result.unit), ("timepoint", timepoint or "", result.timepoint),
                                 ("values", {n: v for n, v in want.items() if v}, {n: v for n, v in got.items() if v})):
        if wanted != tested:
            raise Refused(f"The app tested other {what} than asked: wanted {str(wanted)[:300]}, tested {str(tested)[:300]}.")


# ── the answer ───────────────────────────────────────────────────────────────
def _sample(s) -> dict:
    q1, q3 = s.quartiles()
    return {"name": s.name, "wells": list(s.wells), "n": s.n, "mean": s.mean(), "sd": s.sd(), "median": s.median(), "q1": q1,
            "q3": q3, "wells_without_a_value": list(s.without_value), "nanowells_without_a_value": s.excluded}


def _omnibus(om) -> dict | None:
    if om is None:
        return None
    if not om.ok:
        return {"not_run": om.undefined}
    return {"test": om.name, om.stat_name: om.stat, "p": om.p, "df_between": om.df_between, "df_within": om.df_within,
            "left_out": list(om.dropped)}


def _comparison(c) -> dict:
    out: dict = {"a": c.a, "b": c.b}
    if not c.ok:
        return {**out, "not_computed": c.undefined}
    out |= {"statistic": c.stat_name, "value": c.stat, "p": c.p, "p_adjusted": c.p_adj if c.adjusted else None}
    if c.effect is not None and c.effect.ok:
        low, high = (v if v is not None and math.isfinite(v) else None for v in (c.effect.lo, c.effect.hi))
        out |= {"hedges_g": c.effect.g, "difference_of_means": c.effect.diff, "difference_low": low, "difference_high": high,
                "interval_percent": c.effect.level}
    return out
