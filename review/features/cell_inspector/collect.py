"""Read one cell for the inspector: its crop of the intensity stack and of the label stack, its row of the run's table and the
dataset's scale. Qt-free and ctx-reading; **volume-sized work** (a whole field's decode), so callers run it off the GUI thread
(``worker.py``, the headless report's own thread).

Each reader is the app's one: the cell's centre plane is ``review.data.cell_crop.volume_site`` (the rule the Cell Browser and the
Scatter popup share), the label stack is ``review.data.volume_mask.label_stack`` (saved corrections applied), the intensity stack
``review.data.frame_load.field_stack`` and the scale ``review.data.dataset_dims.dataset_scale``. Nothing here opens a file itself.
"""

from __future__ import annotations

import numpy as np

from review.features.cell_inspector.inspector_compute import CellData

#: Said on the card, the status line and the strips' corner when the page's flat field could not be built and the planes are drawn without it.
FLATFIELD_FAILED = "Shown without the flat field: it could not be built."
NOT_VOLUME = "The inspector needs a whole-volume dataset."


def gone(cell) -> str:
    """The sentence for a cell the segmentation no longer holds (a re-run, a correction that deleted it)."""
    return f"cell #{int(cell.nucleus_id):,} of {cell.well}, field {cell.fov}, t {cell.tp} is no longer in the segmentation"


def row_of(ctx, cell) -> dict:
    """The run's row for *cell* as ``{column: value}``, ``{}`` when the table has none (the field is compared as the join does:
    normalised)."""
    from domain.image_identity import (
        FOV_COLUMN_NAMES, NUCLEUS_ID_COLUMN_NAMES, normalize_fov, resolve_identity_column)
    from domain.text_columns import text_column
    from review.data.data_loading import get_rows
    import pandas as pd

    rows = get_rows(ctx, cell.well)
    if rows is None or not len(rows):
        return {}
    id_col = resolve_identity_column(rows, *NUCLEUS_ID_COLUMN_NAMES)
    tp_col = resolve_identity_column(rows, "timepoint")
    fov_col = resolve_identity_column(rows, *FOV_COLUMN_NAMES)
    if id_col is None:
        return {}
    keep = pd.to_numeric(rows[id_col], errors="coerce") == int(cell.nucleus_id)
    if tp_col is not None:
        keep &= text_column(rows, tp_col) == str(cell.tp)
    if fov_col is not None:
        keep &= text_column(rows, fov_col).map(normalize_fov) == normalize_fov(cell.fov)
    hit = rows[keep]
    return {} if not len(hit) else {str(k): v for k, v in hit.iloc[0].to_dict().items()}


def channels_of(ctx) -> list[str]:
    """The channels the inspector offers: the quantified ones, then the nuclear stain (the Scatter popup's list)."""
    chans = [str(c) for c in sorted(ctx.state.channel.fluor_channels or ())]
    nuclear = str((ctx.state.dataset.pipeline_info or {}).get("nuclear_token") or "").strip()
    if nuclear and nuclear.lower() not in {c.lower() for c in chans}:
        chans.append(nuclear)
    return chans


def read_cell(ctx, cell, channel: str, *, stage: str = "raw", flat: tuple | None = None) -> CellData | str:
    """``CellData`` for *cell* (a ``FocusedCell``) shown in *channel*, or a sentence saying why it cannot be drawn.

    *stage* is the page's Stage: ``corrected`` reads the run's corrected stack where it holds these planes (else the raw planes, and
    says so, :data:`~review.domain.side_views.RAW_STRIPS`); ``flatfield`` divides *flat* (``(field, per_plane, failed)`` from :func:`flat_for`)
    out of every raw plane exactly as the side views do (``side_views.flatfielded``); anything else reads the raw planes."""
    from scipy import ndimage as ndi

    from pipeline.zstack import plane_number
    from review.data import frame_load, volume_mask
    from review.data.cell_crop import CELL_PAD_PX, SHARED_WINDOW, display_window, volume_site
    from review.data.dataset_dims import dataset_scale
    from review.data.image_repository import ImageRepository
    from review.domain import side_views as sv

    if not volume_mask.is_volume(ctx):
        return NOT_VOLUME
    nid = int(cell.nucleus_id)
    cache: dict = {}
    site, why = volume_site(ctx, cache, cell.well, cell.fov, cell.tp, nid, crop=False)
    if site is None:
        return gone(cell) if "is not in the segmentation mask" in why else why
    ref = frame_load.mask_ref(cache, cell.well, cell.tp, cell.fov)
    found = None if ref is None else volume_mask.label_stack(ctx, ref, cell.well, cell.fov, cell.tp)
    if found is None:
        return gone(cell)
    labels, planes = found
    here = ndi.find_objects((labels == nid).astype(np.uint8))
    if not here or here[0] is None:
        return gone(cell)
    sz, sy, sx = here[0]
    depth, height, width = labels.shape
    r0, r1 = max(0, sy.start - CELL_PAD_PX), min(height, sy.stop + CELL_PAD_PX)
    c0, c1 = max(0, sx.start - CELL_PAD_PX), min(width, sx.stop + CELL_PAD_PX)
    at_edge = sy.start == 0 or sx.start == 0 or sy.stop == height or sx.stop == width

    corrected = stage == "corrected"
    lower = str(channel).strip().lower()
    note = ""
    stack_ref = None
    if corrected:
        tophat = frame_load.load_well_channel(ctx, cache, cell.well, lower, use_tophat=True)
        stack_ref = frame_load.match_image_ref(tophat, cell.fov, cell.tp)[0] if tophat else None
    raw_ref = frame_load.match_image_ref(frame_load.load_well_channel(ctx, cache, cell.well, lower), cell.fov, cell.tp)[0]
    if stack_ref is None or ImageRepository.page_count(stack_ref) != depth:
        note = sv.RAW_STRIPS if corrected else note
        stack_ref = raw_ref
    if stack_ref is None:
        return f"no {channel} image for this field and timepoint"
    stack = frame_load.field_stack(stack_ref)
    if stack is None:
        return sv.UNREADABLE
    if stack.shape != labels.shape:
        return sv.MISMATCH
    if stage == "flatfield" and flat is not None:
        stack = sv.flatfielded(stack, flat[0], flat[1])
        note = FLATFIELD_FAILED if flat[2] else note
    crop = stack[:, r0:r1, c0:c1].astype(np.float32)
    lab = labels[:, r0:r1, c0:c1]
    window, rule = display_window(crop, ctx.state.image_view.get_lut(channel))
    um_per_px, um_per_plane = dataset_scale(ctx)
    row = row_of(ctx, cell)
    rows_have = set(row)
    means = tuple((c, f"{c.lower()}_mean_intensity") for c in channels_of(ctx) if f"{c.lower()}_mean_intensity" in rows_have)
    return CellData(
        well=cell.well, fov=cell.fov, tp=cell.tp, nucleus_id=nid, channel=channel, intensity=crop, mask=lab == nid,
        others=np.where(lab == nid, 0, lab).astype(np.int32), plane_numbers=tuple(plane_number(i) for i in planes),
        centre_page=planes.index(site.plane), depth=depth, um_per_px=um_per_px, um_per_plane=um_per_plane, row=row,
        mean_columns=means, at_edge=at_edge, note=note, window=window, window_rule="shared" if rule == SHARED_WINDOW else "auto")


def flat_for(ctx, cell, channel: str, on_ready, *, wait: bool = False) -> tuple[tuple | None, bool]:
    """``((field, per_plane, failed), pending)`` for the flat-field Stage: what each raw plane is divided by, from the one source the Segmentation
    page's side views use (the Image Browser's ``image_browser.flatfield_for_strips`` service). *pending* is true while the page's field
    is being built on a worker (*on_ready* runs when it lands); with *wait* (the report, which has no event loop) the field is built on
    the calling thread instead, so a caller never draws an uncorrected plane for a corrected one. Call it on the GUI thread unless
    *wait*. ``(None, False)`` in a build without the Image Browser, which has no flat-field to apply."""
    got = ctx.features.query("image_browser.flatfield_for_strips", ctx, channel, cell.tp, cell.well, on_ready, default=None)
    if got is None:
        return None, False
    token, field, per_plane, pending = got
    if pending and wait:
        field = ctx.features.query("image_browser.flatfield_field_for", ctx, channel, None, cell.tp, cell.well, default=None)
        pending = False
    failed = not pending and field is None and not per_plane and token[0] == "field"     # a built-field method whose build gave nothing
    return (field, per_plane, failed), bool(pending)
