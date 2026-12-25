"""``agent.save_triage``: the decisions of Home's *QC Triage* page for an agent: accept a finding, leave out a field, reopen.

The rows, what each allows and what a decision does to the state are the page's (``collect``, ``controller``). The page skips
a row a button does not apply to; here such a row refuses the request, since nobody is looking at the table. Both blocks are
sections of ``persistence.json`` and are written in one replacement, only while the file still holds what was read. ``before``
passed back as ``restore`` puts both back exactly.
"""

from __future__ import annotations

import copy

from agent import open_windows
from agent.protocol import Refused, SavedTriage, SaveTriage, jsonable
from review.persistence import _doc, field_exclusions, triage_decisions
from review.persistence.checked_update import ABSENT, ChangedUnderneath, replace_blocks

from . import collect as tc
from . import controller as tcc

_SECTIONS = {"field_exclusions": "excluded_fields", "triage_decisions": "accepted"}


def save_triage(ctx, params: SaveTriage) -> dict:
    """Record what *params* asks for, all of it or none, and answer with ``before`` and what each finding is now."""
    ds = ctx.state.dataset
    before = _saved(ctx)
    held = copy.deepcopy(ds.field_exclusions), copy.deepcopy(ds.triage_decisions)
    try:
        if params.restore is not None:
            decided, after = [], _restored(before, params)
        else:
            decided = _decide(ctx, params)
            after = _of_the_state(ctx, before, held)
        open_windows.refuse_if_open(ds.data_dir)
        _write(ctx, before, after)
    except Refused:
        ds.field_exclusions, ds.triage_decisions = held
        raise
    ds.persistence_doc = None
    field_exclusions.load_from_data_dir(ctx)
    triage_decisions.load_from_data_dir(ctx)
    if ds.field_exclusions != held[0]:
        ctx.features.call("qc.recompute_all", ctx)
    rows = tc.triage_rows(ctx)
    now = {row.key: tc.decision_text(ctx, row) for row in rows}
    return jsonable({
        "saved_to": str(_doc.path_for(ctx.state)), "before": before, "after": after,
        "decided": [{"finding": key, "well": row.well or None, "field": row.fov or None, "timepoint": row.timepoint or None,
                     "decision": now.get(key, "no longer listed: only its exclusion kept it in the table")}
                    for key, row in decided],
        "fields_left_out": [{"well": w, "field": f, "timepoint": t, "reason": meta.get("reason") or ""}
                            for (w, f, t), meta in sorted(ds.field_exclusions.items())],
        "summary": tc.summary(ctx, rows), "note": open_windows.SAVED})


def _decide(ctx, params: SaveTriage) -> list[tuple[str, tc.TriageRow]]:
    asked = [*params.accept, *params.leave_out, *params.reopen]
    if not asked:
        raise Refused("Give the findings to accept, leave_out or reopen, by \"finding\" of qc_triage's rows.")
    twice = sorted({key for key in asked if asked.count(key) > 1})
    if twice:
        raise Refused(f"One decision for each finding. Named more than once: {', '.join(twice)}.", twice)
    if params.leave_out and not params.reason.strip():
        raise Refused("Say in reason why the fields are left out, in the person's words: it is kept with them and shown on the page.")
    rows = {row.key: row for row in tc.triage_rows(ctx)}
    unknown = [key for key in asked if key not in rows]
    if unknown:
        raise Refused(f"qc_triage lists no such finding: {', '.join(unknown)}. Give \"finding\" as its rows have it.", unknown)
    for keys, why_not in ((params.leave_out, _not_left_out), (params.accept, _not_accepted), (params.reopen, _not_reopened)):
        said = [f"{key}: {why}" for key in keys if (why := why_not(ctx, rows[key]))]
        if said:
            raise Refused("Nothing was saved. " + " ".join(said))
    tcc.take_accepted(ctx, [rows[k] for k in params.reopen])
    tcc.take_exclusions(ctx, [rows[k] for k in params.reopen])
    tcc.put_accepted(ctx, [rows[k] for k in params.accept], params.reason)
    tcc.put_exclusions(ctx, [rows[k] for k in params.leave_out], params.reason)
    return [(key, rows[key]) for key in asked]


def _not_left_out(ctx, row: tc.TriageRow) -> str:
    if row.exclude_refusal:
        return row.exclude_refusal
    if not row.can_exclude:
        return "Only a field whose picture the run flagged can be left out, as on the page; this is another kind of problem."
    return "This field is already left out." if tc.row_state(ctx, row) == tc.STATE_EXCLUDED else ""


def _not_accepted(ctx, row: tc.TriageRow) -> str:
    return "" if tc.row_state(ctx, row) == tc.STATE_OPEN else f"It is decided already ({tc.decision_text(ctx, row)}); reopen it first."


def _not_reopened(ctx, row: tc.TriageRow) -> str:
    return "It is open already." if tc.row_state(ctx, row) == tc.STATE_OPEN else ""


# ── the file ──

def _saved(ctx) -> SavedTriage:
    doc = _doc.read(ctx.state)
    return copy.deepcopy(SavedTriage(str(ctx.state.dataset.data_dir), *(doc.get(section) for section in _SECTIONS)))


def _of_the_state(ctx, before: SavedTriage, held: tuple[dict, dict]) -> SavedTriage:
    """What the app would write; a section whose decisions did not change stays as the file has it."""
    ds = ctx.state.dataset
    return SavedTriage(
        before.dataset,
        before.excluded_fields if ds.field_exclusions == held[0] else field_exclusions.to_records(ds.field_exclusions) or None,
        before.accepted if ds.triage_decisions == held[1] else dict(sorted(ds.triage_decisions.items())) or None)


def _restored(before: SavedTriage, params: SaveTriage) -> SavedTriage:
    if params != SaveTriage(restore=params.restore):
        raise Refused("restore puts back every decision as it was, so it cannot be combined with another change.")
    if params.restore.dataset != before.dataset:
        raise Refused(f"restore holds the decisions of {params.restore.dataset}, and the dataset that is open is {before.dataset}.")
    return copy.deepcopy(params.restore)


def _write(ctx, before: SavedTriage, after: SavedTriage) -> None:
    was, now = ({s: ABSENT if (v := getattr(saved, name)) is None else v for s, name in _SECTIONS.items()} for saved in (before, after))
    if was == now:
        return
    try:
        replace_blocks(ctx, _doc.path_for(ctx.state), now, was, create_missing=True)
    except ChangedUnderneath as exc:
        raise Refused("The dataset's QC Triage decisions were changed by another program since it was opened here, so nothing was "
                      "saved. Open the dataset again and look at them first.") from exc
    except OSError as exc:
        raise Refused(f"The decisions could not be saved, and nothing was changed: {exc}") from exc
