"""Reading the frames of one track for the viewer: one batch, run off the GUI thread by ``viewer_view``.

Each frame's whole field is read through ``review.data.frame_load`` (the resolver that refuses an ambiguous file rather
than guessing one) and cut to the track's one window by :mod:`film_compute`. ``review.data.cell_crop.load_cell`` is not
used: it returns a box around the mask, clipped to the field, whose shape changes from frame to frame.

The mask loader relies on what the frame loader left in the *same* ``cache`` dictionary, so one dictionary is passed to
both calls of a frame. The viewer passes one dictionary to every batch of a track's own frames in one request, and the
read of the relatives' cards is a job of its own with a dictionary of its own, shared by all of that job's frames.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from review.data import frame_load
from review.features.tracking import film_compute
from review.features.tracking.film_compute import Frame


@dataclass(frozen=True)
class Loaded:
    """One frame as the viewer draws it: the window's pixels and the mask's, which of them lie on the image, and, when
    the frame could not be read, the sentence that says so (``crop`` is then ``None``)."""

    frame: Frame
    crop: np.ndarray | None
    mask_crop: np.ndarray | None
    valid: np.ndarray | None
    problem: str = ""


def load_frames(ctx, cache: dict, well: str, frames, channel: str, source: str, side: int) -> list[Loaded]:
    """Read *frames* (never a gap) of *well* in *channel* (``source`` is ``Raw`` or ``Corrected``), cut to *side*.

    A frame with no image has ``crop`` ``None`` and a sentence naming it; one with an image and no mask is returned
    with no ``mask_crop``, which the viewer shows without an outline.
    """
    use_tophat = source == "Corrected"
    out: list[Loaded] = []
    for frame in frames:
        image = frame_load.load_frame_array(ctx, cache, well, channel.upper(), frame.timepoint, frame.fov,
                                            use_tophat=use_tophat)
        if image is None:
            out.append(Loaded(frame, None, None, None,
                              f"No image was found for {well}, field {frame.fov}, {frame.timepoint} ({channel})."))
            continue
        mask = frame_load.load_mask_array(ctx, cache, well, frame.timepoint, frame.fov)
        crop = film_compute.centred_crop(image, frame.centre_rc, side, fill=0)
        mask_crop = None if mask is None else film_compute.centred_crop(mask, frame.centre_rc, side, fill=0)
        out.append(Loaded(frame, crop, mask_crop, film_compute.valid_mask(np.shape(image), frame.centre_rc, side)))
    return out
