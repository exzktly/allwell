"""The strip and side-view tiles of a whole-volume dataset, read and composed on the loader's daemon thread.

:func:`compose_cell_strip` and :func:`compose_cell_side` are the counterparts of ``worker.compose_cell_rgb`` for the *Planes
strip* and *Side view* choices of *Tiles show*; the pixels are painted by ``tiles_compute`` and this module finds them: the planes
the cell occupies (from the field's label stack, with the saved mask corrections applied), the channels' planes, and the box that
holds the cell on every one of them.

**What is held while a page loads.** A field's label stack is the bounded, shared ``volume_mask.edited_stack`` store. A field's
*channel* stacks are read here, once for the field (``frame_load.field_stack``: every page decoded through the decode door), and
the page's cache keeps **one field's** at a time: a channel stack is about 92 MB for an 11 x 2048 x 2048 ``uint16`` field, so a
page that visits many fields must not hold them all. The loader hands this module a page's cells grouped by field
(:func:`field_order`), so each field's stacks are read once however the page's sort order interleaves its fields. What a tile keeps
of a field is its crops, never its stacks.
"""

from __future__ import annotations

import numpy as np

from pipeline.zstack import held_planes, plane_number
from review.data.cell_crop import _field_stack, _no_mask_sentence, _padded, volume_site
from review.data.volume_mask import is_volume
from review.features.image_browser.cell_browser import tiles_compute as tc
from review.features.image_browser.cell_browser.collect import CellDescriptor

#: The page cache's key for the one field whose channel stacks are held: ``(field, {channel: (stack, planes) or None})``.
_HELD = ("", "__strip_stacks__")


def field_key(desc: CellDescriptor) -> tuple[str, str, str]:
    return desc.well, str(desc.tp_token), str(desc.fov)


def field_order(descriptors: list[CellDescriptor]) -> list[int]:
    """The offsets of *descriptors* grouped by field, fields in the order they first appear and cells in their own order, so a
    page whose sort interleaves its fields reads each field's channel stacks once."""
    groups: dict[tuple, list[int]] = {}
    for offset, desc in enumerate(descriptors):
        groups.setdefault(field_key(desc), []).append(offset)
    return [offset for group in groups.values() for offset in group]


def channel_stack(ctx, cache: dict, well: str, channel: str, fov, tp, use_tophat: bool, scan_misses: set | None
                  ) -> tuple[np.ndarray, tuple[int, ...]] | None:
    """``(stack, planes)``: one channel's whole member for a field as ``ZYX`` in its own dtype and the acquisition plane index of
    each page (the member's own record, else the dataset's kept planes when their number is the member's depth, else each page its
    own index: ``pipeline.zstack.held_planes``, which the label stack's planes are found by). The corrected stack is read when
    *use_tophat*, falling back to the raw member for a field that has none corrected (as ``load_frame_array`` does). ``None``
    when the field has no such member or it does not decode."""
    from review.data.dataset_dims import source_planes
    from review.data.frame_load import base_channel, field_stack, load_well_channel, match_image_ref
    from review.data.image_repository import ImageRepository

    chan = base_channel(str(channel).upper()).strip().lower()
    ref = None
    for tophat in ((True, False) if use_tophat else (False,)):
        fluor = load_well_channel(ctx, cache, well, chan, use_tophat=tophat, scan_misses=scan_misses)
        ref = match_image_ref(fluor, fov, tp)[0] if fluor else None
        if ref is not None:
            break
    if ref is None:
        return None
    stack = field_stack(ref)
    if stack is None:
        return None
    held = held_planes(ImageRepository.plane_indices(ref), source_planes(ctx)[0], len(stack))
    return stack, (held if held is not None else tuple(range(len(stack))))


def _channel_stacks(ctx, cache: dict, desc: CellDescriptor, channels: list[str], use_tophat: bool, scan_misses: set | None) -> list:
    """Each shown channel's :func:`channel_stack` of the cell's field, read the first time the field asks and kept until another
    field does (this module's docstring)."""
    field = (*field_key(desc), bool(use_tophat))
    held = cache.get(_HELD)
    if held is None or held[0] != field:
        cache[_HELD] = held = (field, {})
    by_channel = held[1]
    for channel in channels:
        if channel not in by_channel:
            by_channel[channel] = channel_stack(ctx, cache, desc.well, channel, desc.fov, desc.tp_token, use_tophat, scan_misses)
    return [by_channel[channel] for channel in channels]


def _field_table(ctx, cache: dict, desc: CellDescriptor):
    """``((height, width), planes, {cell id: (occupied pages, padded box)})`` for every cell of the field's label stack, built on
    the first ask and kept in *cache* (so a page's cells of the field share one pass: ``scipy.ndimage.find_objects`` on each page,
    not a search of the stack per cell); ``None`` for a field with no label stack. A cell's box is its footprint over every plane
    it occupies, padded (:data:`review.data.cell_crop.CELL_PAD_PX`), so the cell is in frame on every square."""
    from scipy import ndimage as ndi

    from review.data.mask_source import mask_signature

    key = (desc.well, "__strips__", str(desc.tp_token), str(desc.fov), mask_signature(ctx, desc.well))
    if key in cache:
        return cache[key]
    found = _field_stack(ctx, cache, desc.well, desc.fov, desc.tp_token)
    table = None
    if found is not None:
        stack, planes = found
        shape = (int(stack.shape[1]), int(stack.shape[2]))
        pages = [ndi.find_objects(stack[page]) for page in range(len(planes))]
        cells: dict[int, tuple[tuple[int, ...], tuple[int, int, int, int]]] = {}
        for nid in range(1, max((len(p) for p in pages), default=0) + 1):
            here = [(page, objs[nid - 1]) for page, objs in enumerate(pages) if nid - 1 < len(objs) and objs[nid - 1] is not None]
            if here:
                y0 = min(sl[0].start for _p, sl in here)
                y1 = max(sl[0].stop for _p, sl in here)
                x0 = min(sl[1].start for _p, sl in here)
                x1 = max(sl[1].stop for _p, sl in here)
                cells[nid] = (tuple(page for page, _sl in here), _padded(slice(y0, y1), slice(x0, x1), shape))
        table = (shape, planes, cells)
    cache[key] = table
    return table


def _crop_volume(entry, planes: tuple[int, ...], pages: list[int], box, shape) -> np.ndarray | None:
    """One channel's crops of the label stack's *pages* inside *box*, ``(len(pages), height, width)`` ``float32``; a page the
    channel's member does not hold is NaN (drawn black, and not read as a measured zero). ``None`` for a channel that is not read
    or whose image is not the mask's shape."""
    if entry is None:
        return None
    stack, held = entry
    if tuple(stack.shape[1:]) != tuple(shape):
        return None
    r0, c0, r1, c1 = box
    out = np.full((len(pages), r1 - r0, c1 - c0), np.nan, np.float32)
    for k, page in enumerate(pages):
        acquisition = planes[page]
        if acquisition in held:
            out[k] = stack[held.index(acquisition), r0:r1, c0:c1]
    return out


def _locate(ctx, cache: dict, desc: CellDescriptor, frame_notes: dict | None) -> tuple | None:
    """``(planes, occupied pages, box, shape, centre page, label stack)`` of the cell, or ``None`` after saying why in
    *frame_notes* (the loader reports it under the count as it does any tile it could not draw)."""
    if not is_volume(ctx):
        return None
    try:
        nid = int(float(desc.nucleus_id))
    except (TypeError, ValueError):
        return None
    key = field_key(desc)
    table = _field_table(ctx, cache, desc)
    if table is None:
        if frame_notes is not None:
            frame_notes[key] = _no_mask_sentence(desc.well, desc.fov, desc.tp_token)
        return None
    shape, planes, cells = table
    entry = cells.get(nid)
    if entry is None:
        if frame_notes is not None:
            frame_notes[key] = f"Nucleus {nid} is not in the segmentation mask of {desc.well}, field {desc.fov}, timepoint {desc.tp_token}."
        return None
    site, why = volume_site(ctx, cache, desc.well, desc.fov, desc.tp_token, nid, crop=False)
    if site is None:
        if frame_notes is not None:
            frame_notes[key] = why
        return None
    found = _field_stack(ctx, cache, desc.well, desc.fov, desc.tp_token)
    if found is None:
        return None
    return planes, entry[0], entry[1], shape, planes.index(site.plane), found[0]


def compose_cell_strip(ctx, desc: CellDescriptor, channels: list[str], show_boundaries: bool, cache: dict,
                       lut_by_channel: dict | None = None, tint_by_channel: dict | None = None, use_tophat: bool = False,
                       scan_misses: set | None = None, extents: dict | None = None, frame_notes: dict | None = None
                       ) -> tc.StripTile | None:
    """The *Planes strip* tile of one cell of a whole-volume dataset: a square for each plane it occupies plus one either side
    (:func:`~review.features.image_browser.cell_browser.tiles_compute.strip_kinds`), numbered by the acquisition's plane numbers,
    each painted as a Centre plane tile is (the Image choice, brightness windows and colours apply to every square), the outline
    on the planes the cell occupies. ``None`` when the cell cannot be located (said in *frame_notes*) or no channel could be read."""
    located = _locate(ctx, cache, desc, frame_notes)
    if located is None:
        return None
    from review.data.dataset_dims import source_planes

    planes, occupied, box, shape, centre, labels = located
    nid = int(float(desc.nucleus_id))
    kinds = tc.strip_kinds(list(occupied), len(planes))
    pages = [page for page, _kind in kinds]
    stacks = _channel_stacks(ctx, cache, desc, channels, use_tophat, scan_misses)
    volumes = [_crop_volume(entry, planes, pages, box, shape) for entry in stacks]
    r0, c0, r1, c1 = box
    label_crops = [labels[page, r0:r1, c0:c1] if kind == tc.OCCUPIED else None for page, kind in kinds]
    rgbs = tc.planes_strip_rgb(volumes, channels, lut_by_channel or {}, tint_by_channel or {}, label_crops, nid, show_boundaries, extents)
    if rgbs is None:
        return None
    total = source_planes(ctx)[1]
    squares = tuple(tc.StripSquare(rgb, plane_number(planes[page]), kind, page == centre, total)
                    for rgb, (page, kind) in zip(rgbs, kinds))
    return tc.StripTile(tc.strip_header(desc.well, desc.fov, nid, squares[0].number, squares[-1].number), squares)


def compose_cell_side(ctx, desc: CellDescriptor, channels: list[str], show_boundaries: bool, cache: dict, fit_px: int,
                      lut_by_channel: dict | None = None, tint_by_channel: dict | None = None, use_tophat: bool = False,
                      scan_misses: set | None = None, extents: dict | None = None, frame_notes: dict | None = None
                      ) -> tc.SideTile | None:
    """The *Side view* tile of one cell: its box on its centre plane over the XZ cut through its centroid, over **every** plane
    of the field. *fit_px* is the edge the XY crop is drawn in (the tile's), which sets the screen scale Z is stretched for
    (``review.domain.side_views.plan_stretch``); the micrometre scale is the dataset's (``dataset_scale``). ``None`` as
    :func:`compose_cell_strip`."""
    located = _locate(ctx, cache, desc, frame_notes)
    if located is None:
        return None
    from review.data.dataset_dims import dataset_scale
    from review.domain import side_views as sv

    planes, _occupied, box, shape, centre, labels = located
    nid = int(float(desc.nucleus_id))
    pages = list(range(len(planes)))
    stacks = _channel_stacks(ctx, cache, desc, channels, use_tophat, scan_misses)
    volumes = [_crop_volume(entry, planes, pages, box, shape) for entry in stacks]
    r0, c0, r1, c1 = box
    um_px, um_plane = dataset_scale(ctx)
    return tc.side_view_rgb(volumes, channels, lut_by_channel or {}, tint_by_channel or {}, labels[:, r0:r1, c0:c1], nid, centre,
                            sv.plane_aspect(um_px, um_plane), um_plane, fit_px / max(r1 - r0, c1 - c0), show_boundaries, extents)
