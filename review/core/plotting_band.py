"""The Plotting band's Channel and Property, as control specs (``ui.controls``).

The two combos every plot page shares sit in the band above the canvas. What each one is is written here once: its label, the
entries it offers (``channel_state_controller.plot_channel_options`` and ``metric_options`` — the same lists every plot tab's
own combos hold), when the Property is greyed and why, and how a choice reaches the app (``set_active_channel`` and
``set_band_metric``). One :class:`ui.controls.binding.Binder`, registered as ``_plotting_binder``, keeps both on the channel
state; the controller re-reads it wherever the channel list, the active channel or the active metric changes, instead of
filling the combos by hand.
"""

from __future__ import annotations

from core.safe import swallow
from review.core import channel_state_controller as csc
from review.data.metric_labels import METRIC_KEY_TO_LABEL
from ui import theme
from ui.controls import spec as k
from ui.controls.binding import Binder
from ui.controls.build import render_band
from ui.controls.spec import ControlSpec, Option


class PlottingBandStore:
    """The band's Channel and Property as paths over the app's channel state."""

    def __init__(self, ctx) -> None:
        self.ctx = ctx

    def channel_entry(self) -> str:
        try:
            return csc.active_channel_label(self.ctx)
        except Exception:
            return ""

    def channel_options(self) -> list[Option]:
        return csc.plot_channel_options(self.ctx)

    def metric_options(self) -> list[Option]:
        return csc.metric_options(self.ctx, channel_entry=self.channel_entry(),
                                  smfish_channel=self.ctx.state.channel.active_channel)

    def read(self, path: str):
        if path == "plot.channel":
            return self.channel_entry() or None
        if path == "plot.metric":
            label = METRIC_KEY_TO_LABEL.get(self.ctx.state.channel.active_metric, "Mean Intensity")
            return csc.metric_choice(self.ctx, label, self.metric_options())
        raise KeyError(path)

    def write(self, path: str, value) -> None:
        with swallow("apply the Plotting band's choice"):
            if path == "plot.channel":
                csc.set_active_channel(self.ctx, csc.channel_key_for_label(self.ctx, str(value or "")))
            elif path == "plot.metric":
                csc.set_band_metric(self.ctx, str(value or ""))
            else:
                raise KeyError(path)


def _metric_reason(store: PlottingBandStore) -> str | None:
    return csc.metric_disabled_reason(store.ctx, channel_entry=store.channel_entry())


CHANNEL = ControlSpec(
    id="plotting_channel", kind=k.CHOICE, label="Channel", place=k.band(), bind="plot.channel",
    options=lambda s: s.channel_options(), compact=True, registry="_plotting_channel_cb")
#: A ceiling on the Property's width, so a long entry ("Fraction above threshold") elides rather than pushing the band to
#: two rows.
PROPERTY = ControlSpec(
    id="plotting_metric", kind=k.CHOICE, label="Property", place=k.band(), bind="plot.metric",
    options=lambda s: s.metric_options(), disabled=_metric_reason, compact=True,
    max_width=theme.Metrics.form_label_w, registry="_plotting_metric_cb")

SPECS: tuple[ControlSpec, ...] = (CHANNEL, PROPERTY)


def build_channel_property_controls(ctx, band) -> Binder:
    """Render Channel and Property into *band* and register their binder (``_plotting_binder``) and groups
    (``_plotting_channel_grp``, ``_plotting_metric_grp``)."""
    binder = ctx.widgets.register("_plotting_binder", Binder(PlottingBandStore(ctx)))
    bound = render_band(band, SPECS, binder, registry=ctx.widgets)
    for spec, name in ((CHANNEL, "_plotting_channel_grp"), (PROPERTY, "_plotting_metric_grp")):
        item = bound[spec.id]
        ctx.widgets.register(name, item.item if item.item is not None else item.widget)
    binder.refresh()
    return binder
