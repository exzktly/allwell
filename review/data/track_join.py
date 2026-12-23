"""The cache projector that puts each cell's track onto the per-cell frame.

Described in ``_Docs/Markdowns/ARCHITECTURE.md`` §6.2m. Review's parquet cache holds the raw parse of the per-cell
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
TRACK_COLUMNS: tuple[str, ...] = (*tt.LINK_DERIVED_COLUMNS, "track_edited")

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


def summary(
    stale: Sequence[str], unverified: Sequence[str], unreadable: Sequence[str], corrections: Sequence[str] = (),
    relinked: Sequence[str] = (),
) -> str:
    """``"Tracks: "`` and one sentence per non-empty list, in the order stale, unverified, unreadable, corrections.

    The lists are well labels, already sorted; each names at most five wells and then how many more. *relinked* is
    different: it holds one finished sentence per well (``"<well>: "`` and :func:`track_store.relink_note`, whose
    counts are the well's own), added last. Empty when all are empty.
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
    if corrections:
        sentences.append(f"{len(corrections)} well(s) have corrections that are not applied ({_listed(corrections)}).")
    sentences.extend(relinked)
    return "Tracks: " + " ".join(sentences) if sentences else ""


def _frame_keys(df: pd.DataFrame, fixed_fov: str | None) -> pd.MultiIndex:
    """The frame's ``(fov, timepoint, nucleus_id)`` per row, the field normalised and the id an integer.

    A row whose id is missing or not a number gets ``-1``, which no cell has, so it joins to nothing.
    *fixed_fov* stands in for the field of every row when the frame has no ``fov`` column.
    """
    tp_column = resolve_identity_column(df, "timepoint")
    id_column = resolve_identity_column(df, *NUCLEUS_ID_COLUMN_NAMES)
    if fixed_fov is None:
        fov_column = resolve_identity_column(df, *FOV_COLUMN_NAMES)
        fovs = [normalize_fov(v) for v in text_column(df, fov_column or "fov")]
    else:
        fovs = [fixed_fov] * len(df)
    timepoints = text_column(df, tp_column or "timepoint").tolist()
    if id_column is None:
        ids = np.full(len(df), -1, dtype="int64")
    else:
        numbers = pd.to_numeric(df[id_column], errors="coerce")
        ids = numbers.where(numbers.notna(), -1).astype("int64").to_numpy()
    return pd.MultiIndex.from_arrays([fovs, timepoints, ids])


def frame_keys(df: pd.DataFrame, fixed_fov: str | None = None) -> pd.MultiIndex:
    """:func:`_frame_keys` for a reader outside this module (the mask-edit projector keys the same cells the same way)."""
    return _frame_keys(df, fixed_fov)


def _link_keys(links: pd.DataFrame, fixed_fov: str | None) -> pd.MultiIndex:
    fovs = [normalize_fov(v) for v in links["fov"].astype(str)] if fixed_fov is None else [fixed_fov] * len(links)
    return pd.MultiIndex.from_arrays(
        [fovs, links["timepoint"].astype(str).tolist(), links["nucleus_id"].astype("int64").to_numpy()]
    )


def _write_empty(df: pd.DataFrame, template: pd.DataFrame) -> None:
    """Every track column empty, ``track_edited`` false: the well's cells have no track here."""
    for column in tt.LINK_DERIVED_COLUMNS:
        df[column] = template[column].array.take(np.full(len(df), -1), allow_fill=True)
    df["track_edited"] = np.zeros(len(df), dtype=bool)


def _deleted_keys(tracks: track_store.WellTracks, fixed_fov: str | None) -> pd.MultiIndex:
    gone = tracks.deleted
    fovs = [normalize_fov(v) for v in gone["fov"].astype(str)] if fixed_fov is None else [fixed_fov] * len(gone)
    return pd.MultiIndex.from_arrays(
        [fovs, gone["timepoint"].astype(str).tolist(), gone["nucleus_id"].astype("int64").to_numpy()]
    )


def _project_one(df: pd.DataFrame, tracks: track_store.WellTracks) -> str:
    """Write :data:`TRACK_COLUMNS` onto *df* from *tracks*; ``""`` when joined, else why it could not be.

    A frame with no ``fov`` column can be joined only when the well has one usable field: with two, the same
    ``(timepoint, nucleus_id)`` is in each, and reading the frame as one field would give a cell another's track.

    A cell a correction removed from tracking (``tracks.deleted``) has empty track columns like a cell the tracker
    never saw, and ``track_edited`` true, so the two can be told apart.
    """
    links = tracks.links
    fixed = None
    if resolve_identity_column(df, *FOV_COLUMN_NAMES) is None:
        usable = {f for f, state in tracks.field_states.items() if state in ("tracked", "unverified")}
        if len(usable) > 1:
            _write_empty(df, links)
            return f"the cell table has no fov column and the well has {len(usable)} tracked fields"
        fixed = ""
    keys = _link_keys(links, fixed)
    if not keys.is_unique:
        _write_empty(df, links)
        return "two cells of the links share a field, timepoint and nucleus id"
    wanted = _frame_keys(df, fixed)
    indexer = keys.get_indexer(wanted)
    for column in tt.LINK_DERIVED_COLUMNS:
        df[column] = links[column].array.take(indexer, allow_fill=True)
    edited = np.zeros(len(df), dtype=bool)
    if len(links):
        edited = np.where(indexer >= 0, links["track_edited"].to_numpy(dtype=bool)[np.maximum(indexer, 0)], False)
    if len(tracks.deleted):
        edited = edited | (_deleted_keys(tracks, fixed).get_indexer(wanted) >= 0)
    df["track_edited"] = np.asarray(edited, dtype=bool)
    return ""


def apply_tracks_to_cache(ctx, label: str | None = None) -> list[str]:
    """Write the track columns onto the cached frame(s); return the wells that could not be joined.

    With *label* ``None``, every well of ``ctx.state.dataset.cache``; otherwise that one. Frames are changed in
    place and keep their length and order. A well whose files are unreadable, or whose frame cannot be joined, is
    returned (its columns are empty) and the reason is logged.

    **This never speaks to the user.** Projectors also run on workers (a QC re-projection, a narrow read), and a
    worker may not touch a widget. What is new to report stays on the store's memo entry
    (:func:`track_store.take_unreported`); :func:`report_unreported` says it, on the window's thread.
    """
    cache = ctx.state.dataset.cache
    labels = [label] if label is not None else list(cache.keys())
    failed: list[str] = []
    for lbl in labels:
        df = cache.get(lbl)
        if df is None:
            continue
        tracks = load_for(ctx, lbl)
        why = _project_one(df, tracks)
        if why:
            _logger.warning("Tracks of well %s are not shown: %s.", lbl, why)
        if why or track_store.well_kind(tracks)[0] == "unreadable":
            failed.append(lbl)
    return failed


def report_unreported(ctx) -> str:
    """Say on screen which wells' tracks are out of date, cannot be checked or cannot be read, once each.

    **Window thread only** (it writes the status line and a toast). It takes what :func:`track_store.
    take_unreported` holds for the dataset's wells, so a well whose memo entry was already reported, or is fine,
    adds nothing; the status line gets the first well's sentence and the toast the summary of all of them.
    Returns the toast's text, ``""`` when there was nothing to say.
    """
    dataset = ctx.state.dataset
    out_dir = Path(dataset.data_dir)
    announced: dict[str, list[str]] = {"stale": [], "unverified": [], "unreadable": [], "corrections": [], "relinked": []}
    first = ""
    for lbl in sorted(dataset.well_paths or ()):
        line = track_store.take_unreported(out_dir, lbl)
        if line is None:
            continue
        first = first or line
        tracks = load_for(ctx, lbl)
        for kind in track_store.problems(tracks):
            announced[kind].append(f"{lbl}: {track_store.relink_note(tracks)}" if kind == "relinked" else lbl)
    if not first:
        return ""
    text = summary(announced["stale"], announced["unverified"], announced["unreadable"], announced["corrections"],
                   announced["relinked"])
    ctx.notify.set_status(first)
    ctx.notify.toast(text, kind="warn", msec=9000)
    return text
