"""Unified Scatter Plot tab — merges the per-cell and per-well aggregate views.

Two modes:

- ``cells`` — one matplotlib point per gated cell (intensity X vs intensity Y
  at a single timepoint).
- ``aggregate`` — one point per replicate or well (aggregated statistic on each
  axis, multi-timepoint).

Each page is built by the original ``build_scatter_cells_tab`` /
``build_scatter_agg_tab`` so the two rendering pipelines, controllers,
and per-mode controls stay separate. Only the active page is visible, so
controls that don't apply to the other mode aren't shown.

The mode is chosen from the ``View`` toggle in the shared control band, not
from a tab bar inside this page: a tab strip here was a third row of tabs under
the pane's tab row and the plot-type row, and what it selects is the scope of
what gets plotted, which is what the band's left zone is for. The page
therefore holds a bare page stack and nothing else. ``ctx.runtime.scatter``
carries the ``set_mode`` callback the band drives, and ``ctx.state.scatter.mode``
stays the record of which mode is live.
"""

from __future__ import annotations

from PySide6.QtWidgets import QVBoxLayout, QWidget

from widgets.page_stack import NamedPageStack
from review.features.scatter.agg_tab_view import build_scatter_agg_tab
from review.features.scatter.cells_tab_view import build_scatter_cells_tab
from review.features.scatter.controller import redraw_scatter_agg_orchestrate
from review.features.scatter.controller import redraw_scatter_orchestrate
from review.features.scatter.controller import update_scatter_menus
from core.safe import swallowed


_MODE_CELLS = "cells"
_MODE_AGG = "aggregate"


def _show_mode_controls(ctx, mode: str) -> None:
    """Show the Plotting band's controls for the scatter *mode* now on screen.

    Both scatter pages are built up front, so both have already put their
    per-axis selectors and their Export button into the shared band. Only the
    mode being shown should carry its controls in the row.

    Guarded on scatter actually being the sub-tab on screen. The mode is set
    from outside the tab too — restoring a saved view, and the build itself —
    and unguarded that would pull scatter's controls into the row over whichever
    other plot the user is looking at.
    """
    from review.core.ui_helpers import PLOTTING_BAND_KEY, plotting_slot_name
    band = ctx.widgets.get_or_none(PLOTTING_BAND_KEY)
    if band is None:
        return
    ours = {plotting_slot_name("Scatter Plot", m) for m in (_MODE_CELLS, _MODE_AGG)}
    if band.current_slot() in ours:
        band.show_slot(plotting_slot_name("Scatter Plot", mode))


def _points_are_cells(ctx) -> bool:
    """Whether a click on a point shows a cell on the Detail tab: not in One per well mode, where a point is a well, nor
    under Observations: Nanowells, where it opens the Nanowells page."""
    from review.core.observation_band import effective_observations
    from review.domain.observation import NANOWELLS

    return (bool(ctx.state.dataset.data_dir) and scatter_active_mode(ctx) == _MODE_CELLS
            and effective_observations(ctx, "Scatter Plot") != NANOWELLS)


def build_scatter_tab(ctx, parent: QWidget) -> None:
    """Construct the unified Scatter Plot tab inside *parent*."""
    from review.core import inspector_panels, inspector_service

    inspector_service.set_detail_hint("Scatter Plot", "No cell selected. Click a point to see its cell.",
                                      when=_points_are_cells)
    # Which mode's band slot is the page's is its state's mode, not whichever slot the band happens to show
    # (#1385 review row C2).
    inspector_panels.set_page_mode("Scatter Plot", lambda c: c.state.scatter.mode)
    layout = parent.layout()
    if layout is None:
        layout = QVBoxLayout(parent)
        parent.setLayout(layout)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(0)

    pages = NamedPageStack(parent)
    layout.addWidget(pages, 1)

    cells_page = QWidget()
    QVBoxLayout(cells_page).setContentsMargins(0, 0, 0, 0)
    build_scatter_cells_tab(ctx, cells_page)
    pages.addPage(_MODE_CELLS, cells_page)

    agg_page = QWidget()
    QVBoxLayout(agg_page).setContentsMargins(0, 0, 0, 0)
    build_scatter_agg_tab(ctx, agg_page)
    pages.addPage(_MODE_AGG, agg_page)

    # A8 burn-down: the page-stack handle goes through the WidgetRegistry
    # (``ctx.widgets``), which stamps ``app._scatter_pages``. The active mode
    # is typed state (``ctx.state.scatter.mode``); the set-mode callback stays.
    ctx.widgets.register("_scatter_pages", pages)

    def _set_mode(mode: str) -> None:
        mode = _MODE_AGG if mode == _MODE_AGG else _MODE_CELLS
        pages.setCurrentByName(mode)
        previous = ctx.state.scatter.mode or _MODE_CELLS
        ctx.state.scatter.mode = mode
        # Mirror the band's View toggle. The mode is also set from outside the
        # toggle — restoring a saved view calls this directly — and a toggle
        # left showing the other mode is worse than no toggle. Reached through
        # the widget registry so the feature still does not import the shell.
        band_binder = ctx.widgets.get_or_none("_plotting_binder")
        if band_binder is not None:
            band_binder.refresh()
        _show_mode_controls(ctx, mode)
        # Which controls the page offers is a predicate of its mode (``controls.ScatterStore.in_mode``).
        binder = ctx.widgets.get_or_none("_scatter_binder")
        if binder is not None:
            binder.refresh()
        # The inspector holds the last mode's pages and figure style until told; a page change would refill it, a
        # mode change is not one (#1385 review row C1).
        from review.core import inspector_service
        if inspector_service.current_leaf(ctx) == "Scatter Plot":
            inspector_service.page_mode_changed(ctx)
        elif mode != previous:                    # off screen (a saved view restored): its pick was the other mode's
            inspector_service.forget_page(ctx, "Scatter Plot")
        try:
            update_scatter_menus(ctx)
        except Exception:
            swallowed()  # was: pass (silent except)
        redraw = (redraw_scatter_agg_orchestrate if mode == _MODE_AGG
                  else redraw_scatter_orchestrate)
        try:
            redraw(ctx)
        except Exception:
            swallowed()  # was: pass (silent except)

    ctx.runtime.scatter.set_mode = _set_mode
    # Adopt whichever mode a restored session left in state, so the page and the
    # band's toggle agree from the first paint.
    pages.setCurrentByName(ctx.state.scatter.mode or _MODE_CELLS)
    _show_mode_controls(ctx, ctx.state.scatter.mode or _MODE_CELLS)


def scatter_active_mode(ctx) -> str:
    """Return ``"cells"`` or ``"aggregate"``; defaults to ``"cells"``."""
    return ctx.state.scatter.mode or _MODE_CELLS


def scatter_redraw_active(ctx) -> None:
    """Redraw whichever scatter mode is currently visible."""
    from review.domain.fold_change_scopes import plots_held
    if plots_held(ctx):  # a load draws the visible tab once, at its end (core/plot_hold.py)
        return
    if scatter_active_mode(ctx) == _MODE_AGG:
        redraw_scatter_agg_orchestrate(ctx)
    else:
        redraw_scatter_orchestrate(ctx)
