"""Reading one well's cell tracks: the files, the staleness check, the derived columns, and a memo of the result.

Row C3 of ``_Docs/Markdowns/CELL_TRACKING_TRACKER.md``. Everything the Tracking page, the track viewer and the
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

Qt-free. This module leaves with the Tracking feature (it owns it, tracker section 5.11) and nothing in the
always-present core may import it.
"""

from __future__ import annotations

import hashlib
import logging
import threading
from collections import OrderedDict
from collections.abc import Mapping
from dataclasses import dataclass, replace
from pathlib import Path

import pandas as pd

from domain.image_identity import normalize_fov
from pipeline import track_tables as tt
from review.domain.track_edits import EditReport, apply_edits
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
_ARCHIVE_SUFFIX = "_out.zip"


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
    ``eq=False``: the frames are not comparable with ``==``, and a result is one object held by the memo.
    """

    well: str
    record: dict | None
    links: pd.DataFrame
    table: pd.DataFrame
    field_states: dict[str, str]
    deleted: pd.DataFrame
    ops: tuple
    edit_report: EditReport | None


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
    )


def _unreadable(well: str, reason: str) -> WellTracks:
    return _without_tracks(well, {"unreadable": reason})


# --- The reading of a well as a whole -------------------------------------------------------------------------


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
    report = tracks.edit_report
    if report is None:
        return ()
    notes = [report.problem] if report.problem else []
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


# --- Finding a well's files -----------------------------------------------------------------------------------


@dataclass(frozen=True)
class _Files:
    record: Path | None
    links: Path | None
    edits: Path | None
    archive: Path | None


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


def _content(path: Path) -> str | None:
    """A digest of a small file's bytes, ``None`` when it cannot be read: size and time alone miss a same-size
    rewrite within one clock tick."""
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()
    except OSError:
        return None


def _signature(probe: _Files, schema: object, sep: object) -> tuple:
    """What an entry was built from. The record and the edits file, which are small, count by content as well as
    size and time; the links file and the archive, which are not, by size and modification time."""
    return (
        _stat(probe.record),
        _content(probe.record),
        _stat(probe.links),
        _stat(probe.edits),
        _content(probe.edits),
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


def _log_corrections(well: str, files: _Files, tracks_report: EditReport) -> None:
    """A warning, naming the well and the edits file, for each way its corrections were not applied."""
    notes = correction_notes(WellTracks(well, None, _empty_links(), _empty_table(), {}, _empty_deleted(), (),
                                        tracks_report))
    name = files.edits.name if files.edits is not None else f"{well}{_EDITS_SUFFIX}"
    for note in notes:
        _logger.warning("Tracks of well %s, %s: %s", well, name, note)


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
        report = _no_report()
        if raw is None:
            links, table = _empty_links(), _empty_table()
            # no field has tracks to correct, but a broken edits file is still said so
            report = _no_report(_read_corrections(well, files)[1])
        else:
            # Corrections first, then every column derived over every field and filtered afterwards, so a
            # field's track ids are the ones written to the files and the exchange formats whether or not an
            # earlier field is stale.
            raw, ops, report = _apply_corrections(well, files, record, raw, states, digests, schema, sep)
            derived = tt.derive_track_columns(
                raw,
                timepoints,
                field_timepoints={f: e.get("timepoints", []) for f, e in fields.items() if isinstance(e, Mapping)},
            )
            derived = _mark_edited(derived, report.touched)
            margin = _parameter(record, "edge_margin_px", None)
            table = tt.track_table(
                derived,
                well_timepoints=timepoints,
                fields=fields,
                edge_margin_px=margin if isinstance(margin, int) and not isinstance(margin, bool) else tt.EDGE_MARGIN_PX,
            )
            stale = {f for f, s in states.items() if s == "stale"}
            links = derived[~derived["fov"].isin(stale)].reset_index(drop=True)
            table = table[~table["fov"].isin(stale)].reset_index(drop=True)
    except tt.TrackError as err:
        return _unreadable(well, str(err))
    _log_corrections(well, files, report)
    return WellTracks(
        well=well,
        record=record,
        links=links,
        table=table,
        field_states=states,
        deleted=_deleted_frame(report.deleted),
        ops=tuple(ops),
        edit_report=report,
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
    it was built from are unchanged: the record and the edits file by content, size and time, the links file and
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

    The refresh path of an edit calls it after writing the edits file: two writes within one clock tick can leave
    a file's size and modification time unchanged.
    """
    with _LOCK:
        _MEMO.pop(_key(out_dir, well), None)


def clear_memo(keep: str | Path | None = None) -> None:
    """Drop every entry whose folder is not *keep* (every entry for ``None``)."""
    with _LOCK:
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
