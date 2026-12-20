"""Side views: the XZ and YZ cuts of a field's stack, the rule that stretches Z, and the words printed with them.

A *side view* is a strip drawn under the XY image (XZ: the planes down, x across) and another to its right (YZ: y down, the
planes across), cut at a point the user chose. Two modes, which the page's *Side views show* choice names:

* ``cut`` (*Cut through the crosshair*): the row and the column through the crosshair, over the shown region's width and height.
* ``max`` (*Max over the shown region*): the brightest value along y (for XZ) or along x (for YZ) over the shown region, so a
  strip shows every cell in the region and not only the ones under the crosshair.

The strips cover the **shown region** of the XY image (what zoom has left on screen), so a strip's x scale is the image's.

Z is drawn at true micrometre aspect, and only when a true-scale strip would be thinner than :data:`MIN_STRIP_PX` on screen is
it stretched, by the smallest whole factor that brings it to that thickness (Q161). The factor and the true spacing are printed
on the figure (:func:`stretch_lines`), never left implicit: a stretched cell is taller than it is. A dataset whose Z step (or
pixel size) is not recorded is drawn with one plane one pixel wide and **says** so; it is never silently treated as true scale
(CLAUDE.md §7: a degraded picture must not read as a good one).

Pure numpy and strings: Qt-free and matplotlib-free, so the renderer, the headless report and the tests all call it.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

#: The thinnest a strip is drawn, in screen pixels, before Z is stretched (Q161).
MIN_STRIP_PX = 96

CUT = "cut"
MAX = "max"
#: ``(mode, the words the *Side views show* choice offers for it)``, in the order the choice lists them.
MODES = ((CUT, "Cut through the crosshair"), (MAX, "Max over the shown region"))

#: Printed when the Z step (or the pixel size it is compared with) is not recorded.
SPACING_UNKNOWN = "Z spacing unknown: one plane per pixel row"
#: Printed when the strips are at true scale.
TRUE_SCALE = "Z at true scale"
#: What the Controls sheet says on a phone, where the YZ strip has no room.
PHONE_NOTE = "Side view: XZ under the image (YZ needs a wider screen)"


@dataclass(frozen=True)
class Region:
    """The shown part of the XY image, in pixels, half-open: columns ``x0 <= x < x1``, rows ``y0 <= y < y1``."""

    x0: int
    x1: int
    y0: int
    y1: int

    @property
    def width(self) -> int:
        return self.x1 - self.x0

    @property
    def height(self) -> int:
        return self.y1 - self.y0


def whole(width: int, height: int) -> Region:
    """The region that is the whole image."""
    return Region(0, int(width), 0, int(height))


def visible_region(width: int, height: int, zoom: float, centre: tuple[float, float]) -> Region:
    """The part of a *width* x *height* image that zoom *zoom* leaves on screen when it is centred on *centre* ``(x, y)``,
    moved just far enough to stay inside the image. At a zoom of 1 or less it is the whole image."""
    zoom = max(1.0, float(zoom))
    w = max(1, min(width, int(round(width / zoom))))
    h = max(1, min(height, int(round(height / zoom))))
    x0 = int(round(centre[0] - w / 2))
    y0 = int(round(centre[1] - h / 2))
    x0 = max(0, min(width - w, x0))
    y0 = max(0, min(height - h, y0))
    return Region(x0, x0 + w, y0, y0 + h)


def clamp_point(x: float, y: float, width: int, height: int) -> tuple[int, int]:
    """The pixel ``(x, y)`` names, held inside a *width* x *height* image."""
    return max(0, min(width - 1, int(math.floor(x)))), max(0, min(height - 1, int(math.floor(y))))


@dataclass(frozen=True)
class SideCuts:
    """The strips of one field. ``xz`` is ``(planes, region width)``, ``yz`` is ``(region height, planes)`` (so that it sits
    beside the XY image with the same y scale). ``xz_labels`` / ``yz_labels`` are the same cuts of the 3-D label volume, or
    ``None`` when there is none (a dataset of one mask per image) or in ``max`` mode, where the labels of many cells would be
    merged into one picture that outlines no cell."""

    xz: np.ndarray
    yz: np.ndarray
    xz_labels: np.ndarray | None
    yz_labels: np.ndarray | None
    region: Region
    x: int
    y: int
    mode: str


def side_cuts(stack: np.ndarray, x: int, y: int, region: Region, mode: str, labels: np.ndarray | None = None) -> SideCuts:
    """The XZ and YZ strips of *stack* (``ZYX``) for the crosshair ``(x, y)`` over *region*, and the same cuts of *labels*
    (``ZYX``, same shape) in ``cut`` mode. The crosshair and the region are clamped into the image, so a stale click never
    indexes outside it."""
    if mode not in (CUT, MAX):
        raise ValueError(f"Unknown side-view mode {mode!r}.")
    if stack.ndim != 3:
        raise ValueError("A side view needs a ZYX stack.")
    _depth, height, width = stack.shape
    x, y = clamp_point(x, y, width, height)
    r = Region(max(0, min(width - 1, region.x0)), max(1, min(width, region.x1)),
               max(0, min(height - 1, region.y0)), max(1, min(height, region.y1)))
    if r.width < 1 or r.height < 1:
        r = whole(width, height)
    if mode == CUT:
        xz = stack[:, y, r.x0:r.x1]
        yz = stack[:, r.y0:r.y1, x].T
        xz_l = labels[:, y, r.x0:r.x1] if labels is not None else None
        yz_l = labels[:, r.y0:r.y1, x].T if labels is not None else None
    else:
        shown = stack[:, r.y0:r.y1, r.x0:r.x1]
        xz = shown.max(axis=1)
        yz = shown.max(axis=2).T
        xz_l = yz_l = None
    return SideCuts(xz, yz, xz_l, yz_l, r, x, y, mode)


def cell_centre(labels: np.ndarray, nid: int) -> tuple[int, int, int | None] | None:
    """``(x, y, plane)`` of cell *nid*: the centroid of its pixels in a 2-D label image (plane ``None``), or of its voxels in a
    ``ZYX`` stack (plane: the middle of the planes it occupies, rounded down). ``None`` when the cell has no pixel here."""
    hit = np.argwhere(np.asarray(labels) == int(nid))
    if hit.size == 0:
        return None
    if labels.ndim == 2:
        y, x = hit.mean(axis=0)
        return int(round(x)), int(round(y)), None
    planes = np.unique(hit[:, 0])
    _z, y, x = hit.mean(axis=0)
    return int(round(x)), int(round(y)), int(planes[(len(planes) - 1) // 2])


def boundaries(labels: np.ndarray, only: int | None = None) -> np.ndarray:
    """A boolean image: the pixels of a 2-D label image whose label differs from a 4-neighbour's (the page's own outline rule,
    ``renderer.draw_review_image``), the cell *only* alone when given."""
    lab = np.asarray(labels)
    if only is not None:
        lab = np.where(lab == int(only), lab, 0)
    padded = np.pad(lab, 1, mode="constant", constant_values=0)
    centre = padded[1:-1, 1:-1]
    return (centre > 0) & ((centre != padded[:-2, 1:-1]) | (centre != padded[2:, 1:-1])
                           | (centre != padded[1:-1, :-2]) | (centre != padded[1:-1, 2:]))


# ── the Z stretch (Q161) ─────────────────────────────────────────────────────────────────────────────────────────

def z_stretch(true_px: float, minimum: int = MIN_STRIP_PX) -> int:
    """The smallest whole factor that brings a strip whose true-scale thickness is *true_px* screen pixels to at least
    *minimum*; 1 when it is already that thick (a strip of exactly *minimum* is not stretched). A thickness that is not a
    positive number has no true scale to stretch from: 1."""
    if not (isinstance(true_px, (int, float)) and math.isfinite(true_px) and true_px > 0):
        return 1
    if true_px >= minimum:
        return 1
    return int(math.ceil(minimum / true_px))


def plane_aspect(um_per_px: float | None, um_per_plane: float | None, plane_gap: float = 1.0) -> float | None:
    """How many image pixels tall one stored plane is at true scale: ``um_per_plane * plane_gap / um_per_px``, where
    *plane_gap* is how many acquired planes lie between two stored ones (a file a converter cut). ``None`` when either size is
    not recorded."""
    for value in (um_per_px, um_per_plane):
        if not (isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) and value > 0):
            return None
    return float(um_per_plane) * float(plane_gap) / float(um_per_px)


@dataclass(frozen=True)
class StretchPlan:
    """How a strip's planes are drawn. ``aspect`` is the drawn height of one plane in image pixels (stretch included),
    ``factor`` the whole-number stretch (1: none) and ``known`` whether the micrometre scale is recorded. ``um_per_plane`` is
    the spacing between two stored planes in micrometres, ``None`` when unknown."""

    aspect: float
    factor: int
    known: bool
    um_per_plane: float | None


def plan_stretch(depth: int, aspect: float | None, scale: float, um_per_plane: float | None = None) -> StretchPlan:
    """The stretch of a strip of *depth* planes, drawn with *scale* screen pixels to an image pixel. *aspect* is
    :func:`plane_aspect`: ``None`` draws one plane one image pixel tall, unstretched and said to be unknown."""
    if aspect is None:
        return StretchPlan(1.0, 1, False, None)
    factor = z_stretch(depth * aspect * scale)
    return StretchPlan(aspect * factor, factor, True, um_per_plane)


def stretch_lines(plan: StretchPlan) -> list[str]:
    """The lines printed in the figure's corner about Z: ``Z stretched ×3`` and ``true: 2.0 µm per plane``; ``Z at true scale``
    and the same spacing when there is no stretch; the one sentence :data:`SPACING_UNKNOWN` when the scale is not recorded."""
    if not plan.known:
        return [SPACING_UNKNOWN]
    head = f"Z stretched ×{plan.factor}" if plan.factor > 1 else TRUE_SCALE
    return [head, f"true: {plan.um_per_plane:g} µm per plane"] if plan.um_per_plane is not None else [head]


# ── the words ────────────────────────────────────────────────────────────────────────────────────────────────────

def status_line(cuts: SideCuts) -> str:
    """The status line under the page while side views are on."""
    if cuts.mode == MAX:
        r = cuts.region
        return (f"Side views show the brightest value over x {r.x0:,}–{r.x1:,}, y {r.y0:,}–{r.y1:,}. "
                "Click the image to move the cut; , and . change the plane.")
    return (f"Side views cut through x {cuts.x:,}, y {cuts.y:,}. "
            "Click the image to move the cut; , and . change the plane.")


def readout(x: int, y: int, plane_number: int | None) -> list[str]:
    """The corner's position lines: ``x 1,204 · y 688`` and ``plane 6`` (none when no plane is shown)."""
    lines = [f"x {x:,} · y {y:,}"]
    if plane_number is not None:
        lines.append(f"plane {plane_number}")
    return lines
