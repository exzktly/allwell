"""The Response Curves page's controls as specs (``ui.controls``): X on its Curves page, and the Fit page's Model,
Top, Bottom and Compare EC50 to.

What each control is is written here once; ``tab_view.build_response_tab`` renders the specs into their homes and one
:class:`ui.controls.binding.Binder` keeps them on the state. :class:`ResponseStore` is the only place that knows how a
path maps onto ``ResponseState`` and the controller's setters (which redraw), and the controller, the saved view and
the exports read the same state through it — never a widget.

Channel and Property — this tab's own pair on the band — take their lists from ``channel_state_controller``
(``plot_channel_options``, ``metric_options``): the same entries every plot tab's combos hold.

**Series** and **Timepoints** are ``multi`` specs on ``MultiSelectButton``s the tab builds (plain faces, worded by the
controller) and adopts: the binder lists their options and keeps their ticks on the state, and the buttons open their
checkbox pages (``inspector_pages.open_multi_select``) through the controller's own openers.
"""

from __future__ import annotations

from util.timepoint import label as timepoint_label
from typing import Any

from ui.controls import spec as k
from ui.controls.binding import Binder
from ui.controls.spec import ControlSpec, Option

from review.core import channel_state_controller as csc
from review.core import fold_change_specs, statistics_specs
from review.features.response import controller as rc
from review.features.response.controller import fit_model_labels
from review.features.response.response_compute import FIT_NONE
from ui import theme

#: What the Compare EC50 to list says when nothing is compared.
NO_COMPARE_LABEL = "None"
NO_FIT_REASON = "Choose a fit model first: an EC50 shift compares two fitted curves."
ONE_SERIES_REASON = "Needs at least two series: an EC50 shift compares two curves."
#: The line above the plateau fields (a muted hint label, built by hand beside them).
PLATEAU_HINT = "Leave a plateau blank to fit it."


def _fit_text(value: float | None) -> str:
    """A pinned plateau as its field shows it; ``None`` (free) is an empty field."""
    return "" if value is None else f"{value:g}"


class ResponseStore:
    """The Response Curves page's state as paths."""

    def __init__(self, ctx) -> None:
        self.ctx = ctx

    @property
    def st(self):
        return self.ctx.state.feature_slice("response")

    def x_options(self) -> list[Option]:
        variables = rc.numeric_variables(self.ctx)
        if not variables:
            return [Option("", rc.NO_VARIABLE_HINT)]
        return [Option(v.id, rc.x_variable_label(v)) for v in variables]

    def channel_options(self) -> list[Option]:
        return csc.plot_channel_options(self.ctx)

    def metric_options(self) -> list[Option]:
        channel = rc.response_channel(self.ctx)
        return csc.metric_options(self.ctx, channel_entry=channel, smfish_channel=channel, include_fraction=True)

    def compare_options(self) -> list[Option]:
        offered = list(getattr(self.st, "compare_offered", ()) or ())
        return [Option("", NO_COMPARE_LABEL)] + [Option(sid, label) for label, sid in offered]

    def series_options(self) -> list[Option]:
        on_x = rc.selected_variable_id(self.ctx)
        return [Option(v.id, f"{v.name} ({v.unit})" if v.unit else v.name)
                for v in rc.series_variables(self.ctx) if v.id != on_x]

    def timepoint_options(self) -> list[Option]:
        return [Option(tp, timepoint_label(tp)) for tp in sorted(rc._tp_state(self.ctx).keys(), key=float)]

    def read(self, path: str) -> Any | None:
        if path.startswith("fc."):
            return fold_change_specs.read(self.ctx, path)
        if path in statistics_specs.PATHS:
            return statistics_specs.read(self.ctx, path)
        st = self.st
        if st is None:
            return None
        if path == "response.series":
            return rc.selected_series_ids(self.ctx)
        if path == "response.timepoints":
            state = rc._tp_state(self.ctx)
            return [tp for tp in sorted(state.keys(), key=float) if state.get(tp)]
        if path == "response.channel":
            return rc.response_channel(self.ctx)
        if path == "response.metric":
            return csc.metric_choice(self.ctx, rc.response_metric_label(self.ctx), self.metric_options())
        if path == "response.x":
            return st.x_variable_id
        if path == "response.fit_model":
            return rc.fit_settings(self.ctx)[0]
        if path in ("response.fit_top", "response.fit_bottom"):
            return _fit_text(getattr(st, path.split(".", 1)[1]))
        if path == "response.compare":
            # A saved reference the figure no longer draws compares nothing, and the list then says None
            # (``controller.response_shifts``): the control and the figure agree.
            chosen = str(st.compare_series_id or "")
            return chosen if chosen in {o.value for o in self.compare_options()} else ""
        raise KeyError(path)

    def write(self, path: str, value) -> None:
        ctx = self.ctx
        if path.startswith("fc."):
            fold_change_specs.write(ctx, path, value)
        elif path in statistics_specs.PATHS:
            statistics_specs.write(ctx, path, value)
        elif path == "response.series":
            rc.apply_series_choice(ctx, value or [])
        elif path == "response.timepoints":
            rc.apply_timepoint_choice(ctx, value or [])
        elif path == "response.channel":
            rc.on_response_channel_changed(ctx, str(value or ""))
        elif path == "response.metric":
            rc.on_response_metric_changed(ctx, str(value or ""))
        elif path == "response.x":
            st = self.st
            if st is not None:
                st.x_variable_id = str(value or "")
            rc.on_x_variable_changed(ctx)
        elif path == "response.fit_model":
            rc.set_fit_model(ctx, str(value or ""))
        elif path in ("response.fit_top", "response.fit_bottom"):
            rc.set_fit_bound(ctx, "top" if path.endswith("top") else "bottom", str(value or ""))
        elif path == "response.compare":
            rc.set_compare_series(ctx, str(value or ""))
        else:
            raise KeyError(path)


def _channel(s: ResponseStore) -> str:
    return rc.response_channel(s.ctx)


def _x_disabled(s: ResponseStore) -> str | None:
    return None if rc.numeric_variables(s.ctx) else rc.NO_VARIABLE_HINT


def _compare_disabled(s: ResponseStore) -> str | None:
    if rc.fit_settings(s.ctx)[0] == FIT_NONE:
        return NO_FIT_REASON
    return None if len(s.compare_options()) > 2 else ONE_SERIES_REASON


def fit_model_options() -> tuple[Option, ...]:
    return tuple(Option(model_id, label) for label, model_id in fit_model_labels())


SPECS: tuple[ControlSpec, ...] = (
    # This tab's **own** Channel and Property: only a tab that owns the pair can offer ``Fraction above threshold`` and
    # ``Events above threshold``, which are not columns. They fall back to the shared choice until the user touches
    # them. A ceiling on the width, so a long entry elides rather than widening the band past one row.
    ControlSpec(id="channel", kind=k.CHOICE, label="Channel", place=k.band(), bind="response.channel",
                options=lambda s: s.channel_options(), compact=True, max_width=theme.Metrics.form_label_w,
                tooltip="The channel this tab measures — its own, not the band's", registry="_response_ch_cb"),
    ControlSpec(id="metric", kind=k.CHOICE, label="Property", place=k.band(), bind="response.metric",
                options=lambda s: s.metric_options(), compact=True, max_width=theme.Metrics.form_label_w,
                disabled=lambda s: csc.metric_disabled_reason(s.ctx, channel_entry=_channel(s)),
                tooltip="What the curves measure, including the fraction and the number of cells above the ON cutoff — "
                        "which is set on Home → Cell Gating, since this tab measures its own channel rather than the "
                        "band's", registry="_response_metric_cb"),
    # What the curves run along: the Number variables only (a Text variable has nowhere to sit on a numeric axis).
    ControlSpec(id="x", kind=k.CHOICE, label="X", place=k.data("Curves"), bind="response.x",
                options=lambda s: s.x_options(), disabled=_x_disabled, compact=True, registry="_response_x_cb"),
    # The two pickers are buttons the tab builds and adopts (``tab_view``): their sections are their own, so no band or
    # form renders them as inline lists.
    ControlSpec(id="series", kind=k.MULTI, label="Series", place=k.data("Series"), bind="response.series",
                options=lambda s: s.series_options(), registry="_response_series_btn",
                tooltip="Split the members into one curve per combination of these variables' values — color carries "
                        "the series, dashes carry the timepoint. Pick more than one to cross them; None draws one "
                        "curve per timepoint."),
    ControlSpec(id="timepoints", kind=k.MULTI, label="Timepoints", place=k.data("Timepoints"),
                bind="response.timepoints", options=lambda s: s.timepoint_options(),
                registry="_response_tp_button"),
    ControlSpec(id="fit_model", kind=k.CHOICE, label="Model", place=k.data("Fit"), bind="response.fit_model",
                options=fit_model_options(), compact=True, registry="_response_fit_cb"),
    # A plateau the experiment already knows, shared across every curve on the figure; blank leaves it free. The
    # field's placeholder names it, so no caption sits beside it. ``extra["sample"]`` is the value the spec walk types.
    ControlSpec(id="fit_top", kind=k.TEXT, label="Top", place=k.data("Fit"), bind="response.fit_top",
                placeholder="Top — free", registry="_response_fit_top",
                label_hidden="its placeholder names it: Top — free", extra={"sample": "100"}),
    ControlSpec(id="fit_bottom", kind=k.TEXT, label="Bottom", place=k.data("Fit"), bind="response.fit_bottom",
                placeholder="Bottom — free", registry="_response_fit_bottom",
                label_hidden="its placeholder names it: Bottom — free", extra={"sample": "0"}),
    # Which series every other curve's EC50 is compared with; filled from the curves actually drawn.
    ControlSpec(id="compare", kind=k.CHOICE, label="Compare EC50 to", place=k.data("Fit"), bind="response.compare",
                options=lambda s: s.compare_options(), disabled=_compare_disabled, compact=True,
                tooltip="Report each curve's EC50 as a ratio of this series' EC50 at the same timepoint, with a 95% "
                        "interval",
                registry="_response_compare_cb"),
)


def binder_for(ctx) -> Binder:
    """The page's one binder (``_response_binder``), made on first ask: the tab builder and the Fit popover's builder
    both reach it, and neither is built first by contract."""
    binder = ctx.widgets.get_or_none("_response_binder")
    if binder is None:
        binder = ctx.widgets.register("_response_binder", Binder(ResponseStore(ctx)))
    return binder


def placed(home: str, section: str = "") -> list[ControlSpec]:
    return [s for s in SPECS if s.place.home == home and (not section or s.place.section == section)]
