"""The one place saved settings that name plotted members are read through (``review/domain/member_names.py``).

A block written now carries :data:`MARK`. A block without it holds names with the unit on every label (``DMSO µM``), and
each is read as the member it means. The mark, rather than whether a name matches something, is what tells a name saved
for a member that is called something else from one saved for a member that is gone.

Loading changes nothing on disk: the mark and the new names are written by the next save the person's own work causes.
"""

from __future__ import annotations

import logging
from types import SimpleNamespace

from review.domain.member_names import any_renamed, renamed, units_in_labels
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
    if name in now:
        return name
    if len(now) > 1:
        _logger.warning("A saved comparison is against %r, which could now be any of %s, so it was left as it was.",
                        name, now)
        return name
    return now[0]


def _page_names(ctx, vset: VariableSet, grouping: str) -> list[str]:
    """What such a page calls each group and each well when the plate's variables are *vset*, always in one order."""
    from review.core.group_names import _with_well, named_groups
    from review.domain.plot_members import plot_replicate_sets_loaded
    from review.domain.selections_model import well_display_label

    plate = SimpleNamespace(state=SimpleNamespace(
        dataset=ctx.state.dataset, plot=SimpleNamespace(group_by_variable=grouping),
        selection=SimpleNamespace(selections=ctx.state.selection.selections, variables=vset)))
    sets = plot_replicate_sets_loaded(plate)
    placed = {w for rset in sets for w in rset.wells}
    names = list(named_groups(plate, [(rset, rset.wells) for rset in sets], []))
    for well in sorted(set(ctx.state.dataset.well_paths or {}) - placed):
        # With its well when another drawn well has the same label, and which wells are drawn is not known here.
        label = well_display_label(plate, well)
        names += [label, _with_well(label, well)]
    return names
