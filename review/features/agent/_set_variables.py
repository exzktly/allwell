"""Sample variables set by a request, and the groups that follow from variables (``save_groups``).

A value is removed or moved with the functions the *Variables* page's *Remove value*, ``▲`` and ``▼`` call
(``sample_variables.remove_value`` and ``move_value``).

Values are told apart by the rule of the *Variables* page (``sample_variables.refusal_for_value``'s twin rule: ``10 uM`` is
``10`` of a variable in uM), and groups are made by the rule and the names of its *Make replicates from variables*, except that
only the named variables count and no saved group is taken away unasked.
"""

from __future__ import annotations

from dataclasses import replace

from agent.protocol import Refused, SetVariable
from review.domain import sample_variables as sv
from review.domain.viewer_state import parse_rc


def put(vset: sv.VariableSet, asked: list[SetVariable], in_dataset: set[str]) -> sv.VariableSet:
    names = [v.name.strip().casefold() for v in asked]
    if twice := sorted({n for n in names if names.count(n) > 1}):
        raise Refused(f"set_variables names a variable twice: {', '.join(twice)}. Give all its values in one entry.")
    for one in asked:
        vset = _put_one(vset, one, in_dataset)
    return vset


def _put_one(vset: sv.VariableSet, asked: SetVariable, in_dataset: set[str]) -> sv.VariableSet:
    if not asked.name.strip():
        raise Refused("A variable needs a name.")
    there = vset.by_name(asked.name)
    if there is None:
        if asked.kind is None:
            raise Refused(f"There is no variable called {asked.name!r} yet. To make it, say in kind whether its values are a number "
                          "or text.")
        vset, vid = sv.new_variable(vset, asked.name, kind=asked.kind, unit=asked.unit or "")
    else:
        vid = there.id
        if asked.kind is not None and asked.kind != there.kind:
            vset = sv.set_kind(vset, vid, asked.kind, there.unit if asked.unit is None else asked.unit)
        elif asked.unit is not None:
            vset = sv.set_unit(vset, vid, asked.unit)
    if (asked.unit or "").strip() and not vset.by_id(vid).is_numeric():
        raise Refused(f"{asked.name!r} is text, and only a number has a unit.")
    removed = _removed(vset.by_id(vid), asked)
    for value_id in removed:
        vset = sv.remove_value(vset, vid, value_id)
    given = [w for value in asked.values for w in value.wells]
    if twice := sorted({w for w in given if given.count(w) > 1}):
        raise Refused(f"{asked.name!r} is given more than once for {', '.join(twice)}.")
    if absent := sorted(set(given) - in_dataset):
        raise Refused(f"The dataset has no well {', '.join(absent)}, named for {asked.name!r}.", sorted(in_dataset))
    for value in asked.values:
        if value.label is None:
            vset = sv.assign(vset, vid, value.wells, None)
        else:
            vset, value_id = _value(vset, vid, value.label)
            vset = sv.assign(vset, vid, value.wells, value_id)
    return vset if asked.value_order is None else _ordered(vset, vid, asked.value_order)


def _removed(variable: sv.Variable, asked: SetVariable) -> list[str]:
    """The ids of the values *asked* takes off *variable*, none of which it may also give to wells."""
    ids = list(dict.fromkeys(_named(variable, label) for label in asked.remove_values))
    for value in asked.values:
        kept = None if value.label is None else sv.without_the_unit(variable, value.label)
        twin = None if kept is None else sv.value_like(variable, kept)
        if twin is not None and twin.id in ids:
            raise Refused(f"The value {value.label!r} of {variable.name!r} is both removed and given to wells.")
    return ids


def _ordered(vset: sv.VariableSet, vid: str, labels: list[str]) -> sv.VariableSet:
    """*vset* with the values of *vid* moved into the order of *labels*, a place at a time as the page's arrows move one."""
    variable = vset.by_id(vid)
    order = [_named(variable, label) for label in labels]
    if sorted(order) != sorted(v.id for v in variable.values):
        there = [v.label for v in variable.values]
        raise Refused(f"value_order has to name every value of {variable.name!r} once. They are: {', '.join(map(repr, there))}.",
                      there)
    for place, value_id in enumerate(order):
        now = [v.id for v in vset.by_id(vid).values].index(value_id)
        vset = sv.move_value(vset, vid, value_id, place - now)
    return vset


def _named(variable: sv.Variable, label: str) -> str:
    """The id of the value *label* names, which the variable must have."""
    kept = sv.without_the_unit(variable, label)
    twin = None if kept is None else sv.value_like(variable, kept)
    if twin is None:
        there = [v.label for v in variable.values]
        raise Refused(f"{variable.name!r} has no value {label!r}. It has: {', '.join(map(repr, there)) or 'none'}.", there)
    return twin.id


def _value(vset: sv.VariableSet, vid: str, label: str) -> tuple[sv.VariableSet, str]:
    """The id of the value *label* names, added when the variable has none like it."""
    variable = vset.by_id(vid)
    if not label.strip():
        raise Refused(f"A value of {variable.name!r} has no label. For wells without a value give null.")
    kept = sv.without_the_unit(variable, label)
    if kept is None:
        raise Refused(f"{label!r} is in another unit than {variable.name!r}, which is in {variable.unit}. Give the amount in "
                      f"{variable.unit}.")
    twin = sv.value_like(variable, kept)
    if twin is not None:
        return vset, twin.id
    vset = sv.add_value(vset, vid, kept)
    return vset, vset.by_id(vid).values[-1].id


def groups(vset: sv.VariableSet, names: list[str], in_dataset: set[str]) -> tuple[list[tuple[str, list[str], bool]], list[str]]:
    """``(name, wells, whether the name is the variables')`` for each combination, and the wells with no value of any."""
    if unknown := [name for name in names if vset.by_name(name) is None]:
        there = [v.name for v in vset.variables]
        raise Refused(f"No sample variable is called {', '.join(map(repr, unknown))}. Variables: {', '.join(map(repr, there)) or 'none'}.",
                      there)
    ids = [vset.by_name(name).id for name in names]
    only = replace(vset, variables=tuple(v for v in vset.variables if v.id in ids),
                   assignments={k: v for k, v in vset.assignments.items() if k in ids})
    sets, left_out = sv.replicate_groups(only, sorted(in_dataset, key=parse_rc))
    if not sets:
        raise Refused(f"No well of the dataset has a value of {', '.join(map(repr, names))}, so there is no group to make.")
    return [(name or "/".join(wells), wells, bool(name)) for wells, name in zip(sets, sv.names_for_well_sets(only, sets))], left_out


def changed(before: sv.VariableSet, after: sv.VariableSet) -> list[dict]:
    """Every variable that is in both and differs: its kind and unit now, and each well's value before and after."""
    out = []
    for new in after.variables:
        old = before.by_id(new.id)
        if old is None:
            continue
        was, now = ({w: v.display_label(i) for w, i in side.assignments.get(new.id, {}).items()}
                    for side, v in ((before, old), (after, new)))
        wells = [{"well": w, "from": was.get(w), "to": now.get(w)} for w in sorted({*was, *now}, key=parse_rc)
                 if before.value_id_for(new.id, w) != after.value_id_for(new.id, w)]
        if old != new or wells:
            entry = {"name": new.name, "kind": new.kind, "unit": new.unit, "wells": wells}
            # Values added come after those there were, and the wells above show them. Anything else needs the two lists.
            had, has = [v.label for v in old.values], [v.label for v in new.values]
            if has[:len(had)] != had:
                entry |= {"values_before": had, "values": has}
            out.append(entry)
    return out
