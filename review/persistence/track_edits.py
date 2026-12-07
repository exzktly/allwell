"""The track corrections file: ``<out_dir>/tracks/<WELL>_edits.json``.

The file is ``{"format_version": 1, "ops": [...]}``; each operation is a dictionary (``cut``, ``link``,
``delete``, or a kind a later All-Well wrote) carrying an ``id``, a ``source``, a ``written_at`` and, where it
came with others, a ``batch``. Applying them to a link table is ``review/domain/track_edits.py``; the format is
row L1 of ``_Docs/Markdowns/CELL_TRACKING_TRACKER.md``.

The file is held as the parsed dictionaries, and every rewrite writes each one back unchanged and in order, so an
operation (or a key of one, or a top-level key) that a later All-Well wrote survives an earlier one's append or
removal. A file written by a newer format is neither applied nor rewritten.

Only the tracking controller's ``apply_track_ops`` and ``withdraw_track_ops`` call :func:`append_ops` and
:func:`remove_ops` (decision 21); nothing else writes this file.

What the file deliberately does not join, decided here:

* the persistence registry (``registry.build_persistence_registry``), which holds debounced whole-dataset state
  saved from live state objects. This file is per well and is written only by an explicit action;
* ``provenance.STORED_AT``, whose keys are fixed file names matched by ``path.name``, which a per-well name
  cannot be. With no row there ``before_write`` returns ``None`` and the write is not logged; a provenance event
  of its own would also join ``util/provenance_log.py::EVENT_FIELDS`` and the Saved Plots cover's roster of
  events, which this change does not do;
* ``reset_scopes.py``, whose partition guard covers registry names and ``SIDECAR_DOMAINS`` only: corrections are
  dataset results like ``out/tracks/`` itself, no reset clears them, and the way to withdraw them is the Tracking
  page's *Discard corrections*.

Writes go through ``review.persistence._io.atomic_write_json``, which honours ``writes_suspended`` (a headless
report must not write into a dataset) and retries a Windows ``PermissionError``.
"""

from __future__ import annotations

import copy
import json
import uuid
from collections.abc import Iterable
from datetime import datetime, timezone
from pathlib import Path

from pipeline import track_tables
from review.persistence._io import atomic_write_json

__all__ = [
    "EDITS_FORMAT_VERSION",
    "EditsFormatTooNew",
    "EditsUnreadable",
    "append_ops",
    "edits_path",
    "read_edits",
    "remove_ops",
]

EDITS_FORMAT_VERSION = 1


class EditsFormatTooNew(Exception):
    """The edits file was written by a newer format than this build reads; it is neither applied nor rewritten."""

    def __init__(self, found: int, supported: int) -> None:
        self.found = int(found)
        self.supported = int(supported)
        super().__init__(
            f"the corrections were written in format {self.found}; this version of All-Well reads up to "
            f"format {self.supported}"
        )


class EditsUnreadable(Exception):
    """The edits file exists and is not the JSON shape this module writes."""

    def __init__(self, path: Path, reason: str) -> None:
        self.path = Path(path)
        self.reason = str(reason)
        super().__init__(f"{self.path.name} could not be read: {self.reason}")


def edits_path(out_dir: Path, well: str) -> Path:
    """``<out_dir>/tracks/<WELL>_edits.json``, spelled in ``pipeline.track_tables``."""
    return track_tables.edits_path(Path(out_dir) / track_tables.TRACKS_DIR, well)


def _read_doc(path: Path) -> dict:
    """The parsed file, or the empty document when there is none. Raises the two errors the module defines."""
    if not path.exists():
        return {"format_version": EDITS_FORMAT_VERSION, "ops": []}
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise EditsUnreadable(path, str(exc)) from exc
    if not isinstance(doc, dict):
        raise EditsUnreadable(path, "the top level is not an object")
    version = doc.get("format_version")
    if isinstance(version, bool) or not isinstance(version, int):
        raise EditsUnreadable(path, "format_version is missing or not an integer")
    if version > EDITS_FORMAT_VERSION:
        raise EditsFormatTooNew(version, EDITS_FORMAT_VERSION)
    if version < 1:
        raise EditsUnreadable(path, f"format_version {version} is not a version this module wrote")
    ops = doc.get("ops")
    if not isinstance(ops, list) or not all(isinstance(op, dict) for op in ops):
        raise EditsUnreadable(path, "ops is not a list of objects")
    return doc


def read_edits(out_dir: Path, well: str) -> list[dict]:
    """The well's operations in file order; ``[]`` when the file is absent."""
    return list(_read_doc(edits_path(out_dir, well))["ops"])


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _check_op(op: object) -> None:
    ok = isinstance(op, dict) and isinstance(op.get("op"), str)
    if ok:
        kind = op["op"]
        if kind in ("cut", "delete"):
            ok = bool(op.get("cell"))
        elif kind == "link":
            ok = bool(op.get("parent")) and bool(op.get("child"))
    if not ok:
        raise ValueError("an operation needs an op and the cells it addresses")


def _same_op_key(op: dict) -> str:
    """What makes two operations the same one: its kind, the cells it addresses and the frames it was made on."""
    return json.dumps(
        [op.get("op"), op.get("cell"), op.get("parent"), op.get("child"), op.get("frames")], sort_keys=True
    )


def append_ops(out_dir: Path, well: str, ops: Iterable[dict]) -> list[str]:
    """Append *ops* to the well's file and return the ids written, in order.

    A missing ``id`` becomes ``uuid4().hex`` and a missing ``written_at`` the present UTC time to the second with
    a ``Z``; the caller's dictionaries are not mutated. Raises ``ValueError`` before writing anything when an
    operation has no string ``op`` or lacks the cells it addresses (or reuses an id the file holds for another
    operation). An operation whose kind, cells and frames equal one already in the file (or earlier in this call)
    is not appended again, so applying one return twice writes it once, and its id is not in the result.
    Raises :class:`EditsFormatTooNew` rather than rewrite a newer file.
    """
    ops = list(ops)
    for op in ops:
        _check_op(op)
    path = edits_path(out_dir, well)
    doc = _read_doc(path)
    existing: list[dict] = doc["ops"]
    seen = {_same_op_key(op) for op in existing}
    ids = {op.get("id") for op in existing}
    fresh: list[dict] = []
    for op in ops:
        key = _same_op_key(op)
        if key in seen:
            continue
        done = copy.deepcopy(op)
        if not done.get("id"):
            done["id"] = uuid.uuid4().hex
        if done["id"] in ids:
            raise ValueError(f"the id {done['id']} is already used by another operation in the file")
        if not done.get("written_at"):
            done["written_at"] = _now()
        seen.add(key)
        ids.add(done["id"])
        fresh.append(done)
    if not fresh:
        return []
    doc["ops"] = existing + fresh
    atomic_write_json(path, doc)
    return [op["id"] for op in fresh]


def remove_ops(out_dir: Path, well: str, ids: Iterable[str]) -> int:
    """Remove the operations with these ids and return how many were removed; an id not in the file is ignored.

    A file left with no operation is kept, with ``"ops": []``. Raises :class:`EditsFormatTooNew` rather than
    rewrite a newer file.
    """
    wanted = set(ids)
    path = edits_path(out_dir, well)
    doc = _read_doc(path)
    kept = [op for op in doc["ops"] if op.get("id") not in wanted]
    removed = len(doc["ops"]) - len(kept)
    if removed:
        doc["ops"] = kept
        atomic_write_json(path, doc)
    return removed
