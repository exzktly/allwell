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

The **ON threshold** row is a number spec on the same binder (:data:`ON_CUTOFF`, :func:`make_on_cutoff_row`): the active
channel's ON cutoff, whichever one the selected Property is measured against (``quick_edit_cutoff_is_count``) — the
spot-count cutoff, captioned *ON spots* (*ON voxels* for the voxel count of a whole-volume dataset), a whole number from −1, or the intensity cutoff, captioned *ON threshold*, to
one decimal place from 0. Its caption, range, places, tooltip and value are read from the state; a change writes
``set_on_cutoff``. Its page is built when the row is pressed and deleted when it leaves, and the row and its page are
titled what the caption says (#1385 review row C4).
"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QLabel

from core.safe import swallow
from core.weak_slot import weak_ctx_slot
from review.core import channel_state_controller as csc
from review.core import decoration_specs
from review.data.metric_labels import METRIC_KEY_TO_LABEL
from review.domain.observation import CELLS, NANOWELLS, OBSERVATION_LABELS
from ui import theme
from ui.controls import spec as k
from ui.controls.binding import Binder
from ui.controls.build import ColumnRows, adopt, render_band, render_rows
from ui.controls.spec import ControlSpec, Option
from widgets.stepper import Stepper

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

    def on_cutoff_is_count(self) -> bool:
        """Whether the ON threshold row edits the spot-count cutoff (the Property is a count) rather than the intensity
        one. The band edits the active channel's, so no channel is named."""
        return csc.quick_edit_cutoff_is_count(self.ctx, None)

    def read(self, path: str):
        if path == "plot.on_cutoff":
            return csc.quick_edit_cutoff(self.ctx, None)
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
            elif path == "plot.on_cutoff":
                csc.set_on_cutoff(self.ctx, value)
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
#: A ceiling on the Property's width, so a long entry elides rather than pushing the band to two rows; wide enough
#: that the entries it offers today are written whole.
PROPERTY = ControlSpec(
    id="plotting_metric", kind=k.CHOICE, label="Property", place=k.band(), bind="plot.metric",
    options=lambda s: s.metric_options(), disabled=_metric_reason, compact=True,
    max_width=theme.Metrics.band_choice_w, registry="_plotting_metric_cb")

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


#: The active channel's ON cutoff: the spot-count cutoff (ThreshCountOn, or ThreshSpots3DOn for the 3-D spot count) while the Property is a count, else the
#: intensity cutoff (ThreshFracOn). Caption, range, places and tooltip follow which one it is, so the number on screen is
#: always the number written.
ON_CUTOFF = ControlSpec(
    id="plotting_on_cutoff", kind=k.NUMBER, place=k.data("ON threshold"), bind="plot.on_cutoff",
    label=lambda s: csc.on_cutoff_caption(s.on_cutoff_is_count(), voxels=csc.quick_edit_cutoff_is_voxels(s.ctx, None)),
    tooltip=lambda s: csc.quick_edit_cutoff_tip(s.ctx, None),
    minimum=lambda s: -1.0 if s.on_cutoff_is_count() else 0.0, maximum=1e9, step=1.0,
    decimals=lambda s: 0 if s.on_cutoff_is_count() else 1)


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


def on_cutoff_summary(store: PlottingBandStore) -> str:
    """The ON threshold row's value: the cutoff as its box shows it (to the places in force)."""
    return f"{round(store.read('plot.on_cutoff'), ON_CUTOFF.decimals_for(store)):g}"


def make_on_cutoff_row(ctx, band):
    """The Plotting band's *ON threshold* row (``_plotting_thresh_frac_btn``): a Data row whose page is the one number
    :data:`ON_CUTOFF`, built for the inspector each time the row opens and deleted when it leaves. The row reads the
    cutoff from the state, and it and its page are titled what the caption says — *ON spots* for a spot count (#1385
    review row C4) — on every refresh of the band's binder. Returns the row's button."""
    import shiboken6

    from review.core import inspector_panels

    binder = plotting_binder(ctx)
    store = binder.store

    def build(panel, layout) -> None:
        # The app's Stepper, as the box has always been (stacked arrows, a value applied as it is typed), adopted on the
        # band's binder: its range and places follow the store through ``bindingSetBounds``.
        box = Stepper(value=0.0, minimum=0.0, maximum=ON_CUTOFF.maximum, single_step=1.0, decimals=1)
        box.pinWidth(theme.Metrics.stepper_w)
        box.setFocusPolicy(Qt.ClickFocus)          # never takes focus on its own, only on a click
        edit = getattr(box, "_edit", None)
        if edit is not None:
            edit.setFocusPolicy(Qt.ClickFocus)
        row = ColumnRows(panel, layout).add_row(ON_CUTOFF.label_for(store), box)
        caption = next(iter(row.findChildren(QLabel)), None)
        adopt(ON_CUTOFF, box, binder, item=row, label=caption)
        binder.refresh()

    row = inspector_panels.make_spec_panel(
        csc.on_cutoff_caption(False), band, build, ctx=ctx, tab="data", summary=lambda: on_cutoff_summary(store))
    # The tooltip the row has always carried: the intensity cutoff's. The page's box carries the one in force.
    row.setToolTip(csc.ON_INTENSITY_TIP)
    ctx.widgets.register("_plotting_thresh_frac_btn", row)

    def keep_current() -> None:
        if not shiboken6.isValid(row):
            return
        panel = inspector_panels.panel_of(row)
        if panel is not None:
            panel.title = ON_CUTOFF.label_for(store)
        inspector_panels.refresh(row)

    binder.after_refresh(keep_current)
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


def build_z_line(ctx, band) -> QLabel:
    """The static line saying what the loaded dataset's plots were measured on (``_plotting_z_line``), one label in the band's
    help row (``_plotting_notes``), as the Observations band's cells-only sentence is. It is built once for the shared band,
    so every leaf in ``features.sub_leaves("Plotting")`` has it with no list of tabs; :func:`refresh_z_line` sets its text and
    shows it only when :func:`review.core.z_note.measured_on_line` has something to say. It is never drawn on a canvas."""
    label = QLabel("")
    label.setProperty("textRole", "help")
    label.setWordWrap(True)
    label.setVisible(False)
    notes = ctx.widgets.get_or_none("_plotting_notes")
    if notes is not None and notes.layout() is not None:
        notes.layout().addWidget(label)
    else:
        band.add_scope("", label)
    ctx.widgets.register("_plotting_z_line", label)
    # Which wells a figure draws follows the selection and group visibility, so the line does too.
    # getattr: written for a caller that passes no context, or a partial one.
    bus = getattr(ctx, "bus", None)
    if bus is not None:
        bus.selection_changed.connect(weak_ctx_slot(ctx, lambda c, *_: refresh_z_line(c)))
    return label


def refresh_z_line(ctx, title: str | None = None) -> None:
    """Re-read the line from the loaded dataset and the wells the leaf *title* (the current one when ``None``) draws: called
    wherever the band follows a load or a leaf switch, and when the well or group selection changes."""
    import shiboken6

    label = ctx.widgets.get_or_none("_plotting_z_line")
    if label is None or not shiboken6.isValid(label):
        return
    from review.core.z_note import figure_wells, measured_on_line

    text = measured_on_line(ctx, figure_wells(ctx, title))
    label.setText(text)
    label.setVisible(bool(text))
