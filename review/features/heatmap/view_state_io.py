"""Heat Map view-state serialization — the feature owns its own snapshot /
restore so ``persistence/view_state.py`` never names (or imports) Heat Map.

The registry exposes this pair via the Heat Map ``FeatureDescriptor``'s
``view_state_io`` hook; ``view_state`` fans that out (exactly like Image Table).
A profiled-out Heat Map isn't in the registry, so this module is never imported.

The display settings (colormap, Auto/Fixed scale + vmin/vmax, rep-set-average and
log-scale toggles, the shown timepoint) are (de)serialized by the SAME pair
the dataset-level layout sidecar uses (``persistence.heatmap_layouts._collect_settings``
/ ``apply_persisted_settings``), so nothing new is invented. Beside them the block carries what is the view's and not the
dataset's: the aggregation, the active layout's name, and the grid itself when it is not the one the dataset's own layouts
hold (``HeatmapState.restored_layout``). A saved plot of this page always carries its grid (:func:`drawn_grid`), because
the user goes on editing the one they have.

The block is taken from the page's state (``HeatmapState`` and the shared focus timepoint, which its controls show —
``controls.py``) and written back into it, never read off a widget or pushed into one; the keys and their spellings
are the ones saved views and the layout sidecar have always carried.
"""
from __future__ import annotations

import logging

from review.domain.heatmap_metrics import METRIC_MEAN, METRIC_OPTIONS

_logger = logging.getLogger("review")

_NAME = "Heat Map"
#: The block's keys that are not the display settings the layout sidecar shares.
_OF_THE_VIEW = ("aggregation", "active_layout_name", "layout")


def snapshot_heatmap(ctx) -> dict:
    """The Heat Map's display settings, aggregation and grid for the view-state blob; empty while a restored block still
    waits for the page to be opened, because that block is then what the page will show."""
    from review.persistence.heatmap_layouts import _collect_settings

    if _NAME in (ctx.runtime.view_state.pending or {}):
        return {}
    blk = dict(_collect_settings(ctx.window))
    hm = ctx.state.feature_slice("heatmap")
    if hm is not None:
        blk["aggregation"] = str(hm.aggregation or METRIC_MEAN)
        if hm.active_layout_name:
            blk["active_layout_name"] = str(hm.active_layout_name)
        if hm.restored_layout is not None:
            blk["layout"] = hm.restored_layout.to_dict()
    return blk


def drawn_grid(ctx) -> dict:
    """The grid the page draws now, as a saved plot's block carries it."""
    from review.features.heatmap.controller import active_layout

    return active_layout(ctx).to_dict()


def _content(layout) -> dict:
    return {key: value for key, value in layout.to_dict().items() if key != "name"}


def _apply_grid(ctx, hm, state: dict) -> None:
    """Draw the block's grid. It becomes the restored one unless it is what the user's own grid, or the layout it names,
    already holds; the user's own layouts are never written to. A block without a grid names a layout, which is made the
    active one."""
    from review.features.heatmap.controller import active_layout
    from review.features.heatmap.models import HeatmapLayout

    hm.restored_layout = None
    name, grid = str(state.get("active_layout_name") or ""), state.get("layout")
    if not isinstance(grid, dict):
        hm.active_layout_name = name or hm.active_layout_name
        return
    saved = HeatmapLayout.from_dict(grid)
    if _content(active_layout(ctx)) == _content(saved):
        return
    if any(lay.name == name and _content(lay) == _content(saved) for lay in ctx.runtime.heatmap.layouts or []):
        hm.active_layout_name = name
    else:
        hm.restored_layout = saved


def apply_heatmap(ctx, state: dict) -> None:
    """Re-apply a saved Heat Map block: the grid, the aggregation and the display settings.

    The display settings go through ``apply_persisted_settings``, which seeds the typed slice + widgets (safe before the
    tab is built). The figure is redrawn by the caller's post-restore/tab-activation redraw."""
    if not isinstance(state, dict):
        return
    hm = ctx.state.feature_slice("heatmap")
    if hm is None:
        return
    _apply_grid(ctx, hm, state)
    if state.get("aggregation") in METRIC_OPTIONS:
        hm.aggregation = state["aggregation"]
    settings = {key: value for key, value in state.items() if key not in _OF_THE_VIEW}
    if settings:
        hm.persisted_settings = settings
    try:
        from review.persistence.heatmap_layouts import apply_persisted_settings
        apply_persisted_settings(ctx)
        from review.features.heatmap.layout_view import refresh_heatmap_layout_panel
        refresh_heatmap_layout_panel(ctx)
    except Exception:
        _logger.debug("view_state: heatmap apply failed", exc_info=True)
