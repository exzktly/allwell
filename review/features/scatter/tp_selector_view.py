"""The scatter tabs' multi-timepoint picker — one implementation, two tabs.

Both scatter sub-tabs (per-cell and aggregate) pick their timepoints on the
same page of the inspector (``review.core.inspector_pages.open_multi_select``),
differing only in which selection dict they mutate, which button opens the
page, and which pair of callbacks they fire.

No business logic: it reads and writes a selection dict the caller owns and
calls back into the caller's controller. The dict is read through a getter at every change, never captured
when the page opens: the page stays open in the inspector while the user clicks wells, and a well click
(``controller.update_scatter_menus``) puts a new dict in the runtime, so a captured one is written to after
nothing reads it (#1385 review row A1).
"""

from __future__ import annotations

from collections.abc import Callable



def open_timepoint_selector(
    ctx,
    *,
    selections: Callable[[], dict[str, bool]],
    button_name: str,
    refresh_display: Callable,
    redraw: Callable,
) -> None:
    """Show a tab's timepoints as a multi-select page of the inspector.

    *selections* returns the live ``{tp_string: bool}`` dict the tab owns; it is
    mutated in place, so the caller's state is the single source of truth. A change sets only the timepoints the
    page lists, so one the page never showed keeps its own value.
    *refresh_display* and *redraw* are the tab's own ``(ctx) -> None`` callbacks,
    run once after every change — a tick, All, or None.
    """
    # heavy: would load PySide6
    from review.core.inspector_pages import open_multi_select

    current = selections()
    order = sorted(current.keys(), key=float)
    listed = set(order)

    def _apply(chosen: list) -> None:
        picked = set(chosen)
        live = selections()
        for tp in list(live):
            if tp in listed:
                live[tp] = tp in picked
        refresh_display(ctx)
        redraw(ctx)

    open_multi_select(ctx, ctx.widgets.get_or_none(button_name), key=f"{button_name}/timepoints",
                      title="Timepoints", items=order,
                      checked=[tp for tp in order if current[tp]], on_change=_apply,
                      empty_text="No timepoints in this dataset.")


