"""Review-image data layer (no Qt, no matplotlib).

The pure data-derivation / query half of the Review Image feature: build the
per-cell include + threshold maps, project Segmentation-tab overrides onto the
row cache, resolve image refs + flat-field fields, and the row-key / timepoint /
row-loading helpers. Split out of ``review_image/controller.py`` (T4) so the
controller keeps the Qt event handlers + table/canvas wiring while this module
owns the data. ``review_image/controller`` re-exports these names, and the
the Qt painting stays in ``review_image/display_view``.
"""

from __future__ import annotations

import logging
import types
from collections.abc import Mapping

import numpy as np
import numpy as _np
import pandas as pd

from review.core.frame_render import tint_rgb  # noqa: F401  (the page's tint rule lives in core; re-exported for the renderer)
from review.data.data_loading import VERDICT_LAYERS, df_included_mask, get_rows, resolve_value_series
from review.data.image_resolver import normalize_numeric_token
from review.data.image_resolver import resolve_ref_by_fov_tp as _resolve_ref_by_fov_tp
from review.core.ui_helpers import safe_int_or_none as _safe_int_or_none
from review.core.ui_helpers import norm_timepoint
from core.safe import swallowed
# The one background-well parser (ARCHITECTURE §15). This module carried a
# second copy that split on ';' where the shared one did not; the shared one
# takes both now. Kept under the private name the controller re-exports.
from util.well_token import split_background_wells as _split_background_wells
# The region-delete verdict shares its geometry with the crop layer. ``crop`` is
# an always-present support library whose ``region`` module is pure pandas and
# imports nothing back, so this is a plain module-scope dependency, not a cycle.
from review.features.crop.region import centroids_inside, has_centroid_columns
from review.domain.gating_state import active_fluor_gates

_logger = logging.getLogger(__name__)

# Keep the on-the-fly preview field cheap: the illumination envelope is smooth,
# so a handful of frames is plenty for the basic/empty-well median estimate.
_FLATFIELD_PREVIEW_MAX_SAMPLES = 8


def review_row_keys_series(ctx, df: pd.DataFrame) -> pd.Series | None:
    """Vectorized counterpart of ``_review_row_keys`` for a DataFrame.

    Returns a ``Series`` of ``(fov, tp, nid)`` tuples aligned with
    ``df.index``, or ``None`` if no usable identifier columns are present.

    The tab-side name for :func:`image_identity.cell_key_tuples_for_dataframe`,
    which is the one implementation: this side of the lookup uses the same
    well/fov/tp/nid normalisation chain the smFISH writer, ``cell_overrides``
    and the curation projector use — no more drift between the review-image
    overrides side (used to use ``:g`` float format) and the smFISH writer side
    (used to strip only). ``ctx`` is unused and kept for the call shape."""
    from domain.image_identity import cell_key_tuples_for_dataframe
    return cell_key_tuples_for_dataframe(df)


def review_resolve_image_refs(ctx, *, fov_raw: str, tp_raw: str):
    """Resolve (fluor_ref, mask_ref).

    Honors ``image_source``: ``"corrected"`` (default) prefers the top-hat
    output and falls back to raw; ``"raw"`` and ``"flatfield"`` both resolve the
    raw frame (raw is the flat-field input — the renderer applies the flat-field
    to it) and fall back to top-hat. Falling back rather than failing keeps
    Review Image usable on datasets that only ship one of the two image kinds
    for a given FOV/timepoint.

    A8 D4: ctx-native — the image_source + preview ref maps read off typed
    ``ctx.state`` and the timepoint normaliser is the ctx ``norm_timepoint`` leaf.
    """
    def _norm_tp(t):
        return norm_timepoint(ctx, t)
    raw_first = ctx.state.review_image.image_source in ("raw", "flatfield")
    tophat_map = ctx.state.preview.tophat_fluor
    raw_map = ctx.state.preview.fluor
    if raw_first:
        primary, fallback = raw_map, tophat_map
    else:
        primary, fallback = tophat_map, raw_map
    fluor_ref = _resolve_ref_by_fov_tp(
        primary, fov_raw=fov_raw, tp_raw=tp_raw,
        norm_timepoint=_norm_tp,
    )
    if fluor_ref is None:
        fluor_ref = _resolve_ref_by_fov_tp(
            fallback, fov_raw=fov_raw, tp_raw=tp_raw,
            norm_timepoint=_norm_tp,
        )
    mask_ref = _resolve_ref_by_fov_tp(
        ctx.state.preview.mask, fov_raw=fov_raw, tp_raw=tp_raw,
        norm_timepoint=_norm_tp,
    )
    return fluor_ref, mask_ref


def _flatfield_qc(ctx, key: str, default: str = "") -> str:
    info = ctx.state.dataset.pipeline_info or {}
    qc = info.get("qc_options") or {}
    return str(qc.get(key, default) or default).strip()


def _load_arrays_from_refs(ctx, refs, *, limit: int, chan_lower: str, blank: bool, tp=None):
    """Decode up to *limit* arrays from a ``(fov,tp)->ImgRef`` map, each read as the run reads it.

    *blank* says the frames are an empty well's (a blank takes the middle plane under best focus) rather than the plate's
    own, which the ``basic`` flat-field samples. A stack is reduced as the run reduced
    it (``frame_load.reference_array``), never read at page 0.

    When *tp* is given, only frames whose timepoint normalizes to the same key
    are decoded (per-timepoint empty-well field); otherwise all frames pool."""
    from domain.image_identity import normalize_tp
    from review.data.frame_load import reference_array
    want = normalize_tp(tp) if tp is not None else None
    out = []
    for k, ref in list((refs or {}).items()):
        ref_tp = k[1] if isinstance(k, tuple) and len(k) > 1 else k
        if want is not None and normalize_tp(ref_tp) != want:
            continue
        arr = reference_array(ctx, ref, chan_lower=chan_lower, blank=blank)
        if arr is not None:
            out.append(_np.asarray(arr, dtype=_np.float32))
        if len(out) >= limit:
            break
    return out


def _preview_blank_wells(ctx, well: str | None) -> list[str]:
    """The blank(s) the run would have corrected *well* with.

    One blank when the run paired them, every named blank when it pooled — the
    same question ``pipeline.empty_well.BlankGroups`` answers for the run
    itself, asked here through that class so the preview cannot come to
    disagree with what was actually applied.

    A well the map does not mention answers no blanks at all, and the preview
    then shows the raw frame. That is the honest reading for a plate a run
    produced, because a run refuses to start with such a well — but a sidecar is
    a file on disk and can be hand-edited, so a map this parser refuses falls
    back to the pooled reading rather than raising. This is called from the
    Review image redraw, which has no handler of its own: the alternative is a
    traceback out of a Qt slot for a plate that merely has a typo in its
    ``pipeline_info.json``. The two readers of the same parse in the run receipt
    and the Analyze form already fall back this way.
    """
    from pipeline.empty_well import BlankGroups

    mapping = _flatfield_qc(ctx, "background_well_map", "")
    named = _flatfield_qc(ctx, "background_well", "")
    try:
        groups = BlankGroups(named, mapping, corrections=("empty_well",))
    except ValueError as exc:
        _logger.warning(
            "Ignoring an unreadable background-well map in pipeline_info.json, "
            "showing the pooled field instead: %s", exc)
        return _split_background_wells(named)
    if not groups.paired:
        return _split_background_wells(named)
    blank = groups.group_of(well) if well else ""
    return [blank] if blank else []


def _flatfield_key(ctx, mode: str, chan: str, tp, well):
    """The cache key of the field for this view, and the blanks it is built from.

    ``basic`` is built from the well on screen's own frames, so the well is part of its key; the empty-well field is built from
    the blanks (in the key), and is the same for every well they serve."""
    from domain.image_identity import normalize_tp
    tp_key = normalize_tp(tp) if (mode == "empty_well" and tp is not None) else ""
    blanks = _preview_blank_wells(ctx, well) if mode == "empty_well" else []
    return (chan, mode, tp_key, tuple(blanks), (well or "") if mode == "basic" else ""), blanks


def _flatfield_jobs(ctx, mode: str, blanks, channel: str, well, stack_ref=None, measured=None) -> list:
    """What the estimate decodes: ``[(well, {(fov, tp): ImgRef}, blank)]``, gathered on the GUI thread (it reads state the
    estimate, which may run on a worker, must not touch). A stack's Gaussian field (:func:`_stack_gaussian_key`) decodes
    ``[(stack_ref, z block, the dataset's kept planes, the read the run measured the field by)]``."""
    if mode == "gaussian":
        from review.data.dataset_dims import source_planes

        return [(stack_ref, dict(ctx.state.dataset.pipeline_info.get("z") or {}), source_planes(ctx)[0], measured)]
    if mode == "basic":
        return [(well or "", dict(ctx.state.preview.fluor or {}), False)]
    jobs = []
    for w in blanks:
        fluor, _ov, _mk, _th = ctx.state.images.images_for_well(w, channel)
        if fluor:
            jobs.append((w, dict(fluor), True))
    return jobs


def _estimate_flatfield(ctx, mode: str, chan: str, tp, jobs, blanks) -> tuple:
    """``(field, reason)``: the mean-1 field built from *jobs*, or ``None`` and why it could not be. Safe off the GUI thread."""
    import pipeline.flatfield as _ffc
    try:
        if mode == "gaussian":
            return _stack_gaussian_field(*jobs[0])
        if mode == "empty_well" and not blanks:
            return None, "no blank well applies to this well"
        if not jobs:
            return None, "the blank well holds no frame of this channel"
        arrs = []
        if mode == "empty_well" and tp is not None:
            # Prefer frames at the displayed timepoint; pool across wells.
            for w, refs, blank in jobs:
                arrs.extend(_load_arrays_from_refs(ctx, refs, limit=_FLATFIELD_PREVIEW_MAX_SAMPLES, tp=tp,
                                                   chan_lower=chan, blank=blank))
        if not arrs:
            for w, refs, blank in jobs:
                arrs.extend(_load_arrays_from_refs(ctx, refs, limit=_FLATFIELD_PREVIEW_MAX_SAMPLES,
                                                   chan_lower=chan, blank=blank))
        if not arrs:
            return None, "none of the frames could be read"
        field = _ffc.estimate_basic_flatfield(arrs)
        return (field, "") if field is not None else (None, "the frames do not give a flat-field")
    except Exception as exc:  # a failed preview field falls back to raw, and says so
        _logger.exception("flat-field preview recompute failed (mode=%s)", mode)
        return None, f"{type(exc).__name__}: {exc}"


def _stack_gaussian_field(ref, z_block: dict, kept, measured=None) -> tuple:
    """``(field, reason)``: the Gaussian flat-field the run divided *ref*'s field by, for every Z handling.

    A whole-volume run divides every plane by one field estimated from the mean of the planes it considers (Q209,
    ``review.domain.side_views.stack_gaussian_field``). Any other run measured one 2-D frame of the field (the projection of the
    considered planes under ``max`` / ``mean``, the recorded plane under ``best_focus``, the named plane under ``plane``, page 0
    with no handling) and divided it by that frame's own estimate (``process_microscopy``'s ``estimate_gaussian_flatfield(img)``),
    so the field here is the estimate of the frame *measured* reads (``frame_load.read_for_field``, the read the XY image's
    measured view decodes). Decodes the member: a worker's job."""
    import pipeline.flatfield as ffc
    from pipeline.zstack import held_planes
    from review.data.frame_load import field_stack
    from review.data.image_repository import ImageRepository
    from review.domain import side_views as sv

    if (z_block or {}).get("handling") != "volume":
        if measured is False:               # a best-focus field with no recorded plane: no frame of the run's to estimate from
            return None, "the run recorded no focus plane for this field"
        frame = ImageRepository.array(ref, greyscale=True, z=measured)
        if frame is None:
            return None, "the frame could not be read"
        field = ffc.estimate_gaussian_flatfield(np.asarray(frame, dtype=np.float32))
        return (field, "") if field is not None else (None, "the frame does not give a flat-field")
    stack = field_stack(ref)
    if stack is None:
        return None, "the stack could not be read"
    held = held_planes(ImageRepository.plane_indices(ref), kept, len(stack)) or tuple(range(len(stack)))
    field = sv.stack_gaussian_field(stack, held, z_block)
    return (field, "") if field is not None else (None, "the frames do not give a flat-field")


def _stack_gaussian_key(ctx, chan: str, stack_ref, measured=None) -> tuple | None:
    """The cache key of the Gaussian field the run divided *stack_ref*'s field by (:func:`_stack_gaussian_field`), or ``None`` when
    there is no stack to build it from: no ref, or a member of one page (whose field is its frame's own, made at once). A whole
    volume's field is the stack's; any other run's is the frame *measured* reads, which is part of the key."""
    from review.data.image_discovery import source_stamp
    from review.data.image_repository import ImageRepository

    z_block = (ctx.state.dataset.pipeline_info or {}).get("z") or {}
    if stack_ref is None or ImageRepository.page_count(stack_ref) <= 1:
        return None
    volume = z_block.get("handling") == "volume"
    return (chan, "gaussian", getattr(stack_ref, "full_path_str", id(stack_ref)), source_stamp(stack_ref),
            "volume" if volume else measured)


def _flatfield_say(ctx, text: str) -> None:
    """Show *text* on the status line as the flat-field preview's. ``""`` clears the line only while the preview's own sentence
    is what it shows: a message another feature wrote since stays (the line's label is read when the window has one)."""
    ri = ctx.state.review_image
    if text:
        ctx.notify.set_status(text)
        ri.flatfield_status = text
    elif ri.flatfield_status:
        # The agent's ``AskedTable`` raises for ``window``: an agent picture that starts calling the flat-field functions must not reach this.
        label = getattr(ctx.window, "_status_lbl", None)
        if label is None or not hasattr(label, "text") or label.text() == ri.flatfield_status:
            ctx.notify.set_status("")
        ri.flatfield_status = ""


def _flatfield_apply(ctx, entry: tuple):
    """The field of a cache entry ``(field, reason)``, with the status line made to say what that entry is: the reason when it
    is a failure (the frame is then shown uncorrected, which must not read as a flat-field that changed nothing), nothing
    otherwise -- so a later success, or a hit on a good entry, clears an earlier failure's message."""
    field, reason = entry
    _flatfield_say(ctx, f"Flat-field preview unavailable ({reason}); showing the frame uncorrected." if reason else "")
    return field


def _flatfield_setup(ctx, channel: str, fluor_arr, tp, well, stack_ref=None, measured=None):
    """``(immediate, key, mode, chan, blanks)``: *immediate* is ``(field,)`` for the modes needing no cache, else ``None``.

    A ``gaussian`` field is the frame's own, made at once, except with a *stack_ref* of a stack: it is then the field the run
    divided that field by (:func:`_stack_gaussian_key`: a whole volume's one field, Q209, else the estimate of the frame *measured*
    reads), built and cached as the reference-frame methods are. With no
    *fluor_arr* and no such stack a ``gaussian`` mode answers ``(None,)`` for *immediate* (the caller makes each frame's own),
    and the rest is as for a frame."""
    import pipeline.flatfield as _ffc
    mode = _flatfield_qc(ctx, "flatfield", "none").lower()
    if mode in ("", "none"):
        return (None,), None, mode, "", []
    chan = str(channel or "").lower()
    if mode == "gaussian":
        key = _stack_gaussian_key(ctx, chan, stack_ref, measured)
        if key is not None:
            return None, key, mode, chan, []
        # Self-referential (one image) — cheap, recomputed per frame.
        return ((_ffc.estimate_gaussian_flatfield(fluor_arr) if fluor_arr is not None else None),), None, mode, "", []
    key, blanks = _flatfield_key(ctx, mode, chan, tp, well)
    return None, key, mode, chan, blanks


def flatfield_field_for(ctx, channel: str, fluor_arr, tp=None,
                        well: str | None = None, stack_ref=None, measured=None) -> np.ndarray | None:
    """Return the mean-1 flat-field field for the current view, or None (identity), building it **on the calling thread**.

    Recomputes the flat-field METHOD the pipeline used (read from
    ``pipeline_info['qc_options']['flatfield']``) so the Segmentation tab can
    show the flat-field stage in isolation, before any background subtraction.
    Cached in ``ReviewImageState.flatfield_field_cache`` as ``(field, reason)``, keyed as described below. The Segmentation
    page does not call this: it calls :func:`flatfield_field_async`, which builds the same field on a worker.

    Fidelity: exact for ``none`` / ``gaussian`` / ``empty_well`` (same estimator
    and inputs the pipeline used); ``basic`` is approximated from the *current
    well's* FOVs (the pipeline samples the whole plate). ``empty_well`` builds
    the field from the blank(s) the run would have used for this well — every
    named blank pooled, or the one blank a pairing map assigns it — taking the
    frames at the *displayed* timepoint (background drifts over time) and
    falling back to the all-timepoint estimate when that timepoint is absent. The estimate is capped at a few frames and cached.
    Every frame is read as the run reads it (``frame_load.reference_array``).
    With *stack_ref* (:func:`flatfield_for_strips`'s, with its *measured*), a ``gaussian`` field of a stack is the field the run
    divided it by (a whole volume's one field, Q209), built under the key the worker build caches it by, so the two never build
    it twice.

    *well* is the well on screen, and it matters when the run paired its blanks
    (``background_well_map``): the preview must then build the field from that
    well's **own** blank rather than from all of them pooled, or it shows a
    correction the run did not apply. The blank is part of the cache key for the
    same reason, and so is the well for ``basic``.

    A field that cannot be built is cached with its reason and is not rebuilt until the key changes; the status line says why
    each time the entry is used, and is cleared the first time a good entry is.
    """
    immediate, key, mode, chan, blanks = _flatfield_setup(ctx, channel, fluor_arr, tp, well, stack_ref, measured)
    if immediate is not None:
        return immediate[0]
    cache = ctx.state.review_image.flatfield_field_cache
    if key not in cache:
        label = {"basic": "basic", "gaussian": "gaussian"}.get(mode, "empty well")
        _flatfield_say(ctx, f"Computing flat-field ({label}) for preview…")
        jobs = _flatfield_jobs(ctx, mode, blanks, channel, well, stack_ref, measured)
        cache[key] = _estimate_flatfield(ctx, mode, chan, tp, jobs, blanks)
    return _flatfield_apply(ctx, cache[key])


def flatfield_field_async(ctx, channel: str, fluor_arr, tp, well, on_ready, owner=None, stack_ref=None, measured=None):
    """``(field, pending)``: the field for the view, built off the GUI thread (CLAUDE.md §5).

    A cached field, or one needing no estimate, comes back at once with ``pending`` false. Otherwise the build starts on a
    worker (``core.worker_bridge.run_off_thread``, once per key however often the page redraws meanwhile), the status line says
    ``Building flat-field preview…`` (once, when the build starts), ``(None, True)`` is returned and the caller draws the frame
    without a field.

    Every caller told ``pending`` is kept as a waiter on that build, whoever started it, in
    ``ri.flatfield_waiters[(generation, key)]`` under its *owner* (``"page.xy"``, ``"page.strips"``, ``"cell_browser"``, …; the
    callback itself when no owner is given), so one owner that asks five times while the build runs is called once, with the
    *on_ready* it gave last. When the build ends its waiters are taken and each is called once:

    * when it lands, after the entry is cached and the status line is set from it;
    * when it fails, after the failure is cached and said (the field is then ``None``, and asking again draws the raw frame);
    * when it ends after a dataset load or rescan (``clear_caches``): nothing is cached or said for the old dataset, and the
      waiter asks again, which starts the new dataset's own build.

    A waiter that raises is logged and stops no other."""
    immediate, key, mode, chan, blanks = _flatfield_setup(ctx, channel, fluor_arr, tp, well, stack_ref, measured)
    if immediate is not None:
        return immediate[0], False
    ri = ctx.state.review_image
    if key in ri.flatfield_field_cache:
        return _flatfield_apply(ctx, ri.flatfield_field_cache[key]), False
    if key not in ri.flatfield_building:
        from core.worker_bridge import run_off_thread

        jobs = _flatfield_jobs(ctx, mode, blanks, channel, well, stack_ref, measured)
        # The worker reads the dataset's z block, folder and acquisition record (which planes its files hold) while it runs; it
        # gets the ones of *this* moment, so a build that spans a dataset load decodes old refs against the old block, and
        # then lands on nothing (below).
        dataset = ctx.state.dataset
        snapshot = types.SimpleNamespace(state=types.SimpleNamespace(dataset=types.SimpleNamespace(
            pipeline_info=dataset.pipeline_info, data_dir=dataset.data_dir,
            acquisition_record=dataset.acquisition_record)))
        generation = ri.flatfield_generation
        ri.flatfield_building.add(key)

        def _landed(entry):
            if bridge in ri.flatfield_bridges:
                ri.flatfield_bridges.remove(bridge)
            waiters = ri.flatfield_waiters.pop((generation, key), {})
            if generation == ri.flatfield_generation:
                ri.flatfield_building.discard(key)
                ri.flatfield_field_cache[key] = entry
                _flatfield_apply(ctx, entry)
            # else another dataset's: its field is neither cached under this key nor drawn nor said, but its waiters are still
            # called, so each asks again against the dataset now loaded rather than waiting for a build no one will finish
            for waiter in waiters.values():
                try:
                    waiter()
                except Exception:
                    swallowed("a flat-field waiter's on_ready")

        def _failed(message):
            _landed((None, str(message)))

        bridge = run_off_thread(lambda: _estimate_flatfield(snapshot, mode, chan, tp, jobs, blanks),
                                on_done=_landed, on_failed=_failed)
        ri.flatfield_bridges.append(bridge)
        _flatfield_say(ctx, "Building flat-field preview…")
    ri.flatfield_waiters.setdefault((ri.flatfield_generation, key), {})[owner if owner is not None else on_ready] = on_ready
    return None, True


def flatfield_for_strips(ctx, channel: str, tp, well, on_ready, owner=None, stack_ref=None, measured=None, *,
                         wait: bool = False) -> tuple:
    """``(token, field, estimate, pending)``: what the side-views strips divide each raw plane by on the flat-field Stage, so a
    strip shows the pixels the XY image shows (``review.domain.side_views.flatfielded`` does the dividing, on a worker).

    *token* names the field, for the strips' cache key: it changes when the method, its blank(s) or the built field do. ``none``
    is no correction. A ``gaussian`` field is the field the run divided the field by: for a whole volume the one field of the
    stack, estimated from the mean of the planes the run considers (Q209); for any other run the estimate of the frame it
    measured, which *measured* reads (``frame_load.read_for_field``). Given the stack's *stack_ref* it is built and cached by :func:`flatfield_field_async`, the build the
    XY image of a whole-volume run shares; without one, *estimate* is true and the caller estimates the whole volume's field from
    the stack it holds (``side_views.stack_gaussian_field``). The other methods come from
    :func:`flatfield_field_async` too, so *pending* is true while it is being built (*on_ready* runs when the build ends, kept
    under *owner*). With *wait* (a caller with no event loop to land a build on: the headless report) a field not yet cached is
    built **on the calling thread** by :func:`flatfield_field_for`, the same estimate under the same cache key, so nothing is
    started on a worker and *pending* is false."""
    _immediate, key, mode, _chan, _blanks = _flatfield_setup(ctx, channel, None, tp, well, stack_ref, measured)
    if mode in ("", "none"):
        return ("none",), None, False, False
    if mode == "gaussian" and key is None:
        return ("gaussian",), None, True, False
    if wait:
        field = flatfield_field_for(ctx, channel, None, tp, well, stack_ref=stack_ref, measured=measured)
        return ("field", key, id(field)), field, False, False
    field, pending = flatfield_field_async(ctx, channel, None, tp, well, on_ready, owner, stack_ref, measured)
    return ("field", key, id(field)), field, False, bool(pending)


#: The verdict layers, in the order a cell's exclusion is *explained*.
#:
#: Order is about the reader, not about precedence — the composition is an AND,
#: so a cell failing three layers is out for all three and no one of them is
#: "the" cause. Manual comes first because it is the one the user did and the
#: only one they can undo from this tab; the rest follow the chokepoint's own
#: order. Derived from one roster so the overlay, the hover readout and the
#: legend under the picture cannot come to disagree about which layers exist —
#: and all three now exist, which was not true when this comment was first
#: written: the "readout" it named was promised by three docstrings and a
#: tooltip and had never been built, so every layer past the first was
#: unreachable from any surface in the app.
EXCLUSION_LAYERS = (
    ("Curation_Pass", "deleted here"),
    ("MaskEdit_Pass", "removed in the track editor"),
    ("Included", "below the intensity gate"),
    ("QC_Pass", "debris gate"),
    ("Crop_Pass", "outside the crop"),
    ("Gate_Pass", "outside the scatter gates"),
    ("Field_Pass", "field flagged by the run"),
    ("Focus_Pass", "out of focus"),
    ("NW_Focus_Pass", "nanowell rim out of focus"),
    ("Border_Pass", "touches the image border"),
    ("Excluded_Field_Pass", "field excluded in QC triage"),
    ("FOV_Pass", "field not in the FOV selection"),
    ("Saved_Cells_Pass", "in the excluded saved cells"),
    ("Population_Pass", "not in the chosen size class"),
)


def _verdict(sub, column):
    """One layer's 0/1 for every row of *sub*; all-pass when it is absent.

    The same fail-open the chokepoint applies, spelled the same way: a layer
    that never ran, or ran and was switched off, keeps every row.
    """
    if column not in sub.columns:
        return pd.Series(1, index=sub.index)
    # ``Included`` is the one layer the chokepoint reads fail-closed (``fillna(0)``): a row whose own curation
    # verdict is unreadable is out of the analysis, so the overlay must not outline it as kept (audit U1).
    return pd.to_numeric(sub[column], errors="coerce").fillna(0 if column == "Included" else 1).astype(int)


def exclusion_phrase(ctx, nid: int) -> str:
    """What the "Why removed" overlay knows about this cell, as text.

    Empty while the overlay is off, so the readout does not grow a clause
    nobody asked for. With it on, **every** layer is named: inclusion is an
    AND of six, the outline can only be one colour, and without this a cell
    failing three of them had two answers that could not be reached from any
    surface in the app.

    "kept" is said out loud rather than left implicit, because the alternative
    -- saying nothing -- is what a cell the overlay has no opinion about looks
    like, and those are different facts.
    """
    reasons = ctx.state.review_image.exclusion_reasons_by_nid
    if reasons is None:
        return ""
    layers = reasons.get(int(nid))
    if not layers:
        return "  kept"
    return "  removed by: " + ", ".join(layers)


def _frame_rows(ctx, well: str, fov: str, tp: str, want):
    """``(rows, keys)`` for frame ``(fov, tp)`` of *well*: the rows that name a cell, and their keys.

    ``rows`` is ``None`` when the well has no rows at all; ``keys`` (the
    ``(fov, tp, nid)`` tuples of :func:`review_row_keys_series`, aligned with
    ``rows``) is ``None`` alongside it. An empty ``rows`` means the well has
    rows but none for this frame.

    The frame is selected on its tokens first and keys are built only for its
    rows. Both callers used to build a key tuple — and a ``CellKey`` — for every
    cell of the well and then keep one frame's worth: 8–9 s per frame on a
    1.5M-cell well, on the UI thread, for every cell an Image Table drew in its
    threshold view and every Segmentation overlay. The frame tokens are the same
    ``frame_token_series`` the keys are built from, so the rows selected are the
    same rows.

    *want* is the caller's columns for :func:`narrow_rows` (``None``: the whole
    frame); a context without a repository reads through ``get_rows``.
    """
    store = ctx.state.stats_cache.populations
    memo_key = None
    if store is not None and want is not None and getattr(ctx.state, "repo", None) is not None:
        # Remembered per frame: an Image Table draws each field once per channel
        # and again on every LUT, zoom or crop change. The store is cleared by
        # every edit that can change a verdict (``invalidate_stats_cache``), and
        # the key carries the two counters such edits move.
        review = ctx.state.feature_slice("review_image") if hasattr(ctx.state, "feature_slice") else None
        memo_key = ("frame_rows", well, fov, tp, frozenset(want),
                    ctx.state.dataset.rows_version,
                    getattr(review, "override_version", None))
        hit = store.get(memo_key)
        if hit is not None:
            return hit.rows, hit.keys
    rows, keys = _read_frame_rows(ctx, well, fov, tp, want)
    if memo_key is not None and rows is not None:
        store[memo_key] = _FrameRows(rows, keys)
    return rows, keys


class _FrameRows:
    """One frame's rows and keys, as the population store holds them."""

    def __init__(self, rows, keys) -> None:
        self.rows = rows
        self.keys = keys
        self.nbytes = int(rows.memory_usage(deep=False, index=True).sum()) + 100 * len(rows) + 512


def _read_frame_rows(ctx, well: str, fov: str, tp: str, want):
    """:func:`_frame_rows` without the memo."""
    from domain.image_identity import frame_token_series

    if want is None or getattr(ctx.state, "repo", None) is None:
        df = get_rows(ctx, well)
    else:
        from review.data.narrow_rows import narrow_rows
        df = narrow_rows(ctx, well, want)
    if df is None or df.empty:
        return None, None
    fov_n, tp_n = frame_token_series(df)
    in_frame = df.loc[((fov_n == fov) & (tp_n == tp)).to_numpy()]
    keys = review_row_keys_series(ctx, in_frame)
    if keys is None:
        return in_frame, pd.Series([], dtype=object)
    named = (keys.map(lambda k: k[2] != "")).to_numpy(dtype=bool)
    return in_frame.loc[named], keys.loc[named]


def review_build_exclusion_reasons(
    ctx, mask_arr, well: str, fov: str, tp: str,
) -> dict[int, tuple[str, ...]]:
    """``{nid: the layers that removed this cell}`` — empty tuple when kept.

    **The overlay used to compose only three of the six layers**, so a cell the
    focus gate or the run's field verdict had dropped was drawn as included
    while every plot, statistic and export left it out. One picture, two
    answers, with nothing on screen saying which was right. This is the single
    derivation both the overlay and the Segmentation tab's "why was this
    removed" readout now go through, so the two cannot drift apart again.

    A tuple rather than one name because the composition is an AND: a cell can
    fail several layers at once and naming only the first would tell a user to
    undo something that would not bring it back.
    """
    center = _np.asarray(mask_arr)
    # Every label starts as kept and only a row can exclude it, so a label with no CSV row would be outlined as
    # kept. The pipeline cannot produce one: the label image it saves is the one it quantifies, and it writes a row
    # for every label in it (``process_microscopy._quantify_image_group``). Recorded as declined in the cell
    # population audit (U2) rather than changed, so a reader does not take the absence of a guard as an oversight.
    reasons: dict[int, tuple[str, ...]] = {
        int(nid): () for nid in _np.unique(center) if int(nid) > 0
    }
    # The verdict columns come with every narrow read (each layer declares its
    # inputs and is projected onto it), so the caller asks for nothing more.
    sub, sub_keys = _frame_rows(ctx, well, fov, tp, ())
    if sub is None or sub.empty:
        return reasons
    nids = list(sub_keys.map(lambda k: k[2]).map(_safe_int_or_none))
    columns = {col: list(_verdict(sub, col)) for col, _label in EXCLUSION_LAYERS}
    overrides = ctx.runtime.review.included_overrides or {}
    for row, nid in enumerate(nids):
        if nid is None or nid not in reasons:
            continue
        failed = []
        for col, label in EXCLUSION_LAYERS:
            value = columns[col][row]
            if col == "Curation_Pass":
                # The live override wins over the cached column, which is what
                # makes a click take effect before the next projection.
                ovr = overrides.get((well, fov, tp, str(nid)))
                if ovr is not None:
                    value = 0 if str(ovr).strip() == "0" else 1
            if not value:
                failed.append(label)
        reasons[nid] = tuple(failed)
    return reasons


def review_build_include_map(
    ctx, mask_arr, well: str, fov: str, tp: str,
) -> dict[int, bool]:
    """Build {nid: is_included} for all labels in ``mask_arr``.

    A8 D4: ctx-native — rows come from the ctx ``get_rows`` service and the
    manual overrides from the live ``ctx.runtime.review.included_overrides``.
    """
    # Derived from the reason map rather than recomposing the layers here.
    # Two compositions of one AND is how the overlay came to show three layers
    # while the chokepoint applied six, and a cell the focus gate had dropped
    # was drawn as included.
    reasons = review_build_exclusion_reasons(ctx, mask_arr, well, fov, tp)
    return {nid: not why for nid, why in reasons.items()}


def _mfi_channel(ctx, channel) -> str:
    """The lower-cased channel whose ``{channel}_mean_intensity`` column is read."""
    return str(
        channel if channel is not None
        else ctx.state.channel.active_image_channel or ""
    ).strip().lower()


def mfi_column(ctx, channel) -> str:
    """The intensity column :func:`review_mfi_index` reads for *channel* ('' for none)."""
    chan = _mfi_channel(ctx, channel)
    return f"{chan}_mean_intensity" if chan else ""


def _mfi_rows(ctx, well: str, col: str) -> tuple | None:
    """``(fov, tp, nid, value)`` arrays for every row of *well* that names a cell.

    Reads through :func:`narrow_rows`, so a well the row cache does not hold costs
    a read of the identity columns and *col* rather than the whole frame, and the
    frame is not pushed into the cache (evicting a well a view is using). Only the
    frame tokens are normalised for every row; nucleus ids are normalised for the
    rows that survive the empty-id filter, which is the same normalisation chain
    :func:`domain.image_identity.cell_key_tuples_for_dataframe` applies, without
    building one Python tuple per row — that construction cost ~1.4 s for a
    230k-row well and ran on the UI thread on every hover readout.

    Returns ``None`` when the well has no rows, no *col*, or no nucleus id column.
    """
    from review.data.narrow_rows import narrow_rows

    return _frame_id_values(narrow_rows(ctx, well, {col}), col)


def _frame_id_values(df, col: str) -> tuple | None:
    """:func:`_mfi_rows`' arrays from a frame already read: ``(fov, tp, nid, value)`` of *col* for every row that
    names a cell, or ``None`` without rows, *col* or a nucleus id column."""
    from domain.image_identity import (
        NUCLEUS_ID_COLUMN_NAMES,
        frame_token_series,
        map_distinct,
        normalize_nucleus_id,
        resolve_identity_column,
    )
    from domain.text_columns import as_text

    if df is None or df.empty or col not in df.columns:
        return None
    nid_col = resolve_identity_column(df, *NUCLEUS_ID_COLUMN_NAMES)
    if nid_col is None:
        return None
    fov_n, tp_n = frame_token_series(df)
    raw_ids = df[nid_col]
    if pd.api.types.is_numeric_dtype(raw_ids) and not pd.api.types.is_bool_dtype(raw_ids):
        # The pipeline writes nucleus ids as numbers, and every id in a well is
        # distinct, so the text normalisation below is one Python call per cell
        # (about 4 s for a 1.5M-cell well). For a number it reduces to this:
        # ``normalize_nucleus_id`` gives ``str(int(v))`` (empty for NaN) and
        # ``_safe_int_or_none`` reads that back as ``int(v)``.
        as_float = raw_ids.to_numpy(dtype=float, na_value=np.nan)
        keep = np.isfinite(as_float)
        nids = as_float[keep].astype(np.int64)
    else:
        nid_n = map_distinct(as_text(raw_ids), lambda u: u.map(normalize_nucleus_id))
        keep = (nid_n != "").to_numpy()
        nids = map_distinct(nid_n[keep], lambda u: u.map(_safe_int_or_none)).to_numpy()
    vals = pd.to_numeric(df[col], errors="coerce").to_numpy()[keep]
    return (fov_n.to_numpy()[keep], tp_n.to_numpy()[keep], nids, vals)


def review_mfi_index(ctx, well: str, channel=None) -> Mapping[tuple[str, str], dict[int, float]]:
    """``{(fov, tp): {nid: MFI}}`` for every frame of *well*, built in one pass.

    The Image Table's hover readout asks for one cell's MFI per cell under the
    cursor; building this once per ``(well, channel)`` and memoizing it turns
    every later lookup into two dict reads. Keys use the canonical frame tokens
    (``review_norm_fov`` / ``norm_timepoint`` forms). Empty when the channel has
    no intensity column (an overlay, a ratio pseudo-channel).
    """
    col = mfi_column(ctx, channel)
    if not col:
        return {}
    rows = _mfi_rows(ctx, well, col)
    if rows is None:
        return {}
    fovs, tps, nids, vals = rows
    keep = ~pd.isna(nids) & _np.isfinite(vals)
    if not keep.any():
        return {}
    frames = pd.DataFrame({"f": fovs[keep], "t": tps[keep]})
    nid_arr = nids[keep].astype(_np.int64)
    val_arr = vals[keep].astype(float)
    groups = frames.groupby(["f", "t"], sort=False).indices
    return _FrameMfi({(f, t): (nid_arr[idx], val_arr[idx]) for (f, t), idx in groups.items()})


class _FrameMfi(Mapping):
    """``{(fov, tp): {nid: MFI}}`` for one well, each frame's dict made on first use.

    The ids and values are held as one pair of arrays per frame (in row order,
    so a later duplicate row still wins, as it did in the dict build). A hover
    asks for the frame under the cursor; building a Python dict entry for every
    cell of a 1.5M-cell well up front took about 5 s per well and channel and
    hundreds of megabytes, for frames nobody hovered.
    """

    def __init__(self, arrays: dict) -> None:
        self._arrays = arrays
        self._dicts: dict = {}

    def __getitem__(self, key):
        hit = self._dicts.get(key)
        if hit is None:
            nid, val = self._arrays[key]
            hit = dict(zip(nid.tolist(), val.tolist()))
            self._dicts[key] = hit
        return hit

    def __iter__(self):
        return iter(self._arrays)

    def __len__(self) -> int:
        return len(self._arrays)


def review_build_size_class_map(
    ctx, mask_arr, well: str, fov: str, tp: str, rule,
) -> dict[int, int] | None:
    """``{nid: class index}`` for the cells of the displayed field that Cell Gating's size-class rule *rule*
    (``review.domain.size_classes.SizeClassRule``) places in a class, judged on the same area column as the debris
    gate (``size_classes.area_column``). A cell in neither class is absent.

    ``None`` — nothing could be classified, as opposed to "no cell is in a class" (``{}``) — when the rule is
    incomplete, or the well has no rows, no area column or no nucleus id column, so the picture's legend can say
    which it is. Only nuclei present in *mask_arr* are reported.
    """
    from review.data.narrow_rows import narrow_rows
    from review.domain.qc_params import SIZE_COLS, size_unit
    from review.domain.size_classes import UNCLASSIFIED, area_column, classify

    if rule is None or not rule.active():
        return None
    df = narrow_rows(ctx, well, set(SIZE_COLS))
    col = area_column(df.columns) if df is not None else None
    if col is not None and rule.unit_text != size_unit(col):
        return None          # bounds typed in another unit than the table's size column: nothing classified
    rows = _frame_id_values(df, col) if col is not None else None
    if rows is None:
        return None
    fovs, tps, nids, areas = rows
    sel = (fovs == fov) & (tps == tp)
    present = {int(nid) for nid in _np.unique(_np.asarray(mask_arr)) if int(nid) > 0}
    out: dict[int, int] = {}
    for nid, k in zip(nids[sel], classify(areas[sel], rule)):
        if nid is None or nid not in present or k == UNCLASSIFIED:
            continue
        out[int(nid)] = int(k)
    return out


def review_build_mfi_map(
    ctx, mask_arr, well: str, fov: str, tp: str, channel=None,
) -> dict[int, float]:
    """Build ``{nid: mean fluorescence intensity}`` for cells in the displayed
    FOV/timepoint.

    MFI is the per-cell ``{channel}_mean_intensity`` CSV column for the displayed
    image channel (``active_image_channel`` unless ``channel`` overrides it).
    Returns an empty map when the channel carries no intensity column (e.g. the
    nuc+seg overlay or a ratio pseudo-channel), so callers can silently skip the
    readout. Only nuclei actually present in ``mask_arr`` are reported.
    """
    col = mfi_column(ctx, channel)
    if not col:
        return {}
    rows = _mfi_rows(ctx, well, col)
    if rows is None:
        return {}
    fovs, tps, nids, vals = rows
    sel = (fovs == fov) & (tps == tp)
    if not sel.any():
        return {}
    present = {int(nid) for nid in _np.unique(_np.asarray(mask_arr)) if int(nid) > 0}
    out: dict[int, float] = {}
    for nid, v in zip(nids[sel], vals[sel]):
        if nid is None or (present and nid not in present):
            continue
        if _np.isfinite(v):
            out[int(nid)] = float(v)
    return out


def _binary_gate_columns(ctx, channel=None):
    """Return ``(val_col, threshold)`` for the Segmentation binary mask.

    Keyed to the **displayed image channel** (``active_image_channel``) — the
    channel the Segmentation tab is actually showing — so "Binary (> ON
    threshold)" binarises the channel you're viewing. The global plotting
    channel (``active_val_col`` / the active-channel threshold) can differ and
    would otherwise pull the wrong channel. Falls back to the plotting column
    when no image channel is set (e.g. the nuc+seg overlay).

    ``channel`` overrides the channel whose value-column + per-channel ON cutoff
    are used — the Image Table passes the *cell's* channel so each cell honours
    its own Sample-Definitions threshold rather than whatever the Segmentation
    tab last displayed. Which cutoff applies follows the column: an
    ``smfish_count`` readout is cut against the spot tally, not a brightness.
    """
    from review.domain.cutoffs import on_cutoff_for_column
    if channel is not None:
        img_chan = str(channel).strip().lower()
    else:
        img_chan = str(ctx.state.channel.active_image_channel or "").strip()
    if img_chan:
        col = f"{img_chan}_{ctx.state.channel.active_metric}"
        return (col, on_cutoff_for_column(ctx, col, channel=img_chan))
    val_col = ctx.state.channel.active_val_col
    return (val_col, on_cutoff_for_column(ctx, val_col))


def review_build_threshold_map(
    ctx, mask_arr, well: str, fov: str, tp: str, channel=None,
) -> dict[int, bool] | None:
    """Build {nid: above_threshold} for cells in the displayed FOV/timepoint.

    Mirrors the bar plot's gating logic: a cell is "above threshold" only when it
    passes (a) cell-area gating, (b) every fluorescence gate, and (c)
    ``row[val_col] > thresh_frac_on``. The value column + ON threshold are taken
    from the **displayed image channel** (``active_image_channel``) — the channel
    the Segmentation tab is actually showing — not the global plotting channel
    (``active_val_col``), which can differ and would otherwise binarise the
    wrong channel.

    Returns ``None`` when the threshold could not be evaluated for this frame at
    all: no rows for the well, no resolvable row keys, or rows that do not cover
    the displayed ``(fov, tp)``. That is a different fact from an all-``False``
    map, and it used to be reported as one — every renderer paints an all-``False``
    map as a black silhouette, which is also the correct picture for a field where
    genuinely nothing passed. So a well whose CSV simply does not reach this field
    drew the same cell as a measured, empty one, and nothing anywhere said which
    had happened. ``None`` lets the caller label it instead; the all-``False``
    dict now means only what it says, that the cells were measured and none
    passed.
    """
    from review.domain.cutoffs import get_all_fluor_gates
    center = _np.asarray(mask_arr)
    fluor_gates = get_all_fluor_gates(ctx)
    # Gate against the channel being viewed on the Segmentation tab, not the
    # global plotting channel — see _binary_gate_columns.
    val_col, threshold = _binary_gate_columns(ctx, channel)
    ratios = ctx.state.channel.ratio_index
    above_by_nid: dict[int, bool] = {
        int(nid): False for nid in _np.unique(center) if int(nid) > 0
    }
    from review.data.narrow_rows import value_inputs
    inputs = value_inputs(val_col, ratios)
    want = None if inputs is None else inputs | {"area_px"} | {
        f"{chan}_mean_intensity" for chan in active_fluor_gates(fluor_gates)}
    sub, sub_keys = _frame_rows(ctx, well, fov, tp, want)
    if sub is None:
        _logger.info(
            "[binary-mask] well=%s fov=%s tp=%s | no rows for this well — the "
            "threshold cannot be evaluated, reporting unmeasured", well, fov, tp,
        )
        return None
    if sub.empty:
        _logger.info(
            "[binary-mask] well=%s fov=%s tp=%s | the well has rows, none "
            "covering this field — the threshold cannot be evaluated, reporting "
            "unmeasured", well, fov, tp,
        )
        return None

    mask = df_included_mask(sub).to_numpy(copy=True)
    n_incl_qc = int(mask.sum())
    if "area_px" in sub.columns:
        area = pd.to_numeric(sub["area_px"], errors="coerce").to_numpy()
        with np.errstate(invalid="ignore"):
            mask &= np.isfinite(area)
    n_after_area = int(mask.sum())
    missing_fluor_col = None
    for chan, gate in active_fluor_gates(fluor_gates).items():
        col = f"{chan}_mean_intensity"
        if col not in sub.columns:
            missing_fluor_col = col
            mask[:] = False
            break
        v = pd.to_numeric(sub[col], errors="coerce").to_numpy()
        mask &= np.isfinite(v) & (v > gate)
    n_after_fluor = int(mask.sum())
    val = resolve_value_series(sub, val_col, ratios).to_numpy()
    mask &= np.isfinite(val) & (val > threshold)
    n_above = int(mask.sum())

    for k, ok in zip(sub_keys, mask):
        nid = _safe_int_or_none(k[2])
        if nid is not None and nid in above_by_nid:
            above_by_nid[nid] = bool(ok)

    # Diagnostic: the gating math is unit-tested correct, so when the binary
    # mask highlights the "wrong" cells the cause is in the inputs — the
    # resolved value column, the threshold, the QC verdict, or a missing gate
    # column. One concise line per build surfaces all of them so the cause is
    # visible in the log without a debugger.
    try:
        finite_vals = val[_np.isfinite(val)]
        vmin = float(finite_vals.min()) if finite_vals.size else float("nan")
        vmax = float(finite_vals.max()) if finite_vals.size else float("nan")
        _logger.info(
            "[binary-mask] well=%s fov=%s tp=%s | val_col=%r thresh=%.4g | "
            "mask_cells=%d matched_rows=%d incl+qc=%d after_area=%d "
            "after_fluor=%d above=%d | val_range=[%.4g,%.4g] qc_col=%s "
            "fluor_gates=%s%s",
            well, fov, tp, val_col, threshold,
            len(above_by_nid), len(sub), n_incl_qc, n_after_area,
            n_after_fluor, n_above, vmin, vmax,
            ("QC_Pass" in sub.columns),
            {k: round(float(g), 4) for k, g in fluor_gates.items()},
            f" MISSING_FLUOR_COL={missing_fluor_col}" if missing_fluor_col else "",
        )
    except Exception:  # diagnostics must never break rendering
        _logger.debug("[binary-mask] diagnostic log failed", exc_info=True)
    return above_by_nid


# The projection of those overrides onto the row cache is NOT here: it is
# ``review.data.curation.apply_curation_to_cache``. It moved to the data
# layer to be registered beside the QC and crop projectors, so a well the row
# cache drops and reloads comes back curated instead of silently uncurated. This
# module still owns the *reads* of the override map that the tab itself does.


def review_row_keys(ctx, row: dict) -> tuple[str, str, str]:
    def _pick(*names: str) -> object:
        for name in names:
            if name in row:
                return row.get(name, "")
        lowered = {str(k).lower(): v for k, v in row.items()}
        for name in names:
            key = name.lower()
            if key in lowered:
                return lowered[key]
        return ""
    return (
        review_norm_fov(_pick("fov", "FOV")),
        norm_timepoint(ctx, _pick("timepoint", "tp", "time", "time_h", "timepoint_hours")),
        review_norm_fov(_pick("nucleus_id", "nucleus id", "nucleusId", "nucleusID")),
    )


# Timepoint ordering is shared app-wide — see util.timepoint.sort_key. The old
# local copy returned 0/1 where the shared one returns False/True; those sort
# identically, so the ordering is unchanged.
from util.timepoint import sort_key as _review_tp_sort_key


def review_collect_timepoints(ctx, fov: str) -> list:
    """Sorted list of timepoints available for ``fov`` (fluor + pipeline).

    A8 D4: ctx-native — the preview ref map + pipeline info read off typed
    ``ctx.state`` and normalisation uses the pure ``review_norm_fov`` /
    ``norm_timepoint`` leaves.
    """
    def _norm(f):
        return review_norm_fov(f)
    tp_values = sorted(
        {
            norm_timepoint(ctx, tp)
            for (f, tp) in ctx.state.preview.fluor.keys()
            if _norm(f) == fov and norm_timepoint(ctx, tp)
        },
        key=_review_tp_sort_key,
    )
    pipeline_tp_values = sorted(
        {
            norm_timepoint(ctx, tp)
            for tp in (ctx.state.dataset.pipeline_info or {}).get("available_timepoints", [])
            if norm_timepoint(ctx, tp)
        },
        key=_review_tp_sort_key,
    )
    if pipeline_tp_values:
        tp_values = sorted(set(tp_values) | set(pipeline_tp_values), key=_review_tp_sort_key)
    return tp_values


def review_load_rows(ctx, label: str) -> list[dict]:
    """Materialize the cached DataFrame for ``label`` as a list of row dicts.

    Used by the Review CSV table widget and the Review Image overlay
    builders. Mutations to returned dicts are local — write back to the
    canonical store via ``_apply_review_overrides_to_cache`` (which
    updates the cached DataFrame's ``Included`` column directly).

    A8 E4-review: ctx-native — row materialisation goes through the shared
    ``data_loading.get_rows`` service.
    """
    try:
        df = get_rows(ctx, label)
    except Exception:
        return []
    if df is None or df.empty:
        return []
    return df.to_dict("records")


#: Column spellings the Review CSV has to tolerate, in preference order. The
#: table is fed from whatever the pipeline wrote, and older outputs used the
#: shorter timepoint names.
_FOV_COLS = ("fov", "FOV")
_TP_COLS = ("timepoint", "tp", "time")


def _first_col(df: pd.DataFrame, names: tuple[str, ...]) -> str | None:
    return next((c for c in names if c in df.columns), None)


def _note_unreadable(unreadable: list[str] | None, label: str) -> None:
    """Record *label* among the wells whose rows would not read, once, when the caller asked to hear."""
    if unreadable is not None and label not in unreadable:
        unreadable.append(label)


def unreadable_note(wells: list[str], rows_shown: bool = True) -> str:
    """The clause the Review CSV's message ends with when some selected wells' rows would not read; ``""`` when
    every well read. With *rows_shown* the table's rows and counts are from the other wells, and it says so."""
    if not wells:
        return ""
    names = ", ".join(wells[:5]) + (f" (+{len(wells) - 5} more)" if len(wells) > 5 else "")
    if not rows_shown:
        return f" {len(wells)} selected well(s) could not be read ({names}); see the log for why."
    return (f" Not shown: {len(wells)} selected well(s) whose rows could not be read ({names}); "
            "the rows and counts above are from the other wells. See the log for why.")


def any_review_rows(ctx, labels, *, unreadable: list[str] | None = None) -> bool:
    """Whether any of *labels* has a non-empty cached frame.

    The question the Review CSV used to answer with ``if not rows:`` over a
    fully materialised pool. It only ever needed to know whether the pool would
    have been empty.

    *unreadable*, when given, collects the wells whose rows would not read — here
    and in :func:`review_filter_values` / :func:`review_pooled_rows` — so the table
    can say that its rows are from fewer wells than are selected, rather than
    showing them as if they were all of them.
    """
    for label in labels:
        try:
            df = get_rows(ctx, label)
        except Exception:
            swallowed(f"review rows for {label!r}")
            _note_unreadable(unreadable, label)
            continue
        if df is not None and not df.empty:
            return True
    return False


def review_filter_values(ctx, labels, *, unreadable: list[str] | None = None) -> tuple[list[str], list[str]]:
    """The FOV and timepoint values the Review CSV combos offer, for *labels*.

    Derived from each frame's **distinct** column values rather than from a
    pooled list of row dicts. A well has on the order of ten FOVs and a handful
    of timepoints however many cells it holds, so this is a per-well constant
    where the previous shape was one Python dict per cell across the whole
    selection — see :func:`review_pooled_rows`.

    Both values are normalised the same way the row filter and the cell-click
    navigation normalise them (``review_norm_fov`` / ``norm_timepoint``), which
    is what makes a combo entry selectable: the combo is non-editable, so a
    raw ``"1.0"`` item against a ``setCurrentText("1")`` click silently no-ops.
    """
    fovs: set[str] = set()
    tps: list[str] = []
    seen_tps: set[str] = set()
    for label in labels:
        try:
            df = get_rows(ctx, label)
        except Exception:
            swallowed(f"review rows for {label!r}")
            _note_unreadable(unreadable, label)
            continue
        if df is None or df.empty:
            continue
        fov_col = _first_col(df, _FOV_COLS)
        if fov_col is not None:
            for raw in pd.unique(df[fov_col]):
                norm = review_norm_fov(raw)
                if norm:
                    fovs.add(norm)
        tp_col = _first_col(df, _TP_COLS)
        if tp_col is not None:
            for raw in pd.unique(df[tp_col]):
                norm = norm_timepoint(ctx, str(raw).strip())
                if norm and norm not in seen_tps:
                    seen_tps.add(norm)
                    tps.append(norm)
    from util.fov import sort_key as _fov_sort_key

    return (sorted(fovs, key=_fov_sort_key),
            sorted(tps, key=_review_tp_sort_key))


def _match_mask(ctx, df: pd.DataFrame, fov_sel: str, tp_sel: str):
    """Boolean mask of *df*'s rows passing the FOV / timepoint filters.

    An empty selection matches everything, which is what the combos mean when
    they carry no value.
    """
    mask = pd.Series(True, index=df.index)
    if fov_sel:
        fov_col = _first_col(df, _FOV_COLS)
        if fov_col is None:
            return pd.Series(False, index=df.index)
        mask &= df[fov_col].map(review_norm_fov) == fov_sel
    if tp_sel:
        tp_col = _first_col(df, _TP_COLS)
        if tp_col is None:
            return pd.Series(False, index=df.index)
        mask &= df[tp_col].map(lambda v: norm_timepoint(ctx, str(v).strip())) == tp_sel
    return mask


def review_pooled_rows(ctx, labels, *, fov_sel: str = "", tp_sel: str = "",
                       limit: int | None = None,
                       unreadable: list[str] | None = None) -> tuple[list[dict], int]:
    """Matching rows for *labels* as dicts, materialising at most *limit* of them.

    Returns ``(rows, n_matched)`` — ``n_matched`` is the true total, counted
    vectorised, so a caller can report an honest "showing N of M" without
    holding M of anything.

    **The limit is the point.** The Review CSV table is an inspection aid for
    one FOV/timepoint and caps itself at a few thousand rows, but it used to
    reach that cap by first building one Python dict per cell for every
    selected well and then slicing. Measured on a 24-well plate of 28,800 rows
    and 40 columns, that pooled list costs ~200 MB resident — about 7 KB per
    row — and it scales with the plate, so a full plate of several hundred
    thousand cells reaches several gigabytes before the cap is consulted. The
    controller's own comment already described the unbounded build as "the OOM
    that SIGKILLs the app"; the cap it added protected the ``QTableWidget``
    below it and not the list above it.

    Filtering happens on the frame, so an unmatched well contributes nothing at
    all rather than contributing every row it has.
    """
    rows: list[dict] = []
    matched = 0
    for label in labels:
        try:
            df = get_rows(ctx, label)
        except Exception:
            swallowed(f"review rows for {label!r}")
            _note_unreadable(unreadable, label)
            continue
        if df is None or df.empty:
            continue
        sub = df[_match_mask(ctx, df, fov_sel, tp_sel)]
        matched += len(sub)
        if limit is not None and len(rows) >= limit:
            continue          # keep counting; stop materialising
        if limit is not None:
            sub = sub.head(limit - len(rows))
        rows.extend(sub.to_dict("records"))
    return rows, matched


def review_effective_included(ctx, label: str, row: dict) -> str:
    """Effective Included value for a cached row.

    User overrides set via the Review Image tab take precedence over the
    gating-computed ``Included`` field stored on the cached row. Overrides
    are kept in a separate dict so they survive subsequent gating recomputes
    (which rewrite the canonical row['Included']).

    A8 E4-review: ctx-native — the (fov,tp,nid) key comes from the ctx
    ``review_row_keys`` leaf and the manual override map is the live
    ``ctx.runtime.review.included_overrides`` scratch.
    """
    fov, tp, nid = review_row_keys(ctx, row)
    val = None
    if fov and tp and nid:
        overrides = ctx.runtime.review.included_overrides or {}
        ovr = overrides.get((label, fov, tp, nid))
        if ovr is not None:
            val = ovr
    if val is None:
        val = _included_text(row.get("Included", "1"))
    # Compose every verdict layer the analysis applies (``df_included_mask``'s own roster, ``VERDICT_LAYERS``): a
    # cell any layer fails is excluded regardless of manual curation. Composing only QC and crop here left a cell a
    # scatter gate, the field, focus, border, excluded-field or FOV layer drops reading Included = 1 in the table
    # while the overlay beside it outlined it as excluded (cell population audit P8). An unreadable verdict keeps
    # the row, as the mask's does.
    for col in VERDICT_LAYERS:
        flag = row.get(col, 1)
        try:
            if int(float(str(flag).strip() or "1")) == 0:
                return "0"
        except (TypeError, ValueError):
            pass
    return val


def _included_text(value) -> str:
    """A row's own ``Included`` as the table writes it: ``"1"`` or ``"0"``. Missing or unreadable is ``"0"``, as
    ``df_included_mask`` reads it (``fillna(0)``) — the table must not keep a cell the analysis drops."""
    try:
        number = float(str(value).strip())
    except (TypeError, ValueError):
        return "0"
    return "1" if number == 1 else "0"


def collect_region_delete_targets(
    ctx, region, *, wells, fovs, tps, skip=None,
):
    """Resolve which cells a drawn rectangle deletes across a scope of frames.

    ``region`` is a ``(row0, col0, row1, col1)`` rectangle in source-mask pixels
    — the same normalised tuple :func:`review.features.crop.region.normalize_region`
    produces. ``wells`` / ``fovs`` / ``tps`` are the concrete target sets (the
    caller has already resolved "the displayed one" into a value), and ``skip``
    is an optional ``(well, fov, tp)`` frame to leave out, used for the frame the
    box was actually drawn on: that one is deleted from its label mask instead,
    by any-pixel overlap rather than by centroid.

    Membership here is centroid-inside, shared with the crop layer via
    :func:`~review.features.crop.region.centroids_inside`. It is the only
    rule available off-screen — deciding overlap for a frame that is not
    displayed would mean decoding that frame's mask out of its ``_out.zip``,
    which is one decode per well × FOV × timepoint. Reading the centroid columns
    the CSV already carries makes a plate-wide apply a pandas pass instead.

    Fail-closed: a cell whose centroid is missing or NaN is never a target, and a
    well whose CSV carries no ``shape_centroid_*`` columns at all contributes
    nothing and is named in the returned stats so the caller can say so out loud.

    Returns ``(targets, stats)`` where ``targets`` is a list of canonical
    ``(well, fov, tp, nid)`` keys — built through
    :func:`~domain.image_identity.cell_keys_for_dataframe`, so they
    match the ``included_overrides`` map and ``cell_overrides.json`` exactly —
    and ``stats`` is a dict with ``frames`` (distinct frames contributing at
    least one target), ``wells`` (likewise for wells), ``scanned_wells``,
    ``no_centroid_wells`` and ``unreadable_wells``.
    """
    from domain.image_identity import cell_keys_for_dataframe

    targets: list[tuple[str, str, str, str]] = []
    stats = {
        "frames": 0,
        "wells": 0,
        "scanned_wells": 0,
        "no_centroid_wells": [],
        "unreadable_wells": [],
        "unknown_wells": [],
    }
    if region is None or not wells:
        return targets, stats

    want_fovs = {str(f) for f in (fovs or ())}
    want_tps = {str(t) for t in (tps or ())}
    if not want_fovs or not want_tps:
        return targets, stats

    frames: set[tuple[str, str, str]] = set()
    hit_wells: set[str] = set()
    for well in wells:
        if well not in ctx.state.dataset.well_paths:
            # An armed scope can outlive the wells it named (a scope carried
            # from a hand-typed selection, a well removed from the folder).
            # Record it so the caller can say so instead of quietly deleting
            # from fewer wells than the button advertises.
            stats["unknown_wells"].append(well)
            continue
        stats["scanned_wells"] += 1
        try:
            df = get_rows(ctx, well)
        except Exception:
            _logger.warning(
                "Region delete: could not read rows for well %r", well, exc_info=True,
            )
            stats["unreadable_wells"].append(well)
            continue
        if df is None or df.empty:
            continue
        if not has_centroid_columns(df):
            stats["no_centroid_wells"].append(well)
            continue
        # Slice to the cells inside the box *before* building keys. Key
        # construction is the dominant cost of this whole path — a plate-wide
        # scope over 288k rows spends ~1.6s of its 1.7s here — and the box
        # normally holds a small fraction of the plate, so narrowing first is
        # the difference between a stutter and a multi-second freeze.
        inside = df.loc[centroids_inside(df, region)]
        if inside.empty:
            continue
        for key in cell_keys_for_dataframe(inside, default_well=well):
            if key.fov not in want_fovs or key.tp not in want_tps:
                continue
            if not (key.fov and key.tp and key.nid):
                continue
            # The well is the dataset's own label, uncanonicalised — see the
            # note in ``callbacks.override_key``; every reader keys off it.
            frame = (well, key.fov, key.tp)
            if skip is not None and frame == tuple(skip):
                continue
            targets.append((well, key.fov, key.tp, key.nid))
            frames.add(frame)
            hit_wells.add(well)

    stats["frames"] = len(frames)
    stats["wells"] = len(hit_wells)
    return targets, stats


def review_norm_fov(v: object) -> str:
    """The review side's name for the shared numeric-token normaliser.

    FOV tokens reach the viewer from filenames, CSV columns and combo text, so
    ``1``, ``01`` and ``1.0`` all denote the same field of view and have to
    collapse to one key before anything compares them. That collapsing rule is
    :func:`review.data.image_resolver.normalize_numeric_token`; this name
    is kept because the image-table and review-image call sites are written
    against it.
    """
    return normalize_numeric_token(v)
