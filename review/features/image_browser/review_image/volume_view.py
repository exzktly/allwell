"""What a whole-volume dataset adds to Segmentation's page: which mask it draws, which plane it opens on, and what its cell
tools say (§6.13, §6.14). The renderer and the controller call these; they decide nothing else.

Qt-free. Reads go through ``review.data.volume_mask`` (the label stack) and ``ImageRepository``.
"""

from __future__ import annotations

import numpy as np

from review.data.volume_mask import cell_plane_span, footprints, is_volume, look_only, plane_slice, shown_plane  # noqa: F401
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
    from review.core.ui_helpers import norm_timepoint
    from review.data.dataset_dims import source_numbering, source_planes
    from review.data.image_repository import ImageRepository
    from review.data.image_resolver import resolve_ref_by_fov_tp

    view = ctx.state.image_view.z_view
    if not is_volume(ctx) or view.kind != "plane":
        return ""
    info = ctx.state.dataset.pipeline_info or {}
    total = source_planes(ctx)[1] or (info.get("z") or {}).get("planes_total")
    number = int(view.plane_index) + 1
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
    from review.features.image_browser.review_image.collect import review_resolve_image_refs

    if not is_volume(ctx):
        return ""
    mask_ref = review_resolve_image_refs(ctx, fov_raw=fov, tp_raw=tp)[1]
    if mask_ref is None:
        return ""
    span = cell_plane_span(mask_ref, int(nid), source_planes(ctx)[0])
    return "" if span is None else " " + delete_notice(*span)
