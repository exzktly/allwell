"""What the check a person runs on their own files (``agent/check``) asks of the Nanowells page.

* ``agent.nanowell_quality``: how the run found every array, in numbers. The states are the *QC* view's
  (``qc_compute.plate_qc``); how far apart the run's pieces of evidence were is read from the grid records, in nanowells. Where
  a person set an anchor by hand it is the truth, and what the run would have taken without it is measured against it.
* ``agent.nanowell_places``: where those choices lie, for the answers to the pictures.
* ``agent.nanowells_same_as_page``: whether an agent's figure or test of the nanowells is what the page draws or finds, by
  what the page's own drawing was given to draw (:func:`said_by`). The suite does the same on made-up plates
  (``tests/test_agent_is_the_page_app.py``).

None saves anything. The last leaves the page where it opened it.
"""

from __future__ import annotations

import dataclasses
import json
import math
import re
import time
from collections import Counter
from contextlib import contextmanager

import numpy as np
import pandas as pd
from PySide6.QtWidgets import QApplication

from agent.protocol import DrawNanowells, NanowellTest, NanowellView, Refused, jsonable
from review.core.headless_session import settle
from review.core.lazy import lazy
from util.nanowell_anchors import origin_phrase

from . import _agent_data as nd
from . import controller as nwc
from . import controls
from . import qc_compute as qc
from ._agent_anchor_set import origin_at
from ._agent_problems import hours_of, plate_records, set_by
from ._rare_controller import NOT_APPLIED
from .collect import load_nanowell_data

go_to = lazy("review.features.agent._same_as_page", "go_to")
seen_at = lazy("review.features.agent._same_as_page", "seen_at")
#: How long the page may take to read and compute what it shows.
PAGE_LIMIT_S = 600.0
#: Two places closer than this many nanowells are the same nanowell.
SAME = 0.5


# ── how the arrays were found ────────────────────────────────────────────────
def nanowell_quality(ctx, _params=None) -> dict:
    """Every timepoint's state, counted, what the run went by, and each anchor a person set beside the run's own choice."""
    nd.need_nanowell_run(ctx, "qc_triage")
    records = plate_records(ctx)
    cells = qc.plate_qc(records).cells
    every = [evidence(records, key, cell) for key, cell in sorted(cells.items())]
    counts = Counter(cell.state for cell in cells.values())
    scored = [e for e in every if e["square_score"] is not None]
    outlined = [e["square_to_outline"] for e in every if e["square_to_outline"] is not None]
    return jsonable({
        "timepoints": len(cells), "wells": len(records.grids), "anchors_problem": records.anchors_problem,
        "needing_a_look": sum(n for state, n in counts.items() if state in qc.NEEDS_A_LOOK),
        "classes": [{"class": state, "timepoints": counts.get(state, 0), "share": round(counts.get(state, 0) / max(len(cells), 1), 4)}
                    for state in qc.QC_STATES],
        "sources_disagree": [e for e in every if e["class"] == qc.SOURCES_DISAGREE],
        "needs_a_look": [e for e in every if e["class"] in qc.NEEDS_A_LOOK and e["class"] != qc.SOURCES_DISAGREE],
        "good": [{k: e[k] for k in ("well", "timepoint_h", "class", "square_score", "next_best_score")} for e in every
                 if e["class"] not in qc.NEEDS_A_LOOK],
        "addresses_counted_from": _tally(e["from"] for e in every), "evidence": _tally(e["evidence"] for e in every),
        "square_score": _spread(e["square_score"] for e in scored), "next_best_score": _spread(e["next_best_score"] for e in scored),
        "square_to_outline_nanowells": {**_spread(outlined), "on_another_nanowell": sum(d >= SAME for d in outlined)},
        "anchors": _anchors(ctx, records, cells)})


def _tally(names) -> list[dict]:
    return [{"is": name, "timepoints": n} for name, n in Counter(names).most_common()]


def _spread(values) -> dict:
    held = np.asarray(list(values), dtype=float)
    if not held.size:
        return {"n": 0}
    low, first, middle, third, high = np.percentile(held, (0, 25, 50, 75, 100))
    return {"n": held.size, **{k: round(float(v), 3) for k, v in (
        ("min", low), ("q1", first), ("median", middle), ("q3", third), ("max", high))}}


def evidence(records, key: tuple[str, str], cell) -> dict:
    """What the run's record of one timepoint says of where the array's centre is. Distances are in nanowells."""
    well, timepoint = key
    block = records.grids[well][timepoint]
    square = block.get("fiducial") or {}
    apart = _apart(square.get("position_um"), _outline(block), _pitch(block))
    said = str(block.get("origin_agreement") or "not said")
    if said == "conflict":
        # The record keeps which sources disagreed only as where they lie: the square and the outline are there to measure, the
        # place the plate's other wells gave is not. Each source is a nanowell, so the two disagree when that is another one.
        said = ("conflict: the square is not where the array's outline puts the centre" if apart is not None and apart >= SAME
                else "conflict: not between square and outline, so with where the plate's other wells put it")
    return {"well": well, "timepoint_h": hours_of(records, timepoint), "class": cell.state, "status": block.get("status"),
            "from": origin_phrase(block.get("origin_method")) if block.get("origin_method") else "nothing", "evidence": said,
            "square_score": square.get("best"), "next_best_score": square.get("runner_up"), "square_to_outline": apart,
            "nanowells_found": block.get("n_detected"), "why": cell.why}


def _pitch(block: dict) -> float | None:
    return float(block.get("pitch_um") or block.get("pitch_seed_um") or 0) or None


def _outline(block: dict):
    return (block.get("array_boundary") or {}).get("centre_um")


def _apart(a, b, pitch: float | None) -> float | None:
    return round(math.dist(a, b) / pitch, 2) if a and b and pitch else None


def _anchors(ctx, records, cells) -> list[dict]:
    """Each anchor there is, and how far from it the run's own evidence lay."""
    wells = sorted({well for well, _tp in records.anchors} & set(records.grids))
    data = load_nanowell_data(ctx.state.dataset.data_dir, wells=wells) if wells else None
    out = []
    for (well, timepoint), anchor in sorted(records.anchors.items()):
        block = (records.grids.get(well) or {}).get(timepoint)
        if block is None:
            out.append({"well": well, "timepoint_h": hours_of(records, timepoint), "set_by": set_by(anchor),
                        "says": "The run has no record of this timepoint."})
            continue
        at, pitch, square = anchor.position(), _pitch(block), block.get("fiducial") or {}
        cell = cells[well, timepoint]
        out.append({
            "well": well, "timepoint_h": hours_of(records, timepoint), "set_by": set_by(anchor), "class": cell.state,
            "used_by_the_run": block.get("origin_method") == "manual",
            # Kept whether or not an anchor decided, so this is what the run would have taken by itself.
            "runs_square_off_by": _apart(square.get("position_um"), at, pitch), "square_score": square.get("best"),
            "next_best_score": square.get("runner_up"), "outline_centre_off_by": _apart(_outline(block), at, pitch),
            "addresses_counted_from": origin_phrase(block.get("origin_method")) if block.get("origin_method") else "nothing",
            "address_0_0_off_by": _apart(origin_at(data, well, timepoint), at, pitch)})
    return out


def nanowell_places(ctx, asked: list[dict]) -> list[dict]:
    """Of each ``{"well", "timepoint_h"}`` in *asked*, where a hand set the square, where the run found one, and the address 0,0."""
    records = plate_records(ctx)
    named = {(well, hours_of(records, tp)): tp for well, blocks in records.grids.items() for tp in blocks}
    data = load_nanowell_data(ctx.state.dataset.data_dir, wells=sorted({one["well"] for one in asked}))
    out = []
    for one in asked:
        well, timepoint = one["well"], named[one["well"], one["timepoint_h"]]
        anchor = records.anchors.get((well, timepoint))
        out.append({"by_hand": anchor.position() if anchor is not None and set_by(anchor) == "person" else None,
                    "runs_square": (records.grids[well][timepoint].get("fiducial") or {}).get("position_um"),
                    "origin": origin_at(data, well, timepoint)})
    return jsonable(out)


# ── is an agent's answer the page's ──────────────────────────────────────────
def said_by(model) -> object:
    """What *model*, a result the page draws from, holds: every field, table and number in it."""
    if dataclasses.is_dataclass(model) and not isinstance(model, type):
        return {f.name: said_by(getattr(model, f.name)) for f in dataclasses.fields(model)}
    if isinstance(model, pd.DataFrame):
        return {str(c): said_by(model[c].tolist()) for c in model}
    if isinstance(model, np.ndarray):
        return said_by(model.tolist())
    if isinstance(model, dict):
        return {str(k): said_by(v) for k, v in model.items()}
    if isinstance(model, (list, tuple, set, frozenset)):
        return [said_by(v) for v in (sorted(model) if isinstance(model, (set, frozenset)) else model)]
    if isinstance(model, (float, np.floating)):
        return None if np.isnan(model) else float(f"{model:.9g}")
    return model.item() if isinstance(model, np.generic) else model if isinstance(model, (int, str, bool, type(None))) else type(model).__name__


def of_view(got, *_args, layers=None, **_more):
    """What ``controller.draw_view`` drew. Of an array, what it shows and its layers: how much of the plate is in view follows
    the shape of the figure."""
    return said_by(got[1] if layers is None else (got[1].scene, got[1].label, got[1].look_only, layers))


def of_extremes(got, *_args, **_more):
    return said_by(got)


def open_as(ctx, view: str, **settings) -> None:
    """The page as a person has it who chose *view* and gave *settings* there."""
    go_to(ctx, "Nanowells")
    bar = ctx.widgets.get("_nw_view_bar")
    bar.setCurrentIndex([key for key, _label in controls.VIEWS].index(view))
    store = controls.NanowellStore(ctx)
    paths = {s.id: s.bind for s in controls.SPECS}
    until_idle(ctx, True)
    for name, value in settings.items():
        store.write(paths[name], value)
    settle(ctx)
    until_idle(ctx, True)


def until_idle(ctx, drawn) -> None:
    """Until the page has read and computed all it has to, and something is in *drawn*."""
    st, until = ctx.state.feature_slice("nanowell"), time.monotonic() + PAGE_LIMIT_S
    while st.metrics is None or st.computing or st.fetching or not drawn:
        if time.monotonic() > until:
            raise TimeoutError(f"The Nanowells page was not ready after {PAGE_LIMIT_S:g} s: {st.load_error or 'no reason is known'}.")
        QApplication.processEvents()
        time.sleep(0.01)


def apart(a, b, at="") -> str:
    if isinstance(a, dict) and isinstance(b, dict) and a.keys() == b.keys():
        return next((said for k in a if (said := apart(a[k], b[k], f"{at}.{k}"))), "")
    if isinstance(a, list) and isinstance(b, list) and len(a) == len(b):
        return next((said for i, (x, y) in enumerate(zip(a, b)) if (said := apart(x, y, f"{at}[{i}]"))), "")
    return "" if a == b else f"{at}: the agent's {str(a)[:300]}, the page's {str(b)[:300]}"


def without_what_only_one_can_say(model) -> object:
    """*model* less a sentence an answer has and the page keeps for *Details*: that a test does not use a setting."""
    return json.loads(json.dumps(model).replace(f"{NOT_APPLIED} ", ""))


@contextmanager
def with_nanowells(ctx, answer: dict | None):
    """The page with the groups of *answer* shown and no other: an answer leaves out a group of the page's that has no nanowell,
    and says so, and the page gives it an empty panel."""
    selection = ctx.state.selection
    before = selection.selections
    drawn = {g["name"] for g in ((answer or {}).get("drawn") or {}).get("groups") or ()}
    if drawn:
        selection.selections = [{**s, "hidden": bool(s.get("hidden")) or s.get("name") not in drawn} for s in before]
    try:
        yield sorted(s["name"] for s in before if drawn and not s.get("hidden") and s.get("wells") and s["name"] not in drawn)
    finally:
        selection.selections = before


def as_an_answer_says(page) -> object:
    """The page's *page* with the wells it leaves out in the words of an answer, which has no button to bring one back."""
    return json.loads(re.sub(r"Excluded on this page: (.*?) \(restore from Excluded on the band\)\.",
                             r"Excluded, as saved on the Nanowells page: \1.", json.dumps(page)))


def nanowells_same_as_page(ctx, params: dict) -> dict:
    """One comparison, of ``{"view": "distribution" | "array" | "extremes"}`` or ``{"test": key}``: ``same`` and ``says``."""
    nd.need_nanowell_run(ctx, "draw_nanowells")
    view, test = params.get("view"), params.get("test")
    if test:
        service, asked, settings = "agent.test_nanowells", NanowellTest(test=test, compare=None if test == "rare" else "groups"), {
            "stats_test": test, "stats_unit": "wells"}
    elif view == "distribution":
        service, asked, settings = "agent.draw_nanowells", DrawNanowells(), {}
    else:
        service, asked, settings = "agent.nanowell_view", NanowellView(view=view), {}
    name, look = ("compose_extremes", of_extremes) if view == "extremes" else ("draw_view", of_view)
    with seen_at(nwc, name, look) as made:
        answer, refused = None, ""
        try:
            answer = ctx.features.query(service, ctx, asked)
        except Refused as why:
            refused = str(why)
        agents = without_what_only_one_can_say(made[-1]) if made else None
        with with_nanowells(ctx, answer if view == "distribution" else None) as left_out:
            open_as(ctx, view or "statistics", **settings)
            made.clear()
            nwc._redraw(ctx)
            until_idle(ctx, made)
            pages = as_an_answer_says(made[-1])
    undefined = pages.get("undefined") if isinstance(pages, dict) else None
    if refused:
        if undefined and undefined in refused:
            return {"same": None, "says": f"Neither the page nor the agent can do it: {refused}"}
        return {"same": None, "says": f"The agent did not do it, so there is nothing to hold against the page: {refused}"}
    said = ""
    if left_out:
        # The answer's notes count the wells it then leaves out, and the page with its other groups alone does not.
        agents, pages = ({k: v for k, v in made_of.items() if k != "alerts"} for made_of in (agents, pages))
        said = f" Without {len(left_out)} group(s) that have no nanowell to show, and without the notes above the figure."
    off = apart(agents, pages)
    return {"same": not off, "says": (off or "The same values, words and marks.") + said}
