"""``agent.nanowell_problems``: what the Nanowells page's *QC* view says needs a look, for an agent.

The states are the view's own (``qc_compute.plate_qc``), and what is wrong and what to do are the sentences of the
*Resolve* walk's card (``resolve_compute.guide_for``), written with no hint: where the run thinks the square is stays out of
an agent's reading until it has made its own choice (``_agent_anchor_view``). The anchors that are set are listed with who
set them, because an agent leaves a person's alone.
"""

from __future__ import annotations

from pathlib import Path

from agent.protocol import NanowellProblems, jsonable, need
from review.data.nanowell_focus_gate import nanowell_dir
from util.nanowell_anchors import MADE_BY_AGENT, anchors_path, wells_with_unused_anchors
from util.timepoint import parse_hours

from . import _agent_data as nd
from . import qc_compute as qc
from . import resolve_compute as rc
from .anchor_queue_compute import QueueItem
from .collect import in_dir_for

#: The most timepoints of one answer. The counts are always the whole plate's.
MAX_ROWS = 50


def plate_records(ctx) -> qc.PlateRecords:
    """The plate's records read now, as the QC view reads them: a run or an anchor since is seen."""
    folder = Path(ctx.state.dataset.data_dir)
    inp = in_dir_for(folder)
    return qc.read_plate(folder, None if inp is None else anchors_path(inp))


def hours_of(records: qc.PlateRecords, timepoint: str) -> float | None:
    """*timepoint* in the hours the other tools take: what its name says, else when it was recorded."""
    named = parse_hours(timepoint)
    return qc.hours_of(records.times_h, timepoint) if named is None else named


def set_by(anchor) -> str | None:
    return None if anchor is None else "agent" if anchor.made_by == MADE_BY_AGENT else "person"


def wells_to_rerun(ctx) -> list[str]:
    """The wells *Re-run anchored wells…* would run (``full_montage_compute.wells_to_rerun``)."""
    inp, out = in_dir_for(Path(ctx.state.dataset.data_dir)), nanowell_dir(ctx.state.dataset.data_dir)
    return [] if inp is None or out is None else wells_with_unused_anchors(inp, Path(out).parent)


def nanowell_problems(ctx, params: NanowellProblems) -> dict:
    """Every timepoint in a class that needs a look, worst class first, or those of *params*' wells and classes."""
    nd.need_nanowell_run(ctx, "qc_triage")
    records = plate_records(ctx)
    matrix = qc.plate_qc(records)
    for well in params.wells:
        need(well, matrix.wells, "well with a grid record")
    of = {state: [cell for well in matrix.wells for tp in matrix.timepoints
                  if (cell := matrix.cells.get((well, tp))) is not None and cell.state == state
                  and (not params.wells or well in params.wells)]
          for state in rc.CLASSES if not params.problems or state in params.problems}
    rows, left = [], {}
    for state, cells in of.items():
        room = max(MAX_ROWS - len(rows), 0)
        rows += [_said(cell, k, len(cells), records) for k, cell in enumerate(cells[:room])]
        if len(cells) > room:
            left[state] = len(cells) - room
    return jsonable({
        "summary": qc.summary(matrix), "counts": {state: matrix.counts.get(state, 0) for state in qc.QC_STATES},
        "problems": rows, "not_listed": left, "sources_disagreed": _disagreed(records, params.wells),
        "anchors": [{"well": a.well, "timepoint": a.timepoint, "x_um": a.x_um, "y_um": a.y_um, "set_by": set_by(a)}
                    for _key, a in sorted(records.anchors.items())],
        "wells_to_run_again": wells_to_rerun(ctx), "notes": qc.notes(matrix, "all", None)})


def _said(cell: qc.QcCell, index: int, total: int, records: qc.PlateRecords) -> dict:
    item = QueueItem(cell.well, cell.timepoint, cell.why, cell.refused, cell.state)
    guide = rc.guide_for(item, rc.Hint(), index=index, total=total, armed=rc.armed_for(item), left_out=cell.left_out)
    return {"well": cell.well, "timepoint": cell.timepoint, "timepoint_h": hours_of(records, cell.timepoint),
            "problem": cell.state, "is": guide.problem, "do_this": guide.action,
            "an_anchor_can_help": rc.armed_for(item)}


def _disagreed(records: qc.PlateRecords, wells) -> dict:
    """The timepoints a run addressed although its own evidence of where the centre is disagreed. The QC view counts such a
    timepoint as good, a wrong square among them: its well's other timepoints may have the same wrong square. One whose
    square was marked by hand is settled."""
    listed = [{"well": well, "timepoint": tp, "timepoint_h": hours_of(records, tp), "reason": block.get("reason")}
              for well, blocks in sorted(records.grids.items()) for tp, block in blocks.items()
              if block.get("status") == "ok" and block.get("origin_agreement") == "conflict"
              and block.get("origin_method") != "manual" and (not wells or well in wells)]
    return {"timepoints": listed[:MAX_ROWS], "not_listed": max(len(listed) - MAX_ROWS, 0),
            "is": "Addressed, and not a problem to the QC view, though what the run went by did not agree. Worth a look: a nanowell "
                  "taken for the square looks like this."}
