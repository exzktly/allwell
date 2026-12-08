"""Applying a well's track corrections to its link table.

A correction is one operation addressing cells, never tracks (``cut``, ``link`` or ``delete``; the file they
live in is read and written by ``review/persistence/track_edits.py``, and its format is described in
``_Docs/Markdowns/ARCHITECTURE.md`` §6.2m). :func:`apply_edits` takes the link table the tracker wrote and
the operations in file order and returns the table the operations leave, plus an :class:`EditReport` saying
what happened to each one. It reads no file and builds no widget, so an in-app editor can call it on a
proposed operation to preview it or to refuse it before anything is saved.

Every operation is judged against the table the operations before it left, in list order, so the order is part
of the meaning: ``cut`` then ``link`` of one child ends linked to the new parent, and the reverse ends unlinked.

An operation that cannot be applied is reported and changes nothing: not silently dropped, not half applied.
It is ``unknown`` (a kind this version does not know), ``not_applicable`` with one of the ``REASON_*`` texts,
or ``stale`` (a frame it was made on has changed since).

The input frame is never mutated. Pandas only; no Qt, no file access.
"""

from __future__ import annotations

import numbers
from collections.abc import Mapping
from dataclasses import dataclass

import numpy as np
import pandas as pd

from util.timepoint import sort_key

__all__ = [
    "EditReport",
    "apply_edits",
    "REASON_MALFORMED",
    "REASON_NO_CELL",
    "REASON_NO_LINK",
    "REASON_OTHER_FIELD",
    "REASON_NOT_EARLIER",
    "REASON_ALREADY",
    "REASON_THIRD_DAUGHTER",
]

REASON_MALFORMED = "the operation is missing a key or has a value of the wrong type"
REASON_NO_CELL = "the cell is not in the tracks"
REASON_NO_LINK = "the cell has no link to cut"
REASON_OTHER_FIELD = "the two cells are in different fields"
REASON_NOT_EARLIER = "the parent is not at an earlier timepoint than the child"
REASON_ALREADY = "the link is already there"
REASON_THIRD_DAUGHTER = "the parent already has two daughters"

_KINDS = ("cut", "link", "delete")
_MAX_DAUGHTERS = 2

Cell = tuple[str, str, int]


@dataclass(frozen=True)
class EditReport:
    """What applying a list of operations did, by operation id.

    ``problem`` is always ``None`` from :func:`apply_edits`; ``load_well_tracks`` sets it when the edits file
    could not be read. An operation with no id is reported as ``"#<its index in the list>"``.
    """

    applied: tuple[str, ...]
    not_applicable: tuple[tuple[str, str], ...]  # (id, reason)
    stale: tuple[str, ...]
    unknown: tuple[str, ...]
    touched: frozenset[tuple[str, str, int]]  # cells still in the table
    deleted: frozenset[tuple[str, str, int]]  # cells removed from it
    problem: str | None = None


def _cell(value: object) -> Cell | None:
    """*value* as a cell address, or ``None`` when it is not a ``[str, str, int]`` list or tuple."""
    if not isinstance(value, (list, tuple)) or len(value) != 3:
        return None
    fov, timepoint, nucleus_id = value
    if not isinstance(fov, str) or not isinstance(timepoint, str):
        return None
    if isinstance(nucleus_id, bool) or not isinstance(nucleus_id, numbers.Integral):
        return None
    return (fov, timepoint, int(nucleus_id))


def _frames(op: Mapping) -> dict[str, str] | None:
    """The operation's ``frames`` as a timepoint-to-checksum mapping, or ``None`` when it is not one."""
    frames = op.get("frames")
    if not isinstance(frames, Mapping):
        return None
    if not all(isinstance(k, str) and isinstance(v, str) for k, v in frames.items()):
        return None
    return dict(frames)


class _Table:
    """The mutable working state of one :func:`apply_edits` call: the links as Python lists plus two indexes."""

    def __init__(self, links: pd.DataFrame) -> None:
        keys = zip(links["fov"].tolist(), links["timepoint"].tolist(), links["nucleus_id"].tolist())
        self.keys: list[Cell] = [(str(f), str(t), int(n)) for f, t, n in keys]
        prev_tp = links["prev_timepoint"].tolist()
        prev_id = links["prev_nucleus_id"].tolist()
        self.parent: list[Cell | None] = []
        for (fov, _tp, _n), ptp, pid in zip(self.keys, prev_tp, prev_id):
            self.parent.append(None if pd.isna(ptp) or pd.isna(pid) else (fov, str(ptp), int(pid)))
        self.position: dict[Cell, int] = {key: i for i, key in enumerate(self.keys)}
        self.children: dict[Cell, set[Cell]] = {}
        for key, parent in zip(self.keys, self.parent):
            if parent is not None:
                self.children.setdefault(parent, set()).add(key)
        self.alive = [True] * len(self.keys)

    def has(self, cell: Cell) -> bool:
        return cell in self.position

    def set_parent(self, cell: Cell, parent: Cell | None) -> None:
        index = self.position[cell]
        old = self.parent[index]
        if old is not None:
            self.children[old].discard(cell)
        self.parent[index] = parent
        if parent is not None:
            self.children.setdefault(parent, set()).add(cell)

    def remove(self, cell: Cell) -> None:
        self.set_parent(cell, None)
        self.alive[self.position.pop(cell)] = False


def _is_stale(cells: list[Cell], frames: dict[str, str], checksums: Mapping[tuple[str, str], str]) -> bool:
    """Whether any frame the operation names differs from the archive's, or is no longer in it."""
    for timepoint, wanted in frames.items():
        fovs = {c[0] for c in cells if c[1] == timepoint} or {cells[0][0]}
        for fov in fovs:
            if checksums.get((fov, timepoint)) != wanted:
                return True
    return False


def _cut(table: _Table, op: Mapping, touched: set[Cell]) -> str | None:
    cell = _cell(op["cell"])
    if cell is None or not table.has(cell):
        return REASON_NO_CELL
    former = table.parent[table.position[cell]]
    if former is None:
        return REASON_NO_LINK
    table.set_parent(cell, None)
    touched.add(cell)
    if table.has(former):
        touched.add(former)
    return None


def _link(table: _Table, op: Mapping, touched: set[Cell]) -> str | None:
    parent = _cell(op["parent"])
    child = _cell(op["child"])
    if parent is None or child is None or not table.has(parent) or not table.has(child):
        return REASON_NO_CELL
    if parent[0] != child[0]:
        return REASON_OTHER_FIELD
    if not sort_key(parent[1]) < sort_key(child[1]):
        return REASON_NOT_EARLIER
    former = table.parent[table.position[child]]
    if former == parent:
        return REASON_ALREADY
    if len(table.children.get(parent, ())) >= _MAX_DAUGHTERS:
        return REASON_THIRD_DAUGHTER
    table.set_parent(child, parent)
    touched.update((child, parent))
    if former is not None and table.has(former):
        touched.add(former)
    return None


def _delete(table: _Table, op: Mapping, touched: set[Cell], deleted: set[Cell]) -> str | None:
    cell = _cell(op["cell"])
    if cell is None or not table.has(cell):
        return REASON_NO_CELL
    former = table.parent[table.position[cell]]
    pointing = sorted(table.children.get(cell, ()))
    for child in pointing:
        table.set_parent(child, None)
    table.remove(cell)
    touched.discard(cell)
    deleted.add(cell)
    if former is not None and table.has(former):
        touched.add(former)
    touched.update(pointing)
    return None


def _required_keys(kind: str) -> tuple[str, ...]:
    return ("parent", "child", "frames") if kind == "link" else ("cell", "frames")


def _cells_of(op: Mapping) -> list[Cell] | None:
    """The operation's addressed cells in order, or ``None`` when one is not a ``[str, str, int]``."""
    names = ("parent", "child") if op["op"] == "link" else ("cell",)
    cells = [_cell(op[name]) for name in names]
    return None if any(c is None for c in cells) else cells  # type: ignore[return-value]


def apply_edits(
    links: pd.DataFrame,
    ops: list[dict],
    frame_checksums: Mapping[tuple[str, str], str] | None,
) -> tuple[pd.DataFrame, EditReport]:
    """The link table after *ops*, applied in list order, and a report of what each one did.

    *links* is a link table and may carry columns beyond the key and stored ones, which pass through untouched
    (a deleted cell's row is removed whole). *frame_checksums* maps ``(fov, timepoint)`` to the archive's frame
    checksum, or is ``None`` when the archive is not on this machine: then no operation can be checked and none
    is stale.
    """
    table = _Table(links)
    applied: list[str] = []
    not_applicable: list[tuple[str, str]] = []
    stale: list[str] = []
    unknown: list[str] = []
    touched: set[Cell] = set()
    deleted: set[Cell] = set()

    for index, op in enumerate(ops):
        op_id = op.get("id") if isinstance(op, Mapping) else None
        op_id = op_id if isinstance(op_id, str) and op_id else f"#{index}"
        kind = op.get("op") if isinstance(op, Mapping) else None
        if kind not in _KINDS:
            unknown.append(op_id)
            continue
        if not all(key in op for key in _required_keys(kind)):
            not_applicable.append((op_id, REASON_MALFORMED))
            continue
        cells = _cells_of(op)
        frames = _frames(op)
        # every distinct timepoint the operation names must carry a frame digest, or its staleness could not
        # be judged (decision 8a): an operation that does not cover them is malformed, never applied unchecked
        if cells is None or frames is None or not {c[1] for c in cells} <= frames.keys():
            not_applicable.append((op_id, REASON_MALFORMED))
            continue
        if frame_checksums is not None and _is_stale(cells, frames, frame_checksums):
            stale.append(op_id)
            continue
        if kind == "cut":
            reason = _cut(table, op, touched)
        elif kind == "link":
            reason = _link(table, op, touched)
        else:
            reason = _delete(table, op, touched, deleted)
        if reason is None:
            applied.append(op_id)
        else:
            not_applicable.append((op_id, reason))

    out = _rebuilt(links, table)
    report = EditReport(
        applied=tuple(applied),
        not_applicable=tuple(not_applicable),
        stale=tuple(stale),
        unknown=tuple(unknown),
        touched=frozenset(touched),
        deleted=frozenset(deleted),
    )
    return out, report


def _missing_for(dtype: object) -> object:
    return pd.NA if isinstance(dtype, pd.api.extensions.ExtensionDtype) else np.nan


def _rebuilt(links: pd.DataFrame, table: _Table) -> pd.DataFrame:
    """A copy of *links* with the final links written back in the input's own dtypes, deleted rows removed."""
    out = links.copy()
    tp_dtype = links["prev_timepoint"].dtype
    id_dtype = links["prev_nucleus_id"].dtype
    tps = [_missing_for(tp_dtype) if p is None else p[1] for p in table.parent]
    ids = [_missing_for(id_dtype) if p is None else p[2] for p in table.parent]
    out["prev_timepoint"] = pd.Series(tps, index=links.index, dtype=tp_dtype)
    out["prev_nucleus_id"] = pd.Series(ids, index=links.index, dtype=id_dtype)
    if not all(table.alive):
        out = out[np.asarray(table.alive, dtype=bool)]
    return out
