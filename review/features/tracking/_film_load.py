"""Reading the frames of one track for the viewer: one batch, run off the GUI thread by ``viewer_view``.

Each frame's whole field is read through ``review.data.frame_load`` (the resolver that refuses an ambiguous file rather
than guessing one), its mask through ``review.data.effective_mask`` (the same loader with the saved mask edits applied) and cut to the track's one window by :mod:`film_compute`. ``review.data.cell_crop.load_cell`` is not
used: it returns a box around the mask, clipped to the field, whose shape changes from frame to frame.

The mask loader relies on what the frame loader left in the *same* ``cache`` dictionary, so one dictionary is passed to
both calls of a frame. The viewer passes one dictionary to every batch of a track's own frames in one request, and the
read of the relatives' cards is a job of its own with a dictionary of its own, shared by all of that job's frames.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

import numpy as np

from review.data import effective_mask, frame_load
from review.domain.z_view import ZView, chip_text
from review.features.tracking import film_compute
from review.features.tracking.film_compute import Frame

log = logging.getLogger(__name__)

OUTLINE_UNREADABLE = "The cell's outline could not be read just now."

#: Tracking has no Z control: the track, its outlines and its masks belong to the image the run measured (§6.4 rule 6),
#: so every frame it draws is read as that, whatever the shared Z view says.
TRACKING_Z_VIEW = ZView.MEASURED


def measured_z_note(ctx, well: str, fov: str, timepoint: str, channel: str) -> str:
    """What the frame of *well*, *fov*, *timepoint* in *channel* is, said in the Z words of the Review viewers:
    ``As measured · max of 11 planes``. Empty for a dataset whose images are 2-D and whose run asked for no handling,
    so a 2-D dataset's text is unchanged. Never reads an image: it is the run's ``z`` block and the field's record.
    """
    info = getattr(getattr(getattr(ctx, "state", None), "dataset", None), "pipeline_info", None) or {}
    z_block = info.get("z") or {"handling": None}
    phase = bool(channel) and channel.strip().lower() == frame_load.phase_channel(info)
    record = frame_load.field_record(ctx, well, fov, timepoint) if z_block.get("handling") is not None else None
    try:
        return chip_text(TRACKING_Z_VIEW, z_block=z_block, field_record=record, stage=None, well=well, phase=phase)
    except (NotImplementedError, ValueError):
        # A whole-volume run (no frame of it is read here) or a malformed block: say what is true of every frame.
        log.warning("Tracking: no Z words for %s field %s, %s", well, fov, timepoint, exc_info=True)
        return "As measured"


@dataclass(frozen=True)
class Loaded:
    """One frame as the viewer draws it: the window's pixels and the mask's, which of them lie on the image, and, when
    the frame could not be read, the sentence that says so (``crop`` is then ``None``)."""

    frame: Frame
    crop: np.ndarray | None
    mask_crop: np.ndarray | None
    valid: np.ndarray | None
    problem: str = ""
    final: bool = True
    """Whether the viewer may keep this result. A frame whose absence was positively established (the folders are there,
    the walk finished, and they hold none) is final. One that could not be read just now (a failed scan, a truncated
    one, a frame that would not decode, an exception) is not, and is read again on the next visit."""


def _unreadable(frame: Frame, well: str, why: str = "") -> Loaded:
    text = f"The images for {well} could not be read just now; they are read again on the next visit."
    return Loaded(frame, None, None, None, text if not why else f"The frame could not be read ({why}).", final=False)


def load_frames(ctx, cache: dict, well: str, frames, channel: str, source: str, side: int) -> list[Loaded]:
    """Read *frames* (never a gap) of *well* in *channel* (``source`` is ``Raw`` or ``Corrected``), cut to *side*.

    A frame with no image has ``crop`` ``None`` and a sentence naming it; one with an image and no mask is returned
    with no ``mask_crop``, which the viewer shows without an outline. A mask that was found and would not decode is
    different: the frame keeps its image, says so in ``problem`` and is not final. A ``None`` from the frame loader is *final* only
    when nothing says the read was interrupted (``frame_load`` reports a failed or truncated scan, and a frame that
    would not decode, through the sets passed below); otherwise the result is not final and says the images could not
    be read just now. One frame that raises fails only itself.
    """
    use_tophat = source == "Corrected"
    misses: set = set()
    partials: set = set()
    out: list[Loaded] = []
    for frame in frames:
        decode_errors: set = set()
        try:
            image = frame_load.load_frame_array(ctx, cache, well, channel.upper(), frame.timepoint, frame.fov,
                                                use_tophat=use_tophat, scan_misses=misses, partial_scans=partials,
                                                decode_errors=decode_errors,
                                                z_view=TRACKING_Z_VIEW)    # §6.4 rule 6: the track is the measured image's
            if image is None:
                if misses or partials or decode_errors:
                    out.append(_unreadable(frame, well))
                else:
                    out.append(Loaded(frame, None, None, None,
                                      f"No image was found for {well}, field {frame.fov}, {frame.timepoint} ({channel})."))
                continue
            mask_errors: set = set()
            mask = effective_mask.load_effective_mask(ctx, cache, well, frame.timepoint, frame.fov, decode_errors=mask_errors)
            crop = film_compute.centred_crop(image, frame.centre_rc, side, fill=0)
            mask_crop = None if mask is None else film_compute.centred_crop(mask, frame.centre_rc, side, fill=0)
            valid = film_compute.valid_mask(np.shape(image), frame.centre_rc, side)
            if mask_errors:                       # the image is good; its outline would not decode, so it is not kept
                out.append(Loaded(frame, crop, None, valid, OUTLINE_UNREADABLE, final=False))
            else:
                out.append(Loaded(frame, crop, mask_crop, valid))
        except Exception as exc:  # one bad frame fails itself, not the batch it was read with
            log.warning("Tracking: frame %s of %s could not be read", frame.timepoint, well, exc_info=True)
            out.append(_unreadable(frame, well, str(exc) or type(exc).__name__))
    return out
