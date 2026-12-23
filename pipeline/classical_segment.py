"""The classical (label-free) segmenter: Otsu threshold plus a distance-transform watershed (Qt-free).

:func:`segment_classical` works on one 2-D plane; :func:`segment_classical_3d` is the same recipe on a whole ``ZYX`` volume,
with the distance measured in micrometres so that a stack whose planes are further apart than its pixels is not read as if it
were isotropic. They live here, and not in ``process_microscopy``, because the whole-volume path uses both
(``pipeline.zstack_volume``) and the orchestrator is held to a line budget.
"""

from __future__ import annotations

import numpy as np
from scipy import ndimage as ndi
from skimage.filters import threshold_otsu
from skimage.segmentation import watershed

#: The 2-D segmenter's ``peak_local_max(min_distance=...)``, in pixels. The 3-D footprint's XY semi-axes are this many pixels
#: and its Z semi-axis is the same physical reach in planes.
PEAK_MIN_DISTANCE_PX = 5


def _foreground(img: np.ndarray) -> np.ndarray:
    """The Otsu foreground of *img* (any dimension): one threshold over everything given, so a dim plane of a stack is judged
    against the stack and not against itself. A constant image, which has no threshold, uses its mean (so nothing is
    foreground)."""
    try:
        thresh = threshold_otsu(img)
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


def segment_classical(image: np.ndarray) -> np.ndarray:
    """Label-free segmentation by Otsu threshold + distance-transform watershed.

    Splits touching objects without any deep-learning model: Otsu (via
    ``threshold_otsu``) gives the foreground mask; the EDT peaks seed a
    watershed (both already imported for the seeded-watershed mode). Reads the
    designated phase channel. No new dependency.
    """
    from skimage.feature import peak_local_max
    img = np.asarray(image, dtype=np.float32)
    mask = _foreground(img)
    if not np.any(mask):
        return np.zeros(img.shape, dtype=np.int32)
    distance = ndi.distance_transform_edt(mask)
    # Seed one marker per local distance maximum (≈ one per object).
    coords = peak_local_max(distance, min_distance=5, labels=mask)
    markers = np.zeros(distance.shape, dtype=np.int32)
    for i, (y, x) in enumerate(coords, start=1):
        markers[y, x] = i
    return _watershed_from_seeds(distance, markers, mask)


def peak_footprint(scale) -> np.ndarray:
    """The ellipsoidal neighbourhood a distance peak must be the maximum of, as a boolean ``ZYX`` array.

    The 2-D segmenter keeps the maxima that are the largest within 5 pixels. The same physical reach in a volume is 5 pixels
    in XY and ``max(1, round(5 * x_um / z_um))`` planes in Z (a finer Z than XY gives a longer reach in planes, a coarser one a
    shorter, never under one), so the footprint is an ellipsoid with those semi-axes."""
    rxy = PEAK_MIN_DISTANCE_PX
    rz = max(1, round(rxy * scale.x_um / scale.z_um))
    z, y, x = np.ogrid[-rz:rz + 1, -rxy:rxy + 1, -rxy:rxy + 1]
    return (z / rz) ** 2 + (y / rxy) ** 2 + (x / rxy) ** 2 <= 1.0


def segment_classical_3d(volume: np.ndarray, scale) -> np.ndarray:
    """Label-free segmentation of a whole ``ZYX`` *volume*: an ``int32`` label image of the same shape, 0 for background.

    The 2-D recipe, run on the volume with no plane linking: Otsu over the whole volume; the Euclidean distance transform of
    the foreground **in micrometres** (``sampling`` is the scale's ``z_um, y_um, x_um``, so a distance in Z is not read as the
    same number of pixels in XY); one marker for each flat-topped maximum of that distance within :func:`peak_footprint`
    (:func:`_seeds`: a plateau is one seed, so a nucleus taller than the stack is one cell and not one per plane); a watershed
    of the negated distance from those markers inside the foreground. There is always a seed when there is foreground (the
    global distance maximum equals its own window's), so the no-seed fallback of :func:`_watershed_from_seeds` is reached from
    the 2-D segmenter only. The border is not excluded when seeds are taken, as the 2-D path excludes five pixels: a nucleus cut by the
    first or last plane keeps its seed, and would otherwise get no marker and no label.

    Where it differs from the 2-D segmenter: two touching balls of equal radius whose distance maxima tie exactly are split
    here, and the 2-D segmenter's ``min_distance=5`` may merge them. Measured on balls of 5 um radius (planes 0.5 um, pixels
    0.65 um) with centres 2, 3 and 4 um apart (3.1, 4.6 and 6.2 px): two cells in 3-D, one in 2-D at the middle plane; from 5 um
    (7.7 px) both give two, and cylinders through every plane agree at every spacing tried.

    *scale* is a :class:`pipeline.zstack_volume.VolumeScale` with every length known; a run that lacks one is planned as plane
    linking (``plan_volume``) and never reaches here.

    Memory and time, measured with ``tracemalloc`` (one run each, in the development container, at ``VolumeScale(0.5, 0.65,
    0.65)``). On a ``float32`` volume of faint noise holding 16 balls of 8 um radius per 512 x 512 pixels: 50.0 bytes a voxel
    at the peak, whatever the size, which is 577 MB and 20.0 s for ``(11, 1024, 1024)`` and 2,307 MB and 120 s for
    ``(11, 2048, 2048)`` (629 objects). The distance transform alone, with ``return_indices=False``, peaks at the same 50.0
    bytes a voxel, so it is the whole of the segmenter's peak (its working arrays, not its returned distance, are the cost).
    On a volume of uniform noise, which Otsu makes half foreground and so a few thousand tiny cells per 256 x 256: 0.3 s at
    ``(11, 128, 128)`` (1,525 cells), 1.3 s at 256 (6,048) and 34 s at 1024 (94,512), the same 50.0 bytes a voxel.
    ``pipeline.zstack_volume.VOLUME_PEAK_FACTOR`` holds what a run is sized on.
    """
    if None in (scale.z_um, scale.y_um, scale.x_um):
        raise ValueError("segment_classical_3d needs the Z step and the pixel size; plan_volume falls back to linking without.")
    vol = np.asarray(volume, dtype=np.float32)
    if vol.ndim != 3:
        raise ValueError(f"segment_classical_3d takes a ZYX volume, got shape {vol.shape}")
    mask = _foreground(vol)
    if not np.any(mask):
        return np.zeros(vol.shape, dtype=np.int32)
    distance = ndi.distance_transform_edt(mask, sampling=(scale.z_um, scale.y_um, scale.x_um), return_indices=False)
    return _watershed_from_seeds(distance, _seeds(distance, mask, scale), mask)


def _seeds(distance: np.ndarray, mask: np.ndarray, scale) -> np.ndarray:
    """One marker per distance peak, as an ``int32`` label image: the voxels of *mask* whose distance equals the largest within
    :func:`peak_footprint`, joined by 3 x 3 x 3 connectivity so that a flat top is **one** seed. A nucleus taller than the
    stack has a distance that is flat along Z; taking each voxel of that plateau as a peak would cut it into one cell per plane
    (``peak_local_max`` does, with its one-voxel minimum spacing). The window is clamped at the volume's edge (``nearest``), and
    the border is not excluded as the 2-D path excludes five pixels: a nucleus cut by the first or last plane keeps its seed
    (otherwise it would get no marker and, with a mask-limited watershed, no label)."""
    tops = (distance == ndi.maximum_filter(distance, footprint=peak_footprint(scale), mode="nearest")) & mask
    return ndi.label(tops, structure=np.ones((3, 3, 3)), output=np.int32)[0]
