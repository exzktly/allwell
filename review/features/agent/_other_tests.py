"""The tests of the Statistics page that do not compare every pair of groups, as ``compare_groups`` answers them: Dunnett's
test against a control, a paired test, and the two-way ANOVA. The numbers are ``stats.controller.other_test``'s, which the page's
own report is written from; what a report line says in words is a field here.
"""

from __future__ import annotations

from agent.protocol import Refused
from review.core.lazy import lazy
from review.domain.sample_variables import unassigned_wells
from review.domain.significance import p_phrase

_run = lazy("review.features.stats.controller", "other_test")

DUNNETT = ("Dunnett's test adjusts each p for the comparisons with the control that were made; no further adjustment is needed. It "
           "says nothing about how the other groups differ from each other.")
SCALES = {False: "difference of differences", True: "ratio of ratios"}
FIELDS_IN_A_TWO_WAY = ("Each field is one row of the two-way table, so one well gives several replicates and the residual degrees of "
                       "freedom count fields, not wells.")


def answer(ctx, *, spec: dict, groups, samples, chosen, wells: list[str], **how) -> dict:
    """The part of the answer that is this test's, or :class:`Refused` with the page's reason for not running it."""
    got = _run(ctx, spec=spec, groups=groups, group_vals=samples, control=chosen.control, var_a=chosen.var_a,
               var_b=chosen.var_b, **how)
    if got.declined:
        raise Refused(" ".join(line for line in got.declined if line))
    if got.dunnett is not None:
        return _dunnett(got.dunnett)
    if got.two_way is None:
        return _paired(ctx, got, chosen.var_a, wells)
    return _two_way(ctx, got, chosen, wells, how["use_fov"])


def _p(p: float | None) -> dict:
    return {"p": p, "in_words": p_phrase(p) if p is not None else ""}


def _dunnett(result) -> dict:
    if not result.ok:
        raise Refused(f"Dunnett vs {result.control!r}: not run. {result.undefined}")
    rows = [{"a": c.name, "b": result.control, "statistic_name": "t", "statistic": c.stat, **_p(c.p),
             **({"not_computed": c.undefined} if c.undefined else {})} for c in result.comparisons]
    return {"control": result.control, "comparisons": rows,
            "adjustment": {"applied": True, "method": "Dunnett", "p_values": sum(r["p"] is not None for r in rows), "why": DUNNETT}}


def _paired(ctx, got, variable: str, wells: list[str]) -> dict:
    rows = [{"a": a, "b": b, "statistic_name": r.stat_name or None, "statistic": r.stat, **_p(r.p), "pairs": r.n_pairs,
             "not_paired": list(r.unmatched), **({"not_computed": r.undefined} if r.undefined else {})} for a, b, r in got.pairs]
    without = unassigned_wells(ctx.state.selection.variables, variable, wells)
    return {"paired_by": got.paired_by, "wells_without_a_value_of_it": without, "comparisons": rows,
            "adjustment": {"applied": False, "method": None, "why": "All-Well does not adjust the p-values of paired tests"
                           + (f", and this is {len(rows)} of them." if len(rows) > 1 else ".")}}


def _two_way(ctx, got, chosen, wells: list[str], use_fov: bool) -> dict:
    result = got.two_way
    if not result.ok:
        raise Refused(f"Two-way ANOVA: not run. {result.undefined}")
    vset = ctx.state.selection.variables
    without = sorted({w for v in (chosen.var_a, chosen.var_b) for w in unassigned_wells(vset, v, wells)})
    table = {"factors": [result.factor_a, result.factor_b], "sums_of_squares": "Type II",
             "scale": "logarithm of the values" if got.log else "the values",
             "the_interaction_tests": f"a {SCALES[got.log]}",
             "terms": [{"term": t.name, "sum_of_squares": t.ss, "df": t.df, "F": t.f, **_p(t.p),
                        **({"not_computed": t.undefined} if t.undefined else {})} for t in result.terms],
             "residual_sum_of_squares": result.residual_ss, "residual_df": result.residual_df,
             "combinations_without_a_well": list(result.empty_cells), "wells_left_out": without}
    if use_fov:
        table["note"] = FIELDS_IN_A_TWO_WAY
    return {"two_way": table, "comparisons": [],
            "adjustment": {"applied": False, "method": None, "why": "A two-way ANOVA gives one p for each term, not adjusted."}}
