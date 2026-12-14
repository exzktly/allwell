"""The sentences that say why a dataset's distances cannot be in three dimensions, and the one rule that picks them.

Qt-free, and in ``util`` because two sides need the same words: the tracking step (``pipeline.tracking``) writes the sentence
into a well's record, and the Spatial page (``review.features.spatial.distances_compute``) shows it for the open dataset. Both
ask :func:`reason_3d`, so a run whose Z step or pixel size is missing is told the same thing wherever it is read.
"""

from __future__ import annotations

NO_Z_STEP = "3-D distances need the Z step, which is not recorded."
NO_PIXEL_SIZE = "3-D distances need the pixel size, which is not recorded."
NO_SCALE = "3-D distances need the Z step and the pixel size, which are not recorded."


def reason_3d(*, no_step: bool, no_pixel: bool) -> str | None:
    """Why 3-D distances cannot be computed, or ``None`` when they can.

    *no_step* and *no_pixel* say which scale is not stated. Both missing is one sentence (:data:`NO_SCALE`), and one
    missing is that scale's own. A cut whose kept planes are not evenly spaced is not a reason: micrometres per original
    plane index (:func:`util.acquisition_record.um_per_plane_index`) do not need the planes to be."""
    if no_step and no_pixel:
        reasons = [NO_SCALE]
    else:
        reasons = ([NO_Z_STEP] if no_step else []) + ([NO_PIXEL_SIZE] if no_pixel else [])
    return " ".join(reasons) or None
