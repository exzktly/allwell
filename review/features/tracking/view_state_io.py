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

#: The page's name in ``view_state``'s per-tab blocks (its registry descriptor's name).
_TAB = "Tracking"


def snapshot_tracking(ctx) -> dict:
    """The page's configuration. While a restored block still waits in ``view_state.pending`` (the page was not visited
    since the restore) the live slice holds only defaults, and ``view_state`` lays a live block over a pending one, so
    returning it would save those defaults in place of what was restored; nothing is returned and the pending block
    stands."""
    st = ctx.state.feature_slice("tracking")
    if st is None:
        return {}
    pending = getattr(getattr(getattr(ctx, "runtime", None), "view_state", None), "pending", None)
    if isinstance(pending, dict) and pending.get(_TAB):
        return {}
    return st.to_config()


def apply_tracking(ctx, block: dict) -> None:
    """Put a saved configuration back, refresh the band and collect again."""
    st = ctx.state.feature_slice("tracking")
    if st is None or not isinstance(block, dict) or not block:
        return
    st.adopt(TrackingState.from_config(block))
    st.restored = st.focus is not None
    refresh = ctx.widgets.get_or_none("_tr_refresh_controls")
    if callable(refresh):
        refresh()
    show_view(ctx, st.view)            # the stacked widget: the table for the Table view, the figure for the others
    tr_recompute(ctx)
