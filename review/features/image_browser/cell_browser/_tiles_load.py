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
from review.data.cell_crop import (
    _field_stack, _no_mask_sentence, field_objects, field_objects_key, not_in_mask_sentence, volume_site,
)
from review.data.volume_mask import is_volume
from review.features.image_browser.cell_browser import tiles_compute as tc
from review.features.image_browser.cell_browser.collect import CellDescriptor

#: The page cache's key for the one field whose channel stacks are held: ``(field, {channel: (stack, planes) or None})``.
_HELD = ("", "__strip_stacks__")

#: The page cache's key for the flat-field the page divides out of each raw channel stack: ``{(well, timepoint, channel):
#: (field, estimate)}``, planned on the UI thread (:func:`flat_plans` in the controller) because the build is the XY image's and
#: touches the shared flat-field state; the loader thread only divides.
FLAT = ("", "__strip_flat__")

#: The page cache's key set when a flat-field could not be divided out (its shape is not the frame's): the loader reports it as
#: ``flat_refused`` and the count line says the flat-field was not applied.
FLAT_REFUSED = ("", "__strip_flat_refused__")

#: The page cache's key set when a channel's planes were divided by a flat field: the loader reports it as ``flat_divided`` and
#: the count line says the tiles are divided.
FLAT_DIVIDED = ("", "__strip_flat_divided__")

#: The page cache's key for the planes a channel has no image on: ``{channel: {plane number}}``, which the loader reports when the
#: page finishes and the count line says (``gap_sentences``).
GAPS = ("", "__strip_gaps__")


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
    from review.data.frame_load import base_channel, field_stack, resolve_member_ref
    from review.data.image_repository import ImageRepository

    chan = base_channel(str(channel).upper()).strip().lower()
    ref, _kind = resolve_member_ref(ctx, cache, well, chan, fov, tp, use_tophat=use_tophat, scan_misses=scan_misses)
    if ref is None:
        return None
    stack = field_stack(ref)
    if stack is None:
        return None
    held = held_planes(ImageRepository.plane_indices(ref), source_planes(ctx)[0], len(stack))
    return stack, (held if held is not None else tuple(range(len(stack))))


def _channel_stacks(ctx, cache: dict, desc: CellDescriptor, channels: list[str], use_tophat: bool, scan_misses: set | None) -> list:
    """Each shown channel's ``(stack, planes, field)`` for the cell's field (:func:`channel_stack`, and the flat field its crops are
    divided by, or ``None``), read the first time the field asks and kept until another field does (this module's docstring).

    On the flat-field Stage a built field is divided out **crop by crop** (:func:`_crop_volume`): the division is per pixel
    (``pipeline.flatfield.apply_flatfield``), so a crop of the divided plane is the crop divided by the field's crop, and the page
    never holds a ``float32`` copy of a whole stack. A ``gaussian`` field is the stack's own, the one a whole-volume run divides
    every plane by (Q209): it is estimated here, on the worker, from the mean of the planes the run considers
    (``side_views.stack_gaussian_field``, the helper the side views' build uses), and then divided out crop by crop like a built
    one."""
    which = (*field_key(desc), bool(use_tophat))
    held = cache.get(_HELD)
    if held is None or held[0] != which:
        cache[_HELD] = held = (which, {})
    by_channel = held[1]
    flat = cache.get(FLAT) or {}
    for channel in channels:
        if channel not in by_channel:
            entry = channel_stack(ctx, cache, desc.well, channel, desc.fov, desc.tp_token, use_tophat, scan_misses)
            plan = flat.get((desc.well, str(desc.tp_token), channel))
            divisor = None
            if entry is not None and plan is not None and not use_tophat:
                divisor = _flat_divisor(ctx, cache, entry, plan)
            by_channel[channel] = None if entry is None else (*entry, divisor)
    return [by_channel[channel] for channel in channels]


def _flat_divisor(ctx, cache: dict, entry: tuple, plan: tuple) -> np.ndarray | None:
    """The flat field one channel's crops are divided by, from its page *plan* ``(field, estimate)``: the built field, or the
    stack's own Gaussian field when *estimate* (``side_views.stack_gaussian_field``, the run's rule, Q209). ``None``, with
    :data:`FLAT_REFUSED` set so the count line says the planes are shown undivided, when no field of the run's can be made from
    this member (the run's range names a plane it does not hold) or the field is not the frame's shape (as ``apply_flatfield``
    leaves such a plane); :data:`FLAT_DIVIDED` is set for a field that is divided out."""
    field, estimate = plan
    if field is None and estimate:
        from review.domain import side_views as sv

        z_block = (getattr(ctx.state.dataset, "pipeline_info", None) or {}).get("z")
        try:
            field = sv.stack_gaussian_field(entry[0], tuple(entry[1]), z_block)
        except ValueError:
            cache[FLAT_REFUSED] = True
            return None
    if field is not None and tuple(np.shape(field)) != tuple(entry[0].shape[1:]):
        cache[FLAT_REFUSED] = True
        return None
    if field is not None:
        cache[FLAT_DIVIDED] = True
    return field


def _field_table(ctx, cache: dict, desc: CellDescriptor):
    """``((height, width), planes, {cell id: (occupied pages, padded box)})`` for every cell of the field's label stack, built on
    the first ask and kept in *cache* (so a page's cells of the field share one pass, not a search of the stack per cell);
    ``None`` for a field with no label stack. The pass is the field's one ``cell_crop.StackObjects`` (``cell_crop.field_objects``),
    the one the tiles' sites were found with, so the stack's ``find_objects`` runs once per field. A cell's box is its footprint
    over every plane it occupies, padded (``StackObjects.footprint_box``, the box ``cell_crop._build_sites`` gives a cell off its
    centre plane), so the cell is in frame on every square."""
    which = field_objects_key(ctx, desc.well, desc.fov, desc.tp_token)
    key = ("__strips__", *which)
    if key in cache:
        return cache[key]
    found = _field_stack(ctx, cache, desc.well, desc.fov, desc.tp_token)
    table = None
    if found is not None:
        stack, planes = found
        objects = field_objects(cache, which, stack)
        cells = {nid: (objects.occupied(nid), objects.footprint_box(nid))
                 for nid, where in enumerate(objects.footprint, start=1) if where is not None}
        table = (objects.shape, planes, cells)
    cache[key] = table
    return table


def _crop_volume(entry, planes: tuple[int, ...], pages: list[int], box, shape) -> np.ndarray | None:
    """One channel's crops of the label stack's *pages* inside *box*, ``(len(pages), height, width)`` ``float32``, each divided by
    the entry's flat field's crop when it has one (``pipeline.flatfield.apply_flatfield``, the XY image's rule); a page the
    channel's member does not hold is NaN (drawn black, and not read as a measured zero, nor moving the window). ``None`` for a
    channel that is not read or whose image is not the mask's shape."""
    if entry is None:
        return None
    stack, held, field = entry
    if tuple(stack.shape[1:]) != tuple(shape):
        return None
    r0, c0, r1, c1 = box
    out = np.full((len(pages), r1 - r0, c1 - c0), np.nan, np.float32)
    flat = None if field is None else np.asarray(field, np.float32)[r0:r1, c0:c1]
    for k, page in enumerate(pages):
        acquisition = planes[page]
        if acquisition in held:
            crop = stack[held.index(acquisition), r0:r1, c0:c1]
            if flat is not None:
                from pipeline.flatfield import apply_flatfield

                crop = apply_flatfield(crop, flat)
            out[k] = crop
    return out


def note_gaps(cache: dict, channels: list[str], stacks: list, planes: tuple[int, ...], pages: list[int]) -> None:
    """Record in the page's cache each channel's planes (as the acquisition's numbers) among *pages* that its member does not hold,
    so a square drawn black for it is said, not left to read as a dark plane."""
    gaps = cache.setdefault(GAPS, {})
    for channel, entry in zip(channels, stacks):
        if entry is None:
            continue
        missing = {plane_number(planes[page]) for page in pages if planes[page] not in entry[1]}
        if missing:
            gaps.setdefault(channel, set()).update(missing)


def gap_sentences(gaps: dict) -> list[str]:
    """``GFP has no image on planes 3, 7.`` for each channel of *gaps* (``{channel: plane numbers}``), channels in name order and
    named as the page's channel chips name them (upper case)."""
    from util.z_words import plane_list

    return [f"{str(channel).upper()} has no image on {plane_list(numbers)}." for channel, numbers in sorted(gaps.items()) if numbers]


def _locate(ctx, cache: dict, desc: CellDescriptor, frame_notes: dict | None) -> tuple | None:
    """``(planes, occupied pages, box, shape, centre page, label stack)`` of the cell, or ``None`` after saying why in
    *frame_notes* (the loader reports it under the count as it does any tile it could not draw)."""
    if not is_volume(ctx):
        return None
    try:
        nid = int(float(desc.nucleus_id))
    except (TypeError, ValueError):
        return None
    # ``volume_site`` says why a cell cannot be located (no label stack, a cell the mask does not hold) in the words every tile
    # uses; past it, the field's table holds the cell.
    site, why = volume_site(ctx, cache, desc.well, desc.fov, desc.tp_token, nid, crop=False)
    if site is None:
        if frame_notes is not None:
            frame_notes[field_key(desc)] = why
        return None
    table = _field_table(ctx, cache, desc)
    found = _field_stack(ctx, cache, desc.well, desc.fov, desc.tp_token) if table is not None else None
    if found is None or nid not in table[2]:
        # The site and the table are found in the same label stack, so this is a stack the shared store could not give again, or
        # a cell it no longer holds: said in the words every tile uses, never a tile left blank and unsaid.
        if frame_notes is not None:
            frame_notes[field_key(desc)] = (_no_mask_sentence(desc.well, desc.fov, desc.tp_token) if found is None
                                            else not_in_mask_sentence(nid, desc.well, desc.fov, desc.tp_token))
        return None
    shape, planes, cells = table
    entry = cells[nid]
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
    note_gaps(cache, channels, stacks, planes, pages)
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
    note_gaps(cache, channels, stacks, planes, pages)
    r0, c0, r1, c1 = box
    um_px, um_plane = dataset_scale(ctx)
    return tc.side_view_rgb(volumes, channels, lut_by_channel or {}, tint_by_channel or {}, labels[:, r0:r1, c0:c1], nid, centre,
                            sv.plane_aspect(um_px, um_plane), um_plane, um_px, fit_px / max(r1 - r0, c1 - c0), show_boundaries, extents)
