"""``agent.nanowell_fiducials``: where the run found each array's central square, and what it counted addresses from.

It gives the run's own choice away, which ``nanowell_problems`` and ``nanowell_anchor_view`` keep back so that an agent looks
for the square with its own eyes. So it is a tool of its own, for a question about the run.
"""

from __future__ import annotations

from agent.protocol import NanowellFiducials, jsonable, need

from . import _agent_data as nd
from . import qc_compute as qc
from ._agent_check import evidence
from ._agent_problems import plate_records, set_by

#: The most timepoints of one answer; the rest are named by well.
MAX_ROWS = 120


def nanowell_fiducials(ctx, params: NanowellFiducials) -> dict:
    nd.need_nanowell_run(ctx, "run_record")
    records = plate_records(ctx)
    matrix = qc.plate_qc(records)
    for well in params.wells:
        need(well, matrix.wells, "well with a grid record")
    keys = [(well, tp) for well in matrix.wells for tp in matrix.timepoints
            if (well, tp) in matrix.cells and tp in (records.grids.get(well) or {}) and (not params.wells or well in params.wells)]
    left: dict[str, int] = {}
    for well, _tp in keys[MAX_ROWS:]:
        left[well] = left.get(well, 0) + 1
    return jsonable({"timepoints": [_said(records, key, matrix.cells[key]) for key in keys[:MAX_ROWS]], "not_listed": left})


def _said(records, key: tuple[str, str], cell) -> dict:
    block, anchor = records.grids[key[0]][key[1]], records.anchors.get(key)
    square = (block.get("fiducial") or {}).get("position_um")
    return {**evidence(records, key, cell), "timepoint": key[1],
            "square_x_um": square[0] if square else None, "square_y_um": square[1] if square else None,
            "pitch_um": block.get("pitch_um"),
            "anchor": None if anchor is None else {"x_um": anchor.x_um, "y_um": anchor.y_um, "set_by": set_by(anchor),
                                                   "used_by_the_run": block.get("origin_method") == "manual"}}
