"""``agent.list_settings``: what can be set on one of the six plots, read off the plot as ``draw_plot`` would draw it.

The plot is drawn, because what it offers depends on it: its groups, its channel's properties, which panel a control
belongs to, what another setting hides. Nothing is saved and the app is put back. Asked without a group the answer is the
names alone, a few hundred words; asked for one it has everything about those.
"""

from __future__ import annotations

from agent.protocol import DrawPlot, Group, ListSettings, Refused, jsonable
from review.core.lazy import lazy
from review.core.timepoint_sync import plottable_timepoints
from review.domain.plot_members import plot_replicate_sets

from ._draw_params import KINDS
from ._settings import InForce
from .draw import drawing

_numeric_variables = lazy("review.features.response.controller", "numeric_variables")


def list_settings(ctx, params: ListSettings) -> dict:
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
        if params.group is None:
            out |= {"groups": settings.groups(),
                    "set_by_a_field": {name: said for name, said in settings.fields.items() if name in settings.every()},
                    "note": "Ask again with one of these groups for its settings' values, choices, ranges and help."}
        else:
            out["settings"] = settings.in_group(params.group, force.defaults)
        out["settings_in_force"] = force.said()
    return jsonable(out)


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
