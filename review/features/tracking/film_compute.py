"""What the track viewer works out before it draws anything: which frames a track has, how big one window is, which
pixels of it came from the image, and the single display range of the whole track.

Qt-free, and it reads no file. The viewer (``viewer_view``) and its loader (``_film_load``) call these with numbers and
arrays; every sentence the viewer writes about a track's life (:func:`facts_text`) is built here too, so a test can
state it without a window.

Two choices are made here and nowhere else, because each is what the viewer is for. **One window for the whole track**:
every frame is cut to the same square, sized from the track's largest cell and centred on the cell's own centroid in
*image* coordinates, so the cell stays still and its surroundings move (:func:`window_side`, :func:`centred_crop`). The
drift-corrected positions are not used: they are shifted off the image. **One display range for the whole track**: the
1st to 99.9th percentile of every valid pixel of every loaded frame together (:func:`track_window`), so a cell that
becomes brighter looks brighter. A cell longer than twice its equivalent diameter is cut by the window; that is the
price of a window that does not change size.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
import pandas as pd

from review.data.cell_crop import CELL_PAD_PX
from util.timepoint import hours_label

#: The lengths a scale bar is drawn at, in micrometres, from which the largest one that fits is chosen.
SCALE_BAR_UM = (1, 2, 5, 10, 20, 50, 100, 200, 500, 1000)


@dataclass(frozen=True)
class Frame:
    """One timepoint of a track: the cell's address and where it is in the image."""

    fov: str
    timepoint: str
    index: int
    nucleus_id: int
    centre_rc: tuple[float, float]
    area_px: float


def track_frames(cells, track_id: int, well_timepoints) -> list[Frame | None]:
    """One entry for every timepoint of the well from the track's first to its last, inclusive, in order.

    A :class:`Frame` where the track has a cell and ``None`` where it has none, which arises only when a correction
    linked across a missing timepoint. *cells* is the collected per-cell table (``collect.WellData.cells``); the
    centre of a frame is the cell's ``shape_centroid_row`` and ``shape_centroid_col``, image coordinates. The viewer
    needs the timepoint of a ``None`` entry, so it reads ``well_timepoints[first_index + i]`` beside the list.
    """
    rows = cells[cells["track_id"] == track_id]
    if not len(rows):
        return []
    by_index: dict[int, object] = {}
    for row in rows.sort_values("index").itertuples(index=False):
        by_index.setdefault(int(row.index), row)
    first, last = min(by_index), max(by_index)
    out: list[Frame | None] = []
    for i in range(first, last + 1):
        row = by_index.get(i)
        if row is None:
            out.append(None)
            continue
        out.append(Frame(
            fov=str(row.fov), timepoint=str(well_timepoints[i]), index=i, nucleus_id=int(row.nucleus_id),
            centre_rc=(float(row.shape_centroid_row), float(row.shape_centroid_col)),
            area_px=float(row.area_px)))
    return out


@dataclass(frozen=True)
class Relatives:
    """The tracks a track is joined to by the table: its parent's id (or ``None``) and its daughters', ascending."""

    parent: int | None
    daughters: tuple[int, ...]

    def __bool__(self) -> bool:
        return self.parent is not None or bool(self.daughters)


def relatives(table, track_id: int) -> Relatives:
    """The parent and the daughters of *track_id* as the per-track *table* says (``parent_track_id``), and nothing else.

    After a deletion a track can have a parent and one sibling, or daughters that are no longer its daughters; this
    reports what the table holds. A table without the column, or without the track, has no relatives.
    """
    if table is None or "parent_track_id" not in table.columns:
        return Relatives(None, ())
    track_id = int(track_id)
    ids, parents = table["track_id"], table["parent_track_id"]
    mine = parents[ids == track_id]
    parent = int(mine.iloc[0]) if len(mine) and not pd.isna(mine.iloc[0]) else None
    daughters = sorted(int(t) for t in ids[parents.notna() & (parents == track_id)])
    return Relatives(parent, tuple(daughters))


def window_side(max_area_px: float, pad: int = CELL_PAD_PX) -> int:
    """The side of the square every frame of a track is cut to, odd so there is a centre pixel.

    ``2 * ceil(sqrt(4 * max_area_px / pi)) + 2 * pad + 1``: twice the equivalent diameter of the track's largest
    cell, plus *pad* on each side. It comes from the cells' areas, which are in memory before any image is read.
    """
    area = float(max_area_px)
    area = area if math.isfinite(area) and area > 0 else 0.0
    return 2 * math.ceil(math.sqrt(4.0 * area / math.pi)) + 2 * int(pad) + 1


def _overlap(shape, centre_rc, side: int) -> tuple[tuple[slice, slice], tuple[slice, slice]] | None:
    """``(window slices, image slices)`` of the part of the window that lies on the image, or ``None``."""
    half = side // 2
    r0, c0 = int(round(centre_rc[0])) - half, int(round(centre_rc[1])) - half
    rows, cols = shape[:2]
    ir0, ir1 = max(r0, 0), min(r0 + side, rows)
    ic0, ic1 = max(c0, 0), min(c0 + side, cols)
    if ir0 >= ir1 or ic0 >= ic1:
        return None
    return (slice(ir0 - r0, ir1 - r0), slice(ic0 - c0, ic1 - c0)), (slice(ir0, ir1), slice(ic0, ic1))


def centred_crop(image, centre_rc, side: int, fill=0) -> np.ndarray:
    """A ``side`` by ``side`` array whose pixel ``[side // 2, side // 2]`` is the image pixel at
    ``(round(row), round(col))``, with *fill* wherever the window leaves the image. The cell is never shifted to fit."""
    image = np.asarray(image)
    out = np.full((side, side), fill, dtype=image.dtype)
    both = _overlap(image.shape, centre_rc, side)
    if both is not None:
        window, source = both
        out[window] = image[source]
    return out


def valid_mask(shape, centre_rc, side: int) -> np.ndarray:
    """Which pixels of the window came from the image (``True``) and which are fill."""
    out = np.zeros((side, side), dtype=bool)
    both = _overlap(shape, centre_rc, side)
    if both is not None:
        out[both[0]] = True
    return out


def track_window(crops, valids, lo: float = 1.0, hi: float = 99.9) -> tuple[float, float] | None:
    """The *lo*th and *hi*th percentiles of every valid pixel of every loaded frame together, or ``None`` when nothing
    is loaded. An entry that is ``None`` (a frame with no image) is left out."""
    parts = []
    for crop, valid in zip(crops, valids):
        if crop is None or valid is None:
            continue
        pixels = np.asarray(crop, dtype="float64")[np.asarray(valid, dtype=bool)]
        parts.append(pixels[np.isfinite(pixels)])
    pixels = np.concatenate(parts) if parts else np.empty(0)
    if not pixels.size:
        return None
    # A display range of one track's own pixels, not a statistic over a group: entitled in tests/test_tracking_well_is_the_unit.py.
    low, high = np.percentile(pixels, [lo, hi])
    return float(low), float(high)


#: The largest side a frame is drawn at before its outline is put on it (:func:`draw_size`), so a frame shown on a very
#: large, dense screen costs a bounded picture; the screen smooths it up from there.
MAX_DRAW_SIDE = 2048
#: How far the dark halo under a link-state outline reaches past the outline on each side, in the pixels the picture is
#: drawn at (:func:`outline_and_halo`); the picture is drawn at the size it is shown, so this is one display pixel.
HALO_REACH = 1


def draw_size(side: int, display_px: float) -> int:
    """The side, in pixels, to draw a *side*-pixel window at when it is shown *display_px* device pixels across: that
    size, so the picture reaches the screen one pixel to one pixel and the screen's smoothing never spreads a one-pixel
    line over two; never smaller than the window, and at most :data:`MAX_DRAW_SIDE`."""
    side = max(int(side), 1)
    return max(side, min(MAX_DRAW_SIDE, int(round(float(display_px)))))


def _axis(n: int, size: int) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """For each of the *size* output positions of one axis of *n* source pixels: the source pixel below, the one above,
    and the weight of the one above, with pixel centres aligned (output centre ``(i + 0.5) * n / size - 0.5``)."""
    pos = np.clip((np.arange(size) + 0.5) * n / size - 0.5, 0.0, n - 1)
    lo = np.floor(pos).astype(np.intp)
    return lo, np.minimum(lo + 1, n - 1), (pos - lo).astype(np.float32)


def enlarge(values, size: int) -> np.ndarray:
    """*values* (2-D, square) resampled to *size* by *size* by bilinear interpolation, as the screen smooths an enlarged
    picture; the array itself (as float32) when it is that size already."""
    a = np.asarray(values, dtype=np.float32)
    if a.ndim != 2 or not a.size or a.shape == (size, size):
        return a
    r0, r1, fr = _axis(a.shape[0], size)
    rows = a[r0] * (1.0 - fr)[:, None] + a[r1] * fr[:, None]
    c0, c1, fc = _axis(a.shape[1], size)
    return rows[:, c0] * (1.0 - fc)[None, :] + rows[:, c1] * fc[None, :]


def outline_and_halo(edge, size: int, halo: int = HALO_REACH) -> tuple[np.ndarray, np.ndarray]:
    """``(outline, halo)`` at *size* by *size*: the one-window-pixel boundary *edge* (bool, square) enlarged as solid
    blocks (each output pixel takes the window pixel it lies in), and the pixels within *halo* pixels of it in any of
    the eight directions that are not on it: a ring *halo* wide on both sides of the outline, inside the cell and outside
    it, which the viewer fills with a dark ink beneath the outline so a grey outline reads on a bright cell."""
    line = np.asarray(edge, dtype=bool)
    if line.ndim == 2 and line.size and line.shape != (size, size):
        rows = np.minimum((np.arange(size) * line.shape[0]) // size, line.shape[0] - 1)
        cols = np.minimum((np.arange(size) * line.shape[1]) // size, line.shape[1] - 1)
        line = line[rows][:, cols]
    reach = max(0, int(halo))
    if not reach or not line.any():
        return line, np.zeros_like(line)
    padded = np.pad(line, reach)
    grown = np.zeros_like(line)
    h, w = line.shape
    for dr in range(2 * reach + 1):
        for dc in range(2 * reach + 1):
            grown |= padded[dr:dr + h, dc:dc + w]
    return line, grown & ~line


def track_extent(crops, valids) -> tuple[float, float] | None:
    """The least and greatest valid pixel of every loaded frame together, or ``None`` when nothing is loaded: what the
    brightness slider's track spans (design tracker P3)."""
    lows, highs = [], []
    for crop, valid in zip(crops, valids):
        if crop is None or valid is None:
            continue
        pixels = np.asarray(crop, dtype="float64")[np.asarray(valid, dtype=bool)]
        pixels = pixels[np.isfinite(pixels)]
        if pixels.size:
            lows.append(float(pixels.min()))
            highs.append(float(pixels.max()))
    return (min(lows), max(highs)) if lows else None


def load_order(n: int, start: int, skip=()) -> list[int]:
    """The order frames are read in: *start*, then alternately later and earlier, ``start, start + 1, start - 1,
    start + 2, ...``, leaving out indices outside ``0..n-1`` and those in *skip* (a gap has nothing to read)."""
    skipped = set(skip)
    order = [start]
    for k in range(1, n + 1):
        order += [start + k, start - k]
    return [i for i in order if 0 <= i < n and i not in skipped]


def scale_bar(um_per_px: float | None, side_px: int) -> tuple[int, float] | None:
    """``(length in micrometres, length in image pixels)`` of the largest round bar that fits within a third of the
    window, or ``None`` without a pixel size or when no bar fits."""
    if not um_per_px or um_per_px <= 0 or side_px <= 0:
        return None
    best = None
    for um in SCALE_BAR_UM:
        if um / um_per_px <= side_px / 3.0:
            best = (um, um / um_per_px)
    return best


# ── What the viewer says about a track ────────────────────────────────────────────────────────────────────────


def time_text(index: int, hours) -> str:
    """A well timepoint as the viewer writes it: the interface's one spelling (``util.timepoint.hours_label``: ``1.5 h``, ``24 h``), or ``frame <index + 1>`` when the
    well has no clock."""
    if hours is None:
        return f"frame {index + 1}"
    return hours_label(float(hours[index]))


def start_phrase(start: str, first_index: int, parent_id, hours) -> str:
    """The first phrase of the facts line: ``First frame``, ``Born <t> from #<parent>``, ``After a gap at <t>`` or
    ``Appeared <t>``."""
    t = time_text(first_index, hours)
    if start == "first_frame":
        return "First frame"
    if start == "born":
        return f"Born {t} from #{int(parent_id)}"
    if start == "after_gap":
        return f"After a gap at {t}"
    return f"Appeared {t}"


def fate_phrase(fate: str, last_index: int, hours, n_timepoints: int) -> str:
    """The second phrase: ``divided <t>``, ``present at end``, ``before a gap at <t>``, ``left the field <t>`` or
    ``lost after <t>``. A gap is the timepoint after the track's last cell; the others name the last cell's own."""
    if fate == "present_at_end":
        return "present at end"
    if fate == "divided":
        return f"divided {time_text(last_index, hours)}"
    if fate == "before_gap":
        return f"before a gap at {time_text(min(last_index + 1, max(n_timepoints - 1, 0)), hours)}"
    if fate == "left_field":
        return f"left the field {time_text(last_index, hours)}"
    return f"lost after {time_text(last_index, hours)}"


def facts_text(*, start: str, fate: str, first_index: int, last_index: int, parent_id, n_frames: int,
               hours_per_frame, generation, hours, n_timepoints: int, corrected: bool) -> str:
    """``<start phrase> · <fate phrase> · <n> frames (<duration>) · generation <g>``, with `` · corrected`` appended
    when a cell of the track was edited. The duration is the frames times the interval, and is left out with its
    brackets when the movie has no interval."""
    frames = f"{n_frames} frames"
    if hours_per_frame:
        frames += f" ({hours_label(round(n_frames * float(hours_per_frame), 1))})"
    text = " · ".join([start_phrase(start, first_index, parent_id, hours),
                       fate_phrase(fate, last_index, hours, n_timepoints), frames, f"generation {int(generation)}"])
    return text + " · corrected" if corrected else text
