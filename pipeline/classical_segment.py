"""The classical (label-free) segmenter: Li (minimum cross-entropy) threshold plus a distance-transform watershed (Qt-free).

:func:`segment_classical` works on one 2-D plane; :func:`segment_classical_3d` is the same recipe on a whole ``ZYX`` volume,
with the distance measured in micrometres so that a stack whose planes are further apart than its pixels is not read as if it
were isotropic. They live here, and not in ``process_microscopy``, because the whole-volume path uses both
(``pipeline.zstack_volume``) and the orchestrator is held to a line budget.
"""

from __future__ import annotations

import math
from typing import NamedTuple

import numpy as np
from scipy import ndimage as ndi
from skimage.filters import threshold_li
from skimage.segmentation import watershed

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

#: The threshold method the foreground is cut with, as the run's record states it (``classical_seeding.threshold``) and its
#: settings key names it. Minimum cross-entropy (Li), which is CellProfiler's default global threshold. A record with no
#: ``threshold`` entry was made when the segmenter used Otsu.
THRESHOLD_LI = "li"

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

    def record(self) -> dict:
        """The block the run states in ``pipeline_info.json`` (``classical_seeding``): which basis was used, each value, and the
        threshold method (``threshold``; a block without that entry was made with Otsu).
        A whole-volume run's block also states the Z reach in planes and the Z sigma (``seed_spacing_px`` and
        ``smoothing_sigma_px`` are its XY values)."""
        um = self.basis == BASIS_MICROMETRES
        block = {"basis": self.basis, "pixel_size_um": self.pixel_size_um,
                 "seed_spacing_um": SEED_SPACING_UM if um else None,
                 "smoothing_sigma_um": SMOOTHING_SIGMA_UM if um else None,
                 "seed_spacing_px": self.seed_spacing_px, "smoothing_sigma_px": self.smoothing_sigma_px,
                 "threshold": THRESHOLD_LI}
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


def classical_seeding(pixel_size_um: float | None) -> ClassicalSeeding:
    """The seeding for an image of *pixel_size_um* micrometres per pixel: :data:`SEED_SPACING_UM` and :data:`SMOOTHING_SIGMA_UM`
    converted to pixels (the spacing at least one), or, when the pixel size is not known (``None``, zero, negative or not a
    number), :data:`PEAK_MIN_DISTANCE_PX` and no smoothing, which is what the segmenter did before it read the pixel size."""
    if pixel_size_um is None or not (math.isfinite(pixel_size_um) and pixel_size_um > 0):
        return ClassicalSeeding(BASIS_PIXELS, None, PEAK_MIN_DISTANCE_PX, 0.0)
    px = _px(pixel_size_um)
    return ClassicalSeeding(BASIS_MICROMETRES, float(pixel_size_um), px.spacing, px.sigma)


def classical_seeding_3d(scale) -> ClassicalSeeding:
    """The seeding of a whole-volume run at *scale* (every length known): :func:`classical_seeding` for XY, with the footprint's
    reach in planes and the smoothing's sigma along Z, the values :func:`segment_classical_3d` uses."""
    z = _px(scale.z_um)
    return classical_seeding(scale.x_um)._replace(seed_reach_z_planes=z.spacing, smoothing_sigma_z_px=z.sigma)


def _foreground(img: np.ndarray) -> np.ndarray:
    """The foreground of *img* (any dimension) by Li's minimum cross-entropy threshold (:data:`THRESHOLD_LI`): one threshold over
    everything given, so a dim plane of a stack is judged against the stack and not against itself. The one place both the 2-D
    and the 3-D segmenter threshold. ``threshold_li`` iterates from the mean of the image to a tolerance it derives from the
    image's own grey-level spacing, so the same pixels give the same threshold on every run and no starting value or tolerance
    is passed. A constant image has no threshold (``threshold_li`` returns its one value, and an image that cannot be thresholded at all
    uses its mean), so nothing is foreground."""
    try:
        thresh = threshold_li(img)
    except ValueError:
        thresh = float(np.mean(img))
    return img > thresh


def _watershed_from_seeds(distance: np.ndarray, markers: np.ndarray, mask: np.ndarray) -> np.ndarray:
    """The labels of *mask* grown from *markers* over the negated *distance* (``int32``); with no marker at all (a single
    blob with no distance peak) the mask's connected components. The one tail both segmenters end in."""
    from skimage.measure import label as _label

    if markers.max() == 0:
        return _label(mask).astype(np.int32)
    return np.asarray(watershed(-distance, markers=markers, mask=mask), dtype=np.int32)


def segment_classical(image: np.ndarray, pixel_size_um: float | None = None) -> np.ndarray:
    """Label-free segmentation by Li (minimum cross-entropy) threshold + distance-transform watershed.

    Splits touching objects without any deep-learning model: Li's threshold (via
    ``threshold_li``, CellProfiler's default global threshold) gives the foreground mask; the EDT peaks seed a
    watershed (both already imported for the seeded-watershed mode). Reads the
    designated phase channel. No new dependency.

    With *pixel_size_um* the image is smoothed (:data:`SMOOTHING_SIGMA_UM`) before it is thresholded and a seed is the largest
    distance peak within :data:`SEED_SPACING_UM`, both converted to pixels (:func:`classical_seeding`), so a nucleus is one
    object at any magnification. Without it, no smoothing and 5 pixels, exactly as before the pixel size was read.
    """
    from skimage.feature import peak_local_max
    seeding = classical_seeding(pixel_size_um)
    img = np.asarray(image, dtype=np.float32)
    if seeding.smoothing_sigma_px:
        img = ndi.gaussian_filter(img, seeding.smoothing_sigma_px, mode="nearest")
    mask = _foreground(img)
    if not np.any(mask):
        return np.zeros(img.shape, dtype=np.int32)
    distance = ndi.distance_transform_edt(mask)
    # Seed one marker per local distance maximum (≈ one per object).
    coords = peak_local_max(distance, min_distance=seeding.seed_spacing_px, labels=mask)
    markers = np.zeros(distance.shape, dtype=np.int32)
    for i, (y, x) in enumerate(coords, start=1):
        markers[y, x] = i
    return _watershed_from_seeds(distance, markers, mask)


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


def segment_classical_3d(volume: np.ndarray, scale) -> np.ndarray:
    """Label-free segmentation of a whole ``ZYX`` *volume*: an ``int32`` label image of the same shape, 0 for background.

    The 2-D recipe, run on the volume with no plane linking: Li's threshold over the whole volume; the Euclidean distance transform of
    the foreground **in micrometres** (``sampling`` is the scale's ``z_um, y_um, x_um``, so a distance in Z is not read as the
    same number of pixels in XY); one marker for each flat-topped maximum of that distance within :func:`peak_footprint`
    (:func:`_seeds`: a plateau is one seed, so a nucleus taller than the stack is one cell and not one per plane); a watershed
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

    The threshold is Li's, not Otsu's (tracker row P22, ``tests/test_zstack_public_classical_seeding.py``). Measured on the public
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
    """
    if None in (scale.z_um, scale.y_um, scale.x_um):
        raise ValueError("segment_classical_3d needs the Z step and the pixel size; plan_volume falls back to linking without.")
    vol = np.asarray(volume, dtype=np.float32)
    if vol.ndim != 3:
        raise ValueError(f"segment_classical_3d takes a ZYX volume, got shape {vol.shape}")
    sigma = tuple(_px(um).sigma for um in (scale.z_um, scale.y_um, scale.x_um))
    mask = _foreground(ndi.gaussian_filter(vol, sigma, mode="nearest"))     # smoothed in micrometres, like the 2-D path's
    if not np.any(mask):
        return np.zeros(vol.shape, dtype=np.int32)
    distance = ndi.distance_transform_edt(mask, sampling=(scale.z_um, scale.y_um, scale.x_um), return_indices=False)
    return _watershed_from_seeds(distance, _seeds(distance, mask, scale), mask)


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
    every offset shrunk along an axis)."""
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
    return ndi.label(tops, structure=np.ones((3, 3, 3)), output=np.int32)[0]
