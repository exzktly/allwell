"""The dataset's saved lists of cells: what is on them (``agent.cell_lists``) and changes to one (``agent.save_cell_list``).

**A change rests on what the file holds now.** The lists are written by ``review/persistence/checked_update.py`` like every
other save of an agent, so a list that another program has changed since the dataset was opened is refused, not written over.

**What undoes a change is as small as the change.** A list can hold tens of thousands of cells, so ``before`` is not the list:
it is the cells the request put on it and took off it, with the list's own row of the file less its cells. Passed back as
``restore`` it leaves the lists as they were, place and date and origin included. It is refused once those cells were changed
again, as it would then undo somebody else's work.

A list that is left without cells is gone, as the app has none that is empty. One that is in force anywhere is not taken away
like that: whether its cells count is the person's own setting.
"""

from __future__ import annotations

import json
from datetime import datetime

from agent import open_windows
from agent.protocol import CellAddress, ChangedCellList, ReadCellLists, Refused, SaveCellList, jsonable, need
from domain.image_identity import CellKey, cell_row_mask, normalize_tp
from domain.tp_match import tp_close
from review.core import cell_sets
from review.data import dataset_dims
from review.data.data_loading import get_rows
from review.data.saved_cells_gate import apply_saved_cells_gate_to_cache
from review.persistence import cell_sets as on_disk
from review.persistence.cell_overrides import well_zip_fingerprints
from review.persistence.checked_update import ABSENT, ChangedUnderneath, replace_blocks
from util.timepoint import hours_label

from ._image_page import hours_of

#: How many cells one request changes or reads. ``cell_images`` shows a hundred at a time.
MAX_CELLS = 1000
_SOURCE = "AI assistant"
_CHANGED = ("The saved lists of cells were changed since this dataset was opened here, so nothing was saved. Open the dataset "
            "again and look at them first.")


def cell_lists(ctx, params: ReadCellLists) -> dict:
    """Every saved list, or the cells of one, or :class:`Refused`."""
    held = cell_sets.sets(ctx)
    if params.name is None:
        if params.skip or params.count != ReadCellLists().count:
            raise Refused("count and skip are of one list's cells. Name the list.")
        return {"lists": [_about(ctx, s) for s in held]}
    need(params.name, [s.name for s in held], "saved list of cells")
    if not 1 <= params.count <= MAX_CELLS or params.skip < 0:
        raise Refused(f"count must be from 1 to {MAX_CELLS}, and skip cannot be negative.")
    asked = cell_sets.find(ctx, params.name)
    usable = cell_sets.usable_cells(ctx, asked)
    cells = sorted(asked.cells, key=_in_order)
    shown = cells[params.skip:params.skip + params.count]
    hours = hours_of(ctx, {c[0] for c in shown} & set(dataset_dims.well_options(ctx)))
    by_tp = {normalize_tp(token): h for token, h in hours.items()}
    return {"list": _about(ctx, asked), "cells": [
        {"well": w, "fov": f, "timepoint_h": by_tp.get(t), "cell": int(float(n)), "usable": (w, f, t, n) in usable}
        for w, f, t, n in shown], "cells_not_listed": len(cells) - len(shown)}


def _in_order(key: tuple) -> tuple:
    return key[0], key[1], float(key[2]) if key[2].replace(".", "", 1).isdigit() else 0.0, float(key[3])


def _about(ctx, asked) -> dict:
    return {"name": asked.name, "cells": len(asked.cells), "wells": sorted({c[0] for c in asked.cells}),
            "created": asked.created or None, "source": asked.source or None, "note": asked.note or None,
            "left_out": cell_sets.stale_summary(ctx, asked) or None, "in_force": list(cell_sets.in_force(ctx).get(asked.name, ()))}


def save_cell_list(ctx, params: SaveCellList) -> dict:
    """Make the change *params* asks for, and answer with what it was and what undoes it, or :class:`Refused`."""
    path = on_disk.path_for(ctx)
    doc = _as_read(ctx, path)
    rows = [dict(row) for row in doc.get("sets") or ()]
    name = params.name if params.restore is None else params.restore.name
    was = cell_sets.find(ctx, name) if name else None
    added, removed = _undone(ctx, params, was) if params.restore is not None else _asked(ctx, params, was)
    cells = (was.cells if was else frozenset()) - removed | added
    where = cell_sets.in_force(ctx).get(name, ())
    if not cells and where:
        raise Refused(f"This would take {name} away, and it is {' and '.join(where)}. The person can end that on the Saved Cells page.")
    place = next((i for i, row in enumerate(rows) if row.get("name") == name), len(rows))
    row = rows.pop(place) if was else None
    before = ChangedCellList(str(ctx.state.dataset.data_dir), name, place,
                             None if row is None else {k: v for k, v in row.items() if k != "cells"},
                             len(cells), _listed(removed), _listed(added))
    if cells:
        about = _row(ctx, params, name, cells, before.saved)
        rows.insert(params.restore.place if params.restore is not None and not was else place, about)
    open_windows.refuse_if_open(ctx.state.dataset.data_dir)
    try:
        replace_blocks(ctx, path, {"version": doc.get("version", on_disk.to_payload(ctx.state.cell_sets)["version"]), "sets": rows},
                       {key: doc.get(key, ABSENT) for key in ("sets", "exclude", "highlight")}, create_missing=True)
    except ChangedUnderneath as exc:
        raise Refused(_CHANGED) from exc
    except OSError as exc:
        raise Refused(f"The list could not be saved, and nothing was changed: {exc}") from exc
    on_disk.load_from_data_dir(ctx)
    apply_saved_cells_gate_to_cache(ctx)
    from review.core.selection_controller import invalidate_stats_cache

    invalidate_stats_cache(ctx)
    now = cell_sets.find(ctx, name)
    return jsonable({"saved_to": str(path), "before": before, "list": None if now is None else _about(ctx, now),
                     "cells_before": len(was.cells) if was else 0, "cells_added": len(added), "cells_removed": len(removed),
                     "changes_results": cell_sets.EXCLUDED in where, "note": open_windows.SAVED})


def _as_read(ctx, path) -> dict:
    """The file's own content, once it is what this process loaded."""
    try:
        doc = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    except (OSError, ValueError) as exc:
        raise Refused(f"The dataset's saved lists of cells could not be read, so none was changed: {exc}") from exc
    lists, _stale, exclude = on_disk.from_payload(doc, {})
    if len(lists) != len(doc.get("sets") or ()):
        raise Refused("One of the dataset's saved lists of cells is damaged, so none was changed.")
    if lists != cell_sets.sets(ctx) or exclude != ctx.state.cell_sets.exclude:
        raise Refused(_CHANGED)
    return doc


def _asked(ctx, params: SaveCellList, was) -> tuple[frozenset, frozenset]:
    """The cells to put on the list and to take off it, each found where the request says it is."""
    if not (params.name or "").strip() or params.name != params.name.strip():
        raise Refused("Give the list's name.")
    if not params.add and not params.remove:
        raise Refused("Name cells to add or to remove.")
    if len(params.add) + len(params.remove) > MAX_CELLS:
        raise Refused(f"One request changes at most {MAX_CELLS} cells.")
    if was is None and params.remove:
        need(params.name, [s.name for s in cell_sets.sets(ctx)], "saved list of cells")
    if was is not None and params.note:
        raise Refused(f"note is of a new list, and {params.name} is there already.")
    held = was.cells if was else frozenset()
    add, remove = (_keys(ctx, cells) for cells in (params.add, params.remove))
    if both := add.keys() & remove.keys():
        raise Refused(f"{_words(add[min(both)])} is both added and removed.")
    if there := add.keys() & held:
        raise Refused(f"{_words(add[min(there)])} is on {params.name} already.")
    if absent := remove.keys() - held:
        raise Refused(f"{_words(remove[min(absent)])} is not on {params.name}.")
    stale = ctx.state.cell_sets.stale.get(params.name) or {}
    for key, cell in add.items():
        if key[0] in stale:
            raise Refused(f"{key[0]} was segmented again since {params.name} was saved, so its cells there may be other cells now. "
                          "Put these on a new list.")
        rows = get_rows(ctx, cell.well)
        found = None if rows is None else cell_row_mask(rows, cell.fov, key[2], cell.cell)
        if found is None or not found.any():
            raise Refused(f"{_words(cell)} is not in the table.")
    return frozenset(add), frozenset(remove)


def _keys(ctx, cells: list[CellAddress]) -> dict[tuple, CellAddress]:
    out: dict[tuple, CellAddress] = {}
    hours: dict[str, dict] = {}
    for cell in cells:
        need(cell.well, dataset_dims.well_options(ctx), "well")
        times = hours.setdefault(cell.well, hours_of(ctx, [cell.well]))
        token = next((t for t, h in times.items() if tp_close(h, cell.timepoint_h)), None)
        if token is None:
            need(cell.timepoint_h, list(times.values()), "timepoint")
        key = CellKey.from_row({"fov": cell.fov, "timepoint": token, "nucleus_id": cell.cell}, well=cell.well).as_tuple()
        if key in out:
            raise Refused(f"{_words(cell)} is named twice.")
        out[key] = cell
    return out


def _words(cell: CellAddress) -> str:
    return f"Cell {cell.cell} of {cell.well}, field {cell.fov}, {hours_label(cell.timepoint_h)}"


def _undone(ctx, params: SaveCellList, was) -> tuple[frozenset, frozenset]:
    asked = params.restore
    if params.name is not None or params.add or params.remove or params.note:
        raise Refused("restore goes with nothing else.")
    if asked.dataset != str(ctx.state.dataset.data_dir):
        raise Refused(f"This is what {asked.dataset} held, and another dataset is open.")
    back, out = (frozenset(tuple(c) for c in cells) for cells in (asked.put_back, asked.take_out))
    held = was.cells if was else frozenset()
    if len(held) != asked.cells_left or not out <= held or back & held or any(len(c) != 4 for c in back | out):
        raise Refused(f"{asked.name} was changed again since, so the earlier change cannot be undone by itself. Nothing was changed.")
    return back, out


def _listed(cells: frozenset) -> list[list[str]]:
    return [list(c) for c in sorted(cells)]


def _row(ctx, params: SaveCellList, name: str, cells: frozenset, was: dict | None) -> dict:
    """The list's row of the file. A well new to the list gets the mark by which a later segmentation is noticed."""
    if params.restore is not None and params.restore.saved is not None:
        about = dict(params.restore.saved)
    else:
        about = dict(was or {"name": name, "created": datetime.now().isoformat(timespec="seconds"), "source": _SOURCE,
                             "note": params.note})
        old, now = about.get("fingerprints") or {}, well_zip_fingerprints(ctx)
        about["fingerprints"] = {w: old.get(w, now.get(w, "")) for w in sorted({c[0] for c in cells})}
    return {**about, "cells": _listed(cells)}
