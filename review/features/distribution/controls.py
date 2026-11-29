"""The Distribution page's controls as specs (``ui.controls``): Timepoint on the band, Pool replicates on its
Replicates page, and Mode, Bins, Layout and the two log axes on its Appearance page.

What each control is is written here once; ``tab_view.build_distribution_tab`` renders the specs into their homes
and one :class:`ui.controls.binding.Binder` keeps them on the state. :class:`DistributionStore` is the only place
that knows how a path maps onto ``DistributionState``, the shared focus timepoint and the figure's log-axis
preferences, and the controller reads the same state through it — never a widget.
"""

from __future__ import annotations

from typing import Any

from ui.controls import spec as k
from ui.controls.spec import ControlSpec, Option
from ui.text_roles import NOT_SET

#: How the distribution is drawn, as the Mode list names it (and as a saved view stores it).
MODES = ("Histogram", "Histogram + KDE", "KDE only", "CDF", "Violin (per group)", "Histogram (per group)")
#: Histogram layout: every group overlaid on one axis, or one axis per group stacked. Only the two histogram modes
#: read it; the renderer ignores it for KDE only, CDF and the violins.
LAYOUTS = ("Overlay", "Faceted (one per group)")
#: Qt's spin box tops out at ``INT_MAX``, which is as close to "no upper limit" as it goes: a fine-grained histogram
#: is a fair request when a distribution sits in a narrow part of the channel's range.
MAX_BINS = 2_147_483_647

POOL_TIP = ("On: each replicate set is one series of its wells' pooled values.\n"
            "Off: each well of a replicate set is drawn as its own series.")
NO_REPLICATE_SET = "No replicate set is on the plate, so every series is already one well."
NO_TIMEPOINT = "No timepoint is loaded."


class DistributionStore:
    """The Distribution page's state as paths."""

    def __init__(self, ctx) -> None:
        self.ctx = ctx

    @property
    def st(self):
        return self.ctx.state.distribution

    def read(self, path: str) -> Any | None:
        from review.features.distribution import controller as dc
        from review.features.distribution._pooled import pool_replicates

        ctx = self.ctx
        if path == "distribution.timepoint":
            return dc.shown_timepoint(ctx)
        if path == "distribution.mode":
            return self.st.mode
        if path == "distribution.layout":
            return self.st.layout
        if path == "distribution.bins":
            return int(self.st.bins or 40)
        if path == "distribution.log_x":
            return dc.get_distribution_axis_log(ctx, "x")
        if path == "distribution.log_y":
            return dc.get_distribution_axis_log(ctx, "y")
        if path == "distribution.pool_replicates":
            return pool_replicates(ctx)
        raise KeyError(path)

    def write(self, path: str, value) -> None:
        from review.features.distribution import controller as dc

        ctx = self.ctx
        if path == "distribution.timepoint":
            dc.set_timepoint(ctx, value)
            return
        if path in ("distribution.log_x", "distribution.log_y"):
            dc.set_distribution_axis_log(ctx, path[-1], bool(value))
        else:
            setattr(self.st, path.split(".", 1)[1], value)
        dc.redraw_distribution(ctx)

    def has_replicate_sets(self) -> bool:
        from review.domain.plot_members import plot_replicate_sets

        return any(not getattr(r, "solo", False) for r in plot_replicate_sets(self.ctx))


def _timepoint_options(s: DistributionStore) -> list[Option]:
    from review.data.data_loading import get_all_timepoints

    try:
        tps = get_all_timepoints(s.ctx)
    except (KeyError, AttributeError, TypeError, ValueError):
        tps = []
    if not tps:
        return [Option(None, NOT_SET)]
    return [Option(float(tp), f"{tp:g}") for tp in tps]


def _timepoint_disabled(s: DistributionStore) -> str | None:
    return NO_TIMEPOINT if _timepoint_options(s)[0].value is None else None


def _pool_disabled(s: DistributionStore) -> str | None:
    try:
        return None if s.has_replicate_sets() else NO_REPLICATE_SET
    except (KeyError, AttributeError, TypeError):
        return NO_REPLICATE_SET


SPECS: tuple[ControlSpec, ...] = (
    ControlSpec(id="timepoint", kind=k.CHOICE, label="Timepoint", place=k.band(), bind="distribution.timepoint",
                options=_timepoint_options, disabled=_timepoint_disabled, compact=True,
                registry="_distribution_tp_cb"),
    # Pooling changes the numbers drawn — one series of the set's pooled values, or one per well — so it is a Data
    # page, "Replicates: Pooled ›", not a Display option (#1375).
    ControlSpec(id="pool", kind=k.SWITCH, label="Pool replicates", place=k.data("Replicates"),
                bind="distribution.pool_replicates", disabled=_pool_disabled, tooltip=POOL_TIP,
                registry="_distribution_pool_cb"),
    # How the distribution is drawn is on the page's Appearance page, not the band (the user's decision, #1375): the
    # band keeps what is plotted on one row.
    ControlSpec(id="mode", kind=k.CHOICE, label="Mode", place=k.appearance("Display"), bind="distribution.mode",
                options=tuple(Option(m, m) for m in MODES), registry="_distribution_mode_cb"),
    ControlSpec(id="bins", kind=k.NUMBER, label="Bins", place=k.appearance("Display"), bind="distribution.bins",
                minimum=2, maximum=MAX_BINS, registry="_distribution_bins_spin"),
    ControlSpec(id="layout", kind=k.CHOICE, label="Layout", place=k.appearance("Display"), bind="distribution.layout",
                options=tuple(Option(m, m) for m in LAYOUTS), registry="_distribution_layout_cb"),
    # Switches, not checkboxes: a row of the inspector that takes effect at once (design language, choosing a
    # control). The flag is the figure's own axis preference, which the Properties sidebar's X log toggle writes too.
    ControlSpec(id="log_x", kind=k.SWITCH, label="Log x axis", place=k.appearance("Axes"), bind="distribution.log_x",
                registry="_distribution_log_x_cb"),
    ControlSpec(id="log_y", kind=k.SWITCH, label="Log y axis", place=k.appearance("Axes"), bind="distribution.log_y",
                registry="_distribution_log_y_cb"),
)


def pool_summary(ctx) -> str:
    """The Replicates row's value: what the pool switch says."""
    from review.features.distribution._pooled import pool_replicates

    return "Pooled" if pool_replicates(ctx) else "Each well"
