"""The Statistics page's band controls as specs (``ui.controls``): Channel, Statistic, Timepoint and Test, and the
three pickers a test may ask for — Control (Dunnett), Pair by / Factor (the paired tests, the two-way ANOVA) and the
second factor.

What each control is is written here once; ``tab_view.build_stats_results_panel`` renders the specs into the band and
one :class:`ui.controls.binding.Binder` (``_stats_binder``) keeps them on ``StatsState``. :class:`StatsStore` is the
only place that knows how a path maps onto it, and every write goes through ``controller.stats_on_test_change``,
because each of these decides what would be tested and so retires the result on screen. The run, the report and the
exports read the state through the controller's ``selected_*`` functions, never a widget.

The band's Property combo (a Calculated Val collapse and the smFISH gating, filled by the shared
``populate_metric_combo`` and kept with the app's active metric), its **Run test** primary, the comparison-group
editor (the plate, the group cards, Add group / Clear all / Load from replicates) and the report are still built by
hand.
"""

from __future__ import annotations

from typing import Any

from review.core import channel_state_controller as csc
from review.data.metric_labels import METRIC_KEY_TO_LABEL
from review.features.stats import controller as sc
from ui.controls import spec as k
from ui.controls.binding import Binder
from ui.controls.spec import ControlSpec, Option


class StatsStore:
    """The Statistics page's state as paths."""

    def __init__(self, ctx) -> None:
        self.ctx = ctx

    @property
    def st(self):
        return sc._stats_state(self.ctx)

    def needs(self) -> tuple:
        return tuple(sc.test_spec(sc.selected_test(self.ctx)).get("needs", ()))

    def read(self, path: str) -> Any | None:
        ctx = self.ctx
        if path == "stats.channel":
            return sc.selected_channel(ctx)
        if path == "stats.property":
            return csc.metric_choice(ctx, METRIC_KEY_TO_LABEL.get(ctx.state.channel.active_metric, "Mean Intensity"),
                                     self.property_options())
        if path == "stats.statistic":
            return sc.selected_statistic(ctx)
        if path == "stats.timepoint":
            return sc.selected_timepoint(ctx)
        if path == "stats.test":
            return sc.selected_test(ctx)
        if path == "stats.control":
            return sc.selected_control(ctx)
        if path in ("stats.var_a", "stats.var_b"):
            return sc.selected_variable(ctx, path[-1])
        raise KeyError(path)

    def property_entry(self) -> tuple[str, str]:
        """``(channel entry, its smFISH base)`` the Property list is shaped for: the Statistics channel, with the
        ``(spots)`` suffix stripped so the smFISH match works."""
        channel = sc.selected_channel(self.ctx)
        base = channel.split(" ")[0] if channel else self.ctx.state.channel.active_channel
        return channel, base

    def property_options(self) -> list[Option]:
        channel, base = self.property_entry()
        return csc.metric_options(self.ctx, channel_entry=channel, smfish_channel=base)

    def write(self, path: str, value) -> None:
        st = self.st
        if st is None:
            return
        if path == "stats.property":
            # The active metric is the app's, shared with the plot tabs: the handler retires the previous run,
            # validates an smFISH count against the channel and sets it.
            sc.on_stats_property_change(self.ctx, str(value or ""))
            return
        setattr(st, path.split(".", 1)[1], str(value if value is not None else ""))
        # Each of these decides what would be tested: the previous run no longer describes it, and the Property list
        # follows the channel. The handler refreshes the pickers (and so this binder).
        sc.stats_on_test_change(self.ctx)


def _options(values) -> list[Option]:
    return [Option(v, v) for v in values]


SPECS: tuple[ControlSpec, ...] = (
    ControlSpec(id="channel", kind=k.CHOICE, label="Channel", place=k.band(), bind="stats.channel",
                options=lambda s: [Option(o.value, o.label, o.enabled, o.tip) for o in csc.stats_channel_options(s.ctx)], registry="_stats_channel_cb"),
    # Which column drives the test. Its value is the app's active metric (a change here moves the plot tabs' Property too,
    # and one made there shows here); its list follows the Statistics channel, with a calculated value's single entry
    # and a greyed smFISH Count that says why (``channel_state_controller.metric_options``).
    ControlSpec(id="property", kind=k.CHOICE, label="Property", place=k.band(), bind="stats.property",
                options=lambda s: s.property_options(),
                disabled=lambda s: csc.metric_disabled_reason(s.ctx, channel_entry=s.property_entry()[0]),
                registry="_stats_property_cb"),
    ControlSpec(id="statistic", kind=k.CHOICE, label="Statistic", place=k.band(), bind="stats.statistic",
                options=tuple(Option(v, v) for v in sc.STATISTIC_LABELS), registry="_stats_statistic_cb"),
    # The timepoint is a test parameter like any other: it invalidates what had been run, as the rest do.
    ControlSpec(id="timepoint", kind=k.CHOICE, label="Timepoint", place=k.band(), bind="stats.timepoint",
                options=lambda s: _options(sc.timepoint_options(s.ctx)), compact=True, registry="_stats_tp_cb"),
    # From the controller's roster and nowhere else: a second list is how the combo comes to offer a test the run
    # branch has never heard of.
    ControlSpec(id="test", kind=k.CHOICE, label="Test", place=k.band(), bind="stats.test",
                options=tuple(Option(v, v) for v in sc.TEST_LABELS), registry="_stats_test_cb"),
    # The three pickers the newer tests need, each hidden until a test asks for it. Hidden rather than disabled: greying
    # a control states a rule the user can act on, and there is none here — a Welch t-test has no control group, and a
    # picker for one is not a thing they could satisfy. A hidden picker takes its caption with it (the band item).
    ControlSpec(id="control", kind=k.CHOICE, label="Control", place=k.band(), bind="stats.control",
                options=lambda s: [Option(v, label) for label, v in sc.control_options(s.ctx)],
                visible=lambda s: "control" in s.needs(), compact=True, registry="_stats_control_cb"),
    # "Pair by" for a paired test and "Factor" for a two-way one: the caption is renamed with the test
    # (``controller.refresh_stats_test_inputs``), since a spec's label is fixed.
    ControlSpec(id="var_a", kind=k.CHOICE, label=lambda s: "Factor" if "factor_a" in s.needs() else "Pair by",
                place=k.band(), bind="stats.var_a",
                options=lambda s: [Option(v, label) for label, v in sc._variable_choices(s.ctx)],
                visible=lambda s: any(n in s.needs() for n in ("pairing", "factor_a")), compact=True,
                registry="_stats_var_a_cb"),
    ControlSpec(id="var_b", kind=k.CHOICE, label="and", place=k.band(), bind="stats.var_b",
                options=lambda s: [Option(v, label) for label, v in sc._variable_choices(s.ctx)],
                visible=lambda s: "factor_b" in s.needs(), compact=True, registry="_stats_var_b_cb"),
)


def _run_test(ctx) -> None:
    """Run the test; a context with no Statistics runner (a bare page shell) has nothing to run."""
    run = ctx.runtime.stats.run
    if callable(run):
        run()


# Run is the band's one primary, in its action zone.
RUN = ControlSpec(id="run", kind=k.ACTION, label="Run test", place=k.band(), button=k.PRIMARY,
                  on_press=lambda s: _run_test(s.ctx), registry="_stats_run_btn")
SPECS = SPECS + (RUN,)


def binder_for(ctx) -> Binder:
    """The page's one binder (``_stats_binder``), made on first ask."""
    binder = ctx.widgets.get_or_none("_stats_binder")
    if binder is None:
        binder = ctx.widgets.register("_stats_binder", Binder(StatsStore(ctx)))
    return binder


def placed(*ids: str) -> list[ControlSpec]:
    return [s for s in SPECS if s.id in ids]
