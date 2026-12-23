"""What a whole-volume dataset adds to Segmentation's page: which mask it draws, which plane it opens on, and what its cell
tools say (§6.13, §6.14). The renderer and the controller call these; they decide nothing else.

Qt-free. Reads go through ``review.data.volume_mask`` (the label stack) and ``ImageRepository``.
"""

from __future__ import annotations

from collections import OrderedDict

import numpy as np

from review.core import idle_memory
from review.data.image_discovery import source_stamp
from review.data.mask_source import edit_frame_mask, mask_signature
from review.data.volume_mask import cell_plane_span, footprints, is_volume, look_only, plane_slice, shown_plane, stack_of  # noqa: F401
from review.features.image_browser.review_image.collect import review_resolve_image_refs
from review.domain.z_view import ZView, delete_notice, edit_notice, volume_default_plane


def decode_mask(ctx, mask_ref, zf, fluor_raw, *, no_mask: bool, decode, why_undecodable) -> tuple:
    """``(labels, footprint outline or None, why)`` for the shown frame of any dataset: *decode* is the renderer's own
    ``_decode_frame`` for a dataset of one mask per image. A whole volume reads the page of the shown plane
    (:func:`review.data.volume_mask.plane_slice`), or under a projection the maximum of the planes' labels with each cell's own
    footprint outlined; a plane the run did not measure, and a field with no label map, draw nothing."""
    if no_mask or (is_volume(ctx) and zf.unmeasured):
        return np.zeros(np.shape(fluor_raw)[:2], dtype=np.int32), None, ""
    if not is_volume(ctx):
        labels, why = decode(ctx, mask_ref, None)
        return labels, None, why
    from review.data.dataset_dims import source_planes
    from review.data.zip_members import ZReadError

    kept = source_planes(ctx)[0]
    if zf.read is not None and zf.read.kind == "plane":
        try:
            arr = plane_slice(mask_ref, shown_plane(zf.read), kept)
        except ZReadError as exc:
            return None, None, str(exc)
        return (arr, None, "") if arr is not None else (None, None, why_undecodable(ctx, mask_ref, None))
    found = footprints(mask_ref, kept)
    if found is None:
        return None, None, why_undecodable(ctx, mask_ref, None)
    return found[0], found[1], ""


#: Why *As measured* is not a choice of *Show* for a whole volume (§6.14 rule 1): its entry is left out and its tooltip says so.
NO_MEASURED_IMAGE = "A whole-volume run has no single measured image; choose a plane or a projection."

_EDITED: OrderedDict[tuple, tuple[np.ndarray, tuple[int, ...]]] = OrderedDict()
_EDITED_MAX = 4


def clear_edited() -> int:
    """Drop the kept edited stacks (the frame cache's invalidation calls it: a new dataset or a re-scan may have rewritten them,
    and the idle-memory release registers :func:`release_edited`); return the bytes they held."""
    held = sum(int(stack.nbytes) for stack, _planes in _EDITED.values())
    _EDITED.clear()
    return held


def release_edited(_ctx) -> int:
    """The idle-memory release's hook (``review/core/idle_memory.py``): empty the kept stacks, return their bytes."""
    return clear_edited()


idle_memory.register_releaser("image browser: edited label stacks", release_edited)


def edit_mask(ctx, mask_ref, well, fov, tp, labels: np.ndarray, plane: int | None) -> np.ndarray:
    """*labels*, the shown frame's decoded label image, as the saved mask corrections leave it.

    A plane of a whole volume is the page of the **edited whole stack**: the corrections are applied to every plane
    (``edit_frame_mask`` with the stack and each page's acquisition plane), because whether a redraw may grow a cell onto a plane
    or an erase would split a cell depends on the cell's other planes, and the page alone cannot say. The edited stack is kept
    per field, per state of the label file (its modification time and size) and per corrections file state, so stepping the Z bar does not apply the corrections again. Anything else (a
    projection, a dataset of 2-D images, a stack that does not decode, a plane the stack does not hold) goes through the seam
    as it is."""
    if plane is None or mask_ref is None:
        return edit_frame_mask(ctx, well, fov, tp, labels)
    from review.data.dataset_dims import source_planes

    signature = mask_signature(ctx, well)
    if signature is None:
        return labels                                  # no corrections file for the well: nothing to apply, nothing to keep
    key = (getattr(mask_ref, "full_path_str", id(mask_ref)), source_stamp(mask_ref), str(well), str(fov), str(tp), signature)
    found = _EDITED.get(key)
    if found is None:
        stack = stack_of(mask_ref, source_planes(ctx)[0])
        if stack is None:
            return edit_frame_mask(ctx, well, fov, tp, labels)
        found = (np.asarray(edit_frame_mask(ctx, well, fov, tp, stack[0], plane_indices=stack[1])), stack[1])
        _EDITED[key] = found
        while len(_EDITED) > _EDITED_MAX:
            _EDITED.popitem(last=False)
    edited, planes = found
    return edited[planes.index(int(plane))] if int(plane) in planes else labels


def open_on_plane(ctx, z_block: dict, depth: int, numbers: tuple[int, ...] | None) -> ZView:
    """The plane view a whole-volume dataset opens on (its middle measured plane, a page of the shown member), made the shared
    view so the bar and the chip say it. Never restored from disk: ``ImageViewState.reset_for_new_dataset`` clears it."""
    from review.data.dataset_dims import measured_page

    page = measured_page(volume_default_plane(z_block), depth, numbers)
    view = ZView("plane", page if page is not None else 0)
    ctx.state.image_view.set_z_view(view)
    return view


def armed_note(ctx, shown: tuple | None) -> str:
    """`` Editing plane 6 of 11. A cell here is one object through its planes.`` while a cell tool is armed on a plane of a
    whole-volume dataset, ``""`` anywhere else. *shown* is the page's ``(well, fov, tp)``."""
    from pipeline.zstack import plane_number
    from review.core.ui_helpers import norm_timepoint
    from review.data.dataset_dims import source_numbering, source_planes
    from review.data.image_repository import ImageRepository
    from review.data.image_resolver import resolve_ref_by_fov_tp

    view = ctx.state.image_view.z_view
    if not is_volume(ctx) or view.kind != "plane":
        return ""
    info = ctx.state.dataset.pipeline_info or {}
    total = source_planes(ctx)[1] or (info.get("z") or {}).get("planes_total")
    number = plane_number(int(view.plane_index))
    if shown is not None:
        _well, fov_raw, tp_raw = shown
        raw_ref = resolve_ref_by_fov_tp(ctx.state.preview.fluor, fov_raw=fov_raw, tp_raw=tp_raw,
                                        norm_timepoint=lambda t: norm_timepoint(ctx, t))
        numbers = source_numbering(ctx, ImageRepository.page_count(raw_ref))[0] if raw_ref is not None else None
        if numbers is not None and 0 <= view.plane_index < len(numbers):
            number = int(numbers[view.plane_index])
    return " " + edit_notice(number, int(total) if total else None)


def delete_note(ctx, fov: str, tp: str, nid: int) -> str:
    """`` Delete removes the cell from every plane (4 to 8).`` after a delete in a whole-volume dataset, ``""`` elsewhere. The
    planes are the cell's voxels' in the label stack, not the cell table's ``z_extent_planes``, so the sentence and the table
    cannot disagree about where the cell is."""
    from review.data.dataset_dims import source_planes

    if not is_volume(ctx):
        return ""
    mask_ref = review_resolve_image_refs(ctx, fov_raw=fov, tp_raw=tp)[1]
    if mask_ref is None:
        return ""
    span = cell_plane_span(mask_ref, int(nid), source_planes(ctx)[0])
    return "" if span is None else " " + delete_notice(*span)
