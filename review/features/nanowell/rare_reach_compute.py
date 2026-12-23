"""Whether the Rare responders test could call a group "detected" with a given number of wells, before any is run.

The verdict's rule for few wells is ``rare_report_compute``'s own: up to ``rare_exceedance_compute.SMALL_SAMPLE_WELLS``
wells, a significant regression must be confirmed by relabeling whole wells, and relabeling can go no lower than one in
the number of ways to pick the treatment wells. This asks that rule, with its own functions, about the best result a
design allows: every test at its lowest p. A design it answers "no" for ends in "cannot be decided with these wells"
however strong the effect.

Qt-free.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from review.features.nanowell import rare_exceedance_compute as ex
from review.features.nanowell.rare_data_compute import RareParams
from review.features.nanowell.rare_null_compute import Permutation
from review.features.nanowell.rare_report_compute import DETECTED, Unit, _bh_by_family, design_allows, interpret, small_design

#: A regression p that no correction over a plate's groups lifts to the level: the strongest effect there could be.
_STRONGEST = 1e-12


@dataclass(frozen=True)
class Reach:
    """What one treatment group can show."""

    wells: int
    #: "detected" is possible when every treatment responds as strongly as it can.
    possible: bool
    #: It is possible when this treatment is the only one that responds. The correction over several groups is then at
    #: its hardest.
    possible_alone: bool
    #: The lowest p that relabeling the wells can give, NaN when the design has no group test.
    lowest_p: float
    #: Whether the design is small enough for relabeling to be needed.
    needs_relabeling: bool


def _unit(n_control: int, n_treated: int, responds: bool, params: RareParams) -> Unit:
    group, regression = design_allows(n_control, n_treated, params)
    unit = Unit("all", "", [None] * n_control, [None] * n_treated, group, regression)
    unit._primary_q = params.percentile
    n = min(math.comb(n_control + n_treated, n_treated), params.max_permutations)
    floor = 1.0 / n
    result = ex.ExceedanceResult(params.percentile, ex.BB_LABEL if regression else ex.EMPIRICAL_LABEL, [])
    if regression:
        result.p = _STRONGEST if responds else 1.0
        result.perm = Permutation(math.nan, floor if responds else 1.0, n, True, floor)
    unit.exceedance = {params.percentile: result}
    return unit


def _detected(n_control: int, treated: list[int], responding: set[int], params: RareParams) -> list[bool]:
    units = [_unit(n_control, n, i in responding, params) for i, n in enumerate(treated)]
    _bh_by_family(units)
    return [interpret(unit, params.fdr) == DETECTED for unit in units]


def reach(n_control: int, treated: list[int], params: RareParams | None = None) -> list[Reach]:
    """What each treatment group of *treated* wells can show against *n_control* control wells, all in one family."""
    params = params or RareParams()
    together = _detected(n_control, treated, set(range(len(treated))), params)
    out = []
    for i, n in enumerate(treated):
        unit = _unit(n_control, n, True, params)
        out.append(Reach(n, together[i], _detected(n_control, treated, {i}, params)[i],
                         unit.primary.perm.min_p if unit.primary.perm else math.nan, small_design(unit)))
    return out


def controls_needed(treated: list[int], i: int, params: RareParams | None = None) -> int | None:
    """The fewest control wells with which treatment *i* of *treated* can be detected on its own, ``None`` when more
    controls cannot do it (one treatment well is never a group)."""
    params = params or RareParams()
    # Past SMALL_SAMPLE_WELLS nothing is asked of relabeling, so no larger design can pass where that one fails.
    return next((n for n in range(1, ex.SMALL_SAMPLE_WELLS + 2) if reach(n, treated, params)[i].possible_alone), None)
