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

import pipeline.flatfield as ffc
from util.acquisition_record import effective_z_step
from util.z_words import plane_list

#: The thinnest a strip is drawn, in screen pixels, before Z is stretched (Q161).
MIN_STRIP_PX = 96

CUT = "cut"
MAX = "max"
#: ``(mode, the words the *Side views show* choice offers for it)``, in the order the choice lists them.
MODES = ((CUT, "Cut through the crosshair"), (MAX, "Max over the shown region"))

#: Printed (followed by the factor) when the Z step is not recorded and the pixel size is.
SPACING_UNKNOWN = "Z spacing unknown: planes drawn ×"
#: The same head when the Z step is recorded and the pixel size is not (a loose file that records only its step): the spacing is known and
#: printed beneath, so what stops the strip being drawn at true scale is the pixel size.
PIXEL_SIZE_UNKNOWN = "Pixel size unknown: planes drawn ×"
#: The head when neither is recorded.
BOTH_UNKNOWN = "Pixel size and Z spacing unknown: planes drawn ×"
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


def clamp_centre(width: int, height: int, zoom: float, centre: tuple[float, float]) -> tuple[float, float]:
    """*centre* held where ``visible_region`` can still centre on it at zoom *zoom*: no further than half the shown region from
    either edge. A drag that pans past the image's edge stops there, so dragging back moves the region at once rather than
    first paying back the distance dragged beyond the edge."""
    region = visible_region(width, height, zoom, (width / 2, height / 2))
    half_w, half_h = (region.x1 - region.x0) / 2, (region.y1 - region.y0) / 2
    return (max(half_w, min(width - half_w, float(centre[0]))), max(half_h, min(height - half_h, float(centre[1]))))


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


def cell_centre(labels: np.ndarray, nid: int) -> tuple[int, int] | None:
    """``(x, y)`` of cell *nid*: the mean of its voxels' (or, in a 2-D label image, pixels') coordinates, by the app's one rule for a
    cell's centroid (``pipeline.zstack_cells.cell_centroids_3d``). ``None`` when the cell has no pixel here."""
    # heavy: would load scipy
    from pipeline.zstack_cells import cell_centroids_3d

    stack = np.asarray(labels)
    _z, y, x = cell_centroids_3d(stack[None] if stack.ndim == 2 else stack, np.array([int(nid)]))[0]
    return None if np.isnan(x) else (int(round(x)), int(round(y)))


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


def recorded(value) -> bool:
    """Whether a size (micrometres per pixel or per plane) is recorded: a positive, finite number."""
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) and value > 0


def unknown_scale_head(um_per_px, um_per_plane) -> str:
    """The head a Z line starts with (the factor follows it) when Z cannot be drawn at true scale: it names what is not recorded,
    the pixel size, the Z spacing or both. ``""`` when both are recorded. The one rule for every surface that draws planes one
    pixel deep for want of a scale: the side views' strips, the cell browser's side tiles and the 3-D view."""
    px, plane = recorded(um_per_px), recorded(um_per_plane)
    if px and plane:
        return ""
    if not px and not plane:
        return BOTH_UNKNOWN
    return PIXEL_SIZE_UNKNOWN if plane else SPACING_UNKNOWN


def plane_aspect(um_per_px: float | None, um_per_plane: float | None, plane_gap: float = 1.0) -> float | None:
    """How many image pixels tall one stored plane is at true scale: ``um_per_plane * plane_gap / um_per_px``, where
    *plane_gap* is how many acquired planes lie between two stored ones (a file a converter cut). ``None`` when either size is
    not recorded."""
    if not (recorded(um_per_px) and recorded(um_per_plane)):
        return None
    return float(um_per_plane) * float(plane_gap) / float(um_per_px)


@dataclass(frozen=True)
class StretchPlan:
    """How a strip's planes are drawn. ``aspect`` is the drawn height of one plane in image pixels (stretch included),
    ``factor`` the whole-number stretch (1: none) and ``known`` whether the micrometre scale is recorded (the pixel size and the
    plane spacing both). ``um_per_plane`` is the spacing between two stored planes in micrometres, ``None`` when unknown; it can be
    known while the scale is not (a loose file that records its Z step and no pixel size), and is printed all the same."""

    aspect: float
    factor: int
    known: bool
    um_per_plane: float | None


def plan_stretch(depth: int, aspect: float | None, scale: float, um_per_plane: float | None = None) -> StretchPlan:
    """The stretch of a strip of *depth* planes, drawn with *scale* screen pixels to an image pixel. *aspect* is
    :func:`plane_aspect`; ``None`` (the scale is not recorded) takes one plane one image pixel tall as the thing to stretch, by
    the same rule, and says the spacing is unknown."""
    known = aspect is not None
    base = aspect if known else 1.0
    factor = z_stretch(depth * base * scale)
    return StretchPlan(base * factor, factor, known, um_per_plane)


def stretch_lines(plan: StretchPlan, um_per_px: float | None) -> list[str]:
    """The lines printed in the figure's corner about Z, for a plan of a field whose pixel size is *um_per_px*: ``Z stretched ×3``
    and ``true: 2.0 µm per plane``; ``Z at true scale`` and the same spacing when there is no stretch; and, when Z is not at true
    scale for want of a size, :func:`unknown_scale_head` and the factor: ``Z spacing unknown: planes drawn ×3``, ``Pixel size and Z
    spacing unknown: planes drawn ×3``, or ``Pixel size unknown: planes drawn ×3`` followed by the spacing when the step is recorded
    and the pixel size is not (the strip cannot be drawn at true scale without the pixel size, but the step is still a fact, and the
    head must not deny it)."""
    if not plan.known:
        head = f"{unknown_scale_head(um_per_px, plan.um_per_plane) or SPACING_UNKNOWN}{plan.factor}"
    else:
        head = f"Z stretched ×{plan.factor}" if plan.factor > 1 else TRUE_SCALE
    # a spacing of zero is no recorded spacing (``unknown_scale_head`` reads it so): never "true: 0 µm per plane"
    spacing = plan.um_per_plane is not None and plan.um_per_plane > 0
    return [head, f"true: {um_text(plan.um_per_plane)} µm per plane"] if spacing else [head]


def um_text(value: float) -> str:
    """A plane spacing in micrometres as a person reads it: three significant figures and at least one decimal, trailing zeros
    dropped (``2.0``, ``0.25``, ``0.125``, ``0.04``, ``12.5``). A fixed one decimal printed a 0.25 µm step as ``0.2`` and a
    0.04 µm step as ``0.0``, a spacing that reads as none on the very line that exists to state it (Q161). The one formatter for
    every µm-per-plane string: the side views here and the 3-D view (``view_3d.volume_compute.scale_line``)."""
    v = float(value)
    if not math.isfinite(v) or v <= 0:
        return f"{v:g}"
    decimals = min(4, max(1, 2 - math.floor(math.log10(v))))
    text = f"{v:.{decimals}f}".rstrip("0")
    return text + "0" if text.endswith(".") else text


def considered_pages(z_block: dict | None, held: tuple[int, ...]) -> tuple[int, ...]:
    """The pages of a member whose pages hold the acquisition planes *held* that the run averaged into its one Gaussian field:
    the planes the run's ``ZSpec`` considers (``ZSpec.planes``, read as ``mean`` reads them, so a whole-volume run's
    ``range_index`` and stride are the run's own), each found among *held*. Every page for a dataset with no Z handling. Raises
    ``ValueError`` for a range the member does not hold, as the run's own read does."""
    # heavy: would load tifffile
    from pipeline.zstack import ZSpec

    block = dict(z_block or {})
    if block.get("handling") is None:
        return tuple(range(len(held)))
    spec = ZSpec.from_block({**block, "handling": "mean"}).with_kept(held)
    return tuple(held.index(p) for p in spec.planes(len(held)))


def gaussian_field(stack: np.ndarray, pages: tuple[int, ...] | None = None) -> np.ndarray | None:
    """The one Gaussian flat-field of a channel's stack, as a whole-volume run builds it
    (``pipeline.zstack_volume._gaussian_fields``): estimated from the ``float32`` mean of the considered *pages* (every page when
    ``None``), so every plane is divided by the same field (Q209). The mean is summed one plane at a time into one ``float32``
    plane, the order and the type ``ndarray.mean(axis=0)`` of the run's ``float32`` stack sums in, so the field is the run's to
    the byte without a ``float32`` copy of the whole stack."""
    pages = tuple(range(stack.shape[0])) if pages is None else tuple(pages)
    if not pages:
        return None
    acc = np.array(stack[pages[0]], dtype=np.float32)
    for k in pages[1:]:
        acc += np.asarray(stack[k], dtype=np.float32)
    np.true_divide(acc, len(pages), out=acc, casting="unsafe")
    return ffc.estimate_gaussian_flatfield(acc)


def stack_gaussian_field(stack: np.ndarray, held: tuple[int, ...], z_block: dict | None) -> np.ndarray | None:
    """The one Gaussian flat-field a whole-volume run divides every plane of *stack* by (Q209): :func:`gaussian_field` over the
    :func:`considered_pages` of a member whose pages hold the acquisition planes *held*. The one place a stack's field is made
    from a member's pages, for the side views (``review_image.collect``) and the Cell Browser's strips
    (``cell_browser._tiles_load``). Raises ``ValueError`` when the run's range names a plane the member does not hold: no field
    of the run's can be made from it, and the caller says so and divides nothing."""
    return gaussian_field(stack, considered_pages(z_block, tuple(held)))


def flatfielded(stack: np.ndarray, field: np.ndarray | None, estimate: bool = False,
                pages: tuple[int, ...] | None = None) -> np.ndarray:
    """*stack* (``ZYX``) with the flat-field divided out of every plane, as the XY image does on the flat-field Stage
    (``pipeline.flatfield.apply_flatfield``): by *field* when there is one; when *estimate*, by the one Gaussian field of the
    stack itself (:func:`gaussian_field` over *pages*, the run's rule for a whole volume, Q209); and not at all (the stack as
    given) otherwise. A field of another shape leaves a plane as it was, which ``apply_flatfield`` warns of."""
    if field is None and estimate:
        field = gaussian_field(stack, pages)
    if field is None:
        return stack
    out = np.empty(stack.shape, np.float32)
    for k in range(stack.shape[0]):
        out[k] = ffc.apply_flatfield(np.asarray(stack[k], dtype=np.float32), field)
    return out


# ── the words ────────────────────────────────────────────────────────────────────────────────────────────────────

def status_line(cuts: SideCuts) -> str:
    """The status line under the page while side views are on. The ranges count from 1 and include both ends (columns 0 to 47
    are ``x 1–48``), as a person counts pixels."""
    if cuts.mode == MAX:
        r = cuts.region
        return f"Side views show the brightest value over x {r.x0 + 1:,}–{r.x1:,}, y {r.y0 + 1:,}–{r.y1:,}."
    return (f"Side views cut through x {cuts.x + 1:,}, y {cuts.y + 1:,}. "
            "Click the image to move the cut; , and . change the plane.")


# ── the strip area's missing states (Q180) ───────────────────────────────────────────────────────────────────────

#: Said on the figure and the status line when the strips are the raw planes while the Stage asks for the corrected image.
RAW_STRIPS = "Strips show the raw planes: this run kept no corrected stack."
#: The same, when the run did keep a corrected stack but of the planes it measured only (a Z range or a stride), so it cannot be
#: cut beside every plane the raw member holds.
RAW_STRIPS_MEASURED = "Strips show the raw planes: this run's corrected stack holds only the planes it measured."
#: Said on the figure when a whole-volume run's cell outlines cannot be placed on the stack's planes (no plane of the label stack
#: can be matched to one of the image's), so the strips are drawn with no outlines rather than with outlines on the wrong planes.
LABELS_UNPLACED = "No cell outlines: the label stack's planes could not be matched to this stack's."
READING = "Reading the stack…"
UNREADABLE = "This field's stack could not be read."
MISMATCH = "The stack does not match the image shown."


def raw_strips_note(raw_note: bool, partial: bool) -> str:
    """The note for strips that are the raw planes while the Stage asks for the corrected image (*raw_note*): :data:`RAW_STRIPS_MEASURED`
    when the run kept a corrected stack of fewer planes (*partial*), else :data:`RAW_STRIPS`; ``""`` when *raw_note* is false."""
    if not raw_note:
        return ""
    return RAW_STRIPS_MEASURED if partial else RAW_STRIPS


def notes(*parts: str) -> str:
    """The figure's note lines, those that say something, one to a line."""
    return "\n".join(part for part in parts if part)


def uneven_plane_list(kept) -> str:
    """The planes a person reads (``planes 3, 5, 8``) of a dataset cut to planes *kept* (0-based acquisition indices) that are not evenly
    spaced, ``""`` when one spacing describes them (or none was cut). The evenness is ``util.acquisition_record.effective_z_step``'s,
    the rule a whole-volume run's Z step uses. The one place the rule is applied for every viewer that cuts a stack: the side views'
    sentence below and the 3-D view's refusal both name what this returns."""
    # heavy: would load tifffile
    from pipeline.zstack import plane_number

    if not kept or len(kept) < 2:
        return ""
    step, _reason = effective_z_step(1.0, kept)
    return "" if step is not None else plane_list(plane_number(i) for i in kept)


def uneven_planes(kept) -> str:
    """``Side views need evenly spaced planes; this dataset keeps planes 3, 5, 8.`` for a dataset cut to planes *kept* that are not evenly
    spaced, ``""`` when one spacing describes them (or none was cut)."""
    planes = uneven_plane_list(kept)
    return f"Side views need evenly spaced planes; this dataset keeps {planes}." if planes else ""


def plane_readout(plane_number: int) -> str:
    """The corner's plane line: ``plane 6``."""
    return f"plane {plane_number}"


def readout(x: int, y: int, plane_number: int | None) -> list[str]:
    """The corner's position lines: ``x 1,204 · y 688`` and ``plane 6`` (none when no plane is shown). *x* and *y* are 0-based
    pixel indices and are printed counting from 1, as :func:`status_line` counts them in both of its modes."""
    lines = [f"x {x + 1:,} · y {y + 1:,}"]
    if plane_number is not None:
        lines.append(plane_readout(plane_number))
    return lines
