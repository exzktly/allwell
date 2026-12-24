"""The Nanowells page's part of ``agent.list_settings``: what can be set on a picture or a test of nanowells."""

from __future__ import annotations

from agent.protocol import ListSettings, Refused, jsonable
from review.domain.plot_members import plot_replicate_sets

from . import _agent_data as nd
from . import _agent_page as ap


def nanowell_settings(ctx, params: ListSettings) -> dict:
    """What *params* asks of one of :data:`_agent_page.KINDS`, over the dataset's own groups, else over all its wells."""
    if params.channel is not None:
        raise Refused(f"What can be set on {params.kind} does not depend on a channel, so leave channel out.")
    groups = {s.name: list(s.wells) for s in plot_replicate_sets(ctx) if s.wells} or {
        "every well": sorted(ctx.state.dataset.well_paths or {})}
    data = nd.read_tables(ctx, [w for wells in groups.values() for w in wells])
    about = ap.KINDS[params.kind]
    page = ap.AskedPage(ctx, ap.saved_state(ctx, data, groups, about), about)
    force = ap.InForce.put(page, params.settings)
    return jsonable({"kind": params.kind, "channel": None, **force.settings.listed(params.group, force.defaults),
                     "settings_in_force": force.said()})
