"""A whole-volume dataset's label stack as Review reads it: one plane's slice, the footprints a projection is drawn over, and
the planes one cell occupies.

A whole-volume run writes each field's labels as a **stack of the measured planes** (``_labels``, one page per measured plane,
tagged with the acquisition plane each page is: ``pipeline.zstack.read_plane_indices``), so the page a plane lives on is not
the plane's index whenever a range, a stride or a cut was used. Every read here therefore asks the decode door for an
**acquisition plane index** (``ZRead(..., acquisition=True)``), and the door finds the page through the member's own plane list
(``review.data.zip_members``); nothing here counts pages to find a plane.

What the pages are worth: a plane's slice is the measured data (§6.14 rule 3) and is drawn as it is; a projection has no mask
of its own, so what it is drawn over is the union of every cell's footprint (:func:`footprints`), outlined cell by cell so two
cells stacked in Z whose footprints overlap are both outlined.

Qt-free. Reads go through ``ImageRepository`` (the one door, ``tests/test_one_image_reader.py``).
"""

from __future__ import annotations

import logging
from collections import OrderedDict

import numpy as np

from pipeline.zstack import held_planes, plane_index, plane_number
from review.data.image_discovery import source_stamp
from review.data.mask_source import edit_frame_mask, mask_signature
from review.domain.z_view import ZRead, ZView, is_look_only, measured_read, volume_default_plane

__all__ = ["PROJECTION_CACHE_KEY", "cell_plane_span", "clear_edited", "delete_note", "edit_mask", "edited_stack", "footprints", "is_volume", "look_only", "open_on_plane", "plane_slice", "projection",
           "shown_plane", "stack_of"]

_logger = logging.getLogger("review")

#: The Image Table's frame cache holds the projection of the one field last drawn under this key, as ``(field key, (labels,
#: outline) or None)``: not a pixel array of its own name, so the idle-memory release names the key to free and count it.
PROJECTION_CACHE_KEY = ("", "__projection__", "raw")


def is_volume(ctx) -> bool:
    """Whether the loaded dataset was measured as a whole volume (its ``pipeline_info`` ``z`` block says so)."""
    info = getattr(getattr(getattr(ctx, "state", None), "dataset", None), "pipeline_info", None) or {}
    return (info.get("z") or {}).get("handling") == "volume"


def look_only(ctx, view: ZView | None = None) -> bool:
    """Whether the shown Z view (*view*, else the shared one) is look-only in this dataset: a plane or a projection of one
    measured as an image per stack, a projection only of a whole volume, whose plane is the measured data (§6.14)."""
    shown = ctx.state.image_view.z_view if view is None else view
    return is_look_only(shown, volume=is_volume(ctx))


def open_on_plane(ctx, z_block: dict, depth: int, numbers: tuple[int, ...] | None) -> ZView:
    """The plane view a whole-volume dataset opens on (its middle measured plane, a page of the shown member), made the shared
    view so the bar and the chip say it. Never restored from disk: ``ImageViewState.reset_for_new_dataset`` clears it. The one
    opening of every viewer of a volume (Segmentation and Tracking's film and editor)."""
    from review.data.dataset_dims import measured_page

    page = measured_page(volume_default_plane(z_block), depth, numbers)
    view = ZView("plane", page if page is not None else 0)
    ctx.state.image_view.set_z_view(view)
    return view


def shown_plane(read: ZRead | None, numbers: tuple[int, ...] | None = None) -> int | None:
    """The **acquisition plane index** a plane read names, ``None`` for a read that is not one plane.

    A read the run recorded (``acquisition``) already holds it; a page the user picked is found in the raw member's plane
    numbers (*numbers*, ``ZFrame.numbers``: the acquisition's number of each page of a cut file, ``None`` when the file's own
    order is the acquisition's)."""
    if read is None or read.kind != "plane" or read.plane_index is None:
        return None
    index = int(read.plane_index)
    if read.acquisition:
        return index
    return plane_index(int(numbers[index])) if numbers is not None and 0 <= index < len(numbers) else index


def plane_slice(ref, plane: int, kept: tuple[int, ...] | None = None) -> np.ndarray | None:
    """The label image of acquisition plane *plane* from *ref*'s stack, ``None`` when the member is not there or does not
    decode. Raises ``review.data.zip_members.ZReadError`` for a plane the member does not hold (the run's range or stride left
    it out), which a caller turns into the ``not measured`` view."""
    from review.data.image_repository import ImageRepository

    return ImageRepository.array(ref, greyscale=True, z=measured_read(ZRead("plane", int(plane)), kept))


def stack_of(ref, kept: tuple[int, ...] | None = None) -> tuple[np.ndarray, tuple[int, ...]] | None:
    """``(labels, planes)``: *ref*'s whole label stack as ``ZYX`` ``int32`` and the acquisition plane index of each page
    (the member's own list, else *kept* when it fits, else every page its own index), ``None`` when it does not decode."""
    from review.data.image_repository import ImageRepository

    depth = ImageRepository.page_count(ref)
    pages = []
    for page in range(depth):
        arr = ImageRepository.array(ref, greyscale=True, z=ZRead("plane", page))
        if arr is None:
            return None
        pages.append(np.rint(np.asarray(arr)).astype(np.int32))
    if not pages:
        return None
    held = held_planes(ImageRepository.plane_indices(ref), kept, depth)
    return np.stack(pages), (held if held is not None else tuple(range(depth)))


def footprints(ref, kept: tuple[int, ...] | None = None) -> tuple[np.ndarray, np.ndarray] | None:
    """``(labels, outlines)`` for a projection of *ref*'s stack: the maximum of the labels over the planes (one id per pixel,
    for hovering and for which cell is at a pixel) and the boolean ``YX`` outline of **every cell's own footprint**
    (``pipeline.zstack_cells.footprint_outlines``). ``None`` when the stack does not decode."""
    found = stack_of(ref, kept)
    return None if found is None else _projected(found[0])


def _projected(stack: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """``(labels, outlines)`` of a ``ZYX`` *stack* under a projection (:func:`footprints`)."""
    from pipeline.zstack_cells import footprint_outlines

    return stack.max(axis=0), footprint_outlines(stack)


def cell_plane_span(ref, label: int, kept: tuple[int, ...] | None = None) -> tuple[int, int] | None:
    """The plane **numbers** (1-based, as a person reads them) of the first and last plane cell *label* occupies in *ref*'s
    stack, read from the voxels and not from the cell table, so the sentence and the table's ``z_extent_planes`` cannot
    disagree. ``None`` when the stack does not decode or holds no voxel of the cell."""
    found = stack_of(ref, kept)
    if found is None:
        return None
    stack, planes = found
    here = [planes[i] for i in range(len(planes)) if (stack[i] == label).any()]
    if not here:
        return None
    return plane_number(min(here)), plane_number(max(here))


def delete_note(ctx, mask_ref, nid: int) -> str:
    """`` Delete removes the cell from every plane (4 to 8).`` for cell *nid* of the field-frame *mask_ref* names, in a whole-volume
    dataset (``""`` elsewhere, and for a stack that does not decode or holds no voxel of the cell). The planes are the cell's voxels'
    in the label stack, not the cell table's ``z_extent_planes``, so the sentence and the table cannot disagree about where the cell
    is. Segmentation's and Tracking's delete both say it through this one function."""
    from review.data.dataset_dims import source_planes
    from review.domain.z_view import delete_notice

    if not is_volume(ctx) or mask_ref is None:
        return ""
    span = cell_plane_span(mask_ref, int(nid), source_planes(ctx)[0])
    return "" if span is None else " " + delete_notice(*span)


_EDITED: OrderedDict[tuple, tuple[np.ndarray, tuple[int, ...]]] = OrderedDict()
_EDITED_MAX = 4


def clear_edited() -> int:
    """Drop the kept edited stacks (the frame cache's invalidation calls it: a new dataset or a re-scan may have rewritten them,
    and the idle-memory release calls it to give the memory back); return the bytes they held."""
    held = sum(int(stack.nbytes) for stack, _planes in _EDITED.values())
    _EDITED.clear()
    return held


def edited_stack(ctx, mask_ref, well: str, fov, tp) -> tuple[np.ndarray, tuple[int, ...]] | None:
    """``(labels, planes)``: *mask_ref*'s whole label stack with the saved mask corrections applied to every plane
    (``edit_frame_mask`` with the stack and each page's acquisition plane), and the acquisition plane index of each page; ``None``
    when the stack does not decode.

    Whether a redraw may grow a cell onto a plane or an erase would split a cell depends on the cell's other planes, so a
    plane's slice is read from the edited whole, never edited alone. The result is kept per field, per state of the label file
    (its modification time and size) and per corrections file state, at most :data:`_EDITED_MAX` stacks (an 11 x 2048 x 2048
    ``int32`` stack is 185 MB), so stepping the Z bar or cutting a page of tiles from one field applies the corrections, and
    decodes the stack, once. Segmentation's plane view and the Image Table's (:func:`edit_mask`) and the cell tiles
    (``review.data.cell_crop``) both read it, so a tile and the page draw the same edited cell."""
    from review.data.dataset_dims import source_planes

    key = (getattr(mask_ref, "full_path_str", id(mask_ref)), source_stamp(mask_ref), str(well), str(fov), str(tp),
           mask_signature(ctx, well))
    found = _EDITED.get(key)
    if found is None:
        stack = stack_of(mask_ref, source_planes(ctx)[0])
        if stack is None:
            return None
        found = (np.asarray(edit_frame_mask(ctx, well, fov, tp, stack[0], plane_indices=stack[1])), stack[1])
        _EDITED[key] = found
        while len(_EDITED) > _EDITED_MAX:
            _EDITED.popitem(last=False)
    return found


def edit_mask(ctx, mask_ref, well, fov, tp, labels: np.ndarray, plane: int | None) -> np.ndarray:
    """*labels*, the shown frame's decoded label image, as the saved mask corrections leave it.

    A plane of a whole volume is the page of the **edited whole stack** (:func:`edited_stack`), kept per
    field so stepping the Z bar does not apply the corrections again. Anything else (a projection, a dataset of 2-D images, a
    well with no corrections file, a stack that does not decode, a plane the stack does not hold) goes through the seam as it
    is, or is returned as it is when nothing could change it."""
    if plane is None or mask_ref is None:
        return edit_frame_mask(ctx, well, fov, tp, labels)
    if mask_signature(ctx, well) is None:
        return labels                                  # no corrections file for the well: nothing to apply, nothing to keep
    found = edited_stack(ctx, mask_ref, well, fov, tp)
    if found is None:
        return edit_frame_mask(ctx, well, fov, tp, labels)
    edited, planes = found
    return edited[planes.index(int(plane))] if int(plane) in planes else labels


def projection(ctx, mask_ref, well: str, fov, tp, drop=()) -> tuple[np.ndarray, np.ndarray] | None:
    """``(labels, outlines)`` for a maximum or mean projection of *mask_ref*'s stack, as :func:`footprints` gives them, with the
    saved mask corrections applied to the whole stack first when the well has any (:func:`edited_stack`), and the labels in *drop*
    removed from every plane (the cells the inclusion rules leave out, so neither the labels nor an outline carries them);
    ``None`` when the stack does not decode. A well with no corrections file reads the stack as it is, as :func:`edit_mask` does."""
    from review.data.dataset_dims import source_planes
    from review.data.inclusion import drop_excluded_labels

    if mask_ref is None:
        return None
    found = edited_stack(ctx, mask_ref, well, fov, tp) if mask_signature(ctx, well) is not None else None
    if found is None:
        found = stack_of(mask_ref, source_planes(ctx)[0])
    if found is None:
        return None
    return _projected(drop_excluded_labels(found[0].copy(), drop) if drop else found[0])
