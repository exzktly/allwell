"""The tables a tracked well is made of: derive, per-track table, files, key and node ids.

Everything tracking writes for a well lives in ``out/tracks/``. This module is the one place that knows
what is in those files and how the columns of one come from the columns of another, so the tracking step
(which writes them), Review (which re-derives after a correction) and the Datasets tools (which move them)
cannot drift apart. It imports the standard library, numpy and pandas and nothing else third-party; it is
Qt-free, and ``process_microscopy.py`` does not import it, so the pipeline process never loads pandas for it.

The cell addresses, the link table and the rules that number the tracks are defined once, in
:func:`derive_track_columns`:

* A cell's address is ``(fov, timepoint, nucleus_id)``, the same values the per-cell CSV holds. ``nucleus_id``
  is only unique within one frame, so a *link* names its predecessor by timepoint as well as by id.
* The stored columns are the link (``prev_timepoint``, ``prev_nucleus_id``) and the cell's corrected
  position. Every other column is derived from them, never trusted when it is already present.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence

import numpy as np
import pandas as pd

__all__ = [
    "LINK_COLUMNS",
    "LINK_DERIVED_COLUMNS",
    "LINK_KEY_COLUMNS",
    "LINK_STORED_COLUMNS",
    "TrackError",
    "TrackFormatError",
    "TrackFormatTooNew",
    "TrackingRefused",
    "add_positions",
    "cell_text",
    "derive_track_columns",
]


class TrackError(Exception):
    """Base of every error this module raises about a tracked well."""


class TrackFormatError(TrackError):
    """A file or table that cannot be read as what it claims to be, or a link table that contradicts itself."""


class TrackFormatTooNew(TrackError):
    """A record written by a newer format than this build reads.

    Deliberately not a subclass of :class:`TrackFormatError`, so a reader can catch the two apart in either
    order.
    """

    def __init__(self, found: int, supported: int):
        self.found = int(found)
        self.supported = int(supported)
        super().__init__(
            f"the tracks were written in format {self.found}; this version of All-Well reads up to "
            f"format {self.supported}"
        )


class TrackingRefused(TrackError):
    """An input the format cannot represent (for example a nucleus id too large to encode in a node id)."""


LINK_KEY_COLUMNS: tuple[str, ...] = ("fov", "timepoint", "nucleus_id")
LINK_STORED_COLUMNS: tuple[str, ...] = (
    "prev_timepoint",
    "prev_nucleus_id",
    "corrected_row_px",
    "corrected_col_px",
)
LINK_DERIVED_COLUMNS: tuple[str, ...] = (
    "track_id",
    "parent_track_id",
    "root_track_id",
    "generation",
    "track_n_cells",
    "spans_movie",
    "step_px",
)
LINK_COLUMNS: tuple[str, ...] = LINK_KEY_COLUMNS + LINK_STORED_COLUMNS + LINK_DERIVED_COLUMNS

# Decimal places the stored positions and the derived distances are rounded to, so that a file read back
# equals the frame written.
_POSITION_DECIMALS = 3


def cell_text(fov: object, timepoint: object, nucleus_id: object) -> str:
    """A cell's address as an error message names it: ``('001', 'T2', 5)``."""
    return f"({str(fov)!r}, {str(timepoint)!r}, {nucleus_id})"


def _link_frame(links: pd.DataFrame) -> pd.DataFrame:
    """A copy of *links* holding only the key and stored columns, in their documented dtypes."""
    missing = [c for c in LINK_KEY_COLUMNS + LINK_STORED_COLUMNS if c not in links.columns]
    if missing:
        raise TrackFormatError(f"the link table has no column {', '.join(missing)}")
    frame = pd.DataFrame(
        {
            "fov": links["fov"].astype("string"),
            "timepoint": links["timepoint"].astype("string"),
            "nucleus_id": links["nucleus_id"].astype("Int64"),
            "prev_timepoint": links["prev_timepoint"].astype("string"),
            "prev_nucleus_id": links["prev_nucleus_id"].astype("Int64"),
            "corrected_row_px": links["corrected_row_px"].astype("float64").round(_POSITION_DECIMALS),
            "corrected_col_px": links["corrected_col_px"].astype("float64").round(_POSITION_DECIMALS),
        }
    )
    return frame.reset_index(drop=True)


def _empty_derived() -> pd.DataFrame:
    """The empty frame :func:`derive_track_columns` returns for an empty table."""
    return pd.DataFrame(
        {
            "fov": pd.Series([], dtype="string"),
            "timepoint": pd.Series([], dtype="string"),
            "nucleus_id": pd.Series([], dtype="Int64"),
            "prev_timepoint": pd.Series([], dtype="string"),
            "prev_nucleus_id": pd.Series([], dtype="Int64"),
            "corrected_row_px": pd.Series([], dtype="float64"),
            "corrected_col_px": pd.Series([], dtype="float64"),
            "track_id": pd.Series([], dtype="Int64"),
            "parent_track_id": pd.Series([], dtype="Int64"),
            "root_track_id": pd.Series([], dtype="Int64"),
            "generation": pd.Series([], dtype="Int64"),
            "track_n_cells": pd.Series([], dtype="Int64"),
            "spans_movie": pd.Series([], dtype="boolean"),
            "step_px": pd.Series([], dtype="float64"),
        }
    )[list(LINK_COLUMNS)]


def _cell_at(frame: pd.DataFrame, position: int) -> str:
    row = frame.iloc[position]
    return cell_text(row["fov"], row["timepoint"], row["nucleus_id"])


def _resolve_predecessors(frame: pd.DataFrame, tp_idx: np.ndarray, index_of: Mapping[str, int]) -> np.ndarray:
    """For each row, the position of its predecessor row, or -1 when it has no link.

    *tp_idx* is each row's timepoint index. Raises :class:`TrackFormatError` for a link that names a timepoint
    outside the well, a link with only one of its two halves, a predecessor that is not a row of the table, and a
    predecessor that is not earlier.
    """
    n = len(frame)

    has_tp = frame["prev_timepoint"].notna().to_numpy()
    has_id = frame["prev_nucleus_id"].notna().to_numpy()
    half = has_tp != has_id
    if half.any():
        raise TrackFormatError(
            f"cell {_cell_at(frame, int(np.flatnonzero(half)[0]))} has only one of prev_timepoint and "
            "prev_nucleus_id"
        )
    linked = has_tp
    pred = np.full(n, -1, dtype=np.int64)
    if not linked.any():
        return pred

    prev_idx = frame["prev_timepoint"].map(index_of)
    bad = linked & prev_idx.isna().to_numpy()
    if bad.any():
        raise TrackFormatError(
            f"cell {_cell_at(frame, int(np.flatnonzero(bad)[0]))} links to a timepoint that is not one of "
            "the well's timepoints"
        )

    # The predecessor is the row with this cell's field, its prev_timepoint and its prev_nucleus_id.
    keys = frame[["fov", "timepoint", "nucleus_id"]].copy()
    keys["__row"] = np.arange(n, dtype=np.int64)
    wanted = pd.DataFrame(
        {
            "fov": frame["fov"],
            "timepoint": frame["prev_timepoint"],
            "nucleus_id": frame["prev_nucleus_id"],
            "__cell": np.arange(n, dtype=np.int64),
        }
    )[linked]
    found = wanted.merge(keys, on=["fov", "timepoint", "nucleus_id"], how="left")
    missing = found["__row"].isna().to_numpy()
    if missing.any():
        cell = int(found["__cell"].to_numpy()[np.flatnonzero(missing)[0]])
        raise TrackFormatError(
            f"cell {_cell_at(frame, cell)} links to a cell that is not in the table: "
            f"({frame['fov'].iloc[cell]!r}, {frame['prev_timepoint'].iloc[cell]!r}, "
            f"{int(frame['prev_nucleus_id'].iloc[cell])})"
        )
    cells = found["__cell"].to_numpy(dtype=np.int64)
    rows = found["__row"].to_numpy(dtype=np.int64)
    pred[cells] = rows

    not_earlier = linked & (tp_idx[np.where(linked, pred, 0)] >= tp_idx)
    if not_earlier.any():
        raise TrackFormatError(
            f"cell {_cell_at(frame, int(np.flatnonzero(not_earlier)[0]))} links to a cell that is not at an "
            "earlier timepoint"
        )
    return pred


def _roots_and_generations(parent: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Root track and generation of every track, by pointer jumping.

    *parent* is indexed by track id (index 0 is unused) and holds 0 for a track with no parent.
    """
    ids = np.arange(len(parent), dtype=np.int64)
    ancestor = np.where(parent > 0, parent, ids)
    depth = (parent > 0).astype(np.int64)
    while True:
        next_ancestor = ancestor[ancestor]
        if np.array_equal(next_ancestor, ancestor):
            return ancestor, depth
        depth = depth + depth[ancestor]
        ancestor = next_ancestor


def derive_track_columns(
    links: pd.DataFrame,
    well_timepoints: Sequence[str],
    *,
    field_timepoints: Mapping[str, Sequence[str]] | None = None,
) -> pd.DataFrame:
    """Every derived column of the links table, from the stored link and the corrected position.

    *links* is a link table: the key columns and the stored columns, one row per cell. *well_timepoints* is the
    well's ordered timepoints; a cell's timepoint index is the position of its token in it. The result is a new
    frame with all of :data:`LINK_COLUMNS`, ordered by field (plain string order), timepoint index and
    ``nucleus_id``; *links* is not modified, and derived columns already in it are recomputed.

    A cell continues its predecessor's track when the predecessor has exactly one successor; otherwise it starts
    a track, whose parent is the predecessor's track when there is a predecessor. A link across a missing
    timepoint follows the same rules. Tracks are numbered from 1 across the whole well in ascending order of
    ``(fov as a string, timepoint index of the track's first cell, that cell's nucleus_id)``: never in row order,
    and not with ``util.fov.sort_key``, so the numbering is the same whichever process derives it.

    ``spans_movie`` compares a track's first and last timepoints with its field's, which are the first and last
    of ``field_timepoints[fov]`` when that is given and otherwise the first and last among the field's rows.
    ``step_px`` is the distance from a cell's corrected position to its predecessor's, for every cell that has a
    link (a daughter's first cell included), from the rounded stored positions.

    Raises :class:`TrackFormatError`, naming the cell as ``(fov, timepoint, nucleus_id)``, for a required column
    that is missing, two rows with one address, a timepoint not in the well, a half-missing link, a link to a cell
    that is not a row, and a link to a cell that is not earlier.
    """
    frame = _link_frame(links)
    if frame.empty:
        return _empty_derived()
    index_of = {str(t): i for i, t in enumerate(well_timepoints)}

    dup = frame.duplicated(subset=list(LINK_KEY_COLUMNS), keep="first").to_numpy()
    if dup.any():
        raise TrackFormatError(f"two rows have the cell address {_cell_at(frame, int(np.flatnonzero(dup)[0]))}")

    # One ordering, whatever order the rows came in: field as a string, timepoint index, nucleus id.
    tp_idx0 = frame["timepoint"].map(index_of)
    if tp_idx0.isna().any():
        first = int(np.flatnonzero(tp_idx0.isna().to_numpy())[0])
        raise TrackFormatError(
            f"cell {_cell_at(frame, first)} has a timepoint that is not one of the well's timepoints"
        )
    fov_codes, fov_names = pd.factorize(frame["fov"].astype(object), sort=True)
    order = np.lexsort(
        (frame["nucleus_id"].to_numpy(dtype=np.int64), tp_idx0.to_numpy(dtype=np.int64), fov_codes)
    )
    frame = frame.iloc[order].reset_index(drop=True)
    fov_codes = fov_codes[order]

    tp_idx = tp_idx0.to_numpy(dtype=np.int64)[order]
    pred = _resolve_predecessors(frame, tp_idx, index_of)
    n = len(frame)
    linked = pred >= 0

    # How many cells name each cell as their predecessor: a cell with two or more has divided.
    successors = np.bincount(pred[linked], minlength=n)
    continues = linked.copy()
    continues[linked] = successors[pred[linked]] == 1

    # A track is the run of cells that continue one another; its head is the cell that starts it. Rows are in
    # numbering order, so the heads in row order are already in track order.
    track_of_head = np.cumsum(~continues)
    head = np.where(continues, pred, np.arange(n, dtype=np.int64))
    while True:
        jumped = head[head]
        if np.array_equal(jumped, head):
            break
        head = jumped
    track_id = track_of_head[head]
    n_tracks = int(track_of_head[-1])

    # A track's parent is the track of the predecessor of its head.
    parent = np.zeros(n_tracks + 1, dtype=np.int64)
    starts = np.flatnonzero(~continues & linked)
    parent[track_of_head[starts]] = track_id[pred[starts]]
    root, depth = _roots_and_generations(parent)

    n_cells = np.bincount(track_id, minlength=n_tracks + 1)

    # Spans the movie: first and last timepoint index of each track against its field's.
    first_idx = np.full(n_tracks + 1, np.iinfo(np.int64).max, dtype=np.int64)
    last_idx = np.full(n_tracks + 1, -1, dtype=np.int64)
    np.minimum.at(first_idx, track_id, tp_idx)
    np.maximum.at(last_idx, track_id, tp_idx)
    n_fovs = len(fov_names)
    field_first = np.full(n_fovs, np.iinfo(np.int64).max, dtype=np.int64)
    field_last = np.full(n_fovs, -1, dtype=np.int64)
    np.minimum.at(field_first, fov_codes, tp_idx)
    np.maximum.at(field_last, fov_codes, tp_idx)
    if field_timepoints is not None:
        for code, name in enumerate(fov_names):
            listed = field_timepoints.get(str(name))
            if listed is None:
                continue
            if len(listed) == 0:
                field_first[code], field_last[code] = -2, -2  # no timepoint can equal these
                continue
            field_first[code] = index_of.get(str(listed[0]), -2)
            field_last[code] = index_of.get(str(listed[-1]), -2)
    track_fov = np.zeros(n_tracks + 1, dtype=np.int64)
    track_fov[track_id] = fov_codes
    spans = (first_idx == field_first[track_fov]) & (last_idx == field_last[track_fov])

    rows = frame["corrected_row_px"].to_numpy()
    cols = frame["corrected_col_px"].to_numpy()
    step = np.full(n, np.nan)
    step[linked] = np.hypot(rows[linked] - rows[pred[linked]], cols[linked] - cols[pred[linked]])

    out = frame.copy()
    out["track_id"] = pd.array(track_id, dtype="Int64")
    parent_of_cell = parent[track_id]
    out["parent_track_id"] = pd.array(
        np.where(parent_of_cell > 0, parent_of_cell, 0), dtype="Int64"
    ).astype("Int64")
    out.loc[parent_of_cell == 0, "parent_track_id"] = pd.NA
    out["root_track_id"] = pd.array(root[track_id], dtype="Int64")
    out["generation"] = pd.array(depth[track_id], dtype="Int64")
    out["track_n_cells"] = pd.array(n_cells[track_id], dtype="Int64")
    out["spans_movie"] = pd.array(spans[track_id], dtype="boolean")
    out["step_px"] = np.round(step, _POSITION_DECIMALS)
    return out[list(LINK_COLUMNS)]


def add_positions(
    links: pd.DataFrame,
    centroids: pd.DataFrame,
    drift: Mapping[str, Mapping[str, Sequence[float]]],
) -> pd.DataFrame:
    """*links* with ``corrected_row_px`` / ``corrected_col_px``: the raw centroid plus the field's cumulative drift.

    *links* holds the key columns and the two link columns. *centroids* has ``fov, timepoint, nucleus_id, row,
    col``: the **raw** centroid of each mask in image pixels, which is what the per-cell CSV's
    ``shape_centroid_row`` / ``shape_centroid_col`` hold. *drift* maps a field to a map from timepoint token to
    ``[row, col]``, the field's **cumulative** drift at that timepoint (``corrected = raw + drift``), which is the
    shape of the record's ``fields[fov]["drift"]``. A field with drift correction off has ``[0, 0]`` for every
    timepoint, written by the step.

    The positions are joined by a merge, not looked up per row, and rounded to 3 decimals. No ``step_px`` is
    written: that is :func:`derive_track_columns`'. Raises :class:`TrackFormatError` naming the first cell with no
    centroid, or whose field and timepoint have no drift entry.
    """
    missing_cols = [c for c in LINK_KEY_COLUMNS + ("prev_timepoint", "prev_nucleus_id") if c not in links.columns]
    if missing_cols:
        raise TrackFormatError(f"the link table has no column {', '.join(missing_cols)}")
    missing_cols = [c for c in LINK_KEY_COLUMNS + ("row", "col") if c not in centroids.columns]
    if missing_cols:
        raise TrackFormatError(f"the centroid table has no column {', '.join(missing_cols)}")

    out = links.drop(columns=[c for c in ("corrected_row_px", "corrected_col_px") if c in links.columns]).copy()
    out = out.reset_index(drop=True)
    keys = pd.DataFrame(
        {
            "fov": out["fov"].astype("string"),
            "timepoint": out["timepoint"].astype("string"),
            "nucleus_id": out["nucleus_id"].astype("Int64"),
        }
    )
    centre = pd.DataFrame(
        {
            "fov": centroids["fov"].astype("string"),
            "timepoint": centroids["timepoint"].astype("string"),
            "nucleus_id": centroids["nucleus_id"].astype("Int64"),
            "__row": centroids["row"].astype("float64"),
            "__col": centroids["col"].astype("float64"),
        }
    ).drop_duplicates(subset=list(LINK_KEY_COLUMNS), keep="first")
    # One row per (field, timepoint): a loop over those, never over the cells.
    shifts = pd.DataFrame(
        [
            (str(fov), str(tp), float(rc[0]), float(rc[1]))
            for fov, per_timepoint in drift.items()
            for tp, rc in per_timepoint.items()
        ],
        columns=["fov", "timepoint", "__drift_row", "__drift_col"],
    ).astype({"fov": "string", "timepoint": "string"})

    joined = keys.merge(centre, on=list(LINK_KEY_COLUMNS), how="left")
    no_centroid = joined["__row"].isna().to_numpy()
    if no_centroid.any():
        first = int(np.flatnonzero(no_centroid)[0])
        raise TrackFormatError(f"cell {_cell_at(keys, first)} has no centroid")
    joined = joined.merge(shifts, on=["fov", "timepoint"], how="left")
    no_drift = joined["__drift_row"].isna().to_numpy()
    if no_drift.any():
        first = int(np.flatnonzero(no_drift)[0])
        raise TrackFormatError(f"cell {_cell_at(keys, first)} has no drift entry for its field and timepoint")

    out["corrected_row_px"] = (joined["__row"] + joined["__drift_row"]).round(_POSITION_DECIMALS).to_numpy()
    out["corrected_col_px"] = (joined["__col"] + joined["__drift_col"]).round(_POSITION_DECIMALS).to_numpy()
    return out
