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

from agent.plans import question
from agent.protocol import NanowellTestDesign, Refused
from review.features.nanowell import rare_exceedance_compute as ex
from review.features.nanowell.rare_data_compute import RareParams
from review.features.nanowell.rare_null_compute import Permutation
from review.features.nanowell.rare_report_compute import (DETECTED, UNDECIDED, Unit, _bh_by_family, design_allows,
                                                          interpret, small_design)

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


#: No number of wells answers it, and a test of the wrong one finds nothing without saying so.
DIRECTION_QUESTION = ("Is a responding nanowell higher or lower than the control's in what is to be tested? test_nanowells tests one "
                      "direction and says nothing of the other. In a cell count, growth is higher and killing is lower.")


def design(params: NanowellTestDesign) -> dict:
    """Whether a "detected" verdict is possible with these numbers of wells. Reads no dataset."""
    if not params.treatment_wells:
        raise Refused("treatment_wells needs the number of wells of at least one treatment group.")
    if params.control_wells < 1 or min(params.treatment_wells) < 1:
        raise Refused("Every group needs at least one well.")
    return {"control_wells": params.control_wells,
            "treatments": [{"wells": n, **reach_said(params.control_wells, params.treatment_wells, i)}
                           for i, n in enumerate(params.treatment_wells)],
            "needs_an_answer": [question(["direction"], DIRECTION_QUESTION, ["higher", "lower"])],
            "is": "From the numbers of wells alone: the best result the design allows, not a prediction."}


def reach_said(control_wells: int, treated: list[int], i: int, params=None) -> dict:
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
