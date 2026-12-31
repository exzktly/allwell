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

import math
import re
from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np
import pandas as pd

from review.features.tracking import editor_compute, overlay_compute

Box = tuple[float, float, float, float]          # (top, left, bottom, right), as ``editor_compute.label_boxes``
Rect = tuple[int, int, int, int]

PREVIOUS = "previous"
NEXT = "next"
SIDES = (PREVIOUS, NEXT)

#: The labelled blank a pane shows where the field has no frame on that side. The caption over it names only the side
#: (:data:`SIDE_WORDS`), so the words are said once (row U59).
BLANKS = {PREVIOUS: "No earlier frame", NEXT: "No later frame"}
#: The caption's first word on each side.
SIDE_WORDS = {PREVIOUS: "Previous", NEXT: "Next"}


def no_mask_words(timepoint: str, gap: bool) -> str:
    """The labelled blank of a frame with no label image, in whichever pane shows it (row U62): a gap the tracking record lists
    (its segmentation failed or is missing, so no cell of it was tracked) says so with its time, and a frame whose label image
    is only missing from this machine says that, so neither reads as a picture of a field with no cells in it."""
    if gap:
        return f"No segmentation at {timepoint}"
    return f"No label image for {timepoint} on this machine"

#: A pane's width as a share of the strip, the middle frame's first: the middle frame is the larger.
STRETCH = {PREVIOUS: 1, "current": 3, NEXT: 1}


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


def is_division(daughters: Sequence) -> bool:
    """Whether a cell with these links forwards has divided: two or more, the rule
    ``pipeline.track_tables.derive_track_columns`` starts new tracks by. One link stays on the track."""
    return len(daughters) > 1


def divides(links: pd.DataFrame | None, fov: str, timepoint: str, label: int) -> bool:
    """:func:`is_division` of the cell *label* of *timepoint*: only such a cell is a *parent*, and only its links are to
    *daughters*."""
    return is_division(daughters_of(links, fov, timepoint, label))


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


@dataclass(frozen=True)
class Reading:
    """The relatives of one or more cells read together (two picked for a swap): every relative with the cell it belongs to,
    as ``(relative, of_cell)`` pairs in the order the cells were given."""

    previous: tuple[tuple[int, int], ...] = ()
    next: tuple[tuple[int, int], ...] = ()
    many: bool = False
    previous_divided: bool = False    # every relative before is a parent: it divides
    next_divided: bool = False        # every relative after is a daughter: the cell it comes from divides

    def divided(self, side: str) -> bool:
        """Whether every relative on *side* is one side of a division, so that the caption may say parent or daughter."""
        return self.previous_divided if side == PREVIOUS else self.next_divided

    def labels(self, side: str) -> tuple[int, ...]:
        """The relatives on *side*, each once (a parent two picked cells share is one outlined cell)."""
        return tuple(dict.fromkeys(r for r, _o in (self.previous if side == PREVIOUS else self.next)))

    def owners(self, side: str) -> dict[int, int | tuple[int, ...]]:
        """``{relative: the cell it is a relative of}``, empty when a single cell is read (nothing to tell apart). A relative
        of several of the cells read (two picked cells that share a parent) names all of them, as a tuple."""
        if not self.many:
            return {}
        found: dict[int, list[int]] = {}
        for relative, owner in (self.previous if side == PREVIOUS else self.next):
            found.setdefault(relative, []).append(owner)
        return {r: (o[0] if len(o) == 1 else tuple(o)) for r, o in found.items()}


def highlights_of(links: pd.DataFrame | None, fov: str, timepoint: str, labels: Sequence[int],
                  previous: str | None, following: str | None) -> Reading:
    """:func:`highlights` for every cell of *labels* (cells of the frame at *timepoint*), each relative tied to its cell."""
    cells = [int(v) for v in labels if v]
    before: list[tuple[int, int]] = []
    after: list[tuple[int, int]] = []
    for cell in cells:
        found = highlights(links, fov, timepoint, cell, previous, following)
        before += [(r, cell) for r in found.previous]
        after += [(r, cell) for r in found.next]
    return Reading(
        tuple(before), tuple(after), len(cells) > 1,
        previous_divided=bool(before) and all(divides(links, fov, previous, relative) for relative, _cell in before),
        next_divided=bool(after) and all(divides(links, fov, timepoint, cell) for _relative, cell in after))


def swap_destinations(links: pd.DataFrame | None, fov: str, timepoint: str, labels: Sequence[int],
                      previous: str | None) -> dict[int, int]:
    """For two cells about to swap parents, ``{parent label in the previous frame: the other cell it would parent}``; empty
    unless there are two cells whose parents both lie in the previous frame."""
    if len(labels) != 2 or previous is None:
        return {}
    a, b = int(labels[0]), int(labels[1])
    pa, pb = parent_of(links, fov, timepoint, a), parent_of(links, fov, timepoint, b)
    if pa is None or pb is None or pa[0] != previous or pb[0] != previous or pa == pb:
        return {}
    return {pa[1]: b, pb[1]: a}


def merge_words(reading: Reading, labels: Sequence[int]) -> str:
    """What a Merge waiting for its confirmation tells the middle frame's caption: the cells merge into the first one picked,
    which starts with no parent and no daughter, and so every link of the cells *labels* (as *reading* found them) is dropped.
    The links are counted, not listed: the side frames outline each one (row U33), and a list of bare ids (``3 -> 3`` is cell 3
    linking to cell 3 of the next frame) both reads as a mistake and pushed the notice's own "Esc cancels" out of its two
    lines. ``""`` unless two or more cells are picked."""
    cells = [int(v) for v in labels if v]
    if len(cells) < 2:
        return ""
    names = ", ".join(str(v) for v in cells)
    text = f"Merging {names} into {cells[0]}, with no parent or daughter"
    n = len(reading.previous) + len(reading.next)
    if not n:
        return text + "; no link is dropped"
    return text + f"; drops {n} link{'' if n == 1 else 's'}, outlined beside"


def relative_text(label: int, owner: int | tuple[int, ...] | None = None, goes_to: int | None = None) -> str:
    """The id written on an outlined relative: its label; with several cells read, ``label (of owner)``; and when a swap is
    waiting, ``label (of owner) → the cell it would parent``."""
    named = ", ".join(str(v) for v in owner) if isinstance(owner, tuple) else owner
    text = str(label) if owner is None else f"{label} (of {named})"
    return text if goes_to is None else f"{text} → {goes_to}"


@dataclass(frozen=True)
class PaneMarks:
    """What a Link waiting for its confirmation draws in one pane: the cells it would link (*target*), the cell whose link it
    would cut (*cut*), and the words for the pane's caption."""

    target: tuple[int, ...] = ()
    cut: tuple[int, ...] = ()
    words: str = ""


def pending_marks(parent: tuple, child: tuple, former: tuple | None,
                  timepoints: dict[str, str | None], divides: bool = False) -> dict[str, PaneMarks]:
    """The :class:`PaneMarks` of each pane (*timepoints* maps a side to the timepoint its pane shows, ``None`` for a blank)
    for a Link of *child* to *parent* that would cut the child's link to *former*; cells are ``(fov, timepoint, label)``.
    A pane holding the parent shows it as the target and the cut parent dashed; a pane holding the child shows it as the
    target. The words are *parent* and *daughter* only when the link would leave *parent* divided (*divides*,
    ``editor_tools_compute.LinkPlan.divides``), else *cell*."""
    before, after = ("parent", "daughter") if divides else ("cell", "cell")
    out: dict[str, PaneMarks] = {}
    for side, tp in timepoints.items():
        if tp is None:
            continue
        cut = (former[2],) if former is not None and former[1] == tp else ()
        if parent[1] == tp:
            if cut:
                words = f"{before} {former[2]} → {parent[2]} (pending)"
            elif former is not None:
                words = f"{before} {parent[2]} (pending, replacing cell {former[2]} at {former[1]})"
            else:
                words = f"{before} {parent[2]} (pending)"
            out[side] = PaneMarks((parent[2],), cut, words)
        elif child[1] == tp:
            named = f"{former[2]} → {parent[2]}" if former is not None else f"{before} {parent[2]}"
            if former is not None and divides:
                named = f"parent {named}"
            out[side] = PaneMarks((child[2],), cut, f"{after} {child[2]} (pending: {named})")
    return out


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


def caption(side: str, timepoint: str | None, shown: Sequence[int], owners: dict[int, int | tuple[int, ...]] | None = None,
            goes_to: dict[int, int] | None = None, pending: str = "", around: str = "", divided: bool = False) -> str:
    """The words above a pane: which side, which timepoint and, when a cell is being read, what is outlined in it. With
    several cells read each relative names its cell (*owners*), a swap waiting adds which cell each parent would take
    (*goes_to*), and a Link waiting (*pending*) replaces the relatives' words with its own. The relatives are cells unless they
    are across a division (*divided*, :meth:`Reading.divided`): then parents before and daughters after. *around* (:func:`around_words`)
    ends it when the pane shows a region rather than the whole field (row U71)."""
    return SEP.join(caption_parts(side, timepoint, shown, owners, goes_to, pending, around, divided))


#: What a caption's parts are joined with.
SEP = " · "


def caption_parts(side: str, timepoint: str | None, shown: Sequence[int], owners: dict[int, int | tuple[int, ...]] | None = None,
                  goes_to: dict[int, int] | None = None, pending: str = "", around: str = "",
                  divided: bool = False) -> list[str]:
    """:func:`caption`'s parts, in order: the side, the timepoint, the relatives (or the waiting Link), where it is centred."""
    word = SIDE_WORDS[side]
    if timepoint is None:
        return [word]
    parts = [word, timepoint]
    if pending:
        parts.append(pending)
    elif shown:
        names = ", ".join(relative_text(v, (owners or {}).get(v), (goes_to or {}).get(v)) for v in shown)
        noun = ("parent" if side == PREVIOUS else "daughter") if divided else "cell"
        parts.append(f"{noun}{'s' if len(shown) > 1 else ''} {names}")
    if around:
        parts.append(around)
    return parts


def caption_variants(parts: Sequence[str]) -> list[str]:
    """The caption from whole to shortest, for a pane too narrow for it (row U75): a caption is shortened by whole words, never
    cut inside a name (``parent 6 (of 1,…`` read as a broken list). First the side's word goes (the pane's place says it);
    then where it is centred, the side's word back if it fits; then the side's word again; then what each relative belongs to
    (``(of 1, 7)``, ``→ 4``); then everything but the time.
    The label draws the first that fits, the whole caption is its tooltip."""
    parts = list(parts)
    out = [SEP.join(parts)]
    if len(parts) < 2:
        return out
    side, time, rest = parts[0], parts[1], parts[2:]
    relatives = [p for p in rest if not p.startswith("around ")]
    steps = [[time, *rest], [side, time, *relatives], [time, *relatives], [time, *(_plain(p) for p in relatives)], [time]]
    for step in steps:
        text = SEP.join(step)
        if text != out[-1]:
            out.append(text)
    return out


def _plain(part: str) -> str:
    """A relatives part with the words of whose each is and where it goes taken out: ``parent 6 (of 1, 7)`` -> ``parent 6``."""
    return re.sub(r" \(of [^)]*\)| → \d+", "", part)


def refusal(side: str, tool: str) -> str:
    """Why a click in a neighbouring pane did nothing for *tool* (a click with no tool armed chooses the cell clicked)."""
    which = "previous" if side == PREVIOUS else "next"
    return f"The {which} frame is read-only for {tool}: click the middle frame to use it."


# ── the picture ─────────────────────────────────────────────────────────────────────────────────────────────


def neighbour_outline(mask: np.ndarray, state_of, ink_of) -> np.ndarray:
    """The neighbour's outline image: every cell in the ink of its state at full opacity, the middle frame's own look. A
    neighbour dims the cells that are not the lineage in the *picture* (``overlay_compute.dim_veil``), never in their
    outline, so a state's hue reads the same in every pane and on the legend's swatch; the lineage's cells are ringed by
    the view (``editor_items_view.RingItem``, the middle frame's pick ring) outside their own outline, which they keep."""
    return editor_compute.outline_rgba(mask, state_of, ink_of)


def pill_text(label: int, owner: int | tuple[int, ...] | None = None, goes_to: int | None = None) -> str:
    """The words a relative's id pill carries in a neighbour, or ``""`` for none: a relative read alone is named by the
    pane's caption and marked by its ring, so its bare id gets no pill; with several cells read (or a swap waiting) the
    pill says which picked cell each relative belongs to (:func:`relative_text`), which the ring cannot."""
    return "" if owner is None and goes_to is None else relative_text(label, owner, goes_to)


def proposal_outline(mask: np.ndarray, target: Sequence[int], cut: Sequence[int], target_ink: str, cut_ink: str) -> np.ndarray:
    """The edges of a Link waiting for confirmation as one pixel image: the *target* cells in *target_ink* and the *cut* cell in
    *cut_ink*, the target over the cut where they touch. The pane draws the target from this and the cut as a dashed line of
    its own (the dashes a ghost has, in screen pixels); the image is where each edge is."""
    m = np.asarray(mask)
    out = overlay_compute.lost_outline(m, list(cut), cut_ink) if len(cut) else np.zeros((*m.shape, 4), dtype=np.uint8)
    if len(target):
        edge = editor_compute.boundary(np.where(np.isin(m, list(target)), m, 0))
        out[edge, :3] = editor_compute._rgb(target_ink)
        out[edge, 3] = 255
    return out


# ── where the rubber band leaves a cell ─────────────────────────────────────────────────────────────────────


def edge_point(centre: tuple[float, float], target: tuple[float, float], half_width: float, half_height: float) -> tuple[float, float]:
    """The point where the straight line from *centre* toward *target* leaves the box that is *half_width* x *half_height* around
    *centre*: the *Link* tool's rubber band starts on the picked cell's edge and never crosses the cell. When *target* is inside
    the box (or is the centre) there is nothing to leave, and the answer is *centre*."""
    dx, dy = target[0] - centre[0], target[1] - centre[1]
    if abs(dx) <= half_width and abs(dy) <= half_height:
        return centre
    along = min(half_width / abs(dx) if dx else float("inf"), half_height / abs(dy) if dy else float("inf"))
    return centre[0] + dx * along, centre[1] + dy * along


# ── zoom and pan ────────────────────────────────────────────────────────────────────────────────────────────


def pane_scale(middle_scale: float, pane_fit: float) -> float:
    """The scale a neighbour is drawn at (row U71): the middle frame's own, screen pixels per image pixel, so a cell is the same
    size on screen in all three frames; never smaller than the pane's fit, where it shows the whole field. A neighbour beside
    a large middle frame therefore shows the region around the cell being read rather than the whole field, in which a
    nucleus was a few pixels across."""
    return max(middle_scale, pane_fit) if pane_fit > 0 else middle_scale


def around_box(boxes: Sequence[Box]) -> Box | None:
    """The box ``(top, left, bottom, right)`` holding every box of *boxes* (the cells being read and their relatives), or
    ``None`` for none: a neighbour centres on its middle."""
    boxes = [b for b in boxes if b is not None]
    if not boxes:
        return None
    return (min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes), max(b[3] for b in boxes))


def around_words(labels: Sequence[int]) -> str:
    """What a neighbour's caption says it is centred on when it shows less than the whole field (row U71): the cells read
    (``around cell 1``, ``around cells 32, 33``), or, with none, ``around the view``: the point the middle frame is centred on."""
    cells = [int(v) for v in labels if v]
    if not cells:
        return AROUND_VIEW
    return f"around cell{'s' if len(cells) > 1 else ''} {', '.join(str(v) for v in cells)}"


#: The caption's last words when a neighbour shows a region and no cell is read: it is centred where the middle frame is.
AROUND_VIEW = "around the view"


#: ``QGraphicsView.fitInView`` leaves this many pixels free on each side of the viewport.
FIT_MARGIN = 2


def fit_scale(view_width: int, view_height: int, width: int, height: int) -> float:
    """The scale at which a ``width`` x ``height`` scene just fits a viewport of this size (what ``fitInView`` with
    ``KeepAspectRatio`` leaves the transform at), or ``1.0`` for an empty scene."""
    if width <= 0 or height <= 0:
        return 1.0
    room_w, room_h = max(view_width - 2 * FIT_MARGIN, 1), max(view_height - 2 * FIT_MARGIN, 1)
    return min(room_w / width, room_h / height)



#: How much larger than a third of the middle frame a neighbour may grow when the strip has width to spare (the inspector
#: hidden, or a wide window): at most this share of the middle frame's width.
NEIGHBOUR_MAX = 0.55
#: A neighbour is at least this share of the middle frame's width (the 1 : 3 : 1 of row U11).
NEIGHBOUR_MIN = 1 / 3

@dataclass(frozen=True)
class StripLayout:
    """Where the strip's three panes go, each ``(x, y, width, height)`` in the strip's own coordinates: the two neighbours and
    the middle frame."""

    previous: Rect
    current: Rect
    following: Rect
    #: The three are one size in two rows, previous | current over next (row U72).
    stacked: bool = False
    #: In two rows, the room the middle frame's notice takes: the cell under the middle frame, beside the next frame, which
    #: two rows otherwise leave empty (row U79), so no row gives up height to it. ``None`` in a row of three, where the
    #: notice is over the middle frame's caption.
    notice: Rect | None = None

    def picture_sizes(self, extra: int) -> tuple[tuple[int, int], tuple[int, int], tuple[int, int]]:
        """``(width, height)`` of the picture area (below a caption *extra* pixels tall) of the previous, current and next pane."""
        return tuple((r[2], r[3] - extra) for r in (self.previous, self.current, self.following))


def _two_rows(width: int, height: int, aspect: float, extra: int, gap: int, notice: int) -> StripLayout:
    """The three frames one size in two rows: previous | current, and next under previous, in reading order (rows U72, U79).
    The notice (*notice* of the *extra* pixels above the middle frame's picture) goes in the cell under the middle frame,
    beside next, which two rows leave empty anyway, so each pane has only its caption over it (*extra* less the *notice*),
    and the whole is centred in the strip."""
    cap = max(extra - notice, 0)
    side = max(min((width - gap) / 2, aspect * (height - 2 * cap - gap) / 2), 1)
    w, h = int(side), int(side / aspect)
    top = max((height - (2 * (cap + h) + gap)) // 2, 0)
    left = max((width - (2 * w + gap)) // 2, 0)
    below = top + h + cap + gap
    return StripLayout((left, top, w, h + cap), (left + w + gap, top, w, h + cap), (left, below, w, h + cap),
                       stacked=True, notice=(left + w + gap, below, w, notice))


def equal_side(width: int, height: int, aspect: float, extra: int, gap: int, notice: int = 0) -> tuple[int, bool]:
    """``(width of each frame, in two rows)`` for *All equal*: whichever of three in a row (a third of the width, or the
    height's limit) and two rows (previous | current over next, the notice in the cell beside next) draws the larger frame,
    whatever else the window shows, so the frames are as large as both the height and the width allow (rows U72, U79). Two
    rows are a candidate only when the notice fits in its cell."""
    aspect = aspect if aspect > 0 else 1.0
    row = int(max(min((width - 2 * gap) / 3, max(height - extra, 1) * aspect), 1))
    rows = _two_rows(width, height, aspect, extra, gap, notice)
    fits = rows.notice is not None and rows.notice[3] <= rows.following[3]
    return (rows.previous[2], True) if fits and rows.previous[2] > row else (row, False)


def strip_geometry(width: int, height: int, aspect: float, extra: int, gap: int, equal: bool = False,
                   notice: int = 0) -> StripLayout:
    """Lay out previous | current | next in a strip *width* x *height* so each picture area is the shape of the image (*aspect*,
    its width over its height) and nothing is left over inside it. *extra* is the height above a picture (its caption) and
    *gap* the space between panes. The middle frame is as large as the height allows, else as the width allows with the
    neighbours a third of it; with width to spare the neighbours grow to at most :data:`NEIGHBOUR_MAX` of it. With *equal*
    the three are one size instead: each a third of the width, or as large as the height allows when that is smaller, or in
    two rows with the notice beside the next frame when that draws each frame larger (:func:`equal_side`). *notice* is the
    part of *extra* the middle frame's notice takes.

    The pictures are centred in the strip's height: the middle frame in the whole height, each neighbour on the middle frame's
    centre line. Nothing else shares the strip (the key to the outline colors is the inspector's, row U47), so nothing moves
    them off that line. The three are centred in the strip's width as well: when the height limits the middle frame, the
    width left over is shared either side of the three rather than left at the right (row U57)."""
    aspect = aspect if aspect > 0 else 1.0
    room_h = max(height - extra, 1)
    full = room_h * aspect
    if equal and equal_side(width, height, aspect, extra, gap, notice)[1]:
        return _two_rows(width, height, aspect, extra, gap, notice)
    if equal:
        middle = side = max(min((width - 2 * gap) / 3, full), 1)
    elif full * (1 + 2 * NEIGHBOUR_MIN) + 2 * gap <= width:
        middle = full
        side = min((width - middle - 2 * gap) / 2, middle * NEIGHBOUR_MAX)
        side = max(side, middle * NEIGHBOUR_MIN)
    else:
        middle = max((width - 2 * gap) / (1 + 2 * NEIGHBOUR_MIN), 1)
        side = middle * NEIGHBOUR_MIN
    middle_w, side_w = int(middle), int(side)
    middle_h, side_h = int(middle / aspect), int(side / aspect)
    middle_y = max((height - middle_h - extra) // 2, 0)
    side_y = middle_y + (middle_h - side_h) // 2
    left = max((width - (2 * side_w + middle_w + 2 * gap)) // 2, 0)
    previous = (left, side_y, side_w, side_h + extra)
    current = (left + side_w + gap, middle_y, middle_w, middle_h + extra)
    following = (left + side_w + gap + middle_w + gap, side_y, side_w, side_h + extra)
    return StripLayout(previous, current, following)


def minimum_strip(middle: int, extra: int, gap: int) -> tuple[int, int]:
    """``(width, height)`` of the smallest strip that still gives a square image a middle frame *middle* pixels on a side, its
    neighbours at :data:`NEIGHBOUR_MIN` of it and *gap* between the panes, under *extra* pixels of notice and caption (row
    U57): the editor's minimum size is built from this, so shrinking the window never takes the frame being edited below a size
    a cell can be drawn on."""
    side = int(math.ceil(middle * NEIGHBOUR_MIN))
    return middle + 2 * side + 2 * gap, middle + extra
