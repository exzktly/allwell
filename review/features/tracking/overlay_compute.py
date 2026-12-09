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
in screen pixels at any zoom (``editor_overlay_items.DashedOutline``); :func:`lost_outline` is the same outline as one solid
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
