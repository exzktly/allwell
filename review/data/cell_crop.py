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
    """Where a cell is cut in a whole-volume dataset: its centre *plane* (the acquisition plane index) and the label image of
    that plane (the edited stack's page), whose slice of the cell is what the outline draws."""

    plane: int
    labels: np.ndarray
    #: The image the cell's crop box is cut from: ``labels`` when the cell has pixels on its centre plane, else its footprint over
    #: all planes (a cell with a gap in Z can be centred on a plane it does not occupy, and then the plane has no outline to draw).
    box_labels: np.ndarray


def _field_stack(ctx, cache: dict, well: str, fov, tp):
    """The field's edited label stack ``(labels, planes)`` (:func:`review.data.volume_mask.edited_stack`), ``None`` when the
    field has no label stack or it does not decode. The mask members of a well are found as any channel's scan finds them, so
    a *cache* that holds none yet is filled by scanning the nuclear channel."""
    from review.data.frame_load import load_well_channel, match_image_ref
    from review.data.volume_mask import edited_stack

    if not cache.get((well, "__mask__", "raw")):
        info = getattr(getattr(getattr(ctx, "state", None), "dataset", None), "pipeline_info", None) or {}
        load_well_channel(ctx, cache, well, str(info.get("nuclear_token") or "").strip().lower())
    masks = cache.get((well, "__mask__", "raw"))
    ref, _kind = match_image_ref(masks, fov, tp) if masks else (None, "")
    return None if ref is None else edited_stack(ctx, ref, well, fov, tp)


def volume_plane_for(ctx, well: str, fov, tp, nucleus_id: int, *, cache: dict | None = None) -> int | None:
    """The plane a whole-volume dataset's cell tile shows for *nucleus_id*: the cell's centre plane as an **acquisition plane
    index** (``pipeline.zstack_cells.cell_centre_plane``, the rule the cell's focus was measured on), read from the field's label
    stack with the saved mask corrections applied. ``None`` for a dataset that is not a whole volume, a field with no label
    stack, and a label the stack does not hold.

    The Scatter popup (:func:`load_cell`) and the Cell Browser (``compose_cell_rgb``) both ask this, so the two surfaces cannot
    show one cell on two planes. The centre plane of **every** cell of the field is worked out on the first ask and kept in
    *cache* (the caller's per-page frame cache), so a page of tiles decodes a field's stack once, not once per tile. Measured on
    an 11 x 2048 x 2048 ``int32`` stack (185 MB) of 1,500 cells three planes deep: the stack decodes in 0.4 to 0.9 s, all 1,500
    centre planes come from one pass in 0.6 s, and the per-cell ``cell_centre_plane`` takes 0.3 s a call (about 8 minutes for
    the same 1,500 tiles). The stack itself is the bounded, shared ``volume_mask.edited_stack`` store."""
    from review.data.volume_mask import is_volume
    from pipeline.zstack_cells import cell_centre_planes
    from review.data.mask_source import mask_signature

    if not is_volume(ctx):
        return None
    cache = {} if cache is None else cache
    key = (well, "__centre_planes__", str(tp), str(fov), mask_signature(ctx, well))
    table = cache.get(key)
    if table is None:
        found = _field_stack(ctx, cache, well, fov, tp)
        table = {} if found is None else cell_centre_planes(found[0], found[1])
        cache[key] = table
    return table.get(int(nucleus_id))


def volume_site(ctx, cache: dict, well: str, fov, tp, nucleus_id: int) -> tuple[VolumeSite | None, str]:
    """``(site, "")`` for a cell of a whole-volume dataset, or ``(None, sentence)`` saying why it cannot be located: the field
    has no label stack, or the stack does not hold the nucleus."""
    found = _field_stack(ctx, cache, well, fov, tp)
    if found is None:
        return None, (f"No segmentation mask was found for {well}, field {fov}, "
                      f"timepoint {tp}, so the cell cannot be located.")
    plane = volume_plane_for(ctx, well, fov, tp, nucleus_id, cache=cache)
    if plane is None:
        return None, f"Nucleus {nucleus_id} is not in the segmentation mask of {well}, field {fov}, timepoint {tp}."
    stack, planes = found
    page = stack[planes.index(plane)]
    box = page if (page == nucleus_id).any() else np.where((stack == nucleus_id).any(axis=0), int(nucleus_id), 0)
    return VolumeSite(plane, page, box), ""


def volume_tile_view(ctx, cache: dict, well: str, fov, tp, channel: str, plane: int) -> tuple[ZView | None, int | None]:
    """``(view, depth)`` that name acquisition plane *plane* of *channel*'s member as the shared chip and label read it: a plane
    view on the member's page of it (``frame_load.resolve_frame``'s numbering of a cut file), and the member's page count.
    ``view`` is ``None`` when the member does not hold the plane."""
    from review.data.dataset_dims import measured_page, source_numbering
    from review.data.frame_load import member_depth

    depth = member_depth(ctx, cache, well, str(channel).strip().lower(), fov, tp) or 0
    numbers = source_numbering(ctx, depth)[0] if depth > 1 else None
    page = measured_page(int(plane), depth, numbers)
    return (None if page is None else ZView("plane", page)), depth


class CellCrops:
    """One cell's crops, loaded once for every channel asked for.

    ``crops`` maps each channel that could be shown to its float crop;
    ``missing`` maps each that could not to the sentence saying why. ``outline``
    is the cell's one-pixel boundary in crop coordinates. ``problem`` is set,
    and everything else empty, when the cell itself could not be found — no
    mask for the field, or no such nucleus in it — so a caller shows that
    sentence instead of an empty frame.
    """

    __slots__ = ("crops", "missing", "outline", "problem")

    def __init__(self, crops=None, missing=None, outline=None, problem: str = "") -> None:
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
    (the field's label stack is decoded once per cache, not per cell); a caller with one cell passes none.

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
    if is_volume(ctx):
        site, why = volume_site(ctx, cache, well, fov, tp, int(nucleus_id))
        if site is None:
            return CellCrops(problem=why)
        plane = site.plane
    arrays = {ch: load_frame_array(ctx, cache, well, str(ch).upper(), tp, fov,
                                   use_tophat=use_tophat, scan_misses=scan_misses,
                                   z_view=z_view, frame_notes=notes, plane=plane)
              for ch in channels}
    if plane is not None:
        mask = site.labels
    else:
        mask = load_mask_array(ctx, cache, well, tp, fov)
    if mask is not None and plane is None:
        # Where the cell sits is where the saved mask corrections put it (``review.data.mask_source``).
        mask = edit_frame_mask(ctx, well, fov, tp, mask)
    if mask is None:
        return CellCrops(problem=f"No segmentation mask was found for {well}, field {fov}, "
                                 f"timepoint {tp}, so the cell cannot be located.")
    box = bbox_for(site.box_labels if plane is not None else mask, int(nucleus_id), CELL_PAD_PX)
    if box is None:
        return CellCrops(problem=f"Nucleus {nucleus_id} is not in the segmentation mask of "
                                 f"{well}, field {fov}, timepoint {tp}.")
    r0, c0, r1, c1 = box
    crops: dict[str, np.ndarray] = {}
    missing: dict[str, str] = {}
    for ch, arr in arrays.items():
        if arr is None:
            missing[ch] = notes.get((well, tp, fov)) or f"no {ch} image for this field and timepoint"
            continue
        arr = np.asarray(arr)
        if arr.ndim != 2 or arr.shape[:2] != mask.shape[:2]:
            missing[ch] = (f"the {ch} image is {arr.shape[1]}×{arr.shape[0]} and the mask "
                           f"{mask.shape[1]}×{mask.shape[0]}, so the cell cannot be cut from it")
            continue
        crops[ch] = arr[r0:r1, c0:c1].astype(np.float32)
    return CellCrops(crops=crops, missing=missing,
                     outline=outline(mask[r0:r1, c0:c1], int(nucleus_id)))
