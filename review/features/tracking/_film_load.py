"""Reading the frames of one track for the viewer: one batch, run off the GUI thread by ``viewer_view``.

Each frame's whole field is read through ``review.data.frame_load`` (the resolver that refuses an ambiguous file rather
than guessing one), its mask through ``review.data.effective_mask`` (the same loader with the saved mask edits applied; for a
whole volume the plane or projection of the edited label stack, :mod:`._frame_masks`) and cut to the track's one window by :mod:`film_compute`. ``review.data.cell_crop.load_cell`` is not
used: it returns a box around the mask, clipped to the field, whose shape changes from frame to frame.

The mask loader relies on what the frame loader left in the *same* ``cache`` dictionary, so one dictionary is passed to
both calls of a frame. The viewer passes one dictionary to every batch of a track's own frames in one request, and the
read of the relatives' cards is a job of its own with a dictionary of its own, shared by all of that job's frames.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

import numpy as np

from review.features.tracking import _frame_masks, film_compute
from review.features.tracking.film_compute import Frame
from review.features.tracking.z_note_compute import TRACKING_Z, TrackZ

log = logging.getLogger(__name__)

OUTLINE_UNREADABLE = "The cell's outline could not be read just now."


SOLID, DASHED, FAINT = "solid", "dashed", "faint"
"""The three ways the film draws a cell's outline (:attr:`Loaded.style`): one value, so no two flags can disagree."""


@dataclass(frozen=True)
class Loaded:
    """One frame as the viewer draws it: the window's pixels and the mask's, which of them lie on the image, and, when
    the frame could not be read, the sentence that says so (``crop`` is then ``None``)."""

    frame: Frame
    crop: np.ndarray | None
    mask_crop: np.ndarray | None
    valid: np.ndarray | None
    problem: str = ""
    style: str = SOLID
    """How the cell's outline is drawn: ``SOLID`` in its link state's ink (a plane, or a run of one image per field); ``DASHED`` for a
    projection's footprint, which is look-only (§6.14 rule 4); ``FAINT`` for where the cell is on a plane its object does not
    occupy, in the off-plane ink and not in its link state's (§6.14)."""
    final: bool = True
    """Whether the viewer may keep this result. A frame whose absence was positively established (the folders are there,
    the walk finished, and they hold none) is final. One that could not be read just now (a failed scan, a truncated
    one, a frame that would not decode, an exception) is not, and is read again on the next visit."""


def _unreadable(frame: Frame, well: str, why: str = "") -> Loaded:
    text = f"The images for {well} could not be read just now; they are read again on the next visit."
    return Loaded(frame, None, None, None, text if not why else f"The frame could not be read ({why}).", final=False)


def load_frames(ctx, cache: dict, well: str, frames, channel: str, source: str, side: int,
                z: TrackZ = TRACKING_Z) -> list[Loaded]:
    """Read *frames* (never a gap) of *well* in *channel* (``source`` is ``Raw`` or ``Corrected``), cut to *side*.

    *z* is which image of a stack the frames are (:func:`review.features.tracking.z_note_compute.track_z`): the run's own for
    a run of one image per field, the shared view's plane or projection for a whole volume. A plane the run did not measure is
    drawn with no outline; a projection's outline is the cell's footprint, ``DASHED``.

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
        notes: dict = {}
        try:
            # §6.4 rule 6: the track is the measured image's (a whole volume's, the plane or projection ``z`` names)
            image = _frame_masks.frame_image(ctx, cache, well, channel, frame.timepoint, frame.fov, z, use_tophat=use_tophat,
                                             frame_notes=notes, scan_misses=misses, partial_scans=partials,
                                             decode_errors=decode_errors)
            if image is None:
                if misses or partials or decode_errors:
                    out.append(_unreadable(frame, well))
                elif notes:                       # a plane the file does not hold, said by the decode door
                    out.append(Loaded(frame, None, None, None, next(iter(notes.values()))))
                else:
                    out.append(Loaded(frame, None, None, None,
                                      f"No image was found for {well}, field {frame.fov}, {frame.timepoint} ({channel})."))
                continue
            mask_errors: set = set()
            shown = _frame_masks.shown_mask(ctx, cache, well, frame.fov, frame.timepoint, z, mask_errors)
            crop = film_compute.centred_crop(image, frame.centre_rc, side, fill=0)
            mask_crop, style = None, DASHED if z.projection else SOLID
            if shown is not None:
                labels = shown.labels if shown.footprints is None else _frame_masks.footprint_labels(shown.footprints, frame.nucleus_id)
                if shown.elsewhere is not None and not (labels == frame.nucleus_id).any():
                    # a measured plane the cell's object does not occupy: where it is, in the faint ink, not nothing
                    labels, style = _frame_masks.footprint_labels(shown.elsewhere, frame.nucleus_id), FAINT
                mask_crop = film_compute.centred_crop(labels, frame.centre_rc, side, fill=0)
            valid = film_compute.valid_mask(np.shape(image), frame.centre_rc, side)
            if mask_errors:                       # the image is good; its outline would not decode, so it is not kept
                out.append(Loaded(frame, crop, None, valid, OUTLINE_UNREADABLE, final=False))
            else:
                out.append(Loaded(frame, crop, mask_crop, valid, style=style))
        except Exception as exc:  # one bad frame fails itself, not the batch it was read with
            log.warning("Tracking: frame %s of %s could not be read", frame.timepoint, well, exc_info=True)
            out.append(_unreadable(frame, well, str(exc) or type(exc).__name__))
    return out
