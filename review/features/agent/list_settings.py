"""``agent.list_settings``: what can be set on one of the six plots, read off the plot as ``draw_plot`` would draw it, on a
kind of figure ``batch_export`` makes, read off its page, or on the pages that say how groups are tested, which cells count,
how images are laid out, and what the Multivariate and Spatial pages draw.

The plot is drawn, because what it offers depends on it: its groups, its channel's properties, which panel a control
belongs to, what another setting hides. Nothing is saved and the app is put back. Asked without a group the answer is the
names alone, a few hundred words; asked for one it has everything about those.
"""

from __future__ import annotations

from typing import get_args

from agent.protocol import DrawPlot, Group, ImageKind, ListSettings, NanowellKind, Refused, TrackingKind, jsonable, need
from agent.settings import Settings
from review.core.lazy import lazy
from review.core.timepoint_sync import plottable_timepoints
from review.domain.batch_models import BarGroup
from review.domain.plot_members import plot_replicate_sets

from . import draw_multivariate, draw_spatial
from ._batch_page import MODES, PAGE, Wanted, batch_page, need_kind
from ._draw_params import KINDS
from ._drawn_gates import every_gate
from ._image_page import list_of
from ._quality_page import defaults as quality_defaults
from ._quality_page import settings as quality_page
from ._settings import InForce
from ._stats_page import NEEDS, channel_entries, tests_listed
from ._stats_page import page as statistics_page
from .describe import _cutoffs, _gates
from .draw import drawing

_numeric_variables = lazy("review.features.response.controller", "numeric_variables")


def list_settings(ctx, params: ListSettings) -> dict:
    if params.kind in get_args(NanowellKind):
        listed = ctx.features.query("agent.nanowell_settings", ctx, params, default=None)
        if listed is None:
            raise Refused("This build of All-Well has no Nanowells page.")
        return listed
    if params.kind in get_args(TrackingKind):
        listed = ctx.features.query("agent.tracking_settings", ctx, params, default=None)
        if listed is None:
            raise Refused("This build of All-Well has no Tracking page.")
        return listed
    if params.kind in get_args(ImageKind):
        return jsonable(list_of(ctx, params))
    if params.kind.startswith(PAGE):
        return jsonable(_of_a_batch(ctx, params))
    if params.kind == "Playground":
        listed = ctx.features.query("agent.playground_settings", ctx, params, default=None)
        if listed is None:
            raise Refused("This build of All-Well has no Playground page.")
        return listed
    if params.kind == draw_multivariate.ABOUT.kind:
        return draw_multivariate.settings_of(ctx, params)
    if params.kind == draw_spatial.ABOUT.kind:
        return draw_spatial.settings_of(ctx, params)
    if params.kind not in KINDS:
        return jsonable(_of_a_page(ctx, params))
    channels = list(ctx.state.channel.fluor_channels)
    if not channels:
        raise Refused("This dataset has no channel to plot.")
    channel = params.channel or channels[0]
    with drawing(ctx, _a_figure(ctx, params, channel, channels)) as d:
        force = InForce.on(d.page, params.settings)
        settings = d.page.settings
        if params.settings:
            force.apply()
            d.page.ready()
        out = {"kind": params.kind, "channel": channel}
        out |= settings.listed(params.group, force.defaults) | {"settings_in_force": force.said()}
    return jsonable(out)


def _of_a_page(ctx, params: ListSettings) -> dict:
    """The settings that are no plot's: the tests', the quality filters', and the gates and cutoffs."""
    if params.kind == "Statistics" and ctx.features.get("Statistics") is None:
        raise Refused("This build of All-Well has no Statistics page, so it has no settings of one.")
    channels = list(channel_entries(ctx))
    if params.kind == "Statistics" and channels:
        channel = need(params.channel or channels[0], channels, "channel")
        groups = [BarGroup(rset.name, solo_wells=list(rset.wells)) for rset in plot_replicate_sets(ctx)]
        tests = [row["test"] for row in tests_listed()]
        test = need(params.settings.get("test", tests[0]), tests, "test")
        with statistics_page(ctx, channel=channel, test=test, groups=groups) as page:
            before, given = page.values(), {name: v for name, v in params.settings.items() if name != "test"}
            page.apply(given)
            out = _listed(page, params, before)
            for row in out.get("settings", []):
                # The page's picker reads as its first entry, which nobody chose: a test needs it given.
                if row["name"] in NEEDS.values() and row["name"] not in given:
                    row.update(value=None, default=None)
            return {**out, "channel": channel, "tests": tests_listed(),
                    "settings_in_force": page.not_default(given, before, before)}
    if params.channel is not None:
        raise Refused(f"{params.kind} does not depend on a channel. Leave it out.")
    if params.settings:
        raise Refused(f"Settings can be tried on a plot and on Statistics, not on {params.kind}. Give them in a request's cells.")
    if params.kind == "Quality filters":
        return {**_listed(quality_page(ctx), params, quality_defaults(ctx)),
                "note": "Give these in cells as quality, to draw_plot, compare_groups or save_cell_rules."}
    if params.group is not None:
        raise Refused("Cell Gating has no groups of settings. Leave group out.")
    return {"kind": params.kind, "gates": every_gate(ctx), "in_force": _gates(ctx), "cutoffs": _cutoffs(ctx),
            "note": "cells of draw_plot and compare_groups sets these for one request; save_cell_rules saves them."}


def _of_a_batch(ctx, params: ListSettings) -> dict:
    """The settings of one kind of figure of Batch Export, which are not those of the plot it exports."""
    if ctx.features.get("Batch Export") is None:
        raise Refused("This build of All-Well has no Batch Export.")
    kind = params.kind.removeprefix(PAGE)
    mode = MODES[kind]
    need_kind(ctx, kind)
    if mode.no_cells:
        if params.channel is not None:
            raise Refused(f"What can be set on {params.kind} does not depend on a channel, so leave channel out.")
        channels, channel = [""], ""
    else:
        channels = list(channel_entries(ctx))
        if not channels:
            raise Refused("This dataset has no channel to plot.")
        channel = need(params.channel or channels[0], channels, "channel")
    variables = _numeric_variables(ctx) if mode.needs_variable else []
    if mode.needs_variable and not variables:
        raise Refused(f"{kind} needs a sample variable with numeric values, and this dataset has none.")
    sets = {rs.name: list(rs.wells) for rs in plot_replicate_sets(ctx)} or {"every well": sorted(ctx.state.dataset.well_paths or {})}
    other = next((c for c in channels if c != channel), channel) if mode.two_channels else None
    wanted = Wanted(kind, {name: [name] for name in sets}, sets, list(plottable_timepoints(ctx)), channel, other,
                    settings=dict(params.settings), variable=variables[0].id if variables else "")
    with batch_page(ctx, wanted) as page:
        return {"kind": params.kind, "channel": channel or None, **page.settings.listed(params.group, page.defaults),
                "settings_in_force": page.said()}


def _listed(page: Settings, params: ListSettings, defaults: dict) -> dict:
    if params.group is None:
        return {"kind": params.kind, "groups": page.groups(), "set_by_a_field": dict(page.fields)}
    return {"kind": params.kind, "settings": page.in_group(params.group, defaults)}


def _a_figure(ctx, params: ListSettings, channel: str, channels: list[str]) -> DrawPlot:
    """The plainest figure of the kind: on one timepoint where it takes one, against the first other channel or dose."""
    spec = KINDS[params.kind]
    wells = [] if spec.no_groups or plot_replicate_sets(ctx) or ctx.state.selection.selected_wells else sorted(
        ctx.state.dataset.well_paths or {})
    variables = _numeric_variables(ctx) if spec.needs_variable else []
    if spec.needs_variable and not variables:
        raise Refused(f"{params.kind} needs a sample variable with numeric values, and this dataset has none.")
    return DrawPlot(
        kind=params.kind, channel=channel,
        # A dataset with no group yet still has settings to list.
        groups=[Group("every well", wells)] if wells else [],
        timepoints_h=plottable_timepoints(ctx)[:1] if spec.one_timepoint else [],
        channel_y=next((c for c in channels if c != channel), channel) if params.kind == "Scatter Plot" else None,
        variable=variables[0].name if variables else None)
