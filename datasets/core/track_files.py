"""What the Datasets tools do with a dataset's ``out/tracks/`` files (tracker row C6).

A tracked dataset keeps up to six files per well in ``out/tracks/``: ``<WELL>_links.csv.gz``,
``<WELL>_tracks.csv.gz``, ``<WELL>_exchange.zip``, ``<WELL>_edits.json``, ``<WELL>_mask_corrections.json`` and,
written last, ``<WELL>_record.json``
(:mod:`pipeline.track_tables` names them). A Datasets tool that rewrites a dataset's wells and knows nothing of
them would write a destination with no tracks and nothing to say so. So each tool either carries them
(:func:`carry_track_files`, used by Merge plates and by Subset when it removes nothing from inside a well) or
says in its log that it did not, and Validate & Repair reports their state (:func:`track_findings`).

This module stays in every build, so it reads the files through ``pipeline.track_tables`` and imports nothing from
``review/``. Qt-free.
"""

from __future__ import annotations

import json
import logging
import os
import shutil
import zipfile
from collections.abc import Mapping, Sequence
from pathlib import Path

from pipeline import track_tables as tt
from util.aw_safe import swallow
from util.json_write import write_json_atomic
from util.well_token import canonical_well_label

_RECORD_SUFFIX = "_record.json"

#: What Concatenate says of a well whose tracks it does not carry, after the well's name and a colon.
TRACKS_NOT_CARRIED = (
    "tracks not carried, concatenation makes a new movie. Run the result with Track cells to track it."
)


def tracks_dir(out_dir) -> Path:
    """``<out_dir>/tracks``, where a dataset's tracking files live."""
    return Path(out_dir) / tt.TRACKS_DIR


def wells_with_track_files(out_dir) -> dict[str, str]:
    """Each canonical well that has a record under ``<out_dir>/tracks/``, mapped to the stem spelling on disk.

    ``A1_record.json`` gives ``{"A01": "A1"}``. A file whose stem is not a well is not a well's record and is
    left out. When two spellings of one well are on disk, the one sorting first wins, so the answer does not
    depend on the order the filesystem lists in.
    """
    folder = tracks_dir(out_dir)
    found: dict[str, str] = {}
    if not folder.is_dir():
        return found
    for path in sorted(folder.glob(f"*{_RECORD_SUFFIX}")):
        stem = path.name[: -len(_RECORD_SUFFIX)]
        well = canonical_well_label(stem)
        if well and well not in found:
            found[well] = stem
    return found


def has_track_files(out_dir, well: str) -> bool:
    """Whether *well* (any spelling) has a record under ``<out_dir>/tracks/``."""
    return (canonical_well_label(well) or well) in wells_with_track_files(out_dir)


def _copy_beside(src: Path, dest: Path) -> None:
    """Copy *src* to *dest* by way of a file beside *dest*, so a reader never sees half a file."""
    staging = dest.with_name(dest.name + ".tmp")
    try:
        shutil.copyfile(src, staging)
        os.replace(staging, dest)
    except BaseException:
        staging.unlink(missing_ok=True)
        raise


def _carry_record(src: Path, dest: Path, dest_well: str) -> None:
    """Write the record at *dest* with its ``well`` set to *dest_well* and nothing else changed. A record that does
    not parse as a JSON object is copied as it is: Validate reports it, and a tool that rewrote it would hide it."""
    try:
        record = json.loads(src.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        record = None
    if isinstance(record, dict):
        write_json_atomic(dest, {**record, "well": dest_well})
    else:
        _copy_beside(src, dest)


def carry_track_files(src_out, dest_out, well_map: Mapping[str, str]) -> list[str]:
    """Copy each mapped source well's tracking files into ``<dest_out>/tracks/`` under its destination name.

    *well_map* maps a canonical source well to a canonical destination well, as
    :func:`datasets.core.nanowell_tables.carry_nanowell_tables` takes it; a source well it does not name is not
    carried, and a source spelling such as ``A1_*`` is found from ``A01``. Returns the destination wells carried,
    sorted. For each, the six files that exist are copied in the order links, tracks, exchange, edits, mask
    corrections, record (the record last, so a destination holding a record holds the files it describes), each written beside its
    destination and renamed into place and named with the destination well. The record's ``well`` becomes the
    destination well. The edits file and the mask corrections file address cells by field, timepoint and label and name no
    well, so each is copied as it is. The exchange archive stores the well in its metadata, so it is carried only when the well
    keeps its name (:func:`renamed_exchange_wells` names the ones left behind). The round-trip bundles under ``out/.aw_roundtrip/`` are never carried. The tracks stay valid
    under a rename because the labels digest hashes no member names.
    """
    src_tracks, dest_tracks = tracks_dir(src_out), tracks_dir(dest_out)
    on_disk = wells_with_track_files(src_out)
    carried: list[str] = []
    for src_well, stem in sorted(on_disk.items()):
        dest_well = well_map.get(src_well)
        if dest_well is None:
            continue
        dest_tracks.mkdir(parents=True, exist_ok=True)
        for path_of in (tt.links_path, tt.tracks_path, tt.exchange_path, tt.edits_path,
                        tt.mask_corrections_path):
            if path_of is tt.exchange_path and dest_well != src_well:
                continue            # the archive's metadata names the well; a copy under a new name would lie
            src = path_of(src_tracks, stem)
            if src.is_file():
                _copy_beside(src, path_of(dest_tracks, dest_well))
        _carry_record(tt.record_path(src_tracks, stem), tt.record_path(dest_tracks, dest_well), dest_well)
        carried.append(dest_well)
    return sorted(carried)


#: The kinds of file a well's name may start, as the path functions of :mod:`pipeline.track_tables` spell them.
_KINDS = ("links.csv.gz", "tracks.csv.gz", "exchange.zip", "edits.json", "mask_corrections.json", "record.json")


def track_file_names(out_dir) -> dict[str, list[str]]:
    """Every well with any file under ``<out_dir>/tracks/`` (a record or not), mapped to its file names, sorted.

    Keys are canonical wells, so ``A1_links.csv.gz`` and ``A01_record.json`` are one well's. A file that is not
    ``<well>_<kind>`` for one of the six kinds is not a tracking file and is left out.
    """
    folder = tracks_dir(out_dir)
    found: dict[str, list[str]] = {}
    if not folder.is_dir():
        return found
    for path in sorted(folder.iterdir()):
        for kind in _KINDS:
            if path.is_file() and path.name.endswith("_" + kind):
                well = canonical_well_label(path.name[: -len(kind) - 1])
                if well:
                    found.setdefault(well, []).append(path.name)
                break
    return found


def orphan_track_wells(out_dir, wells) -> list[str]:
    """The canonical wells with tracking files of any kind that are not in *wells*, sorted."""
    return sorted(set(track_file_names(out_dir)) - set(wells))


def renamed_exchange_wells(src_out, well_map: Mapping[str, str]) -> list[str]:
    """The source wells whose exchange archive :func:`carry_track_files` leaves behind because the map renames them."""
    src_tracks = tracks_dir(src_out)
    return sorted(
        well for well, stem in wells_with_track_files(src_out).items()
        if well in well_map and well_map[well] != well and tt.exchange_path(src_tracks, stem).is_file()
    )


def drop_track_files(out_dir, wells) -> list[str]:
    """Delete every tracking file of the given canonical *wells* from ``<out_dir>/tracks/``; the wells that had any.

    Removes the folder when it ends up empty. Used by the one tool that changes a dataset where it stands.
    """
    folder = tracks_dir(out_dir)
    names = track_file_names(out_dir)
    dropped = sorted(w for w in set(wells) if w in names)
    for well in dropped:
        for name in names[well]:
            (folder / name).unlink(missing_ok=True)
    if folder.is_dir() and not any(folder.iterdir()):
        folder.rmdir()
    return dropped


def tracking_block_of(out_dir) -> dict | None:
    """The ``tracking`` block of ``<out_dir>/pipeline_info.json``, or ``None`` when absent or unreadable."""
    with swallow("reading the tracking block of pipeline_info.json", level=logging.WARNING):
        info = json.loads((Path(out_dir) / "pipeline_info.json").read_text(encoding="utf-8"))
        block = info.get("tracking") if isinstance(info, dict) else None
        return dict(block) if isinstance(block, dict) else None
    return None


def with_tracking_block(info: Mapping, block: Mapping | None) -> dict:
    """A copy of the sidecar *info* whose ``tracking`` block is *block*, or has none when *block* is ``None``.

    The one rule every Datasets tool applies: an output keeps a ``tracking`` block only when it holds at least one
    track record, and the block is the one of the source those records came from.
    """
    result = {k: v for k, v in info.items() if k != "tracking"}
    if block is not None:
        result["tracking"] = dict(block)
    return result


# --- Validate & Repair -----------------------------------------------------------------------------------------


def _out_zip_of(out_dir: Path, well: str) -> Path | None:
    """The well's ``<WELL>_out.zip`` in any spelling, or ``None``."""
    for path in sorted(out_dir.glob("*_out.zip")):
        if canonical_well_label(path.name[: -len("_out.zip")]) == well:
            return path
    return None


def _not_tracked_reason(record: Mapping) -> str | None:
    """The reason in the launcher's ``not_tracked`` object, or ``None`` when the record has no such object."""
    entry = record.get("not_tracked")
    if not isinstance(entry, Mapping):
        return None
    return str(entry.get("reason") or entry.get("status") or "no reason given")


def _well_findings(
    out_dir: Path, well: str, stem: str, schema: str | Sequence[str], sep: str,
) -> list[tuple[str, str, str]]:
    folder = tracks_dir(out_dir)
    try:
        record = tt.read_record(tt.record_path(folder, stem))
    except tt.TrackFormatTooNew:
        return [("warning", "tracks_newer", f"{well}: the tracking files were made by a newer All-Well.")]
    except tt.TrackFormatError as err:
        return [("warning", "tracks_unreadable", f"{well}: the tracking record cannot be read ({err}).")]
    reason = _not_tracked_reason(record)
    if reason is not None:
        return [("info", "tracks_not_run", f"{well}: not tracked ({reason}).")]
    fields = record.get("fields")
    fields = fields if isinstance(fields, Mapping) else {}
    tracked = sorted(str(f) for f, e in fields.items() if isinstance(e, Mapping) and e.get("status") == "tracked")
    if tracked and not tt.links_path(folder, stem).is_file():
        return [("warning", "tracks_links_missing",
                 f"{well}: the tracking record names tracked fields and the links file is missing.")]
    if not tracked:
        counts = {status: sum(1 for e in fields.values() if isinstance(e, Mapping) and e.get("status") == status)
                  for status in ("failed", "skipped")}
        why = (f"{len(fields)} field(s): {counts['failed']} failed, {counts['skipped']} skipped"
               if fields else "the record names no fields")
        return [("warning", "tracks_none",
                 f"{well}: tracking did not produce tracks for this well ({why}).")]
    out_zip = _out_zip_of(out_dir, well)
    if out_zip is None:
        return [("info", "tracks_unverified",
                 f"{well}: tracks present; they cannot be checked because {well}_out.zip is not here.")]
    try:
        digests = tt.field_digests(out_zip, schema=schema, sep=sep)
    except (tt.TrackError, zipfile.BadZipFile, OSError) as err:
        # a damaged archive, two label images for one frame, anything the digest cannot be read from: the tracks
        # cannot be checked, which is a state to report and never a reason for the scan to fail
        return [("info", "tracks_unverified",
                 f"{well}: tracks present; they cannot be checked because {out_zip.name} cannot be read ({err}).")]
    stale = [f for f in tracked if not tt.labels_match(record, f, digests.get(f, ""))]
    findings: list[tuple[str, str, str]] = []
    if stale:
        findings.append((
            "warning", "tracks_stale",
            f"{well}: the tracks of field(s) {', '.join(stale)} were made from other label images than this "
            "dataset holds and are not shown. Run the well again with Track cells."))
    findings.append(("info", "tracks_ok",
                     f"{well}: tracks present for {len(tracked) - len(stale)} of {len(fields)} field(s)."))
    return findings


def track_findings(
    out_dir, wells: Sequence[str], schema: str | Sequence[str], sep: str,
) -> list[tuple[str, str, str]]:
    """``(severity, code, message)`` for each well's tracking files, in well order. Reports; repairs nothing.

    *wells* are the dataset's canonical wells: files for a well outside them are ``tracks_orphan``, and a well with files but no record is ``tracks_record_missing``. No finding
    is an ``error``, so tracking never makes a dataset unclean, and a dataset with no ``tracks/`` folder gives
    none. Staleness is :func:`pipeline.track_tables.labels_match` against the digests
    :func:`pipeline.track_tables.field_digests` reads from the well's archive, the check the step and Review use.
    """
    out_dir = Path(out_dir)
    known = set(wells)
    with_record = wells_with_track_files(out_dir)
    files = track_file_names(out_dir)
    findings: list[tuple[str, str, str]] = []
    for well in sorted(files):
        if well not in known:
            findings.append(("warning", "tracks_orphan",
                             f"tracks/ holds files for {well}, a well this dataset does not have."))
        elif well not in with_record:
            findings.append(("warning", "tracks_record_missing",
                             f"{well}: tracks/ holds {', '.join(files[well])} and no tracking record."))
        else:
            findings.extend(_well_findings(out_dir, well, with_record[well], schema, sep))
    return findings
