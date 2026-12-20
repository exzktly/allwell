"""Reading one field-frame for the film and the editor: its label image and its image.

:func:`frame_mask` is what the editor draws outlines from and what ``controller.preview_mask_ops`` judges a proposed
operation against: the frame's **effective** label image, the original with the saved mask corrections applied, through
the one effective-mask function (``review.data.effective_mask.load_effective_mask``) that the track viewer and the store
also read, so the editor, the viewer and a preview never disagree about a frame's pixels.

**A whole-volume run** labels each field as a stack of its measured planes (one object through its planes), so :func:`shown_mask`
and :func:`frame_image` read the plane or the projection a :class:`~review.features.tracking.z_note_compute.TrackZ` names. A
plane is the page of the **edited whole stack** (``review.data.volume_mask.edited_stack``, the one the Image Browser's Segmentation
page reads, so the film and that page draw the same plane of the same cell); a plane the run did not measure (its range or stride
left it out) is an empty label image, so it shows its image with no outlines. A projection's labels are the maximum over the planes
(which cell is at a pixel); its *footprints* are the stack itself, from which each cell's own footprint is drawn
(``pipeline.zstack_cells``). A run of one image per field is read exactly as it always was.

``load_mask_array`` reads from a dict that a *channel* read of the well fills as a side effect, so the first mask of a
well primes it with the well's first channel (the viewer's channel list). *cache* is the caller's: an editor keeps one
for as long as it is open, so only the first frame of a well pays for the scan.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from review.data import effective_mask, frame_load, volume_mask
from review.data.dataset_dims import source_planes
from review.features.tracking.z_note_compute import TRACKING_Z, TrackZ


def popup_channels(ctx) -> list[str]:
    """The channels offered: the quantified ones, then the nuclear stain. The same list Scatter's cell viewer offers; a
    feature may not import another, so its short body is repeated here."""
    chans = [str(c) for c in sorted(ctx.state.channel.fluor_channels or ())]
    info = ctx.state.dataset.pipeline_info or {}
    nuclear = str(info.get("nuclear_token") or "").strip()
    if nuclear and nuclear.lower() not in {c.lower() for c in chans}:
        chans.append(nuclear)
    return chans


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


def original_stack(ctx, cache: dict, well: str, fov: str, timepoint: str) -> np.ndarray | None:
    """The label stack the pipeline wrote for a field-frame as a whole, with no correction applied: for a whole-volume run its
    ``ZYX`` stack (every plane, so a new cell's label is minted against all of them and cannot collide with a cell the archive
    holds on another plane), else :func:`original_mask`."""
    if not volume_mask.is_volume(ctx):
        return original_mask(ctx, cache, well, fov, timepoint)
    _prime(ctx, cache, well)
    ref = frame_load.mask_ref(cache, well, timepoint, fov)
    found = None if ref is None else volume_mask.stack_of(ref, source_planes(ctx)[0])
    return None if found is None else found[0]


def frame_mask(ctx, cache: dict, well: str, fov: str, timepoint: str, decode_errors: set | None = None) -> np.ndarray | None:
    """The effective label image of one field-frame, or ``None`` when the pipeline's label image is not on this
    machine. *decode_errors* gets ``(well, timepoint, fov)`` when a label image that was found would not decode."""
    _prime(ctx, cache, well)
    return effective_mask.load_effective_mask(ctx, cache, well, timepoint, fov, decode_errors=decode_errors)


def edited_stack(ctx, cache: dict, well: str, fov: str, timepoint: str,
                 decode_errors: set | None = None) -> tuple[np.ndarray, tuple[int, ...]] | None:
    """``(labels, planes)``: the whole label stack of one field-frame of a whole-volume run with the saved mask corrections
    applied to every plane, and the acquisition plane index of each page, ``None`` when the run's label image is not on this
    machine (or, said in *decode_errors*, would not decode). What :func:`shown_mask` takes a plane or a projection from, and what
    a preview of an edit is judged against."""
    _prime(ctx, cache, well)
    ref = frame_load.mask_ref(cache, well, timepoint, fov)
    if ref is None:
        return None
    found = volume_mask.edited_stack(ctx, ref, well, fov, timepoint)
    if found is None and decode_errors is not None:
        decode_errors.add((well, str(timepoint), str(fov)))
    return found


def delete_note(ctx, cache: dict, well: str, fov: str, timepoint: str, label: int) -> str:
    """`` Delete removes the cell from every plane (4 to 8).`` for cell *label* of a field-frame, said with an erase in a whole-volume
    run (``""`` elsewhere): an erase sends a ``delete`` with no plane, and the writer removes the cell from every plane, which is
    what Segmentation's delete says in the same words (``review.data.volume_mask.delete_note``)."""
    if not volume_mask.is_volume(ctx):
        return ""
    _prime(ctx, cache, well)
    return volume_mask.delete_note(ctx, frame_load.mask_ref(cache, well, timepoint, fov), label)


@dataclass(frozen=True)
class ShownMask:
    """The label image a frame is drawn and picked from, and, for a projection, the stack its footprints are drawn from."""

    #: A plane's page, the maximum of the planes' labels, or the 2-D run's label image.
    labels: np.ndarray
    #: The ``ZYX`` stack under a projection (each cell's own footprint is drawn from it, dashed); ``None`` for a plane and for a
    #: run of one image per field.
    footprints: np.ndarray | None = None
    #: The ``ZYX`` stack under a **measured plane** of a whole-volume run: where a cell the plane does not hold lies (its footprint),
    #: for the faint mark the film draws there; ``None`` under a projection, an unmeasured plane and a run of one image per field.
    elsewhere: np.ndarray | None = None


def shown_mask(ctx, cache: dict, well: str, fov: str, timepoint: str, z: TrackZ = TRACKING_Z,
               decode_errors: set | None = None) -> ShownMask | None:
    """The effective label image of one field-frame as *z* shows it, or ``None`` when the run's label image is not on this
    machine. A run of one image per field is :func:`frame_mask`."""
    if not z.volume:
        # The frame's image was read first (it fills *cache* with the well's listing), so no priming scan is paid here.
        labels = effective_mask.load_effective_mask(ctx, cache, well, timepoint, fov, decode_errors=decode_errors)
        return None if labels is None else ShownMask(labels)
    found = edited_stack(ctx, cache, well, fov, timepoint, decode_errors)
    if found is None:
        return None
    stack, planes = found
    if z.projection:
        return ShownMask(stack.max(axis=0), stack)
    if z.plane in planes:
        return ShownMask(stack[planes.index(z.plane)], elsewhere=stack)
    return ShownMask(np.zeros(stack.shape[1:], dtype=stack.dtype))          # a plane the run did not measure: no outlines (§6.14 rule 5)


def footprint_labels(stack: np.ndarray, label: int) -> np.ndarray:
    """A ``YX`` label image holding only cell *label*, on its footprint (every pixel any plane of the cell covers, the same
    ``(stack == label).any(axis=0)`` that ``pipeline.zstack_cells.cell_footprints`` finds for every cell): what a projection
    outlines for one cell, whatever other cell lies over it. Only this cell is looked for, not every cell of the stack (the film
    asks once per frame; finding all 1,500 cells of an 11 x 2048 x 2048 stack to return one took 0.214 s against 0.033 s)."""
    return np.where((stack == int(label)).any(axis=0), int(label), 0).astype(stack.dtype)


def frame_image(ctx, cache: dict, well: str, channel: str, timepoint: str, fov: str, z: TrackZ = TRACKING_Z, *,
                use_tophat: bool = False, frame_notes: dict | None = None, **scans) -> np.ndarray | None:
    """The image of one field-frame in *channel* as *z* shows it: ``frame_load.load_frame_array`` at the run's measured image, or
    for a volume at the plane (by its acquisition index, so the raw member and the corrected stack answer for the same plane) or
    the projection *z* names. *scans* are ``load_frame_array``'s ``scan_misses``, ``partial_scans`` and ``decode_errors``."""
    if z.volume and z.view.kind == "plane":
        return frame_load.load_frame_array(ctx, cache, well, channel.upper(), timepoint, fov, use_tophat=use_tophat,
                                           plane=z.plane, frame_notes=frame_notes, **scans)
    return frame_load.load_frame_array(ctx, cache, well, channel.upper(), timepoint, fov, use_tophat=use_tophat,
                                       z_view=z.view, frame_notes=frame_notes, **scans)
