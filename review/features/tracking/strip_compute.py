"""What the editor's three-frame strip shows, worked out with no widget: which cells to outline in the neighbouring frames,
which two cells a click across panes links, and how the neighbours follow the middle frame's zoom.

The strip is *previous | current | next*. The current frame is the one that is edited; the other two are for reading how the
cell under the pointer (or the cell picked) is linked. This module holds the decisions; :mod:`.editor_strip_view` holds the Qt.

**Where the links come from.** From the field's **effective** link table (``WellTracks.links``, the saved corrections
applied), the same table ``link_state_compute`` builds every cell's state from, never from the raw one: a cut that was just
saved takes the outline away, a link just saved gives one. A row of that table reads "this cell's predecessor is
``(prev_timepoint, prev_nucleus_id)``", so the parent of a cell is the one row's predecessor and its daughters are the rows
whose predecessor it is (a division is two rows naming one predecessor).

**Only the adjacent frame.** The previous pane outlines the parent only when the parent's own timepoint is the previous
pane's; a link that reaches two frames back (a gap) has its parent in no pane of the strip and outlines nothing, which is
what the pane's caption says in words (:func:`caption`). The same holds for daughters and the next pane.

**Clicking across panes** (the *Link* tool). The picked cell is in the middle frame. A click in the previous pane names that
picked cell's parent (the operation's ``parent`` is the clicked cell, its ``child`` the picked one); a click in the next pane
names a daughter (``parent`` is the picked cell, ``child`` the clicked one). Both are the same ``link`` operation the step-back
flow writes (:func:`link_cells`); only the order the two cells were named in differs.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np
import pandas as pd

from review.features.tracking import editor_compute

PREVIOUS = "previous"
NEXT = "next"
SIDES = (PREVIOUS, NEXT)

#: The labelled blank a pane shows where the field has no frame on that side.
BLANKS = {PREVIOUS: "No earlier frame", NEXT: "No later frame"}
#: What a pane shows when its frame has no label image on this machine.
NO_MASK = "No label image for this frame"

#: The opacity of a cell that is not outlined as part of the lineage: dimmed, still readable as a cell.
DIM_ALPHA = 70
#: A pane's width as a share of the strip, the middle frame's first: the middle frame is the larger.
STRETCH = {PREVIOUS: 1, "current": 4, NEXT: 1}


@dataclass(frozen=True)
class Highlights:
    """The cells to outline in each neighbour: the parent in the previous frame, the daughters in the next."""

    previous: tuple[int, ...] = ()
    next: tuple[int, ...] = ()

    def for_side(self, side: str) -> tuple[int, ...]:
        return self.previous if side == PREVIOUS else self.next


def _field_rows(links: pd.DataFrame | None, fov: str) -> pd.DataFrame:
    if links is None or not len(links):
        return pd.DataFrame(columns=["fov", "timepoint", "nucleus_id", "prev_timepoint", "prev_nucleus_id"])
    return links[links["fov"].astype(str) == str(fov)]


def parent_of(links: pd.DataFrame | None, fov: str, timepoint: str, label: int) -> tuple[str, int] | None:
    """``(timepoint, label)`` of the cell's parent, or ``None`` when the effective links give it none."""
    rows = _field_rows(links, fov)
    mine = rows[(rows["timepoint"].astype(str) == str(timepoint)) & (rows["nucleus_id"].astype("int64") == int(label))]
    for _i, row in mine.iterrows():
        if pd.notna(row["prev_timepoint"]) and pd.notna(row["prev_nucleus_id"]):
            return str(row["prev_timepoint"]), int(row["prev_nucleus_id"])
    return None


def daughters_of(links: pd.DataFrame | None, fov: str, timepoint: str, label: int) -> list[tuple[str, int]]:
    """``[(timepoint, label)]`` of every cell whose predecessor is this one, in label order."""
    rows = _field_rows(links, fov)
    named = rows[rows["prev_timepoint"].notna() & rows["prev_nucleus_id"].notna()]
    named = named[(named["prev_timepoint"].astype(str) == str(timepoint)) & (named["prev_nucleus_id"].astype("int64") == int(label))]
    return sorted((str(t), int(n)) for t, n in zip(named["timepoint"], named["nucleus_id"]))


def highlights(links: pd.DataFrame | None, fov: str, timepoint: str, label: int,
               previous: str | None, following: str | None) -> Highlights:
    """The cells to outline for *label* at *timepoint*, given the timepoints of the strip's neighbours (``None``: no such
    frame). The parent counts only if it lies in the *previous* frame, the daughters only if they lie in the *next*."""
    if not label:
        return Highlights()
    parent = parent_of(links, fov, timepoint, label)
    before = (parent[1],) if parent is not None and previous is not None and parent[0] == previous else ()
    after = tuple(n for t, n in daughters_of(links, fov, timepoint, label) if following is not None and t == following)
    return Highlights(before, after)


def neighbours(timepoints: Sequence[str], position: int) -> tuple[str | None, str | None]:
    """The timepoints before and after index *position* of *timepoints* (``None`` at either end, or with no frame)."""
    if not 0 <= position < len(timepoints):
        return None, None
    return (timepoints[position - 1] if position > 0 else None,
            timepoints[position + 1] if position + 1 < len(timepoints) else None)


def link_cells(side: str, picked: tuple[str, str, int], clicked: tuple[str, str, int]) -> tuple[tuple, tuple]:
    """``(parent, child)`` for a click in the *side* pane while *picked* (in the middle frame) is chosen: the clicked cell is
    the picked cell's parent in the previous pane and its daughter in the next."""
    return (clicked, picked) if side == PREVIOUS else (picked, clicked)


def caption(side: str, timepoint: str | None, shown: Sequence[int]) -> str:
    """The words above a pane: which side, which timepoint and, when a cell is being read, what is outlined in it."""
    if timepoint is None:
        return BLANKS[side]
    word = "Previous" if side == PREVIOUS else "Next"
    text = f"{word} · {timepoint}"
    if shown:
        names = ", ".join(str(v) for v in shown)
        noun = "parent" if side == PREVIOUS else ("daughter" if len(shown) == 1 else "daughters")
        text += f" · {noun} {names}"
    return text


def refusal(side: str, tool: str | None) -> str:
    """Why a click in a neighbouring pane did nothing for *tool* (``None``: no tool armed)."""
    which = "previous" if side == PREVIOUS else "next"
    if tool is None:
        return f"The {which} frame is for reading how a cell is linked: arm a tool and click the middle frame."
    return f"The {which} frame is read-only for {tool}: click the middle frame to use it."


# ── the picture ─────────────────────────────────────────────────────────────────────────────────────────────


def dimmed_outline(mask: np.ndarray, state_of, ink_of) -> np.ndarray:
    """The neighbour's outline image with every cell in the ink of its state, dimmed to :data:`DIM_ALPHA`."""
    rgba = editor_compute.outline_rgba(mask, state_of, ink_of)
    rgba[rgba[..., 3] > 0, 3] = DIM_ALPHA
    return rgba


def highlighted(base: np.ndarray, mask: np.ndarray, shown: Sequence[int], accent: str) -> np.ndarray:
    """A copy of *base* (:func:`dimmed_outline`) with the cells in *shown* outlined in the *accent* ink, fully opaque (the ink
    the middle frame outlines its own picked cell in)."""
    rgba = base.copy()
    if len(shown):
        mine = editor_compute.boundary(np.where(np.isin(mask, list(shown)), mask, 0))
        rgba[mine, :3] = editor_compute._rgb(accent)
        rgba[mine, 3] = 255
    return rgba


# ── zoom and pan ────────────────────────────────────────────────────────────────────────────────────────────


def relative_zoom(scale: float, fit_scale: float) -> float:
    """How far the middle frame is zoomed past the fit that shows all of it (``1.0``: fitted). A neighbour applies the same
    factor to its own fit, so a smaller pane shows the same share of the field at the same relative zoom."""
    return scale / fit_scale if fit_scale > 0 else 1.0


#: ``QGraphicsView.fitInView`` leaves this many pixels free on each side of the viewport.
FIT_MARGIN = 2


def fit_scale(view_width: int, view_height: int, width: int, height: int) -> float:
    """The scale at which a ``width`` x ``height`` scene just fits a viewport of this size (what ``fitInView`` with
    ``KeepAspectRatio`` leaves the transform at), or ``1.0`` for an empty scene."""
    if width <= 0 or height <= 0:
        return 1.0
    room_w, room_h = max(view_width - 2 * FIT_MARGIN, 1), max(view_height - 2 * FIT_MARGIN, 1)
    return min(room_w / width, room_h / height)


#: The window's share of the screen's available width and height. The middle frame is 4 of the strip's 6 shares, so at 0.95 of
#: the width it is wider than the 0.6 of the screen the window gave its one frame before the strip existed.
WINDOW_SHARE = (0.95, 0.8)


def window_size(available_width: int, available_height: int) -> tuple[int, int]:
    """The editor's size on a screen whose available area is this: wider than the window of one frame was, so the middle
    frame is not made smaller to make room for the neighbours."""
    return int(available_width * WINDOW_SHARE[0]), int(available_height * WINDOW_SHARE[1])
