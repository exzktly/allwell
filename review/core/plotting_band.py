"""The Plotting band's Channel and Property, and the two mode switches its Data rows open, as control specs
(``ui.controls``).

The two combos every plot page shares sit in the band above the canvas. What each one is is written here once: its label, the
entries it offers (``channel_state_controller.plot_channel_options`` and ``metric_options`` — the same lists every plot tab's
own combos hold), when the Property is greyed and why, and how a choice reaches the app (``set_active_channel`` and
``set_band_metric``). One :class:`ui.controls.binding.Binder`, registered as ``_plotting_binder``, keeps both on the channel
state; the controller re-reads it wherever the channel list, the active channel or the active metric changes, instead of
filling the combos by hand.

The two mode switches are specs on the same binder: **Observations** (*Cells* | *Nanowells*, ``plot.observations``, what
a plot's points are) and **Points** (*Each observation* | *Per well*, ``plot.points``, the Scatter page's mode). Each is
the only thing on its Data page, so the page is built for the inspector each time its row opens and deleted when it
leaves (:func:`make_mode_row`); the rows read their value from the state, and the state's writers refresh the binder.
"""

from __future__ import annotations

from core.safe import swallow
from review.core import channel_state_controller as csc
from review.core import decoration_specs
from review.data.metric_labels import METRIC_KEY_TO_LABEL
from review.domain.observation import CELLS, NANOWELLS, OBSERVATION_LABELS
from ui import theme
from ui.controls import spec as k
from ui.controls.binding import Binder
from ui.controls.build import ColumnRows, render_band, render_rows
from ui.controls.spec import ControlSpec, Option

#: The Points switch's two modes, as the Scatter page names them (``ctx.state.scatter.mode``).
POINTS_LABELS = {"cells": "Each observation", "aggregate": "Per well"}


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
        if decoration_specs.is_path(path):
            return decoration_specs.read(self.ctx, path)
        if path == "plot.observations":
            return getattr(self.ctx.state.plot, "observations", CELLS)
        if path == "plot.points":
            return getattr(getattr(self.ctx.state, "scatter", None), "mode", None) or "cells"
        if path == "plot.channel":
            return self.channel_entry() or None
        if path == "plot.metric":
            label = METRIC_KEY_TO_LABEL.get(self.ctx.state.channel.active_metric, "Mean Intensity")
            return csc.metric_choice(self.ctx, label, self.metric_options())
        raise KeyError(path)

    def write(self, path: str, value) -> None:
        with swallow("apply the Plotting band's choice"):
            if decoration_specs.is_path(path):
                from review.core.group_by_controller import set_decoration_variable

                set_decoration_variable(self.ctx, decoration_specs.field_of(path), str(value or ""))
            elif path == "plot.observations":
                from review.core.observation_band import set_observations

                set_observations(self.ctx, str(value))
            elif path == "plot.points":
                # Through the feature's own hook, so the core never imports it; before the Scatter page is built there
                # is none, and the choice is not taken (the next refresh shows the mode the page holds).
                set_mode = getattr(getattr(self.ctx.runtime, "scatter", None), "set_mode", None)
                if set_mode is not None:
                    set_mode(str(value))
            elif path == "plot.channel":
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

#: What a plot's points are. Its page is titled Observations, which names it.
OBSERVATIONS = ControlSpec(
    id="plotting_observations", kind=k.SEGMENTED, label="Observations", place=k.data("Observations"),
    bind="plot.observations", options=tuple(Option(key, OBSERVATION_LABELS[key]) for key in (CELLS, NANOWELLS)),
    label_hidden="its page is titled Observations")
#: Whether the Scatter page draws each observation or one point per well. Its page is titled Points.
POINTS = ControlSpec(
    id="plotting_points", kind=k.SEGMENTED, label="Points", place=k.data("Points"), bind="plot.points",
    options=tuple(Option(key, label) for key, label in POINTS_LABELS.items()), label_hidden="its page is titled Points")
#: The mode switches, which have a page of their own each and are not rendered into the band.
MODE_SPECS: tuple[ControlSpec, ...] = (OBSERVATIONS, POINTS)


def plotting_binder(ctx) -> Binder:
    """The band's binder (``_plotting_binder``), made on first ask."""
    binder = ctx.widgets.get_or_none("_plotting_binder")
    if binder is None:
        binder = ctx.widgets.register("_plotting_binder", Binder(PlottingBandStore(ctx)))
    return binder


def make_mode_row(ctx, band, spec: ControlSpec, *, tooltip: str, summary):
    """A Data row whose page is the one mode switch *spec*: built for the inspector each time the row opens and deleted
    when it leaves. *summary* reads the row's value from the state. Returns the row's button."""
    from review.core import inspector_panels

    binder = plotting_binder(ctx)

    def build(panel, layout) -> None:
        render_rows(ColumnRows(panel, layout), [spec], binder)
        binder.refresh()

    row = inspector_panels.make_spec_panel(spec.label, band, build, ctx=ctx, tab="data", summary=summary)
    row.setToolTip(tooltip)
    binder.after_refresh(lambda: inspector_panels.refresh(row))
    return row


def build_channel_property_controls(ctx, band) -> Binder:
    """Render Channel and Property into *band* and register their binder (``_plotting_binder``) and groups
    (``_plotting_channel_grp``, ``_plotting_metric_grp``)."""
    binder = plotting_binder(ctx)
    bound = render_band(band, SPECS, binder, registry=ctx.widgets)
    for spec, name in ((CHANNEL, "_plotting_channel_grp"), (PROPERTY, "_plotting_metric_grp")):
        item = bound[spec.id]
        ctx.widgets.register(name, item.item if item.item is not None else item.widget)
    binder.refresh()
    return binder
