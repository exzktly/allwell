"""What is inside each nanowell: label-free first, fluorescence when present.

Qt-free; numpy, scipy and scikit-image only. Phase contrast is always there and
is the primary readout (tracker §3.6). Every nanowell in a well is the same molded
shape, so the phase halo of its rim and the illumination inside it are nearly
identical from site to site; dividing each site by the well's template of an
empty nanowell leaves cells on a flat floor instead of beside a bright ring, which
is the main source of false cells along a rim.

**Nothing here needs an empty nanowell to exist** (tracker L1). A plate seeded at
twenty cells per nanowell has none, and every quantity that was once read from
"the empty ones" is read instead from the level the pixels *crowd around*
(:func:`modal_level`): cells sit in different places in different nanowells and
scatter on both sides of the floor's brightness, while the bare floor is one
tight level, so the densest window of values is the floor's for as long as bare
floor is the largest single population — it need not be the majority.

The order of work:

1. :func:`build_template` takes sub-pixel-aligned crops of the visible sites, each
   levelled by its own floor and surround (:func:`level_crops`), and forms the
   template pixel by pixel from the level the crops crowd around
   (:func:`modal_stack`); with too few crops it falls back to the well's earliest
   template and says so.
2. :func:`site_level` brings each site to the template's levels: a gain from its
   floor-to-surround contrast (its floor is its modal level), the median over its
   neighbours on the same tile (:func:`neighbourhood_median`), and an offset from
   its own surround; :func:`rim_suppress` divides every site's pixels by the
   template and sets everything outside the sites flat.
3. :func:`threshold_from_departures` and :func:`site_confluence` say what fraction
   of a site's interior holds cells, with no segmentation, from texture against the
   bare floor's own texture, measured over every site with the cells clipped away.
   The run reads every well against the template and threshold of a named empty
   reference well at the same timepoint (``pipeline.nanowell_reference``,
   ``nanowell_run._confluence_basis``); without one there is no confluence.
4. :func:`count_cells` keeps the cells a segmenter found whose centroid lies in an
   **owned** site's interior, so that a cell in the overlap of two tiles is counted
   once. The segmenter is passed in (production passes Cellpose's label-free path,
   :func:`cellpose_segmenter`), which keeps everything here testable without it.
5. :func:`area_estimate` stores a foreground-area count beside the segmented one and
   flags when they disagree: a clump segmented as one cell undercounts silently.
6. :func:`cell_table` is the per-cell record with the address and the well-frame
   position; :func:`site_fluorescence` the per-site intensity over the floor's
   background (:func:`site_floor_levels`); :func:`site_state` the per-site state of tracker §3.5, in which an
   empty site (a count of zero) and an occluded one (no count) cannot be confused.

Positions in micrometres are in the frame where pixel ``i`` covers
``[i, i + 1) * pixel_size`` (see ``nanowell_detect``).
"""

from __future__ import annotations

from collections import OrderedDict
from dataclasses import dataclass
import json
import math
import threading

import numpy as np

#: Cells sit inside the rim: a site's interior for counting and confluence is this share of its radius.
INTERIOR_FRACTION = 0.9
#: The rim-suppressed tile is written over this multiple of the site radius (the rim itself is divided out).
SUPPRESSION_RADIUS = 1.05
#: The share of a set of values the modal level is read over (:func:`modal_level`): the narrowest window holding
#: this share of them. Small enough that bare floor need only be the largest population, not the majority.
MODAL_SHARE = 0.25
#: Fewer usable crops than this and the earliest template is used instead.
MIN_TEMPLATE_SITES = 8
#: At most this many crops make a template, taken evenly through the well (memory: a crop of a 125 um nanowell at
#: 0.69 um per pixel is 247 px square, and every crop is held, sorted, at once).
TEMPLATE_MAX_CROPS = 400
#: Texture is called cell when it exceeds the bare floor's by this many robust standard deviations.
TEXTURE_SIGMAS = 5.0
#: The two counts disagree when they differ by more than this share of the larger, and by at least one cell.
COUNT_DISAGREEMENT = 0.3

#: A template is built to cover a site this much larger than nominal: the site fit accepts a radius up to 30 % off.
TEMPLATE_HEADROOM = 1.3
#: Where a site's two reference levels are read, as multiples of its radius: the floor inside this (cells aside, the
#: nanowell's bottom) and the surround beyond the other (the lattice between nanowells, which never holds cells).
FLOOR_RADIUS = 0.6
SURROUND_RADIUS = 1.2
#: The template's surround must differ from its floor by this share of the surround for an offset to be measurable
#: from a site's floor and surround: two equal levels fix a scale but say nothing about an offset.
MIN_LEVEL_CONTRAST = 0.05
#: The version of how a timepoint is measured: rim suppression, the template, the texture threshold, confluence and
#: counts. It is recorded on every grid record and in ``pipeline_info.json`` (``nanowell_task``), and reuse — an
#: incremental run's kept timepoints, a resume checkpoint, Merge Plates — refuses to mix two. Raise it whenever a change
#: here moves a measured number. 2: each site is brought to the template's levels before it is divided by it, and one
#: texture threshold is taken per timepoint. 3: every site is fitted, owned and measured at the plate's own nanowell
#: diameter, measured on the image (``nanowell_run._tile_diameter``; nanowell tracker F2-F4). 4: nothing is read from
#: empty nanowells (tracker L1): the template is each pixel's modal level over every crop, a site's floor is its modal
#: level, its gain is its floor-to-surround contrast over its same-tile neighbours and its offset comes from its own
#: surround (one offset per tile could not follow light added unevenly across a well), the texture threshold is the
#: floor's texture over every site with the cells clipped away, and the fluorescence background is each tile's
#: floor level. 5: a site's offset is the median of its same-tile neighbours' offsets, read from nanowells only, as
#: its gain already was (``nanowell_run._smoothed_offsets``): one misread surround moved one nanowell's floor alone.
#: 6: the ``levelled`` segmenter scale levels each nanowell by its modal floor (:func:`modal_level`), not its
#: interior's median, which in a nanowell more than half covered by cells is the cells' level; and the count's
#: input no longer carries the Cellpose normalisation earlier crop builds gave it, so their counts are not reused;
#: a crop no longer pastes the part of a neighbour's cell it saw (``_own_labels``), and Cellpose no longer drops a
#: mask filling a crop.
#: 7: confluence is read against the template and texture threshold of a named empty reference well at the same
#: timepoint (``pipeline.nanowell_reference``), and is undefined where there is none or it was not empty. Calibrated
#: from the well itself, a template and a threshold taken from nanowells that all hold cells are the cells' own
#: texture, and a nanowell half covered read as 1-3 % confluent.
#: 8: the rim-removed segmenter input is divided by the empty reference well's template at the same timepoint, where
#: it covers every nanowell of the tile, instead of the well's own (``nanowell_run._segmenter_rim``): on a loaded plate
#: the own template is built from nanowells that all hold cells, so dividing by it takes part of the cells away. Counts
#: on that input move; the reference's saved verdict also carries its false-count baseline.
#: 9: a site row records each fluorescence channel's background (``<channel>_background``), the level its numbers
#: are taken over, so Review takes the same level off the cells' mean intensity; and that level may be the empty
#: reference well's floor at the same timepoint (``fluor_background``) instead of the tile's own. Rows without the
#: column cannot have their cell fluorescence corrected, so they are measured again.
MEASURE_VERSION = 9
#: Below this a departure from the template is division noise, not texture (a flat noise-free tile has a spread of 0).
MIN_TEXTURE_THRESHOLD = 0.02
#: A timepoint's template whose floor-to-surround ratio (:func:`floor_ratio`) has moved by more than a factor of two
#: from the earliest timepoint's is flagged (tracker C12): the template has taken on the cells' colour, which happens
#: once cells, not bare floor, are what most crops show at most pixels (a confluent timepoint). Measured with the
#: least-textured-quarter template this replaced: a 1.6x exposure change 0.002; noise up to 0.15 at most 0.009; a
#: Gaussian defocus of 2.5 px (a fifth of the radius) 0.17 and of 4 px 0.41.
TEMPLATE_DRIFT_LIMIT = math.log(2.0)

EMPTY = "empty"
MEASURED = "measured"
OCCLUDED = "occluded"
CLIPPED = "clipped"
SOURCE_OWN = "own"
SOURCE_EARLIEST = "earliest"
SOURCE_OWN_SPARSE = "own_sparse"


# ── C1: the empty-nanowell template ──────────────────────────────────────────
def site_crops(image, pixel_size_um: float, centres_um, half: int) -> np.ndarray:
    """Square crops of *image* centred on each site to a fraction of a pixel; NaN off the image.

    ``crops[k]`` is ``(2 * half + 1)`` pixels on a side with the site's centre at the middle
    pixel, sampled bilinearly, so crops of different sites line up whatever sub-pixel position
    each had. Shape ``(n, 2 * half + 1, 2 * half + 1)``.
    """
    from scipy import ndimage

    image = np.asarray(image, dtype=np.float64)
    centres = np.asarray(centres_um, dtype=float).reshape(-1, 2)
    offsets = np.arange(-half, half + 1, dtype=float)
    out = np.empty((len(centres), 2 * half + 1, 2 * half + 1))
    for k, (x, y) in enumerate(centres):
        cx, cy = x / pixel_size_um - 0.5, y / pixel_size_um - 0.5
        ys = np.broadcast_to((cy + offsets)[:, None], out.shape[1:])
        xs = np.broadcast_to((cx + offsets)[None, :], out.shape[1:])
        out[k] = ndimage.map_coordinates(image, [ys, xs], order=1, mode="constant", cval=np.nan)
    return out


def template_half(site_radius_px: float) -> int:
    """The crop half-width to build a template with: it must reach every site :func:`rim_suppress` will see.

    The reach is ``SUPPRESSION_RADIUS`` times the radius, and fitted radii run up to ``TEMPLATE_HEADROOM``
    times nominal, so a template built at exactly the nominal reach rejects the first slightly large site.
    """
    return int(math.ceil(SUPPRESSION_RADIUS * TEMPLATE_HEADROOM * site_radius_px)) + 1


def owned_indices(owners, tile: str) -> set[int]:
    """The site indices *tile* owns, from ``OwnershipReport.owners`` (one tile name, or None for fused/unimaged, per site).

    Sites with owner None are in nobody's set and nothing counts them, so their count is absent, which
    :func:`site_state` reads as undefined. A fused site is given an owner before this is asked
    (``pipeline.nanowell_seams``): its holding tile, or a seam tile blended from the tiles that cover it.
    The indices are positions in the list the report was made from, so the geometries passed to
    :func:`count_cells` must carry the same indices (all sites of the well, not a per-tile renumbering).
    """
    return {i for i, owner in enumerate(owners) if owner == tile}


def fits_template(template: Template, geometries, *, radius: float = SUPPRESSION_RADIUS, pixel_size_um: float):
    """Split *geometries* into (those the template covers, those it does not): within its crop, and finite out to
    the site's reach.

    :func:`rim_suppress` refuses a site larger than the template, because leaving it flat would read
    as empty; a caller with a mixed list uses this to suppress what fits and to report the rest as
    unmeasured.
    """
    # Covered means every template pixel the site reaches is a number, not only that the crop is big enough: a NaN
    # the median kept beyond the interior made rim_suppress refuse, and so fail, the whole well (roll-up review X24).
    y, x = np.mgrid[-template.half:template.half + 1, -template.half:template.half + 1]
    holes = np.hypot(x, y)[~np.isfinite(template.array)]
    finite_within = float(holes.min()) if holes.size else math.inf
    fit, too_large = [], []
    for g in geometries:
        reach = radius * g.radius_um / pixel_size_um
        (fit if reach <= template.half and reach < finite_within else too_large).append(g)
    return fit, too_large


def _disk(half: int, radius: float) -> np.ndarray:
    y, x = np.mgrid[-half:half + 1, -half:half + 1]
    return np.hypot(x, y) <= radius


@dataclass(frozen=True)
class Template:
    array: np.ndarray                   # (2h+1, 2h+1), an empty nanowell, site-centred
    half: int
    source: str                         # SOURCE_OWN, SOURCE_EARLIEST or SOURCE_OWN_SPARSE
    n_sites: int                        # crops the template was taken over
    candidates: int                     # usable crops it was chosen from
    #: The texture threshold measured on the timepoint this template was built at. On the empty reference well's
    #: templates it is the cut every well's confluence there is read against (``pipeline.nanowell_reference``).
    #: ``None`` when none was measured.
    texture_cut: float | None
    used: tuple[int, ...] = ()          # which of the crops passed in it was taken over


def modal_level(values, share: float = MODAL_SHARE) -> float:
    """The level *values* crowd around: the median of the narrowest window holding *share* of them (a "shorth").

    A nanowell's bare floor is one tight level; cells add values on both sides of it, at different pixels in
    different nanowells. So the densest window sits on the floor for as long as bare floor is the largest single
    population — a median needs it to be the majority, which a nanowell holding twenty cells is not. Non-finite
    values are ignored; NaN when none is left. Ties (quantised camera counts) take the lowest window.
    """
    v = np.asarray(values, dtype=np.float64).ravel()
    v = np.sort(v[np.isfinite(v)])
    n = len(v)
    if n == 0:
        return math.nan
    m = max(int(math.ceil(share * n)), 1)
    if m >= n:
        return float(np.median(v))
    start = int(np.argmin(v[m - 1:] - v[:n - m + 1]))
    return float(np.median(v[start:start + m]))


def modal_stack(stack, share: float = MODAL_SHARE, *, min_values: int = 1) -> np.ndarray:
    """:func:`modal_level` at every pixel of a ``(n, h, w)`` stack, over the finite values there; NaN at a pixel with
    fewer than *min_values* of them."""
    stack = np.asarray(stack, dtype=np.float64)
    ordered = np.sort(stack, axis=0)                     # NaN sorts last
    valid = np.isfinite(stack).sum(axis=0)
    out = np.full(stack.shape[1:], np.nan)
    for n in np.unique(valid):
        n = int(n)
        if n < max(min_values, 1):
            continue
        where = valid == n
        values = ordered[:n, where]                      # (n, k)
        m = max(int(math.ceil(share * n)), 1)
        if m >= n:
            out[where] = np.median(values, axis=0)
            continue
        start = np.argmin(values[m - 1:] - values[:n - m + 1], axis=0)
        # The window is a run of sorted values, so its median is its middle value (two, for an even width): those
        # are taken and handed to np.median, which then does exactly what it did over the whole window.
        columns = np.arange(values.shape[1])
        middle = [values[start + (m - 1) // 2, columns]] + ([values[start + m // 2, columns]] if m % 2 == 0 else [])
        out[where] = np.median(np.stack(middle), axis=0)
    return out


def as_fallback(earliest: Template | None) -> Template | None:
    """*earliest* as this timepoint's template: the same pixels, ``source="earliest"`` and no ``used`` crops.

    Handing back the earliest template object unchanged left it saying ``own`` with the earliest timepoint's crop
    indices, so the caller read them as this timepoint's — an ``IndexError`` when there were fewer crops here, and
    the wrong nanowells silently otherwise (found with tracker C16).
    """
    from dataclasses import replace

    return None if earliest is None else replace(earliest, source=SOURCE_EARLIEST, used=())


def build_template(crops, *, interior_radius_px: float, min_sites: int = MIN_TEMPLATE_SITES,
                   earliest: Template | None = None, max_crops: int = TEMPLATE_MAX_CROPS,
                   raw_half: int | None = None) -> Template | None:
    """The empty-nanowell template: each pixel's modal level (:func:`modal_stack`) over every usable crop.

    *crops* are levelled crops (:func:`level_crops`) of the sites that are visible and imaged (the caller decides
    which); a crop with NaN anywhere in the disk of *interior_radius_px* is skipped here, so pass
    ``SUPPRESSION_RADIUS`` times the site radius: the template must cover what :func:`rim_suppress` divides. No crop
    has to be empty: at each pixel the crops showing bare floor agree and the ones showing a cell scatter, so the
    densest window of values is the floor's as long as cells do not sit at the same place in most nanowells. Up to
    *max_crops* crops are used, taken evenly through the list. With fewer than *min_sites* usable crops (most of the
    well clipped or occluded) *earliest* is returned as it stands, ``source="earliest"``; without one the crops are
    used anyway and marked ``own_sparse``. ``None`` when no crop is usable at all. The template is in site-centred
    coordinates, so it stays valid after the plate is put back and the lattice has moved.

    *raw_half*, when given, says *crops* are not yet levelled: they are raw crops (:func:`site_crops`) of that
    half-width, levelled here exactly as ``build_template(level_crops(crops, raw_half))`` would level them, but only
    the ones the template is taken over. The levels come from every crop either way; the levelled pixels are then
    at most *max_crops* crops' rather than a whole well's, which is most of the time and memory of a template.
    """
    if raw_half is None:
        crops = np.asarray(crops, dtype=np.float64)
    else:
        crops = np.asarray(crops)
    if crops.ndim != 3 or len(crops) == 0:
        return as_fallback(earliest)
    half = crops.shape[1] // 2
    disk = _disk(half, interior_radius_px)
    if raw_half is None:
        usable = ~np.isnan(crops[:, disk]).any(axis=1)

        def levelled(positions):
            return crops[positions]
    else:
        plan = _levelling(crops, raw_half)
        good = np.zeros(len(crops), dtype=bool) if plan is None else plan.two_point | plan.scale_only
        # A levelled crop is NaN where its raw crop is, or everywhere when it has no level (_levelled).
        usable = np.where(good, ~np.isnan(crops[:, disk]).any(axis=1), not disk.any())

        def levelled(positions):
            if plan is None:
                return np.full((len(positions),) + crops.shape[1:], np.nan)
            return _levelled(crops, plan, positions)
    positions = np.flatnonzero(usable)
    candidates = len(positions)
    if candidates == 0:
        return as_fallback(earliest)
    if candidates < min_sites:
        if earliest is not None:
            return as_fallback(earliest)
        source = SOURCE_OWN_SPARSE
    else:
        source = SOURCE_OWN
    if candidates > max_crops:
        positions = positions[np.unique(np.linspace(0, candidates - 1, max_crops).round().astype(int))]
    array = modal_stack(levelled(positions), min_values=min(min_sites, len(positions)))
    return Template(array, half, source, len(positions), candidates, None, tuple(int(k) for k in positions))


def save_template(path, template: Template, timepoint: str) -> None:
    """Write *template* (and the timepoint it was built at) to *path*, an ``.npz``, atomically (tracker C16).

    A template object does not survive a run: a checkpoint keeps its summary, and so does a kept timepoint's grid
    block. Kept beside them, a resumed or incremental run can still fall back to the earliest template when a
    later timepoint has too few empty nanowells to build its own.
    """
    import os
    from pathlib import Path

    path = Path(path)
    tmp = path.with_name(path.name + ".tmp.npz")
    np.savez(tmp, array=np.asarray(template.array, dtype=np.float64), half=template.half, source=template.source,
             n_sites=template.n_sites, candidates=template.candidates,
             texture_cut=np.nan if template.texture_cut is None else template.texture_cut,
             used=np.asarray(template.used, dtype=np.int64), timepoint=timepoint)
    os.replace(tmp, path)


def load_template(path) -> tuple[Template, str] | None:
    """``(template, timepoint)`` from :func:`save_template`, or ``None`` when absent or unreadable."""
    from pathlib import Path

    path = Path(path)
    if not path.is_file():
        return None
    try:
        with np.load(path, allow_pickle=False) as data:
            cut = float(data["texture_cut"])
            template = Template(np.array(data["array"]), int(data["half"]), str(data["source"]), int(data["n_sites"]),
                                int(data["candidates"]), None if math.isnan(cut) else cut,
                                tuple(int(v) for v in data["used"]))
            return template, str(data["timepoint"])
    except (OSError, ValueError, KeyError):
        return None


def floor_ratio(template: Template) -> float | None:
    """The template's floor over its surround: the median inside 0.6 of the site radius over the median beyond
    1.2 site radii (the lattice floor between nanowells, at the crop's corners). ``None`` when unusable.

    It is what changes when a template is built from loaded nanowells — cells on the floor move the floor's level
    and not the surround's — and what does not change with exposure (a ratio) or focus (both regions are flat,
    away from the rim). The crop's half-width carries 30 % headroom over 1.05 site radii, so the site radius is
    the half-width over 1.365. A number on the timepoint's ``template`` block, so a later run can compare with
    a timepoint an earlier run kept, which a template object cannot be (tracker C12).
    """
    floors, surrounds = crop_levels(np.asarray(template.array, dtype=np.float64)[None], template.half)
    top, bottom = float(floors[0]), float(surrounds[0])
    if not (math.isfinite(top) and math.isfinite(bottom)) or top <= 0 or bottom <= 0:
        return None
    return round(top / bottom, 6)


def crop_levels(crops, half: int) -> tuple[np.ndarray, np.ndarray]:
    """Per crop, ``(floor, surround)``: the modal level (:func:`modal_level`) inside ``FLOOR_RADIUS`` of the site
    radius and the median beyond ``SURROUND_RADIUS`` (the crop's corners), NaN where a region has no number.

    The floor is the modal level, not the median, because a loaded nanowell's floor is mostly cells' pixels at
    twenty cells to a nanowell, and its median is then the cells' level; the surround is the lattice between
    nanowells, which holds no cells, so its median is its level. The crop's half-width carries 30 % headroom over
    1.05 site radii, so the site radius is the half-width over 1.365."""
    # Flat, so a region is a boolean index over one axis (over two it took longer than the levels themselves), and
    # converted to float64 once taken, not before: a whole well's crops are half a gigabyte in float64.
    crops = np.asarray(crops).reshape(-1, (2 * half + 1) ** 2)
    yy, xx = np.mgrid[-half:half + 1, -half:half + 1]
    r = np.hypot(xx, yy).ravel()
    site = half / (TEMPLATE_HEADROOM * SUPPRESSION_RADIUS)
    floor = np.asarray(crops[:, r <= FLOOR_RADIUS * site], dtype=np.float64)
    surround = np.asarray(crops[:, r >= SURROUND_RADIUS * site], dtype=np.float64)
    import warnings

    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)                # an all-NaN region is a NaN level, by design
        # modal_stack is modal_level per crop, all at once, wherever no value is infinite (it sorts -inf in among
        # the values it keeps, where modal_level drops it).
        floors = np.array([modal_level(f) for f in floor]) if np.isinf(floor).any() else modal_stack(floor.T)
        return floors, np.nanmedian(surround, axis=1)


@dataclass(frozen=True)
class _Levelling:
    """How :func:`level_crops` brings each of a set of crops to the shared floor and surround."""
    floors: np.ndarray
    surrounds: np.ndarray
    ratio: float
    two_point: np.ndarray               # crops mapped by floor and surround both
    scale_only: np.ndarray              # crops scaled by their surround alone; the rest have no level and are NaN


def _levelling(crops, half: int) -> _Levelling | None:
    """The levels :func:`level_crops` maps *crops* (float64) by; ``None`` when no crop has any."""
    floors, surrounds = crop_levels(crops, half)
    good = np.isfinite(floors) & np.isfinite(surrounds) & (surrounds > 0)
    if not good.any():
        return None
    ratio = float(np.median(floors[good] / surrounds[good]))
    contrast = surrounds - floors
    two_point = good & (np.abs(contrast) >= MIN_LEVEL_CONTRAST * surrounds) & (abs(1 - ratio) >= MIN_LEVEL_CONTRAST)
    return _Levelling(floors, surrounds, ratio, two_point, good & ~two_point)


def _levelled(crops, plan: _Levelling, which) -> np.ndarray:
    """``level_crops(crops)[which]``, levelling only those crops, in place on one copy of them: the same operations
    on the same values in the same order (``a * b`` is ``b * a`` in floating point, and so is ``a + b``)."""
    which = np.asarray(which)
    out = np.array(crops[which], dtype=np.float64)
    two_point, scale_only = plan.two_point[which], plan.scale_only[which]
    floors, surrounds = plan.floors[which], plan.surrounds[which]
    if two_point.any():
        mapped = out[two_point]
        mapped -= floors[two_point, None, None]
        mapped *= 1 - plan.ratio
        mapped /= (surrounds - floors)[two_point, None, None]
        mapped += plan.ratio
        out[two_point] = mapped
    if scale_only.any():
        out[scale_only] /= surrounds[scale_only, None, None]
    out[~(two_point | scale_only)] = np.nan
    return out


def level_crops(crops, half: int) -> np.ndarray:
    """*crops* mapped onto one shared floor and surround: each crop's own floor to the crops' median floor-to-surround
    ratio and its surround to 1, so neither a tile's gain nor its offset changes how a crop compares with another.

    The template is then taken over crops that agree whatever tile they came from (:func:`build_template`); a
    crop's floor is its modal level, the bare floor's even when cells cover much of it. Where the floor and surround
    are too alike to fix both
    (``MIN_LEVEL_CONTRAST``), and for a crop whose levels are not numbers, each crop is scaled by its surround
    only. A crop with no surround on the image is NaN, and :func:`build_template` skips it.
    """
    crops = np.asarray(crops, dtype=np.float64)
    plan = _levelling(crops, half)
    return np.full(crops.shape, np.nan) if plan is None else _levelled(crops, plan, np.arange(len(crops)))


#: The last few templates' own levels (:func:`template_levels`), each beside the template it belongs to so a hit is
#: that very object, never another one that came to share its id. Every site's level asks for its template's, and
#: computing them took a timepoint's template through its floor and surround once a nanowell.
_TEMPLATE_LEVELS: list = []
_TEMPLATE_LEVELS_KEPT = 8
_TEMPLATE_LEVELS_LOCK = threading.Lock()


def template_levels(template: Template) -> tuple[float, float]:
    """The template's own ``(floor, surround)``: what every site is brought to."""
    with _TEMPLATE_LEVELS_LOCK:
        for kept, levels in _TEMPLATE_LEVELS:
            if kept is template:
                return levels
    floors, surrounds = crop_levels(np.asarray(template.array, dtype=np.float64)[None], template.half)
    levels = (float(floors[0]), float(surrounds[0]))
    with _TEMPLATE_LEVELS_LOCK:
        _TEMPLATE_LEVELS.insert(0, (template, levels))
        del _TEMPLATE_LEVELS[_TEMPLATE_LEVELS_KEPT:]
    return levels


def offset_identifiable(template: Template) -> bool:
    """Whether a site's floor and surround can tell an offset from a gain: the template's two levels must differ by
    ``MIN_LEVEL_CONTRAST`` of its surround. Two equal levels fix a scale and say nothing about an offset."""
    f_t, s_t = template_levels(template)
    return math.isfinite(f_t) and math.isfinite(s_t) and s_t > 0 and abs(s_t - f_t) >= MIN_LEVEL_CONTRAST * s_t


def site_contrast(floor: float, surround: float) -> float | None:
    """A site's surround minus its floor: the template's contrast through the site's gain alone, since light added
    to both cancels. The floor is the site's modal level (:func:`crop_levels`), the bare floor's whether or not the
    nanowell holds cells; ``None`` when either level is not a number."""
    if not (math.isfinite(floor) and math.isfinite(surround)):
        return None
    return float(surround - floor)


def neighbourhood_median(centres_um, values, radius_um: float, groups=None, *, min_neighbours: int = 3) -> np.ndarray:
    """Each site's value as the median of the finite values within *radius_um* of it (its own included), counting
    only sites of its own group (its tile: one exposure, one image) when *groups* is given.

    A site with fewer than *min_neighbours* such values takes the median of its group's; NaN where its group has
    none. One nanowell can mislead — one whose floor is almost all cells has a modal level that is the cells' — but
    the light a tile was taken with changes over many nanowells, so the median over the neighbourhood follows the
    light and outvotes the odd one."""
    from scipy.spatial import cKDTree

    centres = np.asarray(centres_um, dtype=np.float64).reshape(-1, 2)
    values = np.asarray(values, dtype=np.float64)
    groups = np.zeros(len(values), dtype=int) if groups is None else np.asarray(list(groups), dtype=object)
    out = np.full(len(values), np.nan)
    for group in dict.fromkeys(groups.tolist()):
        members = np.flatnonzero(groups == group)
        known = members[np.isfinite(values[members])]
        if not len(known):
            continue
        overall = float(np.median(values[known]))
        tree = cKDTree(centres[known])
        for k, near in zip(members, tree.query_ball_point(centres[members], radius_um)):
            out[k] = float(np.median(values[known[near]])) if len(near) >= min_neighbours else overall
    return out


def site_level(surround: float, contrast: float, template: Template) -> tuple[float, float] | None:
    """``(offset, gain)`` bringing a site to the template's levels, from its own *surround* and a floor-to-surround
    *contrast* (its own, or its neighbourhood's: :func:`neighbourhood_median`); ``None`` when they give no positive
    gain or the template cannot tell an offset from a gain (:func:`offset_identifiable`).

    A site shows the template's floor ``F`` and surround ``S`` as ``g * F + o`` and ``g * S + o``. The contrast
    ``g * (S - F)`` gives the gain whatever light was added, and the surround then gives the offset. The gain is
    not taken from the surround after subtracting an offset: the lattice is dark, so an offset a few hundredths
    wrong made the gain tens of per cent wrong and flattened every cell under added light (tracker L1, measured on
    a rendered well with glare toward its centre)."""
    f_t, s_t = template_levels(template)
    if not all(math.isfinite(v) for v in (surround, contrast, f_t, s_t)) or abs(s_t - f_t) < MIN_LEVEL_CONTRAST * s_t:
        return None
    gain = contrast / (s_t - f_t)
    if not (math.isfinite(gain) and gain > 0):
        return None
    return float(surround - gain * s_t), float(gain)


def site_gain(surround: float, offset: float, template: Template) -> float | None:
    """The gain that brings a site whose surround reads *surround*, at *offset*, to the template's surround;
    ``None`` when it is not a positive number (no surround on the image, or an offset at or above it)."""
    s_t = template_levels(template)[1]
    if not (math.isfinite(surround) and math.isfinite(s_t)) or s_t <= 0:
        return None
    gain = (surround - offset) / s_t
    return gain if math.isfinite(gain) and gain > 0 else None


def ratio_drift(ratio: float | None, earliest: float | None) -> float | None:
    """``|ln(ratio / earliest)|``: how many e-folds the floor-to-surround ratio moved, either way (cells may be
    brighter or darker than the floor). ``None`` when either is missing."""
    if not ratio or not earliest or ratio <= 0 or earliest <= 0:
        return None
    return abs(math.log(ratio / earliest))


def template_drift(template: Template, earliest: Template) -> float | None:
    """:func:`ratio_drift` of two template objects."""
    return ratio_drift(floor_ratio(template), floor_ratio(earliest))


# ── C2: the rim-suppressed tile ──────────────────────────────────────────────
def _template_floor(template: Template) -> float:
    level = float(np.median(template.array[_disk(template.half, template.half * 0.6)]))
    if not math.isfinite(level) or level <= 0:
        raise ValueError(f"The template's central level is {level}; dividing by it is meaningless "
                         "(a background-subtracted image needs its offset restored first)")
    return 0.1 * level


def rim_suppress(image, pixel_size_um: float, template: Template, geometries,
                 *, radius: float = SUPPRESSION_RADIUS, levels: dict | None = None) -> np.ndarray:
    """The tile with every site divided by the template and everything else set flat (1.0).

    *levels* maps a site's index to ``(offset, gain)``: its pixels are taken as ``(value - offset) / gain`` before
    the division, which brings a site on a brighter, dimmer or offset tile to the template's levels (its empty floor
    and its surround then read as the template's, so as 1). A site absent from it is divided as it stands.

    Inside each site's disk (out to *radius* times its fitted radius, which takes in the rim) a
    pixel is the image over the template at that pixel's offset from the site centre, sampled
    bilinearly. An empty site comes out at about 1 everywhere, rim included; a cell is a
    departure from 1. Pixels outside every site are exactly 1.0, so a segmenter sees cells on a
    flat floor.
    """
    from scipy import ndimage

    image = np.asarray(image)                 # each site's pixels are taken to float64 as they are read, not the tile
    h, w = image.shape
    out = np.ones((h, w))
    floor = _template_floor(template)
    for g in geometries:
        reach = radius * g.radius_um / pixel_size_um
        if reach > template.half:
            raise ValueError(f"Site {g.index} reaches {reach:.1f} px but the template covers only {template.half}; "
                             "leaving the rest flat would read as an empty site")
    if not np.isfinite(template.array[_disk(template.half, max(
            (radius * g.radius_um / pixel_size_um for g in geometries), default=0.0))]).all():
        raise ValueError("The template has non-finite values inside the suppression reach; build it with "
                         "interior_radius_px = SUPPRESSION_RADIUS x the site radius")
    for g in geometries:
        cx, cy = g.centre_um[0] / pixel_size_um - 0.5, g.centre_um[1] / pixel_size_um - 0.5
        reach = radius * g.radius_um / pixel_size_um
        x0, x1 = max(int(math.floor(cx - reach)), 0), min(int(math.ceil(cx + reach)) + 1, w)
        y0, y1 = max(int(math.floor(cy - reach)), 0), min(int(math.ceil(cy + reach)) + 1, h)
        if x1 <= x0 or y1 <= y0:
            continue
        # A row and a column broadcast, not two full grids: the same numbers at every pixel, in the same order.
        across, down = np.arange(x0, x1) - cx, np.arange(y0, y1) - cy
        dx, dy = across + template.half, down + template.half
        valid = (np.hypot(across[None, :], down[:, None]) <= reach) \
            & ((dx >= 0) & (dx <= 2 * template.half))[None, :] & ((dy >= 0) & (dy <= 2 * template.half))[:, None]
        if not valid.any():
            continue
        rows, columns = np.nonzero(valid)
        values = ndimage.map_coordinates(template.array, [dy[rows], dx[columns]], order=1, mode="nearest")
        window = out[y0:y1, x0:x1]
        pixels = np.asarray(image[y0:y1, x0:x1][valid], dtype=np.float64)
        if levels is not None and g.index in levels:
            offset, gain = levels[g.index]
            pixels = (pixels - offset) / gain
        window[valid] = pixels / np.maximum(values, floor)
    return out


# ── C3: confluence without segmentation ──────────────────────────────────────
def _departure(rim_image, smoothing: float = 1.0) -> np.ndarray:
    """Smoothed |rim - 1|; non-finite input pixels are flat (1.0) here so they cannot spread. Callers check
    :func:`_finite_interior` separately, because a flat stand-in must never read as a measurement."""
    from scipy import ndimage
    rim = np.asarray(rim_image, dtype=np.float64)
    rim = np.where(np.isfinite(rim), rim, 1.0)
    return np.abs(ndimage.gaussian_filter(rim - 1.0, smoothing))


#: How far :func:`_departure`'s smoothing reaches, in pixels: scipy's Gaussian of sigma *s* is cut at
#: ``int(truncate * s + 0.5)`` with its default ``truncate`` of 4.
def _smoothing_reach(smoothing: float) -> int:
    return int(4.0 * float(smoothing) + 0.5)


def _departure_at(rim_image, ys, xs, smoothing: float = 1.0) -> np.ndarray:
    """:func:`_departure` of the whole tile at pixels ``(ys, xs)``, computed on the window around them only.

    The Gaussian reaches ``_smoothing_reach`` pixels, so a window that takes in that margin round the pixels — or
    stops at the tile's own edge, where scipy reflects the tile as it would reflect the window — gives each of them
    the very value the whole tile's smoothing gives it: each axis's pass sums the same neighbours in the same order.
    Smoothing a 2048-pixel tile once for every few dozen nanowells read from it was most of the measuring's cost."""
    from scipy import ndimage

    if not len(ys):
        return np.empty(0)
    h, w = np.shape(rim_image)
    reach = _smoothing_reach(smoothing)
    y0, y1 = max(int(ys.min()) - reach, 0), min(int(ys.max()) + reach + 1, h)
    x0, x1 = max(int(xs.min()) - reach, 0), min(int(xs.max()) + reach + 1, w)
    window = np.asarray(np.asarray(rim_image)[y0:y1, x0:x1], dtype=np.float64)
    window = np.where(np.isfinite(window), window, 1.0)
    return np.abs(ndimage.gaussian_filter(window - 1.0, smoothing))[ys - y0, xs - x0]


def _all_finite(rim_image, pixel_size_um, g, fraction) -> bool:
    ys, xs = _interior_pixels(np.shape(rim_image), pixel_size_um, g, fraction)
    return bool(len(ys)) and bool(np.isfinite(np.asarray(rim_image)[ys, xs]).all())


#: The last few sites' interiors (:func:`_interior_pixels`), as the boolean disk over its bounding box and that box's
#: corner, by everything the disk is computed from. A site's interior is asked for about ten times a timepoint
#: (departures, confluence, the segmenter's scale and view, area, fluorescence, how much of it is imaged), nearly
#: always by the same tile's measuring within moments; the distances were most of each call. 512 masks of a
#: nanowell's interior are about 10 MB.
_INTERIORS: OrderedDict = OrderedDict()
_INTERIORS_KEPT = 512
_INTERIORS_LOCK = threading.Lock()


def _interior_pixels(shape, pixel_size_um, g, fraction):
    h, w = shape
    cx, cy = g.centre_um[0] / pixel_size_um - 0.5, g.centre_um[1] / pixel_size_um - 0.5
    reach = fraction * g.radius_um / pixel_size_um
    x0, x1 = max(int(math.floor(cx - reach)), 0), min(int(math.ceil(cx + reach)) + 1, w)
    y0, y1 = max(int(math.floor(cy - reach)), 0), min(int(math.ceil(cy + reach)) + 1, h)
    if x1 <= x0 or y1 <= y0:
        return np.empty(0, dtype=int), np.empty(0, dtype=int)
    key = (x0, x1, y0, y1, cx, cy, reach)                   # the window and every number the mask is made of
    with _INTERIORS_LOCK:
        keep = _INTERIORS.get(key)
        if keep is not None:
            _INTERIORS.move_to_end(key)
    if keep is None:
        # Broadcast from a column and a row rather than two full grids: the same distances, so the same pixels, in
        # the same row-major order.
        keep = np.hypot(np.arange(x0, x1)[None, :] - cx, np.arange(y0, y1)[:, None] - cy) <= reach
        keep.setflags(write=False)
        with _INTERIORS_LOCK:
            _INTERIORS[key] = keep
            while len(_INTERIORS) > _INTERIORS_KEPT:
                _INTERIORS.popitem(last=False)
    ys, xs = np.nonzero(keep)                               # fresh arrays: a caller may do what it likes with them
    return ys + y0, xs + x0


#: A site whose interior is less than this share on the image is not measured (a quadrant is not a site).
MIN_INTERIOR_COVERED = 0.5


def _covered(n_pixels: int, pixel_size_um: float, g, fraction: float) -> bool:
    nominal = math.pi * (fraction * g.radius_um / pixel_size_um) ** 2
    return n_pixels >= MIN_INTERIOR_COVERED * nominal


def interior_imaged(shape, pixel_size_um: float, g, fraction: float = INTERIOR_FRACTION) -> float:
    """The share of a site's interior that lies on an image of *shape* — the pixels the count and the confluence
    read, which is what :func:`site_state` must judge the site by (tracker C15), rather than the disk's share of
    the tiles' rectangles."""
    nominal = math.pi * (fraction * g.radius_um / pixel_size_um) ** 2
    return min(len(_interior_pixels(shape, pixel_size_um, g, fraction)[0]) / nominal, 1.0) if nominal > 0 else 0.0


def texture_threshold(rim_image, pixel_size_um: float, geometries, *, sigmas: float = TEXTURE_SIGMAS,
                      fraction: float = INTERIOR_FRACTION) -> float | None:
    """How much departure from the template is texture the bare floor shows by itself, over *geometries*' interiors
    on one rim-suppressed tile (:func:`site_departures`, :func:`threshold_from_departures`). ``None`` without any
    usable site: there is then nothing to call texture against."""
    return threshold_from_departures(site_departures(rim_image, pixel_size_um, geometries, fraction=fraction),
                                     sigmas=sigmas)[0]


def site_departures(rim_image, pixel_size_um: float, geometries, *, fraction: float = INTERIOR_FRACTION,
                    stride: int = 1) -> list[np.ndarray]:
    """The departure values over the interiors of *geometries* on one rim-suppressed tile, to be pooled across the
    tiles of a timepoint (:func:`threshold_from_departures`); every *stride*-th pixel of each, to bound the memory a
    well of a thousand nanowells takes. A site with a non-finite pixel in its interior gives nothing: a site with a
    hole is not a calibration."""
    values = []
    for g in geometries:
        if not _all_finite(rim_image, pixel_size_um, g, fraction):
            continue
        ys, xs = _interior_pixels(np.shape(rim_image), pixel_size_um, g, fraction)
        values.append(_departure_at(rim_image, ys, xs)[::stride])
    return values


#: While the bare floor's texture is being separated from the cells', values beyond this many robust standard deviations
#: are set aside; the threshold itself is then ``TEXTURE_SIGMAS`` over what is kept. Clipping at five let cells that
#: covered 40 % of the floor pull the threshold to 1.7x the floor's own; three, from the densest values, to 1.16x.
CLIP_SIGMAS = 3.0
#: The most times the kept values are re-chosen (they settle in a handful).
THRESHOLD_ITERATIONS = 50


def threshold_from_departures(values, *, sigmas: float = TEXTURE_SIGMAS) -> tuple[float | None, float | None]:
    """``(threshold, cell share)`` over pooled interior departures of every site: the bare floor's median plus
    *sigmas* robust standard deviations, never under ``MIN_TEXTURE_THRESHOLD``; ``(None, None)`` with no value.

    The values are every site's, cells included, and no site is assumed empty (tracker L1). The floor's departures
    are the densest values near zero, so the search starts from the narrowest window holding a quarter of them
    (:func:`modal_level`'s window, which begins at the floor) and grows: the values within ``CLIP_SIGMAS`` robust
    standard deviations of what is kept are kept, until that stops changing. Cells lie further out and are never
    taken in, so what is kept is the floor's own spread. Measured on a half-normal floor with cells uniform over
    0.05-0.3 (floor sigma 0.03): 4 % above the floor-only threshold at a cell share of 20 %, 15 % at 40 %, 33 % at
    50 %, 67 % at 55 % (where starting from every value instead of the densest gives 5.1x); at 60 % the cells' values
    reach down into the floor's and the threshold is theirs. The *cell share* (the
    fraction of values above the threshold) is returned for the caller to record; one above a half is noted.
    """
    values = [v for v in values if len(v)]
    if not values:
        return None, None
    pooled = np.concatenate(values)
    ordered = np.sort(pooled)
    n = len(ordered)
    m = max(int(math.ceil(MODAL_SHARE * n)), 1)
    start = int(np.argmin(ordered[m - 1:] - ordered[:n - m + 1])) if m < n else 0
    kept = ordered[:start + m]

    def spread_above(sample, k):
        median = float(np.median(sample))
        return median + k * 1.4826 * float(np.median(np.abs(sample - median)))

    for _ in range(THRESHOLD_ITERATIONS):
        grown = ordered[:int(np.searchsorted(ordered, spread_above(kept, CLIP_SIGMAS), side="right"))]
        if len(grown) == len(kept) or not len(grown):
            break
        kept = grown
    threshold = max(spread_above(kept, sigmas), MIN_TEXTURE_THRESHOLD)
    return threshold, float(np.mean(pooled > threshold))


def site_confluence(rim_image, pixel_size_um: float, geometries, threshold: float | None, *,
                    fraction: float = INTERIOR_FRACTION) -> list[float | None]:
    """Per site, the share of its interior whose departure from the template exceeds *threshold*.

    ``None`` for a site with under half its interior on the image or any non-finite pixel in it, and
    for every site when there is no threshold. 0.0 is a measurement: an empty nanowell.
    """
    out = []
    for g in geometries:
        ys, xs = _interior_pixels(np.shape(rim_image), pixel_size_um, g, fraction)
        if (threshold is None or not _covered(len(ys), pixel_size_um, g, fraction)
                or not _all_finite(rim_image, pixel_size_um, g, fraction)):
            out.append(None)
        else:
            out.append(float(np.mean(_departure_at(rim_image, ys, xs) > threshold)))
    return out


# ── what the segmenter is shown ──────────────────────────────────────────────
#: The percentiles Cellpose scales an image by before segmenting it: its default normalisation maps the whole
#: image's 1st percentile to 0 and its 99th to 1, so every site on a tile shares one scale.
SEGMENTER_PERCENTILES = (1.0, 99.0)
#: How the segmenter's input is scaled (``NanowellSettings.segment_scale``). ``tile``: by the tile's own 1st-99th
#: percentiles, as Cellpose scales any image. On the image as imaged those are the nanowells' rims — the darkest and
#: brightest things on a phase or brightfield tile — so the cells inside a nanowell were left a sliver of the range,
#: and Cellpose-SAM found almost none, except at the array's edge, where a tile holds fewer rims. ``nanowells``: by
#: the 1st-99th percentiles of the tile's nanowell interiors, pooled (so an empty nanowell is not stretched on its
#: own), with everything outside the nanowells — rims and lattice — set to the interiors' median, so the segmenter
#: sees cells against a plain background (:func:`segmenter_scale`).
#: ``levelled``: as ``nanowells``, after each nanowell's interior is first shifted so its median is the median of
#: the tile's nanowells. On brightfield some nanowells are much brighter than the rest; under the pooled range their
#: whole interior lay above it, and Cellpose, given values it never sees, counted them empty. The shift moves a
#: nanowell's brightness, not its contrast, so the pooled range still keeps an empty nanowell from being stretched.
SEGMENT_SCALES = ("levelled", "nanowells", "tile")
#: Out to this multiple of a nanowell's radius its pixels are kept for the segmenter under the ``nanowells`` scale;
#: past it, plain background. The same circle a cell's centre must lie in to be counted (``INTERIOR_FRACTION``):
#: where the fitted radius falls on the rim's profile is not fixed, and at 0.95 of it a rim's inner edge was still
#: there to segment. A counted cell at the very edge of the circle keeps the half of it that counts it.
SEGMENT_MASK_FRACTION = INTERIOR_FRACTION


def segmenter_scale(image, pixel_size_um: float, geometries, scale: str = "levelled"):
    """``(image for the segmenter, (lo, hi) or None)`` under *scale* (``SEGMENT_SCALES``).

    ``tile`` returns *image* unchanged and no range: the segmenter scales the tile by its own percentiles.
    ``nanowells`` returns a copy with every pixel farther than ``SEGMENT_MASK_FRACTION`` of a radius from every
    nanowell set to the median of the nanowells' interiors, and the interiors' pooled 1st-99th percentiles as the
    range; with no interior pixel to read (no nanowell on the tile) it falls back to ``tile``. ``levelled`` first
    shifts each nanowell's interior so its median is the median of the nanowells' medians, then does the same."""
    if scale == "tile":
        return image, None
    if scale not in ("nanowells", "levelled"):
        raise ValueError(f"Unknown segmenter scale {scale!r}; one of {SEGMENT_SCALES}")
    image = np.asarray(image, dtype=np.float64)
    if scale == "levelled":
        image = _level_interiors(image, pixel_size_um, geometries)
    values = [image[_interior_pixels(image.shape, pixel_size_um, g, INTERIOR_FRACTION)] for g in geometries]
    values = np.concatenate([v for v in values if v.size]) if any(v.size for v in values) else np.empty(0)
    values = values[np.isfinite(values)]
    if not values.size:
        return image, None
    lo, hi = (float(v) for v in np.percentile(values, SEGMENTER_PERCENTILES))
    keep = np.zeros(image.shape, dtype=bool)
    h, w = image.shape
    for g in geometries:
        win = crop_window(g, pixel_size_um, (h, w), SEGMENT_MASK_FRACTION)
        if win is None:
            continue
        cx, cy = g.centre_um[0] / pixel_size_um - 0.5, g.centre_um[1] / pixel_size_um - 0.5
        ys, xs = np.ogrid[win[0], win[1]]
        keep[win] |= np.hypot(xs - cx, ys - cy) <= SEGMENT_MASK_FRACTION * g.radius_um / pixel_size_um
    out = np.where(keep, image, float(np.median(values)))
    return out, (lo, hi)


def _level_interiors(image: np.ndarray, pixel_size_um: float, geometries) -> np.ndarray:
    """A copy of *image* with each nanowell's interior (``INTERIOR_FRACTION`` of its radius, the pixels the
    segmenter keeps) shifted by a constant so that its floor is the median of all the interiors' floors.

    The floor is the interior's modal level (:func:`modal_level`), not its median: a plate seeded at about twenty
    cells per nanowell has nanowells more than half covered by cells, whose median is the cells' level, and
    shifting by that moved those nanowells' floors by the cell-to-floor contrast, widening the pooled range the
    levelling exists to narrow."""
    out = image.copy()
    regions = [_interior_pixels(image.shape, pixel_size_um, g, INTERIOR_FRACTION) for g in geometries]
    medians = [modal_level(v) if (v := image[r][np.isfinite(image[r])]).size else None for r in regions]
    known = [m for m in medians if m is not None]
    if not known:
        return out
    target = float(np.median(known))
    for region, median in zip(regions, medians):
        if median is not None:
            out[region] = image[region] - median + target
    return out


def _percentile_range(finite) -> tuple[float, float] | None:
    """The 1st-99th percentiles (``SEGMENTER_PERCENTILES``) of *finite* pixels, which is what a segmenter given them
    would scale by; ``None`` when there is none."""
    finite = np.asarray(finite)
    if not finite.size:
        return None
    return tuple(float(v) for v in np.percentile(finite, SEGMENTER_PERCENTILES))


def segmenter_scale_stack(stack, locating: int, pixel_size_um: float, geometries, scale: str = "levelled"):
    """``(the stack the volume segmenter is given, the (lo, hi) range every plane is scaled by)`` under *scale*.

    The range is the **locating plane's** (:func:`segmenter_scale` of ``stack[locating]``), used for every plane: the
    nanowells' interiors, and so the range their cells occupy, are read on the one plane the wells were located on, so
    a plane out of focus is shown the range the sharp one sets rather than stretching its own haze across it. Each
    plane is otherwise transformed exactly as a 2-D tile is under *scale* (levelled by its own nanowells' floors, rims
    and lattice set flat): the transform is per plane, only the range is shared. ``tile`` has no transform, and its
    range is the locating plane's 1st-99th percentiles, which is what a segmenter given the tile would use. ``None``
    only when the locating plane has no finite pixel."""
    stack = np.asarray(stack)
    seen_locating, lowhigh = segmenter_scale(stack[locating], pixel_size_um, geometries, scale)
    if lowhigh is None:
        finite = np.asarray(seen_locating, dtype=np.float64)
        finite = finite[np.isfinite(finite)]
        lowhigh = _percentile_range(finite)
    out = np.empty(stack.shape, dtype=np.float32)
    for z in range(len(stack)):
        out[z] = seen_locating if z == locating else segmenter_scale(stack[z], pixel_size_um, geometries, scale)[0]
    return out, lowhigh


@dataclass(frozen=True)
class SegmenterView:
    """One site as the segmenter receives it, on the 0-1 scale it normalises the whole tile to.

    ``floor`` is the median of the site's interior there (the bare floor of a correctly levelled site sits where
    the flat 1.0 between sites does); ``contrast`` is the spread between the interior's 1st and 99th percentiles,
    the share of the segmenter's range the site's cells occupy. Both are ``None`` when they cannot be read: no
    interior on the image, a non-finite pixel in it, or a tile with no spread at all."""
    index: int
    floor: float | None
    contrast: float | None


def segmenter_view(rim_image, pixel_size_um: float, geometries, *, fraction: float = INTERIOR_FRACTION,
                   lowhigh: tuple[float, float] | None = None) -> dict[int, SegmenterView]:
    """Each site's interior on the segmenter's own scale (:class:`SegmenterView`), read from *rim_image* exactly as
    :func:`segment_tile` passes it.

    The point is to make a site the segmenter could not see visible in the output: two neighbouring nanowells
    whose cells look alike in the raw image can reach the segmenter at very different contrast once each has been
    levelled and divided by the template, and a site whose cells occupy a few per cent of the tile's range is one
    whose zero count says nothing about its cells. The tile's percentiles are taken over the whole image, flat
    1.0 between sites included, because that is what the segmenter scales — unless *lowhigh* gives the range it was
    scaled by instead (:func:`segmenter_scale`)."""
    rim = np.asarray(rim_image, dtype=np.float64)
    finite = rim[np.isfinite(rim)]
    if lowhigh is not None:
        low, high = lowhigh
    else:
        low, high = (np.percentile(finite, SEGMENTER_PERCENTILES) if finite.size else (math.nan, math.nan))
    span = float(high - low)
    out = {}
    for g in geometries:
        ys, xs = _interior_pixels(rim.shape, pixel_size_um, g, fraction)
        values = rim[ys, xs]
        if not len(values) or not np.isfinite(values).all() or not (math.isfinite(span) and span > 0):
            out[g.index] = SegmenterView(g.index, None, None)
            continue
        p_low, p_high = np.percentile(values, SEGMENTER_PERCENTILES)
        out[g.index] = SegmenterView(g.index, float((np.median(values) - low) / span),
                                     float((p_high - p_low) / span))
    return out


# ── C4 / C5: counting ────────────────────────────────────────────────────────
@dataclass(frozen=True)
class SiteCount:
    index: int
    n_cells: int
    labels: tuple[int, ...]             # the segmenter's labels assigned to this site


def cellpose_segmenter(diameter_px: float = 0.0, **options):
    """A segmenter for :func:`segment_tile` that calls Cellpose's label-free path.

    Imports ``pipeline.cellpose`` (and so the heavy stack) only when called. ``diameter_px`` is the
    cell size in pixels (0 lets Cellpose use its model's own scale); *options* go to
    ``pipeline.cellpose._segment_cellpose`` (``model_type``: ``nanowell_run.CELLPOSE_MODELS``).
    """
    def segment(image, lowhigh=None, max_size_fraction=None):
        from pipeline.cellpose import _segment_cellpose
        return _segment_cellpose(image, diameter=diameter_px, lowhigh=lowhigh, max_size_fraction=max_size_fraction,
                                 **options)

    def segment_many(images, lowhigh, max_size_fraction=None):
        from pipeline.cellpose import _segment_cellpose_many
        return _segment_cellpose_many(images, diameter=diameter_px, lowhigh=lowhigh,
                                      max_size_fraction=max_size_fraction, **options)
    identity: list = []

    def cache_identity() -> str:
        """What decides this segmenter's labels beyond its input (``pipeline.nanowell_masks``): the diameter it
        resizes to, its options (the model), the Cellpose and Torch versions, the device kind, the precision the
        model runs in, and the code between Cellpose and the labels. Everything but the precision is worked out
        once, on first use.

        The precision is bfloat16 on one GPU and float32 on another of the same kind, and the same crop gives other
        labels in each. It is ``cellpose.planned_precision`` — decided without loading the model, so a re-run whose
        every crop is answered from kept masks never loads Cellpose — until this worker has built the model, and from
        then the precision the built model records (``cellpose.built_precision``), which differs only when a
        bfloat16 model's first pass failed and it was rebuilt in float32. The store asks again after each segmenter
        call (``MaskStore.wrap``), so masks made by such a model are written under the precision they were made in."""
        from pipeline import cellpose

        if not identity:
            import torch

            from pipeline import cellpose, cellpose_masks
            from pipeline.nanowell_masks import code_digest

            from importlib.metadata import PackageNotFoundError, version

            try:
                cellpose_version = version("cellpose")
            except PackageNotFoundError:      # an install without metadata still segments; its masks are its own
                cellpose_version = "unknown"
            device = cellpose._cellpose_device()[0]
            identity.append(({"diameter_px": float(diameter_px), "options": options,
                              "cellpose": cellpose_version, "torch": torch.__version__, "device": device.type,
                              "code": code_digest(cellpose, cellpose_masks)},
                             cellpose.planned_precision(device)))
        base, planned = identity[0]
        precision = cellpose.built_precision(options.get("model_type")) or planned
        return json.dumps({**base, "precision": precision}, sort_keys=True, default=str)
    segment.accepts_range = True              # segment_sites hands it the tile's scale for each crop
    segment.accepts_size_cap = True           # and lifts the area cap on a mask for a crop
    segment.segment_many = segment_many       # and several crops at once (CROP_BATCH)
    segment.cache_identity = cache_identity   # its masks can be kept and handed back (pipeline.nanowell_masks)
    return segment


def cellpose_volume_segmenter(diameter_px: float, plan, **options):
    """The 3-D counterpart of :func:`cellpose_segmenter`: a segmenter for :func:`segment_sites` / :func:`segment_tile` that
    labels a ``(Z, Y, X)`` crop stack with ``pipeline.cellpose.segment_volume`` (``is_volume``). *plan* is the run's
    ``pipeline.zstack_volume.VolumePlan``: its scale gives the anisotropy and its ``volume_method`` whether Cellpose
    follows flows in three axes (``"3d"``) or stitches planes. *diameter_px* is the cell size in X and Y, as the 2-D
    segmenter's, and *options* are the 2-D segmenter's (the model and the thresholds).

    The range the crops are scaled by (``lowhigh``, the locating plane's, :func:`segmenter_scale_stack`) and the size
    cap (``max_size_fraction``) are passed to the engine as the 2-D segmenter passes them to Cellpose. It keeps
    :func:`cellpose_segmenter`'s attributes, and its ``cache_identity`` adds the anisotropy and whether the labelling is
    native 3-D to what the 2-D one holds, so the kept masks (``pipeline.nanowell_masks``) never answer a 3-D crop with a
    2-D, a stitched or another scale's labels."""
    from pipeline import cellpose

    scale = plan.scale
    native_3d = plan.volume_method == "3d"
    two_d = cellpose_segmenter(diameter_px, **options)

    named = {"model_type": options["model_type"]} if options.get("model_type") else {}

    def segment(stack, lowhigh=None, max_size_fraction=None):
        return cellpose.segment_volume(np.asarray(stack), anisotropy=scale.anisotropy, native_3d=native_3d, **named,
                                       diameter=diameter_px, flow_threshold=options.get("flow_threshold", 0.4),
                                       cellprob_threshold=options.get("cellprob_threshold", 0.0), lowhigh=lowhigh,
                                       max_size_fraction=max_size_fraction)

    def segment_many(stacks, lowhigh, max_size_fraction=None):
        return [segment(stack, lowhigh, max_size_fraction) for stack in stacks]

    def cache_identity() -> str:
        return json.dumps({"volume": True, "anisotropy": scale.anisotropy, "native_3d": native_3d, "z_um": scale.z_um,
                           "x_um": scale.x_um, "plane": two_d.cache_identity()}, sort_keys=True, default=str)
    segment.accepts_range = True
    segment.accepts_size_cap = True
    segment.is_volume = True
    segment.segment_many = segment_many
    segment.cache_identity = cache_identity
    return segment


#: What the segmenter is given (``NanowellSettings.segment_on``). ``raw``: the tile as it was imaged, which is what
#: Cellpose's models — Cellpose-SAM's among them — were trained on; a cell on a rim is still not counted, because
#: :func:`count_cells` keeps only a centroid inside a nanowell's interior. ``rim``: the rim-suppressed tile
#: (:func:`rim_suppress`), every nanowell divided by the empty-nanowell template and everything between them flat,
#: which takes the rim out of the segmenter's way but is a ratio image no model was trained on, scaled by its own
#: 1st-99th percentiles so a near-flat empty nanowell's noise is stretched across the segmenter's range.
SEGMENT_ON = ("raw", "rim")


def segmenter_input(image, rim_image, segment_on: str) -> np.ndarray:
    """The image the segmenter is given for one tile: *image* as imaged (``raw``) or *rim_image* (``rim``)."""
    if segment_on == "raw":
        return np.asarray(image, dtype=np.float64)
    if segment_on == "rim":
        return np.asarray(rim_image)
    raise ValueError(f"Unknown segmenter input {segment_on!r}; one of {SEGMENT_ON}")


#: How far a nanowell's crop reaches from its centre, in its radii (:func:`segment_sites`): its rim and a little of
#: the lattice beyond, so a cell against the rim is whole in the crop; the count only keeps a cell whose centre lies
#: inside the interior (``INTERIOR_FRACTION``).
CROP_REACH = 1.2
#: How many nanowell crops :func:`segment_sites` gives a segmenter that takes several at once (``segment_many``).
#: Cellpose runs 8 images' network tiles in each pass; 32 keeps a progress tick every few seconds on a slow GPU.
CROP_BATCH = 32


def segment_sites(image, pixel_size_um: float, geometries, segmenter, *, reach: float = CROP_REACH,
                  on_site=None, lowhigh: tuple[float, float] | None = None) -> np.ndarray:
    """One segmenter call per nanowell on a crop around it, pasted into a label image of the whole tile.

    The segmenter's work is the pixels it is given, so on a tile where the lattice between nanowells is most of the
    area, segmenting only the nanowells is that much less work. Each crop is scaled as the whole tile would be: a
    segmenter that takes a range (``accepts_range``, Cellpose's) is given the tile's own 1st-99th percentiles
    (``SEGMENTER_PERCENTILES``), because a crop scaled to its own range would stretch an empty nanowell's noise across
    the segmenter's range. A segmenter that also takes several crops at once (``segment_many``, Cellpose's) is given
    them ``CROP_BATCH`` at a time, so they share its network passes; each crop's labels are still its own. Labels are
    renumbered so no two crops share one; where two crops overlap, the first label to a pixel keeps it. *on_site*,
    when given, is called with no argument after each nanowell is segmented, so a run can say how far through a
    tile's nanowells it is. *lowhigh*, when given, is the range to scale by in place of the tile's
    (:func:`segmenter_scale`)."""
    image = np.asarray(image)
    _agree_dimensions(image, segmenter)
    h, w = image.shape[-2:]
    if not getattr(segmenter, "accepts_range", False):
        lowhigh = None
    elif lowhigh is None:
        lowhigh = _percentile_range(image[np.isfinite(image)])
    placed = [(g, win) for g in geometries if (win := crop_window(g, pixel_size_um, image.shape, reach)) is not None]
    many = getattr(segmenter, "segment_many", None) if lowhigh is not None else None
    batch = CROP_BATCH if many is not None else 1
    # A crop is a nanowell's whole world, so an object filling it is a cell, not an outlier to drop by area
    # (Cellpose drops a mask over 40 % of its image by default: a nanowell-filling object was counted empty).
    whole = {"max_size_fraction": 1.0} if getattr(segmenter, "accepts_size_cap", False) else {}
    out = np.zeros(image.shape, dtype=np.int64)
    next_id = 0
    for start in range(0, len(placed), batch):
        chunk = placed[start:start + batch]
        crops = [image[win] for _g, win in chunk]
        if many is not None:
            found = many(crops, lowhigh, **whole)
        else:
            found = [segmenter(c, **whole) if lowhigh is None else segmenter(c, lowhigh=lowhigh, **whole)
                     for c in crops]
        for (g, win), crop, labels in zip(chunk, crops, found):
            labels = np.asarray(labels)
            if labels.shape != crop.shape:
                raise ValueError("The segmenter returned a label image of a different shape")
            labels = _own_labels(labels.astype(np.int64), win, g, geometries, pixel_size_um)
            window = out[win]
            free = (labels > 0) & (window == 0)
            window[free] = labels[free] + next_id
            next_id += int(labels.max()) if labels.size else 0
            if on_site is not None:
                on_site()
    return out


def _own_labels(labels, win, own, geometries, pixel_size_um: float):
    """*labels* (one crop's, at *win* of the tile) without the objects whose centroid lies in another nanowell's
    counting circle (:func:`count_cells`'s ``INTERIOR_FRACTION``). A crop reaches past its own nanowell's rim, so on a
    lattice whose pitch is under about 2.4 radii it holds part of a neighbour's circle; the part of a neighbour's
    cell it sees, pasted first, kept those pixels from that cell's own crop, and the cell was counted twice. The
    neighbour's own crop answers for it. Objects between nanowells stay, as the left-out cells the sheet draws."""
    others = [g for g in geometries if g.index != own.index]
    if not others or not labels.any():
        return labels
    ids, centroids = _label_centroids(labels)
    inside = _first_site_within(centroids, others, pixel_size_um, INTERIOR_FRACTION, (win[-1].start, win[-2].start))
    drop = [label for label, site in zip(ids, inside) if site is not None]
    if drop:
        labels = np.where(np.isin(labels, drop), 0, labels)
    return labels


def crop_window(g, pixel_size_um: float, shape, reach: float = CROP_REACH) -> tuple[slice, slice] | None:
    """The ``(rows, cols)`` of a tile of *shape* that :func:`segment_sites` crops around site *g*, clipped to the
    tile; ``None`` when nothing of it is inside. A ``(Z, Y, X)`` *shape* (a Whole volume run) gives
    ``(slice(None), rows, cols)``: a nanowell is cropped in X and Y only, and every plane of the run is kept."""
    if len(shape) == 3:
        window = crop_window(g, pixel_size_um, shape[1:], reach)
        return None if window is None else (slice(None), *window)
    h, w = shape
    cx, cy = g.centre_um[0] / pixel_size_um - 0.5, g.centre_um[1] / pixel_size_um - 0.5
    half = reach * g.radius_um / pixel_size_um
    x0, x1 = max(int(math.floor(cx - half)), 0), min(int(math.ceil(cx + half)) + 1, w)
    y0, y1 = max(int(math.floor(cy - half)), 0), min(int(math.ceil(cy + half)) + 1, h)
    return (slice(y0, y1), slice(x0, x1)) if x1 > x0 and y1 > y0 else None


def crop_side_px(radius_um: float, pixel_size_um: float, reach: float = CROP_REACH) -> int:
    """The most pixels a side of the window :func:`crop_window` takes round a site of *radius_um* can span (the window is
    ``2 * reach * radius / pixel`` wide, rounded out on each side, plus the pixel the end is inclusive of): what the cost of
    segmenting those crops is sized on. Clipped to a tile's edge a crop is smaller, never larger."""
    return math.ceil(2 * reach * radius_um / pixel_size_um) + 2


def _agree_dimensions(image, segmenter) -> None:
    """Refuse a segmenter and an image of different dimensions: a volume segmenter (``is_volume``) takes a ``(Z, Y, X)``
    image and a plane segmenter a ``(Y, X)`` one. Each handed the other's would label something other than what was
    asked, or fail somewhere far from the cause."""
    volume = bool(getattr(segmenter, "is_volume", False))
    if volume != (image.ndim == 3):
        raise ValueError(f"A {'volume' if volume else 'plane'} segmenter was given a {image.ndim}-dimensional image "
                         f"of shape {image.shape}; it takes a {'(Z, Y, X) stack' if volume else '(Y, X) plane'}.")


def segment_tile(rim_image, segmenter, *, lowhigh: tuple[float, float] | None = None) -> np.ndarray:
    """One segmenter call on the whole tile. *lowhigh*, when given and the segmenter takes a range, is the range it
    scales by (:func:`segmenter_scale`); otherwise it scales the tile by the tile's own percentiles, as Cellpose
    does."""
    _agree_dimensions(np.asarray(rim_image), segmenter)
    use_range = lowhigh is not None and getattr(segmenter, "accepts_range", False)
    labels = np.asarray(segmenter(rim_image, lowhigh=lowhigh) if use_range else segmenter(rim_image))
    if labels.shape != np.asarray(rim_image).shape:
        raise ValueError("The segmenter returned a label image of a different shape")
    return labels.astype(np.int64)


def _label_sums(labels) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray] | None:
    """Per object of *labels*, from one pass over its pixels: ``(ids, counts, sum_y, sum_x)``, the positive labels
    present (ascending) with each one's pixel count and the sums of its pixels' rows and columns. ``None`` for labels
    that are not whole numbers, which nothing here counts by. A ``(Z, Y, X)`` label image (a Whole volume run) gives
    each object's voxel count and the sums of its voxels' rows and columns, so its centroid is the voxel mean in
    ``(y, x)`` and an object is one whatever planes it spans.

    A centroid is a sum of whole-number coordinates over a count, both exact in float64 at any tile size, so the
    centroids this gives are ``ndimage.center_of_mass``'s and ``regionprops``'s to the last bit; what those cost is a
    ``np.unique`` sort of the whole tile, or a Python object per cell, which this does not."""
    labels = np.asarray(labels)
    if labels.dtype.kind not in "iu" or labels.ndim not in (2, 3):
        return None
    where = np.nonzero(labels > 0)               # a volume's voxels are counted whole: the sums are over (y, x)
    ys, xs = where[-2], where[-1]
    found = labels[where]
    if not found.size:
        return found, np.zeros(0, dtype=np.intp), np.zeros(0), np.zeros(0)
    if int(found.max()) <= 8 * labels.size:
        index = found.astype(np.intp)
        every = np.bincount(index)
        ids = np.flatnonzero(every)
        counts = every[ids]
        sum_y, sum_x = np.bincount(index, weights=ys)[ids], np.bincount(index, weights=xs)[ids]
        return ids.astype(labels.dtype), counts, sum_y, sum_x
    ids, index = np.unique(found, return_inverse=True)          # labels too large to count by directly
    return ids, np.bincount(index), np.bincount(index, weights=ys), np.bincount(index, weights=xs)


def _label_centroids(labels):
    """The labels present (ascending) and each one's centroid as ``(x, y)`` (:func:`_label_sums`)."""
    sums = _label_sums(labels)
    if sums is None:
        from scipy import ndimage
        ids = np.unique(labels)
        ids = ids[ids > 0]
        if not len(ids):
            return ids, np.empty((0, 2))
        centres = np.array(ndimage.center_of_mass(np.ones_like(labels), labels, ids))        # ([z,] y, x)
        return ids, centres[:, -2:][:, ::-1]
    ids, counts, sum_y, sum_x = sums
    if not len(ids):
        return ids, np.empty((0, 2))
    return ids, np.column_stack((sum_x / counts, sum_y / counts))


def _first_site_within(centroids, sites, pixel_size_um: float, fraction: float, offset=(0.0, 0.0)) -> list:
    """For each centroid ``(x, y)`` (plus *offset*, ``(x0, y0)``), the first of *sites* whose counting circle
    (*fraction* of its radius) holds it, or ``None``: what a loop over the sites in order with ``math.hypot``
    decides, which is what decides here. Arrays only narrow each centroid to the sites within a hair of the circle
    (a relative 1e-9, far beyond any rounding of the squared distance), so the answer is the loop's to the bit and
    the cost is a few candidates a cell rather than every site of the tile."""
    out: list = [None] * len(centroids)
    if not len(centroids) or not sites:
        return out
    cx = np.array([g.centre_um[0] / pixel_size_um - 0.5 for g in sites])
    cy = np.array([g.centre_um[1] / pixel_size_um - 0.5 for g in sites])
    reach = np.array([fraction * g.radius_um / pixel_size_um for g in sites])
    x = np.asarray(centroids, dtype=np.float64)[:, 0] + offset[0]
    y = np.asarray(centroids, dtype=np.float64)[:, 1] + offset[1]
    near = (x[:, None] - cx[None, :]) ** 2 + (y[:, None] - cy[None, :]) ** 2 <= (reach * (1 + 1e-9)) ** 2 + 1e-12
    for k, j in zip(*np.nonzero(near)):              # row-major: each centroid's candidates in the sites' order
        if out[k] is not None:
            continue
        g = sites[j]
        sx, sy = g.centre_um[0] / pixel_size_um - 0.5, g.centre_um[1] / pixel_size_um - 0.5
        px, py = centroids[k]
        if math.hypot(px + offset[0] - sx, py + offset[1] - sy) <= fraction * g.radius_um / pixel_size_um:
            out[k] = j
    return out


def count_cells(labels, pixel_size_um: float, geometries, *, owned=None,
                fraction: float = INTERIOR_FRACTION) -> dict[int, SiteCount]:
    """Cells per site: those whose centroid lies in the interior of an owned site.

    *geometries* is the tile's list of sites (their ``index`` is the site's identity across
    tiles). *owned* is the set of site indices this tile owns (:func:`owned_indices` of ``ownership_report``): a site
    another tile owns is not counted here at all, so a cell in the overlap of two tiles is
    counted by exactly one of them. ``None`` counts every site given, which is right only for
    one tile. A site with no cell returns ``n_cells=0``. Cells straddling the rim, or lying
    between sites, belong to no site and are dropped.
    """
    known = {g.index for g in geometries}
    missing = sorted(set(owned or ()) - known)
    if missing:
        raise ValueError(f"Owned sites {missing} have no geometry in this tile; "
                         "they cannot be counted, and omitting them would read as undefined")
    ids, centroids = _label_centroids(np.asarray(labels))
    counted = {g.index: [] for g in geometries if owned is None or g.index in owned}
    sites = [g for g in geometries if g.index in counted]
    for label, site in zip(ids, _first_site_within(centroids, sites, pixel_size_um, fraction)):
        if site is not None:
            counted[sites[site].index].append(int(label))
    return {index: SiteCount(index, len(found), tuple(found)) for index, found in counted.items()}


@dataclass(frozen=True)
class AreaEstimate:
    index: int
    foreground_area_um2: float
    area_count: float | None            # foreground area over the median isolated cell; None if no isolated cell
    count_disagreement: bool | None     # None when the area estimate is undefined


#: The steps two dilations by the cross reach: every offset within two steps along rows and columns.
_WITHIN_TWO_STEPS = tuple((dy, dx) for dy in range(-2, 3) for dx in range(-2, 3) if 0 < abs(dy) + abs(dx) <= 2)


def _touching_labels(labels) -> set:
    """The positive labels with another object's pixel (any label but 0 and their own) within two steps along rows
    and columns of one of theirs: what dilating each object twice by the cross and looking under it finds.

    Only an object's own outline (a pixel with a different value beside it) needs looking from: a pixel two steps
    from another object is either on the outline or one step from an outline pixel that is one step from it. Off the
    tile is nothing, as it was in each object's window."""
    labels = np.asarray(labels)
    h, w = labels.shape
    pad = np.pad(labels, 2)
    centre = pad[2:h + 2, 2:w + 2]
    outline = np.zeros((h, w), dtype=bool)
    for dy, dx in ((-1, 0), (1, 0), (0, -1), (0, 1)):
        outline |= pad[2 + dy:h + 2 + dy, 2 + dx:w + 2 + dx] != centre
    ys, xs = np.nonzero(outline & (centre > 0))
    mine = centre[ys, xs]
    hit = np.zeros(len(ys), dtype=bool)
    for dy, dx in _WITHIN_TWO_STEPS:
        other = pad[ys + 2 + dy, xs + 2 + dx]
        hit |= (other != 0) & (other != mine)
    return set(np.unique(mine[hit]).tolist())


def isolated_cell_area_um2(labels, pixel_size_um: float, counts: dict) -> float | None:
    """Median area of the counted cells that touch no other cell and no image edge; ``None`` if none.

    A cell cut by the tile edge is too small to stand for a cell, and one touching another may be
    half a clump. A clump that touches nothing still passes as one cell: contact cannot tell it
    from a large cell, so where clumps predominate the area count inherits their undercount.

    "Touching" is another object within two steps along rows and columns (:func:`_touching_labels`), and every
    object is looked at in one pass over the tile's outlines rather than a dilation of a window per cell.
    """
    labels = np.asarray(labels)
    sums = _label_sums(labels)
    if sums is None:
        raise TypeError(f"Labels must be whole numbers, not {labels.dtype}")
    ids, sizes = sums[0].tolist(), sums[1].tolist()
    present = dict(zip(ids, sizes))
    if not present:
        return None
    on_edge = set(np.unique(np.concatenate((labels[0], labels[-1], labels[:, 0], labels[:, -1]))).tolist())
    touching = _touching_labels(labels)
    areas = [float(present[label]) * pixel_size_um ** 2 for count in counts.values() for label in count.labels
             if label in present and label not in on_edge and label not in touching]
    return float(np.median(areas)) if areas else None


def area_estimate(labels, pixel_size_um: float, geometries, counts: dict, *,
                  fraction: float = INTERIOR_FRACTION, tolerance: float = COUNT_DISAGREEMENT,
                  isolated_area_um2: float | None = None, plane: int | None = None) -> dict[int, AreaEstimate]:
    """The foreground-area count beside the segmented one, and whether they disagree.

    Each site's foreground area is the labelled area inside its interior; dividing by the median
    area of isolated cells gives a count that does not care how a clump was split. They disagree
    when they differ by at least one cell and by more than *tolerance* of the larger: a clump
    segmented as one cell undercounts silently otherwise. With no isolated cell anywhere the area
    count and the flag are ``None``, not zero.

    *labels* may be a ``(Z, Y, X)`` volume, and then *plane* (the position of the locating plane among the run's planes)
    names the slice the area is read on: a Whole volume run's area estimate is the locating plane's (tracker §8a Q17), the
    foreground and the isolated cells' sizes both read there, while ``counts`` stay the 3-D objects'.
    """
    labels = np.asarray(labels)
    if labels.ndim == 3:
        if plane is None:
            raise ValueError("The area estimate of a volume is read on one plane: name it (the locating plane).")
        labels = labels[plane]
    median_area = isolated_area_um2 if isolated_area_um2 is not None else isolated_cell_area_um2(
        labels, pixel_size_um, counts)
    by_index = {g.index: g for g in geometries}
    out = {}
    unknown = sorted(set(counts) - set(by_index))
    if unknown:
        raise ValueError(f"Counted sites {unknown} have no geometry")
    for index, count in counts.items():
        ys, xs = _interior_pixels(labels.shape, pixel_size_um, by_index[index], fraction)
        area = float(np.sum(labels[ys, xs] > 0)) * pixel_size_um ** 2 if len(ys) else 0.0
        if median_area is None or median_area <= 0:
            out[index] = AreaEstimate(index, area, None, None)
            continue
        estimate = area / median_area
        gap = abs(count.n_cells - estimate)
        out[index] = AreaEstimate(index, area, estimate, bool(gap >= 1.0 and gap > tolerance * max(count.n_cells, estimate)))
    return out


# ── C6: per-cell records ─────────────────────────────────────────────────────
@dataclass(frozen=True)
class VolumeMeasure:
    """What a Whole volume run measures its cells against: the run's scale (``pipeline.zstack_volume.VolumeScale``), the
    acquisition index of each measured plane (``indices``: what a cell's Z index is on), the physical spacing of one such
    index (``z_index_um``, ``None`` when no Z step is stated) and the position of the locating plane among the planes
    (``locating``: the plane the wells were located on, which confluence, focus and the area estimate are read on)."""
    scale: object
    indices: tuple
    z_index_um: float | None
    locating: int


def volume_cell_columns(measure: VolumeMeasure | None) -> list[str]:
    """The columns a Whole volume run's cell table adds, in the order they are written: the volume (µm³, or voxels without
    a scale), the Z position (µm, or the acquisition plane index), the planes the cell spans and the flag for a cell
    that touches the first or last plane. ``[]`` for a 2-D run, which writes none of them."""
    if measure is None:
        return []
    from pipeline.shape_features import Z_END_COLUMN
    from pipeline.zstack_quantify import volume_column_names

    return [*volume_column_names(measure.scale, measure.z_index_um), Z_END_COLUMN]


def cell_table(labels, pixel_size_um: float, geometries, counts: dict, addresses: dict, *,
               tile_origin_um=(0.0, 0.0), intensity: dict | None = None, volume: VolumeMeasure | None = None,
               footprints: dict | None = None) -> dict[str, list]:
    """One row per counted cell: its site, address, well-frame position, area and mean intensities.

    ``addresses`` maps a site index to its ``(q, r)`` or ``None`` (an unaddressed timepoint keeps
    its rows, with no address, so they are not joinable over time). ``x_um``/``y_um`` are in the
    well's frame (the tile's origin plus the centroid). *intensity* maps a column name to an image
    the cells are measured on (the channels the pipeline quantifies today); its columns are
    ``mean_<name>``. Columns are lists, ready for a DataFrame.

    *labels* may be a ``(Z, Y, X)`` volume (then *volume* says how it is measured, and *intensity*'s images are stacks).
    A cell is one 3-D object: its position is the voxel mean, ``area_um2`` the area of its **footprint** (the pixels any
    plane covers, from *footprints*, ``pipeline.zstack_cells.cell_footprints`` of *labels* when not given), its ``mean_``
    columns the mean over its voxels, and the columns of :func:`volume_cell_columns` are added.
    """
    from scipy import ndimage

    labels = np.asarray(labels)
    if (labels.ndim == 3) != (volume is not None):
        raise ValueError("A volume's cell table needs its VolumeMeasure, and a plane's takes none.")
    sums = _label_sums(labels)
    if sums is None:
        raise TypeError(f"Labels must be whole numbers, not {labels.dtype}")
    site_of = {label: index for index, count in counts.items() for label in count.labels}
    columns = {"site_index": [], "address_q": [], "address_r": [], "x_um": [], "y_um": [], "area_um2": [],
               "label": []}
    for name in (intensity or {}):
        columns[f"mean_{name}"] = []
    for name in volume_cell_columns(volume):
        columns[name] = []
    # The counted cells present, by label, with ``regionprops``'s centroid and area (:func:`_label_sums`, exact).
    ids, sizes, sum_y, sum_x = sums
    rows = [k for k, label in enumerate(ids.tolist()) if label in site_of]
    kept = [int(ids[k]) for k in rows]
    # Every cell's mean on every channel in one labelled pass per channel, rather than a full-tile mask per cell
    # per channel — that was ~18 ms a cell, a quarter of an hour a timepoint on a dense well (roll-up review X22).
    means = {name: ndimage.mean(np.asarray(image, dtype=np.float64), labels=labels, index=kept) if kept else []
             for name, image in (intensity or {}).items()}
    extra = _volume_cell_values(labels, kept, sizes[rows], volume, footprints) if volume is not None else None
    for position, (k, label) in enumerate(zip(rows, kept)):
        index = site_of[label]
        address = addresses.get(index)
        cy, cx = sum_y[k] / sizes[k], sum_x[k] / sizes[k]
        columns["site_index"].append(index)
        columns["address_q"].append(None if address is None else int(address[0]))
        columns["address_r"].append(None if address is None else int(address[1]))
        columns["x_um"].append(float(tile_origin_um[0] + (cx + 0.5) * pixel_size_um))
        columns["y_um"].append(float(tile_origin_um[1] + (cy + 0.5) * pixel_size_um))
        columns["area_um2"].append((float(sizes[k]) if extra is None else extra[position].pop("footprint_px"))
                                   * pixel_size_um ** 2)
        columns["label"].append(label)
        for name, value in ({} if extra is None else extra[position]).items():
            columns.setdefault(name, []).append(value)
        for name in (intensity or {}):
            columns[f"mean_{name}"].append(float(means[name][position]))
    return columns


def _volume_cell_values(labels, kept, voxels, volume: VolumeMeasure, footprints) -> list[dict]:
    """One ``{column: value}`` per counted cell of the ``(Z, Y, X)`` *labels* (*kept*, ascending): the volume, Z position and
    Z extent of ``pipeline.zstack_quantify.voxel_geometry_columns``, the first/last-plane flag, and ``footprint_px`` (the
    footprint's pixel count, which the caller turns into ``area_um2`` and does not write)."""
    import pipeline.shape_features as sfc
    from pipeline.zstack_cells import cell_footprints
    from pipeline.zstack_quantify import voxel_geometry_columns

    footprints = cell_footprints(labels) if footprints is None else footprints
    geometry = voxel_geometry_columns(labels, np.asarray(kept), voxels, scale=volume.scale,
                                      z_index_um=volume.z_index_um, indices=volume.indices)
    at_z_end = sfc.labels_touching_z_end(labels)
    return [{"footprint_px": int(footprints[label][2].sum()), **geometry[k], sfc.Z_END_COLUMN: int(label in at_z_end)}
            for k, label in enumerate(kept)]


# ── C7: fluorescence ─────────────────────────────────────────────────────────
@dataclass(frozen=True)
class SiteFluorescence:
    index: int
    integrated: float | None            # sum over the interior minus background x area
    mean_minus_background: float | None
    background: float | None            # the floor's level the numbers are taken over


def site_floor_levels(image, pixel_size_um: float, geometries, *, fraction: float = INTERIOR_FRACTION) -> dict:
    """Per site index, the modal level (:func:`modal_level`) of its interior on *image*: the floor's, with or without
    cells on it. A site under half on the image, or with a non-finite pixel in its interior, is left out.

    On a ``(Z, Y, X)`` stack the level is found **per plane**, by this same function on each plane (defocus changes the
    floor from plane to plane), and a site's value is the array of its planes' levels; a site left out of any plane is
    left out whole, because levels for some of its planes would be subtracted from sums over all of them."""
    image = np.asarray(image, dtype=np.float64)
    if image.ndim == 3:
        planes = [site_floor_levels(plane, pixel_size_um, geometries, fraction=fraction) for plane in image]
        return {g.index: np.array([levels[g.index] for levels in planes]) for g in geometries
                if all(g.index in levels for levels in planes)}
    out = {}
    for g in geometries:
        ys, xs = _interior_pixels(image.shape, pixel_size_um, g, fraction)
        values = image[ys, xs]
        if _covered(len(ys), pixel_size_um, g, fraction) and np.isfinite(values).all():
            out[g.index] = modal_level(values)
    return out


def site_fluorescence(image, pixel_size_um: float, geometries, *, background: float | None,
                      fraction: float = INTERIOR_FRACTION) -> list[SiteFluorescence]:
    """Per-site integrated and mean intensity over the interior, minus *background*.

    *background* is the floor's level on this tile: the median of its sites' :func:`site_floor_levels`, from the
    caller, which needs no empty nanowell (tracker L1). Defined wherever at least half the interior is on the image
    and every pixel of it is a number (``None`` otherwise), with or without a segmentation. With no image (a
    timepoint without the channel) every number is ``None``, not zero; with no *background* it and everything
    derived from it are ``None``.

    On a ``(Z, Y, X)`` stack (a Whole volume run) *background* is one level per plane (a length-Z array: a scalar is
    refused, since one level for every plane is a different measurement), and the site's integrated fluorescence is
    the sum over every plane of that plane's interior sum less that plane's level times the interior's pixel count
    (tracker §8a Q17: integrated over the whole volume). The mean is that over the interior's voxels, and the
    ``background`` reported is the planes' mean level, which is the one level that gives the same two numbers. A site
    whose interior is unusable on any plane is ``None`` whole: summing the planes that were usable would be reported as
    if it were all of them.
    """
    if image is None:
        return [SiteFluorescence(g.index, None, None, None) for g in geometries]
    image = np.asarray(image, dtype=np.float64)
    if image.ndim == 3:
        return _stack_fluorescence(image, pixel_size_um, geometries, background, fraction)
    out = []
    for g in geometries:
        ys, xs = _interior_pixels(image.shape, pixel_size_um, g, fraction)
        values = image[ys, xs]
        usable = _covered(len(ys), pixel_size_um, g, fraction) and np.isfinite(values).all()
        if not usable or background is None:
            out.append(SiteFluorescence(g.index, None, None, background))
        else:
            out.append(SiteFluorescence(g.index, float(values.sum() - background * len(values)),
                                        float(values.mean() - background), background))
    return out


def _stack_fluorescence(stack, pixel_size_um: float, geometries, background, fraction: float) -> list[SiteFluorescence]:
    """:func:`site_fluorescence` of a ``(Z, Y, X)`` *stack* (see there)."""
    levels = None if background is None else np.asarray(background, dtype=np.float64)
    if levels is not None and levels.shape != (len(stack),):
        raise ValueError(f"A stack of {len(stack)} planes needs one background level per plane, not {levels.shape}.")
    out = []
    for g in geometries:
        ys, xs = _interior_pixels(stack.shape[1:], pixel_size_um, g, fraction)
        values = stack[:, ys, xs]                                          # (Z, interior pixels)
        usable = _covered(len(ys), pixel_size_um, g, fraction) and np.isfinite(values).all()
        if not usable or levels is None:
            out.append(SiteFluorescence(g.index, None, None, None if levels is None else float(levels.mean())))
            continue
        integrated = float((values.sum(axis=1) - levels * len(ys)).sum())
        out.append(SiteFluorescence(g.index, integrated, integrated / values.size, float(levels.mean())))
    return out


# ── C8: the state of a site ──────────────────────────────────────────────────
@dataclass(frozen=True)
class SiteState:
    state: str                          # EMPTY, MEASURED, OCCLUDED or CLIPPED
    n_cells: int | None                 # None (undefined) for OCCLUDED and CLIPPED, an integer otherwise
    confluence: float | None
    visible_fraction: float | None
    imaged_fraction: float | None
    partially_visible: bool | None      # measured, but not wholly visible and imaged; None when not measured
    fused: bool
    addressed: bool


def _finite_or_none(value):
    return None if value is None or not math.isfinite(value) else float(value)


def site_state(*, visible_fraction: float | None, imaged_fraction: float | None, n_cells: int | None,
               confluence: float | None, addressed: bool = True, fused: bool = False,
               occluded_below: float = 0.5, clipped_below: float = 0.5,
               interior_imaged: float | None = None) -> SiteState:
    """The per-site state of tracker §3.5, and the contents metrics it may carry.

    ``clipped`` (imaged fraction below *clipped_below*, or off the image) and ``occluded``
    (visible fraction below *occluded_below*) carry **no** contents metrics: ``n_cells`` and
    ``confluence`` are ``None``, whatever was passed, because a count from a site that was not
    seen is not a count. A measured site with no cells is ``empty`` with ``n_cells == 0`` and the confluence it was
    given (0.0 when measured, ``None`` when no confluence was: it is never filled in). A
    non-finite fraction counts as unknown, and an unknown imaged fraction is ``clipped``, an
    unknown visible one ``occluded``. The two can therefore never be confused. A site seen only in
    part (above the thresholds, below 1) keeps its metrics with ``partially_visible`` set and
    both fractions on the row; ``fused`` and ``addressed`` are flags beside the state, not states:
    a fused site was measured from a blended crop, and an unaddressed timepoint's sites keep
    their metrics but cannot be joined over time.

    *interior_imaged* is the share of the interior on the image the contents were read from
    (:func:`interior_imaged`). ``imaged_fraction`` is measured on the tiles' rectangles in um and the
    contents on image pixels, so near an image edge the two can disagree; when the contents could not
    see ``MIN_INTERIOR_COVERED`` of the interior the site is ``clipped`` whatever the rectangles say —
    otherwise a count of zero from a half-seen interior would read as an empty nanowell (tracker C15).
    """
    visible_fraction = _finite_or_none(visible_fraction)
    imaged_fraction = _finite_or_none(imaged_fraction)
    if (imaged_fraction is None or imaged_fraction < clipped_below
            or (interior_imaged is not None and interior_imaged < MIN_INTERIOR_COVERED)):
        return SiteState(CLIPPED, None, None, visible_fraction, imaged_fraction, None, fused, addressed)
    if visible_fraction is None or visible_fraction < occluded_below:
        return SiteState(OCCLUDED, None, None, visible_fraction, imaged_fraction, None, fused, addressed)
    partial = visible_fraction < 1.0 or imaged_fraction < 1.0
    if n_cells is None:
        # Seen, but no count was made: still undefined, not zero.
        return SiteState(MEASURED, None, confluence, visible_fraction, imaged_fraction, partial, fused, addressed)
    if n_cells == 0:
        return SiteState(EMPTY, 0, confluence, visible_fraction, imaged_fraction, partial, fused, addressed)
    return SiteState(MEASURED, int(n_cells), confluence, visible_fraction, imaged_fraction, partial, fused, addressed)
