"""What the Tracking page's controls say, read off its state, with no way to change it (``controls.py`` adds the writes).

Split out so that ``controller.py`` can read the Channel, Property and frame interval at module scope: the store that
*writes* a control calls the controller to collect or redraw, so a controller importing that store imported itself.
Everything here reads :class:`~review.features.tracking.state.TrackingState` and nothing else of this package.
"""

from __future__ import annotations

import statistics
from dataclasses import dataclass
from typing import Any

from ui.controls.spec import Option

from review.domain.track_time import Interval
from review.features.tracking._editor_choice import editor_preference
from review.features.tracking._lineage_reads import field_value, lineage_value
from review.features.tracking._units_page import hours_known
from review.features.tracking.state import VIEWS
from review.features.tracking.time_compute import resolve_steps


def channel_options(ctx) -> list[Option]:
    """The Channel list: ``plot_channel_options`` without the ratio entries.

    A ratio is not a column of the per-cell rows, and this page reads columns, so an option whose channel key is a
    ratio's (``review.domain.ratio_models.is_ratio_key``) is left out.
    """
    from review.core.channel_state_controller import plot_channel_options
    from review.domain.ratio_models import is_ratio_key

    keys = ctx.state.channel.label_to_channel_key
    return [o for o in plot_channel_options(ctx) if not is_ratio_key(keys.get(o.value))]


@dataclass(frozen=True)
class Chosen:
    """The Channel entry, Property label and per-cell column the page is about, after an empty or no-longer-offered
    choice has fallen back to the first Channel and to ``metric_choice``."""

    channel: str
    metric: str
    column: str


def chosen(ctx) -> Chosen:
    """What :class:`~review.features.tracking.state.TrackingState`'s ``channel`` and ``metric`` mean on this dataset."""
    from review.core.channel_state_controller import col_for_scatter_axis, metric_choice, metric_options
    from review.data.metric_labels import METRIC_LABEL_TO_KEY

    st = ctx.state.feature_slice("tracking")
    offered = [o.value for o in channel_options(ctx) if o.enabled and not o.heading and not o.separator]
    channel = st.channel if st.channel in offered else (offered[0] if offered else "")
    options = metric_options(ctx, channel_entry=channel, smfish_channel=channel)
    metric = metric_choice(ctx, st.metric, options)
    return Chosen(channel, metric, col_for_scatter_axis(ctx, channel, METRIC_LABEL_TO_KEY.get(metric, "mean_intensity")))


class TrackingReads:
    """The Tracking page's state as paths (the state's field names): a read is what the control shows."""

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
    def lineage_show(self) -> str:
        return self.st.lineage_show

    @property
    def chosen(self) -> Chosen:
        return chosen(self.ctx)

    @property
    def interval_hours(self) -> float | None:
        """The median of the usable wells' frame intervals in the last collection, or ``None`` unless every usable well
        has hours: a figure draws in hours only then (the controller's ``_hours_known``), so the boxes' unit follows it."""
        usable = [w for w in (self.st.data or {}).values() if w.status.kind == "usable"]
        if not hours_known(usable):
            return None
        hours = [w.interval.hours for w in usable if getattr(w.interval, "hours", None) is not None]
        return statistics.median(hours) if hours else None

    @property
    def interval(self) -> Interval | None:
        hours = self.interval_hours
        return None if hours is None else Interval(hours, "median", False)

    @property
    def min_steps(self) -> int:
        """The shortest track in frames spanned: the user's choice, or the default for this movie's interval."""
        return resolve_steps(self.st.min_steps, "min_steps", self.interval)

    @property
    def min_cycle_steps(self) -> int:
        """The shortest cell cycle counted, in frames: the user's choice, or the default for this movie's interval."""
        return resolve_steps(self.st.min_cycle_steps, "min_cycle_steps", self.interval)

    @property
    def msd_min_steps(self) -> int:
        """The shortest track the displacement is made from, in frames spanned: the user's choice, or the movie's default."""
        return resolve_steps(self.st.msd_min_steps, "msd_min_steps", self.interval)

    @property
    def max_lag_steps(self) -> int:
        """The longest lag the displacement is drawn to, in steps, at least 1: the user's choice, or the movie's default."""
        return max(1, resolve_steps(self.st.max_lag_steps, "max_lag_steps", self.interval))

    def read(self, path: str) -> Any:
        if path == "editor":
            return editor_preference()          # an app setting, not the page's state: it holds for every dataset
        if path == "channel":
            return self.chosen.channel
        if path == "metric":
            return self.chosen.metric
        if path == "lineage":
            return lineage_value(self.ctx)
        if path == "lineage_field":
            return field_value(self.ctx)
        if path == "min_steps":
            hours = self.interval_hours
            return round(self.min_steps * hours, 1) if hours else self.min_steps
        if path == "min_cycle_steps":
            hours = self.interval_hours
            return round(self.min_cycle_steps * hours, 1) if hours else self.min_cycle_steps
        if path in ("msd_min_steps", "max_lag_steps"):
            hours = self.interval_hours
            steps = getattr(self, path)
            return round(steps * hours, 1) if hours else steps
        return getattr(self.st, path)
