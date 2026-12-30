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

import contextlib
import gzip
import hashlib
import io
import json
import numbers
import os
import zipfile
import zlib
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd

from pipeline.incremental_keys import fov_tp_from_name
from util.image_exts import is_group_image
from util.json_write import write_json_atomic
from util.timepoint import sort_key as timepoint_sort_key
from util.zip_write import staging_path

__all__ = [
    "EDGE_MARGIN_PX",
    "MAX_EDITOR_NODE_ID",
    "NODE_ID_BASE",
    "FIELD_STATUSES",
    "LabelFrame",
    "RECORD_FORMAT_VERSION",
    "TILE_MAX_CELLS",
    "TRACKS_DIR",
    "LINK_COLUMNS",
    "LINK_DERIVED_COLUMNS",
    "LINK_KEY_COLUMNS",
    "LINK_OPTIONAL_COLUMNS",
    "LINK_STORED_COLUMNS",
    "LINK_UM_COLUMNS",
    "TRACK_COLUMNS",
    "TRACK_UM_COLUMNS",
    "TrackError",
    "TrackFormatError",
    "TrackFormatTooNew",
    "TrackingRefused",
    "add_positions",
    "build_record",
    "cell_text",
    "check_ids_fit",
    "cycle_counts",
    "decode_node_id",
    "derive_track_columns",
    "describe_columns",
    "describe_um_columns",
    "edits_path",
    "exchange_path",
    "field_digests",
    "field_is_current",
    "fits_editor",
    "frame_checksum",
    "frame_checksum_text",
    "frame_checksums",
    "label_frames",
    "labels_match",
    "links_path",
    "mean_squared_displacement",
    "node_id",
    "read_links",
    "read_record",
    "read_table",
    "record_path",
    "track_table",
    "tracks_path",
    "untracked_field",
    "write_well_tracks",
    "z_index_from_stack_position",
]

# How near the frame's edge, in pixels, a track's last cell may be and the track still count as having left the
# field rather than as lost.
EDGE_MARGIN_PX = 15

# The record's format; a reader refuses a newer one by name (``TrackFormatTooNew``) rather than misread it.
# Format 2 carries ``provenance["z"]`` (the Z handling the raw frames were read under) and, per field, ``z_planes``
# and ``plane_index_by_timepoint``. The launcher's record for an untracked well has no ``z``: a missing ``z`` reads as
# "no handling" and a missing ``z_planes`` as "not recorded", never as 1.
RECORD_FORMAT_VERSION = 2

# Cells per frame per tile above which a dense field is linked in overlapping tiles. Recorded in the record's
# parameters and part of the key, because a different threshold can link differently.
TILE_MAX_CELLS = 400

# A cell's node id in the exchange formats and in the outside editor is ``timepoint_index * base + nucleus_id``.
# The base is recorded in the record, in the correction bundle and in the exchange file's metadata, and every
# decoder reads it from the file and never from this constant.
NODE_ID_BASE = 1_000_000

# The largest node id the outside editor's label export holds (it writes int32 labels).
MAX_EDITOR_NODE_ID = 2_147_483_647

# Everything tracking writes for a well is in this folder of the output directory.
TRACKS_DIR = "tracks"

# The only values a field's ``status`` takes in a record.
FIELD_STATUSES: tuple[str, ...] = ("tracked", "skipped", "failed")


class TrackError(Exception):
    """Base of every error this module raises about a tracked well."""


class TrackFormatError(TrackError, ValueError):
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
# A stored column only some runs have. ``z_index`` is the cell's Z centroid in **original** plane indices, counted from 0 as the
# acquisition record counts them (the Z bar shows the plane number, which is ``z_index + 1``), written by a whole-volume run and absent from every 2-D run's file: a reader that
# requires it breaks on every file written without it, so it is read when present (:func:`_read_table_file`) and carried
# through :func:`derive_track_columns` when present, and nothing requires it.
LINK_OPTIONAL_COLUMNS: tuple[str, ...] = ("z_index",)
# Derived on read, from the stored positions and the scales the record states (``parameters["um_per_px"]`` and
# ``["um_per_plane_index"]``), and never written to a file: a corrected pixel size takes effect without relinking.
LINK_UM_COLUMNS: tuple[str, ...] = ("step_um",)

# The per-track table: one row per track, ordered by ``track_id``.
TRACK_COLUMNS: tuple[str, ...] = (
    "fov",
    "track_id",
    "parent_track_id",
    "root_track_id",
    "generation",
    "first_timepoint",
    "last_timepoint",
    "n_cells",
    "span_frames",
    "start",
    "fate",
    "cycle_frames",
    "path_px",
    "net_px",
    "mean_step_px",
    "straightness",
)

# The per-track columns derived in micrometres, under the same rule as :data:`LINK_UM_COLUMNS`.
TRACK_UM_COLUMNS: tuple[str, ...] = ("path_um", "net_um", "mean_step_um")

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
    if "z_index" in links.columns:
        frame.insert(
            LINK_STORED_COLUMNS.index("corrected_col_px") + len(LINK_KEY_COLUMNS) + 1,
            "z_index",
            links["z_index"].astype("float64").round(_POSITION_DECIMALS),
        )
    frame = frame.reset_index(drop=True)
    for column in ("fov", "timepoint", "nucleus_id"):
        bad = frame[column].isna().to_numpy()
        if bad.any():
            row = int(np.flatnonzero(bad)[0])
            raise TrackFormatError(
                f"row {row} of the link table has no {column}: {_cell_at(frame, row)}"
            )
    for column in ("corrected_row_px", "corrected_col_px", *(c for c in LINK_OPTIONAL_COLUMNS if c in frame.columns)):
        bad = frame[column].isna().to_numpy()
        if bad.any():
            row = int(np.flatnonzero(bad)[0])
            raise TrackFormatError(f"cell {_cell_at(frame, row)} has no {column}")
    return frame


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
    um_per_px: float | None = None,
    um_per_plane_index: float | None = None,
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

    *links* may also hold ``z_index`` (:data:`LINK_OPTIONAL_COLUMNS`), which is then rounded like the positions and
    carried into the result after ``corrected_col_px``. Given *um_per_px* the result gains ``step_um`` (:data:`LINK_UM_COLUMNS`),
    the same step in micrometres: in 3-D (the Z difference in original plane indices times *um_per_plane_index*) when
    ``z_index`` is present and *um_per_plane_index* is given, in XY alone when it is not. Without *um_per_px* there is no
    such column, never a column of zeros; a Z scale given without a pixel size is not used.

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
    if um_per_px is not None:
        out["step_um"] = np.round(
            _step_um(rows, cols, frame, pred, linked, um_per_px, um_per_plane_index), _POSITION_DECIMALS
        )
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
    return out[link_columns(frame, um=um_per_px is not None)]


def link_columns(frame: pd.DataFrame | None = None, *, volume: bool | None = None, um: bool = False) -> list[str]:
    """The link table's columns in file order: :data:`LINK_COLUMNS` with ``z_index`` after ``corrected_col_px`` when it is
    wanted (*volume*, or by default when *frame* has the column) and ``step_um`` last when *um*."""
    with_z = ("z_index" in frame.columns) if volume is None and frame is not None else bool(volume)
    columns = list(LINK_COLUMNS)
    if with_z:
        columns.insert(columns.index("corrected_col_px") + 1, "z_index")
    return columns + (list(LINK_UM_COLUMNS) if um else [])


def _step_um(
    rows: np.ndarray, cols: np.ndarray, frame: pd.DataFrame, pred: np.ndarray, linked: np.ndarray,
    um_per_px: float, um_per_plane_index: float | None,
) -> np.ndarray:
    """Each linked cell's distance from its predecessor in micrometres (NaN where it has no link): XY, plus Z when the frame
    has ``z_index`` and the Z scale is known."""
    dy = np.full(len(frame), np.nan)
    dx = np.full(len(frame), np.nan)
    dy[linked] = (rows[linked] - rows[pred[linked]]) * um_per_px
    dx[linked] = (cols[linked] - cols[pred[linked]]) * um_per_px
    squares = dy**2 + dx**2
    if "z_index" in frame.columns and um_per_plane_index is not None:
        z = frame["z_index"].to_numpy()
        dz = np.full(len(frame), np.nan)
        dz[linked] = (z[linked] - z[pred[linked]]) * um_per_plane_index
        squares = squares + dz**2
    return np.sqrt(squares)


def _drift_pair(entry: Sequence[float], fov: object, timepoint: object) -> tuple[float, float]:
    """A record's drift entry ``[row, col]`` as two floats.

    The step stores drift as numbers with three decimals (an integer-valued entry is as good as any other), so
    a number is read as it is. Anything else is refused naming the field and timepoint: a string (``"1.5"`` would
    convert), an entry of any length but two, a boolean, and a value that is not finite (NaN would otherwise read
    as "no drift entry" and infinity would move every cell of the frame out of it).
    """
    where = f"field {str(fov)!r} timepoint {str(timepoint)!r}"
    if (
        isinstance(entry, (str, bytes, Mapping))
        or not hasattr(entry, "__len__")
        or len(entry) != 2
        or not all(isinstance(v, numbers.Real) and not isinstance(v, bool) for v in entry)
    ):
        raise TrackFormatError(f"{where} has the drift {entry!r}, which is not a [row, col] pair of numbers")
    row, col = float(entry[0]), float(entry[1])
    if not (np.isfinite(row) and np.isfinite(col)):
        raise TrackFormatError(f"{where} has the drift {[row, col]!r}, which is not finite")
    return row, col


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

    When *centroids* also has ``z`` (a volume's: the voxel mean of the cell's **original** plane indices, which
    ``pipeline.tracking.cell_centroids`` gives), *links* gains ``z_index`` with it, as it is: the drift is XY only, so the
    Z position is neither corrected nor mapped again (no ``np.interp``, which differs on an uneven cut).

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

    out = links.drop(
        columns=[c for c in ("corrected_row_px", "corrected_col_px", *LINK_OPTIONAL_COLUMNS) if c in links.columns]
    ).copy()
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
            **({"__z": centroids["z"].astype("float64")} if "z" in centroids.columns else {}),
        }
    )
    twice = centre.duplicated(subset=list(LINK_KEY_COLUMNS), keep="first").to_numpy()
    if twice.any():
        raise TrackFormatError(f"cell {_cell_at(centre, int(np.flatnonzero(twice)[0]))} has two centroids")
    # One row per (field, timepoint): a loop over those, never over the cells.
    shifts = pd.DataFrame(
        [
            (str(fov), str(tp), *_drift_pair(rc, fov, tp))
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
    if "__z" in joined.columns:
        out["z_index"] = joined["__z"].round(_POSITION_DECIMALS).to_numpy()
    return out


def _empty_track_table() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "fov": pd.Series([], dtype="string"),
            "track_id": pd.Series([], dtype="Int64"),
            "parent_track_id": pd.Series([], dtype="Int64"),
            "root_track_id": pd.Series([], dtype="Int64"),
            "generation": pd.Series([], dtype="Int64"),
            "first_timepoint": pd.Series([], dtype="string"),
            "last_timepoint": pd.Series([], dtype="string"),
            "n_cells": pd.Series([], dtype="Int64"),
            "span_frames": pd.Series([], dtype="Int64"),
            "start": pd.Series([], dtype="string"),
            "fate": pd.Series([], dtype="string"),
            "cycle_frames": pd.Series([], dtype="Int64"),
            "path_px": pd.Series([], dtype="float64"),
            "net_px": pd.Series([], dtype="float64"),
            "mean_step_px": pd.Series([], dtype="float64"),
            "straightness": pd.Series([], dtype="float64"),
        }
    )[list(TRACK_COLUMNS)]


def _gap_pairs(fields: Mapping[str, Mapping], index_of: Mapping[str, int]) -> pd.MultiIndex:
    """Every ``(field, well timepoint index)`` the records list as a gap."""
    pairs = [
        (str(fov), index_of[str(tp)])
        for fov, entry in fields.items()
        for tp in (entry.get("gaps") or ())
        if str(tp) in index_of
    ]
    if not pairs:
        return pd.MultiIndex.from_arrays([pd.Index([], dtype=object), pd.Index([], dtype="int64")])
    return pd.MultiIndex.from_tuples(pairs)


def _in_pairs(fov: pd.Series, index: np.ndarray, pairs: pd.MultiIndex) -> np.ndarray:
    """Whether each ``(fov, index)`` is one of *pairs*; a negative index never is."""
    if len(pairs) == 0 or len(fov) == 0:
        return np.zeros(len(fov), dtype=bool)
    probe = pd.MultiIndex.from_arrays([fov.astype(object).to_numpy(), index.astype(np.int64)])
    return np.asarray(probe.isin(pairs)) & (index >= 0)


def track_table(
    cells: pd.DataFrame,
    *,
    well_timepoints: Sequence[str],
    fields: Mapping[str, Mapping],
    edge_margin_px: int = EDGE_MARGIN_PX,
    um_per_px: float | None = None,
    um_per_plane_index: float | None = None,
) -> pd.DataFrame:
    """One row per track, with :data:`TRACK_COLUMNS`, from the output of :func:`derive_track_columns`.

    *fields* is the record's ``fields`` object: each field's ``timepoints``, ``gaps``, ``drift`` and ``shape_px``
    are read from it, so Review can call this with a record it read and the step with one it is building. Raises
    :class:`TrackFormatError` when *cells* names a field *fields* lacks.

    With ``i0`` and ``i1`` the timepoint indices of a track's first and last cells:

    * ``start``, the first that holds: ``first_frame`` (the first timepoint is the first of the field's
      ``timepoints``), ``born`` (it has a parent), ``after_gap`` (the well timepoint before ``i0`` is a gap of the
      field), else ``appeared``.
    * ``fate``, the first that holds: ``divided`` (two or more tracks name it as their parent),
      ``present_at_end`` (the last timepoint is the last of the field's ``timepoints``), ``before_gap`` (the well
      timepoint after ``i1`` is a gap), ``left_field``, else ``lost``. A track left the field when its last cell's
      raw position, which is the corrected one minus the field's cumulative drift at that timepoint, is within
      ``edge_margin_px`` of the frame, strictly: pixel centres are at integer coordinates from 0 to ``rows - 1``.
      A field with no ``shape_px`` never yields ``left_field``.
    * ``cycle_frames`` is ``span_frames`` for a track that is born and divides, and missing otherwise: a cell
      cycle seen from one division to the next.
    * ``path_px`` and ``mean_step_px`` count only the steps of cells after the track's first whose predecessor is
      exactly one timepoint index earlier. A daughter's first step, from its mother, belongs to no track's path,
      and a step across a skipped timepoint is not counted. ``net_px`` is the distance from the first cell to the
      last, and ``straightness`` is ``net_px / path_px``, missing when the track did not move.

    Given *um_per_px* the table gains :data:`TRACK_UM_COLUMNS` (``path_um``, ``net_um``, ``mean_step_um``), counted exactly as
    their pixel columns are, in 3-D when *cells* has ``z_index`` and *um_per_plane_index* is given and in XY otherwise;
    without *um_per_px* there are none (absent, never zero). ``straightness`` stays the ratio of the two XY pixel columns.
    """
    missing = [c for c in LINK_COLUMNS if c not in cells.columns]
    if missing:
        raise TrackFormatError(f"the cells table has no column {', '.join(missing)}")
    if cells.empty:
        return _empty_track_table()
    unknown = sorted({str(f) for f in cells["fov"].astype(object)} - {str(f) for f in fields})
    if unknown:
        raise TrackFormatError(f"the cells name field {unknown[0]!r}, which the record has no entry for")
    index_of = {str(t): i for i, t in enumerate(well_timepoints)}

    df = cells.reset_index(drop=True)
    idx_series = df["timepoint"].map(index_of)
    if idx_series.isna().any():
        bad = int(np.flatnonzero(idx_series.isna().to_numpy())[0])
        raise TrackFormatError(f"cell {_cell_at(df, bad)} has a timepoint that is not one of the well's timepoints")
    idx = idx_series.to_numpy(dtype=np.int64)
    prev_idx = df["prev_timepoint"].map(index_of).to_numpy(dtype="float64", na_value=np.nan)
    track = df["track_id"].to_numpy(dtype=np.int64)

    # Rows grouped by track and ordered by time inside it: the first and last row of each run are the track's ends.
    order = np.lexsort((idx, track))
    sorted_track = track[order]
    starts = np.flatnonzero(np.r_[True, sorted_track[1:] != sorted_track[:-1]])
    ends = np.r_[starts[1:], len(order)] - 1
    first_row, last_row = order[starts], order[ends]
    track_ids = sorted_track[starts]
    n_tracks = len(track_ids)
    track_pos = np.searchsorted(track_ids, track)
    first_idx, last_idx = idx[first_row], idx[last_row]

    first = df.iloc[first_row].reset_index(drop=True)
    last = df.iloc[last_row].reset_index(drop=True)
    fov = first["fov"]

    # start
    listed_first = fov.map({str(f): (e.get("timepoints") or [None])[0] for f, e in fields.items()})
    listed_last = fov.map({str(f): (e.get("timepoints") or [None])[-1] for f, e in fields.items()})
    gaps = _gap_pairs(fields, index_of)
    has_parent = first["parent_track_id"].notna().to_numpy()
    first_frame = (first["timepoint"].astype(object) == listed_first.astype(object)).to_numpy()
    after_gap = _in_pairs(fov, first_idx - 1, gaps)
    start = np.select([first_frame, has_parent, after_gap], ["first_frame", "born", "after_gap"], "appeared")

    # fate
    parents = df["parent_track_id"].dropna().to_numpy(dtype=np.int64)
    children = np.bincount(parents, minlength=int(track_ids.max()) + 1)[track_ids]
    present_at_end = (last["timepoint"].astype(object) == listed_last.astype(object)).to_numpy()
    before_gap = _in_pairs(fov, last_idx + 1, gaps)
    drift_rows = [
        (str(f), str(tp), *_drift_pair(rc, f, tp))
        for f, e in fields.items()
        for tp, rc in (e.get("drift") or {}).items()
    ]
    drift = pd.DataFrame(drift_rows, columns=["fov", "timepoint", "dr", "dc"]).astype(
        {"fov": object, "timepoint": object, "dr": "float64", "dc": "float64"}
    )
    ends_at = pd.DataFrame({"fov": fov.astype(object), "timepoint": last["timepoint"].astype(object)})
    shift = ends_at.merge(drift, on=["fov", "timepoint"], how="left")
    shape_rows = fov.map({str(f): (e.get("shape_px") or [np.nan, np.nan])[0] for f, e in fields.items()})
    shape_cols = fov.map({str(f): (e.get("shape_px") or [np.nan, np.nan])[1] for f, e in fields.items()})
    shape_rows = shape_rows.to_numpy(dtype="float64", na_value=np.nan)
    shape_cols = shape_cols.to_numpy(dtype="float64", na_value=np.nan)
    unshifted = np.isnan(shift["dr"].to_numpy()) & ~np.isnan(shape_rows)
    if unshifted.any():
        at = int(np.flatnonzero(unshifted)[0])
        raise TrackFormatError(
            f"field {str(fov.iloc[at])!r} has no drift entry for timepoint {str(last['timepoint'].iloc[at])!r}, "
            "where track " + str(int(track_ids[at])) + " ends"
        )
    raw_row = last["corrected_row_px"].to_numpy() - shift["dr"].to_numpy()
    raw_col = last["corrected_col_px"].to_numpy() - shift["dc"].to_numpy()
    m = edge_margin_px
    with np.errstate(invalid="ignore"):
        left_field = (
            (raw_row < m) | (raw_col < m) | (raw_row > shape_rows - 1 - m) | (raw_col > shape_cols - 1 - m)
        )
    left_field &= ~np.isnan(shape_rows)
    fate = np.select(
        [children >= 2, present_at_end, before_gap, left_field],
        ["divided", "present_at_end", "before_gap", "left_field"],
        "lost",
    )

    span = last_idx - first_idx + 1
    cycle = np.where((start == "born") & (fate == "divided"), span, -1)

    # Motion, on the corrected positions: only a step from exactly one timepoint earlier, by a cell that is not
    # its track's first, belongs to the path.
    counted = ~np.isnan(prev_idx) & ((idx - prev_idx) == 1) & (idx != first_idx[track_pos])
    # Full-precision steps, from the stored positions of each cell and the cell before it in its track: summing the
    # stored (rounded) ``step_px`` would let a single step be longer than the net distance it makes.
    rows_sorted = df["corrected_row_px"].to_numpy(dtype="float64")[order]
    cols_sorted = df["corrected_col_px"].to_numpy(dtype="float64")[order]
    full_step = np.zeros(len(df))
    full_step[order[1:]] = np.hypot(np.diff(rows_sorted), np.diff(cols_sorted))
    step = np.where(counted, full_step, 0.0)
    path = np.bincount(track_pos, weights=step, minlength=n_tracks)
    n_steps = np.bincount(track_pos, weights=counted.astype(float), minlength=n_tracks)
    with np.errstate(invalid="ignore", divide="ignore"):
        mean_step = np.where(n_steps > 0, path / np.where(n_steps > 0, n_steps, 1), np.nan)
    net = np.hypot(
        last["corrected_row_px"].to_numpy() - first["corrected_row_px"].to_numpy(),
        last["corrected_col_px"].to_numpy() - first["corrected_col_px"].to_numpy(),
    )
    um = None
    if um_per_px is not None:
        z_um = _z_um_of(df, um_per_plane_index)

        def positions_um(rows_px: np.ndarray, cols_px: np.ndarray, z: np.ndarray | None) -> np.ndarray:
            return np.column_stack([rows_px * um_per_px, cols_px * um_per_px] + ([] if z is None else [z]))

        # The same steps, in micrometres, from the same stored positions, over the same counted pairs.
        at = positions_um(rows_sorted, cols_sorted, None if z_um is None else z_um[order])
        step_um = np.zeros(len(df))
        step_um[order[1:]] = np.sqrt((np.diff(at, axis=0) ** 2).sum(axis=1))
        path_um = np.bincount(track_pos, weights=np.where(counted, step_um, 0.0), minlength=n_tracks)
        ends = [
            positions_um(
                part["corrected_row_px"].to_numpy(), part["corrected_col_px"].to_numpy(),
                None if z_um is None else z_um[rows_of_part],
            )
            for part, rows_of_part in ((first, first_row), (last, last_row))
        ]
        net_um = np.sqrt(((ends[1] - ends[0]) ** 2).sum(axis=1))
        with np.errstate(invalid="ignore", divide="ignore"):
            mean_um = np.where(n_steps > 0, path_um / np.where(n_steps > 0, n_steps, 1), np.nan)
        um = {
            "path_um": np.round(path_um, _POSITION_DECIMALS),
            "net_um": np.round(net_um, _POSITION_DECIMALS),
            "mean_step_um": np.round(mean_um, _POSITION_DECIMALS),
        }
    with np.errstate(invalid="ignore", divide="ignore"):
        straightness = np.where(path > 0, net / np.where(path > 0, path, 1), np.nan)
    # A track with a step across a skipped timepoint has a path that leaves that step out and a net distance that
    # spans it, so their ratio describes nothing (it can pass 1): it is not computed, never clipped to look straight.
    uncounted = (idx != first_idx[track_pos]) & ~counted
    straightness[np.bincount(track_pos, weights=uncounted.astype(float), minlength=n_tracks) > 0] = np.nan

    table = pd.DataFrame(
        {
            "fov": fov.astype("string"),
            "track_id": pd.array(track_ids, dtype="Int64"),
            "parent_track_id": first["parent_track_id"].astype("Int64"),
            "root_track_id": first["root_track_id"].astype("Int64"),
            "generation": first["generation"].astype("Int64"),
            "first_timepoint": first["timepoint"].astype("string"),
            "last_timepoint": last["timepoint"].astype("string"),
            "n_cells": pd.array(np.bincount(track_pos, minlength=n_tracks), dtype="Int64"),
            "span_frames": pd.array(span, dtype="Int64"),
            "start": pd.array(start, dtype="string"),
            "fate": pd.array(fate, dtype="string"),
            "cycle_frames": pd.arrays.IntegerArray(np.where(cycle >= 0, cycle, 0).astype(np.int64), cycle < 0),
            "path_px": np.round(path, _POSITION_DECIMALS),
            "net_px": np.round(net, _POSITION_DECIMALS),
            "mean_step_px": np.round(mean_step, _POSITION_DECIMALS),
            "straightness": np.round(straightness, 6),
            **(um or {}),
        }
    )
    return table[list(TRACK_COLUMNS) + (list(TRACK_UM_COLUMNS) if um else [])]


def _z_um_of(cells: pd.DataFrame, um_per_plane_index: float | None) -> np.ndarray | None:
    """Each cell's Z position in micrometres, or ``None`` when distances are to be XY only: the table has no ``z_index`` or
    the Z scale is not known."""
    if "z_index" not in cells.columns or um_per_plane_index is None:
        return None
    return cells["z_index"].to_numpy(dtype="float64") * um_per_plane_index


def z_index_from_stack_position(positions, plane_indices: Sequence[int]) -> float:
    """The Z position of an object in **original plane indices**, from the stack positions of its voxels.

    *positions* is the stack position (an integer, the index along the label stack's Z axis) of each voxel of the object, or
    one position; *plane_indices* the original index of each stack position (``FieldStacks.z_plane_indices``). The answer is
    the mean of ``plane_indices[position]`` over the voxels: the rule ``pipeline.zstack_cells.acquisition_position`` applies in
    the step and the per-cell CSV's ``centroid_z_index`` holds. It is not a linear map of the mean position
    (``np.interp``), which differs on an uneven cut: an object evenly on all three planes of ``(1, 2, 5)`` is at 8/3, not at
    the middle plane's 2. Review's editor calls this for the rows it creates, so a created row and a linked row speak one axis.
    """
    held = np.atleast_1d(np.asarray(positions, dtype=np.int64))
    if held.size == 0:
        raise ValueError("an object with no voxel has no Z position")
    indices = np.asarray(plane_indices, dtype=np.float64)
    if held.min() < 0 or held.max() >= len(indices):
        raise ValueError(
            f"stack position {int(held.max() if held.max() >= len(indices) else held.min())} is outside the "
            f"{len(indices)} planes the stack holds"
        )
    return float(indices[held].mean())


def mean_squared_displacement(
    cells: pd.DataFrame,
    *,
    well_timepoints: Sequence[str],
    max_lag: int,
    min_cells: int = 2,
    um_per_px: float | None = None,
    um_per_plane_index: float | None = None,
) -> pd.DataFrame:
    """Mean squared displacement by lag, over tracks, on the corrected positions.

    For each track with at least *min_cells* cells and each lag from 1 to *max_lag*, the squared displacements of
    every pair of the track's cells exactly ``lag`` timepoint indices apart are averaged within the track; the
    value for the lag is the mean of those per-track values, so a long track weighs no more than a short one.
    Columns: ``lag`` (``Int64``, every lag present), ``msd_px2`` (``float64``) and ``n_tracks`` (``Int64``, how many
    tracks gave a value); a lag no track has a pair for is NaN and 0. *cells* may be a filtered subset, which is how
    a view applies its own minimum length. There is no Python loop over tracks: one self-merge per lag.

    Given *um_per_px* the table gains ``msd_um2`` after ``msd_px2``: the same averages with each displacement in
    micrometres, in 3-D when *cells* has ``z_index`` and *um_per_plane_index* is given and in XY otherwise (the same rule
    as :func:`track_table`); without *um_per_px* there is no such column. ``msd_px2`` stays the XY pixel value.
    """
    lags = np.arange(1, max(int(max_lag), 0) + 1, dtype=np.int64)
    msd = np.full(len(lags), np.nan)
    msd_um = np.full(len(lags), np.nan)
    n_tracks = np.zeros(len(lags), dtype=np.int64)
    if len(cells) and len(lags):
        index_of = {str(t): i for i, t in enumerate(well_timepoints)}
        work = pd.DataFrame(
            {
                "track_id": cells["track_id"].to_numpy(dtype=np.int64),
                "i": cells["timepoint"].map(index_of).to_numpy(dtype=np.int64),
                "r": cells["corrected_row_px"].to_numpy(dtype="float64"),
                "c": cells["corrected_col_px"].to_numpy(dtype="float64"),
            }
        )
        z_um = _z_um_of(cells, um_per_plane_index) if um_per_px is not None else None
        if z_um is not None:
            work["z"] = z_um
        sizes = work.groupby("track_id")["i"].transform("size")
        work = work[sizes >= min_cells]
        later = work.rename(columns={"i": "i_later", "r": "r_later", "c": "c_later", "z": "z_later"})
        for k, lag in enumerate(lags):
            shifted = later.assign(i=later["i_later"] - lag)
            pairs = work.merge(shifted, on=["track_id", "i"], how="inner")
            if pairs.empty:
                continue
            d2 = (pairs["r_later"] - pairs["r"]) ** 2 + (pairs["c_later"] - pairs["c"]) ** 2
            per_track = d2.groupby(pairs["track_id"]).mean()
            msd[k] = float(per_track.mean())
            n_tracks[k] = len(per_track)
            if um_per_px is not None:
                d2_um = d2 * um_per_px**2
                if z_um is not None:
                    d2_um = d2_um + (pairs["z_later"] - pairs["z"]) ** 2
                msd_um[k] = float(d2_um.groupby(pairs["track_id"]).mean().mean())
    out = pd.DataFrame(
        {
            "lag": pd.array(lags, dtype="Int64"),
            "msd_px2": msd,
            "n_tracks": pd.array(n_tracks, dtype="Int64"),
        }
    )
    if um_per_px is not None:
        out.insert(2, "msd_um2", msd_um)
    return out


def cycle_counts(table: pd.DataFrame) -> dict[str, int]:
    """The two numbers of the Divisions caption: cycles seen whole, and tracks that were born.

    ``complete`` is the rows of the per-track *table* with a ``cycle_frames``; ``born`` the rows whose ``start`` is
    ``born``. Nothing else counts cycles.
    """
    return {
        "complete": int(table["cycle_frames"].notna().sum()),
        "born": int((table["start"] == "born").sum()),
    }


# --- The files ---------------------------------------------------------------------------------------------


def links_path(tracks_dir: Path, well: str) -> Path:
    """``<tracks_dir>/<WELL>_links.csv.gz``: one row per cell, the link and the track columns."""
    return Path(tracks_dir) / f"{well}_links.csv.gz"


def tracks_path(tracks_dir: Path, well: str) -> Path:
    """``<tracks_dir>/<WELL>_tracks.csv.gz``: one row per track."""
    return Path(tracks_dir) / f"{well}_tracks.csv.gz"


def record_path(tracks_dir: Path, well: str) -> Path:
    """``<tracks_dir>/<WELL>_record.json``: what made the tracks and what every column means; written last."""
    return Path(tracks_dir) / f"{well}_record.json"


def exchange_path(tracks_dir: Path, well: str) -> Path:
    """``<tracks_dir>/<WELL>_exchange.zip``: the exchange formats for other tools."""
    return Path(tracks_dir) / f"{well}_exchange.zip"


def edits_path(tracks_dir: Path, well: str) -> Path:
    """``<tracks_dir>/<WELL>_edits.json``: the corrections, which only Review writes; never touched here."""
    return Path(tracks_dir) / f"{well}_edits.json"


def mask_corrections_path(tracks_dir: Path, well: str) -> Path:
    """``<tracks_dir>/<WELL>_mask_corrections.json``: the segmentation corrections (``review/persistence/mask_edits.py``
    writes them), which only Review writes; never touched here. Named so it does not end the way :func:`edits_path`'s
    file does."""
    return Path(tracks_dir) / f"{well}_mask_corrections.json"


_LINK_UNITS = {
    "corrected_row_px": "px", "corrected_col_px": "px", "step_px": "px", "z_index": "plane",
}
_LINK_MEANING: dict[str, str] = {
    "fov": "The field of view, exactly as the per-cell table names it.",
    "timepoint": "The cell's timepoint token, exactly as the per-cell table names it.",
    "nucleus_id": "The cell's label in its frame, unique only within one field and timepoint.",
    "prev_timepoint": "Timepoint of the cell this one came from, in the same field; empty where a track starts.",
    "prev_nucleus_id": "Label of the cell this one came from; empty where a track starts. Two cells sharing one "
                       "link are the daughters of a division.",
    "corrected_row_px": "Row of the cell's centroid with the field's cumulative drift added.",
    "corrected_col_px": "Column of the cell's centroid with the field's cumulative drift added.",
    "track_id": "The cell's track, unique within the well and numbered across its fields.",
    "parent_track_id": "The track this one divided from; empty for a track with no parent.",
    "root_track_id": "The first ancestor's track: one value per lineage.",
    "generation": "Divisions between the lineage's root and this track.",
    "track_n_cells": "How many cells the track has.",
    "spans_movie": "Whether the track runs from the field's first timepoint to its last.",
    "step_px": "Distance from the cell's predecessor on the corrected positions; empty where the cell has no link.",
    "z_index": "Plane of the cell's centroid in original plane indices counted from 0 (the Z bar shows this plus 1), as a "
               "mean over the cell's voxels; only a whole-volume run has it.",
}
_TRACK_UNITS = {
    "span_frames": "frames", "cycle_frames": "frames",
    "path_px": "px", "net_px": "px", "mean_step_px": "px",
}
_TRACK_MEANING: dict[str, str] = {
    "fov": "The field of view the track is in.",
    "track_id": "The track, unique within the well.",
    "parent_track_id": "The track this one divided from; empty for a track with no parent.",
    "root_track_id": "The first ancestor's track: one value per lineage.",
    "generation": "Divisions between the lineage's root and this track.",
    "first_timepoint": "Timepoint token of the track's first cell.",
    "last_timepoint": "Timepoint token of the track's last cell.",
    "n_cells": "How many cells the track has.",
    "span_frames": "How many timepoints of the well the track spans, first to last inclusive.",
    "start": "Why the track begins: first_frame, born (a daughter of a division), after_gap or appeared.",
    "fate": "Why the track ends: divided, present_at_end, before_gap, left_field or lost.",
    "cycle_frames": "span_frames, only for a track that is born and divides: a whole cell cycle; otherwise empty.",
    "path_px": "Distance travelled along the track, over consecutive frames, on corrected positions.",
    "net_px": "Distance from the track's first position to its last, on corrected positions.",
    "mean_step_px": "Mean distance per frame over consecutive frames; empty when the track has no such step.",
    "straightness": "net_px divided by path_px; empty when the track did not move.",
}
# The micrometre columns are derived on read when the record states the pixel size, and no file holds them, so
# ``describe_columns`` does not list them: this is where they are written, for the manual and the Tracking page.
_UM_LINK_MEANING: dict[str, str] = {
    "step_um": "Distance from the cell's predecessor in micrometres: in X, Y and Z when the record states the pixel size "
               "and the Z step, in X and Y only when it states no Z step; empty where the cell has no link.",
}
_UM_TRACK_MEANING: dict[str, str] = {
    "path_um": "path_px in micrometres, in 3-D when the Z step is recorded and in X and Y only when it is not.",
    "net_um": "net_px in micrometres, in 3-D when the Z step is recorded and in X and Y only when it is not.",
    "mean_step_um": "mean_step_px in micrometres, in 3-D when the Z step is recorded and in X and Y only when it is not.",
}


def describe_um_columns() -> dict[str, dict[str, dict[str, str]]]:
    """The micrometre columns, in :func:`describe_columns`' shape: ``{"links": {"step_um": ...}, "tracks": {"path_um": ...,
    "net_um": ..., "mean_step_um": ...}}``, every one ``derived`` with the unit ``um``. They are made on read from the
    stored positions and the record's ``um_per_px`` (and ``um_per_plane_index``), so no record and no file lists them."""
    return {
        "links": {c: {"kind": "derived", "unit": "um", "meaning": _UM_LINK_MEANING[c]} for c in LINK_UM_COLUMNS},
        "tracks": {c: {"kind": "derived", "unit": "um", "meaning": _UM_TRACK_MEANING[c]} for c in TRACK_UM_COLUMNS},
    }


def describe_columns(*, volume: bool = False) -> dict[str, dict[str, dict[str, str]]]:
    """What every column of the two tables is: its kind, unit and one sentence.

    ``{"links": {column: {"kind": "key" | "stored" | "derived", "unit": "px" | "frames" | "", "meaning": ...}},
    "tracks": {column: {...}}}``, with one entry per name in :data:`LINK_COLUMNS` and :data:`TRACK_COLUMNS` and no
    other. It is the single place a column's kind, unit and sentence are written: the record carries it, and the
    manual's table is made from it. The per-track table's columns are all derived.

    *volume* adds the optional stored column ``z_index`` (:data:`LINK_OPTIONAL_COLUMNS`), which only a whole-volume run's
    links file holds, after ``corrected_col_px``; a 2-D run's description is exactly :data:`LINK_COLUMNS`.
    """
    links = {}
    for column in link_columns(volume=volume):
        stored = LINK_STORED_COLUMNS + LINK_OPTIONAL_COLUMNS
        kind = "key" if column in LINK_KEY_COLUMNS else "stored" if column in stored else "derived"
        links[column] = {"kind": kind, "unit": _LINK_UNITS.get(column, ""), "meaning": _LINK_MEANING[column]}
    tracks = {
        column: {"kind": "derived", "unit": _TRACK_UNITS.get(column, ""), "meaning": _TRACK_MEANING[column]}
        for column in TRACK_COLUMNS
    }
    return {"links": links, "tracks": tracks}


_RECORD_KEYS = ("format_version", "well", "timepoints", "provenance", "parameters", "columns", "fields")
_PROVENANCE_KEYS = (
    "mode", "model", "drift_correction", "division_filter", "weights_hash", "trackastra_version", "frame_interval_min",
    "nuclear_token", "z",
)
#: The axes a field's drift is estimated and corrected in. Z is never corrected, in a volume run or any other, so every
#: run writes this value (``parameters["drift_axes"]``); a reader takes ``record["parameters"]["drift_axes"]`` directly.
DRIFT_AXES = ("y", "x")


_PARAMETER_KEYS = (
    "edge_margin_px", "tile_max_cells", "node_id_base", "drift_sign", "drift_axes", "filename_schema", "filename_sep",
    "um_per_px", "um_per_plane_index", "distances_3d_reason",
)
_FIELD_KEYS = (
    "status", "reason", "timepoints", "gaps", "shape_px", "drift", "drift_not_estimated", "tiling", "n_cells",
    "n_unlinked", "n_two_parent_conflicts", "n_divisions_dropped", "n_cells_shifted_out", "labels_digest", "z_planes",
    "plane_index_by_timepoint", "shape_vox",
)


def _require_exact_keys(where: str, value: Mapping, expected: Sequence[str]) -> None:
    """Raise :class:`TrackFormatError` naming the first key of *expected* that *value* lacks, or the first extra."""
    for key in expected:
        if key not in value:
            raise TrackFormatError(f"{where} has no key {key!r}")
    for key in value:
        if key not in expected:
            raise TrackFormatError(f"{where} has the unexpected key {key!r}")


def build_record(
    *,
    well: str,
    well_timepoints: Sequence[str],
    provenance: Mapping,
    parameters: Mapping,
    fields: Mapping[str, Mapping],
) -> dict:
    """The well's record: one JSON-ready object holding what made the tracks and what every column means.

    The record has exactly the top-level keys ``format_version``, ``well``, ``timepoints``, ``provenance``,
    ``parameters``, ``columns`` and ``fields``. The one other shape is the record the tracking launcher writes for a
    well it did not track (``pipeline/tracking_launch.py``): it adds ``not_tracked`` (``status`` and ``reason``) and
    has empty ``provenance`` and no fields; :func:`build_record` never writes it.

    Adds ``format_version`` and ``columns`` itself and checks the rest, raising :class:`TrackFormatError` naming
    the first missing or extra key of *provenance*, *parameters* or any field's entry, or a field status that is
    not one of :data:`FIELD_STATUSES`.
    """
    _require_exact_keys("provenance", provenance, _PROVENANCE_KEYS)
    _require_exact_keys("parameters", parameters, _PARAMETER_KEYS)
    for fov, entry in fields.items():
        _require_exact_keys(f"field {fov!r}", entry, _FIELD_KEYS)
        if entry["status"] not in FIELD_STATUSES:
            raise TrackFormatError(
                f"field {fov!r} has the status {entry['status']!r}, which is not one of {', '.join(FIELD_STATUSES)}"
            )
    record = {
        "format_version": RECORD_FORMAT_VERSION,
        "well": str(well),
        "timepoints": [str(t) for t in well_timepoints],
        "provenance": dict(provenance),
        "parameters": dict(parameters),
        "columns": describe_columns(volume=(provenance.get("z") or {}).get("handling") == "volume"),
        "fields": {str(fov): dict(entry) for fov, entry in fields.items()},
    }
    return record


def untracked_field(
    status: str,
    reason: str,
    *,
    timepoints: Sequence[str] = (),
    labels_digest: str | None = None,
) -> dict:
    """The record entry of a field that was skipped or failed, so the step writes it one way.

    It carries every key of a tracked field: *reason* the sentence, ``timepoints`` the field's listed timepoints
    when its frames were listed (else ``[]``), ``gaps`` ``[]``, ``shape_px`` null, ``drift`` ``{}``,
    ``drift_not_estimated`` ``[]``, ``tiling`` null, the four counts 0, ``shape_vox`` null, and ``labels_digest`` the
    field's digest when its labels were readable, else null. Raises ``ValueError`` for a status other than ``skipped`` or
    ``failed``.
    """
    if status not in ("skipped", "failed"):
        raise ValueError(f"an untracked field is 'skipped' or 'failed', not {status!r}")
    return {
        "status": status,
        "reason": reason,
        "timepoints": [str(t) for t in timepoints],
        "gaps": [],
        "shape_px": None,
        "drift": {},
        "drift_not_estimated": [],
        "tiling": None,
        "n_cells": 0,
        "n_unlinked": 0,
        "n_two_parent_conflicts": 0,
        "n_divisions_dropped": None,
        "n_cells_shifted_out": 0,
        "labels_digest": labels_digest,
        "z_planes": None,
        "plane_index_by_timepoint": None,
        "shape_vox": None,
    }


def _write_csv_gz(frame: pd.DataFrame, target: Path) -> None:
    """Write *frame* as gzip-compressed CSV at *target*, atomically and with the same bytes from any process.

    pandas' own ``compression=`` writes the name of the file it was handed into the gzip header, and that file is
    the staging file, whose name carries the process id. So the staging file is opened here and written through a
    ``GzipFile`` with an empty header file name and a modification time of 0.
    """
    staging = staging_path(target)
    try:
        with open(staging, "wb") as raw:
            with gzip.GzipFile(filename="", mode="wb", compresslevel=6, mtime=0, fileobj=raw) as zipped:
                with io.TextIOWrapper(zipped, encoding="utf-8", newline="") as text:
                    frame.to_csv(text, index=False, lineterminator="\n")
            raw.flush()
            os.fsync(raw.fileno())
        os.replace(staging, target)
    except BaseException:
        with contextlib.suppress(OSError):
            staging.unlink()
        raise


def _exact_columns(frame: pd.DataFrame, columns: Sequence[str], what: str) -> pd.DataFrame:
    missing = [c for c in columns if c not in frame.columns]
    extra = [c for c in frame.columns if c not in columns]
    if missing or extra:
        raise TrackFormatError(
            f"the {what} table "
            + (f"lacks the column {missing[0]!r}" if missing else f"has the unexpected column {extra[0]!r}")
        )
    return frame[list(columns)]


def write_well_tracks(
    tracks_dir: Path,
    well: str,
    links: pd.DataFrame,
    table: pd.DataFrame,
    record: Mapping,
    *,
    exchange: Callable[[Path], None] | None = None,
) -> None:
    """Write a well's tracking files, in the one order that never leaves a record beside tables it does not match.

    1. Create *tracks_dir* and **remove the existing record**: until step 5 the well has no record, so a reader
       treats it as untracked. A re-track that is stopped, or whose record write fails, cannot leave an old record
       beside new tables.
    2. When *links* has no rows (every field skipped or failed), remove any existing links, tracks and exchange
       files and go to step 5.
    3. Write the links file, then the tracks file, each to a staging file and then ``os.replace``.
    4. Call *exchange* with the exchange file's path (it publishes that file atomically itself); with ``None``,
       remove an existing exchange file so no archive describes older links.
    5. Write the record, last.

    Raises :class:`TrackFormatError` before touching the folder when *links* or *table* lacks a column, has one too
    many, or names a field the record does not. ``OSError`` propagates. The edits file is never read, written or
    removed here.
    """
    links = _exact_columns(links, link_columns(links), "links")
    table = _exact_columns(table, TRACK_COLUMNS, "per-track")
    known = {str(f) for f in record.get("fields", {})}
    for name, frame in (("links", links), ("per-track", table)):
        unknown = sorted({str(f) for f in frame["fov"].astype(object)} - known)
        if unknown:
            raise TrackFormatError(f"the {name} table names field {unknown[0]!r}, which the record does not")

    tracks_dir = Path(tracks_dir)
    tracks_dir.mkdir(parents=True, exist_ok=True)
    record_file = record_path(tracks_dir, well)
    record_file.unlink(missing_ok=True)
    if len(links) == 0:
        for stale in (links_path(tracks_dir, well), tracks_path(tracks_dir, well), exchange_path(tracks_dir, well)):
            stale.unlink(missing_ok=True)
    else:
        _write_csv_gz(links, links_path(tracks_dir, well))
        _write_csv_gz(table, tracks_path(tracks_dir, well))
        if exchange is not None:
            exchange(exchange_path(tracks_dir, well))
        else:
            exchange_path(tracks_dir, well).unlink(missing_ok=True)
    write_json_atomic(record_file, record)


# Reading: every column comes in as text and is converted by kind, so an empty ``fov`` stays "" and ``"001"``
# stays ``"001"``. ``str`` never has a missing value, ``str_na`` has one where the field is empty.
_LINK_KINDS: dict[str, str] = {
    "fov": "str", "timepoint": "str", "nucleus_id": "int",
    "prev_timepoint": "str_na", "prev_nucleus_id": "int_na",
    "corrected_row_px": "float", "corrected_col_px": "float",
    "track_id": "int", "parent_track_id": "int_na", "root_track_id": "int", "generation": "int",
    "track_n_cells": "int", "spans_movie": "bool", "step_px": "float_na",
}
# Columns a file may or may not have: read and typed when present, never required.
_LINK_OPTIONAL_KINDS: dict[str, str] = {"z_index": "float"}
_TRACK_KINDS: dict[str, str] = {
    "fov": "str", "track_id": "int", "parent_track_id": "int_na", "root_track_id": "int", "generation": "int",
    "first_timepoint": "str", "last_timepoint": "str", "n_cells": "int", "span_frames": "int",
    "start": "str", "fate": "str", "cycle_frames": "int_na",
    "path_px": "float", "net_px": "float", "mean_step_px": "float_na", "straightness": "float_na",
}


def _first_empty(text: pd.Series, name: str, path: Path) -> None:
    """Raise :class:`TrackFormatError` naming the file, column and row of the first empty value of *text*."""
    empty = (text == "").to_numpy(dtype=bool, na_value=True)
    if empty.any():
        row = int(np.flatnonzero(empty)[0])
        raise TrackFormatError(
            f"{path.name}: column {name!r} is empty at data row {row + 1}, where a value is required"
        )


def _convert(column: pd.Series, kind: str, name: str, path: Path) -> pd.Series:
    text = column.astype("string")
    if kind in ("int", "float"):
        _first_empty(text, name, path)
    try:
        if kind == "str":
            return text
        if kind == "str_na":
            return text.mask(text == "", pd.NA)
        if kind == "int":
            return pd.to_numeric(text).astype("Int64")
        if kind == "int_na":
            return pd.to_numeric(text.mask(text == "", pd.NA)).astype("Int64")
        if kind in ("float", "float_na"):
            return pd.to_numeric(text.mask(text == "", pd.NA)).astype("float64")
        if kind == "bool":
            mapped = text.map({"True": True, "False": False}, na_action=None)
            if mapped.isna().any():
                raise ValueError("a value that is not True or False")
            return mapped.astype("boolean")
    except (ValueError, TypeError) as err:
        raise TrackFormatError(f"{path.name}: column {name!r} holds {err}") from err
    raise AssertionError(kind)  # pragma: no cover — the kinds above are the whole roster


def _read_table_file(path: Path, kinds: Mapping[str, str], optional: Mapping[str, str] | None = None) -> pd.DataFrame:
    path = Path(path)
    try:
        raw = pd.read_csv(path, dtype=str, keep_default_na=False, compression="gzip")
    except FileNotFoundError as err:
        raise TrackFormatError(f"{path.name} is missing") from err
    except (OSError, EOFError, zlib.error, ValueError) as err:
        # OSError covers BadGzipFile and a bad CRC; ValueError covers UnicodeDecodeError and pandas' parser errors.
        raise TrackFormatError(f"{path.name} cannot be read as a gzipped CSV: {err}") from err
    missing = [c for c in kinds if c not in raw.columns]
    if missing:
        raise TrackFormatError(f"{path.name} lacks the column {missing[0]!r}")
    # A column this version does not know is kept, as text, so a later version's column does not break this one.
    return pd.DataFrame({c: _convert(raw[c], {**(optional or {}), **kinds}.get(c, "str"), c, path) for c in raw.columns})


def read_links(path: Path) -> pd.DataFrame:
    """Read a links file into the documented dtypes; :class:`TrackFormatError` when it is missing, not gzip, or
    lacks a column. Extra columns are kept as text."""
    frame = _read_table_file(path, _LINK_KINDS, _LINK_OPTIONAL_KINDS)
    half = frame["prev_timepoint"].isna().to_numpy() != frame["prev_nucleus_id"].isna().to_numpy()
    if half.any():
        raise TrackFormatError(
            f"{Path(path).name}: data row {int(np.flatnonzero(half)[0]) + 1} has only one of prev_timepoint "
            "and prev_nucleus_id"
        )
    return frame


def read_table(path: Path) -> pd.DataFrame:
    """Read a per-track file into the documented dtypes; the errors of :func:`read_links`."""
    return _read_table_file(path, _TRACK_KINDS)


def read_record(path: Path) -> dict:
    """Read a well's record.

    :class:`TrackFormatError` when the file is missing, is not a JSON object or has no integer ``format_version``;
    :class:`TrackFormatTooNew` when the format is newer than :data:`RECORD_FORMAT_VERSION`. Nothing else is
    validated, so a reader tolerates keys it does not know.
    """
    path = Path(path)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as err:
        raise TrackFormatError(f"{path.name} is missing") from err
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as err:
        raise TrackFormatError(f"{path.name} cannot be read as JSON: {err}") from err
    if not isinstance(data, dict):
        raise TrackFormatError(f"{path.name} is not a JSON object")
    version = data.get("format_version")
    if isinstance(version, bool) or not isinstance(version, int):
        raise TrackFormatError(f"{path.name} has no integer format_version")
    if version < 1:
        raise TrackFormatError(f"{path.name} has the format_version {version}, which is not a positive integer")
    if version > RECORD_FORMAT_VERSION:
        raise TrackFormatTooNew(version, RECORD_FORMAT_VERSION)
    return data


# --- Node ids ----------------------------------------------------------------------------------------------


def node_id(timepoint_index: int, nucleus_id: int, base: int = NODE_ID_BASE) -> int:
    """``timepoint_index * base + nucleus_id``, the id a cell has in an exchange file and in the outside editor.

    *timepoint_index* is the well's, zero-based. Raises :class:`TrackingRefused` for a negative index and for a
    ``nucleus_id`` outside ``1 .. base - 1``: an id of ``base`` or more would decode as the next timepoint's cell.
    """
    if timepoint_index < 0:
        raise TrackingRefused(f"a timepoint index of {timepoint_index} cannot be encoded in a node id")
    if not 1 <= nucleus_id <= base - 1:
        raise TrackingRefused(
            f"a nucleus id of {nucleus_id} is outside the 1 to {base - 1} an exported id can hold"
        )
    return timepoint_index * base + nucleus_id


def decode_node_id(node_id: int, base: int) -> tuple[int, int]:
    """``(timepoint_index, nucleus_id)`` of a node id.

    *base* is required and has no default: a decoder reads it from the file it is decoding, never from the
    constant, so a file written with another base still decodes to its own cells.
    """
    return divmod(node_id, base)


def check_ids_fit(max_nucleus_id: int, base: int, *, fov: str) -> None:
    """Raise :class:`TrackingRefused` naming *fov* when a nucleus id of *max_nucleus_id* cannot be encoded.

    The step calls it with the largest value in a field's label stack, after the labels are read and before
    anything is estimated or linked; the field then fails with this message as its reason, alone.
    """
    if max_nucleus_id >= base:
        raise TrackingRefused(
            f"field {fov} has a nucleus id of {max_nucleus_id}, above the {base - 1} an exported id can hold"
        )


def fits_editor(max_timepoint_index: int, max_nucleus_id: int, base: int) -> bool:
    """Whether the largest node id of a field is within :data:`MAX_EDITOR_NODE_ID`, the outside editor's limit."""
    return max_timepoint_index * base + max_nucleus_id <= MAX_EDITOR_NODE_ID


# --- The key -----------------------------------------------------------------------------------------------
#
# Whether a well's tracks are current is decided from the label images they were made from, read from the zip
# directory with nothing decompressed. A field's digest is a hash of, for each of its ``_labels`` members in
# timepoint order, ``timepoint:CRC-32:size``. The member's *name* is left out on purpose: Merge plates renames every
# member when it moves a well, and the pixels are what the tracks describe.

_LABELS_SUFFIX = "_labels"


@dataclass(frozen=True)
class LabelFrame:
    """One label image of a field, as the archive's directory describes it."""

    fov: str
    timepoint: str
    member: str
    crc: int
    size: int


def label_frames(out_zip: Path, *, schema: str | Sequence[str], sep: str) -> dict[str, list[LabelFrame]]:
    """The label images of an output archive, per field, in timepoint order.

    Reads ``ZipFile.infolist()`` and opens no member. A member is a label image when its name has no ``/`` and no
    leading ``.``, its suffix is one the pipeline groups as an image, and its name without the suffix ends in
    ``_labels``: the rule ``pipeline.auto_threshold`` applies to the same archive. Its field and timepoint are
    read by :func:`pipeline.incremental_keys.fov_tp_from_name` from the name with ``_labels`` removed *first*,
    because with a separator other than ``_`` and the timepoint in the last slot the suffix would otherwise be
    read as part of the token. An absent field or timepoint is the empty string, as the per-cell table has it.

    Raises :class:`TrackFormatError` when the archive cannot be opened, and when two label members give the same
    ``(fov, timepoint)``, naming both.
    """
    try:
        with zipfile.ZipFile(out_zip) as archive:
            infos = archive.infolist()
    except (OSError, zipfile.BadZipFile) as err:
        raise TrackFormatError(f"{Path(out_zip).name} cannot be opened as an archive: {err}") from err
    seen: dict[tuple[str, str], str] = {}
    per_field: dict[str, list[LabelFrame]] = {}
    for info in infos:
        name = info.filename
        if "/" in name or name.startswith(".") or not is_group_image(name):
            continue
        stem, dot, suffix = name.rpartition(".")
        if not stem.endswith(_LABELS_SUFFIX):
            continue
        fov, timepoint = fov_tp_from_name(
            stem[: -len(_LABELS_SUFFIX)] + dot + suffix, schema=schema, sep=sep
        )
        earlier = seen.get((fov, timepoint))
        if earlier is not None:
            raise TrackFormatError(
                f"{Path(out_zip).name} holds two label images for field {fov!r} at timepoint {timepoint!r}: "
                f"{earlier!r} and {name!r}"
            )
        seen[(fov, timepoint)] = name
        per_field.setdefault(fov, []).append(
            LabelFrame(fov=fov, timepoint=timepoint, member=name, crc=int(info.CRC), size=int(info.file_size))
        )
    return {
        fov: sorted(frames, key=lambda f: timepoint_sort_key(f.timepoint))
        for fov, frames in sorted(per_field.items())
    }


def frame_checksum_text(timepoint: str, crc: int, size: int) -> str:
    """``"<timepoint>:<crc32 as 8 lower-case hex digits>:<uncompressed size>"``, the form a frame is hashed in."""
    return f"{timepoint}:{crc:08x}:{size}"


def frame_checksums(out_zip: Path, *, schema: str | Sequence[str], sep: str) -> dict[tuple[str, str], str]:
    """``(fov, timepoint)`` to that frame's checksum text, for every label image of the archive."""
    return {
        (f.fov, f.timepoint): frame_checksum_text(f.timepoint, f.crc, f.size)
        for frames in label_frames(out_zip, schema=schema, sep=sep).values()
        for f in frames
    }


def frame_checksum(out_zip: Path, fov: str, timepoint: str, *, schema: str | Sequence[str], sep: str) -> str:
    """One frame's checksum text; :class:`TrackFormatError` when the archive has no such frame.

    For a caller that needs one frame. A caller that needs several takes the whole mapping from
    :func:`frame_checksums`, once.
    """
    try:
        return frame_checksums(out_zip, schema=schema, sep=sep)[(fov, timepoint)]
    except KeyError:
        raise TrackFormatError(
            f"{Path(out_zip).name} has no label image for field {fov!r} at timepoint {timepoint!r}"
        ) from None


def field_digests(out_zip: Path, *, schema: str | Sequence[str], sep: str) -> dict[str, str]:
    """Each field's ``labels_digest``: the first 20 hex digits of the SHA-256 of its frames' checksum texts.

    The texts are joined by ``"\\n"`` and encoded as UTF-8, in timepoint order. The member's name is not hashed.
    """
    return {
        fov: hashlib.sha256(
            "\n".join(frame_checksum_text(f.timepoint, f.crc, f.size) for f in frames).encode("utf-8")
        ).hexdigest()[:20]
        for fov, frames in label_frames(out_zip, schema=schema, sep=sep).items()
    }


def labels_match(record: Mapping, fov: str, labels_digest: str) -> bool:
    """Whether the record has this field, tracked, from label images that hash to *labels_digest*.

    Review's staleness check is this and nothing more.
    """
    entry = (record.get("fields") or {}).get(fov)
    if not isinstance(entry, Mapping) or entry.get("status") != "tracked":
        return False
    recorded = entry.get("labels_digest")
    return isinstance(recorded, str) and isinstance(labels_digest, str) and recorded == labels_digest


def _recorded_equals(recorded: object, wanted: object) -> bool:
    """Equal, of one type, and recorded at all: a null or missing record value matches nothing."""
    return recorded is not None and type(recorded) is type(wanted) and recorded == wanted


def field_is_current(
    record: Mapping,
    fov: str,
    *,
    labels_digest: str,
    mode: str,
    model: str,
    weights_hash: str,
    trackastra_version: str,
    drift_correction: bool,
    tile_max_cells: int,
    z: Mapping,
    division_filter: bool,
) -> bool:
    """Whether a field's recorded tracks are what this run would make again: the step's decision to skip it.

    :func:`labels_match`, and each of the six provenance values (``division_filter`` among them: the cleanup of
    :mod:`pipeline.track_divisions` removes edges, so tracks made with it on are not tracks made with it off) equals the record's ``provenance`` entry of the
    same name, and *z* (the Z handling the raw frames are read under, :func:`pipeline.tracking.z_provenance`) equals
    the record's ``provenance["z"]``, and *tile_max_cells* equals the record's ``parameters["tile_max_cells"]``. A key missing from the
    record is a mismatch. A ``failed`` or ``skipped`` field is therefore never current, so it is tried again on
    the next run, which is what lets a host whose weights were missing recover after a bootstrap. A record whose
    ``weights_hash`` or ``trackastra_version`` is null matches no value passed, so its fields are never current.

    Five recorded values are deliberately **not** keys: ``frame_interval_min`` (no link depends on it; the record
    of a re-written well takes the new value), ``edge_margin_px`` (it decides ``fate`` only, and the per-track
    table is rebuilt from the links on every write), ``node_id_base`` (the exchange archive is rewritten on every
    write), ``parameters["drift_axes"]`` (a constant, :data:`DRIFT_AXES`, that every run writes, so no record can
    differ from this run in it) and ``provenance["nuclear_token"]`` (the labels are segmented from the nuclear images, so a run with
    another token writes other label images and ``labels_digest`` already differs).
    """
    if not labels_match(record, fov, labels_digest):
        return False
    provenance = record.get("provenance")
    parameters = record.get("parameters")
    if not isinstance(provenance, Mapping) or not isinstance(parameters, Mapping):
        return False
    return (
        _recorded_equals(provenance.get("mode"), mode)
        and _recorded_equals(provenance.get("model"), model)
        and _recorded_equals(provenance.get("weights_hash"), weights_hash)
        and _recorded_equals(provenance.get("trackastra_version"), trackastra_version)
        and _recorded_equals(provenance.get("drift_correction"), drift_correction)
        and _recorded_equals(provenance.get("division_filter"), division_filter)
        and _recorded_equals(provenance.get("z"), dict(z))
        and _recorded_equals(parameters.get("tile_max_cells"), tile_max_cells)
    )
