"""What a plate map file says, and how it fits the open dataset (the ``agent.read_plate_map`` service).

The reading is ``review/domain/plate_map.py``'s; this puts it in the answer's words and sets it beside the wells of the
dataset that is open. ``proposal`` is an ``agent.protocol.PlateMapProposal``: the variables and groups the map would make,
in the form a request to save them takes, so nothing has to be written out again in between. Nothing is saved here.

``ctx`` is ``None`` when no dataset is open, since a person hands the map over at the start. ``dataset`` is then ``null``
with a sentence, because "no well is missing" and "nothing was compared" are different answers.

Qt-free.
"""

from __future__ import annotations

from pathlib import Path

from agent.protocol import Group, PlateMapProposal, PlateMapValue, PlateMapVariable, Refused
from review.data.plate_map_file import read_file
from review.domain.dataset_name import dataset_display_name, dataset_folder
from review.domain.plate_map import PlateMap, PlateMapError, understand
from review.domain.sample_variables import wells_with_value

NOT_COMPARED = "No dataset is open, so the map's wells were not compared with a dataset's."


def read_plate_map(ctx, params) -> dict:
    """``params.path`` as an ``agent.protocol.ReadPlateMap`` asks for it."""
    path = Path(params.path).expanduser()
    try:
        file = read_file(path, params.sheet)
        got = understand(file.sheets, leave_out=params.leave_out, decimal_mark=params.decimal_mark,
                         rename=[(r.name, r.new_name) for r in params.rename], blanks_in_groups=params.blanks_in_groups)
    except PlateMapError as exc:
        raise Refused(str(exc), exc.available) from exc
    in_dataset = None if ctx is None else set(ctx.state.dataset.well_paths)
    return {
        "path": str(path),
        "file": file.kind,
        "layout": got.layout,
        "read_from": [{"variable": s.variable, "cells": s.where, "named_by": s.named_by} for s in got.sources],
        "proposal": _proposal(got),
        "group_sizes": [{"name": g.name, "wells": len(g.wells),
                         "wells_in_dataset": None if in_dataset is None else len(in_dataset & set(g.wells)),
                         "not_stated": g.not_stated} for g in got.groups],
        "wells": {w: {v.name: v.display_label(got.variables.value_id_for(v.id, w) or "") or None
                      for v in got.variables.variables} for w in got.wells},
        "wells_left_out_of_groups": got.unreadable,
        "likely_controls": [{"group": name, "because": why} for name, why in got.likely_controls],
        "likely_blanks": [{"wells": list(wells), "because": why} for wells, why in got.likely_blanks],
        "about_the_blanks": _about(got, params.blanks_in_groups),
        "not_used": [{"where": u.where, "text": u.text, "reason": u.reason} for u in got.not_used],
        "notes": got.notes,
        "dataset": None if ctx is None else _against(ctx.state.dataset, got),
        "dataset_note": NOT_COMPARED if ctx is None else "",
        "saved": False,
    }


def _about(got: PlateMap, in_groups: bool) -> str:
    """What to ask about the wells that seem to hold no cells, and where the answer goes. Empty when there are none."""
    if not got.likely_blanks:
        return ""
    wells = ", ".join(w for held, _why in got.likely_blanks for w in held)
    return (f"{wells} seem to hold no cells"
            + (". " if in_groups else ", so they are in none of the groups; blanks_in_groups puts them there. ")
            + "Ask the person whether these wells really have no cells, and whether they were imaged like the others: a well with cells "
              "taken for a blank takes real signal away without an error. If so, name them in blank_wells of plan_run's settings: "
              "a nanowell run reads confluence against one of them, and an ordinary run subtracts their background.")


def _proposal(got: PlateMap) -> PlateMapProposal:
    vset = got.variables
    return PlateMapProposal(
        variables=[PlateMapVariable(v.name, v.kind, v.unit,
                                    [PlateMapValue(x.label, x.number, wells_with_value(vset, v.id, x.id, got.wells))
                                     for x in v.values]) for v in vset.variables],
        groups=[Group(g.name, list(g.wells)) for g in got.groups])


def _against(dataset, got: PlateMap) -> dict:
    loaded = set(dataset.well_paths)
    return {"path": str(dataset_folder(dataset.data_dir)), "name": dataset_display_name(dataset.data_dir),
            "wells_only_in_map": sorted(set(got.wells) - loaded),
            "wells_only_in_dataset": sorted(loaded - set(got.wells))}
