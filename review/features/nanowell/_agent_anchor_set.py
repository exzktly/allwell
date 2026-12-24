"""``agent.set_nanowell_anchor``: say where a well's central square is at one timepoint, or take that back.

What a click on the Array view does, by the function a click calls (``controller.set_anchor_at``) under the rule that greys
*Set anchor* (``controller.anchor_unavailable_reason``), into the same file, ``in/nanowell_anchors.json``. It is All-Well's
own record beside the images, and no image is opened for writing. The anchor is marked as an agent's (``Anchor.made_by``).
One a person set has no such mark and stays unless the request says that the person wants it replaced.

Only now is the choice set beside what the run took for the square (ruling R27), and beside the well's other timepoints. Where
they disagree the answer says so and keeps the choice: the run's own pick may be what is wrong.
"""

from __future__ import annotations

import math

from agent import open_windows
from agent.protocol import Refused, SavedAnchor, SetNanowellAnchor, jsonable, need
from pipeline.nanowell_lattice import MANUAL_REACH_PITCHES
from util.nanowell_anchors import MADE_BY_AGENT, AnchorsFileError, origin_phrase, read_anchors

from . import _agent_data as nd
from . import _agent_page as ap
from . import _agent_problems as problems
from . import controller as nwc
from . import full_montage_compute as fmc
from . import qc_compute as qc
from ._agent_anchor_view import Shown
from .state import ArrayLayers

#: A choice this many nanowells from the middle of the stitched image is said to be unusual: the square is near it (R27).
UNUSUALLY_FAR = 3.0
#: The origins that are a central square somebody or something saw, not one inferred from the array or the plate.
SEEN = ("fiducial", "manual")


def set_nanowell_anchor(ctx, params: SetNanowellAnchor) -> dict:
    """Make the change *params* asks for and answer with ``before``, ``after`` and what the choice agrees with."""
    want, shown = _asked(ctx, params)
    page = _page(shown)
    if (why := nwc.anchor_unavailable_reason(page)) is not None and want is not None:
        raise Refused(why)
    path = fmc.anchors_file(shown.data)
    if path is None:
        raise Refused("This dataset has no in/ folder to save an anchor beside.")
    before = _held(shown, path)
    if want is None and before.set_by is None and params.restore is None:
        raise Refused(f"No anchor is set for {shown.well} at that timepoint, so there is none to clear.")
    if before.set_by == "person" and not params.replace_the_persons:
        raise Refused(f"A person set the anchor of {shown.well} at {nd.said_of(shown.data, shown.timepoint)}, and it stays theirs. "
                      "Tell them what you see in the picture. Only if they then ask you to replace or clear it, call this "
                      "again with replace_the_persons.")
    open_windows.refuse_if_open(ctx.state.dataset.data_dir)
    if want is None:
        if before.set_by is not None:
            nwc.clear_anchor(page)
    else:
        nwc.set_anchor_at(page, *want, made_by=None if params.restore and params.restore.set_by == "person" else MADE_BY_AGENT)
    if page.st.array_message:                        # what the page writes when the file could not be used or saved
        raise Refused(f"{page.st.array_message} Nothing was changed.")
    return jsonable({"saved_to": str(path), "before": before, "after": _held(shown, path),
                     "wells_to_run_again": problems.wells_to_rerun(ctx),
                     "choice": None if want is None or params.restore else _compared(ctx, shown, want),
                     "note": open_windows.SAVED})


def _asked(ctx, params: SetNanowellAnchor) -> tuple[tuple[float, float] | None, Shown]:
    """Where the anchor is to be, or ``None`` for nowhere, and the well and timepoint it is of."""
    if (back := params.restore) is not None:
        if params != SetNanowellAnchor(restore=back):
            raise Refused("restore puts one anchor back as it was, so it goes with nothing else.")
        folder = str(ctx.state.dataset.data_dir)
        if back.dataset != folder:
            raise Refused(f"restore holds an anchor of {back.dataset}, and the dataset that is open is {folder}.")
        if (back.x_um is None) != (back.y_um is None) or (back.x_um is None) != (back.set_by is None):
            raise Refused('restore is not the "before" of an earlier answer.')
        shown = Shown(ctx, back.well, None, back.timepoint)
        return None if back.x_um is None else _point(back.x_um, back.y_um), shown
    if params.well is None or params.timepoint_h is None:
        raise Refused("Give the well and timepoint_h the anchor is for.")
    ways = [params.name is not None, params.x_um is not None or params.y_um is not None, params.clear]
    if sum(ways) != 1:
        raise Refused("Give one of: name, from a picture with names; x_um and y_um; or clear.")
    shown = Shown(ctx, params.well, params.timepoint_h)
    if params.clear:
        return None, shown
    if params.name is not None:
        if not shown.places:
            raise Refused("The run found no lattice of nanowells at this timepoint, so no name means anything there.")
        return shown.places[need(params.name, list(shown.places), "name in the picture of this well and timepoint")], shown
    if params.x_um is None or params.y_um is None:
        raise Refused("Give both x_um and y_um.")
    return _point(params.x_um, params.y_um), shown


def _point(x, y) -> tuple[float, float]:
    if not (math.isfinite(x) and math.isfinite(y)):
        raise Refused("x_um and y_um must be numbers.")
    return float(x), float(y)


def _page(shown: Shown) -> ap.AskedPage:
    """The Nanowells page on the Array view of the well and timepoint, as *Set anchor* needs it."""
    page = ap.AskedPage(shown.ctx, ap.saved_state(shown.ctx, shown.data, {shown.well: [shown.well]}, "array"), "array")
    page.st.well, page.st.timepoint, page.st.overlays_hidden, page.st.array_message = shown.well, shown.timepoint, False, ""
    page.st.excluded_wells = []                      # a well left out of the page's figures still has its anchor
    page.st.layers = ArrayLayers(image="off", positions="measured", anchor=True)
    return page


def _held(shown: Shown, path) -> SavedAnchor:
    try:
        anchor = read_anchors(path).get((shown.well, shown.timepoint))
    except AnchorsFileError as exc:
        raise Refused(f"The dataset's anchors cannot be read, so nothing was changed: {exc}") from exc
    return SavedAnchor(str(shown.ctx.state.dataset.data_dir), shown.well, shown.timepoint, None if anchor is None else anchor.x_um,
                       None if anchor is None else anchor.y_um, problems.set_by(anchor))


# ── what the choice agrees with ─────────────────────────────────────────────
def _compared(ctx, shown: Shown, at: tuple[float, float]) -> dict:
    pitch = shown.pitch
    points = shown.rows[["well_x_um", "well_y_um"]].to_numpy(dtype=float)
    detected = min((math.dist(p, at) for p in points), default=None)
    name, off = shown.nearest(at)
    left, right, bottom, top = _extent(shown)
    middle = math.dist(at, ((left + right) / 2, (top + bottom) / 2))
    notes = []
    if middle > UNUSUALLY_FAR * pitch:
        notes.append(f"This is {middle / pitch:.1f} nanowells from the middle of the stitched image, which is unusual: the "
                     "square is expected near the middle. Look again before running anything.")
    if off is None or off > pitch / 4:
        notes.append("This is not on a place of the lattice the run found. A run uses an anchor only within a quarter of the "
                     "distance between nanowells from one, and otherwise leaves the timepoint without addresses.")
    elif detected is not None and detected > pitch / 4:
        notes.append("The run detected no nanowell at this place. That is no obstacle: it can miss the square itself, and takes "
                     f"an anchor on any place of the lattice within {MANUAL_REACH_PITCHES:g} nanowells of a detected one.")
    return {"nearest_place": name, "off_that_place_um": None if off is None else round(off, 1),
            "the_run_detected_a_nanowell_there": detected is not None and detected <= pitch / 4,
            "from_the_middle_nanowells": round(middle / pitch, 1), "the_run_took": _the_runs(shown, at),
            "other_timepoints": _others(ctx, shown, at), "notes": notes}


def _extent(shown: Shown) -> tuple[float, float, float, float]:
    from .image_compute import read_montage

    montage, why = read_montage(shown.data, shown.well, shown.timepoint)
    if montage is None:
        raise Refused(f"There is no stitched image of this timepoint, so no square can have been seen. {why}")
    return montage.extent()


def _apart(a, b, pitch: float) -> dict:
    d = math.dist(a, b)
    return {"nanowells_apart": round(d / pitch, 1), "same_nanowell": d < pitch / 2}


def origin_at(data, well: str, timepoint: str) -> tuple[float, float] | None:
    """Where the run put the origin of *well*'s addresses at *timepoint*, well frame: its nanowell 0,0."""
    rows = data.sites
    rows = rows[(rows["well"] == well) & (rows["timepoint"] == timepoint) & (rows["nw_q"] == 0) & (rows["nw_r"] == 0)
                & rows["well_x_um"].notna()]
    return None if not len(rows) else (float(rows["well_x_um"].iloc[0]), float(rows["well_y_um"].iloc[0]))


def _the_runs(shown: Shown, at) -> dict | None:
    """What the run took for the square there, or its best guess where it took nothing."""
    origin = origin_at(shown.data, shown.well, shown.timepoint)
    if origin is not None:
        return {"used": True, "from": origin_phrase(shown.block.get("origin_method")), **_apart(origin, at, shown.pitch)}
    guess = (shown.block.get("fiducial") or {}).get("position_um")
    if not guess:
        return None
    return {"used": False, "from": "its best guess, which it did not trust", **_apart(guess, at, shown.pitch)}


def _others(ctx, shown: Shown, at) -> dict:
    """The well's other timepoints whose square was seen and whose addresses the identity check does not contradict."""
    records = problems.plate_records(ctx)
    cells = qc.plate_qc(records).cells
    rows = []
    for tp, block in (shown.data.grids.get(shown.well) or {}).items():
        origin = origin_at(shown.data, shown.well, tp)
        cell = cells.get((shown.well, tp))
        if tp == shown.timepoint or origin is None or block.get("origin_method") not in SEEN or (
                cell is not None and cell.state == qc.CONTRADICTED):
            continue
        here, there = shown.block.get("stage_offset_um"), block.get("stage_offset_um")
        moved = (there[0] - here[0], there[1] - here[1]) if here and there else (0.0, 0.0)
        rows.append({"timepoint_h": nd.hours_of(shown.data, tp), "timepoint": tp, "from": origin_phrase(block["origin_method"]),
                     **_apart((origin[0] + moved[0], origin[1] + moved[1]), at, shown.pitch)})
    if not rows:
        return {"compared": [], "is": "No other timepoint of this well has a square that was found and is not contradicted."}
    return {"compared": rows, "agree": all(row["same_nanowell"] for row in rows),
            "is": "Where the square was at the other timepoints, by the microscope's stage. A plate taken out and put back can "
                  "lie elsewhere, so a disagreement calls for another look at both pictures, not for giving up the choice."}
