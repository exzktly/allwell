"""How far each well lies from the wells that are its replicates, as plain arithmetic on ``{well: value}``.

A well is compared with the *other* wells of its group, so that it does not pull its own yardstick towards itself, and the
distance is judged against how far apart replicates lie on this plate as a whole: three wells say nothing of their own spread,
and thirty groups of three do. Of each group at most the farthest well is called odd, because one odd well of three makes its
two mates look odd as well.
"""

from __future__ import annotations

import math
import statistics
from dataclasses import dataclass

#: Wells a group needs before one of them can be told from the others, and distances a plate needs before "far" means anything.
LEAST_WELLS, LEAST_DISTANCES = 3, 8
#: Robust standard deviations (1.4826 MAD), and the fold, beyond which a well is called odd. Both have to be passed.
FAR, LEAST_FOLD = 3.5, 1.25


@dataclass(frozen=True)
class Odd:
    well: str
    group: str
    value: float
    #: The median of the group's other wells.
    others: float
    #: ``value`` over ``others``.
    fold: float
    robust_sds: float


def odd_wells(groups: dict[str, dict[str, float | None]]) -> tuple[list[Odd], str]:
    """The wells that lie far from their replicates, farthest first, or none and why it could not be judged."""
    held = {name: {w: v for w, v in wells.items() if v is not None} for name, wells in groups.items()}
    held = {name: wells for name, wells in held.items() if len(wells) >= LEAST_WELLS}
    if not held:
        return [], f"no group has {LEAST_WELLS} or more wells with a value"
    if any(v <= 0 for wells in held.values() for v in wells.values()):
        return [], "some wells have a value of zero or less, where a ratio to the other replicates has no meaning"
    logs = {name: {w: math.log(v) for w, v in wells.items()} for name, wells in held.items()}
    apart = {name: {w: v - statistics.median(x for other, x in wells.items() if other != w) for w, v in wells.items()}
             for name, wells in logs.items()}
    every = [abs(d) for wells in apart.values() for d in wells.values()]
    if len(every) < LEAST_DISTANCES:
        return [], f"only {len(every)} wells have replicates, and {LEAST_DISTANCES} are needed to say how far apart replicates lie here"
    scale = 1.4826 * statistics.median(every)
    if scale == 0:
        return [], "most replicates have exactly the same value"
    out = []
    for name, wells in apart.items():
        well = max(wells, key=lambda w: abs(wells[w]))
        if abs(wells[well]) / scale > FAR and abs(wells[well]) >= math.log(LEAST_FOLD):
            value = held[name][well]
            fold = math.exp(wells[well])
            out.append(Odd(well, name, value, value / fold, fold, abs(wells[well]) / scale))
    return sorted(out, key=lambda o: -o.robust_sds), ""


def is_outer(well: str) -> bool:
    """Whether *well* is in the outermost ring of a 96-well plate."""
    return well[0] in "AH" or int(well[1:]) in (1, 12)


@dataclass(frozen=True)
class Edge:
    """Outer over inner wells, taken within the groups that have wells of both kinds: between groups it would be the treatment."""

    fold: float
    groups: int
    #: How many of those groups lean the way ``fold`` does.
    agree: int


def edge_effect(groups: dict[str, dict[str, float | None]]) -> tuple[Edge | None, str]:
    logs = []
    for wells in groups.values():
        values = {w: v for w, v in wells.items() if v is not None and v > 0}
        outer, inner = ([math.log(v) for w, v in values.items() if is_outer(w) is side] for side in (True, False))
        if outer and inner:
            logs.append(statistics.fmean(outer) - statistics.fmean(inner))
    if len(logs) < LEAST_WELLS:
        return None, f"fewer than {LEAST_WELLS} groups have both outer and inner wells, so an edge effect cannot be told from the treatments"
    middle = statistics.median(logs)
    return Edge(math.exp(middle), len(logs), sum((d > 0) == (middle > 0) and d != 0 for d in logs)), ""
