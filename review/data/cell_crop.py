"""One cell cut out of a field: its box, its crop, its brightness, its outline.

The Scatter tab's cell popup and the Cell Browser's tiles both show one
segmented cell from a field image. They used to carry a copy each of the same
three steps — the padded bounding box of ``mask == nucleus_id``, a crop scaled to
0..1, the one-pixel outline — and the copies disagreed about brightness: the
Cell Browser used the shared per-channel display window
(``ImageViewState.lut_by_channel``), else the crop's 1st–99th percentile, while
the popup stretched each crop to its own minimum and maximum, so the same cell
looked brighter in one place than the other. Both now come here, and the
brightness rule is :func:`display_window`.

Qt-free and ctx-free: the popup and the Cell Browser call it from a worker
thread.
"""

from __future__ import annotations

from typing import NamedTuple

import numpy as np

from review.domain.channel_roles import image_channels
from review.domain.z_view import ZView

#: The two places this rule is stated to the user, so a caption cannot drift
#: from the rule that drew the pixels.
SHARED_WINDOW = "shared"
AUTO_WINDOW = "auto"


def bbox_for(mask: np.ndarray, nucleus_id: int, pad: int) -> tuple[int, int, int, int] | None:
    """Padded ``(r0, c0, r1, c1)`` box of ``mask == nucleus_id``, clipped to the
    field; ``None`` when the label is not in *mask*."""
    ys, xs = np.where(np.asarray(mask) == nucleus_id)
    if ys.size == 0:
        return None
    r0, r1 = int(ys.min()), int(ys.max()) + 1
    c0, c1 = int(xs.min()), int(xs.max()) + 1
    r0 = max(0, r0 - pad)
    c0 = max(0, c0 - pad)
    r1 = min(mask.shape[0], r1 + pad)
    c1 = min(mask.shape[1], c1 + pad)
    return r0, c0, r1, c1


def display_window(crop: np.ndarray, shared: tuple[float, float] | None
                   ) -> tuple[tuple[float, float], str]:
    """The ``(lo, hi)`` a crop is shown with, and which rule chose it.

    The shared per-channel window when there is one (tuned in any image
    viewer), else the crop's own 1st–99th percentile. A window whose top does
    not exceed its bottom is widened by one so a flat crop still draws.
    """
    if shared is not None:
        lo, hi = float(shared[0]), float(shared[1])
        rule = SHARED_WINDOW
    else:
        a = np.asarray(crop, dtype=np.float32)
        finite = a[np.isfinite(a)]
        if finite.size == 0:
            return (0.0, 1.0), AUTO_WINDOW
        lo = float(np.percentile(finite, 1.0))
        hi = float(np.percentile(finite, 99.0))
        rule = AUTO_WINDOW
    if hi <= lo:
        hi = lo + 1.0
    return (lo, hi), rule


def normalise(crop: np.ndarray, window: tuple[float, float]) -> np.ndarray:
    """*crop* scaled to 0..1 against *window*, clipped."""
    lo, hi = float(window[0]), float(window[1])
    if hi <= lo:
        hi = lo + 1.0
    a = np.asarray(crop, dtype=np.float32)
    # A pixel with no value draws black, never NaN into the composite.
    return np.nan_to_num(np.clip((a - lo) / (hi - lo), 0.0, 1.0), nan=0.0)


def window_sentence(rule: str, channel: str, over_planes: bool = False) -> str:
    """The sentence a one-cell view prints for its brightness rule (*rule* from :func:`display_window`): the Scatter popup's
    chip and the Cell Inspector's line share these words. The automatic window is taken over what the view windows: the
    popup's one centre-plane crop, and the inspector's crop of every plane (*over_planes*), which it says, because the same
    cell's centre plane is then drawn at another brightness than in the popup."""
    if rule == AUTO_WINDOW:
        where = " over its planes" if over_planes else ""
        return f"Brightness: automatic for this cell{where} (1st–99th percentile)"
    return f"Brightness: the shared {channel} window, as in the Cell Browser and Image Table"


def grey_with_outline(crop: np.ndarray, window, outline_mask, ink: str) -> np.ndarray:
    """*crop* in grey against *window* (``HxWx3`` ``uint8``), with *outline_mask*'s pixels in *ink*, a ``#rrggbb`` colour (the
    theme's ``cell_outline``, passed in: this layer reads no theme). The Scatter cell popup's picture and the Cell Inspector's
    XY plane are both drawn by it."""
    disp = (normalise(crop, window) * 255.0).astype(np.uint8)
    rgb = np.stack([disp, disp, disp], axis=-1)
    if outline_mask is not None and np.shape(outline_mask) == rgb.shape[:2]:
        digits = str(ink).lstrip("#")
        rgb[np.asarray(outline_mask, dtype=bool)] = [int(digits[i:i + 2], 16) for i in (0, 2, 4)]
    return rgb


def popup_channels(ctx) -> list[str]:
    """The channels a one-cell view offers: the quantified ones, then the nuclear stain. The one list the Scatter cell
    popup, the Tracking film, the Cell Inspector and the 3-D view offer (``review.domain.channel_roles.image_channels``)."""
    return image_channels(ctx.state.channel.fluor_channels, ctx.state.dataset.pipeline_info)


def outline(mask_crop: np.ndarray, nucleus_id: int) -> np.ndarray:
    """The one-pixel boundary of label *nucleus_id* inside *mask_crop* (bool)."""
    m = np.asarray(mask_crop).astype(np.int32)
    padded = np.pad(m, 1, mode="constant", constant_values=0)
    center = padded[1:-1, 1:-1]
    return (center == nucleus_id) & (
        (center != padded[:-2, 1:-1]) | (center != padded[2:, 1:-1])
        | (center != padded[1:-1, :-2]) | (center != padded[1:-1, 2:])
    )


#: Padding around a nucleus's box, in pixels. One value for every surface that
#: crops a single cell, so a cell is framed the same in the popup and a tile.
CELL_PAD_PX = 18


# ── a whole-volume dataset: the cell's own centre plane ──────────────────────────────────────────────────────────────

class VolumeSite(NamedTuple):
    """Where a cell is cut in a whole-volume dataset, worked out once for every cell of its field (:func:`_field_sites`)."""

    #: The cell's centre plane, as an acquisition plane index (what the frame readers' ``plane=`` takes).
    plane: int
    #: The padded ``(r0, c0, r1, c1)`` crop box (:data:`CELL_PAD_PX`): the cell's slice on its centre plane when it has pixels
    #: there, else its footprint over every plane (a cell with a gap in Z can be centred on a plane it does not occupy).
    box: tuple[int, int, int, int]
    #: The centre plane's label image inside :attr:`box`, a copy (so the field's stack is not held for it), which the outline is
    #: drawn from. Copied only for the cells a page or popup asked for (:func:`_build_sites`'s *want*), ``None`` for the rest, which
    #: :func:`volume_site` fills from the stack when one is asked for later.
    mask_crop: np.ndarray | None
    #: Whether the cell has pixels on its centre plane; when it has none the outline is empty and the surfaces say so.
    centred: bool
    #: The field's ``(height, width)``, which a channel's image must match to be cut with this box.
    shape: tuple[int, int]


#: The one sentence both cell surfaces show for a cell with no pixels on its centre plane.
NO_CENTRE_PIXELS_NOTE = "This cell has no pixels on its centre plane; outline not drawn."

#: What :func:`_field_sites` keeps for a field with no label stack.
_NO_STACK: tuple[tuple[int, int] | None, dict[int, VolumeSite]] = (None, {})


def _field_stack(ctx, cache: dict, well: str, fov, tp):
    """The field's edited label stack ``(labels, planes)`` (:func:`review.data.volume_mask.edited_stack`), ``None`` when the
    field has no label stack or it does not decode. The mask members of a well are found as any channel's scan finds them
    (``frame_load.mask_ref``), so a *cache* that holds none yet is filled by scanning the nuclear channel."""
    from review.data.frame_load import load_well_channel, mask_ref
    from review.data.volume_mask import edited_stack

    if not cache.get((well, "__mask__", "raw")):
        # getattr: written for a caller that passes no context, or a partial one.
        info = getattr(getattr(getattr(ctx, "state", None), "dataset", None), "pipeline_info", None) or {}
        load_well_channel(ctx, cache, well, str(info.get("nuclear_token") or "").strip().lower())
    ref = mask_ref(cache, well, tp, fov)
    return None if ref is None else edited_stack(ctx, ref, well, fov, tp)


def padded_box(sl_y: slice, sl_x: slice, shape: tuple[int, int]) -> tuple[int, int, int, int]:
    """``(r0, c0, r1, c1)``: an object's bounding slices widened by :data:`CELL_PAD_PX`, clipped to *shape* (``(height,
    width)``). The one margin a cell's crop has, in the Cell Browser, the Scatter popup and the Cell Inspector."""
    return (max(0, sl_y.start - CELL_PAD_PX), max(0, sl_x.start - CELL_PAD_PX),
            min(shape[0], sl_y.stop + CELL_PAD_PX), min(shape[1], sl_x.stop + CELL_PAD_PX))


class StackObjects:
    """Where each cell of a field's label stack (``ZYX``) is: ``scipy.ndimage.find_objects`` of the whole stack, and of each page
    on its first ask. The one place a cell's footprint over every plane, its slice on one page and the pages it occupies are
    found, for the sites of the tiles (:func:`_build_sites`) and the Cell Browser's strips (``cell_browser._tiles_load``), one per
    field through :func:`field_objects`. It holds the stack, so a page keeps one at a time (:data:`_OBJECTS`): the tables built
    from it keep the answers, not the stack."""

    def __init__(self, stack: np.ndarray) -> None:
        from scipy import ndimage as ndi

        self._ndi = ndi
        #: The label stack the answers are of.
        self.stack = stack
        self.shape = (int(stack.shape[1]), int(stack.shape[2]))
        #: ``find_objects`` of the whole stack: cell *n*'s ``(z, y, x)`` slices at ``n - 1``, ``None`` for an absent id.
        self.footprint = ndi.find_objects(stack)
        self._pages: dict[int, list] = {}

    def on_page(self, page: int, cell: int) -> tuple[slice, slice] | None:
        """Cell *cell*'s ``(y, x)`` slices on *page* of the stack, ``None`` when it has no pixel there."""
        if page not in self._pages:
            self._pages[page] = self._ndi.find_objects(self.stack[page])
        found = self._pages[page]
        return found[cell - 1] if cell - 1 < len(found) else None

    def footprint_box(self, cell: int) -> tuple[int, int, int, int] | None:
        """The padded box (:data:`CELL_PAD_PX`) of the cell's footprint over **every** plane it occupies, ``None`` for an id the
        stack does not hold."""
        where = self.footprint[cell - 1] if cell - 1 < len(self.footprint) else None
        return None if where is None else padded_box(where[1], where[2], self.shape)

    def occupied(self, cell: int) -> tuple[int, ...]:
        """The pages the cell has pixels on, in order (a page between two of them that it skips is not one)."""
        where = self.footprint[cell - 1] if cell - 1 < len(self.footprint) else None
        if where is None:
            return ()
        return tuple(page for page in range(where[0].start, where[0].stop) if self.on_page(page, cell) is not None)


#: The page cache's key for the one field whose :class:`StackObjects` is kept: ``(field key, StackObjects)``. One slot, so a page
#: that visits many fields holds one field's label stack through it at a time (the tables built from it keep the answers).
_OBJECTS = ("", "__stack_objects__")


def field_objects(cache: dict, key: tuple, stack: np.ndarray) -> StackObjects:
    """The :class:`StackObjects` of the field *key*'s label *stack*, made once and shared by every table built from the field in
    this page's *cache*: the tiles' sites (:func:`_field_sites`) and the Cell Browser's strips (``cell_browser._tiles_load``), so
    the whole-stack ``find_objects`` is one pass per field. Another field, or another array for this one (the shared store
    decoded it again after an edit), replaces it."""
    held = cache.get(_OBJECTS)
    if held is None or held[0] != key or held[1].stack is not stack:
        held = cache[_OBJECTS] = (key, StackObjects(stack))
    return held[1]


def field_objects_key(ctx, well: str, fov, tp) -> tuple:
    """The key :func:`field_objects` keeps a field's objects under: the field and its saved mask corrections."""
    from review.data.mask_source import mask_signature

    return well, str(tp), str(fov), mask_signature(ctx, well)


def _build_sites(stack: np.ndarray, planes: tuple[int, ...], want: frozenset[int] = frozenset(),
                 objects: StackObjects | None = None) -> tuple[tuple[int, int], dict[int, VolumeSite]]:
    """``((height, width), {cell id: VolumeSite})`` for every cell of a field's label stack. Each cell's centre plane is one
    pass over the voxels (``pipeline.zstack_cells.cell_centre_planes``), its box comes from ``scipy.ndimage.find_objects``
    (:class:`StackObjects`: of the whole stack for a cell with no pixels on its centre plane, of that plane's page otherwise) and
    not from a per-cell ``np.where`` over the frame. The label crop is copied out (so the table holds nothing of the stack) only for the cells in *want*:
    measured on 1,500 cells of one field, a copy for every cell is 21 MiB a field, and a metric-sorted page of 50 tiles in 50
    fields would hold about a GiB of crops no tile reads."""
    from pipeline.zstack_cells import cell_centre_planes

    objects = StackObjects(stack) if objects is None else objects
    shape = objects.shape
    sites: dict[int, VolumeSite] = {}
    for cell, plane in cell_centre_planes(stack, planes).items():
        page_no = planes.index(plane)
        here = objects.on_page(page_no, cell)
        on_plane = here is not None
        box = padded_box(here[0], here[1], shape) if on_plane else objects.footprint_box(cell)
        crop = stack[page_no][box[0]:box[2], box[1]:box[3]].copy() if cell in want else None
        sites[cell] = VolumeSite(plane, box, crop, on_plane, shape)
    return shape, sites


def _field_sites(ctx, cache: dict, well: str, fov, tp, want: frozenset[int] = frozenset()):
    """``(shape, {cell id: VolumeSite})`` of a field, built on the first ask (label crops copied for the cells in *want*) and kept in *cache* (the caller's per-page frame
    cache), so a page of tiles decodes a field's stack once, and a page that visits more fields than the bounded
    ``volume_mask.edited_stack`` store holds (a metric-sorted page interleaves them) still does: the table, not the stack, is
    what later tiles of the field read. ``(None, {})`` for a field with no label stack."""
    from review.data.mask_source import mask_signature

    key = (well, "__sites__", str(tp), str(fov), mask_signature(ctx, well))
    table = cache.get(key)
    if table is None:
        found = _field_stack(ctx, cache, well, fov, tp)
        table = (_NO_STACK if found is None
                 else _build_sites(*found, want, field_objects(cache, field_objects_key(ctx, well, fov, tp), found[0])))
        cache[key] = table
    return table


def volume_plane_for(ctx, well: str, fov, tp, nucleus_id: int, *, cache: dict | None = None) -> int | None:
    """The plane a whole-volume dataset's cell tile shows for *nucleus_id*: the cell's centre plane as an **acquisition plane
    index** (``pipeline.zstack_cells.cell_centre_plane``, the rule the cell's focus was measured on), read from the field's label
    stack with the saved mask corrections applied. ``None`` for a dataset that is not a whole volume, a field with no label
    stack, and a label the stack does not hold.

    The Scatter popup (:func:`load_cell`) and the Cell Browser (``compose_cell_rgb``) both ask this, so the two surfaces cannot
    show one cell on two planes. Every cell of the field is worked out on the first ask (:func:`_field_sites`). Measured on an
    11 x 2048 x 2048 ``int32`` stack (185 MB) of 1,500 cells three planes deep: the stack decodes in 0.4 to 0.9 s, all 1,500
    centre planes come from one pass in 0.6 s, and the per-cell ``cell_centre_plane`` takes 0.3 s a call (about 8 minutes for
    the same 1,500 tiles). The stack itself is the bounded, shared ``volume_mask.edited_stack`` store."""
    from review.data.volume_mask import is_volume

    if not is_volume(ctx):
        return None
    site = _field_sites(ctx, {} if cache is None else cache, well, fov, tp)[1].get(int(nucleus_id))
    return None if site is None else site.plane


class NotInMaskText(str):
    """:func:`not_in_mask_sentence`'s sentence: the type says the mask does not hold the cell, so no caller reads the words."""


def not_in_mask_sentence(nucleus_id, well: str, fov, tp) -> NotInMaskText:
    """The one sentence for a cell the field's segmentation mask does not hold, said by every path that cannot find it."""
    return NotInMaskText(f"Nucleus {nucleus_id} is not in the segmentation mask of {well}, field {fov}, timepoint {tp}.")


def _no_mask_sentence(well: str, fov, tp) -> str:
    """The one sentence for a field with no segmentation mask, said by every path that cannot locate a cell."""
    return f"No segmentation mask was found for {well}, field {fov}, timepoint {tp}, so the cell cannot be located."


def volume_site(ctx, cache: dict, well: str, fov, tp, nucleus_id: int, *, want=(), crop: bool = True
                ) -> tuple[VolumeSite | None, str]:
    """``(site, "")`` for a cell of a whole-volume dataset, or ``(None, sentence)`` saying why it cannot be located: the field
    has no label stack, or the stack does not hold the nucleus.

    *want* is every nucleus id the caller will cut from this field (a page's descriptors of it): the field's table, built on the
    first ask, copies a label crop for those and the asked cell only. With *crop* (the default) the site returned has its
    ``mask_crop``; a cell outside *want* whose field table is already built is cut again from the field's stack. A caller that
    only reads the plane or the note passes ``crop=False``."""
    nucleus_id = int(nucleus_id)
    shape, sites = _field_sites(ctx, cache, well, fov, tp, frozenset(int(c) for c in want) | {nucleus_id})
    if shape is None:
        return None, _no_mask_sentence(well, fov, tp)
    site = sites.get(nucleus_id)
    if site is None:
        return None, not_in_mask_sentence(nucleus_id, well, fov, tp)
    if crop and site.mask_crop is None:
        found = _field_stack(ctx, cache, well, fov, tp)
        if found is None:
            return None, _no_mask_sentence(well, fov, tp)
        stack, planes = found
        box = site.box
        site = sites[nucleus_id] = site._replace(mask_crop=stack[planes.index(site.plane)][box[0]:box[2], box[1]:box[3]].copy())
    return site, ""


class CellCrops:
    """One cell's crops, loaded once for every channel asked for.

    ``crops`` maps each channel that could be shown to its float crop;
    ``missing`` maps each that could not to the sentence saying why. ``outline``
    is the cell's one-pixel boundary in crop coordinates. ``problem`` is set,
    and everything else empty, when the cell itself could not be found — no
    mask for the field, or no such nucleus in it — so a caller shows that
    sentence instead of an empty frame.
    """

    __slots__ = ("crops", "missing", "outline", "problem", "note")

    def __init__(self, crops=None, missing=None, outline=None, problem: str = "", note: str = "") -> None:
        #: A sentence the surface adds under the image (:data:`NO_CENTRE_PIXELS_NOTE`); ``""`` for most cells.
        self.note = note
        self.crops: dict[str, np.ndarray] = dict(crops or {})
        self.missing: dict[str, str] = dict(missing or {})
        self.outline = outline
        self.problem = problem


def load_cell(ctx, *, well: str, fov: str, tp: str, nucleus_id: int,
              channels: list[str], use_tophat: bool = False,
              z_view: ZView = ZView.MEASURED, frame_notes: dict | None = None, cache: dict | None = None) -> CellCrops:
    """Crop *nucleus_id* out of its field for each of *channels*.

    Cell tiles are always the image the run measured (*z_view* is ``ZView.MEASURED``, passed explicitly to every
    frame read and not read from the shared view): the outline and the measurement belong to that image, so a
    cell shown on another plane would be a picture the run never saw. A plane choice for cell tiles would enter
    here, as this argument. In a whole-volume dataset, which has no single measured image, the measured image of a cell is its
    own centre plane (:func:`volume_plane_for`): every channel is read at that plane and the outline is the cell's slice on it,
    so the pixels and the outline are one plane. *cache* is the frame cache a caller cutting several cells from one field shares
    (the field's label stack is decoded once per cache, not per cell, and its cells' boxes are found once); a caller with one cell passes none.

    Every frame comes through :mod:`review.data.frame_load`, addressed by well,
    field and timepoint — the resolver the Image Table and the Cell Browser use,
    which refuses an ambiguous match rather than guessing a file. Safe to run off
    the GUI thread, as the Cell Browser's loader does.
    """
    from review.data.frame_load import load_frame_array, load_mask_array
    from review.data.mask_source import edit_frame_mask
    from review.data.volume_mask import is_volume

    cache = {} if cache is None else cache
    scan_misses: set = set()
    notes: dict = {} if frame_notes is None else frame_notes
    plane = None
    site = None
    if is_volume(ctx):
        site, why = volume_site(ctx, cache, well, fov, tp, int(nucleus_id))
        if site is None:
            return CellCrops(problem=why)
        plane = site.plane
    arrays = {ch: load_frame_array(ctx, cache, well, str(ch).upper(), tp, fov,
                                   use_tophat=use_tophat, scan_misses=scan_misses,
                                   z_view=z_view, frame_notes=notes, plane=plane)
              for ch in channels}
    if site is not None:
        shape, box, mask_crop = site.shape, site.box, site.mask_crop
    else:
        mask = load_mask_array(ctx, cache, well, tp, fov)
        if mask is not None:
            # Where the cell sits is where the saved mask corrections put it (``review.data.mask_source``).
            mask = edit_frame_mask(ctx, well, fov, tp, mask)
        if mask is None:
            return CellCrops(problem=_no_mask_sentence(well, fov, tp))
        box = bbox_for(mask, int(nucleus_id), CELL_PAD_PX)
        if box is None:
            return CellCrops(problem=not_in_mask_sentence(nucleus_id, well, fov, tp))
        shape, mask_crop = mask.shape[:2], mask[box[0]:box[2], box[1]:box[3]]
    r0, c0, r1, c1 = box
    crops: dict[str, np.ndarray] = {}
    missing: dict[str, str] = {}
    for ch, arr in arrays.items():
        if arr is None:
            missing[ch] = notes.get((well, tp, fov)) or f"no {ch} image for this field and timepoint"
            continue
        arr = np.asarray(arr)
        if arr.ndim != 2 or arr.shape[:2] != tuple(shape):
            missing[ch] = (f"the {ch} image is {arr.shape[1]}×{arr.shape[0]} and the mask "
                           f"{shape[1]}×{shape[0]}, so the cell cannot be cut from it")
            continue
        crops[ch] = arr[r0:r1, c0:c1].astype(np.float32)
    return CellCrops(crops=crops, missing=missing, outline=outline(mask_crop, int(nucleus_id)),
                     note="" if site is None or site.centred else NO_CENTRE_PIXELS_NOTE)
