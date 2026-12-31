"""The numbers of a Tracking figure, for an agent's answer: read from what the renderer was given (``state.Drawn``).

**The unit is the well.** Each view makes one value a well from its tracks and a group's value from its wells, so that is what is
given, with how many tracks are behind each; the tracks of one well are never said to be samples. A value the page did not compute
is ``None``.

**An answer has a size.** Curves are thinned and long lists are cut, and how many were left out is said beside each.
"""

from __future__ import annotations

import math

import pandas as pd

from review.data.data_loading import df_included_mask, get_rows

from . import _units_page, collect, table_compute
from .motility_compute import MAX_PATHS

#: The most points of curves an answer carries, for the groups together and for the wells together.
MAX_POINTS = 400
#: The most wells, or tracks of a lineage, listed.
MAX_ROWS = 200
UNIT = ("The unit is the well: each well has one value, made from its tracks, and a group's value is the mean of its wells' values "
        "with the SD across wells. The tracks of one well are not independent samples, so their number is never an n for a test.")

ONE_FAMILY = "One family of cells from one well. It shows what these cells did and is no evidence of a difference between groups."
ONE_FIELD = ("The families of cells of one field of one well. They show what these cells did and are no evidence of a difference "
             "between groups.")


def number(value) -> float | None:
    """*value* to six digits, or ``None`` for one that is missing."""
    if pd.isna(value) or not math.isfinite(float(value)):
        return None
    return float(f"{float(value):.6g}")


def curve(columns: dict, most: int) -> dict:
    """``{"points": [...]}``, a point a row of *columns*; past *most* of them every n-th and the last."""
    n = len(next(iter(columns.values())))
    step = max(1, math.ceil((n - 1) / max(1, most - 1))) if n > most else 1
    index = sorted({*range(0, n, step), n - 1}) if n else []
    points = [{name: (int(values[i]) if name == "wells" else number(values[i])) for name, values in columns.items()} for i in index]
    return {"points": points, **({"points_left_out": n - len(index)} if len(index) < n else {})}


def cut(rows: list, name: str, most: int = MAX_ROWS) -> dict:
    return {name: rows[:most], **({f"{name}_left_out": len(rows) - most} if len(rows) > most else {})}


def spread(value) -> dict:
    """A group's ``(mean, sd, wells)``."""
    mean, sd, wells = value
    return {"mean": number(mean), "sd_across_wells": number(sd), "wells_with_a_value": wells}


def values_of(drawn, st) -> dict:
    """The numbers of *drawn*, by its view."""
    return {"traces": _traces, "lineage": _lineage, "divisions": _divisions, "motility": _motility}[drawn.view](drawn, st)


# ── the views ────────────────────────────────────────────────────────────────
def _traces(drawn, st) -> dict:
    data, groups, wells = drawn.data, [], []
    each = max(2, MAX_POINTS // max(1, len(data.group_means)))
    of_a_well = max(2, MAX_POINTS // max(1, len(data.well_means)))
    for name, (x, mean, sd, n) in data.group_means.items():
        columns = {"x": x, "mean": mean, "sd_across_wells": sd if sd is not None else [None] * len(x)}
        groups.append({"group": name, "wells": len(data.group_wells[name]), "tracks": data.group_tracks[name],
                       **curve({**columns, "wells": n if hasattr(n, "__len__") else [n] * len(x)}, each)})
        for well in data.group_wells[name]:
            if well in data.well_means:
                wx, wmean = data.well_means[well][:2]
                wells.append({"group": name, "well": well, "tracks": sum(1 for w, _t in data.tracks if w == well),
                              **curve({"x": wx, "mean": wmean}, of_a_well)})
    counts = data.counts
    out = {"tracks": {"kept": counts["kept"], "drawn_as_lines": counts["drawn"] if st.show_tracks else 0},
           **cut(groups, "groups"), **cut(wells, "wells")}
    if st.focus is not None and tuple(st.focus) in data.tracks:
        x, y = data.tracks[tuple(st.focus)][:2]
        out["track"] = {"well": st.focus[0], "track_id": st.focus[1], **curve({"x": x, "value": y}, MAX_POINTS)}
    return out


def _divisions(drawn, _st) -> dict:
    data = drawn.data
    each = max(2, MAX_POINTS // max(1, len(data.group_wells)))
    groups, wells = [], []
    for name, members in data.group_wells.items():
        counts, over_time = data.counts[name], data.curve.get(name)
        groups.append({
            "group": name, "wells": len(members), "cell_cycle": spread(data.cycle_value[name]),
            "fraction_of_starting_cells_that_divided": spread(data.fraction_value[name]),
            "tracks_born_at_a_division": counts.n_born, "complete_cycles": counts.n_complete, "cycles_too_short": counts.n_short,
            "starting_cells": counts.starting, "starting_cells_that_divided": counts.divided,
            "divisions_per_starting_cell": None if over_time is None else curve(
                {"x": over_time[0], "divisions_so_far": over_time[1]}, each)})
        for well in members:
            cycles = data.cycles[well]
            divided, starting = data.fraction[well]
            wells.append({"group": name, "well": well, "cell_cycle_median": number(data.median[well]),
                          "cycles": len(cycles.lengths), "fraction_divided": number(data.well_fraction[well]),
                          "starting_cells": starting, "starting_cells_that_divided": divided})
    return {"divisions": data.divisions, **cut(groups, "groups"), **cut(wells, "wells")}


def _motility(drawn, st) -> dict:
    data = drawn.data
    each = max(2, MAX_POINTS // max(1, len(data.group_wells)))
    groups, wells = [], []
    for name, members in data.group_wells.items():
        msd, kept = data.msd_curve.get(name), data.path_kept.get(name, 0)
        groups.append({
            "group": name, "wells": len(members),
            "speed": {**spread(data.speed_value[name]), "tracks": data.n_speed[name]},
            "straightness": {**spread(data.straightness_value[name]), "tracks": data.n_straightness[name]},
            "mean_squared_displacement": None if msd is None else curve({"lag": msd[0], "value": msd[1]}, each),
            "paths_drawn": min(kept, MAX_PATHS), "paths_kept": kept})
        for well in members:
            wells.append({"group": name, "well": well, "speed_median": number(data.speed_median[well]),
                          "tracks_with_a_speed": int(data.speed[well].notna().sum()),
                          "straightness_median": number(data.straightness_median[well])})
    out = {} if st.focus is None or st.focus[0] not in data.speed else {"track": {
        "well": st.focus[0], "track_id": st.focus[1], "speed": number(data.speed[st.focus[0]].get(st.focus[1])),
        "straightness": number(data.straightness[st.focus[0]].get(st.focus[1]))}}
    return {**out, "tracks": {"all": data.counts["all"], "kept_for_speed_and_straightness": data.counts["kept"],
                       "kept_for_displacement": data.counts["msd_kept"]},
            **cut(groups, "groups"), **cut(wells, "wells")}


def _lineage(drawn, st) -> dict:
    plan = drawn.data
    layout, table = plan.layout, st.data[plan.entry.well].table
    parents = {int(t): None if pd.isna(p) else int(p) for t, p in zip(table["track_id"], table["parent_track_id"])}
    rows = []
    for track, (x0, x1, _y) in sorted(layout.branches.items()):
        seen = [v for v in plan.values.get(track, ([], []))[1] if number(v) is not None]
        rows.append({"track_id": track, "parent_track_id": parents[track], "from": number(x0),
                     "to": number(x1), "fate": table_compute.FATE_WORDS.get(layout.fates.get(track), layout.fates.get(track)),
                     "mean_value": number(sum(map(float, seen)) / len(seen)) if seen else None})
    if plan.field is not None:
        root_of = dict(zip(table["track_id"].astype("int64"), table["root_track_id"]))
        rows = [{**row, "root_track_id": int(root_of[row["track_id"]])} for row in rows]
        return {"field_of_lineages": {"well": plan.entry.well, "field": plan.fov, "lineages_drawn": len(plan.field),
                                      "lineages_in_field": plan.in_field, "tracks": layout.counted,
                                      "divisions": layout.divisions},
                **cut([{"root_track_id": e.root, "tracks": e.tracks} for e in plan.field], "lineages"), **cut(rows, "branches")}
    return {"lineage": {"well": plan.entry.well, "field": plan.fov, "root_track_id": plan.entry.root, "tracks": layout.counted,
                        "divisions": layout.divisions, "generations": layout.generations}, **cut(rows, "branches")}


# ── what is behind them ──────────────────────────────────────────────────────
def usable(page) -> dict:
    return {w: page.st.data[w] for w in collect.page_wells(page) if page.st.data[w].status.kind == "usable"}


def units_said(wells: dict) -> dict:
    """The unit of lengths and times, the pixel size and frame interval behind them, and what is missing or uneven."""
    units = next(iter(_units_page.page_units(wells).values()))
    no_pixel = [w for w, d in wells.items() if d.units.um_per_px is None]
    no_interval = [w for w, d in wells.items() if d.hours is None or d.interval is None]
    notes = list(dict.fromkeys(note for d in wells.values() for note in d.units.notes))
    if no_pixel:
        notes.append(f"No pixel size is known for {_named(no_pixel)}, so lengths are in pixels and no speed is in µm.")
    if no_interval:
        notes.append(f"No frame interval is known for {_named(no_interval)}, so times are counted in frames and no speed is per hour.")
    drift = [w for w, d in wells.items() if not d.drift_corrected]
    if drift:
        notes.append(f"Movement of the stage was not corrected in {_named(drift)}, so it is part of the speeds and paths there.")
    return {"length": units.length, "time": units.time,
            "pixel_size_um": _by_value({w: d.units.um_per_px for w, d in wells.items()}),
            "frame_interval_h": _by_value({w: None if d.interval is None else d.interval.hours for w, d in wells.items()}),
            "frame_interval_from": _by_value({w: getattr(d.interval, "source", None) for w, d in wells.items()}),
            "frames_unevenly_spaced": any(getattr(d.interval, "uneven", False) for d in wells.values()), "notes": notes}


def _by_value(of: dict):
    """The one value every well has, or ``[{"value", "wells"}]`` where they differ."""
    said = {w: number(v) if isinstance(v, (int, float)) else v for w, v in of.items()}
    values = list(dict.fromkeys(said.values()))
    return values[0] if len(values) == 1 else [{"value": v, "wells": [w for w in said if said[w] == v]} for v in values]


def _named(wells: list[str]) -> str:
    return ", ".join(wells[:12]) + (f" and {len(wells) - 12} more wells" if len(wells) > 12 else "")


def cells_said(page, wells: dict) -> dict:
    """The cells that count, and how many of them are in a track."""
    counted = 0
    for well in wells:
        rows = get_rows(page, well)
        counted += int(sum(df_included_mask(rows, include_gate=True))) if rows is not None and len(rows) else 0
    linked = sum(int(d.cells["included"].sum()) for d in wells.values())
    return {"counted": counted, "in_a_track": linked, "in_no_track": counted - linked}
