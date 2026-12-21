"""The film's side views, the data half: the planes around the tracked cell, read off the GUI thread.

The film draws a window ``side`` pixels across, centred on the tracked cell (:func:`film_compute.centred_crop`). Its side views
are the XZ and YZ cuts of **that window's** volume, through the window's centre (which is the cell), so a step to the next frame
moves the crosshair to where the cell is then. Only the window is kept: reading a field's whole stack is what a step costs, but the
stack (90 MB a channel) is dropped as soon as the window has been cut from it, so the bounded cache holds ``Z x side x side`` crops
(about 2 MB a frame) and not fields.

**What is read, and why the key is what it is** (CLAUDE.md section 7.7 #3). The raw member's every plane, or, on the Corrected source,
the corrected member's when it holds the same planes (a run that wrote a corrected stack); where it does not, the raw member is read
and the figure says so (:data:`review.domain.side_views.RAW_STRIPS`): a strip that looked corrected and was not would be a
silent substitution. The label volume is the effective one (``review.data.volume_mask.label_stack``: the pipeline's labels with the
saved mask corrections laid over every plane), cut to the same window, so the strips outline the tracked cell where it lies in Z. The cached window is keyed on the
field, the cell, the channel, the source, the window side and the mask edits' signature: any one of them changes the picture.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from review.data import frame_load, volume_mask
from review.data.image_repository import ImageRepository
from review.data.mask_source import mask_signature
from review.features.tracking import film_compute


@dataclass(frozen=True)
class Windowed:
    """The planes around one frame's cell: ``stack`` is ``ZYX`` (``Z x side x side``), ``labels`` the same shape or ``None`` (no label
    volume for the field), and ``raw_note`` whether the strips are the raw planes while the Source asks for the corrected image."""

    stack: np.ndarray
    labels: np.ndarray | None
    raw_note: bool


def window_key(ctx, well: str, frame, channel: str, source: str, side: int) -> tuple:
    """Everything that makes the window different (see the module docstring)."""
    return (well, frame.fov, frame.timepoint, int(frame.nucleus_id), tuple(frame.centre_rc), channel, source, int(side),
            mask_signature(ctx, well))


def _ref(ctx, cache: dict, well: str, chan_lower: str, frame, *, tophat: bool):
    found = frame_load.load_well_channel(ctx, cache, well, chan_lower, use_tophat=tophat)
    ref, _kind = frame_load.match_image_ref(found, frame.fov, frame.timepoint) if found else (None, "")
    return ref


def _cut(stack: np.ndarray, centre_rc, side: int) -> np.ndarray:
    """Every plane of *stack* cut to the window, off-image pixels 0 (as the frame's own crop is)."""
    return np.stack([film_compute.centred_crop(plane, centre_rc, side, fill=0) for plane in stack])


def read_window(ctx, cache: dict, well: str, frame, channel: str, source: str, side: int) -> Windowed | None:
    """Worker thread: the window of *frame*'s field, or ``None`` when the field's planes cannot be read (no member, or one that does
    not decode). *cache* is the track's own (:func:`frame_load.load_well_channel` fills it, the mask lookup reads it)."""
    chan_lower = channel.lower()
    raw = _ref(ctx, cache, well, chan_lower, frame, tophat=False)
    if raw is None:
        return None
    ref, raw_note = raw, False
    if source == "Corrected":
        corrected = _ref(ctx, cache, well, chan_lower, frame, tophat=True)
        if corrected is not None and ImageRepository.page_count(corrected) == ImageRepository.page_count(raw):
            ref = corrected
        else:
            raw_note = True
    stack = frame_load.field_stack(ref)
    if stack is None:
        return None
    labels = None
    mask = frame_load.mask_ref(cache, well, frame.timepoint, frame.fov)
    found = volume_mask.label_stack(ctx, mask, well, frame.fov, frame.timepoint) if mask is not None else None
    if found is not None and found[0].shape == stack.shape:
        labels = _cut(found[0], frame.centre_rc, side)
    return Windowed(_cut(stack, frame.centre_rc, side), labels, raw_note)
