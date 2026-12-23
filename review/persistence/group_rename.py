"""A renamed group in the settings the running app holds.

``member_names.after_a_group_rename`` says which settings name a group and how each of them moves. An agent's rename puts
the saved settings through it. A rename in the app has the same settings in memory, some of them not saved yet, so here
they are laid out as they would be saved, put through the same function and taken back.
"""

from __future__ import annotations

from review.domain.control_ref import ControlRef
from review.persistence import member_names


def follow(ctx, renames: dict[str, str]) -> list[str]:
    """Give the groups of *renames* (old name to new) their new names in every setting this process holds.

    All of them at once, so two groups can swap. Answers the persistence domains that changed and now need a save.
    Called while the groups still have their old names, and after a fold-change control of unknown kind was resolved
    (``selection_controller._upgrade_fc_controls``): what it means is what it resolves to before the rename.
    """
    renames = {old: new for old, new in renames.items() if old and new and old != new}
    plot, page = ctx.state.plot, ctx.state.feature_slice("nanowell")
    grouping = str(plot.group_by_variable or "")
    pending = ctx.runtime.view_state.pending or {}
    export = ctx.runtime.batch_export
    held = {
        "line_order": {"rsets": list(plot.line_order_rsets or [])},
        "view_state": {
            "group_by_variable": grouping,
            "fold_change": {
                "control": plot.fc_control.to_storage() if plot.fc_control is not None else None,
                "control_map": {key: ref.to_storage() for key, ref in (plot.fc_control_map or {}).items()}},
            # The order of the bars is the plots' own while the app runs, and in the page's block once saved. The blocks
            # beside it are those of pages not opened yet, which are saved again as they stand.
            "tabs": {**pending, "": {"bar_order": plot.bar_order}}},
        "nanowell": {"control": page.control} if page is not None else {},
        "export_groups": export.export_groups_doc or {},
    }
    new = member_names.after_a_group_rename(ctx, held, renames)
    if "line_order" in new:
        plot.line_order_rsets = new["line_order"]["rsets"]
    if "view_state" in new:
        fold, tabs = new["view_state"]["fold_change"], dict(new["view_state"]["tabs"])
        plot.fc_control = ControlRef.from_storage(fold["control"]) if fold["control"] else None
        plot.fc_control_map = {key: ControlRef.from_storage(ref) for key, ref in fold["control_map"].items()}
        plot.bar_order = tabs.pop("")["bar_order"]
        if tabs:
            ctx.runtime.view_state.pending = tabs
    if "nanowell" in new:
        if page.control_guessed == page.control:
            page.control_guessed = new["nanowell"]["control"]
        page.control = new["nanowell"]["control"]
    if "export_groups" in new:
        export.export_groups_doc = new["export_groups"]
    _tell_the_export_pages(export, member_names.of_groups(ctx, renames, grouping))
    return sorted(new)


def _tell_the_export_pages(export, renames: dict[str, str]) -> None:
    """The Batch Export pages that are built hold the groups they export themselves, and save them from there."""
    for panel in ((export.inline_state or {}).get("panels") or {}).values():
        tell = getattr(panel, "follow_group_rename", None)
        if callable(tell):
            tell(renames)
