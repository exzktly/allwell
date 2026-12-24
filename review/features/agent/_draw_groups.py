"""The groups a request draws: which they are, and put where every page reads them."""

from __future__ import annotations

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


def put_groups(ctx, groups: list[tuple[str, list[str]]], *, keep_the_selections: bool = False) -> None:
    """Make *groups* what the app plots. *keep_the_selections* leaves the dataset's own groups and only lights the wells."""
    sel = ctx.state.selection
    names: set[str] = set()
    ids: set[str] = set()
    colors: set[str] = set()
    if not keep_the_selections:
        sel.selections = [make_selection(name=name, wells=wells, name_is_verbatim=True, used_names=names, used_ids=ids,
                                         used_colors=colors, fallback_color_idx=i)
                          for i, (name, wells) in enumerate(groups)]
    sel.active_solo_wells, sel.current_selection_id = set(), None
    # The figure's footers count over the selected wells, so they are the wells drawn.
    sel.selected_wells = {w for _name, wells in groups for w in wells}
    ctx.runtime.view_state.absent_wells = ctx.runtime.view_state.absent_solo = set()
