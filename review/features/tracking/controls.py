"""The Tracking page's controls as specs (``ui.controls``): the store that keeps them on the page's state, and the
option lists they offer.

:class:`TrackingStore` is the only place that knows how a control's path maps onto :class:`TrackingState`. :data:`SPECS`
is the list ``tab_view.build_tracking_tab`` renders into the band; it is empty until the views that own controls are
added, each of which adds its own to it, so the band is built from the same call from the first row.
"""

from __future__ import annotations

import statistics
from typing import Any

from ui.controls.spec import ControlSpec, Option

from review.features.tracking import controller as trc
from review.features.tracking.state import VIEWS

#: The controls rendered into the band, in order. Each view's controls join it with the view.
SPECS: tuple[ControlSpec, ...] = ()


def channel_options(ctx) -> list[Option]:
    """The Channel list: ``plot_channel_options`` without the ratio entries.

    A ratio is not a column of the per-cell rows, and this page reads columns, so an option whose channel key is a
    ratio's (``review.domain.ratio_models.is_ratio_key``) is left out.
    """
    from review.core.channel_state_controller import plot_channel_options
    from review.domain.ratio_models import is_ratio_key

    keys = ctx.state.channel.label_to_channel_key
    return [o for o in plot_channel_options(ctx) if not is_ratio_key(keys.get(o.value))]


class TrackingStore:
    """The Tracking page's state as paths: a read is the state's field, a write sets it and collects again."""

    def __init__(self, ctx) -> None:
        self.ctx = ctx

    @property
    def st(self):
        return self.ctx.state.feature_slice("tracking")

    @property
    def view(self) -> str:
        view = self.st.view
        return view if view in VIEWS else VIEWS[0]

    @property
    def interval_hours(self) -> float | None:
        """The median of the usable wells' frame intervals in the last collection, or ``None`` when no well has one."""
        data = self.st.data or {}
        hours = [w.interval.hours for w in data.values()
                 if w.status.kind == "usable" and getattr(w.interval, "hours", None) is not None]
        return statistics.median(hours) if hours else None

    def read(self, path: str) -> Any:
        return getattr(self.st, path)

    def write(self, path: str, value: Any) -> None:
        setattr(self.st, path, value)
        trc.tr_recompute(self.ctx)
