"""Reading one field-frame's label image for the editor.

:func:`frame_mask` is what the editor draws outlines from and what ``controller.preview_mask_ops`` judges a proposed
operation against: the frame's **effective** label image, the original with the saved mask corrections applied, through
the one effective-mask function (``review.data.effective_mask.load_effective_mask``) that the track viewer and the store
also read, so the editor, the viewer and a preview never disagree about a frame's pixels.

``load_mask_array`` reads from a dict that a *channel* read of the well fills as a side effect, so the first mask of a
well primes it with the well's first channel (the viewer's channel list). *cache* is the caller's: an editor keeps one
for as long as it is open, so only the first frame of a well pays for the scan.
"""

from __future__ import annotations

import numpy as np

from review.data import frame_load
from review.data.effective_mask import load_effective_mask
from review.features.tracking.viewer_view import popup_channels


def _prime(ctx, cache: dict, well: str) -> None:
    """Fill *cache* with the well's image listing, which a channel read does as a side effect."""
    if (well, "__mask__", "raw") not in cache:
        channels = popup_channels(ctx)
        if channels:
            frame_load.load_well_channel(ctx, cache, well, channels[0].lower())


def original_mask(ctx, cache: dict, well: str, fov: str, timepoint: str) -> np.ndarray | None:
    """The label image the pipeline wrote for ``(well, fov, timepoint)``, with no correction applied, or ``None`` when
    it is not on this machine. A new cell's label is minted against this frame (``persistence.mask_edits.mint_label``),
    so a label is never handed out that the archive already holds."""
    _prime(ctx, cache, well)
    return frame_load.load_mask_array(ctx, cache, well, timepoint, fov)


def frame_mask(ctx, cache: dict, well: str, fov: str, timepoint: str) -> np.ndarray | None:
    """The effective label image of one field-frame, or ``None`` when the pipeline's label image is not on this
    machine."""
    _prime(ctx, cache, well)
    return load_effective_mask(ctx, cache, well, timepoint, fov)
