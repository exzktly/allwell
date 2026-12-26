"""Saved settings that name a plotted member by a label written with its unit whatever the label reads as.

A member's name is its key: a drag order, a per-sample control and an export group all hold the name a figure drew.
``Variable.display_label`` puts the unit on a number only, so a dose variable's vehicle is ``DMSO``, and datasets exist
whose settings hold it as ``DMSO µM``. This module says which present member such a name means.

**Nothing here edits a name.** The plate's own variables are named twice, by the same function
(``VariableSet.combination_name``): once as they are, and once with every value's unit written into its label
(:func:`units_in_labels`). A saved name is looked up among the second and answered with the first, so a crossed member
(``DMSO µM · HeLa``) is found as itself, and a label a person typed with the unit in it is the same under both.

``review/persistence/member_names.py`` decides which saved blocks need this. Qt-free, and changes nothing it is given.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, replace

from review.domain.sample_variables import NAME_JOIN, VariableSet

_logger = logging.getLogger("review")


def units_in_labels(vset: VariableSet) -> VariableSet:
    """*vset* with each variable's unit written into every one of its labels, so every member's name holds it."""
    return replace(vset, variables=tuple(
        replace(v, unit="", values=tuple(replace(x, label=f"{x.label} {v.unit}".strip()) for x in v.values))
        if v.unit else v for v in vset.variables))


def any_renamed(vset: VariableSet) -> bool:
    """Whether some value's label carries no unit although its variable has one: without that, no name differs."""
    return any(v.unit and v.display_label(x.id) != f"{x.label} {v.unit}".strip()
               for v in vset.variables for x in v.values)


@dataclass(frozen=True)
class _Member:
    variables: tuple[str, ...]
    was: str
    now: str


def _members(vset: VariableSet, wanted: set[str]) -> list[_Member]:
    """Every member the plate's variables can pool into, in any crossing, whose name before or now is in *wanted*.

    Response Curves crosses variables in an order its own controls choose, so every order is tried. A crossing is
    followed only while some wanted name begins with it, which is what keeps this from being every order of every
    variable.
    """
    before = units_in_labels(vset)
    wells = sorted({w for held in vset.assignments.values() for w in held})
    out: list[_Member] = []

    def walk(ids: tuple[str, ...], held: dict[tuple[str, ...], list[str]]) -> None:
        for variable in vset.variables:
            if variable.id in ids:
                continue
            crossed: dict[tuple[str, ...], list[str]] = {}
            for values, members in held.items():
                for well in members:
                    value_id = vset.value_id_for(variable.id, well)
                    if value_id:
                        crossed.setdefault((*values, value_id), []).append(well)
            onward = {}
            these = (*ids, variable.id)
            for values, members in crossed.items():
                was, now = before.combination_name(these, values), vset.combination_name(these, values)
                if was in wanted or now in wanted:
                    out.append(_Member(these, was, now))
                if any(name.startswith((was + NAME_JOIN, now + NAME_JOIN)) for name in wanted):
                    onward[values] = members
            if onward:
                walk(these, onward)

    walk((), {(): wells})
    return out


def renamed(vset: VariableSet, names, *, groups=(), grouping: str = "") -> list[tuple[str, str]]:
    """``(name now, saved name)`` for each saved name of *names*, in their order.

    *groups* is the names of the person's own groups, and *grouping* the variable the plots of those settings are pooled
    by, ``""`` when they are pooled by the groups.

    * A name nothing else had is replaced.
    * A name that is also a group of the person's, or a value whose label holds the unit as typed, stays, and the
      renamed member is added after it: the one saved setting served both.
    * A new name that something else already has would hand that other member the setting. It is followed only when the
      plots are pooled by the renamed member's variable, so the other is not drawn, and it then replaces what was saved
      under that name. Otherwise the setting is left as it was, and the log says so.
    """
    names = [str(n) for n in names]
    if not names or not any_renamed(vset):
        return [(n, n) for n in names]
    groups = set(groups)
    wanted = set(names)
    # Twice: the second pass also finds what else is called one of the new names.
    found = _members(vset, wanted | {m.now for m in _members(vset, wanted) if m.was in wanted})

    follows: dict[str, list[str]] = {}
    stays: dict[str, bool] = {}
    for name in dict.fromkeys(names):
        mine = [m for m in found if m.was == name]
        stays[name] = name in groups or not mine or any(m.now == name for m in mine)
        for now in dict.fromkeys(m.now for m in mine if m.now != name):
            taken = now in groups or any(m.now == now and m.was != name for m in found)
            if taken and not any(m.now == now and grouping in m.variables for m in mine):
                _logger.warning("A saved setting names %r, which is now called %r, but something else in this dataset "
                                "is called %r too, so the setting was left as it was.", name, now, now)
                stays[name] = True
            else:
                follows.setdefault(name, []).append(now)

    moved = {now for nows in follows.values() for now in nows}
    out: dict[str, str] = {}
    for name in names:
        if stays[name] and name not in moved:
            out.setdefault(name, name)
        for now in follows.get(name, ()):
            out.setdefault(now, name)
    return list(out.items())


def renamed_keys(held: dict, renames: dict[str, str]) -> dict:
    """*held* with every key that is an old name of *renames* under its new one, in its place. All at once, so two names
    can swap. An entry already there under a new name gives way: it was kept for a member that is gone or drawn otherwise."""
    arriving = {renames[key] for key in held if key in renames}
    return {renames.get(key, key): value for key, value in held.items() if key in renames or key not in arriving}
