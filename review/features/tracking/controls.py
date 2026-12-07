"""The Tracking page's controls as specs (``ui.controls``): the store that keeps them on the page's state, and the
option lists they offer.

:class:`TrackingStore` is the only place that knows how a control's path maps onto :class:`TrackingState`. :data:`SPECS`
is the list ``tab_view.build_tracking_tab`` renders: the Traces view's Channel, Property, Time axis, Tracks and Shortest
track on the band, and its Panels, Lines drawn at most and three marks on the Display page. Each later view adds its own
to it. Channel and Property read another column and collect again (``controller.tr_recompute``); every other control
chooses among, or draws, what was collected and redraws (``controller.tr_redraw``).

A stored length of time is a whole number of steps (``time_compute``); the *Shortest track* box shows hours when the
movie's frame interval is known and frames when it is not, and stores steps either way.
"""

from __future__ import annotations

import statistics
from dataclasses import dataclass
from typing import Any

from ui.controls import spec as k
from ui.controls.spec import ControlSpec, Option

from review.domain.track_time import Interval
from review.features.tracking import controller as trc
from review.features.tracking.state import VIEWS
from review.features.tracking.time_compute import resolve_steps, steps_from_hours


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


#: Paths whose change collects again: only the column the cells' values are read from. Every other control is a choice
#: among what was collected or how it is drawn (which tracks, how long, which axis, which marks), so it redraws.
_RECOLLECT = frozenset({"channel", "metric"})


class TrackingStore:
    """The Tracking page's state as paths (the state's field names): a read is what the control shows, a write sets the
    field and collects again, or redraws when only how the numbers are drawn changed."""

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
    def chosen(self) -> Chosen:
        return chosen(self.ctx)

    @property
    def interval_hours(self) -> float | None:
        """The median of the usable wells' frame intervals in the last collection, or ``None`` when no well has one."""
        data = self.st.data or {}
        hours = [w.interval.hours for w in data.values()
                 if w.status.kind == "usable" and getattr(w.interval, "hours", None) is not None]
        return statistics.median(hours) if hours else None

    @property
    def interval(self) -> Interval | None:
        hours = self.interval_hours
        return None if hours is None else Interval(hours, "median", False)

    @property
    def min_steps(self) -> int:
        """The shortest track in steps: the user's choice, or the default for this movie's interval."""
        return resolve_steps(self.st.min_steps, "min_steps", self.interval)

    def read(self, path: str) -> Any:
        if path == "channel":
            return self.chosen.channel
        if path == "metric":
            return self.chosen.metric
        if path == "min_steps":
            hours = self.interval_hours
            return round(self.min_steps * hours, 1) if hours else self.min_steps
        return getattr(self.st, path)

    def write(self, path: str, value: Any) -> None:
        if path == "min_steps":
            hours = self.interval_hours
            value = steps_from_hours(value, hours) if hours else max(0, round(value))
        setattr(self.st, path, value)
        (trc.tr_recompute if path in _RECOLLECT else trc.tr_redraw)(self.ctx)


# ── the option lists and the reasons ────────────────────────────────────────────────────────────────────────

def _traces(s: TrackingStore) -> bool:
    return s.view == "traces"


def _channel_options(s: TrackingStore) -> list[Option]:
    return channel_options(s.ctx)


def _metric_options(s: TrackingStore) -> list[Option]:
    from review.core.channel_state_controller import metric_options

    channel = s.chosen.channel
    return metric_options(s.ctx, channel_entry=channel, smfish_channel=channel)


def _metric_disabled(s: TrackingStore) -> str | None:
    from review.core.channel_state_controller import metric_disabled_reason

    return metric_disabled_reason(s.ctx, channel_entry=s.chosen.channel)


def _shortest_label(s: TrackingStore) -> str:
    return "Shortest track (h)" if s.interval_hours else "Shortest track (frames)"


def _shortest_step(s: TrackingStore) -> float:
    return s.interval_hours or 1


def _shortest_places(s: TrackingStore) -> int:
    return 1 if s.interval_hours else 0


CHANNEL_TIP = "The channel, or the shape feature, whose value each track's line follows."
PROPERTY_TIP = "What is measured in that channel: the value of each cell at each timepoint."
X_TIP = ("Acquisition time: x is the time of the timepoint. Since birth: each track starts at the division that made "
         "it, so only tracks born in the movie are drawn.")
TRACKS_TIP = "Which tracks are drawn: all of them, those that last the whole movie, or those born in it."
SHORTEST_TIP = ("The shortest track drawn. A track is as long as the time from its first timepoint to its last; one "
                "frame long is left out whatever this is. In hours when the movie's frame interval is known, in "
                "frames when it is not.")
PANELS_TIP = "One panel for each group, side by side on one y axis, or every group in one panel."
LINES_TIP = ("The most single tracks drawn, a random sample that stays the same on a redraw. The means use every "
             "track. 0 draws no single track.")

SPECS: tuple[ControlSpec, ...] = (
    # ── the band: what the Traces view draws ──
    ControlSpec(id="channel", kind=k.CHOICE, label="Channel", place=k.band(), bind="channel",
                options=_channel_options, visible=_traces, tooltip=CHANNEL_TIP, registry="_tr_channel_cb"),
    ControlSpec(id="metric", kind=k.CHOICE, label="Property", place=k.band(), bind="metric",
                options=_metric_options, visible=_traces, disabled=_metric_disabled, tooltip=PROPERTY_TIP,
                registry="_tr_metric_cb"),
    ControlSpec(id="x_mode", kind=k.SEGMENTED, label="Time axis", place=k.band(), bind="x_mode",
                options=(Option("time", "Acquisition time"), Option("since_birth", "Since birth")), visible=_traces,
                tooltip=X_TIP, registry="_tr_x_seg"),
    ControlSpec(id="tracks", kind=k.CHOICE, label="Tracks", place=k.band(), bind="tracks",
                options=(Option("all", "All tracks"), Option("whole_movie", "Whole movie only"),
                         Option("born", "Born in the movie")), visible=_traces, tooltip=TRACKS_TIP,
                registry="_tr_tracks_cb"),
    ControlSpec(id="min_steps", kind=k.NUMBER, label=_shortest_label, place=k.band(), bind="min_steps", minimum=0,
                maximum=9999, step=_shortest_step, decimals=_shortest_places, visible=_traces, tooltip=SHORTEST_TIP,
                registry="_tr_min_steps_spin"),
    # ── the Display page: how the view draws what was computed ──
    ControlSpec(id="panels", kind=k.SEGMENTED, label="Panels", place=k.appearance("Traces"), bind="panels",
                options=(Option("per_group", "One per group"), Option("together", "Together")), visible=_traces,
                tooltip=PANELS_TIP, registry="_tr_panels_seg"),
    ControlSpec(id="max_lines", kind=k.NUMBER, label="Lines drawn at most", place=k.appearance("Traces"),
                bind="max_lines", minimum=0, maximum=5000, visible=_traces, tooltip=LINES_TIP,
                registry="_tr_max_lines_spin"),
    ControlSpec(id="show_tracks", kind=k.SWITCH, label="Single tracks", place=k.appearance("Traces"),
                bind="show_tracks", visible=_traces, registry="_tr_show_tracks"),
    ControlSpec(id="show_well_means", kind=k.SWITCH, label="Well means", place=k.appearance("Traces"),
                bind="show_well_means", visible=_traces, registry="_tr_show_well_means"),
    ControlSpec(id="show_band", kind=k.SWITCH, label="Band: ± SD across wells", place=k.appearance("Traces"),
                bind="show_band", visible=_traces, registry="_tr_show_band"),
)
