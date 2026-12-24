"""The Tracking page's part of ``agent.list_settings`` and of ``agent.describe``."""

from __future__ import annotations

from agent.protocol import ListSettings, jsonable
from review.data import track_store

from . import _agent_page as ap
from . import controller as trc


def tracking_settings(ctx, params: ListSettings) -> dict:
    """What can be set on one of the page's views (:data:`_agent_page.KINDS`), over the dataset's own groups, else over every
    well that has tracks."""
    view = ap.KINDS[params.kind]
    with ap.page_of(ctx, view) as page:
        if not trc.collect.page_wells(page):
            page.show_wells(track_store.record_wells(ctx.state.dataset.data_dir))
        page.measure(params.channel, None)
        page.collect({})
        page.need_something(named=False)
        page.draw()
        force = ap.InForce.put(page, params.settings)
        return jsonable({"kind": params.kind, "channel": params.channel, **page.settings().listed(params.group, force.defaults),
                         "settings_in_force": force.said()})


def tracks_described(ctx) -> dict:
    """Which wells have tracks, for ``describe_dataset``; with none, why and what makes them. Reads no track."""
    wells = track_store.record_wells(ctx.state.dataset.data_dir)
    note = f"{trc.NO_TRACKS.title}. {trc.NO_TRACKS.hint}" if not wells else (
        "Tracks follow single cells over time. draw_tracks draws them.")
    return {"wells": wells, "note": note}
