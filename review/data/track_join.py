"""The cache projector that puts each cell's track onto the per-cell frame.

Row C4 of ``_Docs/Markdowns/CELL_TRACKING_TRACKER.md``. Review's parquet cache holds the raw parse of the per-cell
CSV and never a track column; every well's frame, lazily or bulk loaded, and every narrow read passes through the
projector registry, so the tracks are joined here and both load paths get them.

**The projector only merges.** The work of reading files, checking digests and deriving columns is done once per
well by :func:`review.data.track_store.load_well_tracks`; this module looks the result up (:func:`load_for`) and
assigns :data:`TRACK_COLUMNS` onto the frame by the key ``(fov, timepoint, nucleus_id)``. It reads no file.

**A left join that cannot change the frame.** The row count and order are the frame's own: the columns are taken
with ``Index.get_indexer`` on the links' keys, never ``DataFrame.merge``, which reorders and renumbers. A cell with
no row gets an empty value (``<NA>`` for the ids and ``spans_movie``, ``NaN`` for ``step_px``). A well with no
tracks, unreadable tracks, or a field whose tracks are out of date gets the same columns, empty for those cells, so
every page can rely on the columns existing.

**The field token is normalised on both sides, for the lookup only.** The loader writes ``001`` as ``1`` into the
frame's ``fov`` column while the links file keeps ``001``; both go through
:func:`domain.image_identity.normalize_fov` into temporary arrays, and nothing stored or returned holds the
normalised form.

Registered by ``review/features/registry.py`` only when the ``Tracking`` feature is in the build. The module is
owned by that feature and never imports it.
"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from pathlib import Path

import numpy as np
import pandas as pd

from domain.image_identity import (
    FOV_COLUMN_NAMES,
    NUCLEUS_ID_COLUMN_NAMES,
    normalize_fov,
    resolve_identity_column,
)
from domain.text_columns import text_column
from pipeline import track_tables as tt
from review.data import track_store

_logger = logging.getLogger("review")

#: The columns the projector writes: the derived columns of ``<WELL>_links.csv.gz`` (tracker section 5.3).
TRACK_COLUMNS: tuple[str, ...] = tt.LINK_DERIVED_COLUMNS

_MAX_LISTED = 5


def load_for(ctx, well: str) -> track_store.WellTracks:
    """The well's :class:`~review.data.track_store.WellTracks`, with the dataset's own schema and separator.

    The one place that looks the two up, so the projector, the page and the viewer do not repeat it.
    """
    dataset = ctx.state.dataset
    info = dataset.pipeline_info or {}
    return track_store.load_well_tracks(
        Path(dataset.data_dir), well, schema=info.get("schema"), sep=info.get("separator")
    )


def _listed(wells: Sequence[str]) -> str:
    shown = ", ".join(wells[:_MAX_LISTED])
    if len(wells) > _MAX_LISTED:
        shown += f", and {len(wells) - _MAX_LISTED} more"
    return shown


def summary(stale: Sequence[str], unverified: Sequence[str], unreadable: Sequence[str]) -> str:
    """``"Tracks: "`` and one sentence per non-empty list, in the order stale, unverified, unreadable.

    The lists are well labels, already sorted; each names at most five wells and then how many more. Empty when
    all three are empty.
    """
    sentences = []
    if stale:
        sentences.append(
            f"{len(stale)} well(s) have fields whose tracks are out of date and are not shown ({_listed(stale)})."
        )
    if unverified:
        sentences.append(
            f"{len(unverified)} well(s) cannot be checked because the image archive is not here "
            f"({_listed(unverified)})."
        )
    if unreadable:
        sentences.append(f"{len(unreadable)} well(s) have tracking files that cannot be read ({_listed(unreadable)}).")
    return "Tracks: " + " ".join(sentences) if sentences else ""


def _frame_keys(df: pd.DataFrame) -> pd.MultiIndex:
    """The frame's ``(fov, timepoint, nucleus_id)`` per row, the field normalised and the id an integer.

    A row whose id is missing or not a number gets ``-1``, which no cell has, so it joins to nothing.
    """
    fov_column = resolve_identity_column(df, *FOV_COLUMN_NAMES)
    tp_column = resolve_identity_column(df, "timepoint")
    id_column = resolve_identity_column(df, *NUCLEUS_ID_COLUMN_NAMES)
    fovs = [normalize_fov(v) for v in text_column(df, fov_column or "fov")]
    timepoints = text_column(df, tp_column or "timepoint").tolist()
    if id_column is None:
        ids = np.full(len(df), -1, dtype="int64")
    else:
        numbers = pd.to_numeric(df[id_column], errors="coerce")
        ids = numbers.where(numbers.notna(), -1).astype("int64").to_numpy()
    return pd.MultiIndex.from_arrays([fovs, timepoints, ids])


def _link_keys(links: pd.DataFrame) -> pd.MultiIndex:
    return pd.MultiIndex.from_arrays(
        [
            [normalize_fov(v) for v in links["fov"].astype(str)],
            links["timepoint"].astype(str).tolist(),
            links["nucleus_id"].astype("int64").to_numpy(),
        ]
    )


def _write_empty(df: pd.DataFrame, template: pd.DataFrame) -> None:
    for column in TRACK_COLUMNS:
        df[column] = template[column].array.take(np.full(len(df), -1), allow_fill=True)


def _project_one(df: pd.DataFrame, tracks: track_store.WellTracks) -> bool:
    """Write :data:`TRACK_COLUMNS` onto *df* from *tracks*; ``False`` when the well's keys cannot be joined."""
    links = tracks.links
    keys = _link_keys(links)
    if not keys.is_unique:
        _write_empty(df, links)
        return False
    indexer = keys.get_indexer(_frame_keys(df))
    for column in TRACK_COLUMNS:
        df[column] = links[column].array.take(indexer, allow_fill=True)
    return True


def apply_tracks_to_cache(ctx, label: str | None = None) -> list[str]:
    """Write the track columns onto the cached frame(s); return the wells that could not be joined.

    With *label* ``None``, every well of ``ctx.state.dataset.cache``; otherwise that one. Frames are changed in
    place and keep their length and order. A well whose files are unreadable, or whose keys collide once the field
    token is normalised, is returned (its columns are empty). The wells newly found stale, unverified or unreadable
    are announced once in the status bar and a toast.
    """
    cache = ctx.state.dataset.cache
    labels = [label] if label is not None else list(cache.keys())
    out_dir = Path(ctx.state.dataset.data_dir)
    failed: list[str] = []
    lines: list[str] = []
    announced: dict[str, list[str]] = {"stale": [], "unverified": [], "unreadable": []}
    for lbl in labels:
        df = cache.get(lbl)
        if df is None:
            continue
        tracks = load_for(ctx, lbl)
        if track_store.well_kind(tracks)[0] == "unreadable":
            failed.append(lbl)
        if tracks.links.empty:
            _write_empty(df, tracks.links)
        elif not _project_one(df, tracks):
            _logger.warning(
                "Tracks of well %s: two of its cells share a field, timepoint and nucleus once the field token is "
                "normalised, so no track is shown for it.", lbl)
            failed.append(lbl)
        line = track_store.take_unreported(out_dir, lbl)
        if line is not None:
            lines.append(line)
            for kind in track_store.problems(tracks):
                announced[kind].append(lbl)
    if lines:
        ctx.notify.set_status(lines[0])
        ctx.notify.toast(
            summary(sorted(announced["stale"]), sorted(announced["unverified"]), sorted(announced["unreadable"])),
            kind="warn",
            msec=9000,
        )
    return failed
