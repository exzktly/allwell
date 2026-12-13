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


def segment_classical(image: np.ndarray) -> np.ndarray:
    """Label-free segmentation by Otsu threshold + distance-transform watershed.

    Splits touching objects without any deep-learning model: Otsu (via
    ``threshold_otsu``) gives the foreground mask; the EDT peaks seed a
    watershed (both already imported for the seeded-watershed mode). Reads the
    designated phase channel. No new dependency.
    """
    from skimage.feature import peak_local_max
    from skimage.measure import label as _label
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
    if markers.max() == 0:
        # No peaks (e.g. a single blob) — fall back to connected components.
        return _label(mask).astype(np.int32)
    labels = watershed(-distance, markers=markers, mask=mask)
    return np.asarray(labels, dtype=np.int32)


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
    same number of pixels in XY); one marker at each maximum of that distance within :func:`peak_footprint`; a watershed of the
    negated distance from those markers inside the foreground. A volume with foreground but no peak (a single blob) is its
    connected components. The border is not excluded when peaks are taken, as the 2-D path excludes five pixels: a nucleus
    seen only in the first or last plane would otherwise get no marker and no label.

    *scale* is a :class:`pipeline.zstack_volume.VolumeScale` with every length known; a run that lacks one is planned as plane
    linking (``plan_volume``) and never reaches here.

    Memory, measured with ``tracemalloc`` (one run each, in the development container, on a ``float32`` volume of faint noise
    holding 16 balls of 8 um radius per 512 x 512 pixels, at ``VolumeScale(0.5, 0.65, 0.65)``): 50.0 bytes a voxel at the
    peak, whatever the size, which is 577 MB for an ``(11, 1024, 1024)`` volume (198 objects) and 2,307 MB for an
    ``(11, 2048, 2048)`` one (823 objects, 159 s). The distance transform alone, called as here with ``return_indices=False``
    and ``sampling``, peaks at the same 50.0 bytes a voxel, so it is the whole of the segmenter's peak. ``return_indices=False`` is
    passed and the peak is still 50 bytes a voxel, so the transform's working arrays, not its returned distance, are the cost.
    ``pipeline.zstack_volume.VOLUME_PEAK_FACTOR`` holds what a run is sized on.
    """
    from skimage.feature import peak_local_max
    from skimage.measure import label as _label

    if None in (scale.z_um, scale.y_um, scale.x_um):
        raise ValueError("segment_classical_3d needs the Z step and the pixel size; plan_volume falls back to linking without.")
    vol = np.asarray(volume, dtype=np.float32)
    if vol.ndim != 3:
        raise ValueError(f"segment_classical_3d takes a ZYX volume, got shape {vol.shape}")
    mask = _foreground(vol)
    if not np.any(mask):
        return np.zeros(vol.shape, dtype=np.int32)
    distance = ndi.distance_transform_edt(mask, sampling=(scale.z_um, scale.y_um, scale.x_um), return_indices=False)
    coords = peak_local_max(distance, footprint=peak_footprint(scale), labels=mask, exclude_border=False)
    if len(coords) == 0:
        return _label(mask).astype(np.int32)
    markers = np.zeros(vol.shape, dtype=np.int32)
    markers[tuple(coords.T)] = np.arange(1, len(coords) + 1, dtype=np.int32)
    return np.asarray(watershed(-distance, markers=markers, mask=mask), dtype=np.int32)
