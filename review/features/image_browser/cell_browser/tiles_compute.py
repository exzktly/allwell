"""What a Cell Browser tile is made of, in numpy: the rule that paints a composite, the planes of a strip, a side view.

The *Tiles show* choice (``cell_browser.tile_mode``) gives a cell one of three pictures:

* ``centre`` — the cell's centre plane, cut to the cell (today's tile; :func:`paint` is the one rule that paints it);
* ``planes`` — a **strip**: one square for each plane the cell occupies plus one either side, in acquisition order, with a
  plane the cell skips between two it occupies shown as ``skipped`` (:func:`strip_kinds`, :func:`planes_strip_rgb`);
* ``side`` — the XY crop above the XZ cut through the cell's centroid, Z stretched by the shared rule
  (:func:`side_view_rgb`, ``review.domain.side_views``).

Qt-free and ctx-free: the loader's daemon thread calls it, and the tests call it on arrays.

**One window for the whole strip.** A square is painted by the rule a centre tile is (a shared per-channel window, else the
1st to 99th percentile of the crop, ``review.data.cell_crop.display_window``), but the crop a strip's channel is windowed on is
*every square of the strip together*, not each square alone: a plane the cell hardly reaches would otherwise be stretched to
the same brightness as its brightest plane and the strip would not show where the signal is.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import NamedTuple

import numpy as np

from review.data.cell_crop import display_window, normalise, outline
from review.domain import side_views as sv
from widgets.lut_cmaps import resolve_channel_tint

#: What *Tiles show* offers: the cell's centre plane (the default), a strip of its planes, a side view.
CENTRE, PLANES, SIDE = "centre", "planes", "side"
TILE_MODES = (CENTRE, PLANES, SIDE)

#: The kinds of square of a strip: the cell has pixels on the plane; the plane lies just outside the cell's planes (one
#: either side); the plane lies between two the cell occupies and the mask has no pixel of it there.
OCCUPIED, FLANK, SKIPPED = "occupied", "flank", "skipped"

#: The colour of the cell's outline on a tile (the Centre tile's, unchanged).
OUTLINE_RGB = (255, 255, 0)


# ── the painting rule every tile shares ──────────────────────────────────────────────────────────────────────────────

class Layer(NamedTuple):
    """One channel's contribution to a composite: its crop, the ``(lo, hi)`` window it is scaled by and its additive tint."""

    crop: np.ndarray
    window: tuple[float, float]
    tint: tuple


def paint(shape: tuple[int, int], layers: list[Layer]) -> np.ndarray:
    """The ``uint8`` RGB composite of *layers* over a black *shape* (height, width): each crop scaled to 0..1 by its window,
    multiplied by its tint and the channels combined by their per-pixel maximum. The rule the Centre plane tile has always used,
    now the one every tile is painted by."""
    rgb = np.zeros((shape[0], shape[1], 3), dtype=np.float32)
    for layer in layers:
        rgb = np.maximum(rgb, normalise(layer.crop, layer.window)[..., None] * np.asarray(layer.tint, dtype=np.float32))
    return (np.clip(rgb, 0.0, 1.0) * 255.0).astype(np.uint8)


def widen_extents(extents: dict | None, key: str, pixels: np.ndarray) -> None:
    """Widen *extents* (``{channel_lower: (lo, hi)}``, in place) to the least and greatest finite value of *pixels*: what the
    Brightness page's slider spans. A channel with no finite pixel leaves it alone."""
    if extents is None:
        return
    finite = np.asarray(pixels, dtype=np.float64)
    finite = finite[np.isfinite(finite)]
    if finite.size:
        old = extents.get(key)
        lo, hi = float(finite.min()), float(finite.max())
        extents[key] = (lo, hi) if old is None else (min(old[0], lo), max(old[1], hi))


def burn_outline(rgb: np.ndarray, mask_crop: np.ndarray | None, nucleus_id: int) -> np.ndarray:
    """*rgb* with the one-pixel outline of cell *nucleus_id* in *mask_crop* drawn on it (in place; returned). ``None`` draws nothing."""
    if mask_crop is not None:
        rgb[outline(mask_crop, nucleus_id)] = OUTLINE_RGB
    return rgb


# ── a strip ─────────────────────────────────────────────────────────────────────────────────────────────────────────

def strip_planes(occupied: list[int], depth: int) -> list[int]:
    """The planes of a strip: every plane from one below the cell's first occupied plane to one above its last, clamped to the
    *depth* planes of the field, in order. A plane between two occupied ones that the cell skips is **in** the strip (it is what
    the strip exists to show), as are one flank plane either side. No occupied plane gives no strip."""
    if not occupied or depth < 1:
        return []
    return list(range(max(0, min(occupied) - 1), min(depth - 1, max(occupied) + 1) + 1))


def strip_kinds(occupied: list[int], depth: int) -> list[tuple[int, str]]:
    """``[(plane, kind)]`` of :func:`strip_planes`: :data:`OCCUPIED` for a plane the cell is on, :data:`SKIPPED` for one between
    the first and last it is on that it is not, :data:`FLANK` for the one either side of those."""
    here = set(occupied)
    first, last = (min(here), max(here)) if here else (0, -1)
    return [(p, OCCUPIED if p in here else SKIPPED if first < p < last else FLANK) for p in strip_planes(occupied, depth)]


def window_over(volume: np.ndarray, bounds: tuple | None) -> tuple[float, float]:
    """The ``(lo, hi)`` window a channel is shown with: its shared bounds, else the 1st to 99th percentile of *volume*."""
    return display_window(volume, bounds)[0]


def planes_strip_rgb(volumes: list[np.ndarray | None], channels: list[str], lut_by_channel: dict, tint_by_channel: dict,
                     label_crops: list[np.ndarray | None], nucleus_id: int, show_boundaries: bool,
                     extents: dict | None = None) -> list[np.ndarray] | None:
    """The composite of each square of a strip.

    *volumes* is one entry per shown channel: its crops of the strip's planes, ``(squares, height, width)``, or ``None`` for a
    channel that could not be read. *label_crops* is each square's label image inside the same box (``None`` for a square the
    outline is not drawn on: a flank or a skipped plane, where the cell has no pixel). Each channel is windowed once over all of
    its squares (this module's docstring), tinted by ``resolve_channel_tint`` and combined by :func:`paint`. ``None`` when no
    channel could be painted."""
    squares = len(label_crops)
    layers_by_square: list[list[Layer]] = [[] for _ in range(squares)]
    painted = False
    for i, volume in enumerate(volumes):
        if volume is None:
            continue
        key = str(channels[i]).strip().lower()
        widen_extents(extents, key, volume)
        window = window_over(volume, lut_by_channel.get(key))
        tint = resolve_channel_tint(channels[i], i, tint_by_channel)
        for s in range(squares):
            layers_by_square[s].append(Layer(volume[s], window, tint))
        painted = True
    if not painted:
        return None
    shape = volumes_shape(volumes)
    out = []
    for s in range(squares):
        rgb = paint(shape, layers_by_square[s])
        out.append(burn_outline(rgb, label_crops[s], nucleus_id) if show_boundaries else rgb)
    return out


def volumes_shape(volumes: list[np.ndarray | None]) -> tuple[int, int]:
    """The ``(height, width)`` of the first channel volume that was read."""
    for volume in volumes:
        if volume is not None:
            return int(volume.shape[1]), int(volume.shape[2])
    return 0, 0


@dataclass(frozen=True)
class StripSquare:
    """One square of a strip: its picture, the plane **number** it is (the acquisition's, from 1), its kind and whether it is the
    cell's centre plane (the plane the Centre plane tile shows)."""

    rgb: np.ndarray
    number: int
    kind: str
    centre: bool
    #: How many planes the acquisition had (for the tooltip), ``None`` when the record does not say.
    total: int | None = None


@dataclass(frozen=True)
class StripTile:
    """A strip tile: the header line over the cell and its squares in acquisition order."""

    header: str
    squares: tuple[StripSquare, ...]


def fov_word(fov) -> str:
    """The field as a header writes it: ``f3`` for ``F003`` or ``003``; a field name that is not a number is written as it is."""
    text = str(fov).strip()
    digits = text.lstrip("Ff")
    return f"f{int(digits)}" if digits.isdigit() else text


def strip_header(well: str, fov, nucleus_id: int, first: int, last: int) -> str:
    """``C04 · f3 · cell 1,482 · planes 3–9``: the planes are the strip's first and last plane **numbers**."""
    return f"{well} · {fov_word(fov)} · cell {int(nucleus_id):,} · planes {first}–{last}"


# ── a side view ─────────────────────────────────────────────────────────────────────────────────────────────────────

@dataclass(frozen=True)
class SideTile:
    """A side-view tile: the XY crop, the XZ cut under it (Z already stretched, so its rows are image pixels) and the stretch
    that was applied, with the lines the figure prints about it (``review.domain.side_views.stretch_lines``)."""

    xy: np.ndarray
    xz: np.ndarray
    plan: sv.StretchPlan
    lines: tuple[str, ...]


def whole_rows(plan: sv.StretchPlan) -> sv.StretchPlan:
    """*plan* with its whole-number stretch raised, when it has to be, until one plane is drawn at least one image row tall.

    A tile's strip is drawn row by row (:func:`stretch_rows`, nearest), so a plane less than one row tall would be skipped: a deep
    stack of thin planes under a small cell box (60 planes of 0.2 µm at 0.65 µm a pixel, ``plan_stretch`` asking only that the
    strip reach ``MIN_STRIP_PX`` on screen) drew 56 of its 60 planes and repeated the last, under a ``×3`` that was not the
    ratio drawn. Raising the factor keeps every plane and keeps the printed factor the one the rows were drawn at. A plan with no
    recorded scale already draws a plane at least one row tall."""
    if plan.aspect >= 1.0 or plan.factor < 1:
        return plan
    true_aspect = plan.aspect / plan.factor
    factor = max(plan.factor, int(math.ceil(1.0 / true_aspect - 1e-9)))
    return sv.StretchPlan(true_aspect * factor, factor, plan.known, plan.um_per_plane)


def stretch_rows(cut: np.ndarray, aspect: float) -> np.ndarray:
    """*cut* (planes down) with each plane repeated to *aspect* image pixels tall (nearest), so its rows are image pixels."""
    depth = cut.shape[0]
    height = max(depth, int(round(depth * aspect)))
    return cut[np.minimum((np.arange(height) / aspect).astype(int), depth - 1)]


def side_view_rgb(volumes: list[np.ndarray | None], channels: list[str], lut_by_channel: dict, tint_by_channel: dict,
                  labels: np.ndarray, nucleus_id: int, centre: int, aspect: float | None, um_per_plane: float | None,
                  um_per_px: float | None, scale: float, show_boundaries: bool, extents: dict | None = None) -> SideTile | None:
    """The side-view tile of a cell: its crop at plane *centre* over the XZ cut through the cell's centroid.

    *volumes* are the channels' crops of **every** plane of the field, ``(planes, height, width)`` (``None`` for a channel that
    could not be read); *labels* is the label volume inside the same box. The cut is :func:`review.domain.side_views.side_cuts`
    in ``cut`` mode at the cell's centroid (``cell_centre``, the rule the app's one centroid is), over the whole box, and Z is
    drawn at true aspect and stretched by :func:`review.domain.side_views.plan_stretch` for *scale*, the screen pixels one
    image pixel of the tile is drawn at. ``None`` when no channel could be painted or the cell has no pixel in *labels*."""
    point = sv.cell_centre(labels, nucleus_id)
    shape = next(((int(v.shape[1]), int(v.shape[2])) for v in volumes if v is not None), None)
    if point is None or shape is None:
        return None
    height, width = shape
    layers_xy: list[Layer] = []
    layers_xz: list[Layer] = []
    plan = whole_rows(sv.plan_stretch(labels.shape[0], aspect, scale, um_per_plane))
    cuts = None
    for i, volume in enumerate(volumes):
        if volume is None:
            continue
        key = str(channels[i]).strip().lower()
        widen_extents(extents, key, volume)
        window = window_over(volume, lut_by_channel.get(key))
        tint = resolve_channel_tint(channels[i], i, tint_by_channel)
        cuts = sv.side_cuts(volume, point[0], point[1], sv.whole(width, height), sv.CUT, labels)
        layers_xy.append(Layer(volume[centre], window, tint))
        layers_xz.append(Layer(stretch_rows(cuts.xz, plan.aspect), window, tint))
    if cuts is None:
        return None
    xy = paint((height, width), layers_xy)
    xz_labels = stretch_rows(cuts.xz_labels, plan.aspect)
    xz = paint(xz_labels.shape, layers_xz)
    if show_boundaries:
        burn_outline(xy, labels[centre], nucleus_id)
        burn_outline(xz, xz_labels, nucleus_id)
    return SideTile(xy, xz, plan, tuple(sv.stretch_lines(plan, um_per_px)))


def shared_stretch(tiles: list[tuple[str, ...]]) -> tuple[str, ...]:
    """The stretch lines every tile of a page shares, or ``()`` when there is no tile or they differ (each tile then prints its own
    ``×N``)."""
    distinct = set(tiles)
    return next(iter(distinct)) if len(distinct) == 1 else ()
