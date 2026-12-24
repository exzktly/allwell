"""Saving and restoring the Distribution page's choices.

The page's state is its ``DistributionState`` and the shared focus timepoint, which its controls show
(``controls.py``); a saved view is taken from that state and written back into it, never read off a widget or pushed
into one. Reached through the registry's ``view_state_io`` hook, so ``persistence`` never names this feature.

The block's keys and spellings are the ones saved views have always carried: the timepoint as its control names it
(``24`` for 24 h), the mode and layout as their lists name them.
"""

from __future__ import annotations

import logging
from typing import Any

from review.features.distribution import controller as dc
from review.features.distribution.controls import LAYOUTS, MODES
from review.features.distribution.state import MAX_BINS, MIN_BINS, DistributionState

_logger = logging.getLogger(__name__)


def snapshot_distribution(ctx) -> dict:
    dist = ctx.state.feature_slice("distribution")
    if dist is None:
        return {}
    out: dict[str, Any] = {"mode": dist.mode, "layout": dist.layout, "bins": int(dist.bins),
                           "log_x": bool(dist.log_x), "log_y": bool(dist.log_y),
                           "pool_replicates": bool(dist.pool_replicates)}
    tp = dc.shown_timepoint(ctx)
    if tp is not None:
        out["timepoint"] = f"{tp:g}"
    return out


def apply_distribution(ctx, state: dict) -> None:
    """Restore *state* into the page's state; what the saved view names that this dataset or build does not offer —
    a timepoint the plate lacks, a mode no longer listed — is left as it is."""
    from review.core.timepoint_sync import set_focus_tp

    dist = ctx.state.feature_slice("distribution")
    if dist is None:
        return
    if "timepoint" in state:
        try:
            tp = float(state["timepoint"])
        except (TypeError, ValueError):
            tp = None
        offered = [float(t) for t in dc.get_all_timepoints(ctx)]
        if tp is not None and any(abs(tp - t) < 1e-9 for t in offered):
            set_focus_tp(ctx, tp, emit=False)
    if str(state.get("mode", "")) in MODES:
        dist.mode = str(state["mode"])
    if str(state.get("layout", "")) in LAYOUTS:
        dist.layout = str(state["layout"])
    if "pool_replicates" in state:
        dist.pool_replicates = bool(state["pool_replicates"])
    if "bins" in state:
        bins = state["bins"]
        if isinstance(bins, (int, float)) and not isinstance(bins, bool) or str(bins).isdigit():
            dist.bins = int(min(max(MIN_BINS, float(bins)), MAX_BINS))
            if float(bins) > MAX_BINS:
                _logger.warning("Distribution: the saved view asks for %s bins, and the figure is drawn with %d, the most it takes.",
                                bins, MAX_BINS)
    for axis in ("x", "y"):
        if f"log_{axis}" in state:
            dc.set_distribution_axis_log(ctx, axis, bool(state[f"log_{axis}"]))
    dc.refresh_controls(ctx)


def reset_distribution(ctx) -> None:
    """The page's choices back to a new session's."""
    dist = ctx.state.feature_slice("distribution")
    if dist is None:
        return
    fresh = DistributionState()
    for name in ("bins", "pool_replicates", "mode", "layout"):
        setattr(dist, name, getattr(fresh, name))
    for axis in ("x", "y"):
        dc.set_distribution_axis_log(ctx, axis, False)
    dc.refresh_controls(ctx)
