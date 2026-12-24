"""``agent.qc_triage``: Home's *QC Triage* table, row for row, with the page's own words. Nothing is recorded: accepting a
finding and excluding a field are the person's decisions, made on the page."""

from __future__ import annotations

from agent.protocol import QcTriage, jsonable, need

from . import collect as tc

#: The most rows of one answer. A plate whose every field failed has thousands; the rest are counted by well.
MAX_ROWS = 150


def qc_triage(ctx, params: QcTriage) -> dict:
    """The rows of *params*' wells, or every row, worst counted first by the page's own summary line."""
    rows = tc.triage_rows(ctx)
    asked = set(params.wells)
    for well in params.wells:
        need(well, sorted(ctx.state.dataset.well_paths), "well")
    shown = [row for row in rows if not asked or row.well in asked]
    left: dict[str, int] = {}
    for row in shown[MAX_ROWS:]:
        left[row.well or "the whole plate"] = left.get(row.well or "the whole plate", 0) + 1
    return jsonable({"summary": tc.summary(ctx, rows), "rows": [_said(ctx, row) for row in shown[:MAX_ROWS]],
                     "not_listed": left,
                     "of_the_whole_plate_not_shown": sum(not row.well for row in rows) if asked else 0})


def _said(ctx, row: tc.TriageRow) -> dict:
    offers = {"rerun": row.can_rerun, "exclude_field": row.can_exclude, "set_anchor": row.can_anchor}
    return {"stage": row.stage, "well": row.well or None, "field": row.fov or None, "timepoint": row.timepoint or None,
            "problem": row.detail, "severity": row.severity, "decision": tc.decision_text(ctx, row),
            "the_page_offers": [name for name, on in offers.items() if on]}
