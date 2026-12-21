"""Cell Browser image loading — composes per-cell thumbnails off the UI thread.

Given a page of :class:`~review.features.image_browser.cell_browser.collect.CellDescriptor`,
loads each cell's FOV channel images + segmentation mask (reusing the Image Table
loaders, so the zipfile cache is shared), crops to the cell, and builds a
multi-channel composite RGB. Runs on a daemon thread and pushes results back to
the GUI through a queued ``Signal`` (the smFISH / Playground bridge pattern) so
the grid fills incrementally and the UI never blocks. Composition is numpy-only.
"""

from __future__ import annotations

import logging
import threading
from typing import Any

import numpy as np
from PySide6.QtCore import QObject, Signal

from review.features.image_browser.cell_browser.collect import CellDescriptor
from review.features.image_browser.cell_browser._tiles_load import (
    FLAT, FLAT_DIVIDED, FLAT_REFUSED, GAPS, compose_cell_side, compose_cell_strip, field_order,
)
from review.features.image_browser.cell_browser.tiles_compute import CENTRE, PLANES, SIDE, Layer, burn_outline, paint, widen_extents, window_over
from widgets.lut_cmaps import resolve_channel_tint
from review.data.cell_crop import CELL_PAD_PX, NO_CENTRE_PIXELS_NOTE, bbox_for, normalise, volume_site
from review.data.frame_load import field_label, load_frame_array, load_mask_array, plane_view
from review.data.mask_source import edit_frame_mask
from review.data.volume_mask import is_volume
from review.domain.z_view import ZView

_logger = logging.getLogger("review")


def _bbox_for(mask_arr, nucleus_id: int, pad: int) -> tuple | None:
    """Padded (r0, c0, r1, c1) bounding box of ``mask == nucleus_id``; None if absent."""
    return bbox_for(mask_arr, nucleus_id, pad)


def _norm01(crop, bounds: tuple | None = None) -> np.ndarray:
    """Scale a 2-D float crop to 0..1 by the shared window, else the crop's 1–99th percentile
    (``review/data/cell_crop.display_window`` — the rule the Scatter cell popup uses too)."""
    return normalise(crop, window_over(crop, bounds))


def compose_cell_rgb(ctx, desc: CellDescriptor, channels: list[str],
                     show_boundaries: bool, cache: dict,
                     lut_by_channel: dict[str, tuple] | None = None,
                     tint_by_channel: dict[str, tuple] | None = None,
                     use_tophat: bool = False,
                     scan_misses: set | None = None,
                     extents: dict | None = None,
                     frame_notes: dict | None = None,
                     page_cells: dict | None = None) -> np.ndarray | None:
    """Multi-channel composite RGB (uint8) of one cell, or None if unrenderable.

    *cache* is a per-page dict so each FOV's mask + channel arrays load once.
    *lut_by_channel* maps a lower-cased channel token to its shared ``(lo, hi)``
    display window (S4); a channel with an entry uses that fixed brightness,
    others auto-scale per crop. *tint_by_channel* overrides the additive display
    colour per channel (else the fixed per-index palette). *use_tophat* selects
    the corrected (top-hat) image instead of raw.

    *extents*, when given, is widened in place to each channel's least and greatest
    finite pixel in this cell's crop (``{channel_lower: (lo, hi)}``): what the
    Brightness page's slider spans (design tracker P3).

    *scan_misses* has the same per-page lifetime as *cache* and does the job
    ``cache`` cannot: an image scan that comes up empty is deliberately not
    cached (an empty result must not pin "this well has no images" for the
    session), so without a shared set every cell re-walks the directory for an
    absent well/channel. Measured over ten cells against one absent channel:
    ten walks without it, one with, each walk emitting its own log line. The
    pixels are identical either way -- this is wall-clock and log noise.

    *page_cells* maps ``(well, tp_token, fov)`` to the nucleus ids the page cuts from that field (see :func:`page_cells_of`): a
    whole-volume field's table copies a label crop for those cells only.
    """
    lut_by_channel = lut_by_channel or {}
    tint_by_channel = tint_by_channel or {}
    try:
        nid = int(float(desc.nucleus_id))
    except (TypeError, ValueError):
        return None
    # A whole-volume dataset has no single measured image: the tile is the cell's own centre plane, found once per field
    # (``cell_crop.volume_plane_for``, the rule the Scatter popup uses too), and the outline is the cell's slice on it.
    site = None
    if is_volume(ctx):
        want = (page_cells or {}).get((desc.well, str(desc.tp_token), str(desc.fov)), ())
        site, why = volume_site(ctx, cache, desc.well, desc.fov, desc.tp_token, nid, want=want)
        if site is None:
            if frame_notes is not None:
                frame_notes[(desc.well, str(desc.tp_token), str(desc.fov))] = why     # the loader reports it as it does a missing plane
            return None
    # Load the channel arrays FIRST: load_frame_array (→ load_well_channel) populates
    # the (well, "__mask__", "raw") cache entry as a side effect, and
    # load_mask_array depends on it. Calling load_mask_array before any
    # load_frame_array always missed → every cell rendered as "—".
    chan_arrays = [
        load_frame_array(ctx, cache, desc.well, ch, desc.tp_token, desc.fov,
                         use_tophat=use_tophat, scan_misses=scan_misses,
                         z_view=ZView.MEASURED, frame_notes=frame_notes, plane=None if site is None else site.plane)
        for ch in channels
    ]
    if site is not None:
        shape, box, mask_crop = site.shape, site.box, site.mask_crop
    else:
        mask_full = load_mask_array(ctx, cache, desc.well, desc.tp_token, desc.fov)
        if mask_full is None:
            return None
        # The cell's outline and crop box follow the saved mask corrections (``review.data.mask_source``).
        mask_full = np.asarray(edit_frame_mask(ctx, desc.well, desc.fov, desc.tp_token, mask_full))
        box = _bbox_for(mask_full, nid, CELL_PAD_PX)
        if box is None:
            return None
        shape, mask_crop = mask_full.shape[:2], mask_full[box[0]:box[2], box[1]:box[3]]
    r0, c0, r1, c1 = box

    layers: list[Layer] = []
    for i, arr in enumerate(chan_arrays):
        if arr is None:
            continue
        arr = np.asarray(arr)
        if arr.ndim != 2 or arr.shape[:2] != tuple(shape):
            continue
        key = str(channels[i]).strip().lower()
        crop = arr[r0:r1, c0:c1]
        widen_extents(extents, key, crop)
        layers.append(Layer(crop, window_over(crop, lut_by_channel.get(key)), resolve_channel_tint(channels[i], i, tint_by_channel)))
    if not layers:
        return None

    out = paint((r1 - r0, c1 - c0), layers)
    if show_boundaries:
        burn_outline(out, mask_crop, nid)
    return out


def page_cells_of(descriptors: list[CellDescriptor]) -> dict[tuple[str, str, str], frozenset[int]]:
    """``{(well, tp_token, fov): the nucleus ids of that field}`` for a page of descriptors: what :func:`compose_cell_rgb` is
    told so a field's table copies a label crop for the page's own cells."""
    out: dict[tuple[str, str, str], set[int]] = {}
    for desc in descriptors:
        try:
            nid = int(float(desc.nucleus_id))
        except (TypeError, ValueError):
            continue
        out.setdefault((desc.well, str(desc.tp_token), str(desc.fov)), set()).add(nid)
    return {key: frozenset(ids) for key, ids in out.items()}


def centre_plane_token(ctx, desc: CellDescriptor, channels: list[str], cache: dict) -> str:
    """The identity token of a whole-volume tile, ``Z:center 6/11``: the plane the cell is centred on
    (:func:`review.data.cell_crop.volume_site`, found already for the tile and kept in *cache*), numbered and counted as the
    shared chip and label number the first channel's member (:func:`review.data.frame_load.plane_view`). ``""`` for a dataset
    that is not a whole volume and for a cell with no centre plane."""
    if not is_volume(ctx) or not channels:
        return ""
    try:
        nid = int(float(desc.nucleus_id))
    except (TypeError, ValueError):
        return ""
    site, _why = volume_site(ctx, cache, desc.well, desc.fov, desc.tp_token, nid, crop=False)
    if site is None:
        return ""
    lower = str(channels[0]).strip().lower()
    view, depth = plane_view(ctx, cache, desc.well, lower, desc.fov, desc.tp_token, site.plane)
    if view is None:
        return ""
    return field_label(ctx, view, well=desc.well, fov=desc.fov, tp=desc.tp_token, channel=lower, depth=depth, centre=True)


def centre_plane_note(ctx, desc: CellDescriptor, cache: dict) -> str:
    """:data:`~review.data.cell_crop.NO_CENTRE_PIXELS_NOTE` for a whole-volume tile whose cell has no pixels on its centre plane
    (so its outline is not drawn), else ``""``; the tile's tooltip carries it."""
    if not is_volume(ctx):
        return ""
    try:
        nid = int(float(desc.nucleus_id))
    except (TypeError, ValueError):
        return ""
    site, _why = volume_site(ctx, cache, desc.well, desc.fov, desc.tp_token, nid, crop=False)
    return "" if site is None or site.centred else NO_CENTRE_PIXELS_NOTE


class CellImageLoader(QObject):
    """Loads a page of cell thumbnails on a daemon thread.

    Emits ``cell_ready`` per composed cell and ``page_finished`` at the end. Every
    payload carries the ``gen`` token captured at launch so the controller can
    drop results from a superseded filter run.
    """

    cell_ready = Signal(object)      # {"gen", "index", "rgb", "desc", "extents", "z_token", "z_note", "tile"}
    page_finished = Signal(object)   # {"gen", "count"}

    def __init__(self, ctx) -> None:
        super().__init__()
        self._ctx = ctx
        # The most recent generation token handed to load_page. A daemon
        # loader checks this before every compose and bails the instant a
        # newer page supersedes it — otherwise a burst of rapid paging left a
        # pile of unbounded daemon threads all still reading the shared
        # zipfile cache (which a dataset swap can invalidate mid-read),
        # producing noisy exceptions and wasted work (audit E22).
        self._latest_gen: int = -1

    def cancel(self) -> None:
        """Supersede any in-flight loader so it stops before its next compose.

        Called on dataset swap / teardown: bumping ``_latest_gen`` past every
        live page token makes each running thread's ``gen != self._latest_gen``
        check trip, so it stops reading the (soon-to-be-invalidated) cache.
        """
        self._latest_gen += 1

    def load_page(self, descriptors: list[CellDescriptor], start_index: int,
                  channels: list[str], show_boundaries: bool, gen: int,
                  use_tophat: bool = False, tile_mode: str = CENTRE, fit_px: int = 110, flat: dict | None = None) -> None:
        """Spawn a daemon thread that composes *descriptors* and emits each.

        *tile_mode* is what each tile shows (``tiles_compute``'s ``CENTRE`` / ``PLANES`` / ``SIDE``). A strip or a side view is
        the payload's ``tile`` (``rgb`` is then ``None``); the cells are composed field by field (:func:`field_order`) so a page
        whose sort interleaves its fields reads each field's channel stacks once, and each is emitted with its own ``index``.
        *fit_px* is the edge a side view's XY crop is drawn in. *flat* is the flat-field plan of the page (``{(well, timepoint,
        channel): (field, per_plane)}``, ``_tiles_load.FLAT``) when the Stage is flat-field: strips and side views divide it out
        of each raw plane on this thread."""
        self._latest_gen = gen
        # Snapshot the shared per-channel LUT + tint (S4) on the GUI thread so
        # the daemon thread doesn't read ctx state concurrently; a copy is cheap
        # and the page reloads whenever the LUT/tint/source could matter.
        _iv = getattr(self._ctx.state, "image_view", None)
        lut_map = dict(_iv.lut_by_channel) if _iv is not None else {}
        tint_map = dict(_iv.tint_by_channel) if _iv is not None else {}

        def _run() -> None:
            cache: dict[str, Any] = {FLAT: dict(flat or {})}
            # Same lifetime as `cache`: one page, one scan per absent
            # well/channel rather than one per cell.
            scan_misses: set = set()
            frame_notes: dict = {}        # why a frame was not drawn, one dict per page
            unshown: dict[str, int] = {}  # sentence -> tiles left blank for it
            extents: dict = {}            # each channel's pixel extent over the page, for the Brightness slider
            n = 0
            page_cells = page_cells_of(descriptors)
            order = range(len(descriptors)) if tile_mode == CENTRE else field_order(descriptors)
            for offset in order:
                desc = descriptors[offset]
                # A newer page (or a dataset swap that bumped the gen) has
                # superseded this run — stop compositing immediately instead
                # of grinding through the rest of the page against a cache
                # that may already be invalidated (audit E22).
                if gen != self._latest_gen:
                    return
                tile = None
                try:
                    if tile_mode == PLANES:
                        rgb, tile = None, compose_cell_strip(self._ctx, desc, channels, show_boundaries, cache, lut_map, tint_map,
                                                             use_tophat, scan_misses, extents, frame_notes)
                    elif tile_mode == SIDE:
                        rgb, tile = None, compose_cell_side(self._ctx, desc, channels, show_boundaries, cache, fit_px, lut_map,
                                                            tint_map, use_tophat, scan_misses, extents, frame_notes)
                    else:
                        rgb = compose_cell_rgb(self._ctx, desc, channels,
                                               show_boundaries, cache, lut_map,
                                               tint_map, use_tophat,
                                               scan_misses=scan_misses, extents=extents,
                                               frame_notes=frame_notes, page_cells=page_cells)
                    drawn = rgb is not None or tile is not None
                    z_token = centre_plane_token(self._ctx, desc, channels, cache) if drawn else ""
                    z_note = centre_plane_note(self._ctx, desc, cache) if drawn else ""
                except Exception:
                    _logger.debug("cell_browser: compose failed for %r",
                                  desc, exc_info=True)
                    rgb = tile = None
                    z_token = z_note = ""
                if rgb is None and tile is None:
                    sentence = frame_notes.get((desc.well, desc.tp_token, desc.fov))
                    if sentence:
                        unshown[sentence] = unshown.get(sentence, 0) + 1
                self.cell_ready.emit({
                    "gen": gen, "index": start_index + offset,
                    "rgb": rgb, "desc": desc, "extents": dict(extents),
                    "z_token": z_token, "z_note": z_note, "tile": tile,
                })
                n += 1
            self.page_finished.emit({"gen": gen, "count": n, "unshown": dict(unshown),
                                      "gaps": {c: sorted(n) for c, n in (cache.get(GAPS) or {}).items()},
                                      "flat_divided": bool(cache.get(FLAT_DIVIDED)),
                                      "flat_refused": bool(cache.get(FLAT_REFUSED))})

        t = threading.Thread(target=_run, name="cell-browser-loader", daemon=True)
        t.start()
