"""What a load cannot use of saved work that has the right outer type: the bad rows and values, which the next save of
that section or block would leave out of the file.

The count for each is reported by the load and the section or block is noted (``keep_copy``), so the file is copied
before it is saved over. Only what is wrong in itself counts: a name of a well or group the open dataset does not have is
not damage, and a key this build does not know is not counted. A block this app wrote always counts nothing.
"""

from __future__ import annotations

import logging
from pathlib import Path

from domain.plot_groups import validate_repair_plot_groups
from domain.selections_format import from_block as selections_from_block
from review.domain.heatmap_layout import layouts_from_dict
from review.domain.ratio_models import ratios_from_dict
from review.domain.sample_variables import from_block as variables_from_block
from review.domain.saved_shapes import export_group_lists, saved_plot_mappings, usable_heat_map_settings
from review.domain.selections_model import block_is_mixed
from review.domain.viewer_state import (
    SAVED_BLOCKS, pipeline_info_is_unreadable, resolve_pipeline_info_path,
)
from review.persistence import _doc, keep_copy
from review.persistence._doc import Dropped
from review.persistence.cell_gating import usable_block

_logger = logging.getLogger("review")


def _affected(lost: list, total: int, noun: str = "record") -> Dropped | None:
    """How many of *total* a reader left something of behind: *lost* names each place, once or more."""
    bad = len(set(lost))
    return Dropped(bad, max(bad, total), noun) if bad else None


def _length(value) -> int:
    return len(value) if isinstance(value, (list, dict)) else 1


def _ratios(value) -> Dropped | None:
    lost: list = []
    ratios_from_dict(value, lost=lost)
    return _affected(lost, _length(value))


def _plot_groups(value) -> Dropped | None:
    lost: list = []
    validate_repair_plot_groups(value, lost=lost)
    return _affected(lost, _length(value))


def _export_groups(panels) -> Dropped | None:
    lost: list = []
    total = 0
    for panel, groups in panels.items():
        if not isinstance(groups, list):
            if groups is not None:
                lost.append((panel, 0))
                total += 1
            continue
        total += len(groups)
        for i, group in enumerate(groups):
            inner: list = []
            if isinstance(group, dict):
                export_group_lists(group, lost=inner)
            if inner or not isinstance(group, dict):
                lost.append((panel, i))
    return _affected(lost, total)


def _line_order(held) -> Dropped | None:
    lost: list = []
    total = 0
    for key in ("rsets", "wells"):
        values = held.get(key)
        if isinstance(values, list):
            total += len(values)
            lost.extend((key, i) for i, value in enumerate(values) if not isinstance(value, str))
        elif values is not None:
            total += 1
            lost.append((key, 0))
    return _affected(lost, total, "value")


def _heat_maps(section) -> Dropped | None:
    lost: list = []
    layouts = section.get("layouts")
    layouts_from_dict(layouts, lost=lost)
    total = _length(layouts or []) + sum(len(e.get("cells") or []) for e in layouts or []
                                         if isinstance(e, dict) and isinstance(e.get("cells") or [], list))
    settings = section.get("settings")
    if isinstance(settings, dict):
        usable_heat_map_settings(settings, lost=lost)
        total += len(settings)
    elif settings is not None:
        lost.append("settings")
        total += 1
    return _affected(lost, total, "value")


def _saved_plots(rows) -> Dropped | None:
    lost: list = []
    for i, row in enumerate(rows):
        try:
            saved_plot_mappings(row)
        except (AttributeError, TypeError, ValueError):
            lost.append(i)
    return _affected(lost, len(rows))


#: Each section of ``persistence.json`` that holds rows or values: its outer type and what its reader leaves behind. The
#: saved view's is the view controller's to say, and the two pages' are their own states'.
_SECTIONS = {
    "ratios": (list, _ratios),
    "plot_groups": (list, _plot_groups),
    "export_groups": (dict, _export_groups),
    "line_order": (dict, _line_order),
    "heatmap_layouts": (dict, _heat_maps),
    "saved_plots": (list, _saved_plots),
}
#: The sections a page's own state reads: ``(feature slice and section)``.
_PAGE_SECTIONS = ("nanowell", "multivariate")


def in_page_section(page_state, saved) -> Dropped | None:
    """What of *saved*, the section of a page whose state is *page_state*, a fresh state of that kind does not take."""
    if page_state is None or not isinstance(saved, dict):
        return None
    fresh = type(page_state)()
    lost: list = []
    fresh.apply_config(saved, lost=lost)
    return _affected(lost, sum(saved.get(key) is not None for key in fresh.to_config()), "value")


def _definitions(block) -> Dropped | None:
    if block_is_mixed(block):
        return None                 # read in compatibility mode and never written over
    lost: list = []
    selections_from_block(block, lost=lost)
    total = sum(_length(block[key]) for key in ("selections", "plot_groups", "well_labels", "rep_sets", "groups")
                if block.get(key))
    return _affected(lost, total + (("notes",) in lost))


def _variables(block) -> Dropped | None:
    lost: list = []
    variables_from_block(block, lost=lost)
    rows = block.get("variables") if isinstance(block.get("variables"), list) else []
    assigned = block.get("assignments") if isinstance(block.get("assignments"), dict) else {}
    total = (len(rows) + sum(_length(row.get("values") or []) for row in rows if isinstance(row, dict))
             + sum(_length(table) for table in assigned.values()))
    return _affected(lost, total)


#: The blocks of ``pipeline_info.json`` counted here. The gating block's loader counts its own (``cell_gating``).
_BLOCKS = {"sample_definitions": _definitions, "variables": _variables}


def _counted(count, value, name: str) -> Dropped | None:
    """*count* of *value*. Counting never fails a load: what cannot be counted is reported as unreadable."""
    try:
        return count(value)
    except Exception:
        _logger.exception("%s could not be checked", name)
        return Dropped(1, 1, "record")


def in_block(key: str, block) -> Dropped | None:
    """What cannot be used of block *key* of ``pipeline_info.json``."""
    if key not in _BLOCKS or not isinstance(block, dict):
        return None
    return _counted(_BLOCKS[key], block, key)


def in_section(key: str, value) -> Dropped | None:
    """What cannot be used of section *key* holding *value*. A value of the wrong outer type is ``_doc``'s to report."""
    if key not in _SECTIONS or not isinstance(value, _SECTIONS[key][0]):
        return None
    return _counted(_SECTIONS[key][1], value, key)


def in_document(state, view_losses) -> list[str]:
    """Note each section of ``persistence.json`` that has rows or values which cannot be used, also one no page has read
    yet, and return what a load says about each. *view_losses* counts the saved view's."""
    doc = _doc.read(state)
    said = []
    for key, (kind, name) in _doc.SECTION_TYPES.items():
        value = doc.get(key)
        if key in _PAGE_SECTIONS:
            dropped = _counted(lambda v, key=key: in_page_section(state.feature_slice(key), v), value, key)
        elif key == "view_state":
            dropped = _counted(view_losses, value, key) if isinstance(value, kind) else None
        else:
            dropped = in_section(key, value)
        if dropped is not None:
            keep_copy.note_section(state, key, name)
            said.append(dropped.text(name))
    return said


def in_pipeline_info(state) -> list[str]:
    """Note each saved block of ``pipeline_info.json`` that cannot be used whole, and return what a load says about those
    that nothing else reports (a block of the wrong type, and the gating block's entries, have their own lines). With no
    file the blocks are noted too: one that is there at the first save is copied first."""
    data_dir = Path(state.dataset.data_dir)
    path = resolve_pipeline_info_path(data_dir)
    unreadable = pipeline_info_is_unreadable(data_dir)
    if unreadable or not path.exists():
        for block in SAVED_BLOCKS:
            keep_copy.note_block(state, block, keep_copy.UNREAD if unreadable else keep_copy.ABSENT)
        return []
    data = _doc.parsed(path.read_bytes(), path)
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
