"""The classical (label-free) segmenter: a foreground method plus a distance-transform watershed (Qt-free).

:func:`segment_classical` works on one 2-D plane; :func:`segment_classical_3d` is the same recipe on a whole ``ZYX`` volume,
with the distance measured in micrometres so that a stack whose planes are further apart than its pixels is not read as if it
were isotropic. They live here, and not in ``process_microscopy``, because the whole-volume path uses both
(``pipeline.zstack_volume``) and the orchestrator is held to a line budget.

The foreground is the one swappable part. :data:`FOREGROUND_METHODS` maps a method's name to a function
``(smoothed image, scale or None) -> boolean mask``, the same callable for a plane and for a volume (*scale* is a
``pipeline.zstack_volume.VolumeScale``: the whole volume's in a volume run, ``(None, pixel, pixel)`` for a plane whose pixel
size is known, ``None`` when it is not; the methods that need no length ignore it). :func:`_foreground` looks the run's method
up there and nothing else in this module chooses a threshold (``tests/test_classical_foreground_registry.py`` holds that), so
**adding a method is one function and one line in the registry**, plus a display label in ``analyze.form_controls``; the
command line's ``--classical_foreground`` choices, the run's record (``classical_seeding.threshold``), the settings key and the
Analyze form's picker all follow the registry. The method is chosen at run time (``--classical_foreground``, the Analyze form's
Foreground picker); :data:`DEFAULT_FOREGROUND` is the one place the default lives.

The seed rule, which decides where one nucleus ends and the next begins, is swappable the same way: :data:`SEED_METHODS` maps a name
to ``(distance, mask, scale, spacing_px) -> int32 marker image`` for a plane or a volume, :func:`_seed_markers` dispatches through
it, ``--classical_seeds`` and the form's "Split touching nuclei" picker choose, and :data:`DEFAULT_SEEDS` is the default. Adding
one is one function and one registry line (and a form label). The watershed consumes whichever markers it is given.
"""

from __future__ import annotations

import logging
import math
from collections.abc import Callable
from dataclasses import dataclass
from typing import NamedTuple

import numpy as np
from scipy import ndimage as ndi
from skimage.filters import threshold_li, threshold_otsu
from skimage.morphology import h_maxima, local_maxima
from skimage.segmentation import watershed

log = logging.getLogger(__name__)

#: Two nuclei are never closer than this: the spacing a distance peak must be the largest within, in micrometres. About half of
#: a typical cultured nucleus (10 to 20 um across), so that one nucleus gets one seed whatever the magnification. Measured on the
#: public CHO stacks (0.202 um pixels, nuclei about 26 um across) with the smoothing below: 8 um gives 10 and 5 nuclei on the two
#: maximum projections, where the truth has 10 and 4 and 5 pixels (1 um there) gave 188 and 64; 6 um gives 10 and 6, 10 um 9 and 4.
SEED_SPACING_UM = 8.0

#: The Gaussian sigma the image is smoothed with before it is thresholded, in micrometres, so that texture inside a nucleus does
#: not make a ridge in the distance map that seeds a second cell. Under a tenth of a nucleus; at a 0.65 um pixel it is 0.9 pixel.
SMOOTHING_SIGMA_UM = 0.6

#: What a run that does not know its pixel size does: ``peak_local_max(min_distance=...)`` in pixels, and no smoothing. The
#: 3-D footprint's XY semi-axes were this many pixels before the spacing followed the pixel size.
PEAK_MIN_DISTANCE_PX = 5

#: When the switch method's Li foreground covers more than this fraction of the (smoothed) image, it cuts with Otsu instead.
#: Measured on synthetic fields of a known number of nuclei (5, 8 and 12 um across, 1 to 30 of them, contrast 20 to 200 over a
#: noisy background of 100, at three pixel sizes; plus the public CHO stacks and the synthetic faded stacks): where the nuclei are
#: few and the frame mostly empty Li's threshold lies in the background's own noise and floods it (a field with one nucleus gave
#: 138 objects at 0.202 um and 89 at 0.325 um, Otsu 1; a frame of pure noise is half foreground whichever threshold cuts it), and
#: Li's foreground fraction f is then 0.29 or more (0.3 to 0.55 measured); where the nuclei are real and sparse f is under 0.19.
#: Over the 153 sparse fields the switch gives the true count on 127, Li alone on 90 and Otsu alone on 124, and the CHO and faded
#: stacks have f under 0.19 and so are cut exactly as Li alone cuts them.
#:
#: **The 0.2 is a threshold set inside a gap, not a measured boundary, and the gap is not empty.** The sparse measurement has no
#: field between f = 0.19 and 0.29, which is where 0.2 sits, but the rule is applied to every field a user has, and a field
#: that is dense with nuclei rather than flooded also has a large f. The two-nucleus fixture of
#: ``tests/test_classical_seeding_follows_pixel_size.py`` (two nuclei of 26 um across in a 300 x 420 frame) has f = 0.21 and so is
#: cut with Otsu's threshold under the default (27 objects under the ``spacing`` rule where Li's cut gives 6, pinned in
#: ``tests/test_classical_foreground_registry.py``), and fields of dense nuclei covering about 30% of the frame (f about 0.30)
#: switch to Otsu too, although Li's threshold is not flooding them. The rule cannot tell a flooded field from a crowded one:
#: it judges the coverage Li would give, not whether Li's cut lies in the noise, and a crowded field is cut by Otsu's threshold,
#: which loses the faint nuclei Li keeps. A person who knows their fields are dense chooses Li (the Foreground picker).
FOREGROUND_SWITCH_FRACTION = 0.2

#: The method a run uses when none is asked for: the one place the default lives. The best measured so far (Li, with Otsu on a
#: field Li would flood); a run states its method in ``classical_seeding.threshold`` whatever it was.
DEFAULT_FOREGROUND = "li_otsu_switch"

#: The typical diameter of a nucleus, in micrometres, that the ``h_maxima`` seed rule scales its depth by (``--expected_nucleus_um``,
#: the Analyze form's "Nucleus diameter"). 10 um is the smallest nucleus of the cultured cells this was measured on, and it makes
#: the depth below exactly the 1.0 um every measurement in this module was taken at, so a run that does not set it is unchanged.
DEFAULT_NUCLEUS_UM = 10.0

#: How deep a dip in the distance map must be to separate two nuclei under the ``h_maxima`` seed rule, as a fraction of the
#: nucleus's radius (half :data:`DEFAULT_NUCLEUS_UM` or the run's ``--expected_nucleus_um``): a maximum of the distance map is a
#: seed when the map falls at least ``h = SEED_H_FRACTION x (D / 2)`` (:func:`seed_h_um`) on every path to a higher one. The distance
#: map is a radius, so the rule reads: two touching nuclei are two when the waist between them is at least a fifth of the nucleus
#: diameter narrower than the nuclei. Tops of exactly equal height are one seed when the dip between them is no deeper than h
#: (:func:`_join_equal_tops`), which ``h_maxima`` alone would keep apart whatever the dip. Measured with that join, on the touching
#: pairs of ``tests/test_classical_foreground_registry.py`` (six pairs in each of three 512 x 512 fields of 0.325 um pixels, blurred
#: by a pixel, contrast 80 over noise of 5) at D = 10 um (h = 1.0 um): pairs of 10 um nuclei split 18, 18 and 15 of 18 whose
#: centres are 1.0, 0.9 and 0.8 diameters apart (18, 18 and 17 before the join), pairs of 12 um 18 of 18. A 1 um depth is too deep
#: for a small nucleus: 5 um pairs split 0 of 18 at D = 10 um and 16 of 18 at D = 5 um (h = 0.5 um; 8 of 18 at 0.9 diameters), so
#: the run is told the size of its smallest nuclei. On the public CHO stacks (first ten timepoints of both sequences, against the
#: silver truth's 137 nuclei) no nucleus is cut in two, in 3-D (11 before the join) or on the maximum projection (6 before), and
#: 131 and 129 of them are matched (125 and 128 before). Shallower depths were measured and refused: 0.12 of the radius cut 6 CHO
#: nuclei in 3-D, 0.08 cut 12. Earlier measurements without the join (P22: 498 of 498 nuclei in a dense field, 132 to 139 of 144 on
#: sparse ones) were not repeated. It costs about 0.3 s per 1024 x 1024 plane, and specks in a blank field split further than under
#: the spacing rule.
SEED_H_FRACTION = 0.2


def seed_h_um(nucleus_um: float) -> float:
    """The depth, in micrometres, a dip must have to separate two nuclei of *nucleus_um* across: :data:`SEED_H_FRACTION` of the radius."""
    return SEED_H_FRACTION * nucleus_um / 2


#: ``h`` in pixels for a plane whose pixel size is not known (its distance map is in pixels): one pixel.
SEED_H_PX_UNKNOWN = 1.0

#: ``classical_seeding.threshold`` of a run made before the method was a choice: Li alone (and an older record with no entry was
#: made with Otsu, which keys as nothing, ``util.settings_digest``).
THRESHOLD_LI = "li"


def _cut(threshold: Callable[[np.ndarray], float], img: np.ndarray) -> np.ndarray:
    """``img > threshold(img)``; an image that cannot be thresholded at all (a ValueError) uses its mean, so a constant image has
    no foreground. One threshold over everything given, so a dim plane of a stack is judged against the stack and not itself."""
    try:
        thresh = threshold(img)
    except ValueError:
        thresh = float(np.mean(img))
    return img > thresh


def _otsu(img: np.ndarray, scale=None) -> np.ndarray:
    """Otsu's threshold: what the segmenter used before P22. It sits between the brightest objects and the background, so a
    nucleus that fades with depth can fall below it (6 of 10 CHO nuclei matched, against 10 of 10 with Li)."""
    return _cut(threshold_otsu, img)


def _li(img: np.ndarray, scale=None) -> np.ndarray:
    """Li's minimum cross-entropy threshold (CellProfiler's default global one). ``threshold_li`` iterates from the mean of the
    image to a tolerance it derives from the image's own grey-level spacing, so the same pixels give the same threshold on every
    run and no starting value or tolerance is passed. It lies low where the signal is dim and diffuse, so it keeps a faded
    nucleus and takes in a wider halo."""
    return _cut(threshold_li, img)


def _li_otsu_switch(img: np.ndarray, scale=None) -> np.ndarray:
    """Li's foreground, unless it covers more than :data:`FOREGROUND_SWITCH_FRACTION` of the image: then Otsu's (see the
    constant for the measurement). The fraction is Li's on the smoothed image the method was given, so a field is judged on the
    foreground it would get, and a stack's fields are each judged on their own."""
    mask = _li(img, scale)
    covered = float(mask.mean())
    if covered <= FOREGROUND_SWITCH_FRACTION:
        return mask
    log.info("  classical:   Li's foreground covers %.2f of the field (over %.2f), so Otsu's threshold is used", covered,
             FOREGROUND_SWITCH_FRACTION)
    return _otsu(img, scale)


#: The foreground methods, by the name the run records and ``--classical_foreground`` takes: ``(smoothed image, scale) -> bool
#: mask``. The only place a threshold is chosen. Adding a method is one function above and one line here.
FOREGROUND_METHODS: dict[str, Callable[[np.ndarray, object], np.ndarray]] = {
    "otsu": _otsu,
    "li": _li,
    "li_otsu_switch": _li_otsu_switch,
}

#: The seed rule a run uses when none is asked for **and its pixel size is known**: the one place the default lives. A run that
#: does not know its pixel size cannot scale ``h`` in micrometres and, measured, over-segments (CHO sequence 01 and 02: 156 and 49
#: objects against 91 and 36 under ``spacing``; a blank field worse), so it is seeded by :data:`LEGACY_SEEDS` instead and says so
#: (:data:`NO_PIXEL_SIZE_REASON`). ``--classical_seeds`` defaults to ``None``, "the default", so that a run that *asked* for
#: ``h_maxima`` without a pixel size is told apart from one that did not.
DEFAULT_SEEDS = "h_maxima"

#: The seed rule every record made before the rule was a choice used (a record with no ``seeds`` entry), and the one a run with no
#: pixel size falls back to: ``spacing``. It adds nothing to the settings key, so an earlier build's digest is unchanged.
LEGACY_SEEDS = "spacing"

#: The foreground method every record made before the method was a choice used (a record with no ``threshold`` entry): Otsu's. It
#: adds nothing to the settings key, so an earlier build's digest is unchanged, and a run that asks for ``otsu`` explicitly shares
#: the digest of that record (it is the same measurement).
LEGACY_FOREGROUND = "otsu"

#: ``classical_seeding.seeds_reason`` of a run whose default seed rule fell back to :data:`LEGACY_SEEDS` for want of a pixel size.
NO_PIXEL_SIZE_REASON = "no pixel size"

#: The ``basis`` of a :class:`ClassicalSeeding` set from the pixel size, and of one that fell back to pixels.
BASIS_MICROMETRES = "micrometres"
BASIS_PIXELS = "pixels"


class ClassicalSeeding(NamedTuple):
    """How a classical segmentation seeded one image: the spacing (pixels) and smoothing (pixels, ``0.0`` for none) it used and,
    when they came from the pixel size, the micrometre values and the pixel size they were converted with."""

    basis: str
    pixel_size_um: float | None
    seed_spacing_px: int
    smoothing_sigma_px: float
    seed_reach_z_planes: int | None = None        # a whole-volume run only: the footprint's reach along Z, in planes
    smoothing_sigma_z_px: float | None = None     # and the smoothing's sigma along Z, in planes
    threshold: str = DEFAULT_FOREGROUND            # the foreground method (a key of FOREGROUND_METHODS)
    seeds: str = DEFAULT_SEEDS                     # the seed rule (a key of SEED_METHODS)
    nucleus_um: float = DEFAULT_NUCLEUS_UM         # the nucleus diameter the h_maxima rule scales its depth by
    seeds_reason: str | None = None                # why the default rule was not used (NO_PIXEL_SIZE_REASON), else None

    @property
    def h_um(self) -> float | None:
        """The ``h_maxima`` depth in micrometres (:func:`seed_h_um` of the nucleus), ``None`` when the pixel size is not known."""
        return seed_h_um(self.nucleus_um) if self.basis == BASIS_MICROMETRES else None

    @property
    def h_px(self) -> float:
        """The ``h_maxima`` depth in pixels: :attr:`h_um` over the pixel size, or :data:`SEED_H_PX_UNKNOWN` without one."""
        return self.h_um / self.pixel_size_um if self.h_um is not None else SEED_H_PX_UNKNOWN

    def record(self) -> dict:
        """The block the run states in ``pipeline_info.json`` (``classical_seeding``): which basis was used, each value, and the
        foreground method (``threshold``, a key of :data:`FOREGROUND_METHODS`; a block without that entry was made with Otsu),
        the seed rule (``seeds``, with the entries that rule declares, :attr:`SeedMethod.record`, and ``seeds_reason`` when the
        default fell back). A whole-volume run's block also states the Z reach in planes and the Z sigma (``seed_spacing_px`` and
        ``smoothing_sigma_px`` are its XY values)."""
        um = self.basis == BASIS_MICROMETRES
        block = {"basis": self.basis, "pixel_size_um": self.pixel_size_um,
                 "seed_spacing_um": SEED_SPACING_UM if um else None,
                 "smoothing_sigma_um": SMOOTHING_SIGMA_UM if um else None,
                 "seed_spacing_px": self.seed_spacing_px, "smoothing_sigma_px": self.smoothing_sigma_px,
                 "threshold": self.threshold, "seeds": self.seeds}
        if self.seeds_reason is not None:
            block["seeds_reason"] = self.seeds_reason
        block.update(SEED_METHODS[self.seeds].record(self))
        if self.seed_reach_z_planes is not None:
            block["seed_reach_z_planes"] = self.seed_reach_z_planes
            block["smoothing_sigma_z_px"] = self.smoothing_sigma_z_px
        return block


class _Px(NamedTuple):
    spacing: int          # SEED_SPACING_UM in pixels, at least one
    sigma: float          # SMOOTHING_SIGMA_UM in pixels


def _px(um: float) -> _Px:
    """The seed spacing and the smoothing sigma in pixels (or planes) of *um* micrometres each: the one conversion the 2-D path,
    the 3-D footprint's reach, the 3-D smoothing and the run's record all use."""
    return _Px(max(1, round(SEED_SPACING_UM / um)), SMOOTHING_SIGMA_UM / um)


def _method(name: str) -> str:
    """*name* if it is a foreground method, else a ValueError naming the ones there are."""
    if name not in FOREGROUND_METHODS:
        raise ValueError(f"Unknown classical foreground method {name!r}; the methods are {', '.join(FOREGROUND_METHODS)}.")
    return name


def _seed_rule(name: str) -> str:
    """*name* if it is a seed method, else a ValueError naming the ones there are."""
    if name not in SEED_METHODS:
        raise ValueError(f"Unknown classical seed method {name!r}; the methods are {', '.join(SEED_METHODS)}.")
    return name


def _known(pixel_size_um: float | None) -> bool:
    return pixel_size_um is not None and math.isfinite(pixel_size_um) and pixel_size_um > 0


def classical_seeding(pixel_size_um: float | None, foreground: str = DEFAULT_FOREGROUND, seeds: str | None = None,
                      nucleus_um: float = DEFAULT_NUCLEUS_UM) -> ClassicalSeeding:
    """The seeding for an image of *pixel_size_um* micrometres per pixel: :data:`SEED_SPACING_UM` and :data:`SMOOTHING_SIGMA_UM`
    converted to pixels (the spacing at least one), or, when the pixel size is not known (``None``, zero, negative or not a
    number), :data:`PEAK_MIN_DISTANCE_PX` and no smoothing, which is what the segmenter did before it read the pixel size.
    *foreground* is the method the run cuts the foreground with and *seeds* the rule that places its markers (``None``: the
    default, :data:`DEFAULT_SEEDS`, or :data:`LEGACY_SEEDS` when the pixel size is not known, recorded with its reason);
    *nucleus_um* is the nucleus diameter the ``h_maxima`` depth scales with. The record states all of them."""
    foreground = _method(foreground)
    if not (math.isfinite(nucleus_um) and nucleus_um > 0):
        raise ValueError(f"The expected nucleus diameter must be a positive number of micrometres, got {nucleus_um!r}.")
    reason = None
    if seeds is None:
        seeds, reason = (DEFAULT_SEEDS, None) if _known(pixel_size_um) else (LEGACY_SEEDS, NO_PIXEL_SIZE_REASON)
    seeds = _seed_rule(seeds)
    if not _known(pixel_size_um):
        return ClassicalSeeding(BASIS_PIXELS, None, PEAK_MIN_DISTANCE_PX, 0.0, threshold=foreground, seeds=seeds,
                                nucleus_um=nucleus_um, seeds_reason=reason)
    px = _px(pixel_size_um)
    return ClassicalSeeding(BASIS_MICROMETRES, float(pixel_size_um), px.spacing, px.sigma, threshold=foreground, seeds=seeds,
                            nucleus_um=nucleus_um)


def classical_seeding_3d(scale, foreground: str = DEFAULT_FOREGROUND, seeds: str | None = None,
                         nucleus_um: float = DEFAULT_NUCLEUS_UM) -> ClassicalSeeding:
    """The seeding of a whole-volume run at *scale* (every length known): :func:`classical_seeding` for XY, with the footprint's
    reach in planes and the smoothing's sigma along Z, the values :func:`segment_classical_3d` uses."""
    z = _px(scale.z_um)
    return classical_seeding(scale.x_um, foreground, seeds, nucleus_um)._replace(
        seed_reach_z_planes=z.spacing, smoothing_sigma_z_px=z.sigma)


def _foreground(img: np.ndarray, method: str = DEFAULT_FOREGROUND, scale=None) -> np.ndarray:
    """The foreground of *img* (any dimension, already smoothed) by the registered *method* (:data:`FOREGROUND_METHODS`): the one
    place both the 2-D and the 3-D segmenter get a mask, and the only caller of a registry entry. *scale* is passed on for a
    method that needs lengths (none does yet). A constant image has no threshold, so nothing is foreground."""
    return FOREGROUND_METHODS[_method(method)](img, scale)


def _watershed_from_seeds(distance: np.ndarray, markers: np.ndarray, mask: np.ndarray) -> np.ndarray:
    """The labels of *mask* grown from *markers* over the negated *distance* (``int32``); with no marker at all (a single
    blob with no distance peak) the mask's connected components. The one tail both segmenters end in."""
    from skimage.measure import label as _label

    if markers.max() == 0:
        return _label(mask).astype(np.int32)
    return np.asarray(watershed(-distance, markers=markers, mask=mask), dtype=np.int32)


def segment_classical(image: np.ndarray, pixel_size_um: float | None = None, foreground: str = DEFAULT_FOREGROUND,
                      seeds: str | None = None, nucleus_um: float = DEFAULT_NUCLEUS_UM) -> np.ndarray:
    """Label-free segmentation by a foreground threshold (*foreground*, :data:`FOREGROUND_METHODS`) + distance-transform watershed.

    Splits touching objects without any deep-learning model: the foreground method's threshold (by default Li's, with Otsu on a
    field Li would flood) gives the foreground mask; the EDT peaks seed a
    watershed (both already imported for the seeded-watershed mode). Reads the
    designated phase channel. No new dependency.

    With *pixel_size_um* the image is smoothed (:data:`SMOOTHING_SIGMA_UM`) before it is thresholded and a seed is the largest
    distance peak within :data:`SEED_SPACING_UM`, both converted to pixels (:func:`classical_seeding`), so a nucleus is one
    object at any magnification. Without it, no smoothing and 5 pixels, exactly as before the pixel size was read, and the default
    seed rule is then ``spacing`` (``h_maxima`` cannot be scaled in micrometres; :data:`DEFAULT_SEEDS`). *nucleus_um* scales the
    ``h_maxima`` depth (:data:`SEED_H_FRACTION`).
    """
    seeding = classical_seeding(pixel_size_um, foreground, seeds, nucleus_um)
    img = np.asarray(image, dtype=np.float32)
    if seeding.smoothing_sigma_px:
        img = ndi.gaussian_filter(img, seeding.smoothing_sigma_px, mode="nearest")
    scale = None
    if seeding.pixel_size_um is not None:
        from pipeline.zstack_volume import VolumeScale
        scale = VolumeScale(None, seeding.pixel_size_um, seeding.pixel_size_um)
    mask = _foreground(img, foreground, scale)
    if not np.any(mask):
        return np.zeros(img.shape, dtype=np.int32)
    distance = ndi.distance_transform_edt(mask)
    return _watershed_from_seeds(distance, _seed_markers(distance, mask, scale, seeding), mask)


def _reach(scale) -> tuple[int, int, int]:
    """The footprint's ``(z, y, x)`` semi-axes in voxels: :data:`SEED_SPACING_UM` along each axis, at least one."""
    return tuple(_px(um).spacing for um in (scale.z_um, scale.y_um, scale.x_um))


def peak_footprint(scale) -> np.ndarray:
    """The ellipsoidal neighbourhood a distance peak must be the maximum of, as a boolean ``ZYX`` array.

    The 2-D segmenter keeps the maxima that are the largest within :data:`SEED_SPACING_UM`. The same physical reach in a volume is
    that many micrometres along each axis, which is ``round(SEED_SPACING_UM / pixel)`` pixels in XY and
    ``round(SEED_SPACING_UM / z_um)`` planes in Z (a finer Z than XY gives a longer reach in planes, a coarser one a shorter,
    never under one), so the footprint is an ellipsoid with those semi-axes."""
    rz, ry, rx = _reach(scale)
    z, y, x = np.ogrid[-rz:rz + 1, -ry:ry + 1, -rx:rx + 1]
    return (z / rz) ** 2 + (y / ry) ** 2 + (x / rx) ** 2 <= 1.0


def segment_classical_3d(volume: np.ndarray, scale, foreground: str = DEFAULT_FOREGROUND,
                         seeds: str | None = None, nucleus_um: float = DEFAULT_NUCLEUS_UM) -> np.ndarray:
    """Label-free segmentation of a whole ``ZYX`` *volume*: an ``int32`` label image of the same shape, 0 for background.

    The 2-D recipe, run on the volume with no plane linking: Li's threshold over the whole volume; the Euclidean distance transform of
    the foreground **in micrometres** (``sampling`` is the scale's ``z_um, y_um, x_um``, so a distance in Z is not read as the
    same number of pixels in XY); one marker for each flat-topped maximum of that distance within :func:`peak_footprint`
    that is also a regional maximum (:func:`_seeds`: a plateau is one seed, so a nucleus taller than the stack is one cell
    and not one per plane, and a level plateau that runs into a higher voxel belongs to that voxel's seed); a watershed
    of the negated distance from those markers inside the foreground. There is always a seed when there is foreground (the
    global distance maximum equals its own window's), so the no-seed fallback of :func:`_watershed_from_seeds` is reached from
    the 2-D segmenter only. The border is not excluded when seeds are taken, as the 2-D path excludes five pixels: a nucleus cut by the
    first or last plane keeps its seed, and would otherwise get no marker and no label.

    Where it differs from the 2-D segmenter: two touching balls of equal radius whose distance maxima tie exactly are split
    here, and the 2-D segmenter's ``min_distance`` may merge them (measured with the earlier 5 pixel spacing, balls of 5 um radius, planes 0.5 um and
    pixels 0.65 um, centres 2, 3 and 4 um apart: two cells in 3-D, one in 2-D at the middle plane; cylinders through every plane
    agreed at every spacing tried). The scale also sets the smoothing (:data:`SMOOTHING_SIGMA_UM` along each axis, in its voxels)
    and the seed spacing (:data:`SEED_SPACING_UM`), as the 2-D path's pixel size does.

    *scale* is a :class:`pipeline.zstack_volume.VolumeScale` with every length known; a run that lacks one is planned as plane
    linking (``plan_volume``) and never reaches here.

    Memory and time, measured with ``tracemalloc`` (one run each, in the development container, at ``VolumeScale(0.5, 0.65,
    0.65)``). On a ``float32`` volume of faint noise holding 16 balls of 8 um radius per 512 x 512 pixels: 50.0 bytes a voxel
    at the peak, whatever the size, which is 577 MB and 20.0 s for ``(11, 1024, 1024)`` and 2,307 MB and 120 s for
    ``(11, 2048, 2048)`` (629 objects). The distance transform alone, with ``return_indices=False``, peaks at the same 50.0
    bytes a voxel, so it is the whole of the segmenter's peak (its working arrays, not its returned distance, are the cost).
    On a volume of uniform noise, which Li, like Otsu, makes about half foreground (0.54), so a few hundred tiny cells per 256 x 256:
    0.1 s at ``(11, 128, 128)`` (56 cells) and 0.8 s at 256 (219), where Otsu's threshold gave 1,525 and 6,048 cells (1.3 s at 256,
    and 34 s and 94,512 cells at 1024, which were not re-measured with Li). The memory figures above were taken with Otsu's
    mask; the distance transform's working arrays, which are the peak, do not depend on the mask's shape.
    ``pipeline.zstack_volume.VOLUME_PEAK_FACTOR`` holds what a run is sized on.

    *seeds* is the seed rule (:data:`SEED_METHODS`; the ``spacing`` rule is :func:`_seeds`, below; ``None`` is :data:`DEFAULT_SEEDS`, a volume always knowing its scale). *foreground* is the method (:data:`FOREGROUND_METHODS`), one threshold over the whole volume whichever it is; the measurements
    below are of Li and of Otsu, which the default switches between (:data:`FOREGROUND_SWITCH_FRACTION`).

    The threshold is Li's, not Otsu's (``tests/test_zstack_public_classical_seeding.py`` holds the numbers). Measured on the public
    CHO stacks, the one Otsu threshold over the whole volume lost nuclei that fade with depth: sequence 01's nuclei average 73 on
    plane 0 and 24 on plane 4 against a background of about 7, Otsu's 39.7 lay above most of a deep nucleus, the foreground's
    intersection over union with the truth fell from 0.85 to 0.06, only 86,039 of the truth's 144,026 voxels were foreground, and 6 of
    10 nuclei matched (4 of 4 on sequence 02). Seeding and watershed were not the cause: grown on the truth's own foreground they
    match 10 of 10 (4 of 4). Li's minimum cross-entropy threshold on the same smoothed volume matches 10 of 10 and 4 of 4, with
    the foreground's intersection over union on plane 4 at 0.60 and 0.44, and it is unchanged by a pure offset or gain of the whole image
    (Li subtracts the image minimum, so one very dark voxel can still move it; a log-intensity threshold, the other rule measured, moves with any offset). The cost is a wider mask: where the signal is dim and
    diffuse Li's threshold lies low, so a mask takes in a nucleus's halo (on plane 0 the intersection over union with the truth is 0.90 and
    0.66 where Otsu gave 0.85 and 0.71, and a synthetic stack's foreground against its pre-blur truth fell from 0.94 to 0.76) and, on
    an embryo, its autofluorescence. A per-plane threshold was measured too (7 of 10) and judges an empty plane against itself.

    A plane that holds no signal is never labelled. The smoothing spreads a plane's neighbours onto it along Z (0.6 um is 0.6 of a plane
    at 1 um steps) and Li's threshold can lie below that blur, so a background plane between two nuclei became foreground (109 voxels
    between two cylinders on planes 0-1 and 3-4, where the unsmoothed volume has none). A plane is kept only when the plane smoothed in
    XY alone reaches the threshold the volume's mask was cut at (:func:`_planes_with_signal`). The
    smoothing, the method and the seeds are unchanged and the CHO stacks' numbers do not move. The limit: it judges a whole plane, so
    a dim object's halo on a plane another object occupies is still labelled (``tests/test_zstack_classical3d.py``).
    """
    if None in (scale.z_um, scale.y_um, scale.x_um):
        raise ValueError("segment_classical_3d needs the Z step and the pixel size; plan_volume falls back to linking without.")
    vol = np.asarray(volume, dtype=np.float32)
    if vol.ndim != 3:
        raise ValueError(f"segment_classical_3d takes a ZYX volume, got shape {vol.shape}")
    sigma = tuple(_px(um).sigma for um in (scale.z_um, scale.y_um, scale.x_um))
    smoothed = ndi.gaussian_filter(vol, sigma, mode="nearest")      # smoothed in micrometres, like the 2-D path's
    mask = _foreground(smoothed, foreground, scale)
    mask &= _planes_with_signal(vol, smoothed, mask, sigma)[:, None, None]
    if not np.any(mask):
        return np.zeros(vol.shape, dtype=np.int32)
    distance = ndi.distance_transform_edt(mask, sampling=(scale.z_um, scale.y_um, scale.x_um), return_indices=False)
    seeding = classical_seeding_3d(scale, foreground, seeds, nucleus_um)
    return _watershed_from_seeds(distance, _seed_markers(distance, mask, scale, seeding), mask)


def _planes_with_signal(vol: np.ndarray, smoothed: np.ndarray, mask: np.ndarray, sigma: tuple) -> np.ndarray:
    """Which planes of *vol* hold foreground of their own: a bool per plane, True where the plane smoothed in XY only (the XY
    part of *sigma*, nothing spread onto it from its neighbours along Z) reaches the threshold the volume's *mask* was cut at
    (the dimmest smoothed voxel *mask* kept, so the method, and Li's or Otsu's choice, are the mask's own).

    Both halves matter, and the rule this replaces had neither. It judged a plane by **any one raw voxel** against a threshold
    worked out **again on the raw volume**: camera noise at a tenth of the signal put three noise voxels of a background plane
    over it, so the plane was kept and two nuclei grew into it; and a raw threshold lies far above the smoothed one where nuclei
    fade with depth (38.4 against 19.2 on nuclei of 100 over planes 0-2 and 30 over planes 3-5, background 7), so the dim half
    of every nucleus was deleted. Smoothing in XY removes single-voxel noise; the mask's own threshold keeps a faded plane."""
    if not np.any(mask):
        return np.zeros(vol.shape[0], dtype=bool)
    threshold = float(smoothed[mask].min())
    planar = ndi.gaussian_filter(vol, (0.0, *sigma[1:]), mode="nearest")
    return (planar >= threshold).any(axis=(1, 2))


def _seeds(distance: np.ndarray, mask: np.ndarray, scale) -> np.ndarray:
    """One marker per distance peak, as an ``int32`` label image: the voxels of *mask* whose distance equals the largest within
    :func:`peak_footprint`, joined by 3 x 3 x 3 connectivity so that a flat top is **one** seed. A nucleus taller than the
    stack has a distance that is flat along Z; taking each voxel of that plateau as a peak would cut it into one cell per plane
    (``peak_local_max`` does, with its one-voxel minimum spacing). The window is clamped at the volume's edge, and
    the border is not excluded as the 2-D path excludes its spacing: a nucleus cut by the first or last plane keeps its seed
    (otherwise it would get no marker and, with a mask-limited watershed, no label).

    The footprint is hundreds of thousands of voxels at a fine pixel size (about 53,000 at 0.202 um pixels and 1 um planes), so a
    maximum filter over it is neither fast nor small (it did not finish in 16 GB). The same set is found in two steps: a
    separable box filter over the box inscribed in the footprint keeps the voxels that are the largest there (a voxel that is not
    the largest of a part of the footprint is not the largest of it), and only those are compared with the whole footprint, by
    the window of the volume it covers, which the volume's edge clips exactly as a clamped filter would (the ellipsoid contains
    every offset shrunk along an axis). The voxels that survive are then kept only where they are regional maxima of the
    distance (:func:`skimage.morphology.local_maxima`, plateaus included): a flat top that continues, level or rising, into a
    higher voxel is part of that voxel's cell, however far along Z that voxel is."""
    fp = peak_footprint(scale)
    reach = tuple(n // 2 for n in fp.shape)
    inner = tuple(2 * int(r / math.sqrt(3.0)) + 1 for r in reach)
    keep = (distance == ndi.maximum_filter(distance, size=inner, mode="nearest")) & mask
    tops = np.zeros(mask.shape, dtype=bool)
    for z, y, x in np.argwhere(keep):
        lo = [max(0, c - r) for c, r in zip((z, y, x), reach)]
        hi = [min(n, c + r + 1) for c, r, n in zip((z, y, x), reach, mask.shape)]
        window = distance[lo[0]:hi[0], lo[1]:hi[1], lo[2]:hi[2]]
        inside = fp[lo[0] - z + reach[0]:hi[0] - z + reach[0], lo[1] - y + reach[1]:hi[1] - y + reach[1],
                    lo[2] - x + reach[2]:hi[2] - x + reach[2]]
        tops[z, y, x] = distance[z, y, x] >= window[inside].max()
    # A voxel that is the largest within the footprint is a seed only if it is also the top of a hill: the flat of equal distance
    # it belongs to (3 x 3 x 3 connected) has no neighbour that is higher. A column deeper than the footprint reaches along Z, whose
    # edge voxels are higher than the rest, has its plateau cut by the footprint: the end of the plateau farthest from the high
    # voxels is the largest within its own reach and would be a second seed, cutting one connected column into two cells that
    # overlap in XY, although the distance never falls between them.
    tops &= local_maxima(distance, connectivity=3, allow_borders=True)
    return ndi.label(tops, structure=np.ones((3, 3, 3)), output=np.int32)[0]


def _spacing_seeds(distance: np.ndarray, mask: np.ndarray, scale, seeding: ClassicalSeeding) -> np.ndarray:
    """The ``spacing`` seed rule: one marker per distance maximum that is the largest within :data:`SEED_SPACING_UM`. A plane uses
    ``peak_local_max`` with ``seeding.seed_spacing_px`` (the 5 pixels of a run that does not know its pixel size, else the
    micrometre spacing in pixels), which leaves out a peak within that many pixels of the image border; a volume uses :func:`_seeds`,
    the flat-topped maxima within :func:`peak_footprint` of *scale*. Two touching nuclei closer than the spacing get one marker, so
    they come out as one object."""
    if distance.ndim == 3:
        return _seeds(distance, mask, scale)
    from skimage.feature import peak_local_max

    markers = np.zeros(distance.shape, dtype=np.int32)
    for i, (y, x) in enumerate(peak_local_max(distance, min_distance=seeding.seed_spacing_px, labels=mask), start=1):
        markers[y, x] = i
    return markers


def _h_maxima_seeds(distance: np.ndarray, mask: np.ndarray, scale, seeding: ClassicalSeeding) -> np.ndarray:
    """The ``h_maxima`` seed rule: a marker for each maximum of the distance map that stands at least ``h`` above the saddle to any
    higher one (``skimage.morphology.h_maxima``), joined by full connectivity so a flat top is one marker. ``h`` is
    :func:`seed_h_um` of the run's nucleus diameter (:attr:`ClassicalSeeding.h_um`): a volume's distance is already in
    micrometres; a plane's is in pixels, so ``h`` is converted with its pixel size (:data:`SEED_H_PX_UNKNOWN` pixel when the run
    does not know it, whatever the nucleus diameter). Needs no spacing: touching nuclei are split wherever their contact is narrower than they are wide by ``h``, so nuclei much
    smaller than the diameter ``h`` was derived from may stay joined.

    Every connected piece of the mask that holds no such maximum (a nucleus smaller than ``h`` across, or a border-cut one that
    stands less than ``h`` above the band) still gets one marker, at its distance maximum, so this rule only ever **adds** splits to
    what one marker per object would give: it never drops an object the ``spacing`` rule would seed.

    A plane keeps the border handling the ``spacing`` rule has, which is a narrowed search and not a dropped marker:
    ``peak_local_max`` with ``labels`` zeroes the band of ``seeding.seed_spacing_px`` pixels along the image's edge and looks for
    peaks in what is left of the mask, so a nucleus cut by the border is seeded (at the inner edge of the band) and an object that
    lies wholly within the band gets no marker and no label. The plane's markers are therefore those of the distance map cropped by
    that band. A volume is not cropped (as :func:`_seeds` does not)."""
    h = seeding.h_um if distance.ndim == 3 else seeding.h_px
    structure = np.ones((3,) * distance.ndim)
    if distance.ndim == 3:
        distance = distance.astype(np.float32)      # the reconstruction's working arrays are this dtype: half the memory of float64
        return _dome_markers(h_maxima(distance, h), distance, mask, h, structure)
    markers = np.zeros(distance.shape, dtype=np.int32)
    band = seeding.seed_spacing_px
    inner = (slice(band, -band), slice(band, -band))
    if 2 * band < min(distance.shape):
        markers[inner] = _dome_markers(h_maxima(distance[inner], h), distance[inner], mask[inner], h, structure)
    return markers


def _dome_markers(h_tops: np.ndarray, distance: np.ndarray, mask: np.ndarray, h: float, structure: np.ndarray) -> np.ndarray:
    """The markers of *h_tops* (``h_maxima`` of *distance* at depth *h*) inside *mask*, one per dome (:func:`_join_equal_tops`),
    with a marker for every piece of the mask that has none (:func:`_with_lone_objects`)."""
    tops = _with_lone_objects(h_tops & mask, distance, mask, structure)
    return _join_equal_tops(ndi.label(tops, structure=structure, output=np.int32)[0], distance, h, structure)


def _join_equal_tops(tops: np.ndarray, distance: np.ndarray, h: float, structure: np.ndarray) -> np.ndarray:
    """*tops*, the labelled ``h_maxima`` patches of a plane's or a volume's *distance*, renumbered so that the tops of one dome share one
    marker.

    ``skimage.morphology.h_maxima`` answers the pixels whose residue over the reconstruction of ``distance - h`` is at least *h*. A
    top that has a higher neighbour is kept only when the dip between them is at least *h* deep, which is the rule. But two
    separate patches of the **same** height each have a residue of exactly *h* whatever lies between them, so both are kept even
    when the dip between them is a hair. Labelling the patches one by one then seeds one cell per patch and the watershed cuts the
    nucleus with a straight line. Equal heights are the ordinary case wherever the distance is flat at its top, and on a whole
    volume it is flat by construction: a nucleus cut by the stack's first or last plane has a distance capped by its depth in Z
    (exactly 3.0 um for a nucleus on planes 0-2 at 1 um steps), so a patchy deepest plane breaks the cap into islands of equal
    height. Measured on the public CHO stacks with the sample's preset (``expected_nucleus_um`` 10, h = 1 um), that split 11 of
    the truth's 137 nuclei over the first ten timepoints of both sequences; raising *h* to 2 um still left 7 split.

    So patches of equal height (to float rounding) are joined into one marker when they are connected through voxels whose
    distance is at least that height less *h*, which is the dip being no deeper than *h*. Patches of different heights keep
    ``h_maxima``'s answer, so touching nuclei whose tops differ split exactly as before. The voxels seeded are those ``h_maxima``
    gave (with :func:`_with_lone_objects`); only their numbering changes.

    A plane has the same defect: its distance is a pixel distance whose values are square roots of whole numbers, so equal peaks
    are common, and on the maximum projection of the same CHO stacks 6 nuclei were cut in two over dips of 0.2 to 0.6 px against
    h = 4.95 px. The 2-D touching-pair measurements in :data:`SEED_H_FRACTION` were re-taken with the join."""
    n = int(tops.max())
    if n < 2:
        return tops
    ids = np.arange(1, n + 1)
    heights = np.asarray(ndi.maximum(distance, tops, ids), dtype=np.float64)
    parent = np.arange(n + 1)

    def root(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return int(i)

    done = np.zeros(n, dtype=bool)
    for i in range(n):
        if done[i]:
            continue
        same = np.isclose(heights, heights[i], rtol=1e-5, atol=1e-6) & ~done
        done |= same
        if same.sum() < 2:
            continue
        level = heights[same].min() - h - 1e-5 * max(1.0, abs(float(heights[i])))      # "at least", to float rounding
        regions = ndi.label(distance >= level, structure=structure, output=np.int32)[0]
        first_of_region: dict[int, int] = {}
        for k in ids[same]:
            region = int(regions[tuple(np.argwhere(tops == k)[0])])
            if region in first_of_region:
                parent[root(int(k))] = root(first_of_region[region])
            else:
                first_of_region[region] = int(k)
    roots = np.array([root(i) for i in range(n + 1)])
    _, dense = np.unique(roots, return_inverse=True)        # 0 stays 0 (it is its own root and the smallest)
    return dense.astype(np.int32)[tops]


def _with_lone_objects(tops: np.ndarray, distance: np.ndarray, mask: np.ndarray, structure: np.ndarray) -> np.ndarray:
    """*tops* (the h-maxima inside *mask*) plus the single voxel of greatest *distance* of each connected piece of *mask* that holds
    none (it has no dip as deep as ``h``, so it is one object)."""
    tops = tops.astype(bool)        # ``h_maxima`` answers 0 / 1 integers, which would index and not mask
    pieces, n = ndi.label(mask, structure=structure)
    unseeded = np.setdiff1d(np.arange(1, n + 1), pieces[tops])
    if unseeded.size:
        at = np.atleast_2d(np.array(ndi.maximum_position(distance, pieces, unseeded)))
        tops[tuple(at.T)] = True
    return tops


@dataclass(frozen=True)
class SeedMethod:
    """One seed rule and everything the rest of the application needs to know about it, declared where the rule is registered so
    that no caller names a rule to find out: how it places markers (*place*), the entries it adds to the run's record
    (*record* and *record_entries*, the names of those entries), which of them key the run (*keyed*, a subset of the entries: the
    ones that decide the labels and are not derived from another keyed value), and which :data:`pipeline.zstack_volume.VOLUME_PEAK_FACTOR`
    entry sizes a whole-volume run of it (*volume_peak_key*)."""

    place: Callable[[np.ndarray, np.ndarray, object, ClassicalSeeding], np.ndarray]
    volume_peak_key: str
    record: Callable[[ClassicalSeeding], dict] = lambda seeding: {}
    record_entries: tuple[str, ...] = ()
    keyed: tuple[str, ...] = ()


#: The seed rules, by the name the run records and ``--classical_seeds`` takes. The only place seeds are chosen and the only place a
#: rule's record entries, key entries and memory factor are stated (``ClassicalSeeding.record``, ``util.settings_digest`` and
#: ``pipeline.zstack_volume.peak_key`` read them from here). Adding a rule is one function above and one entry here.
SEED_METHODS: dict[str, SeedMethod] = {
    "spacing": SeedMethod(_spacing_seeds, volume_peak_key="classical_3d_spacing"),
    "h_maxima": SeedMethod(
        _h_maxima_seeds, volume_peak_key="classical_3d_h_maxima",
        record=lambda seeding: {"nucleus_um": seeding.nucleus_um, "h_um": seeding.h_um, "h_px": seeding.h_px},
        record_entries=("nucleus_um", "h_um", "h_px"),
        keyed=("h_um",)),       # h in micrometres decides the labels; it is SEED_H_FRACTION x D / 2, and h_px follows the pixel size
}


def _seed_markers(distance: np.ndarray, mask: np.ndarray, scale, seeding: ClassicalSeeding) -> np.ndarray:
    """The marker image of the rule *seeding* names (:data:`SEED_METHODS`) over *distance*: the one caller of a registry entry."""
    return SEED_METHODS[_seed_rule(seeding.seeds)].place(distance, mask, scale, seeding)
