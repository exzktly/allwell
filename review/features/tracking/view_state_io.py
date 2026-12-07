"""Saving and restoring the Tracking page with a Saved Plot.

A saved figure that restored with another view, channel or filter would be a different figure presented as the saved
one, so the block is the page's whole configuration (``TrackingState.to_config``), the focused track included. The
page's settings are written nowhere else: they start at their defaults on every dataset load.

Reached through the registry's ``view_state_io`` hook, so ``persistence`` never names this feature and a build
without it stores nothing rather than erroring.
"""

from __future__ import annotations

from review.features.tracking.controller import show_view, tr_recompute
from review.features.tracking.state import TrackingState


def snapshot_tracking(ctx) -> dict:
    st = ctx.state.feature_slice("tracking")
    return {} if st is None else st.to_config()


def apply_tracking(ctx, block: dict) -> None:
    """Put a saved configuration back, refresh the band and collect again."""
    st = ctx.state.feature_slice("tracking")
    if st is None or not isinstance(block, dict) or not block:
        return
    st.adopt(TrackingState.from_config(block))
    refresh = ctx.widgets.get_or_none("_tr_refresh_controls")
    if callable(refresh):
        refresh()
    show_view(ctx, st.view)            # the stacked widget: the table for the Table view, the figure for the others
    tr_recompute(ctx)
