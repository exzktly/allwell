"""What a load cannot use of saved work that has the right outer type: the bad rows and values, which the next save of
that section or block would leave out of the file.

The count for each is reported by the load and the section or block is noted (``keep_copy``), so the file is copied
before it is saved over. Only what is wrong in itself counts: a name of a well or group the open dataset does not have is
not damage, and a key this build does not know is not counted. A block this app wrote always counts nothing.
"""

from __future__ import annotations

import json
import logging
import math

from domain.plot_groups import validate_repair_plot_groups
from domain.selections_format import block_is_v2
from review.domain.heatmap_layout import layouts_from_dict
from review.domain.line_colors import LINE_COLOR_MODES
from review.domain.ratio_models import ratios_from_dict
from review.domain.response_colors import RESPONSE_COLOR_MODES
from review.domain.sample_variables import from_block as variables_from_block
from review.domain.significance import SIGNIFICANCE_LABEL_MODES
from review.domain.viewer_state import (
    SAVED_BLOCKS, pipeline_info_is_unreadable, resolve_pipeline_info_path,
)
from review.persistence import _doc, keep_copy
from review.persistence._doc import Dropped
from review.persistence.cell_gating import usable_block

_logger = logging.getLogger("review")

#: What a parser raises on a row or value of a shape it was never written.
_SHAPE_ERRORS = (AttributeError, KeyError, TypeError, ValueError)


def _text(value) -> bool:
    return isinstance(value, str)


def _switch(value) -> bool:
    return isinstance(value, bool)


def _number(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _texts(value) -> bool:
    return isinstance(value, list) and all(map(_text, value))


def _table(value) -> bool:
    return isinstance(value, dict)


#: What each value of the saved view is written as. ``null`` is a value that is not there.
_VIEW = {
    **dict.fromkeys(("active_centre_tab", "active_channel", "active_metric", "err_kind", "show_mode",
                     "value_label_format", "group_by_variable", "colour_by_variable", "split_by_variable",
                     "sub_split_by_variable"), _text),
    **dict.fromkeys(("use_sem", "use_fov_replicates", "show_threshold_line", "show_significance",
                     "show_value_labels"), _switch),
    **dict.fromkeys(("selected_wells", "line_order_rsets", "line_order_wells"), _texts),
    **dict.fromkeys(("selection_visibility", "legend_visible", "tabs", "fold_change"), _table),
    "line_color_mode": LINE_COLOR_MODES.__contains__,
    "response_color_mode": RESPONSE_COLOR_MODES.__contains__,
    "significance_label_mode": SIGNIFICANCE_LABEL_MODES.__contains__,
    "time_scale": lambda value: _number(value) and value > 0,
    "time_offset": _number,
    "focus_timepoint": _number,
}
_HEAT_MAP_SETTINGS = {
    **dict.fromkeys(("cmap", "scale_mode"), _text),
    **dict.fromkeys(("repset_avg", "log_scale", "show_error", "label_from_sample_map"), _switch),
    **dict.fromkeys(("vmin", "vmax", "tp_index", "tp_value"), _number),
}


def _said(bad: int, total: int, noun: str = "record") -> Dropped | None:
    return Dropped(bad, total, noun) if bad else None


def _values(block: dict, checks: dict) -> tuple[int, int]:
    held = [key for key in checks if block.get(key) is not None]
    return sum(not checks[key](block[key]) for key in held), len(held)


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


def _heat_map(section: dict) -> tuple[int, int]:
    layouts = section.get("layouts")
    if layouts is not None and not isinstance(layouts, list):
        counts = [(1, 1)]
    else:
        kept = layouts_from_dict(layouts or [])
        counts = [_rows(layouts or [], len(kept))]
        usable = iter(kept)
        for entry in layouts or []:
            if len(layouts_from_dict([entry])):
                cells = entry.get("cells") or []
                counts.append(_rows(cells, len(next(usable).cells)))
    settings = section.get("settings")
    if settings is not None:
        counts.append(_values(settings, _HEAT_MAP_SETTINGS) if isinstance(settings, dict) else (1, 1))
    return _sum(counts)


def _export_group(group) -> bool:
    return isinstance(group, dict) and all(isinstance(group.get(k) or [], list) for k in ("members", "solo_wells"))


def _saved_plot(record) -> bool:
    return isinstance(record, dict) and all(isinstance(record.get(k) or {}, dict) for k in ("params", "thresholds"))


#: Each section of ``persistence.json`` that holds rows or values: how many of them cannot be used, of how many.
_SECTIONS = {
    "ratios": (lambda rows: _rows(rows, len(ratios_from_dict(rows))), "record"),
    "plot_groups": (lambda rows: _rows(rows, len(validate_repair_plot_groups(rows))), "record"),
    "export_groups": (lambda panels: _sum(_rows_of(groups, _export_group) for groups in panels.values()), "record"),
    "line_order": (lambda held: _sum(_rows_of(held.get(k), _text) for k in ("rsets", "wells")), "value"),
    "heatmap_layouts": (_heat_map, "value"),
    "saved_plots": (lambda rows: _rows_of(rows, _saved_plot), "record"),
    "view_state": (lambda view: _values(view, _VIEW), "value"),
}
_OF_TYPE = {"ratios": list, "plot_groups": list, "saved_plots": list, "export_groups": dict, "line_order": dict,
            "heatmap_layouts": dict, "view_state": dict}


def in_section(key: str, value) -> Dropped | None:
    """What cannot be used of section *key* holding *value*. A value of the wrong outer type is ``_doc``'s to report."""
    if key not in _SECTIONS or not isinstance(value, _OF_TYPE[key]):
        return None
    count, noun = _SECTIONS[key]
    try:
        return _said(*count(value), noun)
    except _SHAPE_ERRORS as exc:
        _logger.warning("%s could not be checked row by row: %s", key, exc)
        return Dropped(1, 1, noun)


def _plain(value):
    return json.loads(json.dumps(value))


def _gone(saved, taken, default, keyed: bool) -> bool:
    """Whether *saved* was refused: *taken*, what the page made of it, is its default or holds less. A value the page
    only rewrites (an old name, a number as text it keeps) is not gone."""
    if saved is None or saved == taken:
        return False
    if isinstance(saved, dict) and isinstance(taken, dict):
        base = default if isinstance(default, dict) else {}
        return any(_gone(value, taken.get(key), base.get(key), keyed) if key in taken or key in base else keyed
                   for key, value in saved.items())
    if taken == default:
        return True
    return isinstance(saved, list) and isinstance(taken, list) and len(taken) < len(saved)


def in_page_section(page_state, saved) -> Dropped | None:
    """What of *saved*, the section of a page whose state is *page_state*, that state does not take."""
    if page_state is None or not isinstance(saved, dict):
        return None
    kind = type(page_state)
    default = _plain(kind().to_config())
    held = [key for key in default if saved.get(key) is not None]
    bad = 0
    for key in held:
        fresh = kind()
        try:
            fresh.apply_config({k: v for k, v in saved.items() if k in default})
            taken = _plain(fresh.to_config())
        except (TypeError, ValueError):
            fresh = kind()
            try:
                fresh.apply_config({key: saved[key]})
                taken = _plain(fresh.to_config())
            except (TypeError, ValueError):
                bad += 1
                continue
        # A table the person fills by name starts empty: an entry of it that is gone is a lost one.
        bad += _gone(saved[key], taken[key], default[key], keyed=default[key] == {})
    return _said(bad, len(held), "value")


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


#: The sections a page's own state reads: ``(feature slice and section)``.
_PAGE_SECTIONS = ("nanowell", "multivariate")


def in_document(state) -> list[str]:
    """Note each section of ``persistence.json`` that has rows or values which cannot be used, also one no page has read
    yet, and return what a load says about each."""
    doc = _doc.read(state)
    said = []
    for key, (_type, name) in _doc.SECTION_TYPES.items():
        dropped = (in_page_section(state.feature_slice(key), doc.get(key)) if key in _PAGE_SECTIONS
                   else in_section(key, doc.get(key)))
        if dropped is not None:
            keep_copy.note_section(state, key, name)
            said.append(dropped.text(name))
    return said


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
