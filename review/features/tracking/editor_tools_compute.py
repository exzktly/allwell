"""What the editor's tools decide, worked out with no widget: coordinates, the polygon being drawn, the operations, the words.

The editor (:mod:`.editor_tools_view`) turns a mouse or a key into one of these calls. Nothing here reads a file or builds a
Qt object, so each rule is tested on its own and the widget test only has to show that the real events reach it.

**The coordinate mapping.** The editor's scene is the label image at one scene unit per pixel with its origin at the
image's top-left corner, and the mask-edit file's polygon vertices are ``[x, y]`` in pixel-*edge* coordinates
(``review.domain.mask_edits``: pixel ``(row r, column c)`` covers ``[c, c + 1) x [r, r + 1)``, ``x`` along columns, ``y``
along rows). So the scene point under the pointer *is* a vertex in the file's own units, and :func:`snap_vertex` rounds
it to the nearest pixel corner: ``(30.4, 30.7)`` becomes ``[30, 31]``. A vertex sits on a pixel corner, never inside a
pixel, so the polygon drawn is exactly the polygon the rasteriser fills and the preview is not an approximation of it.
A point outside the picture (more than half a pixel beyond its edge) is no vertex.

**The tools.** :data:`TOOLS` names them, in the order of the toolbar; :data:`MASK_TOOLS` need the raw images (decision
D11) and the others do not.
"""

from __future__ import annotations

import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field

import numpy as np

from review.domain.mask_edits import rasterise_polygon

# ── the tools ───────────────────────────────────────────────────────────────────────────────────────────────

DRAW = "Draw"
REDRAW = "Redraw"
ERASE = "Erase cell"
MERGE = "Merge"
LINK = "Link"
CUT = "Cut"
REMOVE = "Remove from tracks"

TOOLS = (DRAW, REDRAW, ERASE, MERGE, LINK, CUT, REMOVE)
MASK_TOOLS = (DRAW, REDRAW, ERASE, MERGE)

#: The key that arms each tool, shown in the toolbar beside its name.
SHORTCUTS = {DRAW: "D", REDRAW: "R", ERASE: "E", MERGE: "M", LINK: "L", CUT: "C", REMOVE: "X"}

#: What each tool does, as its tooltip says it.
HINTS = {
    DRAW: "Click around the edge of a new cell. Enter, a double-click or a click on the first point closes it; Backspace "
          "removes the last point; Esc cancels.",
    REDRAW: "Click a cell, then click around its new edge. The cell keeps its label and its links.",
    ERASE: "Click a cell to erase its pixels from the label image. The raw image is untouched.",
    MERGE: "Click two or more cells, then confirm. The first one clicked keeps its label and its links.",
    LINK: "Click a cell, step to an earlier frame, then click its parent.",
    CUT: "Click a cell to cut its link to its parent.",
    REMOVE: "Click a cell to take it out of the tracks. Its pixels stay and its daughters start tracks of their own.",
}


def tool_text(tool: str) -> str:
    """The toolbar button's label: the name and its key."""
    return f"{tool} ({SHORTCUTS[tool]})"


def mask_tools_reason(refusal: str) -> str | None:
    """The sentence the mask tools are disabled with (decision D11), or ``None`` when they may be used.

    *refusal* is what the re-measurer says about the well (``_remeasure_reads.refusal_for``: ``""`` when its settings are
    recoverable and its raw archive is on this machine). The editor asks the re-measurer rather than checking for a file of
    its own, so that the tools are enabled exactly when a saved edit can be measured: a different rule here would leave the
    tools on for an edit whose cells all become NaN, or off for a well the re-measurer can read.
    """
    return f"Drawing and erasing cells is not possible: {refusal}." if refusal else None


# ── coordinates ─────────────────────────────────────────────────────────────────────────────────────────────


def snap_vertex(x: float, y: float, rows: int, cols: int) -> list[int] | None:
    """The polygon vertex ``[x, y]`` nearest the scene point ``(x, y)``, or ``None`` outside a ``rows`` x ``cols`` frame.

    Both coordinates are in pixel-edge units (see the module docstring). A point within half a pixel of the picture's
    edge snaps onto it; anything farther out is not on the picture.
    """
    half = 0.5
    if not (-half <= x < cols + half and -half <= y < rows + half):
        return None
    return [min(max(int(np.floor(x + half)), 0), cols), min(max(int(np.floor(y + half)), 0), rows)]


def cell_at(mask: np.ndarray, x: float, y: float) -> int:
    """The label of the cell whose pixel contains the scene point ``(x, y)`` (``0``: background or off the picture)."""
    col, row = int(np.floor(x)), int(np.floor(y))
    if not (0 <= row < mask.shape[0] and 0 <= col < mask.shape[1]):
        return 0
    return int(mask[row, col])


# ── the polygon being drawn ─────────────────────────────────────────────────────────────────────────────────

MIN_VERTICES = 3


@dataclass
class Sketch:
    """The vertices placed so far, in order."""

    vertices: list[list[int]] = field(default_factory=list)

    def add(self, vertex: Sequence[int]) -> bool:
        """Place a vertex. A vertex on the one just placed is not a second point, so it is refused (``False``)."""
        vertex = [int(vertex[0]), int(vertex[1])]
        if self.vertices and self.vertices[-1] == vertex:
            return False
        self.vertices.append(vertex)
        return True

    def backspace(self) -> bool:
        if not self.vertices:
            return False
        self.vertices.pop()
        return True

    def closable(self) -> bool:
        return len(self.vertices) >= MIN_VERTICES

    def clear(self) -> None:
        self.vertices.clear()


def pixels_taken(mask: np.ndarray, polygon: Sequence[Sequence[float]], own: int = 0) -> tuple[np.ndarray, dict[int, int], list[int]]:
    """What the polygon would cover of *mask*, before anything is saved (decision D2).

    Returns ``(covered, taken, emptied)``: the boolean image of the polygon's pixels; ``{label: pixels}`` of every cell
    but *own* (the cell being redrawn) the polygon would take pixels from; and the labels among them it would take
    every pixel of, which the operation would remove and report.
    """
    covered = rasterise_polygon(polygon, mask.shape)
    labels, counts = np.unique(mask[covered], return_counts=True)
    taken = {int(l): int(n) for l, n in zip(labels, counts) if l and int(l) != own}
    emptied = [label for label, n in taken.items() if n == int((mask == label).sum())]
    return covered, taken, sorted(emptied)


def take_words(covered_count: int, taken: Mapping[int, int], emptied: Sequence[int]) -> str:
    """The preview of a polygon in words: how many pixels it covers, whose it takes and which cells it would remove."""
    if not covered_count:
        return "This shape covers no pixel yet."
    text = f"This covers {covered_count} pixel{'s' if covered_count != 1 else ''}"
    if taken:
        parts = ", ".join(f"{n} of cell {label}" for label, n in sorted(taken.items()))
        text += f", taking {parts}"
    text += "."
    if emptied:
        names = ", ".join(str(label) for label in emptied)
        text += f" Cell{'s' if len(emptied) != 1 else ''} {names} would be left with no pixels and removed."
    return text


# ── operations ──────────────────────────────────────────────────────────────────────────────────────────────

SOURCE = "all-well"


def new_id() -> str:
    """An operation id: 32 lower-case hex digits, which is what both files accept."""
    return uuid.uuid4().hex


def mask_op(kind: str, fov: str, timepoint: str, frames: Mapping[str, str], batch: str, **keys: object) -> dict:
    """One mask operation of one field-frame, carrying its own id (so undo can name it)."""
    return {"id": new_id(), "op": kind, "fov": fov, "timepoint": timepoint, "frames": dict(frames), "source": SOURCE,
            "batch": batch, **keys}


def track_op(kind: str, frames: Mapping[str, str], batch: str, **cells: object) -> dict:
    """One track operation (``cut``, ``link`` or ``delete``); *cells* are ``cell`` or ``parent`` and ``child``, each
    ``[fov, timepoint, label]``."""
    return {"id": new_id(), "op": kind, "frames": dict(frames), "source": SOURCE, "batch": batch, **cells}


# ── the words ───────────────────────────────────────────────────────────────────────────────────────────────

STALE_REASON = "the frame has changed since it was drawn on"


def refusals(report: object) -> list[tuple[str, str]]:
    """``[(operation id, reason)]`` for every operation a mask or track report did not apply, in the report's order:
    what was declined, what is stale and what this version does not know."""
    out = [(str(i), str(why)) for i, why in getattr(report, "not_applicable", ())]
    out += [(str(i), STALE_REASON) for i in getattr(report, "stale", ())]
    out += [(str(i), "this version does not know the operation") for i in getattr(report, "unknown", ())]
    problem = getattr(report, "problem", None)
    if problem:
        out.append(("", str(problem)))
    return out


def refusal_text(report: object, wanted: Sequence[str]) -> str | None:
    """The sentence for a preview that did not apply every id in *wanted*, or ``None`` when it did. Says that nothing was
    saved, and why."""
    applied = set(getattr(report, "applied", ()))
    if all(op_id in applied for op_id in wanted):
        return None
    reasons = list(dict.fromkeys(why for _i, why in refusals(report)))
    why = "; ".join(reasons) if reasons else "it could not be applied"
    return f"Not saved: {why[:1].upper()}{why[1:]}."


def removed_words(report: object) -> str:
    """What a mask report removed, in words: ``" Cell 4 was removed."`` or ``""``. Never silent (decision D2)."""
    removed = sorted(getattr(report, "removed", ()))
    if not removed:
        return ""
    names = ", ".join(str(v) for v in removed)
    return f" Cell{'s' if len(removed) != 1 else ''} {names} {'were' if len(removed) != 1 else 'was'} removed."


# ── undo and redo ───────────────────────────────────────────────────────────────────────────────────────────

MASK = "mask"
TRACK = "track"


@dataclass(frozen=True)
class Entry:
    """One saved edit: which file's operations it wrote and the operations themselves (their ids are what undo names)."""

    kind: str
    ops: tuple[dict, ...]
    words: str

    @property
    def ids(self) -> list[str]:
        return [op["id"] for op in self.ops]


class History:
    """The edits this editor session saved, for undo and redo. An edit is undone by withdrawing its operations by id and
    redone by writing the same operations again; a new edit empties the redo side."""

    def __init__(self) -> None:
        self.done: list[Entry] = []
        self.undone: list[Entry] = []

    def saved(self, entry: Entry) -> None:
        self.done.append(entry)
        self.undone.clear()

    def can_undo(self) -> bool:
        return bool(self.done)

    def can_redo(self) -> bool:
        return bool(self.undone)

    def undo(self) -> Entry | None:
        if not self.done:
            return None
        entry = self.done.pop()
        self.undone.append(entry)
        return entry

    def redo(self) -> Entry | None:
        if not self.undone:
            return None
        entry = self.undone.pop()
        self.done.append(entry)
        return entry

    def forget(self) -> None:
        self.done.clear()
        self.undone.clear()
