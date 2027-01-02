"""Reading one well's cell tracks: the files, the staleness check, the derived columns, and a memo of the result.

Described in ``_Docs/Markdowns/ARCHITECTURE.md`` §6.2m. Everything the Tracking page, the track viewer and the
cache projector (:mod:`review.data.track_join`) show about a well comes from the one :class:`WellTracks`
:func:`load_well_tracks` returns, so they cannot disagree. The work is done once per well and kept in a memo keyed
on the size and modification time of every file it read; the projector runs on every narrow read as well as every
load and only merges.

**What a well can be.** ``record is None``: nothing was tracked for it. A record carrying the launcher's
``not_tracked`` object: the launcher decided not to track it, for a reason it wrote down. ``record ==
{"unreadable": reason}``: files exist and cannot be used. Anything else is a well with tracks, whose fields each
have a state (:data:`FIELD_STATES`); the fields that are ``stale`` are not in ``links`` or ``table``, because their
label images are no longer the ones the tracks were made from.

**Field tokens are raw.** ``fov`` in ``links``, ``table`` and the keys of ``field_states`` is the token the
pipeline wrote (``"001"``), never the normalised form the per-cell frame carries; the join normalises both sides
for the lookup only.

**Corrections apply in one order, here and nowhere else** (tracker section 6.2): the well's mask corrections change
the label images' cell sets first (:func:`_apply_mask_corrections`: removed cells leave the link table as a track
``delete`` takes them, created cells join it with no parent), and the track corrections are applied to the table that
leaves. ``WellTracks.mask_report`` says what happened to each mask operation and to which cells.

Qt-free. This module leaves with the Tracking feature (it owns it, tracker section 5.11) and nothing in the
always-present core may import it.
"""

from __future__ import annotations

import hashlib
import json
import logging
import math
import threading
import zipfile
from collections import OrderedDict
from collections.abc import Mapping
from dataclasses import dataclass, replace
from pathlib import Path

import numpy as np
import pandas as pd

from domain.image_identity import normalize_fov
from pipeline import track_tables as tt
from review.data import effective_mask
from review.domain.mask_edits import apply_mask_edits
from review.domain.track_edits import EditReport, apply_edits
from review.persistence.mask_edits import read_mask_edits
from review.persistence.track_edits import EditsFormatTooNew, EditsUnreadable, read_edits
from util.well_token import canonical_well_label

#: The states a field of a well with tracks can be in. ``tracked``, ``skipped`` and ``failed`` are the record's
#: own status; ``stale`` and ``unverified`` replace ``tracked`` when the label images were or could not be checked.
FIELD_STATES: tuple[str, ...] = ("tracked", "stale", "unverified", "skipped", "failed")

#: The memo holds results until their links tables total more rows than this (the newest entry always stays).
MEMO_MAX_ROWS = 2_000_000

_logger = logging.getLogger("review")

_ADDRESS_COLUMNS: tuple[str, ...] = tt.LINK_KEY_COLUMNS
_LINKS_SUFFIX = "_links.csv.gz"
_RECORD_SUFFIX = "_record.json"
_EDITS_SUFFIX = "_edits.json"
_MASK_EDITS_SUFFIX = "_mask_corrections.json"
_ARCHIVE_SUFFIX = "_out.zip"

#: Why a mask operation was not applied by the store, beside the reasons ``review.domain.mask_edits`` gives.
REASON_MASK_FIELD = "the field is not one of the well's tracked fields"
REASON_MASK_NO_ARCHIVE = "the image archive is not here, so the cell masks cannot be read"
REASON_MASK_NO_FRAME = "the image archive has no label image for this field and timepoint"
REASON_MASK_UNUSABLE = "the label image of this frame cannot be used"


Cell = tuple[str, str, int]


@dataclass(frozen=True)
class MaskReport:
    """What applying a well's mask corrections did, by operation id, and what it did to the tracks.

    ``applied``, ``not_applicable`` (``(id, reason)``), ``stale`` and ``unknown`` partition the operations, in
    file order (an operation with no id is ``"#<its position in the file>"``). Every cell is the raw address
    ``(fov, timepoint, nucleus_id)`` the links table uses. ``created``, ``reshaped`` and ``removed`` are the net
    change the edits made to the frames' cell sets; ``emptied`` is ``(cell, id of the operation that emptied it)``.
    ``unlinked`` is the part of ``removed`` that was a row of the tracks and left them (a removed cell the tracker
    never linked is not in it), ``orphaned`` the cells whose parent was one of those, or one of ``detached``, and which
    are therefore track starts now, ``detached`` the merged cells (the ``into`` of a merge) whose links were cut: they
    keep their row with no parent and no daughter until the user links them, and ``added`` the created cells that were given a row (no parent, position from the mask). ``problem``
    is the sentence for a mask corrections file that could not be used.
    """

    applied: tuple[str, ...] = ()
    not_applicable: tuple[tuple[str, str], ...] = ()
    stale: tuple[str, ...] = ()
    unknown: tuple[str, ...] = ()
    emptied: tuple[tuple[Cell, str], ...] = ()
    created: frozenset[Cell] = frozenset()
    reshaped: frozenset[Cell] = frozenset()
    removed: frozenset[Cell] = frozenset()
    unlinked: frozenset[Cell] = frozenset()
    orphaned: frozenset[Cell] = frozenset()
    detached: frozenset[Cell] = frozenset()
    added: frozenset[Cell] = frozenset()
    problem: str | None = None


@dataclass(frozen=True, eq=False)
class WellTracks:
    """Everything known about one well's tracks (tracker section 9.6, row C3, ruling 2).

    ``record`` is the record's dict, ``None`` when the well has no record, and ``{"unreadable": <reason>}`` when
    the record or the links file could not be read: the one case in which the dict is not a record.
    ``links`` has the derived columns and the raw ``fov``; ``table`` is the per-track table; ``field_states`` maps
    a raw field token to one of :data:`FIELD_STATES`. ``links`` also has ``track_edited``, true for every cell of
    a track a correction touched (derived here and stored in no file). ``deleted`` holds the addresses
    corrections removed from tracking (``fov``, ``timepoint``, ``nucleus_id``, sorted), ``ops`` the operations read
    from the edits file as a tuple, and ``edit_report`` what applying them did; ``None`` for a well that has no
    tracks, and, with ``problem`` set, an empty report for a well whose edits file could not be used.
    ``mask_ops`` and ``mask_report`` are the same for the well's mask corrections file, applied **before** the
    track corrections (:func:`_apply_mask_corrections`): ``links`` and ``table`` describe the cells the edited
    label images hold. ``eq=False``: the frames are not comparable with ``==``, and a result is one object held by the memo.
    """

    well: str
    record: dict | None
    links: pd.DataFrame
    table: pd.DataFrame
    field_states: dict[str, str]
    deleted: pd.DataFrame
    ops: tuple
    edit_report: EditReport | None
    mask_ops: tuple = ()
    mask_report: MaskReport | None = None


# --- Empty results --------------------------------------------------------------------------------------------


def _empty_links() -> pd.DataFrame:
    """The links table with every column and no rows, in the documented dtypes."""
    stored = pd.DataFrame({c: [] for c in tt.LINK_KEY_COLUMNS + tt.LINK_STORED_COLUMNS})
    return tt.derive_track_columns(stored, []).assign(track_edited=pd.Series([], dtype=bool))


def _empty_table() -> pd.DataFrame:
    return tt.track_table(_empty_links(), well_timepoints=[], fields={})


def _empty_deleted() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "fov": pd.Series([], dtype="string"),
            "timepoint": pd.Series([], dtype="string"),
            "nucleus_id": pd.Series([], dtype="Int64"),
        }
    )[list(_ADDRESS_COLUMNS)]


def _without_tracks(well: str, record: dict | None) -> WellTracks:
    return WellTracks(
        well=well,
        record=record,
        links=_empty_links(),
        table=_empty_table(),
        field_states={},
        deleted=_empty_deleted(),
        ops=(),
        edit_report=None,
        mask_ops=(),
        mask_report=None,
    )


def _unreadable(well: str, reason: str) -> WellTracks:
    return _without_tracks(well, {"unreadable": reason})


# --- The reading of a well as a whole -------------------------------------------------------------------------


def is_volume_record(record: Mapping | None) -> bool:
    """Whether *record* (a well's tracking record) is a whole-volume run's: a tracked field states its ``shape_vox``, the
    ``(Z, Y, X)`` of the 3-D labels it was linked on (``None`` for a 2-D field and for a field that was not tracked)."""
    fields = record.get("fields") if isinstance(record, Mapping) else None
    return isinstance(fields, Mapping) and any(
        isinstance(e, Mapping) and e.get("status") == "tracked" and e.get("shape_vox") is not None for e in fields.values()
    )


def _stated_scale(record: Mapping | None, key: str) -> float | None:
    """The finite positive number *key* of a whole-volume run's record ``parameters`` states, else ``None``."""
    parameters = record.get("parameters") if isinstance(record, Mapping) else None
    value = parameters.get(key) if isinstance(parameters, Mapping) else None
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value <= 0:
        return None
    return float(value) if is_volume_record(record) else None


def record_pixel_size(record: Mapping | None) -> float | None:
    """The XY pixel size in micrometres the tracking step scaled this well with (the record's ``parameters["um_per_px"]``), in a 2-D
    run as in a whole-volume one; ``None`` when it states none, or it is not a finite positive number."""
    parameters = record.get("parameters") if isinstance(record, Mapping) else None
    value = parameters.get("um_per_px") if isinstance(parameters, Mapping) else None
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value <= 0:
        return None
    return float(value)


def record_z_scale(record: Mapping | None) -> float | None:
    """Micrometres between two original plane indices, as a whole-volume run's record states it (``None``: it states none, or
    the run was 2-D). The step wrote it through ``util.acquisition_record.um_per_plane_index``; nothing here recomputes it."""
    return _stated_scale(record, "um_per_plane_index")


def record_scales(record: Mapping | None) -> dict[str, float]:
    """``{"um_per_px": …, "um_per_plane_index": …}`` when a whole-volume run's record states **both**, else ``{}``.

    Given to ``derive_track_columns`` and ``track_table`` they make the micrometre columns (``step_um``, ``path_um``,
    ``net_um``, ``mean_step_um``) in 3-D, from the scales the step derived its own distances with. A volume run missing either
    scale (or a 2-D run) gets none, so its lengths stay what they were: XY pixels, which the page converts with its pixel size."""
    pixel, plane = _stated_scale(record, "um_per_px"), record_z_scale(record)
    return {} if pixel is None or plane is None else {"um_per_px": pixel, "um_per_plane_index": plane}


NO_Z_INDEX = "the links file is a whole-volume run's but has no z_index column"


def well_kind(tracks: WellTracks) -> tuple[str, str]:
    """``(kind, reason)``: ``untracked`` (reason empty, or the launcher's), ``unreadable`` or ``tracked``."""
    record = tracks.record
    if record is None:
        return ("untracked", "")
    if tuple(record) == ("unreadable",):
        return ("unreadable", str(record["unreadable"]))
    not_tracked = record.get("not_tracked")
    if isinstance(not_tracked, Mapping):
        return ("untracked", str(not_tracked.get("reason") or ""))
    return ("tracked", "")


def problems(tracks: WellTracks) -> tuple[str, ...]:
    """What the user should be told about the well, from ``stale``, ``unverified`` and ``unreadable``.

    ``stale`` and ``unverified`` when any field is in that state; ``unreadable`` by :func:`well_kind`;
    ``corrections`` when :func:`correction_notes` has anything to say.
    """
    found = []
    states = set(tracks.field_states.values())
    if "stale" in states:
        found.append("stale")
    if "unverified" in states:
        found.append("unverified")
    if well_kind(tracks)[0] == "unreadable":
        found.append("unreadable")
    if correction_notes(tracks):
        found.append("corrections")
    return tuple(found)


def correction_notes(tracks: WellTracks) -> tuple[str, ...]:
    """One sentence for each way the well's corrections were not applied, in a fixed order; empty when all were.

    The edits file that could not be used (its own sentence), then the operations made on images that have since
    changed (``stale``), then the ones that no longer fit the tracks (``not_applicable``).
    """
    notes: list[str] = []
    mask = tracks.mask_report
    if mask is not None:
        if mask.problem:
            notes.append(mask.problem)
        if mask.stale:
            notes.append(
                f"{len(mask.stale)} mask correction(s) for {tracks.well} were made on images that have since changed "
                "and are not applied."
            )
        if mask.not_applicable:
            notes.append(
                f"{len(mask.not_applicable)} mask correction(s) for {tracks.well} no longer fit its cells and are "
                "not applied."
            )
    report = tracks.edit_report
    if report is None:
        return tuple(notes)
    if report.problem:
        notes.append(report.problem)
    if report.stale:
        notes.append(
            f"{len(report.stale)} correction(s) for {tracks.well} were made on images that have since changed "
            "and are not applied."
        )
    if report.not_applicable:
        notes.append(
            f"{len(report.not_applicable)} correction(s) for {tracks.well} no longer fit its tracks and are "
            "not applied."
        )
    return tuple(notes)


def removal_notes(tracks: WellTracks, before: WellTracks, *, parent_gone: bool = False) -> tuple[str, ...]:
    """Which cells an edit left without their parent, in one sentence; empty when none.

    *before* is the well as it stood before the edit and *tracks* after it. The links compared are the ones with
    every correction applied, so a link the person cut or made counts as they left it. A cell the edit took out of
    the tracks is not named. With *parent_gone*, only a cell whose parent is no longer in the tracks is: a caller whose
    corrections also cut links on purpose does not report those cuts.
    """
    was, now = _parents(before.links), _parents(tracks.links)
    lost = sorted((cell for cell, parent in was.items() if parent is not None and cell in now and now[cell] is None
                   and not (parent_gone and parent in now)),
                  key=lambda cell: (cell[0], cell[1], cell[2]))
    if not lost:
        return ()
    names = [f"cell {nucleus} at {timepoint}" for _fov, timepoint, nucleus in lost]
    listed = names[0] if len(names) == 1 else f"{', '.join(names[:-1])} and {names[-1]}"
    rest = "now has no parent and starts a track of its own" if len(names) == 1 else (
        "now have no parent and start tracks of their own")
    return (f"{listed[0].upper()}{listed[1:]} {rest}.",)


def _parents(links: pd.DataFrame) -> dict[Cell, Cell | None]:
    """Each cell of *links* and the cell it is linked from, ``None`` for a track's start."""
    rows = links[["fov", "timepoint", "nucleus_id", "prev_timepoint", "prev_nucleus_id"]]
    return {(str(f), str(t), int(n)): None if pd.isna(prev) else (str(f), str(when), int(prev))
            for f, t, n, when, prev in rows.itertuples(index=False)}


# --- Finding a well's files -----------------------------------------------------------------------------------


@dataclass(frozen=True)
class _Files:
    record: Path | None
    links: Path | None
    edits: Path | None
    archive: Path | None
    mask_edits: Path | None = None


def _listing(folder: Path, suffix: str, well: str) -> Path | None:
    """The file in *folder* ending *suffix* whose stem names *well*, under any spelling of its label.

    The folder is listed once and each stem compared as a whole (``canonical_well_label(stem) or stem``); a
    pattern built from the label would let ``A1*`` take ``A10``'s files. Of several spellings of one label the
    first in name order is taken, which for a canonical label is its own (``A01`` sorts before ``A1``).
    """
    try:
        names = sorted(entry.name for entry in folder.iterdir() if entry.name.endswith(suffix))
    except OSError:
        return None
    found = [n for n in names if (canonical_well_label(n[: -len(suffix)]) or n[: -len(suffix)]) == well]
    if not found:
        return None
    return folder / found[0]


def _find_files(out_dir: Path, well: str) -> _Files:
    """The well's four files, found by listing the folders: done on a memo miss only."""
    tracks_dir = out_dir / tt.TRACKS_DIR
    record = _listing(tracks_dir, _RECORD_SUFFIX, well)
    if record is None:
        return _Files(None, None, None, None)
    return _Files(
        record=record,
        links=_listing(tracks_dir, _LINKS_SUFFIX, well),
        edits=_listing(tracks_dir, _EDITS_SUFFIX, well),
        archive=_listing(out_dir, _ARCHIVE_SUFFIX, well),
        mask_edits=_listing(tracks_dir, _MASK_EDITS_SUFFIX, well),
    )


def _probe_files(files: _Files, out_dir: Path, well: str) -> _Files:
    """*files* with every file not found replaced by the path it would have under the label's own spelling.

    What a memo hit stats: the files the entry was built from, and where an absent one would appear, so a hit
    needs no directory listing. A file appearing under another spelling of the label is seen when the entry is
    next rebuilt or invalidated.
    """
    tracks_dir = out_dir / tt.TRACKS_DIR
    return _Files(
        record=files.record or tt.record_path(tracks_dir, well),
        links=files.links or tt.links_path(tracks_dir, well),
        edits=files.edits or tt.edits_path(tracks_dir, well),
        archive=files.archive or out_dir / f"{well}{_ARCHIVE_SUFFIX}",
        mask_edits=files.mask_edits or tracks_dir / f"{well}{_MASK_EDITS_SUFFIX}",
    )


def _stat(path: Path | None) -> tuple | None:
    """``(path, size, mtime_ns)``, or ``None`` when the file is absent."""
    if path is None:
        return None
    try:
        info = path.stat()
    except OSError:
        return None
    return (str(path), info.st_size, info.st_mtime_ns)


def _content(path: Path | None) -> str | None:
    """A digest of a small file's bytes, ``None`` when it cannot be read: size and time alone miss a same-size
    rewrite within one clock tick."""
    if path is None:
        return None
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()
    except OSError:
        return None


def _signature(probe: _Files, schema: object, sep: object) -> tuple:
    """What an entry was built from. The record and the two corrections files, which are small, count by content as
    well as size and time; the links file and the archive, which are not, by size and modification time."""
    return (
        _stat(probe.record),
        _content(probe.record),
        _stat(probe.links),
        _stat(probe.edits),
        _content(probe.edits),
        _stat(probe.mask_edits),
        _content(probe.mask_edits),
        _stat(probe.archive),
        None if schema is None else str(schema),
        None if sep is None else str(sep),
    )


# --- Building one well's result -------------------------------------------------------------------------------


def _field_states(record: dict, digests: Mapping[str, str] | None) -> dict[str, str]:
    """Each field's state: its recorded status, with ``tracked`` made ``stale`` or ``unverified`` as checked."""
    states: dict[str, str] = {}
    for fov, entry in record["fields"].items():
        status = entry.get("status") if isinstance(entry, Mapping) else None
        if status == "tracked":
            if digests is None:
                states[fov] = "unverified"
            else:
                # A field the archive has no label image for is not current, whatever the record holds.
                states[fov] = "tracked" if fov in digests and tt.labels_match(record, fov, digests[fov]) else "stale"
        elif status in ("skipped", "failed"):
            states[fov] = status
        else:
            states[fov] = "failed"
    return states


def _normalised_clash(fields: Mapping, links: pd.DataFrame | None) -> str:
    """A reason when two field tokens of the record or the links file are one field once normalised, else ``""``.

    The per-cell frame carries ``normalize_fov`` of the token, so ``001`` and ``1`` could not be told apart in it.
    """
    tokens = sorted({str(f) for f in fields} | (set() if links is None else set(links["fov"].astype(str))))
    seen: dict[str, str] = {}
    for token in tokens:
        key = normalize_fov(token)
        if key in seen:
            return f"the fields {seen[key]!r} and {token!r} are the same field once normalised"
        seen[key] = token
    return ""


def _parameter(record: dict, key: str, given: object) -> object:
    """*given*, else the record's own ``parameters[key]``: a record carries what its digests were made with."""
    if given is not None:
        return given
    parameters = record.get("parameters")
    return parameters.get(key) if isinstance(parameters, Mapping) else None


def _deleted_frame(cells: frozenset) -> pd.DataFrame:
    """The cells corrections removed from tracking, as a frame of addresses in sorted order."""
    ordered = sorted(cells)
    return pd.DataFrame(
        {
            "fov": pd.Series([c[0] for c in ordered], dtype="string"),
            "timepoint": pd.Series([c[1] for c in ordered], dtype="string"),
            "nucleus_id": pd.Series([c[2] for c in ordered], dtype="Int64"),
        }
    )[list(_ADDRESS_COLUMNS)]


def _no_report(problem: str | None = None) -> EditReport:
    return EditReport((), (), (), (), frozenset(), frozenset(), problem=problem)


def _read_corrections(well: str, files: _Files) -> tuple[list[dict], str | None]:
    """The well's operations and, when the edits file cannot be used, the sentence that says so.

    A newer or unreadable file leaves the tracker's links in place with no operations: the well still loads,
    unedited, and the sentence reaches the page through ``edit_report.problem``.
    """
    if files.edits is None:
        return [], None
    stem = files.edits.name[: -len(_EDITS_SUFFIX)]
    try:
        return read_edits(files.edits.parent.parent, stem), None
    except EditsFormatTooNew:
        return [], f"The corrections file for {well} was written by a newer All-Well and is not applied."
    except EditsUnreadable as err:
        return [], f"The corrections file for {well} could not be read and is not applied: {err.reason}"


# --- The mask corrections, applied before the track corrections -----------------------------------------------


def _read_mask_corrections(well: str, files: _Files) -> tuple[list[dict], str | None]:
    """The well's mask operations and, when the file cannot be used, the sentence that says so (as for the tracks')."""
    if files.mask_edits is None:
        return [], None
    try:
        return read_mask_edits(files.mask_edits.parent.parent, well), None
    except EditsFormatTooNew:
        return [], f"The mask corrections file for {well} was written by a newer All-Well and is not applied."
    except EditsUnreadable as err:
        return [], f"The mask corrections file for {well} could not be read and is not applied: {err.reason}"


def _pixel_centre(mask: np.ndarray, label: int, plane_indices=None) -> tuple[float, ...]:
    """The mean row and column of the pixels holding *label* (what the tracker's centroids are); for a ``ZYX`` stack, the mean
    row and column of its voxels and its Z position in **original plane indices**, ``(row, col, z_index)``.

    *plane_indices* are the acquisition plane indices of the stack's pages (``effective_mask.read_label_stack``). The Z position is
    :func:`pipeline.track_tables.z_index_from_stack_position`'s, the one rule the tracking step and the per-cell CSV use, so a
    cell created here and a cell the step linked speak the same axis (on an uneven cut it is not the mean page position)."""
    if mask.ndim == 3:
        planes, rows, cols = np.nonzero(mask == label)
        if plane_indices is None:
            plane_indices = tuple(range(mask.shape[0]))
        return (float(rows.mean()), float(cols.mean()), tt.z_index_from_stack_position(planes, plane_indices))
    rows, cols = np.nonzero(mask == label)
    return (float(rows.mean()), float(cols.mean()))


def _drifted_centre(centre: tuple[float, ...], drift: object) -> tuple[float, ...]:
    """The corrected position of a created cell: its pixel centre plus the field's cumulative drift at that
    timepoint; NaN, "not computed", when the record holds no drift entry for it, never zero. The drift is XY only (Z is never
    corrected, ``parameters["drift_axes"]``), so a Z position, when the centre has one, is carried as it is."""
    z = tuple(centre[2:])
    try:
        d_row, d_col = (float(v) for v in drift)  # type: ignore[union-attr]
    except (TypeError, ValueError):
        return (math.nan, math.nan, *z)
    if not (math.isfinite(d_row) and math.isfinite(d_col)):
        return (math.nan, math.nan, *z)
    return (round(centre[0] + d_row, 3), round(centre[1] + d_col, 3), *z)


# What applying one frame's mask operations produced, kept so that a save which changes nothing about that frame (a track
# correction, a mask operation on another frame) does not decode it and apply its operations again. The store's own memo is
# keyed on the whole corrections file, so it rebuilds on every edit; this one is keyed on everything the frame's result
# depends on: the archive file (path, size, modification time), the label member, the frame's checksum text (which the
# operations are judged stale by), and the operations addressing the frame, in order, by content (ids included, since the
# report is by id). The drift and the record play no part in it: a created cell's pixel centre is stored and the drift is
# added after.
_FRAME_RESULTS: OrderedDict[tuple, tuple] = OrderedDict()
_FRAME_RESULTS_MAX = 512


def _frame_key(archive: Path, member: str, checksum: str, ops: list[dict]) -> tuple | None:
    try:
        info = archive.stat()
        ops_text = json.dumps(ops, sort_keys=True, default=str)
    except (OSError, TypeError, ValueError):
        return None
    return (str(archive), info.st_size, info.st_mtime_ns, member, checksum, ops_text)


def _edited_frame(archive: Path, member: str, checksum: str, ops: list[dict]):
    """``(report, {created label: pixel centre})`` of applying *ops* to the label image *member* of *archive*.

    A whole-volume run's member is a ``ZYX`` stack: the operations are applied to the whole volume (each pixel edit to the page of
    its ``plane_index``, ``review.domain.mask_edits``) and a created cell's centre is ``(row, col, z_index)``.

    Raises what reading the member raises (``OSError``, ``zipfile.BadZipFile``, ``ValueError``); a failure is never kept.
    """
    key = _frame_key(archive, member, checksum, ops)
    if key is not None:
        with _LOCK:
            held = _FRAME_RESULTS.get(key)
            if held is not None:
                _FRAME_RESULTS.move_to_end(key)
                return held
    original, planes = effective_mask.read_label_stack(archive, member)
    mask, rep = apply_mask_edits(original, ops, checksum, plane_indices=planes)
    result = (rep, {int(label): _pixel_centre(mask, int(label), planes) for label in rep.created})
    if key is not None:
        with _LOCK:
            _FRAME_RESULTS[key] = result
            while len(_FRAME_RESULTS) > _FRAME_RESULTS_MAX:
                _FRAME_RESULTS.popitem(last=False)
    return result


def _created_rows(raw: pd.DataFrame, created: Mapping[Cell, tuple[float, ...]]) -> pd.DataFrame:
    """Rows for created cells in *raw*'s columns and dtypes: no parent, the position given, and nothing else.

    A table that carries ``z_index`` (a whole-volume run's) gets the created cell's own, in original plane indices; a created
    cell with no Z position (its member was one page) has NaN there, never zero."""
    rows = [
        {"fov": fov, "timepoint": tp, "nucleus_id": label, "prev_timepoint": None, "prev_nucleus_id": None,
         "corrected_row_px": at[0], "corrected_col_px": at[1],
         **({"z_index": at[2] if len(at) > 2 else math.nan} if "z_index" in raw.columns else {})}
        for (fov, tp, label), at in sorted(created.items())
    ]
    frame = pd.DataFrame(rows).reindex(columns=list(raw.columns))
    for column in raw.columns:
        frame[column] = frame[column].astype(raw[column].dtype)
    return frame


def _children_of(raw: pd.DataFrame, parents: frozenset[Cell]) -> frozenset[Cell]:
    """The cells of *raw* whose parent is one of *parents*."""
    gone = pd.DataFrame(
        {
            "fov": pd.Series([c[0] for c in parents], dtype="string"),
            "prev_timepoint": pd.Series([c[1] for c in parents], dtype="string"),
            "prev_nucleus_id": pd.Series([c[2] for c in parents], dtype="Int64"),
        }
    )
    kids = raw[list(_ADDRESS_COLUMNS) + ["prev_timepoint", "prev_nucleus_id"]].merge(
        gone, on=["fov", "prev_timepoint", "prev_nucleus_id"], how="inner"
    )
    return frozenset((str(f), str(t), int(n)) for f, t, n in kids[list(_ADDRESS_COLUMNS)].itertuples(index=False))


def _apply_mask_corrections(
    well: str, files: _Files, record: dict, raw: pd.DataFrame, states: Mapping[str, str],
    digests: Mapping | None, schema: object, sep: object,
) -> tuple[pd.DataFrame, list[dict], MaskReport, frozenset[Cell]]:
    """The links *raw* once the well's mask corrections have changed its cells, and what they did.

    Per field-frame an operation addresses, the archive's label image is read and ``apply_mask_edits`` applied with
    the archive's frame checksum; the cells the edits **removed** then leave the table the way a track ``delete``
    takes them (their daughters become roots), and the cells they **created** join it with no parent and a position
    from their pixels; **reshaped** cells keep their links, except the cell a merge made (decision D3), which is
    **detached**: its parent link is cut and its daughters become roots, its row stays. Returns the table, the operations read, the
    :class:`MaskReport` and the cells whose track the edits changed. An operation naming a stale field is stale; one
    that cannot be judged (no archive, no such frame) is ``not_applicable`` with the reason, never dropped.
    """
    ops, problem = _read_mask_corrections(well, files)
    if not ops:
        return raw, [], MaskReport(problem=problem), frozenset()
    ids = [_op_id(op, i) for i, op in enumerate(ops)]
    outcome: dict[int, tuple[str, str]] = {}
    groups: dict[tuple[str, str], list[int]] = {}
    token_of = {normalize_fov(f): f for f in record["fields"]}
    for i, op in enumerate(ops):
        fov = token_of.get(normalize_fov(op["fov"])) if isinstance(op.get("fov"), str) else None
        if fov is None:
            outcome[i] = ("na", REASON_MASK_FIELD)
        elif states.get(fov) == "stale":
            outcome[i] = ("stale", "")
        else:
            groups.setdefault((fov, str(op.get("timepoint"))), []).append(i)
    archive = files.archive if digests is not None else None
    index = {} if archive is None else effective_mask.frame_index(
        archive, schema=_parameter(record, "filename_schema", schema), sep=_parameter(record, "filename_sep", sep)
    )
    created: dict[Cell, tuple[float, ...]] = {}
    created_all: set[Cell] = set()
    reshaped: set[Cell] = set()
    removed: set[Cell] = set()
    detached: set[Cell] = set()
    emptied: list[tuple[Cell, str]] = []
    position = {op_id: i for i, op_id in reversed(list(enumerate(ids)))}
    for (fov, tp), members in groups.items():
        entry = index.get((normalize_fov(fov), tp))
        why = REASON_MASK_NO_ARCHIVE if archive is None else REASON_MASK_NO_FRAME if entry is None else ""
        edited = None
        if not why:
            try:
                edited = _edited_frame(archive, entry.member, entry.checksum, [dict(ops[i], id=ids[i]) for i in members])
            except (OSError, zipfile.BadZipFile, ValueError) as err:
                why = f"{REASON_MASK_UNUSABLE} ({err})"
        if edited is None:
            outcome.update({i: ("na", why) for i in members})
            continue
        rep, centres = edited
        for key, found in (("applied", rep.applied), ("stale", rep.stale), ("unknown", rep.unknown)):
            outcome.update({position[op_id]: (key, "") for op_id in found})
        outcome.update({position[op_id]: ("na", reason) for op_id, reason in rep.not_applicable})
        reshaped.update((fov, tp, int(v)) for v in rep.reshaped)
        removed.update((fov, tp, int(v)) for v in rep.removed)
        detached.update((fov, tp, int(v)) for v in rep.detached)
        emptied.extend(((fov, tp, int(label)), op_id) for label, op_id in rep.emptied)
        drift = (record["fields"][fov].get("drift") or {}).get(tp)
        for label in rep.created:
            created_all.add((fov, tp, int(label)))
            created[(fov, tp, int(label))] = _drifted_centre(centres[int(label)], drift)
    present = set(zip(raw["fov"].astype(str), raw["timepoint"].astype(str), raw["nucleus_id"].astype(int)))
    created = {cell: at for cell, at in created.items() if cell not in present}
    links, unlinked, orphaned, touched = raw, frozenset(), frozenset(), set()
    if removed:
        synthetic = [{"op": "delete", "cell": list(c), "frames": {c[1]: ""}, "id": f"removed-{k}"}
                     for k, c in enumerate(sorted(removed))]
        links, dropped = apply_edits(raw, synthetic, None)
        unlinked = dropped.deleted
        orphaned = _children_of(raw, unlinked) - unlinked if unlinked else frozenset()
        touched |= dropped.touched
    cut_free: frozenset[Cell] = frozenset()
    if detached:
        # a merged cell starts unlinked (D3): cut its own parent link and each daughter's, the row stays so the user can link it
        kids = _children_of(links, frozenset(detached))
        cuts = [{"op": "cut", "cell": list(c), "frames": {c[1]: ""}, "id": f"detached-{k}"}
                for k, c in enumerate(sorted(detached | kids))]
        links, cut_report = apply_edits(links, cuts, None)
        cut_free = frozenset(detached)
        orphaned = frozenset(orphaned | kids - detached)
        touched |= cut_report.touched
    if created:
        links = pd.concat([links, _created_rows(raw, created)], ignore_index=True)
        touched |= set(created)

    def listed(kind: str) -> tuple[str, ...]:
        return tuple(ids[i] for i in sorted(outcome) if outcome[i][0] == kind)

    report = MaskReport(
        applied=listed("applied"),
        not_applicable=tuple((ids[i], outcome[i][1]) for i in sorted(outcome) if outcome[i][0] == "na"),
        stale=listed("stale"),
        unknown=listed("unknown"),
        emptied=tuple(emptied),
        created=frozenset(created_all),
        reshaped=frozenset(reshaped),
        removed=frozenset(removed),
        unlinked=frozenset(unlinked),
        orphaned=frozenset(orphaned),
        detached=cut_free,
        added=frozenset(created),
        problem=problem,
    )
    return links, ops, report, frozenset(touched)


def _apply_corrections(
    well: str, files: _Files, record: dict, raw: pd.DataFrame, states: Mapping[str, str],
    digests: Mapping | None, schema: object, sep: object,
) -> tuple[pd.DataFrame, list[dict], EditReport]:
    """*raw* links with the well's corrections applied to the fields that are not stale, and what they did.

    Operations are applied to the live fields only, so one naming a cell of a stale field is not applicable
    (it names a cell that is not in the tracks). The archive's frame checksums are listed once, and only when
    there is an operation to judge and an archive to judge it by.
    """
    ops, problem = _read_corrections(well, files)
    if not ops:
        return raw, [], _no_report(problem)
    stale_fields = {f for f, s in states.items() if s == "stale"}
    in_stale = [_op_id(op, i) for i, op in enumerate(ops) if _names_a_field_of(op, stale_fields)]
    live = [op for op in ops if not _names_a_field_of(op, stale_fields)]
    checksums = None
    if digests is not None and files.archive is not None:
        checksums = tt.frame_checksums(
            files.archive,
            schema=_parameter(record, "filename_schema", schema),
            sep=_parameter(record, "filename_sep", sep),
        )
    edited, report = apply_edits(raw[~raw["fov"].isin(stale_fields)], live, checksums)
    if in_stale:
        # an operation on a stale field's cells is stale, not "not in the tracks": its field is hidden, and
        # the page counts it with the ones made on images that changed
        order = {_op_id(op, i): i for i, op in enumerate(ops)}
        report = replace(report, stale=tuple(sorted({*report.stale, *in_stale}, key=order.__getitem__)))
    return pd.concat([edited, raw[raw["fov"].isin(stale_fields)]], ignore_index=True), ops, report


def _op_id(op: Mapping, index: int) -> str:
    """The operation's id as the edit engine reports it: its own, or ``#<position>`` when it has none."""
    op_id = op.get("id")
    return op_id if isinstance(op_id, str) and op_id else f"#{index}"


def _names_a_field_of(op: Mapping, fields: set[str]) -> bool:
    """Whether any cell *op* names (``cell``, ``parent``, ``child``) lies in one of *fields*."""
    for key in ("cell", "parent", "child"):
        cell = op.get(key)
        if isinstance(cell, (list, tuple)) and cell and cell[0] in fields:
            return True
    return False


def _log_corrections(well: str, files: _Files, tracks_report: EditReport, mask_report: MaskReport) -> None:
    """A warning, naming the well and the file, for each way its corrections were not applied."""
    name = files.edits.name if files.edits is not None else f"{well}{_EDITS_SUFFIX}"
    for note in correction_notes(WellTracks(well, None, _empty_links(), _empty_table(), {}, _empty_deleted(), (),
                                            tracks_report)):
        _logger.warning("Tracks of well %s, %s: %s", well, name, note)
    mask_name = files.mask_edits.name if files.mask_edits is not None else f"{well}{_MASK_EDITS_SUFFIX}"
    for note in correction_notes(WellTracks(well, None, _empty_links(), _empty_table(), {}, _empty_deleted(), (),
                                            None, (), mask_report)):
        _logger.warning("Tracks of well %s, %s: %s", well, mask_name, note)


def _mark_edited(cells: pd.DataFrame, touched: frozenset) -> pd.DataFrame:
    """*cells* with ``track_edited``: true for every cell of the track of a cell a correction touched."""
    track_of = dict(zip(zip(cells["fov"].astype(str), cells["timepoint"].astype(str),
                            cells["nucleus_id"].astype(int)), cells["track_id"].astype(int)))
    edited_tracks = {track_of[c] for c in touched if c in track_of}
    return cells.assign(track_edited=cells["track_id"].isin(edited_tracks).to_numpy(dtype=bool))


def _build(well: str, files: _Files, schema: object, sep: object) -> WellTracks:
    if files.record is None:
        return _without_tracks(well, None)
    try:
        record = tt.read_record(files.record)
    except tt.TrackFormatTooNew:
        return _unreadable(well, "made by a newer All-Well")
    except tt.TrackError as err:
        return _unreadable(well, str(err))
    if isinstance(record.get("not_tracked"), Mapping):
        return _without_tracks(well, record)
    fields = record.get("fields")
    timepoints = record.get("timepoints")
    if not isinstance(fields, dict) or not isinstance(timepoints, list):
        return _unreadable(well, f"{files.record.name} has no fields and timepoints of the shapes a record has")

    has_tracked = any(isinstance(e, Mapping) and e.get("status") == "tracked" for e in fields.values())
    try:
        if has_tracked:
            if files.links is None:
                return _unreadable(well, "the links file is missing")
            raw = tt.read_links(files.links)
            if is_volume_record(record) and "z_index" not in raw.columns:
                return _unreadable(well, NO_Z_INDEX)
        else:
            raw = None
        clash = _normalised_clash(fields, raw)
        if clash:
            return _unreadable(well, clash)
        digests = None
        if files.archive is not None:
            try:
                digests = tt.field_digests(
                    files.archive,
                    schema=_parameter(record, "filename_schema", schema),
                    sep=_parameter(record, "filename_sep", sep),
                )
            except tt.TrackFormatError as err:
                # The tracks cannot be checked, which is what ``unverified`` says; the file at fault is the image
                # archive, so the log names it and the sentence ("the image archive") already does.
                _logger.warning("Tracks of well %s: the image archive cannot be opened (%s); the tracks are "
                                "shown unverified.", well, err)
        states = _field_states(record, digests)
        ops: list[dict] = []
        mask_ops: list[dict] = []
        mask_report = MaskReport()
        mask_touched: frozenset = frozenset()
        report = _no_report()
        if raw is None:
            links, table = _empty_links(), _empty_table()
            # no field has tracks to correct, but a broken edits file is still said so
            report = _no_report(_read_corrections(well, files)[1])
            mask_report = MaskReport(problem=_read_mask_corrections(well, files)[1])
        else:
            # Mask corrections first (the cells the label images hold are the cells the tracks may name), then the
            # track corrections, then every column derived over every field and filtered afterwards, so a
            # field's track ids are the ones written to the files and the exchange formats whether or not an
            # earlier field is stale.
            raw, mask_ops, mask_report, mask_touched = _apply_mask_corrections(
                well, files, record, raw, states, digests, schema, sep
            )
            raw, ops, report = _apply_corrections(well, files, record, raw, states, digests, schema, sep)
            scales = record_scales(record)
            derived = tt.derive_track_columns(
                raw,
                timepoints,
                field_timepoints={f: e.get("timepoints", []) for f, e in fields.items() if isinstance(e, Mapping)},
                **scales,
            )
            derived = _mark_edited(derived, report.touched | mask_touched)
            margin = _parameter(record, "edge_margin_px", None)
            table = tt.track_table(
                derived,
                well_timepoints=timepoints,
                fields=fields,
                edge_margin_px=margin if isinstance(margin, int) and not isinstance(margin, bool) else tt.EDGE_MARGIN_PX,
                **scales,
            )
            stale = {f for f, s in states.items() if s == "stale"}
            links = derived[~derived["fov"].isin(stale)].reset_index(drop=True)
            table = table[~table["fov"].isin(stale)].reset_index(drop=True)
    except tt.TrackError as err:
        return _unreadable(well, str(err))
    _log_corrections(well, files, report, mask_report)
    return WellTracks(
        well=well,
        record=record,
        links=links,
        table=table,
        field_states=states,
        deleted=_deleted_frame(report.deleted),
        ops=tuple(ops),
        edit_report=report,
        mask_ops=tuple(mask_ops),
        mask_report=mask_report,
    )


# --- The memo -------------------------------------------------------------------------------------------------


@dataclass
class _Entry:
    signature: tuple
    probe: _Files
    tracks: WellTracks
    reported: bool = False


_MEMO: OrderedDict[tuple[str, str], _Entry] = OrderedDict()
_LOCK = threading.RLock()


def _key(out_dir: Path | str, well: str) -> tuple[str, str]:
    """The memo key: the resolved folder, so ``out`` and its absolute path share an entry."""
    return (str(Path(out_dir).resolve()), well)


def _trim() -> None:
    """Drop entries from the front while their links total more than :data:`MEMO_MAX_ROWS` and more than one stays."""
    total = sum(len(e.tracks.links) for e in _MEMO.values())
    while total > MEMO_MAX_ROWS and len(_MEMO) > 1:
        _key_, dropped = _MEMO.popitem(last=False)
        total -= len(dropped.tracks.links)


def load_well_tracks(out_dir: Path | str, well: str, *, schema: object, sep: object) -> WellTracks:
    """The well's tracks, read, checked against its label images, derived and memoised.

    *schema* and *sep* are the dataset's filename schema and separator (``pipeline_info["schema"]`` and
    ``["separator"]``), with which a field's digest is recomputed from ``<well>_out.zip``. ``None`` for either
    means the record's own ``parameters["filename_schema"]`` / ``["filename_sep"]``, which are what its digests
    were made with. The memo is keyed on the resolved ``(out_dir, well)`` and holds a result only while the files
    it was built from are unchanged: the record and both corrections files (tracks and masks) by content, size and time, the links file and
    the archive by size and modification time, and the schema and separator passed. A hit stats those files and
    lists no folder; a miss lists them once.
    """
    out_dir = Path(out_dir).resolve()
    key = _key(out_dir, well)
    with _LOCK:
        held = _MEMO.get(key)
        if held is not None and held.signature == _signature(held.probe, schema, sep):
            _MEMO.move_to_end(key)
            return held.tracks
    files = _find_files(out_dir, well)
    probe = _probe_files(files, out_dir, well)
    signature = _signature(probe, schema, sep)
    tracks = _build(well, files, schema, sep)
    with _LOCK:
        _MEMO[key] = _Entry(signature, probe, tracks)
        _MEMO.move_to_end(key)
        _trim()
    return tracks


def invalidate(out_dir: Path | str, well: str) -> None:
    """Drop one well's entry, so the next :func:`load_well_tracks` reads again.

    The refresh path of an edit calls it after writing the edits file or the mask corrections file: two writes
    within one clock tick can leave a file's size and modification time unchanged.
    """
    with _LOCK:
        _MEMO.pop(_key(out_dir, well), None)


def clear_memo(keep: str | Path | None = None) -> None:
    """Drop every entry whose folder is not *keep* (every entry for ``None``), and every kept frame result."""
    with _LOCK:
        _FRAME_RESULTS.clear()
        wanted = None if keep is None else str(Path(keep).resolve())
        for key in [k for k in _MEMO if k[0] != wanted]:
            del _MEMO[key]


def record_wells(out_dir: Path | str) -> list[str]:
    """The wells that have a record file in ``<out_dir>/tracks``, as canonical labels in plate order (a name that is no well position last).

    One directory listing and nothing is read: the Tracking page asks it whether a dataset was tracked at all, and
    which wells were, before any well's tracks are loaded. A folder that cannot be listed has none.
    """
    try:
        names = sorted(e.name for e in (Path(out_dir) / tt.TRACKS_DIR).iterdir() if e.name.endswith(_RECORD_SUFFIX))
    except OSError:
        return []
    labels = (canonical_well_label(n[: -len(_RECORD_SUFFIX)]) or n[: -len(_RECORD_SUFFIX)] for n in names)
    return sorted(set(labels), key=_plate_order)


def _plate_order(label: str) -> tuple:
    """Plate-reading order (row, then column number) for a canonical well label; any other name follows, by name."""
    if canonical_well_label(label) == label:
        return (0, label[0], int(label[1:]), label)
    return (1, "", 0, label)


def take_unreported(out_dir: Path | str, well: str) -> str | None:
    """A one-line description the first time a well's memo entry is seen stale, unverified or unreadable.

    ``None`` afterwards, so a narrow re-read of the same well says nothing, and ``None`` for a well that is fine.
    A rebuilt entry (the files changed) speaks again. The line is the well's own sentence of
    :func:`review.data.track_join.summary`, with one well in it.
    """
    # cycle: track_store -> track_join -> track_store
    from review.data.track_join import summary

    with _LOCK:
        entry = _MEMO.get(_key(out_dir, well))
        if entry is None or entry.reported:
            return None
        found = problems(entry.tracks)
        if not found:
            return None
        entry.reported = True
    return summary(
        [well] if "stale" in found else [],
        [well] if "unverified" in found else [],
        [well] if "unreadable" in found else [],
        [well] if "corrections" in found else [],
    )
