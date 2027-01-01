"""What a process with no running event loop, and no person, has to do for Review around a dataset load.

The desktop app gets both for free: its event loop delivers what a load's threads finish, and a person sees which view
settings the last dataset left behind. The agent worker (``allwell_agent.py``) blocks on its input between requests and
opens one dataset after another, so it calls these instead.
"""

from __future__ import annotations

import time

from PySide6.QtCore import QEvent
from PySide6.QtWidgets import QApplication

from review.core import background_read, idle_memory, progress_jobs

#: How long a load's background work may take before it is given up as failed.
SETTLE_LIMIT_S = 600.0


def _pump() -> None:
    QApplication.processEvents()
    # Deletions wait for an event loop that ``exec`` started, which here never comes. Left waiting, each open kept about
    # 1.1 MB for good; carried out, 0.1.
    QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def settle(ctx, limit_s: float = SETTLE_LIMIT_S) -> None:
    """Run the event loop until no gating pass, background job or background read is owed."""
    def owed() -> bool:
        reads = ctx.runtime.reads.jobs or {}
        return (idle_memory.busy(ctx) or progress_jobs.frames_busy(ctx)
                or any(background_read.running(ctx, key) for key in reads))

    deadline = time.monotonic() + limit_s
    _pump()
    while owed():
        if time.monotonic() > deadline:
            raise TimeoutError(f"All-Well was still working on the dataset after {limit_s:g} s.")
        time.sleep(0.01)
        _pump()


#: The state slices that hold a page's settings and nothing of a dataset's file.
_PAGES = ("bar", "scatter", "distribution", "response", "stats")


def forget_view(ctx) -> None:
    """Put every view setting back to the app's own before another dataset opens.

    A load clears what belongs to the dataset (gates, cutoffs, groups, subset) but keeps how the person likes to look at
    data, the replicate unit and the metric among it, unless the new dataset saved its own. In a window that is a
    preference; here it would make an answer about one dataset depend on which was opened before it.
    """
    from review.core.reset_scopes import reset_view
    from review.domain.state_defaults import restore_slice_defaults

    reset_view(ctx)
    # What the plots and the Statistics page are set to is theirs alone, and *Reset view* leaves some of it.
    for name in _PAGES:
        if (page := ctx.state.feature_slice(name)) is not None:
            restore_slice_defaults(page, name)
    # The bars' timepoint is remembered in a hidden list too, and is the first one ticked on the next dataset.
    if (shown := ctx.runtime.barplot.tp_cb) is not None:
        shown.clear()
    channel = ctx.state.channel
    fresh = type(channel)()
    channel.active_channel, channel.active_metric = fresh.active_channel, fresh.active_metric
    channel.sync_val_col()
