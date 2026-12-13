"""Playground tab — off-GUI-thread compute (reference fields + live StarDist).

The ``empty_well`` / ``basic`` correction modes need a per-channel field built
from a reference well's frames. ``build_reference_fields`` is the pure (IO-only,
no Qt) compute — it loads that well's RAW frames through the shared data-layer
loaders (``data/frame_load.py``, ``data/image_discovery.py``) and calls the pipeline's
estimators (``estimate_background_field`` / ``estimate_basic_flatfield``), so the
math matches a batch run.

Both requests run on a daemon thread and marshal their result back through
``core.worker_bridge.run_off_thread`` — the shared one-shot queued-signal bridge
(a worker thread has no Qt event loop, so this is the only way a result reaches
the GUI).

The segmentation itself lives in ``services.frame_preview``, not here, because
the Playground is a *removable* feature and no other pane may import it: the
session's single loaded StarDist model has to outlive any one tab, and a model
that costs 10-30 s and 1-2 GB to load must never be loaded twice.
"""

from __future__ import annotations

import numpy as np

from core.worker_bridge import WorkerBridge, run_off_thread

# Re-exported so this module stays the Playground's single worker entry point.
_ReferenceBridge = WorkerBridge
_SegmentationBridge = WorkerBridge


def build_reference_fields(ctx, well: str, chan_lower: str, *,
                           flatfield_mode: str, background_method: str,
                           max_samples: int = 30, report=None):
    """Estimate ``(ff_field, bg_field)`` from *well*'s raw frames for a channel.

    ``ff_field`` is the mean-1 illumination field (for ``basic``, or B/mean(B)
    for the combined empty-well case); ``bg_field`` is the un-normalized additive
    background (for ``empty_well`` background). Either is None when the chosen
    modes don't need it. Returns ``(None, None)`` when no frames are found.

    ``report(done, total)`` — when given — is called once per frame decoded,
    which is where nearly all of the wall-clock goes. It is a plain callable, so
    this stays a pure compute function with no idea a progress bar exists.
    """
    from pipeline.background import estimate_background_field
    from pipeline.flatfield import estimate_basic_flatfield, normalize_flatfield
    from review.data.frame_load import load_well_channel, reference_array

    # The data layer's loader, not the Image Table's wrapper around it. The
    # wrapper only binds that tab's pass-scoped ``scan_misses``, which this
    # worker has no business writing -- and reaching for it made the Playground
    # unopenable in a build with the Image Table profiled out.
    refs = load_well_channel(ctx, {}, well, chan_lower, use_tophat=False)
    sample = list(refs.items())[:max_samples]
    # The reference well's frames are read as the run reads them, and the run reads them two ways: a background built from a
    # blank, and the combined empty-well flat-field, take the blank's read; a ``basic`` flat-field is estimated from the
    # plate's own frames, which under best focus each take their own plane (``frame_load.reference_array``). Each purpose
    # gets the frames it would get in the run, so a fixed reading is decoded once per purpose that needs it.
    purposes = []
    if background_method == "empty_well" or flatfield_mode == "empty_well":
        purposes.append(True)
    if flatfield_mode == "basic":
        purposes.append(False)
    ff_field = None
    bg_field = None
    if not purposes:
        return ff_field, bg_field
    total = len(sample) * len(purposes)
    done = 0
    frames_by_blank: dict[bool, list] = {}
    for blank in purposes:
        frames_by_blank[blank] = frames = []
        for (fov, tp), ref in sample:
            try:
                arr = reference_array(ctx, ref, well=well, chan_lower=chan_lower, fov=fov, tp=tp, blank=blank)
            except Exception:
                arr = None
            if arr is not None:
                frames.append(np.asarray(arr, dtype=np.float32))
            done += 1
            if report is not None:
                # Counted per frame ATTEMPTED, not per frame kept: a bar that stalls
                # on unreadable files would read as a hang.
                report(done, total)

    blank_frames = frames_by_blank.get(True, [])
    if blank_frames:
        bg_field = estimate_background_field(blank_frames)
    if flatfield_mode == "basic":
        own_frames = frames_by_blank[False]
        ff_field = estimate_basic_flatfield(own_frames) if own_frames else None
    elif flatfield_mode == "empty_well" and bg_field is not None:
        # Combined empty-well: the flat-field is B/mean(B).
        ff_field = normalize_flatfield(bg_field)
    return ff_field, bg_field


def request_reference_fields(ctx, well: str, chan_lower: str, *,
                             flatfield_mode: str, background_method: str,
                             on_done, on_failed=None, on_progress=None,
                             max_samples: int = 30):
    """Build reference fields on a daemon thread; call ``on_done(well,
    chan_lower, ff_field, bg_field)`` on the GUI thread when finished. Returns
    the bridge (keep a reference alive for the duration).

    With ``on_progress(done, total)`` the sampling reports frame-by-frame, on
    the GUI thread, through the bridge's queued signal.
    """
    def _compute(reporter=None):
        ff, bg = build_reference_fields(
            ctx, well, chan_lower, flatfield_mode=flatfield_mode,
            background_method=background_method, max_samples=max_samples,
            report=None if reporter is None else reporter.progress)
        return (well, chan_lower, ff, bg)

    return run_off_thread(_compute,
                          on_done=lambda payload: on_done(*payload),
                          on_failed=on_failed, on_progress=on_progress)


# ── live StarDist preview ────────────────────────────────────────────────────

def stardist_labels_for_frame(arr, *, prob_thresh=None, nms_thresh=None,
                              tile_px: int = 0, on_stage=None):
    """Segment one displayed frame and return its int32 label image.

    A thin delegate to ``services.frame_preview.segment_frame``, which holds the
    session's model and runs the pipeline's own ``segment_nuclei``. Kept as a
    name here because this is the Playground's worker seam.
    """
    from services.frame_preview import segment_frame
    return segment_frame(arr, prob_thresh=prob_thresh, nms_thresh=nms_thresh,
                         tile_px=tile_px, on_stage=on_stage)


def _missing_stardist_deps() -> list[str]:
    """Which of StarDist's imports are absent, without importing any of them."""
    from services.frame_preview import missing_stardist_deps
    return missing_stardist_deps()


def request_stardist_labels(arr, *, prob_thresh=None, nms_thresh=None,
                            tile_px: int = 0, on_done, on_failed=None,
                            on_stage=None):
    """Segment *arr* on a daemon thread; call ``on_done(labels)`` on the GUI
    thread when finished. Returns the bridge (keep a reference alive).

    ``on_stage(name)`` hears the phase names — the model load is the 10-30 s
    one and only happens once a session, so it is worth distinguishing from the
    segmentation that follows it.
    """
    # Resolved through the module global, not captured at import, so a test (or
    # a future caller) monkeypatching ``stardist_labels_for_frame`` is honoured.
    def _compute(reporter=None):
        return stardist_labels_for_frame(
            arr, prob_thresh=prob_thresh, nms_thresh=nms_thresh,
            tile_px=tile_px,
            on_stage=None if reporter is None else reporter.stage)

    return run_off_thread(_compute, on_done=on_done, on_failed=on_failed,
                          on_stage=on_stage)


# ── threshold sweep ──────────────────────────────────────────────────────────

def threshold_sweep_for_frame(arr, thresholds, *, nms_thresh=None,
                              on_progress=None, should_stop=None):
    """Nucleus count at each threshold — a delegate to
    :func:`services.frame_preview.sweep_frame`, which holds the session's model.

    A name here for the same reason ``stardist_labels_for_frame`` has one: this
    module is the Playground's worker seam, and a test monkeypatching the sweep
    patches it here rather than reaching into ``services``.
    """
    from services.frame_preview import sweep_frame
    return sweep_frame(arr, thresholds, nms_thresh=nms_thresh,
                       on_progress=on_progress, should_stop=should_stop)


def request_threshold_sweep(arr, thresholds, *, nms_thresh=None, on_done,
                            on_failed=None, on_progress=None,
                            should_stop=None):
    """Sweep *arr* on a daemon thread; call ``on_done(counts)`` on the GUI
    thread. Returns the bridge (keep a reference alive).

    The sweep is *M* segmentations rather than one, so it is the longest thing
    the Playground can start — which is why ``should_stop`` reaches all the way
    down to the loop and why a stopped sweep returns the counts it had. A
    partial curve the user asked to stop is evidence; discarding it would spend
    their wait for nothing.
    """
    # Resolved through the module global so a test patching
    # ``threshold_sweep_for_frame`` is honoured, matching
    # ``request_stardist_labels`` above.
    def _compute(reporter=None):
        return threshold_sweep_for_frame(
            arr, thresholds, nms_thresh=nms_thresh,
            on_progress=None if reporter is None else reporter.progress,
            should_stop=should_stop)

    return run_off_thread(_compute, on_done=on_done, on_failed=on_failed,
                          on_progress=on_progress)
