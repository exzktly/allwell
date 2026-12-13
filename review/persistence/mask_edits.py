"""The mask edits file: ``<out_dir>/tracks/<WELL>_mask_corrections.json``.

The sibling of the track corrections file (``review/persistence/track_edits.py``), with the same envelope --
``{"format_version": 1, "ops": [...]}`` (2 for a file holding a volume edit, below) -- the same two errors (:class:`EditsFormatTooNew`,
:class:`EditsUnreadable`, imported from it, so one ``except`` serves both files), the same atomic and durable
write, and the same guarantees: the file is held as parsed dictionaries and every rewrite writes each one back
unchanged and in order, so an operation, a key of one, or a top-level key that a later All-Well wrote survives an
earlier one's append or removal; a file from a newer format is neither applied nor rewritten.

Besides ``ops`` the envelope carries ``label_high_water``, ``{fov: {timepoint: largest label ever written}}``: ``append_ops``
raises it and ``remove_ops`` (undo) never lowers it, which is how :func:`mint_label` knows a label was used after its
operation is gone.

Each operation is one of ``add``, ``redraw``, ``delete``, ``merge``, ``paint`` (``review/domain/mask_edits.py``
specifies them and applies them) and carries ``id``, ``fov``, ``timepoint``, ``frames``, ``source``, ``batch`` and
``written_at``; a kind this version does not know is stored as given.

**Format 2 and the plane.** In a whole-volume dataset a cell is a 3-D object, and a pixel edit is made on one plane of it, so an
operation may carry ``plane_index``: the **acquisition** (original) plane index it was made on (an integer, 0-based: §10.1's
rule that a record stores indices and a person reads numbers; never a page of the label stack, which is found through the
stack's own plane list). ``add``, ``redraw`` and ``paint`` (the pixel operations) carry it in a volume dataset, and ``delete``
may (absent, it removes the cell from every plane); ``merge`` never does. The file is written as ``format_version: 2``
**only when it holds an operation with a ``plane_index``**, so a dataset of 2-D masks keeps a file an older build still reads,
and an older build handed a volume dataset's file refuses it as too new (:class:`EditsFormatTooNew`) instead of applying its
pixel edits to the wrong plane. A version-1 file reads exactly as before. Removing the last plane-addressed operation (undo)
writes the file back at version 1.

The name deliberately does not end the way the track corrections file's does, so no listing for one can find the
other, and the guard that holds the corrections file to its one write path never has to tell the two apart.

Only the Tracking controller's mask writers call :func:`append_ops` and :func:`remove_ops`; nothing else writes
this file. Like the corrections file it joins neither the persistence registry nor ``provenance.STORED_AT`` nor
``reset_scopes.py`` (see ``track_edits.py`` for why).
"""

from __future__ import annotations

import copy
import json
import uuid
from collections.abc import Iterable, Mapping
from pathlib import Path

import numpy as np

from pipeline import track_tables
from domain.image_identity import CellKey
from review.domain import mask_edits as domain
from review.persistence._io import atomic_write_json
from review.persistence.track_edits import (
    _ID,
    EditsFormatTooNew,
    EditsUnreadable,
    _fsync_dir,
    _now,
    _same_op,
    read_edits,
)
from util.well_token import canonical_well_label

__all__ = [
    "MASK_EDITS_FORMAT_VERSION",
    "PLAIN_FORMAT_VERSION",
    "EditsFormatTooNew",
    "EditsUnreadable",
    "append_ops",
    "mask_edits_path",
    "mint_label",
    "op_problem",
    "read_mask_edits",
    "remove_ops",
]

MASK_EDITS_FORMAT_VERSION = 2
#: The version a file with no plane-addressed operation is written at, which every build that knows the file reads.
PLAIN_FORMAT_VERSION = 1
_SUFFIX = "_mask_corrections.json"
_MARKS = "label_high_water"  # {fov: {timepoint: largest label ever written}}, raised by append_ops, never lowered


def mask_edits_path(out_dir: Path, well: str) -> Path:
    """The well's mask edits file: the one that exists under any spelling of its label (``A1_mask_corrections.json``
    for ``A01``), else ``<out_dir>/tracks/<WELL>_mask_corrections.json``.

    Reading, appending and removing all go through this, so a write lands in the file that is read and never beside it.
    """
    tracks_dir = Path(out_dir) / track_tables.TRACKS_DIR
    try:
        names = sorted(entry.name for entry in tracks_dir.iterdir() if entry.name.endswith(_SUFFIX))
    except OSError:
        names = []
    for name in names:
        stem = name[: -len(_SUFFIX)]
        if (canonical_well_label(stem) or stem) == well:
            return tracks_dir / name
    return tracks_dir / f"{well}{_SUFFIX}"


def _read_doc(path: Path) -> dict:
    """The parsed file, or the empty document when there is none. Raises the two errors the module defines."""
    if not path.exists():
        return {"format_version": PLAIN_FORMAT_VERSION, "ops": []}
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise EditsUnreadable(path, str(exc)) from exc
    if not isinstance(doc, dict):
        raise EditsUnreadable(path, "the top level is not an object")
    version = doc.get("format_version")
    if isinstance(version, bool) or not isinstance(version, int):
        raise EditsUnreadable(path, "format_version is missing or not an integer")
    if version > MASK_EDITS_FORMAT_VERSION:
        raise EditsFormatTooNew(version, MASK_EDITS_FORMAT_VERSION)
    if version < 1:
        raise EditsUnreadable(path, f"format_version {version} is not a version this module wrote")
    ops = doc.get("ops")
    if not isinstance(ops, list) or not all(isinstance(op, dict) for op in ops):
        raise EditsUnreadable(path, "ops is not a list of objects")
    return doc


def read_mask_edits(out_dir: Path, well: str) -> list[dict]:
    """The well's operations in file order; ``[]`` when the file is absent."""
    return list(_read_doc(mask_edits_path(out_dir, well))["ops"])


_NEEDS = {
    "add": ("label", "polygon"),
    "redraw": ("label", "polygon"),
    "delete": ("label",),
    "merge": ("labels", "into"),
    "paint": ("label", "rle"),
}


def _check_op(op: object) -> None:
    ok = isinstance(op, dict) and isinstance(op.get("op"), str)
    plane = op.get("plane_index") if isinstance(op, dict) else None
    if plane is not None and (isinstance(plane, bool) or not isinstance(plane, (int, np.integer)) or plane < 0
                              or op.get("op") == "merge"):
        raise ValueError("an operation's plane_index is the 0-based plane it was made on (an integer; a merge has none)")
    if ok and op["op"] in _NEEDS:
        ok = (
            all(op.get(k) is not None for k in _NEEDS[op["op"]])
            and isinstance(op.get("fov"), str)
            and isinstance(op.get("timepoint"), str)
            and isinstance(op.get("frames"), Mapping)
        )
    if not ok:
        raise ValueError("an operation needs an op, its field and timepoint, the frame it was made on and its cells' labels")
    op_id = op.get("id")
    if op_id is not None and not (isinstance(op_id, str) and _ID.fullmatch(op_id)):
        raise ValueError(f"an operation's id must be 32 lower-case hex digits, not {op_id!r}")


def op_problem(op: object) -> str | None:
    """Why :func:`append_ops` would refuse *op* (its own checks), or ``None``: the one rule a preview shares with the save."""
    try:
        _check_op(op)
    except ValueError as exc:
        return str(exc)
    return None


def _plain(value: object) -> object:
    """*value* with every numpy integer or float (a label, a vertex) as the plain Python number, recursively."""
    if isinstance(value, Mapping):
        return {k: _plain(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_plain(v) for v in value]
    if isinstance(value, np.integer):
        return int(value)
    if isinstance(value, np.floating):
        return float(value)
    return value


def _written_version(ops: Iterable[Mapping]) -> int:
    """The format version a file holding *ops* is written at: 2 when one addresses a plane, else 1 (see the module docstring)."""
    return MASK_EDITS_FORMAT_VERSION if any(op.get("plane_index") is not None for op in ops) else PLAIN_FORMAT_VERSION


def _write(path: Path, doc: dict) -> None:
    doc["format_version"] = _written_version(doc["ops"])
    atomic_write_json(path, doc)
    _fsync_dir(path.parent)


def append_ops(out_dir: Path, well: str, ops: Iterable[dict]) -> list[str]:
    """Append *ops* to the well's file and return the ids written, in order.

    A missing ``id`` becomes ``uuid4().hex`` and a missing ``written_at`` the present UTC time to the second with
    a ``Z``; the caller's dictionaries are not mutated, and labels, polygon vertices and run lengths that are numpy
    numbers are written as plain ones. Raises ``ValueError`` before writing anything when a known kind lacks a key
    it needs, ``fov``, ``timepoint`` or ``frames``, or has an ``id`` that is not 32 lower-case hex digits.

    De-duplication is by ``id`` only, as in ``track_edits.append_ops``: the same id with the same content is
    skipped (and not in the result), the same id with other content raises ``ValueError``, and two operations
    with different ids are both written whatever their content. Raises :class:`EditsFormatTooNew` rather than
    rewrite a newer file.
    """
    ops = list(ops)
    for op in ops:
        _check_op(op)
    path = mask_edits_path(out_dir, well)
    doc = _read_doc(path)
    existing: list[dict] = doc["ops"]
    by_id = {op["id"]: op for op in existing if "id" in op}
    fresh: list[dict] = []
    for op in ops:
        done = _plain(copy.deepcopy(op))
        if done.get("id") is None:
            done["id"] = uuid.uuid4().hex
        elif done["id"] in by_id:
            if _same_op(by_id[done["id"]], done):
                continue
            raise ValueError(f"the id {done['id']} is already used by a different operation in the file")
        if not done.get("written_at"):
            done["written_at"] = _now()
        by_id[done["id"]] = done
        fresh.append(done)
    if not fresh:
        return []
    doc["ops"] = existing + fresh
    doc[_MARKS] = domain.raised_high_water(doc.get(_MARKS), fresh)
    _write(path, doc)
    return [op["id"] for op in fresh]


def remove_ops(out_dir: Path, well: str, ids: Iterable[str]) -> int:
    """Remove the operations with these ids and return how many were removed; an id not in the file is ignored.

    A file left with no operation is kept, with ``"ops": []``. Raises :class:`EditsFormatTooNew` rather than
    rewrite a newer file.
    """
    if isinstance(ids, (str, bytes)):
        raise TypeError("ids must be an iterable of operation ids, not a single string")
    wanted = set(ids)
    path = mask_edits_path(out_dir, well)
    doc = _read_doc(path)
    kept = [op for op in doc["ops"] if op.get("id") not in wanted]
    removed = len(doc["ops"]) - len(kept)
    if removed:
        # A file written before the record existed holds labels it has no mark for: record them before they leave.
        doc[_MARKS] = domain.raised_high_water(doc.get(_MARKS), doc["ops"])
        doc["ops"] = kept
        _write(path, doc)
    return removed


def _override_labels(out_dir: Path, well: str, fov: str, timepoint: str) -> set[int]:
    """Every label a curation override (``<out_dir>/cell_overrides.json``) names for this well's field-frame.

    Read raw, not through ``cell_overrides.load_overrides``, which drops a row whose segmentation fingerprint no longer
    matches: such a row would bind again if the zip it was saved against came back, so its label stays taken. A file that is
    absent or not readable names nothing (the same answer the overrides' own reader gives).
    """
    try:
        data = json.loads((Path(out_dir) / "cell_overrides.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return set()
    rows = data.get("overrides") if isinstance(data, dict) else None
    if not isinstance(rows, list):
        return set()
    probe = CellKey.from_row({"fov": fov, "timepoint": timepoint, "nucleus_id": "0"}, well=well)
    out: set[int] = set()
    for row in rows:
        if not isinstance(row, dict):
            continue
        key = CellKey.from_row(
            {"fov": str(row.get("fov", "")).strip(), "timepoint": str(row.get("tp", "")).strip(),
             "nucleus_id": str(row.get("nucleus_id", "")).strip()},
            well=str(row.get("well", "")).strip(),
        )
        if (key.well, key.fov, key.tp) == (probe.well, probe.fov, probe.tp) and key.nid.lstrip("-").isdigit():
            out.add(int(key.nid))
    return out


def mint_label(out_dir: Path, well: str, fov: str, timepoint: str, original: np.ndarray) -> int:
    """The label for the next cell added to field-frame ``(fov, timepoint)`` of the well, one nobody has ever used there.

    *original* is the frame as the archive holds it. The result is one more than the largest of: the archive frame's labels;
    every label an operation now in the well's mask file names; the file's high-water record for the frame, which
    withdrawing an operation (undo) never lowers; every cell the well's track corrections file addresses on the frame; and
    every label a curation override names there (see ``review.domain.mask_edits.next_label``). The caller stores it in the
    ``add`` it builds, so it never changes on re-read, and nothing that named a label (a saved link, an override) can attach
    to a later cell that was given the number. Redo rewrites the same operation with the same label, which the record
    already covers, so it neither collides nor needs a new one. Raises the errors :func:`read_mask_edits` and
    ``track_edits.read_edits`` raise.
    """
    doc = _read_doc(mask_edits_path(out_dir, well))
    taken: set[int] = {domain.high_water(doc.get(_MARKS), fov, timepoint)}
    for op in read_edits(out_dir, well):
        taken |= domain.named_cells(op, fov, timepoint)
    taken |= _override_labels(out_dir, well, fov, timepoint)
    return domain.next_label(original, doc["ops"], fov, timepoint, taken)
