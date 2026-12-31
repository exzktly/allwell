"""What a dataset offers along each dimension: wells, channels, timepoints, FOVs.

Every image grid in the app starts by asking the same four questions — which
wells are loaded, which channel tokens can be shown, which timepoints and which
fields of view exist — and each answer is a fact about the dataset rather than
about any one tab's layout. The Image Table fills its axis dropdowns from these,
and the Playground fills its single-frame selectors from the same lists so the
two cannot disagree about what a dataset contains.

Each option list has the same two-tier shape: prefer what the run recorded in
``pipeline_info.json``, and fall back to scanning the loaded CSVs when it
recorded nothing (older runs, custom schemas). The fallback is what keeps a
dataset usable when its sidecar is thin, and it is deliberately *not* the first
choice — the sidecar names every value the run produced, while the cache only
names the ones whose rows happen to be loaded.

It lives in the data layer because both callers are removable features. The
Playground used to import these out of the Image Table's controller, so a build
without the Image Table had no Playground either, whatever the profile manifest
claimed.
"""

from __future__ import annotations

from util.timepoint import sort_key as tp_sort_key
from review.data.frame_load import MONTAGE_TOKEN, NUC_SEG_TOKEN, base_channel, binary_variant, norm_token
from review.data.nanowell_images import is_nanowell_frame
from review.domain.viewer_state import parse_rc
from review.domain.z_view import is_volume_block


def dataset_is_volume(ctx) -> bool:
    """Whether the open dataset is a whole-volume run: its ``z`` block says so (:func:`review.domain.z_view.is_volume_block`).
    Its cells are 3-D objects, so a count of smFISH voxels or spots is of the whole cell and is not a 2-D run's pixel count."""
    return is_volume_block((ctx.state.dataset.pipeline_info or {}).get("z"))


def channel_options(ctx) -> list[str]:
    """All channel tokens available for selection (uppercase for display).

    Sourced from the canonical ``ctx.state.channel.fluor_channels`` /
    ``ctx.state.channel.smfish_channels`` lists (built by ``_recalculate_threshold`` from
    pipeline_info.json + CSV detection — same lists every other tab uses).
    Falls back to the raw ``ctx.state.dataset.pipeline_info`` dict for the rare case
    where the tab is repopulated before the first ``_recalculate_threshold``
    pass. Adds the virtual ``NUC+SEG`` token at the end when a nuclear
    channel is known — that's where the pre-rendered segmentation overlay
    images live, and they're how the Image Table replaces the old Movie
    Montage tab.
    """
    info = ctx.state.dataset.pipeline_info or {}
    chans: list[str] = []

    fluor = list(ctx.state.channel.fluor_channels or [])
    if not fluor:
        nuclear_pi = (info.get("nuclear_token") or "").strip().lower()
        if nuclear_pi:
            fluor.append(nuclear_pi)
        for tok in info.get("fluor_tokens", []) or []:
            tok = str(tok).strip().lower()
            if tok and tok not in fluor:
                fluor.append(tok)
    for tok in fluor:
        tok = str(tok).strip().lower()
        if tok and tok not in chans:
            chans.append(tok)

    smfish = ctx.state.channel.smfish_channels or []
    for tok in smfish:
        tok = str(tok).strip().lower()
        if tok and tok not in chans:
            chans.append(tok)

    options = [c.upper() for c in chans]

    # Binary variants — "<CHAN> (binary)" renders that channel's ThreshFracOn
    # threshold-binary (positive cells white). Offered right after the real
    # channels so a nested row axis can mix e.g. NIR, GFP and GFP (binary). The
    # render/load path decodes the token (see ``frame_load.base_channel``).
    options += [binary_variant(c) for c in options]

    seg_tok = (ctx.state.channel.seg_channel_token or "").strip()
    if not seg_tok:
        seg_tok = (info.get("nuclear_token") or "").strip()
    from review.domain.qc_params import is_nanowell_run
    if is_nanowell_run(info):
        # A nanowell run writes no segmentation overlay — NUC+SEG would be "(no image)" in every cell — and keeps
        # one stitched montage per well and timepoint, the picture it analysed: that is offered first instead,
        # then the nanowell frames only the Nanowells feature can draw (``nanowell_images``).
        options[:0] = [MONTAGE_TOKEN] + _nanowell_montages(ctx, info, chans)
        options += _nanowell_metric_maps(ctx)
    elif seg_tok:
        options.append(NUC_SEG_TOKEN)

    # Append user-defined ratio metrics as virtual channels.  The display
    # label "GFP/RFP" is what appears in the dropdown; _find_ratio_for_channel
    # resolves it back to the RatioMetric at render time.
    for r in (ctx.state.channel.ratio_metrics or []):
        lbl = r.display_label()
        if lbl and lbl not in options:
            options.append(lbl)

    return options


def _nanowell_frames_in_build(ctx) -> bool:
    # getattr: written for a caller that passes no context, or a partial one.
    features = getattr(ctx, "features", None)
    return features is not None and features.service("image_table.nanowell_frame") is not None


def _nanowell_montages(ctx, info: dict, chans: list[str]) -> list[str]:
    """``MONTAGE <CH>`` for every fluorescence channel the run read — the phase channel's montage is ``MONTAGE``."""
    if not _nanowell_frames_in_build(ctx):
        return []
    from review.data.frame_load import phase_channel
    from review.data.nanowell_images import montage_token

    phase = phase_channel(info)
    return [montage_token(c) for c in chans if c and c != phase]


def _nanowell_metric_maps(ctx) -> list[str]:
    """``NW: <metric>`` for every per-nanowell metric of the dataset (read from the tables' header rows only)."""
    if not _nanowell_frames_in_build(ctx):
        return []
    from review.data.nanowell_images import metric_token
    from review.data.observations import nanowell_metric_specs

    specs = nanowell_metric_specs(ctx, list(ctx.state.dataset.well_paths or {})) or ()
    return [metric_token(m.label) for m in specs]


def cache_column_tokens(ctx, column: str) -> list[str]:
    """Unique normalised ``fov`` or ``timepoint`` tokens across every well.

    From the per-well summaries (``well_summary.well_summaries``), not the row
    cache: the cache is bounded and holds the wells that fit, so the options it
    offered depended on what happened to be in memory. Tokens keep the order the
    wells and their rows present them, as the scan of the cached frames did.
    """
    seen: dict[str, None] = {}
    from review.data.well_summary import well_summaries

    for summary in well_summaries(ctx.state.dataset):
        for tok in summary.tokens(column):
            seen.setdefault(tok, None)
    return list(seen)


def timepoint_options(ctx) -> list[str]:
    info = ctx.state.dataset.pipeline_info or {}
    seen: list[str] = []
    for tp in (info.get("available_timepoints") or []):
        tok = norm_token(tp)
        if tok and tok not in seen:
            seen.append(tok)
    if seen:
        return sorted(seen, key=tp_sort_key)
    # Fallback: derive timepoints from loaded CSV rows when pipeline_info
    # doesn't list them (older runs, custom schemas, etc.).
    return sorted(cache_column_tokens(ctx, "timepoint"), key=tp_sort_key)


def fov_options(ctx) -> list[str]:
    info = ctx.state.dataset.pipeline_info or {}
    seen: list[str] = []
    for fv in (info.get("available_fovs") or []):
        tok = norm_token(fv)
        if tok and tok not in seen:
            seen.append(tok)
    if seen:
        return seen
    return cache_column_tokens(ctx, "fov")


def well_options(ctx) -> list[str]:
    return sorted(ctx.state.dataset.well_paths.keys(), key=parse_rc)


def source_planes(ctx) -> tuple[tuple[int, ...] | None, int | None]:
    """``(kept, total)``: which planes of the acquired stack the dataset's files hold, from the acquisition record.

    *kept* is the 0-based acquisition indices the files hold, in file order (``z_plane_indices_kept``, which a Subset cut or a
    stride at conversion writes), and *total* the acquired stack's plane count (``z_planes``). Both are ``None`` for a dataset
    whose files hold every plane the acquisition had (no cut), whose record is absent or unreadable, or whose timepoints
    disagree about *which* planes they keep: the files' own numbering is then the original one. When the timepoints agree on the kept
    planes but state different ``z_planes`` (or the one cut timepoint states only a depth per channel), *kept* is returned and
    *total* is ``None``: the plane numbers are known and the acquired count is not, so a caller prints the numbers without a total.
    The record is the dataset's loaded copy (``DatasetState.acquisition_record``, read once by ``begin_load``): this runs on the
    GUI thread and opens no file.
    """
    # getattr: the flat-field preview's worker snapshot (review_image/collect.py) carries no acquisition_record.
    return planes_of_record(getattr(ctx.state.dataset, "acquisition_record", None))


def planes_of_record(record: dict | None) -> tuple[tuple[int, ...] | None, int | None]:
    """``(kept, total)`` of an acquisition *record* already in hand, as :func:`source_planes` reads the dataset's loaded copy: ``(None, None)`` for no record or one that does not describe a cut."""
    if record is None:
        return None, None
    from util.acquisition_record import dataset_z

    z = dataset_z(record)
    kept = z["kept"]
    if kept is None:
        return None, None
    total = z["z_planes"]
    return kept, (total if isinstance(total, int) and not isinstance(total, bool) and total >= 1 else None)


def stated_pixel_size_um(z_block: dict | None, record: dict | None) -> float | None:
    """The XY pixel size in micrometres, in the order a run states it (``pipeline.zstack_volume.stated_scale``): the one the
    run was given (the sidecar's ``z`` block, when a whole-volume run was entered one), else the acquisition *record*'s, else
    ``None``."""
    from util.acquisition_record import recorded_pixel_size_um

    stated = (z_block or {}).get("pixel_size_um")
    if isinstance(stated, (int, float)) and not isinstance(stated, bool) and stated > 0:
        return float(stated)
    return recorded_pixel_size_um(record)


def dataset_scale(ctx) -> tuple[float | None, float | None]:
    """``(um_per_px, um_per_plane)`` of the open dataset, each ``None`` when the run and the acquisition record do not state it:
    the XY pixel size (:func:`stated_pixel_size_um`) and the micrometres between two **stored** planes, which is
    ``util.acquisition_record.um_per_plane_index`` (between two acquired planes, the one conversion every Z distance in the app
    is made with) times the acquired planes between neighbouring stored ones (a file a converter cut: 1 when none is cut, and
    ``None`` for a cut whose kept planes are not evenly spaced, which no one number describes). The acquisition record is the
    dataset's loaded copy (:func:`source_planes`)."""
    from util.acquisition_record import effective_z_step, um_per_plane_index

    info = ctx.state.dataset.pipeline_info or {}
    z_block = info.get("z") or {}
    record = ctx.state.dataset.acquisition_record
    entered = z_block.get("z_step_um")
    entered = float(entered) if isinstance(entered, (int, float)) and not isinstance(entered, bool) and entered > 0 else None
    per_index = um_per_plane_index(record, entered)
    kept = source_planes(ctx)[0]
    gap, _reason = effective_z_step(per_index, kept) if per_index is not None else (None, None)
    return stated_pixel_size_um(z_block, record), gap


def original_numbers(kept: tuple[int, ...] | None, depth: int) -> tuple[int, ...] | None:
    """The plane *numbers* (from 1, the acquisition's own) of a file's *depth* pages, or ``None`` when the file's own order
    is the acquisition's (no cut, or a cut whose record does not describe a file of this depth)."""
    if kept is None or len(kept) != depth:
        return None
    from pipeline.zstack import plane_number

    return tuple(plane_number(i) for i in kept)


def source_numbering(ctx, depth: int) -> tuple[tuple[int, ...] | None, int | None]:
    """``(numbers, total)`` for a raw member of *depth* pages: the acquisition's number of each page and the acquired stack's
    plane count, ``(None, None)`` when the file's own numbering is the acquisition's. The acquisition record is read once per
    dataset (``ReviewImageState.source_planes``), so the Segmentation frame, its chip and the image table's identity label
    ask the one question the one way."""
    # getattr: written for a caller that passes no context, or a partial one.
    ri = getattr(getattr(ctx, "state", None), "review_image", None)
    cached = getattr(ri, "source_planes", None)
    if cached is None:
        cached = source_planes(ctx)
        if ri is not None:
            ri.source_planes = cached
    kept, total = cached
    numbers = original_numbers(kept, depth)
    return numbers, (total if numbers is not None else None)


def measured_page(measured_index: int | None, depth: int, numbers: tuple[int, ...] | None) -> int | None:
    """The page of a *depth*-page file that the run's recorded plane is, for a bar that steps pages.

    The run records the acquisition's plane index; a file holding only some of the acquired planes (*numbers*, the acquisition's
    number of each page) numbers its pages differently, so the page is where that plane number sits in *numbers*. ``None``
    (the bar opens on its first page) for no recorded plane, for a plane the file does not hold, and for an index past the
    file, so the bar is never pointed past the last page."""
    if measured_index is None:
        return None
    if numbers is not None:
        return numbers.index(measured_index + 1) if measured_index + 1 in numbers else None
    return measured_index if 0 <= measured_index < depth else None


def plane_options(ctx) -> list[tuple[str, int]]:
    """The planes of the dataset's stacks as ``(label, plane index)``, the label being the plane *number*.

    The depth is the run's recorded ``z.planes_total`` when ``pipeline_info`` has a ``z`` block, else the page
    count of the deepest channel's image in the dataset's first well (:func:`_first_image_depth`; no pixels decoded). ``[]`` for a dataset of 2-D images, which is
    what hides every Z control on one.

    The numbers are the acquisition's own: from 1 for a file holding the whole stack, and the source's numbers
    (``z_plane_indices_kept``) for a cut one, so a file holding source planes 3 to 9 is listed ``3`` to ``9``, never ``1`` to ``7``
    (:func:`source_planes`). A plane the run did not measure carries ``" (not measured)"``: the planes a range or a stride left
    out. A best-focus run measured a different plane in each field, so a plane is marked only when no field could have been measured
    on it: one outside the run's range or stride (``plane_indices``).
    """
    from pipeline.zstack import plane_index, plane_number
    from review.domain.z_view import NOT_MEASURED_SUFFIX, measured_planes

    info = ctx.state.dataset.pipeline_info or {}
    z_block = info.get("z")
    depth = (z_block or {}).get("planes_total")
    if depth is None:
        depth = _first_image_depth(ctx)
    depth = int(depth or 1)
    if depth <= 1:
        return []
    numbers = original_numbers(source_planes(ctx)[0], depth)
    measured = measured_planes(z_block or {"handling": None})
    options = []
    for i in range(depth):
        label = str(numbers[i] if numbers is not None else plane_number(i))
        if measured is not None and (plane_index(numbers[i]) if numbers is not None else i) not in measured:
            label += NOT_MEASURED_SUFFIX
        options.append((label, i))
    return options


def dataset_has_stacks(ctx) -> bool:
    """Whether the dataset's images are stacks, so that a Z control is worth showing."""
    return bool(plane_options(ctx))


def dataset_offers_z_bar(ctx) -> bool:
    """Whether the three single-frame viewers (Segmentation, smFISH, the Playground) offer the Z bar for this dataset: the one
    rule they share (:func:`dataset_has_stacks`, a property of the dataset and not of the field shown), asked once per dataset.

    The answer is kept on ``ctx.state.review_image.has_stacks`` until the dataset is swapped (``ReviewImageState.clear_caches``),
    because answering it for a dataset with no recorded depth opens an image. A viewer never decides the bar's presence from
    the shown field's own depth: the field only chooses the bar's state (``ZBar.sync``: greyed with a reason on a one-plane
    field or a missing member).

    The uncached path (a context with no ``review_image`` slice) is reached only in a build without Image Browser, which no
    shipped profile is, and by bare test contexts; the answer is then asked again on each call."""
    review_image = getattr(ctx.state, "review_image", None)
    if review_image is None:
        return dataset_has_stacks(ctx)
    if review_image.has_stacks is None:
        review_image.has_stacks = bool(dataset_has_stacks(ctx))
    return review_image.has_stacks


def _first_image_depth(ctx) -> int:
    """The page count of the dataset's deepest channel, 1 when the dataset has none to count.

    A dataset with an input archive for its first well is answered as the run answers it
    (:func:`pipeline.zstack_record.first_member_depth`: the deepest of one image per channel of that archive), so Review and
    the run's ``planes_total`` cannot name two different members of one archive. A dataset with no input archive (an output-only or
    loose-file layout) has no run to agree with, and the first image the repository offers for its first well is counted.
    """
    from pathlib import Path

    from pipeline.zstack_record import first_member_depth
    from review.data.data_loading import extract_well_token
    from review.data.image_discovery import find_plain_well_zips_in_dir
    from review.data.image_repository import ImageRepository

    in_dir = ctx.state.dataset.in_dir
    wells = well_options(ctx)
    if in_dir and Path(in_dir).is_dir() and wells:
        archives = find_plain_well_zips_in_dir(Path(in_dir), extract_well_token(wells[0]) or wells[0])
        if archives:
            return first_member_depth(archives[0])
    repo = ImageRepository(ctx)
    for well in wells:
        for chan in channel_options(ctx):
            if chan == NUC_SEG_TOKEN or base_channel(chan) != chan or is_nanowell_frame(chan):
                continue
            fluor = repo.images_for_well(well, chan.lower())[0]
            for ref in fluor.values():
                return ImageRepository.page_count(ref)
    return 1
