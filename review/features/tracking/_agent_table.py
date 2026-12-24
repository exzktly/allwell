"""``agent.list_tracks``: the Tracking page's table of tracks, or one track timepoint by timepoint.

The rows are the page's own (``_table_page.plan_table``), so they are what *Save track table* writes: the same text, with the
same empty cell for a value that was not computed. One track's timepoints are the cells the page collected, which the Traces
view draws a line through.
"""

from __future__ import annotations

import pandas as pd

from agent.protocol import ListTracks, Refused, jsonable, need

from . import _agent_page as ap
from . import _agent_values as av
from . import film_compute, table_compute
from ._agent_draw import page_says, rules_in_force, wells_left_out
from ._page_reads import chosen
from ._table_page import plan_table

#: The most rows one answer holds.
MAX_ROWS = 200
NOT_COMPUTED = "An empty cell was not computed; it is not zero."


def list_tracks(ctx, params: ListTracks) -> dict:
    if params.track is None and (params.channel is not None or params.metric is not None):
        raise Refused("channel and metric are what one track is measured in over time. Give track with them, or leave them out: "
                      "the table of tracks measures none.")
    if params.track is not None and (params.settings or params.sort_by is not None):
        raise Refused("settings and sort_by choose and order the rows of the table. Leave them out for one track.")
    if params.descending and params.sort_by is None:
        raise Refused("descending needs sort_by: the column to order the table by.")
    if not 1 <= params.rows <= MAX_ROWS:
        raise Refused(f"rows must be from 1 to {MAX_ROWS}, not {params.rows}.")
    if params.first_row < 1:
        raise Refused(f"first_row must be 1 or more, not {params.first_row}.")
    view = "table" if params.track is None else "traces"
    with ap.page_of(ctx, view, groups=params.groups or _well_of(ctx, params), cells=params.cells) as page:
        page.measure(params.channel, params.metric)
        page.collect({})
        page.need_something(named=bool(params.groups))
        said = _table(page, params) if params.track is None else _one(page, params)
        wells = av.usable(page)
        return jsonable({**said, **wells_left_out(page), "cells": av.cells_said(page, wells), "units": av.units_said(wells),
                         **rules_in_force(ctx)})


def _well_of(ctx, params: ListTracks) -> list:
    """The well of the track asked for, for a request that names no group: its number is of that well alone."""
    if params.track is None:
        return []
    from agent.protocol import Group

    need(params.track.well, sorted(ctx.state.dataset.well_paths or {}), "well of track")
    return [Group(name=params.track.well, wells=[params.track.well])]


# ── the table ────────────────────────────────────────────────────────────────
def _table(page: ap.AskedPage, params: ListTracks) -> dict:
    page.draw()
    force = ap.InForce.put(page, params.settings)
    table = plan_table(page, page.st)
    rows = [dict(zip(table.header, row)) for row in table.rows]
    if params.sort_by is not None:
        column = need(params.sort_by, list(table.header), "column in sort_by")
        filled = [r for r in rows if r[column]]
        number = table.numeric[table.header.index(column)]
        filled.sort(key=lambda r: table_compute.sort_key(r[column]) if number else r[column], reverse=params.descending)
        rows = filled + [r for r in rows if not r[column]]
    shown, where = _part(rows, params, "table")
    return {"table": {
        "columns": table.header, "rows": [list(r.values()) for r in shown], **where, "tracks_before_the_filters": table.n_all, "note": NOT_COMPUTED,
        **({"sorted_by": params.sort_by, "descending": params.descending} if params.sort_by is not None else {})},
        "page_says": page_says(page), "settings_in_force": force.said()}


def _part(rows: list, params: ListTracks, of: str) -> tuple[list, dict]:
    """The rows asked for, and which they are of how many."""
    start = params.first_row - 1
    if rows and start >= len(rows):
        raise Refused(f"first_row is {params.first_row}, and the {of} has {len(rows):,} rows.")
    shown = rows[start:start + params.rows]
    more = {"next_first_row": params.first_row + len(shown)} if start + len(shown) < len(rows) else {}
    return shown, {"first_row": params.first_row, "rows_in_all": len(rows), **more}


# ── one track ────────────────────────────────────────────────────────────────
def _one(page: ap.AskedPage, params: ListTracks) -> dict:
    page.follow(params.track)
    well, track_id = page.st.focus
    data, what = page.st.data[well], chosen(page)
    cells = data.cells[data.cells["track_id"] == track_id].sort_values("index")
    by_index = {int(row["index"]): row for row in cells.to_dict("records")}
    first, last = min(by_index), max(by_index)
    row = data.table[data.table["track_id"] == track_id].iloc[0]
    timepoints = [_timepoint(data, i, by_index.get(i), first=i == first) for i in range(first, last + 1)]
    shown, where = _part(timepoints, params, "track")
    return {"track": {
        "well": well, "track_id": track_id, "field": str(row["fov"]), "in_words": life(data, row, cells),
        "parent_track_id": _id(row["parent_track_id"]),
        "daughter_track_ids": list(film_compute.relatives(data.table, track_id).daughters),
        "lineage": _id(row["root_track_id"]), "channel": what.channel, "metric": what.metric,
        "timepoints": shown, **where}}


def _id(value) -> int | None:
    return None if pd.isna(value) else int(value)


def life(data, row, cells) -> str:
    """How the track began, ended and how long it is, in the track viewer's words."""
    units = data.units
    first, last = int(row["first_index"]), int(row["last_index"])
    return film_compute.facts_text(
        start=str(row["start"]), fate=str(row["fate"]), first_index=first, last_index=last, parent_id=_id(row["parent_track_id"]),
        n_frames=last - first + 1, hours_per_frame=units.hours_per_frame, generation=row["generation"], hours=data.hours,
        n_timepoints=len(data.timepoints), corrected=bool(cells["track_edited"].any()))


def _timepoint(data, index: int, cell: dict | None, *, first: bool) -> dict:
    """One timepoint of a track: its cell, what is measured in it, and how far it is from the track's last cell."""
    at = {"timepoint": str(data.timepoints[index]), "hours": None if data.hours is None else av.number(data.hours[index])}
    if cell is None:
        return {**at, "cell": None, "why": "the track has no cell here"}
    scale = data.units.um_per_px or 1.0
    step = cell.get("step_px")
    return {**at, "cell": int(cell["nucleus_id"]), "value": av.number(cell["value"]), "counts": bool(cell["included"]),
            "moved_in_x_and_y": None if first or step is None else av.number(None if pd.isna(step) else step * scale),
            "row_px": av.number(cell["corrected_row_px"]), "column_px": av.number(cell["corrected_col_px"])}
