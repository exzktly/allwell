"""Resolving a frame address to pixels: the layer under every image grid.

An *address* here is ``(well, channel-token, timepoint, fov)`` — what a user
picked in a dropdown or dropped on an axis — and the job of this module is to
turn one into the float32 array it names, or into the int32 segmentation mask
beside it. That is a data-layer question: it is about what the dataset holds
and how its filename tokens line up, not about how anything is drawn.

It lives here because three separate tabs ask it. The Image Table composes a
grid of these, the Cell Browser crops per-cell thumbnails out of them, and the
Playground corrects a single one. Each of those is a removable feature, and for
a long time the answer lived in one of them (``image_table/image_compose.py``)
with the other two importing it sideways — so deleting the Image Table broke
the Cell Browser, and the profile manifest's claim that each could be removed
independently was not true. Nothing here imports a feature.

**Channel tokens carry a render variant, and resolving one is addressing, not
rendering.** ``"GFP (binary)"``, ``"GFP (mask)"`` and ``"GFP (raw)"`` all load
the *same* pixels as ``"GFP"``; what differs is what the caller then draws with
them. So the suffix vocabulary and :func:`base_channel` are here, while the
rendering those suffixes select stays with the renderer.

**Two kinds of shortfall are reported rather than absorbed**, both through sets
the caller owns and passes in:

* ``scan_misses`` — a ``(well, channel, variant)`` scan that came up empty, so
  a caller rendering many cells can say it once instead of once per cell.
* ``raw_fallbacks`` — a cell that asked for the corrected (top-hat) image and
  was served the raw one. A pipeline commonly corrects a subset of a well's
  frames, and a grid that quietly mixes corrected and raw frames would look
  like a uniformly corrected one.
* ``partial_scans`` — a ``(well, channel, variant)`` whose image inventory was
  truncated: the walk over the archive or folder raised part way and returned
  what it had. The inventory that comes back is a short dict of real images,
  which is the same shape as a well that genuinely holds that few frames, so
  the grid drawn from it is short with nothing to say why.

They are parameters rather than something read off ``ctx`` because they belong
to the *caller's* pass. A caller that passes neither still gets its pixels; it
simply has no pass to report against.

Passing no ``scan_misses`` is not free, though, and the throwaway set below is
not merely inert: suppression is what stops one absent well/channel being
re-scanned per cell. Measured over ten cells against one absent channel, a
caller sharing a set scans once and a caller passing none scans ten times, each
walk emitting its own log line. The answers are identical either way — this is
wall-clock and log noise, not correctness — but a caller rendering many cells
should thread a set through rather than accept the default.
"""

from __future__ import annotations

# Names used only in annotations. Under ``from __future__ import
# annotations`` these are never evaluated, so importing them for real would
# add startup cost and, for several of these, an import cycle.
from typing import TYPE_CHECKING

if TYPE_CHECKING:

    from review.data.image_discovery import ImgRef

import logging
from dataclasses import dataclass
from pathlib import Path
import re as _re

import numpy as np

from review.data import nanowell_images as _nanowell_images
from review.data.image_resolver import normalize_numeric_token
from review.domain.channel_roles import phase_channel as _phase_channel
from review.domain.z_view import (  # noqa: F401  (measured_read is re-exported: viewers mark their reads here)
    NO_FOCUS_RECORD,
    ZRead,
    ZView,
    measured_read,
    needs_field_record,
    reference_read,
    resolve,
)
from domain.tp_match import tp_close
from review.data.zip_members import ZReadError
from util.well_token import canonical_well_label
from review.data import field_quality_cache
from review.data.image_repository import ImageRepository
from pipeline.zstack import best_focus_index, held_planes, ZSpec
from review.domain.z_view import chip_text, label_token, volume_default_plane

logger = logging.getLogger(__name__)


# ── Channel-token vocabulary ─────────────────────────────────────────────────

NUC_SEG_TOKEN = "NUC+SEG"
#: A nanowell run's stitched phase montage (``review/data/nanowell_images``), offered as a channel: one picture per
#: well and timepoint, so the cell's FOV does not apply. Its siblings ``MONTAGE <CH>`` and ``NW: <metric>`` are
#: nanowell frames too (``nanowell_images.is_nanowell_frame``) and load the same way.
MONTAGE_TOKEN = _nanowell_images.PHASE_MONTAGE

# A "binary" channel variant — e.g. ``"GFP (binary)"`` — is a virtual channel that
# renders its base channel as the ThreshFracOn threshold-binary (positive cells
# white). It flows through the axis picker / product / per-cell combo like any
# channel token; the two leaf helpers that turn a token into pixels
# (``load_frame_array`` for the image, ``cell_display_rgb`` for the render) decode it:
# load the *base* channel, force ``binary_mode="threshold"``.
BINARY_SUFFIX = " (binary)"
# The same idea for the other two non-default renders. A channel's render mode is
# part of its axis token (``state.ChannelSpec.axis_token``) because the token is
# the grid's identity for that channel: one token, one row. Without these, a
# channel dropped twice — once as its image, once as its cell mask — produced one
# token, one ``channel_opts`` key, and one row, and the second chip disappeared.
# ``corrected`` keeps the bare token so previously saved views still resolve.
MASK_SUFFIX = " (mask)"
RAW_SUFFIX = " (raw)"
VARIANT_SUFFIXES = (BINARY_SUFFIX, MASK_SUFFIX, RAW_SUFFIX)


def binary_variant(chan: str) -> str:
    """The binary-variant token for a base channel (``"GFP"`` → ``"GFP (binary)"``)."""
    return f"{chan}{BINARY_SUFFIX}"


def has_suffix(chan: str, suffix: str) -> bool:
    s = str(chan or "").strip().lower()
    return s.endswith(suffix.lower()) and len(s) > len(suffix)


def base_channel(chan: str) -> str:
    """Strip a trailing render suffix (case-insensitive) → the base channel token."""
    s = str(chan or "").strip()
    for sfx in VARIANT_SUFFIXES:
        if has_suffix(s, sfx):
            return s[: len(s) - len(sfx)].strip()
    return s


def is_nuc_seg(chan: str) -> bool:
    return str(chan or "").strip().upper() == NUC_SEG_TOKEN


def is_variant_token(chan: str) -> bool:
    """Whether *chan* is any render variant rather than a plain channel token."""
    return any(has_suffix(chan, sfx) for sfx in VARIANT_SUFFIXES)


def phase_channel(pipeline_info: dict | None) -> str:
    """The dataset's phase / brightfield channel, lower-cased, or ``""``.

    The pipeline never corrects this channel (``_correct_image_group`` passes
    its raw frame through), so its raw frame and its "corrected" frame are the
    same pixels — which is what lets a missing ``_tophat`` for it be served the
    raw frame without that being a fallback.

    Every reader that completes a phase channel from its input frames keys on
    this, never on the sidecar's ``phase_output``. That value records what the
    *last* run asked for, and a run that found its wells up to date, a run over
    ``--only_wells``, or a merged dataset all leave archives that do not match
    it — so a reader trusting it would drop the phase frames of exactly those
    wells. Since the raw frame is the corrected frame for every dataset, reading
    it wherever no ``_tophat`` was archived is right whatever any run asked for.
    """
    return _phase_channel(pipeline_info)


def missing_frame_note(ctx, chan: str) -> str:
    """The placeholder for a cell of *chan* that resolved to no image.

    ``"(no image)"``, except for the phase channel (:func:`phase_channel`): a
    run under ``--phase_output reference`` (the default) archives no phase
    frame, so a phase cell with none is almost always a dataset whose ``in/``
    folder did not come with it — and "(no image)" would send the user looking
    in ``out/`` for a frame that was never meant to be there.
    """
    # getattr: written for a caller that passes no context, or a partial one.
    info = getattr(getattr(getattr(ctx, "state", None), "dataset", None),
                   "pipeline_info", None)
    phase = phase_channel(info)
    if phase and base_channel(chan).strip().lower() == phase:
        return "(phase input not found — needs in/)"
    return "(no image)"


# Normalize a numeric-or-string FOV/timepoint to a stable form: ``"1"`` and
# ``"1.0"`` collapse to ``"1"``, non-numeric strings pass through. This matches
# the form emitted by the filename extractors that key the image dicts in
# ``find_well_images_and_masks``.
norm_token = normalize_numeric_token


def numeric_token(value: object) -> float | None:
    """Reduce a timepoint/FOV string to a numeric key for cache-key matching.

    Tries (in order):
      1. ``parse_timepoint_hours`` — handles ``"01d02h30m"``, ``"48h"``,
         ``"2d"``, ``"30m"``, ``"T01"``, plain numbers, etc.
      2. First contiguous digit run as int (legacy fallback for ``"T01"`` →
         ``1`` when ``parse_timepoint_hours`` returns None).

    Returns ``None`` when nothing parsable is found.
    """
    # heavy: would load pandas
    from review.data.data_loading import parse_timepoint_hours
    s = str(value or "").strip()
    if not s:
        return None
    parsed = parse_timepoint_hours(s)
    if parsed is not None:
        return float(parsed)
    m = _re.search(r"\d+", s)
    if not m:
        return None
    try:
        return float(int(m.group(0)))
    except ValueError:
        return None


# ── Address → pixels ─────────────────────────────────────────────────────────

def _record_partial_scan(partials: set, key: tuple, result) -> None:
    """Note a truncated inventory in the caller's *partials* set, once per key.

    *result* is whatever ``find_well_images_and_masks`` handed back. A
    :class:`~review.data.zip_members.ScanResult` that stopped short carries
    ``partial``/``reason``; a plain dict (a stub, or the empty fallback after a
    discovery exception) carries neither and is left alone. The set doubles as
    the dedupe for the log line — a grid of ninety cells over one truncated
    well/channel should say so once, not ninety times.
    """
    if not getattr(result, "partial", False):
        return
    reason = str(getattr(result, "reason", "") or "a scan stopped short")
    if any(k == key for k, _r in partials):
        return
    partials.add((key, reason))
    well, chan_lower, variant = key
    logger.warning(
        "frame_load: the %s image inventory for well=%r channel=%r is "
        "INCOMPLETE — %s. Cells drawn from it are real, but frames the dataset "
        "holds are missing from the grid.",
        variant, well, chan_lower, reason,
    )


def load_well_channel(
    ctx,
    cache: dict[tuple[str, str, str], dict],
    well: str,
    chan_lower: str,
    *,
    use_tophat: bool = False,
    scan_misses: set | None = None,
    partial_scans: set | None = None,
) -> dict:
    """Return the (fov, tp) → ImgRef dict for (well, channel), with caching.

    For the special ``"nuc+seg"`` virtual channel the returned dict is the
    pre-rendered segmentation overlay refs keyed the same way; everything
    else returns the fluorescence dict for the requested channel token.

    When ``use_tophat`` is True, the pre-filtered tophat dict is returned
    instead. Tophat is unavailable for the overlay channel — it falls back
    to the raw fluor lookup. Cells whose (fov, tp) are missing from the
    tophat dict also fall back to raw at lookup time (handled in
    ``load_frame_array``).

    **An empty result is cached only when it is definitive.** ``cache``
    outlives every Generate (it is dropped on dataset load, not per render),
    so storing an empty scan in it pins "this well/channel has no images" for
    the rest of the session — and a scan can come up empty for reasons that
    are not permanent: a drive that stalled or briefly unmounted, a transient
    OSError inside the walk. Pinned, those cells read "(no image)" forever
    while their neighbours render. So an empty scan that raised, was cut short
    (``partial``), or searched a dataset folder that is not there is recorded
    only in the caller's *scan_misses* set — one pass scans it once, the next
    Generate retries it. A caller that passes no set gets a throwaway one.

    But an empty scan of folders that exist, walked to the end, is an answer
    about the dataset (:func:`_scan_is_definitive`) and is cached like a hit.
    Re-asking it every pass re-walked every well's archives on every zoom, LUT
    or crop change — for a plate brought back from a remote run, whose raw
    inputs are not local, that was every Raw cell's well rescanned per change.

    **A truncated scan is reported, not absorbed.** ``find_well_images_and_masks``
    returns :class:`~review.data.zip_members.ScanResult` inventories that
    know whether their walk reached the end of the archive or folder. A
    truncated one holds real images and is a perfectly ordinary dict, so a grid
    built from it is simply short — indistinguishable from a well that holds
    that few frames. Each such ``(well, channel, variant)`` is added to the
    caller's *partial_scans* set (which also dedupes the warning), so a pass
    rendering many cells can say once that its grid is missing frames the
    dataset holds. It is recorded on cache hits as well as misses, because the
    flag rides on the cached inventory and every cell drawn from it is equally
    affected.
    """
    # heavy: would load pandas
    from review.data.image_discovery import find_well_images_and_masks

    is_overlay = chan_lower == NUC_SEG_TOKEN.lower()
    variant = "tophat" if (use_tophat and not is_overlay) else "raw"
    key = (well, chan_lower, variant)
    partials = partial_scans if partial_scans is not None else set()
    if key in cache:
        _record_partial_scan(partials, key, cache[key])
        return cache[key]
    misses = scan_misses if scan_misses is not None else set()
    if key in misses:
        return {}
    info = ctx.state.dataset.pipeline_info or {}
    # Overlay images aren't keyed by a fluor channel; pass the nuclear token
    # as a sensible default so any token-based filtering inside the loader
    # has a real channel to match. The returned ``overlay`` dict comes from
    # the pipeline's pre-rendered segmentation PNGs.
    fluor_token = chan_lower
    if is_overlay:
        fluor_token = (info.get("nuclear_token") or chan_lower).strip().lower()
    scanned_cleanly = True
    try:
        fluor, overlay, mask, tophat = find_well_images_and_masks(
            ctx.state.dataset.data_dir,
            well,
            fluor_token=fluor_token,
            in_dir=ctx.state.dataset.in_dir,
            _fov_tp_extractor=ctx.state.dataset.fov_tp_extractor,
            _pipeline_info=ctx.state.dataset.pipeline_info,
        )
    except Exception:
        # Not fatal — the caller renders "(no image)" for this cell — but never
        # silent, and never cached: the retry below is what lets a stalled drive
        # recover on the next Generate instead of leaving a permanent hole.
        logger.warning(
            "frame_load: image discovery failed for well=%r channel=%r; "
            "will retry on the next Generate", well, chan_lower, exc_info=True,
        )
        fluor, overlay, mask, tophat = {}, {}, {}, {}
        scanned_cleanly = False
    # Cache the mask dict (keyed by a sentinel channel token) so
    # boundary/binary overlays can access it without a second IO round-trip.
    # An empty scan is not cached — the first channel to be scanned would
    # otherwise pin "this well has no masks" for the session, and every binary /
    # boundary cell in the well would silently lose its overlay.
    if mask:
        cache.setdefault((well, "__mask__", "raw"), mask)
    if is_overlay:
        result = overlay
    elif use_tophat:
        result = tophat
    else:
        result = fluor
    _record_partial_scan(partials, key, result)
    if result:
        cache[key] = result
    elif scanned_cleanly and _scan_is_definitive(ctx, result):
        # The folders are there, the walk finished, and they hold none of
        # these. That is an answer about this dataset, not about this moment,
        # so it is kept like a hit: re-asking it on every Generate re-walked
        # every well's archives on every zoom, LUT or crop change — on a
        # dataset whose raw inputs were never brought back from a remote run,
        # that was the whole grid's worth of scans per change, for nothing.
        cache[key] = result
        logger.info(
            "frame_load: no %s images found for well=%r channel=%r — not "
            "searched again until the dataset is reloaded", variant, well,
            chan_lower,
        )
    else:
        misses.add(key)
        logger.info(
            "frame_load: no %s images found for well=%r channel=%r "
            "(retried on the next Generate)", variant, well, chan_lower,
        )
    # Stash the raw fluor dict alongside the tophat dict so load_frame_array can
    # fall back to raw for any (fov, tp) the tophat scan missed.
    if use_tophat and not is_overlay and fluor:
        cache.setdefault((well, chan_lower, "raw"), fluor)
    return result


def _scan_is_definitive(ctx, result) -> bool:
    """Whether an empty scan is an answer about the dataset or about the moment.

    Definitive when the walk was not cut short (a read that failed part-way
    marks the inventory ``partial``) and every folder it searched exists. A
    folder that is not there — a drive that unmounted, a share that dropped —
    may be back by the next Generate, so that miss is retried; a folder that is
    there and holds no such images will say the same thing next time.
    """
    if getattr(result, "partial", False):
        return False
    ds = ctx.state.dataset
    dirs = [d for d in (ds.data_dir, ds.in_dir)
            if d is not None]
    if not dirs:
        return False
    try:
        return all(Path(d).is_dir() for d in dirs)
    except OSError:
        return False


def match_image_ref(images: dict, fov: str, tp: str):
    """Resolve an image ref for ``(fov, tp)``; return ``(ref, kind)``.

    ``kind`` ∈ ``{"exact", "normalized", "numeric", ""}`` (``""`` = no match),
    letting the caller annotate non-exact resolutions (audit S5).

    Tiers, in order: exact tuple key → normalized-token (``"1.0"`` ↔ ``"1"``)
    → numeric-close (``"T01"`` ↔ ``"1"``, timepoints matched with the S2
    relative tolerance).

    An empty axis matches everything, so when one is empty (an empty dropdown)
    and MORE THAN ONE distinct value on that axis would satisfy the request,
    this prefers "no image" — ``(None, "ambiguous_fov")`` /
    ``(None, "ambiguous_tp")`` — over silently surfacing whichever entry the
    dict happened to yield first. The rule applies to both axes: it was written
    for FOV, and an empty *timepoint* had the same free-for-all match with no
    refusal behind it, so an arbitrary timepoint's frame came back reported as a
    successful ``"normalized"`` resolution. A genuinely single-FOV or
    single-timepoint dataset still resolves unambiguously.
    """
    exact = images.get((str(fov), str(tp)))
    if exact is not None:
        return exact, "exact"

    def _pick(pred):
        # Returns (val, "ok") for a unique resolution, (None, "ambiguous_fov") /
        # (None, "ambiguous_tp") when an unspecified axis spans more than one
        # value, or (None, "") for no match.
        hits = [(cf, ct, val) for (cf, ct), val in images.items() if pred(cf, ct)]
        if not hits:
            return None, ""
        if not str(fov or "").strip() and len({cf for cf, _, _ in hits}) > 1:
            return None, "ambiguous_fov"
        if not str(tp or "").strip() and len({ct for _, ct, _ in hits}) > 1:
            return None, "ambiguous_tp"
        return hits[0][2], "ok"

    target_fov = norm_token(fov)
    target_tp = norm_token(tp)
    val, status = _pick(lambda cf, ct:
        ((not target_tp) or norm_token(ct) == target_tp)
        and ((not target_fov) or norm_token(cf) == target_fov))
    if status.startswith("ambiguous"):
        return None, status
    if val is not None:
        return val, "normalized"

    # Numeric-close: cache keys like ``"T01"`` and dropdown values like ``"1"``
    # both reduce to the same number, rescuing runs where pipeline_info.json's
    # timepoints were stored numerically but the filenames carry a ``T`` prefix
    # (or vice versa). Timepoints use the S2 relative tolerance, so distinct
    # timepoints never merge.
    target_fov_n = numeric_token(fov)
    target_tp_n = numeric_token(tp)

    def _close(a, b) -> bool:
        return a is not None and b is not None and tp_close(a, b)

    val, status = _pick(lambda cf, ct:
        (target_tp_n is None or _close(numeric_token(ct), target_tp_n))
        and (target_fov_n is None or _close(numeric_token(cf), target_fov_n)))
    if status.startswith("ambiguous"):
        return None, status
    if val is not None:
        return val, "numeric"
    return None, ""


def resolve_member_ref(ctx, cache: dict, well: str, chan_lower: str, fov: str, tp: str, *, use_tophat: bool = False,
                       raw_fallbacks: set | None = None, scan_misses: set | None = None,
                       partial_scans: set | None = None) -> tuple:
    """``(ref, kind)``: the image member of one (well, channel, timepoint, fov), or ``(None, kind)``; the one lookup
    :func:`load_frame_array` and the Cell Browser's whole-stack reads share.

    *chan_lower* is the base channel, lower-cased. With *use_tophat* the corrected member is tried first and a field that has none
    drops back to the raw member (recorded in *raw_fallbacks*, except for the phase channel, which is never corrected); a refusal to
    pick among several matching frames (``kind`` starting ``ambiguous``) is logged and stands. ``kind`` is how the match was made
    (``"exact"`` or a fallback), as :func:`match_image_ref` says."""
    is_overlay = chan_lower == NUC_SEG_TOKEN.lower()
    fluor = load_well_channel(ctx, cache, well, chan_lower,
                              use_tophat=use_tophat, scan_misses=scan_misses,
                              partial_scans=partial_scans)
    ref, kind = match_image_ref(fluor, fov, tp) if fluor else (None, "")
    # An unresolved top-hat cell drops back to raw rather than rendering
    # "(no image)". ``kind == "ambiguous_fov"`` is a deliberate refusal (an empty
    # FOV spanning several fields), not a gap in the corrected set, so it is left
    # to stand instead of being retried against a dict with the same ambiguity.
    if ref is None and not kind.startswith("ambiguous") and use_tophat and not is_overlay:
        raw = load_well_channel(ctx, cache, well, chan_lower,
                                use_tophat=False, scan_misses=scan_misses,
                                partial_scans=partial_scans)
        if raw:
            ref, kind = match_image_ref(raw, fov, tp)
            if ref is not None and chan_lower == phase_channel(
                    ctx.state.dataset.pipeline_info):
                # The phase channel is never corrected, so its raw frame IS the
                # corrected one: under --phase_output reference no _tophat is
                # archived for it at all. Not a fallback, and not badged as one.
                logger.debug("frame_load: phase channel %r served from its input "
                             "frame (well=%r tp=%r fov=%r)", chan_lower, well, tp, fov)
            elif ref is not None:
                if raw_fallbacks is not None:
                    raw_fallbacks.add((well, chan_lower, str(tp), str(fov)))
                logger.info(
                    "frame_load: no corrected image for well=%r channel=%r "
                    "tp=%r fov=%r — showing the raw frame",
                    well, chan_lower, tp, fov,
                )
    if ref is None:
        if kind.startswith("ambiguous"):
            # A refusal is a decision, and the cell it produces looks exactly
            # like a frame that was never captured. Say which axis was left
            # open and how many values it spanned, at a level the log drawer
            # shows, so "(no image)" is diagnosable rather than mysterious.
            logger.warning(
                "frame_load: well=%r channel=%r has several frames matching "
                "tp=%r fov=%r — refusing to pick one arbitrarily (%s). Choose "
                "a %s to see it.",
                well, chan_lower, tp, fov, kind,
                "field" if kind.endswith("fov") else "timepoint",
            )
        return None, kind
    if kind != "exact":
        # Annotate any non-exact resolution so a surfaced neighbouring
        # frame is diagnosable rather than silently misread as QC truth
        # (audit S5).
        logger.debug(
            "frame_load: (%s, tp=%r, fov=%r) resolved via %s fallback",
            well, tp, fov, kind,
        )
    return ref, kind


def load_frame_array(ctx, cache: dict, well: str, chan_upper: str, tp: str,
                     fov: str, *, use_tophat: bool = False,
                     raw_fallbacks: set | None = None,
                     scan_misses: set | None = None,
                     partial_scans: set | None = None,
                     decode_errors: set | None = None,
                     z_view: ZView = ZView.MEASURED,
                     frame_notes: dict | None = None,
                     plane: int | None = None) -> np.ndarray | None:
    """Load the float32 array for one (well, channel, timepoint, fov).

    *plane* is for a whole-volume dataset, which has no single measured image: the **acquisition plane index** to read, found
    through each member's own plane list (:func:`measured_read`), so the raw member and the corrected stack (which holds the
    measured planes only) answer for the same plane. It replaces what *z_view* would resolve to, and the corrected image is kept
    (a volume run writes one per measured plane). A plane the member does not hold returns ``None`` and says so in *frame_notes*.

    *z_view* is which plane of a stack to show. ``ZView.MEASURED`` (the default) is the frame the run measured,
    resolved per field by :func:`review.domain.z_view.resolve` from the dataset's ``z`` block and the field's
    quality record; any other view reads the **raw input member** at that plane (the corrected image exists only
    as measured), so ``use_tophat`` is ignored under it. A best-focus field with no recorded plane returns
    ``None`` and says so in *frame_notes* (``(well, tp, fov) -> sentence``) rather than showing page 0.

    A ``None`` return does not say why. A caller that must tell "the dataset holds no such frame" from "it could not be
    read just now" passes *scan_misses* and *partial_scans* (a scan that raised, was cut short, or searched a folder that
    is not there lands in them) and *decode_errors* (a frame that was found and failed to decode adds
    ``(well, tp, fov)`` to it); a ``None`` with all three still empty is a definitive absence.

    The dropdown emits tokens normalized via ``norm_token`` (``"1.0"`` →
    ``"1"``) but the cache built by ``find_well_images_and_masks`` is keyed
    on RAW filename tokens via ``make_schema_extractor``. Try the direct
    tuple first, then fall back to a normalized comparison against every
    cache key so the lookup succeeds whichever side ends up holding the
    integer-as-float form.

    When ``fov`` is empty (e.g. pipeline_info has no available_fovs and the
    dropdown is empty), match the first available FOV for the requested
    timepoint so single-FOV datasets still render.

    The corrected (top-hat) variant falls back to raw **per cell**, not only
    when the whole well/channel has no top-hat set. A pipeline commonly corrects
    a subset of a well's frames — it was interrupted, it was re-run over fewer
    timepoints, or the correction was only ever asked for on some fields — and
    the resulting dict is non-empty but does not cover every ``(fov, tp)`` the
    grid asks for. Resolving only against it left exactly those cells with no
    image at all while their neighbours drew, even though the raw frame for the
    same cell was already sitting in ``cache[(well, channel, "raw")]``. Each
    fallback is recorded in the caller's *raw_fallbacks* set so the pass can
    say how many cells it served uncorrected; a caller that passes none simply
    has no pass to report against.

    *partial_scans* is threaded through to :func:`load_well_channel` unchanged —
    see its docstring; a truncated inventory belongs to the whole
    ``(well, channel, variant)``, not to the one cell that happened to ask first.
    """
    # A "GFP (binary)" / "GFP (mask)" / "GFP (raw)" token loads the same pixels as
    # "GFP" — the render is applied downstream (cell_display_rgb); here we just
    # resolve the base channel.
    if _nanowell_images.is_nanowell_frame(chan_upper):
        return _load_nanowell_frame(ctx, cache, well, chan_upper, tp, scan_misses, z_view)
    chan_lower = base_channel(chan_upper).strip().lower()
    if z_view.kind != "measured":
        use_tophat = False
    ref, _kind = resolve_member_ref(ctx, cache, well, chan_lower, fov, tp, use_tophat=use_tophat,
                                    raw_fallbacks=raw_fallbacks, scan_misses=scan_misses, partial_scans=partial_scans)
    if ref is None:
        return None
    # Resolved outside the try below: a whole-volume run, a malformed ``z`` block or an unmeetable read must
    # raise, not read as a frame that failed to decode.
    z = None
    if not is_nuc_seg(chan_upper) and plane is not None:
        # cycle: frame_load -> dataset_dims -> frame_load
        from review.data.dataset_dims import source_planes

        z = measured_read(ZRead("plane", int(plane)), source_planes(ctx)[0])
    elif not is_nuc_seg(chan_upper):
        z = read_for_field(ctx, z_view, well, chan_lower, tp, fov)
        if z is False:
            if frame_notes is not None:
                frame_notes[(well, str(tp), str(fov))] = NO_FOCUS_RECORD
            logger.info("frame_load: %s (well=%r tp=%r fov=%r)", NO_FOCUS_RECORD, well, tp, fov)
            return None
    try:
        # heavy: would load pandas
        from review.data.image_discovery import open_imgref_as_array
        # Overlay PNGs are RGB — load them in colour so the segmentation
        # outline survives. Fluor channels load greyscale as before.
        greyscale = not is_nuc_seg(chan_upper)
        arr = open_imgref_as_array(ref, greyscale=greyscale, z=z)
        if arr is None:
            # The door answers a member it cannot decode (a corrupt TIFF) with ``None`` for a page-0 read, so the frame
            # is a failure and not an absence: say so, as for one that raises.
            logger.debug("frame_load: %r did not decode: skipping tile", ref)
            if decode_errors is not None:
                decode_errors.add((well, str(tp), str(fov)))
        return arr
    except Exception as exc:
        if plane is not None and isinstance(exc, ZReadError):
            # A plane the member does not hold (a stride or a cut left it out) is not a decode failure: say which.
            if frame_notes is not None:
                frame_notes[(well, str(tp), str(fov))] = exc.sentence
            logger.debug("frame_load: %r has no plane %s: %s", ref, plane, exc)
            return None
        # A corrupt/undecodable image renders as "no tile". Leave a breadcrumb
        # so it's diagnosable rather than silently blank (audit E15).
        logger.debug("frame_load: failed to load %r: skipping tile", ref, exc_info=True)
        if decode_errors is not None:
            decode_errors.add((well, str(tp), str(fov)))
        return None


def find_field_record(block: dict | None, well: str, fov, tp) -> dict | None:
    """The field-quality record of one ``(well, fov, timepoint)`` in a collected ``field_quality`` *block*, or ``None``.

    The one lookup of a field's record: the well is matched exactly, then by its canonical label (a run that
    keyed ``A01`` is found by ``A1``), and the field and timepoint tokens as the rest of Review matches them (``1`` /
    ``001``)."""
    wells = (block or {}).get("wells") or {}
    record = wells.get(well)
    if record is None:
        want = canonical_well_label(well)
        record = next((r for w, r in wells.items() if want is not None and canonical_well_label(w) == want), None)
    target = (norm_token(fov), norm_token(tp))
    for field in (record or {}).get("fields") or ():
        if isinstance(field, dict) and (norm_token(field.get("fov", "")), norm_token(field.get("timepoint", ""))) == target:
            return field
    return None


def field_record(ctx, well: str, fov, tp) -> dict | None:
    """The field-quality record of one ``(well, fov, timepoint)`` of the loaded dataset, or ``None`` when the run recorded none."""
    return find_field_record(field_quality_cache.field_quality_block(ctx), well, fov, tp)


def read_for_field(ctx, z_view: ZView, well: str, chan_lower: str, tp, fov) -> ZRead | None | bool:
    """The :class:`ZRead` to decode this field with: ``None`` for page 0 (so a 2-D dataset's cache keys are
    unchanged), a read, or ``False`` when a best-focus field has no recorded plane. A whole-volume run or a
    malformed ``z`` block raises (``NotImplementedError`` / ``ValueError``) from :func:`resolve`."""
    # getattr: written for a caller that passes no context, or a partial one.
    info = getattr(getattr(getattr(ctx, "state", None), "dataset", None), "pipeline_info", None) or {}
    z_block = info.get("z") or {"handling": None}
    phase = chan_lower == phase_channel(info)
    record = (field_record(ctx, well, fov, tp)
              if needs_field_record(z_view, z_block=z_block, phase=phase) else None)
    read = resolve(z_view, z_block=z_block, field_record=record, phase=phase, well=well)
    if read is None:
        return False
    if read == ZRead("plane", 0):
        return None
    if z_view.kind == "measured" and z_block.get("handling") is not None and well not in (z_block.get("page0_wells") or []):
        # cycle: frame_load -> dataset_dims -> frame_load
        from review.data.dataset_dims import source_planes

        read = measured_read(read, source_planes(ctx)[0])
    return read


def field_stack(ref, *, convert=None) -> np.ndarray | None:
    """*ref*'s whole stack as ``ZYX``, each page decoded through the decode door (one page at a time, so the decode cache holds
    the planes the Z bar steps through), each passed through *convert* when given; ``None`` when a page does not decode or the
    member holds none. The one reader of a member's every plane: the label stack and the side views' intensity stack."""
    pages = []
    for page in range(ImageRepository.page_count(ref)):
        arr = ImageRepository.array(ref, greyscale=True, z=ZRead("plane", page))
        if arr is None:
            return None
        pages.append(convert(arr) if convert is not None else np.asarray(arr))
    return np.stack(pages) if pages else None


def reference_array(ctx, ref, *, chan_lower: str, blank: bool) -> np.ndarray | None:
    """One reference frame as the run reduces it, greyscale at native depth.

    The frames a flat-field or a background is estimated from, which Segmentation's flat-field view and the Playground's
    reference fields rebuild: *blank* frames are an empty well's (``pipeline.io.load_2d_reduced(..., blank=True)``), the
    others are the plate's own, which the ``basic`` flat-field samples. The plane is :func:`reference_read`'s. Where that
    names none, the run took the member's **own sharpest plane** (``load_2d_reduced`` is given no ``focus_index`` for these
    frames), so this chooses it the same way on the channel's own stack, with the run's own score
    (``pipeline.zstack.best_focus_index``) over the considered planes: a phase channel under a projection, a plate frame under
    best focus. It is never the plane the run recorded for the field, which was chosen on the segmentation channel. The
    planes a cut member holds are ``pipeline.zstack.held_planes``: the member's own record, else the dataset's kept planes when their
    number is the member's depth (the rule the decode door finds its pages by).

    Raises what :func:`reference_read` raises. A dataset with no Z handling, and a member of one page, are decoded as they
    always were.
    """
    # cycle: frame_load -> dataset_dims -> frame_load
    from review.data.dataset_dims import source_planes

    # getattr: written for a caller that passes no context, or a partial one.
    info = getattr(getattr(getattr(ctx, "state", None), "dataset", None), "pipeline_info", None) or {}
    z_block = info.get("z") or {"handling": None}
    if z_block.get("handling") is None:
        return ImageRepository.array(ref, greyscale=True)
    depth = ImageRepository.page_count(ref)
    phase = chan_lower == phase_channel(info)
    kept = None
    if depth > 1:
        kept = held_planes(ImageRepository.plane_indices(ref), source_planes(ctx)[0], depth)
    read = reference_read(z_block, depth, blank=blank, phase=phase, kept=kept)
    if read is None:
        read = _sharpest_read(ref, z_block, depth, kept)
    if read == ZRead("plane", 0):
        read = None
    return ImageRepository.array(ref, greyscale=True, z=read)


def _sharpest_read(ref, z_block: dict, depth: int, kept) -> ZRead:
    """The plane of *ref*'s member that is sharpest among the planes the run considered: the member's own, which the
    run chose as ``load_2d_reduced`` does, by ``best_focus_index`` over the considered planes (ties to the lowest)."""
    planes = ZSpec.from_block(z_block).with_kept(kept).planes(depth)
    reads = [measured_read(ZRead("plane", i), kept) for i in planes]
    stack = np.stack([np.asarray(ImageRepository.array(ref, greyscale=True, z=r)) for r in reads])
    return reads[best_focus_index(stack, range(len(reads)))]


@dataclass(frozen=True)
class FrameZ:
    """What one field's frame rests on along Z, resolved once for a viewer."""

    #: The planes of the field's raw member (``0``: the dataset's ``in/`` holds none).
    depth: int
    #: The *page* of the member the run measured the field on (what the bar opens at), ``None`` for a projection run, a
    #: dataset from before the work, and a plane the member does not hold (``dataset_dims.measured_page``).
    measured_index: int | None
    #: The field's quality record (``None`` when the run recorded none or no handling), for the chip.
    record: dict | None
    phase: bool
    #: The acquisition's number of each of the *depth* pages and the acquired stack's plane count, for a member a converter
    #: cut (``dataset_dims.source_numbering``); ``None`` when the member's own numbering is the acquisition's.
    numbers: tuple[int, ...] | None
    total: int | None


def resolve_frame(ctx, *, well: str, fov, tp, chan_lower: str, depth: int, phase: bool | None = None) -> FrameZ:
    """Resolve what the field's Z handling comes to for a viewer whose member holds *depth* pages: the field's record, the
    page the run measured, and the numbering of a cut member. Every viewer that steps a bar through a field's planes
    (Segmentation, smFISH, the Playground) asks this and nothing else, so a plane the member does not hold is a ``None``
    page in all of them. *phase* is whether the shown channel is the phase channel (``None``: asked of *chan_lower*).

    Raises ``ValueError`` / ``NotImplementedError`` for a ``z`` block the decode door refuses
    (``review.domain.z_view.resolve``)."""
    # getattr: written for a caller that passes no context, or a partial one.
    info = getattr(getattr(getattr(ctx, "state", None), "dataset", None), "pipeline_info", None) or {}
    z_block = info.get("z") or {"handling": None}
    handling = z_block.get("handling")
    if phase is None:
        phase = chan_lower == phase_channel(info)
    record = field_record(ctx, well, fov, tp) if handling else None
    if handling == "volume":
        # No single measured image, so no plane the run measured the field on: the bar opens on the plane a volume opens on
        # (``z_view.volume_default_plane``), which the Segmentation page makes the shown view.

        page, numbers, total = numbered_page(ctx, depth, volume_default_plane(z_block))
        return FrameZ(depth, page, record, phase, numbers, total)
    measured = resolve(ZView.MEASURED, z_block=z_block, field_record=record, phase=phase, well=well)
    index = measured.plane_index if handling and measured is not None and measured.kind == "plane" else None
    page, numbers, total = numbered_page(ctx, depth, index)
    return FrameZ(depth, page, record, phase, numbers, total)


def numbered_page(ctx, depth: int, index: int | None) -> tuple[int | None, tuple[int, ...] | None, int | None]:
    """``(page, numbers, total)`` for acquisition plane *index* of a member holding *depth* pages: the numbering of a member a
    converter cut (``dataset_dims.source_numbering``, asked only of a stack) and the page that plane is in it
    (``dataset_dims.measured_page``), ``None`` for no plane or a plane the member does not hold. The one numbering step every
    reader of a field's planes takes (:func:`resolve_frame`, :func:`plane_view`)."""
    # cycle: frame_load -> dataset_dims -> frame_load
    from review.data.dataset_dims import measured_page, source_numbering

    numbers, total = source_numbering(ctx, depth) if depth > 1 else (None, None)
    return measured_page(index, depth, numbers), numbers, total


def acquisition_plane(page: int, numbers: tuple[int, ...] | None) -> int | None:
    """The acquisition plane index of page *page* of a member whose pages are numbered *numbers* (:func:`numbered_page`'s, ``None``
    when the member's own order is the acquisition's): what a chip's plane names, as a label stack is read by it. The one
    page-to-plane step of the Image Table's mask, Tracking's frames and Segmentation's raw read."""
    # heavy: would load pandas
    from review.data.volume_mask import shown_plane

    return shown_plane(ZRead("plane", page), numbers)


def plane_view(ctx, cache: dict, well: str, chan_lower: str, fov, tp, plane: int) -> tuple[ZView | None, int]:
    """``(view, depth)`` naming acquisition plane *plane* of *chan_lower*'s member the way the shared chip and label read it: a
    plane view on the member's page of it (:func:`numbered_page`) and the member's page count. ``view`` is ``None`` when the
    member does not hold the plane. What a whole-volume tile's token, the Scatter popup's chip and the tile's own plane ask."""
    depth = member_depth(ctx, cache, well, str(chan_lower).strip().lower(), fov, tp) or 0
    page = numbered_page(ctx, depth, int(plane))[0]
    return (None if page is None else ZView("plane", page)), depth


def mask_ref(cache: dict, well: str, tp, fov) -> ImgRef | None:
    """The mask member of one field from the well's scan (``cache[(well, "__mask__", "raw")]``, which any channel's
    :func:`load_well_channel` fills), found by :func:`match_image_ref` as the fluorescence lookup finds an image, or ``None``
    (said in the log) when the well has no mask or none matches. The one lookup :func:`load_mask_array` and the whole-volume
    tile's label stack share."""
    mask_dict = cache.get((well, "__mask__", "raw"))
    if not mask_dict:
        return None
    ref, kind = match_image_ref(mask_dict, fov, tp)
    if ref is None:
        logger.debug("frame_load: no mask for well=%r tp=%r fov=%r (%s)", well, tp, fov, kind or "no match")
    elif kind != "exact":
        logger.debug("frame_load: mask (%s, tp=%r, fov=%r) resolved via %s fallback", well, tp, fov, kind)
    return ref


def dataset_has_z(ctx) -> bool:
    """Whether any chip, label or member count of a field is worth making: the run recorded a handling, a well kept from an
    earlier version is listed, or the dataset's images are stacks (:func:`~review.data.dataset_dims.dataset_offers_z_bar`,
    asked once per dataset). The one gate of every caller that would otherwise open an image per call (the Scatter popup, the
    Image Table's labels and tooltips), so a dataset of 2-D images costs them nothing."""
    # cycle: frame_load -> dataset_dims -> frame_load
    from review.data.dataset_dims import dataset_offers_z_bar

    # getattr: written for a caller that passes no context, or a partial one.
    info = getattr(getattr(getattr(ctx, "state", None), "dataset", None), "pipeline_info", None) or {}
    block = info.get("z") or {}
    return bool(block.get("handling") or block.get("page0_wells") or dataset_offers_z_bar(ctx))


def member_depth(ctx, cache: dict, well: str, chan_lower: str, fov, tp) -> int | None:
    """The page count of the member holding one field of *chan_lower* (no pixels decoded), or ``None`` when the dataset holds
    no such member. What a viewer passes :func:`field_chip` / :func:`field_label` as *depth*, so channels of different depths
    each number by their own cut, and what the Scatter popup and the Image Table both ask. *cache* is the caller's
    :func:`load_well_channel` cache. ``None`` without a page count for a dataset of 2-D images (:func:`dataset_has_z`)."""
    if not dataset_has_z(ctx):
        return None
    fluor = load_well_channel(ctx, cache, well, chan_lower, use_tophat=False)
    ref, _kind = match_image_ref(fluor, fov, tp) if fluor else (None, "")
    return ImageRepository.page_count(ref) if ref is not None else None


#: ``(the pipeline_info it was counted for, the dataset's folder, its depth)``: a stack dataset from before Z handling has no
#: block to say how many planes its files hold, so one image is counted, once per loaded dataset and not on every frame step.
_depth_memo: tuple[object, object, int] | None = None
_said: set[tuple] = set()


def dataset_depth(ctx, z_block: dict | None = None) -> int:
    """The planes of a dataset's field member when the caller holds no file to count: the run block's ``planes_total``, and for a
    dataset from before the ``z`` block (no handling) the depth of the deepest channel of its first well
    (``dataset_dims.plane_options``), taken once per loaded dataset. ``0`` when
    nothing says; an image that cannot be counted counts as one plane, so no note claims a count."""
    global _depth_memo
    # cycle: frame_load -> dataset_dims -> frame_load
    from review.data import dataset_dims

    # getattr: written for a caller that passes no context, or a partial one.
    dataset = getattr(getattr(ctx, "state", None), "dataset", None)
    info = getattr(dataset, "pipeline_info", None)
    block = z_block if z_block is not None else ((info or {}).get("z") or {"handling": None})
    if block.get("handling") is not None:
        pages = block.get("planes_total")
        return int(pages) if isinstance(pages, int) and not isinstance(pages, bool) and pages > 0 else 0
    folder = getattr(dataset, "data_dir", None)
    if _depth_memo is None or _depth_memo[0] is not info or _depth_memo[1] != folder:
        try:
            _depth_memo = (info, folder, len(dataset_dims.plane_options(ctx)) or 1)
        except (OSError, ValueError) as exc:
            _say_once(ctx, f"the images could not be counted: {exc}")
            return 1
    return _depth_memo[2]


def _say_once(ctx, reason: str) -> None:
    """Log *reason* once per loaded dataset: a block the viewers draw no words for is refused on every frame step, and the log
    needs it once, but a second dataset with the same defect is a second thing to say."""
    # getattr: written for a caller that passes no context, or a partial one.
    dataset = getattr(getattr(ctx, "state", None), "dataset", None)
    key = (str(getattr(dataset, "data_dir", None)), reason)
    if key not in _said:
        _said.add(key)
        logger.warning("Z words not drawn: %s", reason)


def _field_words(ctx, view: ZView, make, *, well: str, fov, tp, channel: str, depth: int | None, frame) -> str:
    """The shared front half of :func:`field_chip` and :func:`field_label`: the dataset's ``z`` block, the field's frame
    (record, phase, the numbering of a cut member) and its depth, handed to *make*; ``""`` for a block the decode door refuses."""
    # getattr: written for a caller that passes no context, or a partial one.
    info = getattr(getattr(getattr(ctx, "state", None), "dataset", None), "pipeline_info", None) or {}
    z_block = info.get("z")
    try:
        if depth is None:
            depth = getattr(frame, "depth", None)
        if depth is None:
            depth = dataset_depth(ctx, z_block or {"handling": None})
        if frame is None:
            frame = resolve_frame(ctx, well=well, fov=fov, tp=tp, chan_lower=str(channel or "").strip().lower(), depth=depth)
        return make(view, z_block, frame, depth)
    except (ValueError, NotImplementedError) as exc:
        _say_once(ctx, str(exc))
        return ""


def field_chip(ctx, view: ZView, *, well: str, fov=None, tp=None, channel: str = "", depth: int | None = None,
               stage: str | None = None, frame=None, centre: bool = False) -> str:
    """The words of the chip (or note) on one field's image, from everything that decides them: the dataset's ``z``
    block, the field's quality record, whether *channel* is the phase channel, the member's *depth*, and the numbering of a
    member a converter cut (``dataset_dims.source_numbering``: the acquisition's plane numbers and, only when the record states
    it, the true total; a cut file of unknown acquired depth prints no total).

    *depth* is the member's page count, which a caller holding the file passes; without it the dataset's own
    (:func:`dataset_depth`). *frame* is a frame the viewer resolved already (:func:`resolve_frame`, or the viewer's own record of
    it: anything with ``record``, ``phase``, ``numbers``, ``total``), so one field is resolved once. *centre* names a plane view of
    a whole-volume run as the plane a cell's tile is centred on (``Centre plane 7 of 11 · measured as a whole volume``). ``""`` for a 2-D dataset, and
    for a ``z`` block the decode door refuses (a ``plane`` run with no plane, a whole-volume run), said once in the log.
    Every chip and note in Review is this call; ``review.domain.z_view.chip_text`` is its words."""
    def make(view, z_block, frame, depth):
        return chip_text(view, z_block=z_block, field_record=frame.record, stage=stage, well=well, phase=frame.phase,
                         numbers=frame.numbers, source_total=frame.total, depth=depth, centre=centre)

    return _field_words(ctx, view, make, well=well, fov=fov, tp=tp, channel=channel, depth=depth, frame=frame)


def field_label(ctx, view: ZView, *, well: str, fov=None, tp=None, channel: str = "", depth: int | None = None,
                frame=None, centre: bool = False) -> str:
    """The Z token an image's identity label ends with (``Z:max``, ``Z:6/11``), resolved as :func:`field_chip` resolves the chip,
    so the label, the chip and the bar's readout name the same plane of the same acquisition. A stack from before the
    ``z`` block was measured on its first plane and is labelled so (``Z:1/11``), where the chip reads ``As measured · plane 1 of
    11``. *centre* labels a plane view as the plane a whole-volume cell tile is centred on (``Z:center 6/11``)."""
    def make(view, z_block, frame, depth):
        return label_token(view, z_block=z_block, field_record=frame.record, well=well, phase=frame.phase,
                           numbers=frame.numbers, source_total=frame.total, depth=depth, centre=centre)

    return _field_words(ctx, view, make, well=well, fov=fov, tp=tp, channel=channel, depth=depth, frame=frame)


def _frame_key(well: str, token: str, tp, view: ZView = ZView.MEASURED) -> tuple:
    """The cache key of one nanowell frame. The plane is part of it: a channel's montage is stitched from one plane of each
    raw tile, and the Image Table keeps its frames across Generates, so a frame read at another plane must not answer."""
    return (well, str(token).strip().lower(), "nanowell-frame", str(tp), view)


def _load_nanowell_frame(ctx, cache: dict, well: str, token: str, tp: str,
                         scan_misses: set | None, z_view: ZView = ZView.MEASURED) -> np.ndarray | None:
    """A nanowell frame's values (``nanowell_images``), memoised in the caller's *cache* with the frame itself, so
    :func:`nanowell_frame_of` can say its scale and what it leaves out; a miss is logged once.

    The Nanowells feature draws every kind through ``image_table.nanowell_frame``. Without it in the build the phase
    montage is still read from the stored picture, at no known scale; the other two are not drawn.

    A montage is memoised: it is made of files, like every other frame here. A metric map is asked for every time,
    because its values follow the Nanowells page's Baseline, rim-focus rule and Cell Gating, none of which this key
    could see; the feature memoises the rows it is painted from on all of them, so asking again is cheap."""
    key = _frame_key(well, token, tp, z_view)
    if key not in cache or _nanowell_images.is_metric_map(token):
        # getattr: written for a caller that passes no context, or a partial one.
        features = getattr(ctx, "features", None)
        frame = None if features is None else ctx.features.query(
            "image_table.nanowell_frame", ctx, well, tp, token, view=z_view, default=None)
        if frame is None and _nanowell_images.montage_channel(token) == "":
            image, why = _nanowell_images.read_montage_array(ctx.state.dataset.data_dir, well, tp)
            frame = _nanowell_images.NanowellFrame(
                None if image is None else image.astype(np.float32), None, None, why)
        elif frame is None:
            frame = _nanowell_images.NanowellFrame(None, note="The Nanowells feature is not in this build.")
        cache[key] = frame.values
        cache[("nanowell-frame-of",) + key] = frame
        if frame.values is None:
            logger.info("frame_load: no %s frame for well=%r tp=%r: %s", token, well, tp, frame.note)
            if scan_misses is not None:
                scan_misses.add((well, str(token).strip().lower(), "nanowell-frame"))
    return cache[key]


def nanowell_frame_of(cache: dict, well: str, token: str, tp,
                      z_view: ZView = ZView.MEASURED) -> _nanowell_images.NanowellFrame | None:
    """The :class:`~review.data.nanowell_images.NanowellFrame` :func:`load_frame_array` loaded for this cell at *z_view*, or
    ``None`` when it has not loaded one (not a nanowell frame, or not loaded yet)."""
    return cache.get(("nanowell-frame-of",) + _frame_key(well, token, tp, z_view))


def load_mask_array(ctx, cache, well, tp, fov, decode_errors: set | None = None, *, plane: int | None = None,
                    frame_notes: dict | None = None) -> np.ndarray | None:
    """Return the int32 segmentation mask for (well, tp, fov), or None.

    *plane* is for a whole-volume dataset, whose mask member is a stack of the measured planes: the **acquisition plane
    index** to read (``review.data.volume_mask.plane_slice``, which asks the decode door, which finds the page through the
    member's own plane list). A plane the run did not measure (its range or stride left it out) gives ``None`` and says why in
    *frame_notes* (``(well, tp, fov) -> sentence``), not a decode failure. With no *plane* the member's first page is read, as
    for every dataset, and callers that show a plane pass it.

    A caller that must tell "there is no mask" from "the mask would not decode" passes *decode_errors*, which gets
    ``(well, tp, fov)`` when a mask that was found failed to decode.

    The mask dict is populated as a side effect of any prior ``load_frame_array``
    call for the same well, so this will usually hit the cache immediately.

    Resolution goes through :func:`match_image_ref` — the *same* matcher the
    fluorescence lookup uses. The two must agree cell for cell: a mask lookup
    that resolved fewer keys than the image lookup produced cells whose image
    loaded but whose mask did not, and a binary / boundary render with no mask
    used to fall back to the plain intensity image, so a threshold view came
    out half switched. It also inherits the ambiguous-FOV refusal, so an empty
    FOV no longer quietly returns an arbitrary field's mask (which would draw
    one field's outlines over another field's pixels).
    """
    ref = mask_ref(cache, well, tp, fov)
    if ref is None:
        return None
    try:
        import numpy as _np
        # heavy: would load pandas
        from review.data.image_discovery import open_imgref_as_array
        if plane is not None:
            # cycle: frame_load -> dataset_dims -> frame_load
            from review.data.dataset_dims import source_planes
            # heavy: would load pandas
            from review.data.volume_mask import plane_slice

            try:
                arr = plane_slice(ref, plane, source_planes(ctx)[0])
            except ZReadError as exc:
                if frame_notes is not None:
                    frame_notes[(well, str(tp), str(fov))] = exc.sentence
                logger.debug("frame_load: mask (%s, tp=%r, fov=%r) has no plane %s: %s", well, tp, fov, plane, exc)
                return None
        else:
            arr = open_imgref_as_array(ref, greyscale=True)
        if arr is None:
            return None
        return _np.rint(_np.asarray(arr)).astype(_np.int32)
    except Exception:
        # A corrupt mask must not silently render as "no overlay" — that reads
        # as a clean QC/segmentation view (audit E15). Leave a breadcrumb.
        logger.debug("frame_load: failed to load mask %r: no overlay", ref, exc_info=True)
        if decode_errors is not None:
            decode_errors.add((well, str(tp), str(fov)))
        return None
