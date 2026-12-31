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
import pandas as pd

from review.domain.mask_edits import rasterise_polygon
from review.features.tracking import strip_compute

# ── the tools ───────────────────────────────────────────────────────────────────────────────────────────────

DRAW = "Draw"
REDRAW = "Redraw"
ERASE = "Erase cell"
MERGE = "Merge"
LINK = "Link"
CUT = "Cut"
REMOVE = "Remove from tracks"
SWAP = "Swap parents"

TOOLS = (DRAW, REDRAW, ERASE, MERGE, LINK, CUT, REMOVE, SWAP)
#: The toolbar's two clusters' names (``editor_toolbar_view.ToolCluster``), each over the tools that follow it.
MASK_GROUP, LINK_GROUP = "Mask", "Links"
MASK_TOOLS = (DRAW, REDRAW, ERASE, MERGE)
LINK_TOOLS = (LINK, CUT, REMOVE, SWAP)

#: The key that arms each tool, drawn inside its toolbar button after its name.
SHORTCUTS = {DRAW: "D", REDRAW: "R", ERASE: "E", MERGE: "M", LINK: "L", CUT: "C", REMOVE: "X", SWAP: "S"}

#: What each tool does, as its tooltip says it.
HINTS = {
    DRAW: "Click around the edge of a new cell. Enter, a double-click or a click on the first point closes it; Backspace "
          "removes the last point; Esc cancels.",
    REDRAW: "Click a cell, then click around its new edge. The cell keeps its label and its links.",
    ERASE: "Click a cell to erase its pixels from the label image. The raw image is untouched.",
    MERGE: "Click two or more cells, then confirm. The first one clicked keeps its label and its links.",
    LINK: "Click a cell, then click its parent in the previous frame (or its daughter in the next), or step to an earlier "
          "frame and click its parent. A link that would cut another link asks first.",
    CUT: "Click a cell to cut its link to its parent.",
    REMOVE: "Click a cell to take it out of the tracks. Its pixels stay and its daughters start tracks of their own.",
    SWAP: "Click two cells of this frame that have different parents, then confirm: each takes the other's parent.",
}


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


#: The mask operations that draw a shape on one plane of a whole-volume run's frame (they carry ``plane_index``).
PLANE_OPS = ("add", "redraw")


def mask_op(kind: str, fov: str, timepoint: str, frames: Mapping[str, str], batch: str, **keys: object) -> dict:
    """One mask operation of one field-frame, carrying its own id (so undo can name it)."""
    return {"id": new_id(), "op": kind, "fov": fov, "timepoint": timepoint, "frames": dict(frames), "source": SOURCE,
            "batch": batch, **keys}


def track_op(kind: str, frames: Mapping[str, str], batch: str, **cells: object) -> dict:
    """One track operation (``cut``, ``link`` or ``delete``); *cells* are ``cell`` or ``parent`` and ``child``, each
    ``[fov, timepoint, label]``."""
    return {"id": new_id(), "op": kind, "frames": dict(frames), "source": SOURCE, "batch": batch, **cells}


# ── linking over an existing link, and swapping parents ─────────────────────────────────────────────────────────

Cell = tuple[str, str, int]


@dataclass(frozen=True)
class LinkPlan:
    """What a *Link* of ``child`` to ``parent`` would do to the field's effective links.

    ``cuts`` are the cells whose existing link to a parent the link would break: the child's, when it already has a
    different parent (the track-edit engine would silently re-point it, so the editor makes the break explicit as a ``cut``
    saved with the ``link``, and asks first). ``third`` is, when the parent already has two daughters besides the child, those
    two: the link would give it a third, which a track cannot have, so it is refused and never confirmable.
    """

    cuts: tuple[Cell, ...] = ()
    former: Cell | None = None
    third: tuple[Cell, ...] = ()
    divides: bool = False      # the parent has divided once the link is made


def plan_link(links: pd.DataFrame | None, parent: Cell, child: Cell) -> LinkPlan:
    """The :class:`LinkPlan` of linking *child* to *parent*, from the effective link table *links*."""
    fov = child[0]
    found = strip_compute.parent_of(links, fov, child[1], child[2])
    former = None if found is None else (fov, found[0], found[1])
    cuts = (child,) if former is not None and former != parent else ()
    others = [(fov, t, n) for t, n in strip_compute.daughters_of(links, parent[0], parent[1], parent[2]) if (fov, t, n) != child]
    return LinkPlan(cuts, former, tuple(others) if len(others) >= 2 else (), strip_compute.is_division([*others, child]))


#: How every question waiting in the editor's notice ends: the notice's one button confirms, and so does Enter (row U45).
CONFIRM_WORDS = "Press Confirm or Enter; Esc cancels."

#: The endings of the questions the notice asks, which its line limit never cuts: :data:`CONFIRM_WORDS` and the link
#: override's "Click it again, or press confirm …" (see :func:`override_prompt`).
ANSWER_ENDINGS = (CONFIRM_WORDS, f"Click it again, or {CONFIRM_WORDS[0].lower()}{CONFIRM_WORDS[1:]}")


def _name(cell: Cell) -> str:
    return f"cell {cell[2]} at {cell[1]}"


def override_prompt(parent: Cell, child: Cell, former: Cell) -> str:
    """What a Link that would break a link says before anything is written, and how to answer it."""
    return f"Linking {_name(child)} to {_name(parent)} cuts its link to {_name(former)}. {ANSWER_ENDINGS[1]}"


def third_daughter_refusal(parent: Cell, child: Cell, daughters: Sequence[Cell]) -> str:
    """Why a Link that would give *parent* a third daughter is refused, naming the daughters it has and the third."""
    names = " and ".join(str(d[2]) for d in daughters)
    return (f"Not saved: Cell {parent[2]} at {parent[1]} already has two daughters, {names}; linking {_name(child)} would "
            "make a third, and a cell divides into two at most.")


def link_words(parent: Cell, child: Cell, former: Cell | None, divides: bool = False) -> str:
    """The sentence for a saved link; one that replaced a link says which. *child* is called a daughter only when the link
    leaves *parent* divided (:attr:`LinkPlan.divides`)."""
    other = "its daughter" if divides else "cell"
    text = f"Linked cell {parent[2]} at {parent[1]} to {other} {child[2]} at {child[1]}"
    return text + (f", replacing its link to {_name(former)}." if former is not None else ".")


@dataclass(frozen=True)
class SwapPlan:
    """Whether two cells' parents can be swapped, and if not why. ``parents`` are ``(parent of a, parent of b)``."""

    refusal: str | None
    parents: tuple[Cell, Cell] | None = None


def plan_swap(links: pd.DataFrame | None, a: Cell, b: Cell) -> SwapPlan:
    """Swap the parents of *a* and *b* (cells of one frame) by the effective links; refused, with the reason, when either
    has no parent or when both have the same one (nothing would change)."""
    found = [strip_compute.parent_of(links, c[0], c[1], c[2]) for c in (a, b)]
    lacking = [c for c, p in zip((a, b), found) if p is None]
    if lacking:
        names = " and ".join(str(c[2]) for c in lacking)
        many = len(lacking) > 1
        return SwapPlan(f"Not swapped: cell{'s' if many else ''} {names} {'have' if many else 'has'} no parent, "
                        "so there is no parent to exchange.")
    parents = ((a[0], found[0][0], found[0][1]), (b[0], found[1][0], found[1][1]))
    if parents[0] == parents[1]:
        return SwapPlan(f"Not swapped: cells {a[2]} and {b[2]} are both daughters of {_name(parents[0])}, so swapping "
                        "would change nothing.")
    return SwapPlan(None, parents)


def swap_pick_refusal(links: pd.DataFrame | None, picked: Sequence[Cell], new: Cell) -> str | None:
    """Why *new* cannot be the next cell picked for a swap, or ``None``: with nothing picked yet it must have a parent, and
    with one picked the two must pass :func:`plan_swap`."""
    if picked:
        return plan_swap(links, picked[0], new).refusal
    if strip_compute.parent_of(links, new[0], new[1], new[2]) is None:
        return f"Not swapped: cell {new[2]} has no parent, so there is no parent to exchange."
    return None


def swap_prompt(a: Cell, b: Cell, parents: tuple[Cell, Cell]) -> str:
    """The sentence shown once two cells are picked, before the swap is confirmed."""
    return f"Cell {a[2]} would take {_name(parents[1])} as its parent and cell {b[2]} {_name(parents[0])}. {CONFIRM_WORDS}"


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

    def entry(self, key: str) -> Entry | None:
        """The saved edit whose first operation has id *key* (the key the inspector names an edit by), or ``None``."""
        return next((e for e in self.done if e.ops and e.ops[0]["id"] == key), None)

    def withdraw(self, entry: Entry) -> bool:
        """Move *entry*, wherever it is among the saved edits, to the undone side (the side Redo writes from). ``False`` when
        it is not among them. :meth:`undo` is this for the newest."""
        if entry not in self.done:
            return False
        self.done.remove(entry)
        self.undone.append(entry)
        return True
