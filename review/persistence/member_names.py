"""The one place saved settings that name plotted members are read through (``review/domain/member_names.py``).

A block written now carries :data:`MARK`. A block without it holds names with the unit on every label (``DMSO µM``), and
each is read as the member it means. The mark, rather than whether a name matches something, is what tells a name saved
for a member that is called something else from one saved for a member that is gone.

Loading changes nothing on disk: the mark and the new names are written by the next save the person's own work causes.
"""

from __future__ import annotations

import logging
from types import SimpleNamespace

from review.domain.control_ref import KIND_WELL
from review.domain.member_names import any_renamed, renamed, renamed_keys, units_in_labels
from review.domain.sample_variables import VariableSet
from review.persistence import _doc

_logger = logging.getLogger("review")

#: In a saved block, that its member names have the unit on a label that reads as a number and on no other.
MARK = "unit_on_numbers_only"


def for_view(ctx, state: dict) -> dict:
    """A ``view_state`` block, or a saved plot's settings, as the names are now. *state* itself is not changed: a saved
    plot's record stays as it was saved."""
    if not _needed(ctx, state):
        return state
    grouping = str(state.get("group_by_variable", ctx.state.plot.group_by_variable) or "")
    out = {**state, MARK: True}
    if isinstance(state.get("line_order_rsets"), list):
        out["line_order_rsets"] = _names(ctx, state["line_order_rsets"], grouping)
    fold = state.get("fold_change")
    if isinstance(fold, dict) and isinstance(fold.get("control_map"), dict):
        refs = {str(k): ref for k, ref in fold["control_map"].items()}
        out["fold_change"] = {**fold, "control_map": {now: refs[was] for now, was in _renamed(ctx, refs, grouping)}}
    if isinstance(state.get("tabs"), dict):
        # Before the blocks wait for their pages: one that is never visited is saved again as it stands.
        out["tabs"] = {tab: _for_tab(ctx, block, grouping) for tab, block in state["tabs"].items()}
    return out


def _for_tab(ctx, block, grouping: str):
    """A page's block: its order of bars, and the group it compares against."""
    if not isinstance(block, dict):
        return block
    out = dict(block)
    if isinstance(block.get("bar_order"), list):
        out["bar_order"] = _names(ctx, block["bar_order"], grouping)
    if isinstance(block.get("control"), str):
        out["control"] = _page_name(ctx, block["control"], grouping)
    return out


def for_line_order(ctx, block: dict) -> list:
    """The set names of a ``line_order`` section."""
    names = block.get("rsets") or []
    return _names(ctx, names, _saved_grouping(ctx)) if _needed(ctx, block) else names


def for_export_groups(ctx, doc: dict) -> dict:
    """The ``export_groups`` section. Each group carries its own mark, because groups are saved one by one."""
    grouping = _saved_grouping(ctx)

    def read(group):
        if not isinstance(group, dict) or not isinstance(group.get("members"), list) or not _needed(ctx, group):
            return group
        return {**group, "members": _names(ctx, group["members"], grouping), MARK: True}

    return {slot: [read(g) for g in groups] if isinstance(groups, list) else groups for slot, groups in doc.items()}


def for_nanowell(ctx, config: dict) -> dict:
    """The ``nanowell`` section, which is read after the view it is drawn in."""
    if not _needed(ctx, config) or not isinstance(config.get("control"), str):
        return config
    grouping = str(ctx.state.plot.group_by_variable or "")
    return {**config, "control": _page_name(ctx, config["control"], grouping)}


def of_groups(ctx, renames: dict[str, str], grouping: str) -> dict[str, str]:
    """*renames* without the names that mean a value of *grouping*, the variable a view pools by."""
    vset = _variables(ctx)
    if grouping and any(vset.value_id_for(grouping, w) for w in ctx.state.dataset.well_paths or {}):
        pooled = {str(rset.name) for rset in _pooled_sets(ctx, vset, grouping)}
        renames = {old: new for old, new in renames.items() if old not in pooled}
    return renames


def after_a_group_rename(ctx, doc: dict, renames: dict[str, str]) -> dict:
    """The sections of the saved settings *doc* that name a group of *renames* (old name to new), as they read with the
    new names. Sections that name none are left out.

    A saved view that pools by a sample variable names that variable's values, one of which may be called what a group
    was called. Such a name is the value's, and stays. Saved plots are not looked at: each has its own copy of its groups.

    This is the only statement of what names a group. A rename in the running app goes through it too, with the settings
    it holds in the place of the saved ones (``group_rename.follow``).
    """
    view = doc.get("view_state")
    renames = of_groups(ctx, renames, str(view.get("group_by_variable") or "") if isinstance(view, dict) else "")
    changed = {
        "line_order": _with(doc.get("line_order"), rsets=lambda names: _names_moved(names, renames)),
        "view_state": _with(
            view, line_order_rsets=lambda names: _names_moved(names, renames),
            fold_change=lambda fold: _with(
                fold, control=lambda ref: _ref_moved(ref, renames), control_label=lambda name: renames.get(name, name),
                control_map=lambda refs: renamed_keys({key: _ref_moved(r, renames) for key, r in refs.items()}, renames)),
            tabs=lambda tabs: {tab: _with(block, bar_order=lambda names: _names_moved(names, renames),
                                          control=lambda name: _ref_moved(name, renames))
                               for tab, block in tabs.items()}),
        "nanowell": _with(doc.get("nanowell"), control=lambda name: _ref_moved(name, renames)),
        "export_groups": {slot: [_with(g, members=lambda names: _names_moved(names, renames)) for g in groups]
                          if isinstance(groups, list) else groups
                          for slot, groups in doc["export_groups"].items()}
        if isinstance(doc.get("export_groups"), dict) else None}
    return {key: block for key, block in changed.items() if block is not None and block != doc[key]}


def _with(block, **changes):
    """*block* with each key it holds a value for passed through that key's change; anything but a dict as it is."""
    if not isinstance(block, dict):
        return block
    return {key: changes[key](value) if key in changes and value else value for key, value in block.items()}


def _names_moved(names, renames: dict[str, str]):
    if not isinstance(names, list) or not all(isinstance(n, str) for n in names):
        return names
    return list(renamed_keys(dict.fromkeys(names), renames))


def _ref_moved(ref, renames: dict[str, str]):
    """A saved reference to a group: a name, or an object that says whether it names a group or a well."""
    if isinstance(ref, dict):
        return {**ref, "name": renames.get(ref.get("name"), ref.get("name"))} if ref.get("kind") != KIND_WELL else ref
    return renames.get(ref, ref) if isinstance(ref, str) else ref


def _variables(ctx) -> VariableSet:
    held = getattr(getattr(ctx.state, "selection", None), "variables", None)
    return held if isinstance(held, VariableSet) else VariableSet()


def _needed(ctx, block: dict) -> bool:
    return block.get(MARK) is not True and any_renamed(_variables(ctx))


def _saved_grouping(ctx) -> str:
    """The variable the saved view pools by, for the sections that are read before the view is."""
    view = _doc.get_section(ctx, "view_state")
    return str(view.get("group_by_variable") or "") if isinstance(view, dict) else ""


def _renamed(ctx, names, grouping: str) -> list[tuple[str, str]]:
    vset = _variables(ctx)
    # A variable no loaded well holds a value of pools nothing: the plots then draw the person's own groups.
    drawn = any(vset.value_id_for(grouping, w) for w in ctx.state.dataset.well_paths or {})
    groups = [str(s.get("name") or "") for s in ctx.state.selection.selections or []]
    return renamed(vset, names, groups=groups, grouping=grouping if drawn else "")


def _names(ctx, names, grouping: str) -> list[str]:
    return [now for now, _was in _renamed(ctx, [n for n in names if isinstance(n, str)], grouping)]


def _page_name(ctx, name: str, grouping: str) -> str:
    """*name* as the page that names its groups by ``group_names.named_groups`` calls that group now.

    Such a page also draws wells that are in no group, by what they hold, so its own naming is asked first. A name it
    does not draw is one of another grouping.
    """
    if not name:
        return name
    page: dict[str, str] = {}
    for was, now in zip(_page_names(ctx, units_in_labels(_variables(ctx)), grouping),
                        _page_names(ctx, _variables(ctx), grouping)):
        page.setdefault(was, now)
    if name in page:
        return page[name]
    now = _names(ctx, [name], grouping)
    if len(now) > 1:
        _logger.warning("A saved comparison is against %r, which could now be any of %s, so it was left as it was.",
                        name, now)
        return name
    return now[0]


def _page_names(ctx, vset: VariableSet, grouping: str) -> list[str]:
    """What such a page calls each group and each well when the plate's variables are *vset*, always in one order."""
    from review.core.group_names import _with_well, named_groups
    from review.domain.selections_model import well_display_label

    plate = _plate(ctx, vset, grouping)
    sets = _pooled_sets(ctx, vset, grouping)
    placed = {w for rset in sets for w in rset.wells}
    names = list(named_groups(plate, [(rset, rset.wells) for rset in sets], []))
    for well in sorted(set(ctx.state.dataset.well_paths or {}) - placed):
        # With its well when another drawn well has the same label, and which wells are drawn is not known here.
        label = well_display_label(plate, well)
        names += [label, _with_well(label, well)]
    return names


def _plate(ctx, vset: VariableSet, grouping: str) -> SimpleNamespace:
    """The open plate with *vset* as its variables, pooled by *grouping*."""
    return SimpleNamespace(state=SimpleNamespace(
        dataset=ctx.state.dataset, plot=SimpleNamespace(group_by_variable=grouping),
        selection=SimpleNamespace(selections=ctx.state.selection.selections, variables=vset)))


def _pooled_sets(ctx, vset: VariableSet, grouping: str) -> list:
    from review.domain.plot_members import plot_replicate_sets_loaded

    return plot_replicate_sets_loaded(_plate(ctx, vset, grouping))
