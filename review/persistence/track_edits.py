"""The track corrections file: ``<out_dir>/tracks/<WELL>_edits.json``.

The file is ``{"format_version": 1, "ops": [...]}``; each operation is a dictionary (``cut``, ``link``,
``delete``, or a kind a later All-Well wrote) carrying an ``id``, a ``source``, a ``written_at`` and, where it
came with others, a ``batch``. Applying them to a link table is ``review/domain/track_edits.py``; the format is
described in ``_Docs/Markdowns/ARCHITECTURE.md`` §6.2m.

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
import numbers
import os
import re
import uuid
from collections.abc import Iterable
from datetime import datetime, timezone
from pathlib import Path

from core.safe import swallowed
from pipeline import track_tables
from review.persistence._io import atomic_write_json
from util.well_token import canonical_well_label

__all__ = [
    "EDITS_FORMAT_VERSION",
    "EditsFormatTooNew",
    "EditsUnreadable",
    "append_ops",
    "edits_path",
    "op_problem",
    "read_edits",
    "remove_ops",
]

EDITS_FORMAT_VERSION = 1

_ID = re.compile(r"[0-9a-f]{32}")  # what uuid.uuid4().hex is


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
    """The well's edits file: the one that exists under any spelling of its label (``A1_edits.json`` for ``A01``), as
    ``review.data.track_store`` finds it, else ``<out_dir>/tracks/<WELL>_edits.json`` spelled in ``pipeline.track_tables``.

    Reading, appending and removing all go through this, so a write lands in the file the store reads and never beside it.
    """
    tracks_dir = Path(out_dir) / track_tables.TRACKS_DIR
    suffix = "_edits.json"
    try:
        names = sorted(entry.name for entry in tracks_dir.iterdir() if entry.name.endswith(suffix))
    except OSError:
        names = []
    for name in names:
        stem = name[: -len(suffix)]
        if (canonical_well_label(stem) or stem) == well:
            return tracks_dir / name
    return track_tables.edits_path(tracks_dir, well)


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


def _plain_cell(value: object) -> object:
    """A ``[fov, timepoint, nucleus_id]`` with an integral id (``numpy.int64`` included) as a plain ``int``."""
    if isinstance(value, (list, tuple)) and len(value) == 3:
        fov, timepoint, nucleus_id = value
        if isinstance(nucleus_id, numbers.Integral) and not isinstance(nucleus_id, bool):
            return [fov, timepoint, int(nucleus_id)]
    return value


def _fsync_dir(directory: Path) -> None:
    """Make the replace itself durable by syncing the folder, where the platform allows (not Windows)."""
    if os.name == "nt":
        return
    fd = None
    try:
        fd = os.open(directory, os.O_RDONLY)
        os.fsync(fd)
    except OSError:
        swallowed("track_edits: directory fsync unsupported here")
    finally:
        if fd is not None:
            os.close(fd)


def _write(path: Path, doc: dict) -> None:
    atomic_write_json(path, doc)
    _fsync_dir(path.parent)


def _same_op(stored: dict, given: dict) -> bool:
    """Whether *stored* is *given* as an earlier call wrote it: every key *given* has agrees, and the file
    holds at most an ``id`` and a ``written_at`` that were filled in for it."""
    given = json.loads(json.dumps(given))
    return all(stored.get(k) == v for k, v in given.items()) and set(stored) - set(given) <= {"id", "written_at"}


def append_ops(out_dir: Path, well: str, ops: Iterable[dict]) -> list[str]:
    """Append *ops* to the well's file and return the ids written, in order.

    A missing ``id`` becomes ``uuid4().hex`` and a missing ``written_at`` the present UTC time to the second with
    a ``Z``; the caller's dictionaries are not mutated, and a nucleus id that is a numpy integer is written as a
    plain ``int``. Raises ``ValueError`` before writing anything when an operation has no string ``op``, lacks the
    cells it addresses, or has an ``id`` that is not 32 lower-case hex digits.

    De-duplication is by ``id`` only. An operation whose id the file already holds with the same content is
    skipped (re-sending one return is idempotent) and is not in the result; an id the file holds with different
    content raises ``ValueError``; two operations with different ids are both written whatever their content,
    because a repeated correction (cut, link, cut again) is a different act each time.
    Raises :class:`EditsFormatTooNew` rather than rewrite a newer file.
    """
    ops = list(ops)
    for op in ops:
        _check_op(op)
    path = edits_path(out_dir, well)
    doc = _read_doc(path)
    existing: list[dict] = doc["ops"]
    by_id = {op["id"]: op for op in existing if "id" in op}
    fresh: list[dict] = []
    for op in ops:
        done = copy.deepcopy(op)
        for name in ("cell", "parent", "child"):
            if name in done:
                done[name] = _plain_cell(done[name])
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
    path = edits_path(out_dir, well)
    doc = _read_doc(path)
    kept = [op for op in doc["ops"] if op.get("id") not in wanted]
    removed = len(doc["ops"]) - len(kept)
    if removed:
        doc["ops"] = kept
        _write(path, doc)
    return removed
