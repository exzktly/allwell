"""Changes to the open dataset's saved groups and sample variables (the ``agent.save_groups`` service).

Everything asked for is made or nothing is. The change is worked out on what the dataset's ``pipeline_info.json`` holds,
not on what the window shows, and only the groups, the group marked current and the ``variables`` block are written
(``review/persistence/checked_update.py``): the notes and plate selections that share the groups' block, the gates and cutoffs, and
every other block stay as they are in the file, and so do the well labels unless ``set_labels`` names them.

A group that gets another name keeps it in the settings saved beside the groups too, as when a person renames one: its
place in the line order, the fold-change control, and the other settings that name it (``member_names.after_a_group_rename``).
Those are in ``persistence.json``, written after the groups; putting the name back puts them back.

``before`` and ``after`` are those parts exactly as the file holds them. ``before`` passed back as ``restore`` puts them
back byte for byte, ids, colours, hidden groups and order included, so an edit of a person's own groups can be undone.

A name that is not there, a name or well that would be there twice, and a well the dataset does not have are refused. A
plate map is the exception for wells: it usually covers the whole plate, so its wells without results are left out of its
groups and listed. A variable keeps every well of the map, as a well can have a dose before it has results.
"""

from __future__ import annotations

import copy
from collections import Counter
from dataclasses import dataclass, replace

from agent import open_windows
from agent.protocol import Refused, SavedDefinitions, SaveGroups, jsonable, need
from core.safe import swallowed
from domain.selections_format import block_is_v2, make_selection, validate_repair
from review.domain import sample_variables as sv
from review.domain.viewer_state import resolve_pipeline_info_path
from review.persistence import _doc, group_rename, line_order, member_names
from review.core import sample_definitions_controller as groups_io
from review.persistence import sample_variables as variables_io
from review.persistence.checked_update import ABSENT, ChangedUnderneath, replace_blocks

from . import _set_variables

GROUPS_BLOCK, VARIABLES_BLOCK = "sample_definitions", variables_io.BLOCK_KEY
#: What the groups' block holds besides the groups; a block that is left with none of it has nothing in it.
_SHARED = ("well_labels", "notes", "plot_groups")


@dataclass
class _Edit:
    """The groups and variables as they will be, and what was done to get there."""

    groups: list[dict]
    variables: sv.VariableSet
    added: list[str]
    empty: list[str]
    not_in_dataset: list[str]
    #: Wells with no value of the variables groups were made from.
    no_value: list[str]


def save_groups(ctx, params: SaveGroups) -> dict:
    """Make the changes *params* asks for and answer with ``before``, ``after`` and what changed, or :class:`Refused`."""
    path, read = _as_read(ctx)
    before = _saved(ctx, read)
    if params.restore is not None:
        edit = None
        after = _restored(before, params)
    else:
        edit = _edited(ctx, params, before)
        after = SavedDefinitions(
            before.dataset, edit.groups if edit.groups or before.groups is not None else None,
            _current(before, edit.groups),
            sv.to_block(edit.variables), _labels(ctx, before, params.set_labels))
        if edit.variables == sv.from_block(before.variables):
            after = replace(after, variables=before.variables)
    open_windows.refuse_if_open(ctx.state.dataset.data_dir)
    try:
        replace_blocks(ctx, path, {GROUPS_BLOCK: _groups_block(read[GROUPS_BLOCK], after),
                                   VARIABLES_BLOCK: ABSENT if after.variables is None else after.variables}, read)
    except ChangedUnderneath as exc:
        raise Refused("The dataset's saved groups or variables were changed by another program since it was opened here, "
                      "so nothing was saved. Open the dataset again and look at them first.") from exc
    except OSError as exc:
        raise Refused(f"The groups could not be saved, and nothing was changed: {exc}") from exc
    changes = _changes(before, after)
    renames = {r["from"]: r["to"] for r in changes["groups_renamed"]}
    followed = _rename_in_settings(ctx, renames)
    _reload(ctx, renames)
    return jsonable({
        "saved_to": str(path), "before": before, "after": after, "changes": changes, "renamed_in_settings": followed,
        "wells_only_in_map": edit.not_in_dataset if edit else [],
        "groups_left_out_as_empty": edit.empty if edit else [],
        "wells_without_a_value": edit.no_value if edit else [],
        "still_named_elsewhere": _named_elsewhere(ctx, before, after), "note": open_windows.SAVED})


# ── the file ───────────────────────────────────────────────────────────────

def _as_read(ctx) -> tuple:
    """The dataset's ``pipeline_info.json`` and its two blocks as this process read them, :data:`ABSENT` for none."""
    path = resolve_pipeline_info_path(ctx.state.dataset.data_dir)
    if path is None or not path.is_file():
        raise Refused("This dataset has no pipeline_info.json, which is where All-Well keeps groups, so none can be saved.")
    held = ctx.state.selection.blocks_read
    block = held.get(GROUPS_BLOCK)
    if ctx.state.selection.v2_writes_disabled or (block and not block_is_v2(block)):
        raise Refused("This dataset's groups are saved in an older form that this request cannot edit. Opening it in "
                      "All-Well and changing a group there brings them up to date.")
    return path, {key: ABSENT if held.get(key) is None else held[key] for key in (GROUPS_BLOCK, VARIABLES_BLOCK)}


def _saved(ctx, read: dict) -> SavedDefinitions:
    block = {} if read[GROUPS_BLOCK] is ABSENT else read[GROUPS_BLOCK]
    return copy.deepcopy(SavedDefinitions(
        str(ctx.state.dataset.data_dir), block.get("selections"), block.get("current_id"),
        None if read[VARIABLES_BLOCK] is ABSENT else read[VARIABLES_BLOCK], block.get("well_labels") or {}))


def _groups_block(was, after: SavedDefinitions):
    """The groups' block with *after*'s groups in it and the rest as it *was*."""
    block = {"schema_version": 2, "selections": [], "current_id": "", "well_labels": {}, "notes": "", "plot_groups": []} \
        if was is ABSENT else copy.deepcopy(was)
    if after.groups is None:
        block.pop("selections", None)
        block.pop("current_id", None)
    else:
        block["selections"] = after.groups
        if after.current_group_id is not None or "current_id" in block:
            block["current_id"] = after.current_group_id
    if after.well_labels is not None and (after.well_labels or block.get("well_labels")):
        block["well_labels"] = after.well_labels
    return ABSENT if after.groups is None and not any(block.get(key) for key in _SHARED) else block


def _labels(ctx, before: SavedDefinitions, asked: dict) -> dict:
    """The well labels with those *asked* for, spelled as the Well Labels page saves them."""
    labels = dict(before.well_labels or {})
    for well, label in asked.items():
        need(well, sorted({*(ctx.state.dataset.well_paths or {}), *labels}), "well in set_labels")
        text = " ".join(str(label or "").split())
        if text:
            labels[well] = text
        elif well not in labels:
            raise Refused(f"{well} has no label to take away.")
        else:
            del labels[well]
    return labels


def _current(before: SavedDefinitions, groups: list[dict]) -> str | None:
    """The group marked current, or the first one when that is gone, as the app chooses. A file that marks none among
    its groups goes on marking none, which is what puts it back as it was."""
    current = before.current_group_id
    if any(g["id"] == current for g in groups) or (current is None and before.groups is not None):
        return current
    return groups[0]["id"] if groups else ("" if current is not None else None)


def _rename_in_settings(ctx, renames: dict[str, str]) -> list[str]:
    """Give the renamed groups their new names in the settings saved in ``persistence.json``, and say which it changed.

    The groups are saved by now, so a failure here does not undo them: the answer's ``still_named_elsewhere`` then lists
    what has the old name.
    """
    doc = _doc.read(ctx.state)
    new = member_names.after_a_group_rename(ctx, doc, renames)
    if not new:
        return []
    try:
        replace_blocks(ctx, _doc.path_for(ctx.state), new, {key: doc[key] for key in new})
    except (ChangedUnderneath, OSError):
        swallowed("agent save_groups: the settings that name a renamed group keep its old name")
        return []
    finally:
        ctx.state.dataset.persistence_doc = None   # read again from the file
    return sorted(new)


def _reload(ctx, renames: dict[str, str]) -> None:
    """Read the groups and variables back the way a load does, so the next figure is drawn with what was saved."""
    from review.core.selection_controller import invalidate_stats_cache

    # While the groups still have the names the settings know them by. Nothing is saved from here: the file was changed above.
    group_rename.follow(ctx, renames)
    sel = ctx.state.selection
    sel.selections, sel.current_selection_id, sel.plot_groups = [], None, []
    ctx.state.dataset.well_labels.clear()
    groups_io.load_from_pipeline_info(ctx)
    # The variables first: the saved order names their values.
    variables_io.load_from_data_dir(ctx)
    line_order.load_from_data_dir(ctx)
    invalidate_stats_cache(ctx)


# ── the change ─────────────────────────────────────────────────────────────

def _restored(before: SavedDefinitions, params: SaveGroups) -> SavedDefinitions:
    if params != SaveGroups(restore=params.restore):
        raise Refused("restore puts back everything as it was, so it cannot be combined with another change.")
    want = params.restore
    if want.dataset != before.dataset:
        raise Refused(f"restore holds the groups of {want.dataset}, and the dataset that is open is {before.dataset}.")
    if want.groups is not None and [(g.get("id"), g.get("name"), g.get("wells")) for g in want.groups] != [
            (g["id"], g["name"], g["wells"]) for g in validate_repair(want.groups)]:
        raise Refused("restore is not the before of an earlier answer: its groups are not as All-Well saves them.")
    want = copy.deepcopy(want)
    # A number that went through a client may come back as 10 for 10.0, and the file has the latter.
    for variable in (want.variables or {}).get("variables") or []:
        for value in variable.get("values") or []:
            if type(value.get("number")) is int:
                value["number"] = float(value["number"])
    return want


def _edited(ctx, params: SaveGroups, before: SavedDefinitions) -> _Edit:
    if params == SaveGroups():
        raise Refused("Nothing was asked for: name groups to add, replace, remove or rename, variables to set or "
                      "remove, wells to label, or pass a plate map's proposal or an earlier answer's before.")
    in_dataset = set(ctx.state.dataset.well_paths or {})
    edit = _Edit(validate_repair(before.groups or []), sv.from_block(before.variables), [], [], [], [])
    _check_edits(params, [g["name"] for g in edit.groups], in_dataset)
    new_names = {r.name: r.new_name.strip() for r in params.rename}
    wells = {g.name: g.wells for g in params.replace}
    kept = [g for g in edit.groups if g["name"] not in params.remove]
    for g in kept:
        g["wells"] = _tidy(wells.get(g["name"]) or g["wells"])
        if g["name"] in new_names:
            g["name"] = new_names[g["name"]]
            # The mark says the old name was made from the variables; a name chosen since is shown as it is.
            g.pop("name_is_verbatim", None)
    edit.groups = kept
    touched = [new_names.get(name, name) for name in wells]
    adding = [(g.name.strip(), _tidy(g.wells), False) for g in params.add]
    if params.plate_map is not None:
        adding += _from_map(params.plate_map, in_dataset, edit)
    _change_variables(params, edit)
    edit.variables = _set_variables.put(edit.variables, params.set_variables, in_dataset)
    if params.groups_from_variables:
        made, edit.no_value = _set_variables.groups(edit.variables, params.groups_from_variables, in_dataset)
        adding += made
    if "" in {name for name, *_rest in adding} | set(new_names.values()):
        raise Refused("A group needs a name.")
    for name, group_wells, verbatim in adding:
        edit.groups.append(make_selection(
            name=name, wells=group_wells, source="agent", name_is_verbatim=verbatim,
            # A name already taken is refused below; here it would be given a suffix nobody asked for.
            used_names=set(), used_ids={g["id"] for g in edit.groups}, used_colors={g["color"] for g in edit.groups},
            fallback_color_idx=len(edit.groups)))
    edit.added = [name for name, _wells, _verbatim in adding]
    _check_names(edit.groups)
    _check_wells(edit.groups, {*edit.added, *touched})
    return edit


def _tidy(wells: list[str]) -> list[str]:
    return list(dict.fromkeys(wells))


def _check_edits(params: SaveGroups, there: list[str], in_dataset: set[str]) -> None:
    asked = [g.name for g in params.replace] + [r.name for r in params.rename] + list(params.remove)
    if missing := sorted(set(asked) - set(there)):
        raise Refused(f"No saved group is called {_quoted(missing)}. Saved groups: {_quoted(there) or 'none'}.", there)
    # A group can be given other wells and another name at once; anything else asked twice of one is a mistake.
    replaced, renamed = [g.name for g in params.replace], [r.name for r in params.rename]
    if twice := sorted(name for name in set(asked) if replaced.count(name) > 1 or renamed.count(name) > 1
                       or params.remove.count(name) > 1 or name in params.remove and name in replaced + renamed):
        raise Refused(f"{_quoted(twice)} is changed in two ways that cannot both be made.")
    for g in [*params.add, *params.replace]:
        if not g.wells:
            raise Refused(f"Group {g.name!r} has no wells. To take a group away, name it in remove.")
        if absent := sorted(set(g.wells) - in_dataset):
            raise Refused(f"The dataset has no well {', '.join(absent)}, named in group {g.name!r}.", sorted(in_dataset))


def _check_names(groups: list[dict]) -> None:
    names = Counter(g["name"] for g in groups)
    if twice := sorted(name for name, n in names.items() if n > 1):
        raise Refused(f"There would be two groups called {_quoted(twice)}. Replace, rename or remove the one that is there, "
                      f"in the same request if you like.")


def _check_wells(groups: list[dict], changed: set[str]) -> None:
    """A well is in one group. Only the groups being written answer for it: what a person saved is left as it is."""
    holder: dict[str, str] = {}
    for g in sorted(groups, key=lambda g: g["name"] in changed):
        for well in g["wells"]:
            if well in holder and g["name"] in changed:
                raise Refused(f"Well {well} would be in both {holder[well]!r} and {g['name']!r}, and a well is in one group. "
                              f"Replace or remove {holder[well]!r} in the same request.")
            holder[well] = g["name"]


def _from_map(proposal, in_dataset: set[str], edit: _Edit) -> list[tuple[str, list[str], bool]]:
    out = []
    left_out: set[str] = set()
    for g in proposal.groups:
        wells = [w for w in _tidy(g.wells) if w in in_dataset]
        left_out |= set(g.wells) - in_dataset
        if wells:
            # The name was made from the variables' values, so a group called 10 is not read as a generated name.
            out.append((g.name.strip(), wells, True))
        else:
            edit.empty.append(g.name)
    edit.not_in_dataset = sorted(left_out | {w for v in proposal.variables for x in v.values for w in x.wells} - in_dataset)
    return out


def _change_variables(params: SaveGroups, edit: _Edit) -> None:
    vset = edit.variables
    for name in dict.fromkeys(params.remove_variables):
        there = [v.name for v in edit.variables.variables]
        if name not in there:
            raise Refused(f"No sample variable is called {name!r}. Saved variables: {_quoted(there) or 'none'}.", there)
        vset = sv.remove_variable(vset, next(v.id for v in vset.variables if v.name == name))
    for new in params.plate_map.variables if params.plate_map else []:
        if vset.by_name(new.name) is not None:
            raise Refused(f"The dataset already has a sample variable called {new.name!r}. Name it in remove_variables to "
                          f"have the map's instead.")
        vset, vid = sv.new_variable(vset, new.name, kind=new.kind, unit=new.unit)
        for value in new.values:
            had = len(vset.by_id(vid).values)
            vset = sv.add_value(vset, vid, value.label)
            values = vset.by_id(vid).values
            if len(values) == had or values[-1].number != value.number:
                raise Refused(f"The value {value.label!r} of {new.name!r} is not one read_plate_map gives. Pass its proposal "
                              f"unchanged.")
            vset = sv.assign(vset, vid, value.wells, values[-1].id)
    edit.variables = vset


# ── what changed ───────────────────────────────────────────────────────────

def _changes(before: SavedDefinitions, after: SavedDefinitions) -> dict:
    """The difference between the two, read from them and not from the request. A group is the same one while its id is."""
    was, now = ({g["id"]: g for g in side.groups or []} for side in (before, after))
    both = [i for i in now if i in was]
    old, new = ({v.id: v for v in sv.from_block(side.variables).variables} for side in (before, after))
    return {
        "groups_added": [now[i]["name"] for i in now if i not in was],
        "groups_removed": [was[i]["name"] for i in was if i not in now],
        "groups_renamed": [{"from": was[i]["name"], "to": now[i]["name"]} for i in both if was[i]["name"] != now[i]["name"]],
        "groups_with_other_wells": [{"name": now[i]["name"], "wells_added": _less(now[i], was[i]),
                                     "wells_taken_out": _less(was[i], now[i])}
                                    for i in both if set(was[i]["wells"]) != set(now[i]["wells"])],
        "variables_added": [new[i].name for i in new if i not in old],
        "variables_removed": [old[i].name for i in old if i not in new],
        "labels_changed": [{"well": w, "from": (before.well_labels or {}).get(w), "to": after.well_labels.get(w)}
                           for w in sorted({*(before.well_labels or {}), *(after.well_labels or {})})
                           if (before.well_labels or {}).get(w) != after.well_labels.get(w)] if after.well_labels is not None else [],
        "variables_changed": _set_variables.changed(sv.from_block(before.variables), sv.from_block(after.variables)),
    }


def _less(a: dict, b: dict) -> list[str]:
    return [w for w in a["wells"] if w not in b["wells"]]


def _named_elsewhere(ctx, before: SavedDefinitions, after: SavedDefinitions) -> list[dict]:
    """Saved settings that name a group by a name no group has any more, such as one that was removed.

    Saved plots carry their own copy of the groups they show, so they are not looked at.
    """
    gone = {g["name"] for g in before.groups or []} - {g["name"] for g in after.groups or []}
    doc = {key: value for key, value in _doc.read(ctx.state).items() if key != "saved_plots"}
    return [{"group": name, "in": where} for name in sorted(gone)
            if (where := [key for key, value in doc.items() if name in _texts(value)])]


def _texts(value) -> set[str]:
    if isinstance(value, dict):
        return {str(k) for k in value} | {t for v in value.values() for t in _texts(v)}
    if isinstance(value, list):
        return {t for v in value for t in _texts(v)}
    return {value} if isinstance(value, str) else set()


def _quoted(names) -> str:
    return ", ".join(repr(n) for n in names)
