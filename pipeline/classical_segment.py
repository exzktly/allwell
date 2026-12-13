"""The classical (label-free) segmenter: Otsu threshold plus a distance-transform watershed, on one 2-D plane (Qt-free).

It lives here, and not in ``process_microscopy``, because the whole-volume path segments each plane with it
(``pipeline.zstack_volume``) and the orchestrator is held to a line budget.
"""

from __future__ import annotations

import numpy as np
from scipy import ndimage as ndi
from skimage.filters import threshold_otsu
from skimage.segmentation import watershed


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
    try:
        thresh = threshold_otsu(img)
    except ValueError:
        thresh = float(np.mean(img))
    mask = img > thresh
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
