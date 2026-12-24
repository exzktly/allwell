"""``agent.list_settings``: what can be set on one of the six plots, read off the plot as ``draw_plot`` would draw it, or on
the pages that say how groups are tested and which cells count.

The plot is drawn, because what it offers depends on it: its groups, its channel's properties, which panel a control
belongs to, what another setting hides. Nothing is saved and the app is put back. Asked without a group the answer is the
names alone, a few hundred words; asked for one it has everything about those.
"""

from __future__ import annotations

from typing import get_args

from agent.protocol import DrawPlot, Group, ListSettings, NanowellKind, Refused, jsonable, need
from agent.settings import Settings
from review.core.lazy import lazy
from review.domain.batch_models import BarGroup
from review.domain.plot_members import plot_replicate_sets

from ._draw_params import KINDS
from ._drawn_gates import every_gate
from ._quality_page import defaults as quality_defaults
from ._quality_page import settings as quality_page
from ._settings import InForce
from ._stats_page import NEEDS, channel_entries, shown_channel, tests_listed
from ._stats_page import defaults as statistics_defaults
from ._stats_page import page as statistics_page
from .describe import _cutoffs, _gates
from .draw import channels_shown, drawing

_numeric_variables = lazy("review.features.response.controller", "numeric_variables")


def list_settings(ctx, params: ListSettings) -> dict:
    if params.kind in get_args(NanowellKind):
        listed = ctx.features.query("agent.nanowell_settings", ctx, params, default=None)
        if listed is None:
            raise Refused("This build of All-Well has no Nanowells page.")
        return listed
    if params.kind not in KINDS:
        return jsonable(_of_a_page(ctx, params))
    if not ctx.state.channel.fluor_channels:
        raise Refused("This dataset has no channel to plot.")
    with drawing(ctx, _a_figure(ctx, params)) as d:
        channel, force = channels_shown(ctx, params.kind)[0], InForce.on(d.page, params.settings)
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
    channels = channel_entries(ctx)
    if params.kind == "Statistics" and channels:
        channel = need(params.channel or shown_channel(ctx), list(channels), "channel")
        groups = [BarGroup(rset.name, solo_wells=list(rset.wells)) for rset in plot_replicate_sets(ctx)]
        tests = [row["test"] for row in tests_listed()]
        test = need(params.settings.get("test", tests[0]), tests, "test")
        with statistics_page(ctx, channel=channel, test=test, groups=groups) as page:
            before, given = page.values(), {name: v for name, v in params.settings.items() if name != "test"}
            page.apply(given)
            out = _listed(page, params, statistics_defaults(before))
            for row in out.get("settings", []):
                # The page's picker reads as its first entry, which nobody chose: a test needs it given.
                if row["name"] in NEEDS.values() and row["name"] not in given:
                    row.update(value=None, default=None)
            return {**out, "channel": channel, "tests": tests_listed(),
                    "settings_in_force": page.not_default(given, statistics_defaults(before), before)}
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


def _listed(page: Settings, params: ListSettings, defaults: dict) -> dict:
    if params.group is None:
        return {"kind": params.kind, "groups": page.groups(), "set_by_a_field": dict(page.fields)}
    return {"kind": params.kind, "settings": page.in_group(params.group, defaults)}


def _a_figure(ctx, params: ListSettings) -> DrawPlot:
    """The figure the plot's page has, on the channel asked for."""
    spec = KINDS[params.kind]
    wells = [] if spec.no_groups or plot_replicate_sets(ctx) or ctx.state.selection.selected_wells else sorted(
        ctx.state.dataset.well_paths or {})
    if spec.takes_variable and not _numeric_variables(ctx):
        raise Refused(f"{params.kind} needs a sample variable with numeric values, and this dataset has none.")
    return DrawPlot(
        kind=params.kind, channel=params.channel,
        # A dataset with no group yet still has settings to list.
        groups=[Group("every well", wells)] if wells else [])
