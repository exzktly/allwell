"""Saved cells on disk (``<data_dir>/cell_sets.json``), and which one is excluded.

One row per set: its name, cells (``[well, fov, tp, nucleus_id]``), where and
how it was drawn, and each well's ``<well>_out.zip`` fingerprint when it was
saved — the same fingerprint ``cell_overrides.json`` stamps, for the same
reason: nucleus ids are re-allocated when a well is segmented again, so a set
saved before that names other cells after it. On load, a well whose
fingerprint changed, or cannot be read, makes that set's cells there *stale*
(``CellSetsState.stale``); they are kept on disk and left out of every use, and
the set says so. A set is never silently emptied.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path

from util.json_write import JSON_READ_ERRORS
from review.domain.cell_set import CellSet
from review.persistence import merge
from review.persistence._doc import Dropped
from review.persistence._io import content_mark
from review.persistence.cell_overrides import fingerprints_for_data_dir

_logger = logging.getLogger("review")

FILENAME = "cell_sets.json"
_SCHEMA_VERSION = 1
#: The two choices saved beside the sets, by key, as a load names one it could not read.
_CHOICES = (("exclude", "which saved cells are left out"), ("highlight", "which saved cells are highlighted"))


def path_for(ctx) -> Path | None:
    data_dir = ctx.state.dataset.data_dir
    return Path(data_dir) / FILENAME if data_dir else None


def to_payload(state) -> dict:
    return {
        "version": _SCHEMA_VERSION,
        "exclude": state.exclude,
        "highlight": state.highlight,
        "sets": [{"name": s.name, "created": s.created, "source": s.source, "note": s.note,
                  "fingerprints": dict(s.fingerprints),
                  "cells": [list(c) for c in sorted(s.cells)]} for s in state.sets],
    }


def _is_cell(cell) -> bool:
    return (isinstance(cell, (list, tuple)) and len(cell) == 4
            and all(isinstance(v, (str, int, float)) for v in cell))


def _parsed_set(row) -> tuple[CellSet, int, int] | None:
    """``(set, unusable cells, cells)`` from one saved row; ``None`` when the row cannot be read as a set."""
    if not isinstance(row, dict) or not isinstance(row.get("name"), str):
        return None
    saved, prints = row.get("cells") or [], row.get("fingerprints") or {}
    if not isinstance(saved, list) or not isinstance(prints, dict):
        return None
    cells = frozenset(tuple(str(v) for v in c) for c in saved if _is_cell(c))
    cell_set = CellSet(name=row["name"], cells=cells, created=str(row.get("created", "")),
                       source=str(row.get("source", "")), note=str(row.get("note", "")),
                       fingerprints={str(k): str(v) for k, v in prints.items()})
    return cell_set, sum(not _is_cell(c) for c in saved), len(saved)


def _unusable(payload) -> list[Dropped]:
    """What :func:`from_payload` leaves out of *payload*: whole sets, then cells of the sets it keeps."""
    rows = payload.get("sets") or []
    parsed = [_parsed_set(row) for row in rows]
    kept = [p for p in parsed if p is not None]
    lost = [Dropped(len(rows) - len(kept), len(rows), "set"),
            Dropped(sum(p[1] for p in kept), sum(p[2] for p in kept), "cell")]
    return [d for d in lost if d.bad]


def from_payload(payload: dict, current_prints: dict) -> tuple[list, dict, str | None]:
    """``(sets, stale, exclude)`` from a parsed file, staleness judged against *current_prints*."""
    sets, stale = [], {}
    for row in (payload or {}).get("sets") or ():
        parsed = _parsed_set(row)
        if parsed is None:
            _logger.warning("cell_sets.json: skipped an unreadable set %r", row)
            continue
        cell_set = parsed[0]
        per_well: dict[str, int] = {}
        for well, *_rest in cell_set.cells:
            saved, now = cell_set.fingerprints.get(well, ""), current_prints.get(well, "")
            if not saved or not now or saved != now:
                per_well[well] = per_well.get(well, 0) + 1
        sets.append(cell_set)
        if per_well:
            stale[cell_set.name] = per_well
    names = {s.name for s in sets}
    exclude = (payload or {}).get("exclude")
    return sets, stale, (exclude if isinstance(exclude, str) and exclude in names else None)


def save_to_data_dir(ctx) -> None:
    path = path_for(ctx)
    if path is None:
        return
    merge.save(ctx, path, FILENAME, to_payload(ctx.state.cell_sets), compose=lambda units: units[FILENAME],
               parse=_disk_units)


def _disk_units(data: bytes) -> dict | None:
    try:
        held = json.loads(data.decode("utf-8-sig"))
    except JSON_READ_ERRORS as exc:
        _logger.warning("Failed to read %s: %s", FILENAME, exc)
        return None
    return {FILENAME: held} if isinstance(held, dict) else None


def _as_loaded(ctx, data: bytes | None, payload: dict | None = None) -> None:
    """The saved cells on screen are what was read from the file: *data*, holding *payload*."""
    ds = ctx.state.dataset
    if not ds.data_dir:
        return
    if data is not None:
        ds.ledger.held[FILENAME] = (content_mark(data), {FILENAME: payload})
    merge.loaded(ds.ledger, FILENAME, merge.sets_mark(to_payload(ctx.state.cell_sets)), merge.sets_mark(payload))


def load_from_data_dir(ctx) -> bool | str | Dropped | list:
    """Hydrate the saved cells. ``False`` when the file is there and cannot be read. When it was read in part: the name
    of the choice that was lost (which set is left out, or highlighted) and a :class:`Dropped` for the sets, and for the
    cells of kept sets, that could not be used; one of these alone, or a list of them."""
    state = ctx.state.cell_sets
    state.sets, state.stale, state.exclude = [], {}, None
    state.highlight = state.missing_highlight = state.browsing = None
    path = path_for(ctx)
    if path is None or not path.exists():
        _as_loaded(ctx, None)
        return True
    try:
        data = path.read_bytes()
        payload = json.loads(data.decode("utf-8-sig"))
    except JSON_READ_ERRORS as exc:
        _logger.warning("Could not read saved cells from %s (%s); none loaded", path, exc)
        return False
    if not isinstance(payload, dict) or not isinstance(payload.get("sets"), list):
        _logger.warning("Could not read saved cells from %s (it holds no list of sets); none loaded", path)
        return False
    state.sets, state.stale, state.exclude = from_payload(
        payload, fingerprints_for_data_dir(ctx.state.dataset.data_dir))
    highlight = payload.get("highlight")
    state.highlight = highlight if isinstance(highlight, str) and highlight in {s.name for s in state.sets} else None
    names = {s.name for s in state.sets}
    _as_loaded(ctx, data, payload)
    lost = [name for key, name in _CHOICES if payload.get(key) is not None
            and not (isinstance(payload[key], str) and payload[key] in names)]
    if lost:
        _logger.warning("Could not read %s from %s", " and ".join(lost), path)
    parts = [" and ".join(lost)] * bool(lost) + _unusable(payload)
    for dropped in parts[bool(lost):]:
        _logger.warning("%s", dropped.text(str(path)))
    return (parts[0] if len(parts) == 1 else parts) if parts else True
