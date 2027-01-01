"""What a load cannot use of saved work that has the right outer type: the bad rows and values, which the next save of
that block would leave out of the file.

The count for each is reported by the load and the block is noted (``keep_copy``), so the file is copied
before it is saved over. Only what is wrong in itself counts: a name of a well or group the open dataset does not have is
not damage, and a key this build does not know is not counted. A block this app wrote always counts nothing.
"""

from __future__ import annotations

from domain.plot_groups import validate_repair_plot_groups
from domain.selections_format import block_is_v2
from review.domain.sample_variables import from_block as variables_from_block
from review.domain.viewer_state import (
    SAVED_BLOCKS, pipeline_info_is_unreadable, resolve_pipeline_info_path,
)
from review.persistence import _doc, keep_copy
from review.persistence._doc import Dropped
from review.persistence.cell_gating import usable_block


def _said(bad: int, total: int, noun: str = "record") -> Dropped | None:
    return Dropped(bad, total, noun) if bad else None


def _rows(value, kept: int) -> tuple[int, int]:
    return len(value) - kept, len(value)


def _rows_of(value, usable) -> tuple[int, int]:
    """*value*, a list of rows when it is there: how many *usable* refuses, and how many there are."""
    if value is None:
        return 0, 0
    if not isinstance(value, list):
        return 1, 1
    return sum(not usable(row) for row in value), len(value)


def _sum(counts) -> tuple[int, int]:
    counts = list(counts)
    return sum(bad for bad, _total in counts), sum(total for _bad, total in counts)


def _variables(block: dict) -> tuple[int, int]:
    rows = block.get("variables")
    if rows is not None and not isinstance(rows, list):
        return 1, 1
    kept = variables_from_block(block)
    listed = [row for row in rows or [] if isinstance(row, dict)]
    values = [row.get("values") or [] for row in listed]
    counts = [_rows(rows or [], len(kept.variables))]
    counts.append((sum(map(len, values)) - sum(len(v.values) for v in kept.variables), sum(map(len, values))))
    assigned = block.get("assignments")
    if assigned is not None and not isinstance(assigned, dict):
        counts.append((1, 1))
    else:
        tables = list((assigned or {}).values())
        total = sum(len(t) if isinstance(t, dict) else 1 for t in tables)
        counts.append((total - sum(len(t) for t in kept.assignments.values()), total))
    return _sum(counts)


def _definitions(block: dict) -> tuple[int, int]:
    if not block_is_v2(block):
        return 0, 0                 # an older block is upgraded, and a copy of the file is kept by that upgrade
    labels = block.get("well_labels")
    counts = [_rows_of(block.get("selections"), lambda row: isinstance(row, dict))]
    groups = block.get("plot_groups")
    if isinstance(groups, list):
        counts.append(_rows(groups, len(validate_repair_plot_groups(groups))))
    elif groups is not None:
        counts.append((1, 1))
    if isinstance(labels, dict):
        counts.append((sum(not str(v).strip() for v in labels.values()), len(labels)))
    elif labels is not None:
        counts.append((1, 1))
    if block.get("notes") is not None and not isinstance(block["notes"], str):
        counts.append((1, 1))
    return _sum(counts)


#: The blocks of ``pipeline_info.json`` counted here. The gating block's loader counts its own (``cell_gating``).
_BLOCKS = {"sample_definitions": _definitions, "variables": _variables}


def in_block(key: str, block) -> Dropped | None:
    """What cannot be used of block *key* of ``pipeline_info.json``."""
    if key not in _BLOCKS or not isinstance(block, dict):
        return None
    return _said(*_BLOCKS[key](block))


def in_pipeline_info(state) -> list[str]:
    """Note each saved block of ``pipeline_info.json`` that cannot be used whole, and return what a load says about those
    that nothing else reports (a block of the wrong type, and the gating block's entries, have their own lines)."""
    if pipeline_info_is_unreadable(state.dataset.data_dir):
        for block in SAVED_BLOCKS:
            keep_copy.note_block(state, block)
        return []
    path = resolve_pipeline_info_path(state.dataset.data_dir)
    data = _doc.parsed(path.read_bytes(), path) if path.exists() else None
    said = []
    for block, name in SAVED_BLOCKS.items():
        value = (data or {}).get(block)
        if value is None:
            continue
        dropped = in_block(block, value)
        if dropped is not None:
            said.append(dropped.text(name))
        wrong = not isinstance(value, dict) or (block == "cell_gating" and usable_block(value)[1])
        if wrong or dropped is not None:
            keep_copy.note_block(state, block)
    return said
