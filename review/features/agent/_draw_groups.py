"""The groups a request draws: which they are, and put where every page reads them."""

from __future__ import annotations

import copy
from collections.abc import Iterable

from agent.protocol import Group, Refused
from domain.selections_format import make_selection
from review.domain.plot_members import plot_replicate_sets


def groups_asked(ctx, given: Iterable[Group], empty: str = "") -> list[tuple[str, list[str]]]:
    """The groups *given*, or with none the ones the app would plot now. *empty* is what the page says with nothing on it."""
    if given:
        return [(g.name, list(g.wells)) for g in given]
    shown = [(rs.name, [w for w in rs.wells if w in ctx.state.dataset.well_paths]) for rs in plot_replicate_sets(ctx)]
    shown = [(name, wells) for name, wells in shown if wells]
    if not shown:
        # The app draws one member per lit well when there is no group.
        shown = [(w, [w]) for w in sorted(ctx.state.selection.selected_wells) if w in ctx.state.dataset.well_paths]
    if not shown:
        raise Refused(f"{empty or 'Nothing is selected.'} The dataset has no group or selected well; name groups.")
    return shown


def put_groups(ctx, groups: list[tuple[str, list[str]]]) -> None:
    """Show *groups* and no other. One the dataset has, by name and wells, is that one, with its color; the dataset's others are
    hidden, as on the Groups list, so a control among them still is one."""
    sel, plot = ctx.state.selection, ctx.state.plot
    held = {s.get("name"): s for s in sel.selections}
    ids, colors = {str(s.get("id")) for s in sel.selections}, {str(s.get("color")) for s in sel.selections}
    shown, names = [], set()
    for i, (name, wells) in enumerate(groups):
        own = held.get(name)
        if own is not None and sorted(own.get("wells") or ()) == sorted(wells):
            names.add(name)
            shown.append({**copy.deepcopy(own), "hidden": False, "name_is_verbatim": True})
        else:
            shown.append(make_selection(name=name, wells=wells, name_is_verbatim=True, used_names=names, used_ids=ids,
                                        used_colors=colors, fallback_color_idx=i))
    asked = {name for name, _wells in groups}
    sel.selections = [*shown, *({**copy.deepcopy(s), "hidden": True} for s in sel.selections if s.get("name") not in asked)]
    sel.active_solo_wells, sel.current_selection_id = set(), None
    # The figure's footers count over the selected wells, so they are the wells drawn.
    sel.selected_wells = {w for _name, wells in groups for w in wells}
    ctx.runtime.view_state.absent_wells = ctx.runtime.view_state.absent_solo = set()
    # What stands in a group's place, and the order a person dragged the dataset's own groups into.
    plot.group_by_variable, plot.bar_order, plot.line_order_rsets, plot.line_order_wells = "", None, [], []
