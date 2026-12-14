"""The sentences that say why a dataset's distances cannot be in three dimensions, and the one rule that picks them.

Qt-free, and in ``util`` because two sides need the same words: the tracking step (``pipeline.tracking``) writes the sentence
into a well's record, and the Spatial page (``review.features.spatial.distances_compute``) shows it for the open dataset. Both
ask :func:`reason_3d`, so a run whose Z step or pixel size is missing is told the same thing wherever it is read.
"""

from __future__ import annotations

NO_Z_STEP = "3-D distances need the Z step, which is not recorded."
NO_PIXEL_SIZE = "3-D distances need the pixel size, which is not recorded."
NO_SCALE = "3-D distances need the Z step and the pixel size, which are not recorded."
UNEVEN_PLANES = "3-D distances need one Z step, and the planes kept are not evenly spaced."


def reason_3d(*, no_step: bool, no_pixel: bool, uneven: bool = False) -> str | None:
    """Why 3-D distances cannot be computed, or ``None`` when they can.

    *no_step* and *no_pixel* say which scale is not stated. *uneven* says the planes kept have no one spacing, which is named
    first (no Z step entered would help) with the pixel size's sentence after it when that is missing too. Both scales missing
    is one sentence (:data:`NO_SCALE`), and one missing is that scale's own."""
    if uneven:
        reasons = [UNEVEN_PLANES] + ([NO_PIXEL_SIZE] if no_pixel else [])
    elif no_step and no_pixel:
        reasons = [NO_SCALE]
    else:
        reasons = ([NO_Z_STEP] if no_step else []) + ([NO_PIXEL_SIZE] if no_pixel else [])
    return " ".join(reasons) or None
