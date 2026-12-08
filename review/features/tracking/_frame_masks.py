"""Reading one field-frame's label image for the editor: the one call whose body row E3 replaces.

:func:`frame_mask` is what the editor draws outlines from and what ``controller.preview_mask_ops`` judges a proposed
operation against. **Today it is the original label image** (``review.data.frame_load.load_mask_array``) with the
frame's already-saved mask operations applied to it through ``review.domain.mask_edits.apply_mask_edits``, because the
track store does not apply the mask edits file yet (row E1). When the effective-mask function of row E3 exists, the body
of :func:`frame_mask` becomes a call to it and nothing that calls this changes.

``load_mask_array`` reads from a dict that a *channel* read of the well fills as a side effect, so the first mask of a
well primes it with the well's first channel (the viewer's channel list). *cache* is the caller's: an editor keeps one
for as long as it is open, so only the first frame of a well pays for the scan.
"""

from __future__ import annotations

import numpy as np

from review.data import frame_load
from review.domain.mask_edits import apply_mask_edits
from review.features.tracking.viewer_view import popup_channels


def original_mask(ctx, cache: dict, well: str, fov: str, timepoint: str) -> np.ndarray | None:
    """The label image the pipeline wrote for ``(well, fov, timepoint)``, or ``None`` when it is not on this machine."""
    if (well, "__mask__", "raw") not in cache:
        channels = popup_channels(ctx)
        if channels:
            frame_load.load_well_channel(ctx, cache, well, channels[0].lower())
    return frame_load.load_mask_array(ctx, cache, well, timepoint, fov)


def frame_mask(ctx, cache: dict, well: str, fov: str, timepoint: str, saved_ops: list[dict],
               checksum: str | None) -> np.ndarray | None:
    """The label image of one field-frame as the editor shows it: the original with *saved_ops* (this frame's, in file
    order) applied, each judged against *checksum* (``None``: not checked). ``None`` when the original is not there."""
    mask = original_mask(ctx, cache, well, fov, timepoint)
    if mask is None or not saved_ops:
        return mask
    return apply_mask_edits(mask, saved_ops, checksum)[0]
