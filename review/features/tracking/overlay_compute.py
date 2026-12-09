"""What the editor draws on top of its frames besides the cells' own outlines, worked out with no widget (rows U10 to U16).

Qt-free and file-free: every function takes a label image, the effective link table or plain numbers, and answers with arrays,
labels or colours. The editor (:mod:`.editor_view`) and its neighbouring panes (:mod:`.editor_strip_view`) turn the answers into
scene items. The inks are passed in (the editor passes theme tokens), so nothing here imports the theme.

**Dimming (U10).** A neighbouring pane shows the raw frame; the cells that are not the lineage being read are darkened in the
*picture* by a black veil over their pixels (:func:`dim_veil`), leaving :data:`DIM_BRIGHTNESS` of their brightness, so the
parent and the daughters are the brightest things in the pane and not merely the ones with an accent outline.

**Ghosts (U13).** A cell of the previous frame that no cell of the current frame names as its predecessor has been *lost* by the
effective links (:func:`lost_cells`). The middle pane draws such a cell at its previous-frame position as a dashed outline with a
question mark so the person can say where it went. The dashes are drawn by the view as a cosmetic dashed pen, so their length is
in screen pixels at any zoom (``editor_items_view.DashedOutline``); :func:`lost_outline` is the same outline as one solid
pixel image, the hit map the editor answers ``ghost_outline_at`` from and the picture of a ghost a click would name. A ghost is
only a picture: :func:`ghost_at` is the one question the editor asks of it, and only the *Link* tool asks it.

**Magnified or reduced (U23).** An outline image has the label image's own resolution. Scaled up (the view past 1:1 on screen)
it is drawn nearest-neighbour, so every outline pixel is a hard-edged block; smooth scaling there smears each pixel into a
glow. Scaled down it is drawn smooth, so a thin line survives. :func:`magnified` is that decision.

**Colour by track (U15).** :func:`track_states` names each cell of a frame by its effective track id and :func:`track_ink` turns
the name into a colour of the theme's categorical palette, the same colour wherever the track is drawn.

**Hold-to-peek (U16).** :func:`onion_outline` is the previous frame's outlines in one ink and one opacity, to be laid over the
middle frame at the same scene coordinates.

**A drag is not a click (U12).** :func:`is_drag` says when a pointer that went down has moved far enough to be a pan.

**Where a cell's number goes (U73, U75).** :func:`place_tags` puts each cell's number tag *beside* its cell, never over it: of
the spots :data:`TAG_SPOTS` (right of the cell at its top, left of it, above, below, right at its bottom, left at its bottom)
that lie over no other tag, the first that covers none of the other cells' boxes. A tag with no such spot gives way (it is not
drawn) rather than covering another; the cells named *first* (the picked and hovered ones) are placed before the rest and
always keep theirs, at the spot that covers the least. Every spot is moved inside the frame, so a cell on the frame's edge keeps
its tag on the picture. A tag is a fixed size on screen, so the view places them again at each zoom, and a tag that gave way at
the fit comes back once the view is zoomed in far enough.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence

import numpy as np
import pandas as pd

from review.features.tracking import editor_compute

# ── dimming ─────────────────────────────────────────────────────────────────────────────────────────────────

#: The share of a non-lineage cell's brightness a neighbouring pane keeps (0 is black, 1 is untouched).
DIM_BRIGHTNESS = 0.35


def veil_alpha() -> int:
    """The opacity (0 to 255) of the black veil that leaves :data:`DIM_BRIGHTNESS` of a pixel's brightness."""
    return int(round(255 * (1.0 - DIM_BRIGHTNESS)))


def dim_veil(mask: np.ndarray, shown: Sequence[int], ink: str) -> np.ndarray:
    """An ``(H, W, 4)`` uint8 image: *ink* at :func:`veil_alpha` over every pixel of every cell of *mask* that is not in
    *shown*, transparent elsewhere (the background, and the cells of the lineage)."""
    m = np.asarray(mask)
    out = np.zeros((*m.shape, 4), dtype=np.uint8)
    covered = (m != 0) & ~np.isin(m, list(shown))
    out[covered, :3] = editor_compute._rgb(ink)
    out[covered, 3] = veil_alpha()
    return out


# ── crisp or smooth ─────────────────────────────────────────────────────────────────────────────────────────


def magnified(scale: float) -> bool:
    """Whether a view at *scale* screen pixels per image pixel shows each image pixel as one or more whole screen pixels, so
    the picture must be drawn nearest-neighbour (hard edges) and not smoothed (a bloom)."""
    return scale >= 1.0


# ── lost cells and their ghosts ─────────────────────────────────────────────────────────────────────────────


def lost_cells(links: pd.DataFrame | None, fov: str, previous: str | None, current: str, previous_mask: np.ndarray | None) -> list[int]:
    """The labels of the cells of *previous_mask* (the frame at timepoint *previous*) that have no daughter in the frame at
    *current*, by the effective *links*: no row of *fov* at *current* names the cell as its predecessor. ``[]`` with no
    previous frame, no label image for it or no links table (a cell with no table cannot be called lost)."""
    if previous is None or previous_mask is None or links is None or not len(links):
        return []
    rows = links[(links["fov"].astype(str) == str(fov)) & (links["timepoint"].astype(str) == str(current))]
    rows = rows[rows["prev_timepoint"].notna() & rows["prev_nucleus_id"].notna()]
    parents = {int(n) for t, n in zip(rows["prev_timepoint"], rows["prev_nucleus_id"]) if str(t) == str(previous)}
    present = {int(v) for v in np.unique(np.asarray(previous_mask)).tolist() if v}
    return sorted(present - parents)


def lost_outline(previous_mask: np.ndarray, lost: Sequence[int], ink: str) -> np.ndarray:
    """The solid outline of the *lost* cells of *previous_mask*: an ``(H, W, 4)`` uint8 image whose boundary pixels are in *ink*,
    opaque. The view draws the dashes itself, in screen pixels; this is where a lost cell's edge is."""
    m = np.asarray(previous_mask)
    edge = editor_compute.boundary(np.where(np.isin(m, list(lost)), m, 0))
    out = np.zeros((*m.shape, 4), dtype=np.uint8)
    out[edge, :3] = editor_compute._rgb(ink)
    out[edge, 3] = 255
    return out


def ghost_at(previous_mask: np.ndarray | None, lost: Sequence[int], x: float, y: float) -> int:
    """The lost cell whose previous-frame pixel contains the scene point ``(x, y)`` (``0``: none, or off the picture)."""
    if previous_mask is None:
        return 0
    col, row = int(np.floor(x)), int(np.floor(y))
    if not (0 <= row < previous_mask.shape[0] and 0 <= col < previous_mask.shape[1]):
        return 0
    label = int(previous_mask[row, col])
    return label if label in set(int(v) for v in lost) else 0


# ── colour by track ─────────────────────────────────────────────────────────────────────────────────────────

TRACK_PREFIX = "track:"
#: The name of a cell the links give no track.
UNTRACKED = "untracked"


def track_ids(links: pd.DataFrame | None, fov: str) -> dict[tuple[str, int], int]:
    """``{(timepoint, label): track id}`` of every cell of *fov* in the effective *links*."""
    if links is None or not len(links) or "track_id" not in links.columns:
        return {}
    rows = links[(links["fov"].astype(str) == str(fov)) & links["track_id"].notna()]
    return {(str(t), int(n)): int(k) for t, n, k in zip(rows["timepoint"], rows["nucleus_id"], rows["track_id"])}


def track_states(mask: np.ndarray, timepoint: str, tracks: Mapping[tuple[str, int], int]) -> dict[int, str]:
    """``{label: "track:<id>"}`` for each cell of *mask*, or :data:`UNTRACKED` for a cell the links give no track."""
    out: dict[int, str] = {}
    for label in np.unique(np.asarray(mask)).tolist():
        if label:
            track = tracks.get((str(timepoint), int(label)))
            out[int(label)] = UNTRACKED if track is None else f"{TRACK_PREFIX}{track}"
    return out


def track_ink(state: str, palette: Sequence[str], neutral: str) -> str:
    """The colour of the cell named *state* by :func:`track_states`: the track's entry in *palette* (the id modulo its length,
    so a track has one colour in every frame and every pane), or *neutral* for an untracked cell."""
    if not state.startswith(TRACK_PREFIX):
        return neutral
    return palette[int(state[len(TRACK_PREFIX):]) % len(palette)]


def ink_function(palette: Sequence[str], neutral: str) -> Callable[[str], str]:
    """:func:`track_ink` with the palette and the neutral ink fixed, the shape ``editor_compute.outline_rgba`` takes."""
    return lambda state: track_ink(state, palette, neutral)


# ── hold-to-peek ────────────────────────────────────────────────────────────────────────────────────────────

#: The opacity of the previous frame's outlines laid over the middle frame.
ONION_ALPHA = 170


def onion_outline(previous_mask: np.ndarray, current_shape: tuple[int, int], ink: str) -> np.ndarray | None:
    """The previous frame's cell outlines in *ink* at :data:`ONION_ALPHA`, or ``None`` when its picture is not the current
    frame's size (the two would not line up)."""
    m = np.asarray(previous_mask)
    if m.shape != tuple(current_shape):
        return None
    out = editor_compute.outline_rgba(m, {}, lambda _state: ink)
    out[out[..., 3] > 0, 3] = ONION_ALPHA
    return out


# ── drag or click ───────────────────────────────────────────────────────────────────────────────────────────


def is_drag(dx: float, dy: float, threshold: float) -> bool:
    """Whether a pointer that moved ``(dx, dy)`` pixels since it went down has moved at least *threshold* pixels (straight
    line): a smaller movement is the wobble of a click."""
    return dx * dx + dy * dy >= threshold * threshold


# ── where each cell's number tag goes (rows U73, U75) ───────────────────────────────────────────────────────────────

#: The spots a tag is tried at, in order, around its cell's box: right of the cell at its top, left of it at its top, above
#: it at the right, below it at the right, right of it at its bottom, left of it at its bottom.
TAG_SPOTS = ("right", "left", "above", "below", "right_low", "left_low")

Box = tuple[float, float, float, float]          # (top, left, bottom, right), bottom and right one past the last pixel


def _spot(where: str, box: Box, size: tuple[float, float], gap: float) -> tuple[float, float]:
    top, left, bottom, right = box
    width, height = size
    return {
        "right": (right + gap, top),
        "left": (left - gap - width, top),
        "above": (right - width, top - gap - height),
        "below": (right - width, bottom + gap),
        "right_low": (right + gap, bottom - height),
        "left_low": (left - gap - width, bottom - height),
    }[where]


def _inside(x: float, y: float, size: tuple[float, float], frame: tuple[float, float]) -> tuple[float, float]:
    """The spot moved inside the frame (``frame`` is its width and height): a tag is never drawn off the picture."""
    width, height = size
    return min(max(x, 0.0), max(frame[0] - width, 0.0)), min(max(y, 0.0), max(frame[1] - height, 0.0))


def _overlap(a: Box, b: Box) -> float:
    """The area two ``(top, left, bottom, right)`` boxes share."""
    rows = min(a[2], b[2]) - max(a[0], b[0])
    cols = min(a[3], b[3]) - max(a[1], b[1])
    return rows * cols if rows > 0 and cols > 0 else 0.0


def place_tags(boxes: Mapping[int, Box], sizes: Mapping[int, tuple[float, float]], frame: tuple[float, float],
               first: Sequence[int] = (), gap: float = 0.0) -> dict[int, tuple[float, float]]:
    """``{label: (x, y)}``, the top-left corner in image coordinates of each tag that is drawn (see the module docstring).

    *boxes* is every cell's box (all of them: a tag avoids covering any cell), *sizes* the ``(width, height)`` in image units of
    each tag to place, *frame* the image's ``(width, height)``, *first* the labels placed first and always kept, *gap* the room
    between a cell and its tag. A label of *sizes* missing from the answer gave way."""
    keep = [int(v) for v in dict.fromkeys(first) if int(v) in sizes]
    order = keep + [int(v) for v in sorted(sizes) if int(v) not in keep]
    placed: dict[int, tuple[float, float]] = {}
    taken: list[Box] = []
    for label in order:
        box, size = boxes.get(label), sizes[label]
        if box is None:
            continue
        free: tuple[float, float, float] | None = None              # (covered, x, y): the best spot over no other tag
        least: tuple[float, float, float] | None = None             # the best spot at all
        for where in TAG_SPOTS:
            x, y = _inside(*_spot(where, box, size, gap), size, frame)
            tag = (y, x, y + size[1], x + size[0])
            covered = sum(_overlap(tag, other) for k, other in boxes.items() if k != label)
            if least is None or covered < least[0]:
                least = (covered, x, y)
            if any(_overlap(tag, other) for other in taken):
                continue
            if free is None or covered < free[0]:
                free = (covered, x, y)
            if covered == 0:
                break
        if label in keep:
            chosen = free if free is not None else least
        elif free is not None and free[0] == 0:
            chosen = free
        else:
            continue                                                # gives way: it would cover another tag or another cell
        placed[label] = (chosen[1], chosen[2])
        taken.append((chosen[2], chosen[1], chosen[2] + size[1], chosen[1] + size[0]))
    return placed
