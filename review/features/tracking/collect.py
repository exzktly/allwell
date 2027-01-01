"""What the Tracking page draws from, collected one well at a time: which wells it is about, and what each one has.

Qt-free. :func:`selection_groups` is the one place the page asks which wells it is about (the rule every plot uses,
``plot_group_well_lists``). :func:`well_status` says whether a well's tracks can be drawn and, when they cannot, in
which words. :func:`collect_wells` reads one well's tracks at a time through ``review.data.track_join.load_for`` and
runs off the GUI thread (``controller.tr_recompute``); reading a well's tracks costs about 30 ms cold, so the page
reads only the wells it is about, when it first needs them, and a dataset load reads none.

A usable well's :class:`WellData` holds what every view draws from: the well's timepoints and their hours, the frame
interval and the display units, the per-track table with its first and last timepoint index, steps and inclusion, and
one row per cell that has a track. A well that is not usable holds its :class:`WellStatus` and nothing else.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np
import pandas as pd

from pipeline import track_tables as tt
from pipeline.tracking_launch import untracked_fields
from review.data import track_join, track_store
from review.features.tracking import units_compute
from review.features.tracking.time_compute import well_hours

#: The most characters of a launcher's reason a well's status phrase carries.
REASON_CHARS = 80


@dataclass(frozen=True)
class Group:
    """A plotted group: its display name, its colour, and the wells it draws (the page's wells only)."""

    name: str
    colour: str
    wells: tuple[str, ...]


@dataclass(frozen=True)
class WellStatus:
    """Whether a well's tracks can be drawn, and the phrase notices and captions use when they cannot.

    ``kind`` is ``usable`` (one or more fields are ``tracked`` or ``unverified``), ``stale`` (no field is usable
    and one or more are out of date), ``failed`` (every field failed or was skipped), ``untracked`` or
    ``unreadable``. ``reason`` is empty for a usable well. ``untracked`` holds ``(field, reason)`` for each field of a
    **usable** well that was skipped or failed, so the page can say which of its fields are not drawn.
    """

    kind: str
    reason: str = ""
    untracked: tuple[tuple[str, str], ...] = ()


@dataclass(frozen=True)
class WellData:
    """What the last collection holds for one well. A well that is not usable has its ``status`` and nothing else."""

    status: WellStatus
    timepoints: tuple[str, ...] = ()
    hours: Any = None
    interval: Any = None
    units: Any = None
    drift_corrected: bool = False
    table: Any = None
    cells: Any = None
    #: The per-cell column ``cells["value"]`` holds, so a figure names what it drew and not what is chosen now.
    column: str = ""


def _first_line(text: object, chars: int | None = REASON_CHARS) -> str:
    lines = str(text or "").strip().splitlines()
    return lines[0].strip()[:chars] if lines else ""


def _untracked_fields(record: dict) -> list[tuple[str, str, str]]:
    """``(field, status, reason)`` of each field the record says was skipped or failed, the reason cut to its first line
    but not shortened (:func:`_first_line`). The reading is :func:`pipeline.tracking_launch.untracked_fields`, which the run log uses too."""
    return [(fov, status, _first_line(reason, None)) for fov, status, reason in untracked_fields(record)]


def _field_reason(record: dict, status: str) -> str:
    """The first line of the reason of the first field (in field order) whose record status is *status*."""
    return next((reason[:REASON_CHARS] for _fov, field_status, reason in _untracked_fields(record) if field_status == status), "")


def well_status(tracks: track_store.WellTracks) -> WellStatus:
    """The :class:`WellStatus` of one well's tracks, built on ``track_store.well_kind`` and the fields' states."""
    kind, why = track_store.well_kind(tracks)
    if kind == "untracked":
        return WellStatus("untracked", why or "not tracked in this run")
    if kind == "unreadable":
        return WellStatus("unreadable", why)
    states = set(tracks.field_states.values())
    if states & {"tracked", "unverified"}:
        return WellStatus("usable", "", tuple((fov, reason) for fov, _status, reason in _untracked_fields(tracks.record or {})))
    if "stale" in states:
        return WellStatus("stale", "tracks are out of date")
    verb, status = ("failed", "failed") if "failed" in states or not states else ("skipped", "skipped")
    text = _field_reason(tracks.record or {}, status)
    return WellStatus("failed", f"tracking {verb} ({text})" if text else f"tracking {verb}")


def selection_groups(ctx) -> list[Group]:
    """The page's groups, from the wells ``plot_group_well_lists`` gives (never every well as a fallback).

    Built as the Nanowells page builds its own: a replicate set that has wells among the page's, in order, then each
    well in no set on its own, named by ``review.domain.group_names.named_groups`` and coloured as the other plots colour
    them (``plot_group_color``).
    """
    from review.domain.group_names import named_groups
    from review.data.data_loading import plot_group_color, plot_group_well_lists
    from review.domain.plot_members import plot_replicate_sets

    have = {w for _name, wells, _rset in plot_group_well_lists(ctx, fallback_to_all=False) for w in wells}
    if not have:
        return []
    sets = []
    for rset in plot_replicate_sets(ctx) or []:
        members = [w for w in rset.wells if w in have]
        if members:
            sets.append((rset, members))
    placed = {w for _rset, members in sets for w in members}
    solo_wells = sorted(have - placed)
    names = named_groups(ctx, sets, solo_wells)
    owners = [*(rset for rset, _members in sets), *solo_wells]
    groups = []
    for (name, members), owner in zip(names.items(), owners):
        colour = (plot_group_color(ctx, owner.name, owner) if not isinstance(owner, str)
                  else plot_group_color(ctx, owner, None))
        groups.append(Group(name, colour, tuple(members)))
    return groups


def page_wells(ctx) -> list[str]:
    """The wells the page is about, sorted, from :func:`selection_groups`."""
    return sorted({w for group in selection_groups(ctx) for w in group.wells})


def _links_by_key(rows: pd.DataFrame, links: pd.DataFrame) -> np.ndarray:
    """For each row of *rows*, the position of its cell in *links* (``-1`` for none), the field normalised on both
    sides as the cache projector does (``review.data.track_join``)."""
    from domain.image_identity import (
        FOV_COLUMN_NAMES, NUCLEUS_ID_COLUMN_NAMES, normalize_fov, resolve_identity_column,
    )
    from domain.text_columns import text_column

    tp_column = resolve_identity_column(rows, "timepoint") or "timepoint"
    id_column = resolve_identity_column(rows, *NUCLEUS_ID_COLUMN_NAMES)
    fov_column = resolve_identity_column(rows, *FOV_COLUMN_NAMES)
    if fov_column is None:
        fovs, link_fovs = [""] * len(rows), [""] * len(links)
    else:
        fovs = [normalize_fov(v) for v in text_column(rows, fov_column)]
        link_fovs = [normalize_fov(v) for v in links["fov"].astype(str)]
    if id_column is None:
        ids = np.full(len(rows), -1, dtype="int64")
    else:
        numbers = pd.to_numeric(rows[id_column], errors="coerce")
        ids = numbers.where(numbers.notna(), -1).astype("int64").to_numpy()
    wanted = pd.MultiIndex.from_arrays([fovs, text_column(rows, tp_column).tolist(), ids])
    have = pd.MultiIndex.from_arrays(
        [link_fovs, links["timepoint"].astype(str).tolist(), links["nucleus_id"].astype("int64").to_numpy()])
    if not have.is_unique:
        return np.full(len(rows), -1, dtype="int64")
    return have.get_indexer(wanted)


def _number(rows: pd.DataFrame, name: str) -> np.ndarray:
    """The column *name* of *rows* as floats, missing for every row when the dataset has no such column."""
    if name not in rows.columns:
        return np.full(len(rows), np.nan)
    return pd.to_numeric(rows[name], errors="coerce").to_numpy(dtype="float64")


def _well_cells(rows: pd.DataFrame, tracks: track_store.WellTracks, timepoints: tuple[str, ...],
                column: str) -> pd.DataFrame:
    """One row per cell of *rows* that has a track, with the columns :class:`WellData` documents (and ``spans_movie``,
    which :func:`_track_table` folds into the per-track table)."""
    from domain.image_identity import FOV_COLUMN_NAMES, resolve_identity_column
    from domain.text_columns import text_column

    from review.data.data_loading import df_included_mask

    rows = rows.reset_index(drop=True)
    has_track = rows["track_id"].notna().to_numpy() if "track_id" in rows.columns else np.zeros(len(rows), bool)
    included = np.asarray(df_included_mask(rows, include_gate=True), dtype=bool)
    fov_column = resolve_identity_column(rows, *FOV_COLUMN_NAMES)
    place = _links_by_key(rows, tracks.links)
    safe = np.maximum(place, 0)
    # a whole-volume run's links also carry each cell's Z position and, when its record stated both scales, its 3-D step in µm
    z_columns = [c for c in ("z_index", "step_um") if c in tracks.links.columns]
    corrected = {c: np.where(place >= 0, tracks.links[c].to_numpy(dtype="float64")[safe], np.nan)
                 if len(tracks.links) else np.full(len(rows), np.nan)
                 for c in ("corrected_row_px", "corrected_col_px", *z_columns)}
    index_of = {t: i for i, t in enumerate(timepoints)}
    tokens = text_column(rows, "timepoint").tolist() if "timepoint" in rows.columns else [""] * len(rows)
    index = np.array([index_of.get(t, -1) for t in tokens], dtype="int64")
    value = _number(rows, column)
    edited = (rows["track_edited"].fillna(False).astype(bool).to_numpy()
              if "track_edited" in rows.columns else np.zeros(len(rows), bool))
    cells = pd.DataFrame({
        "fov": text_column(rows, fov_column).tolist() if fov_column else [""] * len(rows),
        "timepoint": tokens,
        "index": index,
        "nucleus_id": np.nan_to_num(_number(rows, "nucleus_id"), nan=-1),
        "track_id": rows["track_id"].astype("Int64") if "track_id" in rows.columns else pd.array([pd.NA] * len(rows)),
        "parent_track_id": rows["parent_track_id"].astype("Int64") if "parent_track_id" in rows.columns
        else pd.array([pd.NA] * len(rows), dtype="Int64"),
        "root_track_id": rows["root_track_id"].astype("Int64") if "root_track_id" in rows.columns
        else pd.array([pd.NA] * len(rows), dtype="Int64"),
        "corrected_row_px": corrected["corrected_row_px"],
        "corrected_col_px": corrected["corrected_col_px"],
        **{c: corrected[c] for c in z_columns},
        "step_px": _number(rows, "step_px"),
        "shape_centroid_row": _number(rows, "shape_centroid_row"),
        "shape_centroid_col": _number(rows, "shape_centroid_col"),
        "area_px": _number(rows, "area_px"),
        "included": included,
        "track_edited": edited,
        "value": np.where(included, value, np.nan),
        "spans_movie": rows["spans_movie"].astype("boolean") if "spans_movie" in rows.columns
        else pd.array([pd.NA] * len(rows), dtype="boolean"),
    })
    keep = has_track & (index >= 0)                 # a cell of no track, or of a timepoint the well does not list
    cells = cells[keep].reset_index(drop=True)
    cells["track_id"] = cells["track_id"].astype("int64")
    cells["nucleus_id"] = cells["nucleus_id"].astype("int64")
    return cells


def _track_table(tracks: track_store.WellTracks, cells: pd.DataFrame, timepoints: tuple[str, ...]) -> pd.DataFrame:
    """The store's per-track table with ``first_index``, ``last_index`` and ``steps`` (last minus first), whether
    ``all_included`` / ``any_included`` of its cells are, and ``spans_movie`` (the first cell's, since it is a column
    of the links and the same for every cell of a track)."""
    table = tracks.table.reset_index(drop=True).copy()
    index_of = {t: i for i, t in enumerate(timepoints)}
    table["first_index"] = table["first_timepoint"].astype(str).map(index_of).astype("Int64")
    table["last_index"] = table["last_timepoint"].astype(str).map(index_of).astype("Int64")
    table["steps"] = table["last_index"] - table["first_index"]
    if len(cells):
        by_track = cells.groupby("track_id")
        all_in, any_in = by_track["included"].all(), by_track["included"].any()
        spans = by_track["spans_movie"].first()
    else:
        all_in = any_in = spans = pd.Series(dtype="object")
    ids = table["track_id"].astype("int64")
    table["all_included"] = ids.map(all_in).fillna(False).astype(bool)
    table["any_included"] = ids.map(any_in).fillna(False).astype(bool)
    table["spans_movie"] = ids.map(spans).astype("boolean")
    links = tracks.links
    if "z_index" in links.columns:
        # a whole-volume run's tracks: the planes each one spans, over all of its links (original plane indices)
        by_track_z = links.groupby("track_id")["z_index"]
        table["z_first"], table["z_last"] = ids.map(by_track_z.min()), ids.map(by_track_z.max())
    return table


def _well_data(ctx, well: str, tracks, status: WellStatus, column: str, acquisition, why: str) -> WellData:
    from review.data.data_loading import get_rows
    from review.domain.acquisition_time import label_hours, recorded_hours
    from review.domain.track_time import frame_interval

    record = tracks.record or {}
    timepoints = tuple(str(t) for t in record.get("timepoints") or ())
    provenance = record.get("provenance") if isinstance(record.get("provenance"), dict) else {}
    recorded, labels = recorded_hours(acquisition, timepoints)[0], label_hours(timepoints)
    interval = frame_interval(timepoints, recorded=recorded, labels=labels,
                              typed_min=provenance.get("frame_interval_min"))
    hours = well_hours(timepoints, recorded=recorded, labels=labels, interval=interval)
    pixel, pixel_why = units_compute.pixel_size_um(acquisition, timepoints, record_why=why)
    tracked_with = track_store.record_pixel_size(record)
    if tracked_with is not None:
        # the pixel size the tracks were computed with (the run's own, a typed one included), 2-D or volume: one size for the page,
        # the run and the tracks; the acquisition record's is the fallback when the tracking record states none
        pixel, pixel_why = tracked_with, ""
    parameters = record.get("parameters") if isinstance(record.get("parameters"), dict) else {}
    axes = parameters.get("drift_axes") or tt.DRIFT_AXES        # a record from before the key was written: XY, as every run does
    reason = parameters.get("distances_3d_reason")
    cells = _well_cells(get_rows(ctx, well), tracks, timepoints, column)
    return WellData(
        status=status,
        timepoints=timepoints,
        hours=None if hours is None else tuple(hours),
        interval=interval,
        units=units_compute.make_units(
            pixel, pixel_why, interval, volume=track_store.is_volume_record(record),
            um_per_plane_index=track_store.record_z_scale(record),
            distances_3d_reason=reason if isinstance(reason, str) and reason else None,
            drift_axes=tuple(axes) if provenance.get("drift_correction") else None,
            scales_recorded=bool(track_store.record_scales(record))),
        drift_corrected=bool(provenance.get("drift_correction")),
        table=_track_table(tracks, cells, timepoints),
        cells=cells.drop(columns=["spans_movie"]),
        column=column,
    )


def collect_wells(ctx, wells, column: str) -> dict[str, WellData]:
    """Each of *wells*' tracks read and judged, one well at a time, with the values of *column* on each cell.

    Called off the GUI thread. The acquisition record is read once for the collection. A well that is not usable has
    its status and nothing else.
    """
    from review.domain.acquisition_time import read_acquisition_record

    acquisition, why = read_acquisition_record(ctx.state.dataset.data_dir)
    out: dict[str, WellData] = {}
    for well in wells:
        tracks = track_join.load_for(ctx, well)
        status = well_status(tracks)
        out[well] = (_well_data(ctx, well, tracks, status, column, acquisition, why)
                     if status.kind == "usable" else WellData(status=status))
    return out
