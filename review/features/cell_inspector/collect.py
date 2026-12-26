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
#: Why nothing is drawn on a dataset that is not a whole volume: as a reason (the report's, a restore's) and as the card's sentence.
NOT_VOLUME_REASON = "the inspector needs a whole-volume dataset"
NOT_VOLUME = NOT_VOLUME_REASON[:1].upper() + NOT_VOLUME_REASON[1:] + "."


def gone(cell) -> str:
    """The sentence for a cell the segmentation no longer holds (a re-run, a correction that deleted it)."""
    return f"cell #{int(cell.nucleus_id):,} of {cell.well}, field {cell.fov}, t {cell.tp} is no longer in the segmentation"


def row_of(ctx, cell) -> dict:
    """The run's row for *cell* as ``{column: value}``, ``{}`` when the table has none (looked up as every one-cell lookup is,
    ``domain.image_identity.cell_row_mask``)."""
    from domain.image_identity import cell_row_mask
    from review.data.data_loading import get_rows

    rows = get_rows(ctx, cell.well)
    if rows is None or not len(rows):
        return {}
    keep = cell_row_mask(rows, cell.fov, cell.tp, cell.nucleus_id)
    if keep is None:
        return {}
    hit = rows[keep]
    return {} if not len(hit) else {str(k): v for k, v in hit.iloc[0].to_dict().items()}


#: :func:`read_cell`'s *lut* when the caller passes none: the page's shared window for the channel, read there and then.
PAGE_WINDOW = object()


def read_cell(ctx, cell, channel: str, *, stage: str = "raw", flat: tuple | None = None, lut=PAGE_WINDOW) -> CellData | str:
    """``CellData`` for *cell* (a ``FocusedCell``) shown in *channel*, or a sentence saying why it cannot be drawn.

    *stage* is the page's Stage: ``corrected`` reads the run's corrected stack where it holds these planes (else the raw planes, and
    says so, :data:`~review.domain.side_views.RAW_STRIPS`); ``flatfield`` divides *flat* (``(field, estimate, failed)`` from
    :func:`flat_for`) out of every raw plane exactly as the side views do (``side_views.flatfielded``): by the one field the
    page built for the stack (Q209), or, where there is no stack field to build (no Z handling, one page), by the stack's own
    estimate; anything else reads the raw planes.

    *lut* is the brightness window to draw in: a ``(lo, hi)`` shared window, ``None`` for the crop's own (automatic) one, or
    :data:`PAGE_WINDOW` (the default) for the channel's shared window as the page holds it now. The card reads the page's
    window on the GUI thread and passes it, so what it drew with is what it records."""
    from scipy import ndimage as ndi

    from pipeline.zstack import plane_number
    from review.data import frame_load, volume_mask
    from review.data.cell_crop import display_window, padded_box, popup_channels, volume_site
    from review.data.dataset_dims import dataset_scale, source_planes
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
    r0, c0, r1, c1 = padded_box(sy, sx, (height, width))
    at_edge = sy.start == 0 or sx.start == 0 or sy.stop == height or sx.stop == width

    corrected = stage == "corrected"
    lower = str(channel).strip().lower()
    note = ""
    stack_ref = None
    if corrected:
        tophat = frame_load.load_well_channel(ctx, cache, cell.well, lower, use_tophat=True)
        stack_ref = frame_load.match_image_ref(tophat, cell.fov, cell.tp)[0] if tophat else None
    raw = raw_ref(ctx, cell, channel, cache)
    if stack_ref is None or ImageRepository.page_count(stack_ref) != depth:
        note = sv.RAW_STRIPS if corrected else note
        stack_ref = raw
    if stack_ref is None:
        return f"no {channel} image for this field and timepoint"
    stack = frame_load.field_stack(stack_ref)
    if stack is None:
        return sv.UNREADABLE
    # A run with a Z range or a stride measured fewer planes than the raw member holds: its pages at the cell's planes.
    stack = volume_mask.stack_at_labels(ctx, found, ref, stack, stack_ref)
    if stack is None:
        return sv.MISMATCH
    if stage == "flatfield" and flat is not None:
        field, failed = _flat_field(ctx, stack, planes, flat)
        stack = sv.flatfielded(stack, field)
        note = FLATFIELD_FAILED if failed else note
    crop = stack[:, r0:r1, c0:c1].astype(np.float32)
    lab = labels[:, r0:r1, c0:c1]
    window, rule = display_window(crop, ctx.state.image_view.get_lut(channel) if lut is PAGE_WINDOW else lut)
    um_per_px, um_per_plane = dataset_scale(ctx)
    kept, total = source_planes(ctx)
    row = row_of(ctx, cell)
    rows_have = set(row)
    means = tuple((c, f"{c.lower()}_mean_intensity") for c in popup_channels(ctx) if f"{c.lower()}_mean_intensity" in rows_have)
    return CellData(
        well=cell.well, fov=cell.fov, tp=cell.tp, nucleus_id=nid, channel=channel, intensity=crop, mask=lab == nid,
        others=np.where(lab == nid, 0, lab).astype(np.int32), plane_numbers=tuple(plane_number(i) for i in planes),
        centre_page=planes.index(site.plane), depth=depth,
        total_planes=total if kept is not None else _acquired_pages(raw, depth), um_per_px=um_per_px, um_per_plane=um_per_plane, row=row,
        mean_columns=means, at_edge=at_edge, note=note, window=window, window_rule=rule)


def _acquired_pages(raw, depth: int) -> int:
    """The acquisition's plane count on a dataset whose files hold every acquired plane: the raw member's pages. The label
    volume's *depth* counts only the planes a run with a Z range or a stride measured, so a span printed in acquisition plane
    numbers against it read "planes 8–10 of 6" (WEEKLY_REVIEW_DEC26_TRACKER.md S1). *depth* only when there is no raw member."""
    from review.data.image_repository import ImageRepository

    pages = ImageRepository.page_count(raw) if raw is not None else 0
    return pages if pages and pages >= depth else depth


def _flat_field(ctx, stack: np.ndarray, planes, flat: tuple) -> tuple[np.ndarray | None, bool]:
    """``(field, failed)``: what *stack*'s planes are divided by, from :func:`flat_for`'s *flat* ``(field, estimate, failed)``.
    A built field as it came; when *estimate* (the service had no stack of its own to build from), the one Gaussian field of
    *stack* by the run's rule, from the mean of the planes the run considers (``side_views.stack_gaussian_field``, the helper the
    side views and the Cell Browser share, Q209; *planes* are the acquisition planes of its pages). A run whose range names a
    plane the member does not hold has no field of its own here: the planes stay undivided and *failed* says so."""
    from review.domain import side_views as sv

    field, estimate, failed = flat
    if field is None and estimate:
        z_block = (getattr(ctx.state.dataset, "pipeline_info", None) or {}).get("z")
        try:
            field = sv.stack_gaussian_field(stack, tuple(planes), z_block)
        except ValueError:
            return None, True
    return field, bool(failed)


#: The card's name among a flat-field build's waiters (``review_image.collect.flatfield_field_async``): however often the card asks
#: while the build runs, it is called back once, with the *on_ready* it gave last.
FLAT_OWNER = "cell_inspector"


def raw_ref(ctx, cell, channel: str, cache: dict | None = None):
    """The raw stack member of *cell*'s field in *channel* (an ``ImgRef``), or ``None`` when the dataset has none: what the
    flat-field Stage's one field of the stack is built from (Q209, :func:`flat_for`). Scans the well's files, so the card calls
    it on a worker."""
    from review.data import frame_load

    lower = str(channel).strip().lower()
    found = frame_load.load_well_channel(ctx, {} if cache is None else cache, cell.well, lower)
    return frame_load.match_image_ref(found, cell.fov, cell.tp)[0]


def flat_for(ctx, cell, channel: str, stack_ref, on_ready, *, wait: bool = False) -> tuple[tuple | None, bool]:
    """``((field, estimate, failed), pending)`` for the flat-field Stage: what each raw plane is divided by, from the one source the
    Segmentation page's side views use (the Image Browser's ``image_browser.flatfield_for_strips`` service), given the cell's raw
    stack *stack_ref* (:func:`raw_ref`). A ``gaussian`` field is then the stack's one field from the mean of the planes the run
    considers (Q209), built and cached once for the page and the card alike. *pending* is true while a field is being built on a
    worker (*on_ready* runs when it lands); with *wait* (the headless report, which has no event loop) the service builds the
    field on the calling thread and starts nothing on a worker, so a caller never draws an uncorrected plane for a corrected one.
    Call it on the GUI thread unless *wait*. ``(None, False)`` in a build without the Image Browser, which has no flat-field to
    apply."""
    got = ctx.features.query("image_browser.flatfield_for_strips", ctx, channel, cell.tp, cell.well, on_ready, FLAT_OWNER,
                             stack_ref=stack_ref, wait=wait, default=None)
    if got is None:
        return None, False
    token, field, estimate, pending = got
    failed = not pending and field is None and not estimate and token[0] == "field"     # a built-field method whose build gave nothing
    return (field, estimate, failed), bool(pending)
