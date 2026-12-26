"""Playground tab — controller (logic, event handlers, no Qt-app import).

Drives the single-frame correction testbed: populate the well/channel/timepoint/
fov selectors (reusing the Image Table option helpers), load the chosen RAW frame
and its precomputed segmentation mask (reusing the Image Table loaders), apply the
chosen correction via the shared ``process_microscopy.correct_single_frame``
(identical code path to the batch pipeline), and render through the Playground
renderer. Reference-well methods (empty_well / basic) build their per-channel
field on a worker thread.

Widget reads are all guarded (``getattr``) so the controller can be driven purely
through ``ctx.state.playground`` in headless tests.
"""

from __future__ import annotations

from review.features.image_browser.playground._lut_slider import sync_lut_slider
import logging
from pathlib import Path
from typing import NamedTuple

import numpy as np

import process_microscopy as pm
# The dataset's option lists and the frame loader are the data layer's, not the
# Image Table's. Playground used to import them out of that tab, so a build
# without the Image Table had no Playground either.
from review.data.dataset_dims import (
    channel_options as _channel_options,
    fov_options as _fov_options,
    timepoint_options as _timepoint_options,
    well_options as _well_options,
)
from review.data.frame_load import (
    load_frame_array as _load_array,
    load_mask_array as _load_mask_array,
)
from review.features.image_browser.playground.renderer import (
    build_playground_rgb, render_playground_display, show_canvas_message,
)
# The sweep reaches its worker and its window through the *modules* rather than
# through names bound at import. Both are patched by the tests that drive the
# real button — the point of those tests being that nothing between the press
# and the boundary is stubbed — and a name bound here would capture the
# original and walk straight past the patch. Module scope either way: neither
# pulls a heavy dependency (matplotlib is imported inside
# ``show_threshold_curve``, TensorFlow inside the service the worker calls), so
# deferring them would be a cycle-workaround spelling for no cycle.
from review.features.image_browser.playground import (
    focus_curve_view as _focus_view,
    sweep_curve_view as _sweep_view,
    worker as _worker,
)
from review.features.image_browser.playground.worker import (
    request_reference_fields, request_stardist_labels,
)
from review.features.image_browser.playground import (
    nanowell_compute as _nanowell_compute,
    nanowell_view as _nanowell_view,
)
from pipeline.background import DEFAULT_BACKGROUND_METHOD
from pipeline.io import load_2d_gray, load_2d_reduced
from pipeline.zstack import ZSpec, plane_number
from review.domain.z_view import ZRead, is_look_only, ragged_text
from review.features.image_browser.playground import zbar_view as _zbar
from review.features.image_browser.playground import _side_views as _side


def _st(ctx):
    return ctx.state.playground


def _dataset_pixel_size_um(ctx) -> float | None:
    """The open dataset's XY pixel size in micrometres, in the order a run states it (``dataset_dims.stated_pixel_size_um``):
    the one the run was given, else the acquisition record's, else ``None``."""
    from review.data.dataset_dims import stated_pixel_size_um
    from review.domain.acquisition_time import read_acquisition_record

    dataset = ctx.state.dataset
    data_dir = getattr(dataset, "data_dir", None)
    return stated_pixel_size_um((getattr(dataset, "pipeline_info", None) or {}).get("z"),
                                read_acquisition_record(data_dir)[0] if data_dir is not None else None)


def settle_default_radius(ctx) -> None:
    """Give the Radius box the radius a run with a blank one would use, until the user types one, so the preview matches a
    default run. When the dataset was run with the method the dock is on, that is the radius the run used (the sidecar's
    ``background_radius`` block, the segmentation channel's); otherwise the rule a run applies
    (``pipeline.background.default_background_radius``) with the dataset's pixel size. Called when the dock is built, when a
    dataset is loaded and when the method changes."""
    from pipeline.background import default_background_radius

    st = _st(ctx)
    if st.radius_typed:
        return
    block = (getattr(ctx.state.dataset, "pipeline_info", None) or {}).get("background_radius")
    used = (block.get("nir") or {}).get("radius_px") if isinstance(block, dict) and block.get("method") == st.background_method else None
    if isinstance(used, int) and not isinstance(used, bool) and used > 0:
        st.radius = used
    else:
        st.radius = default_background_radius(st.background_method, _dataset_pixel_size_um(ctx))[0]


def settle_opening_correction(ctx) -> None:
    """The correction the page opens on: the background method a run uses when none is chosen, and that method's radius."""
    st = _st(ctx)
    if st.background_method == "none":
        st.background_method = DEFAULT_BACKGROUND_METHOD
    settle_default_radius(ctx)


def _is_real_channel(label: str) -> bool:
    """Exclude the virtual NUC+SEG overlay and ratio channels — the Playground
    corrects real single-channel frames only."""
    return bool(label) and label != "NUC+SEG" and "/" not in label


# ── dropdown population ──────────────────────────────────────────────────────

def frame_options(ctx) -> dict[str, list[str]]:
    """What the three frame selectors offer for the loaded dataset, by their spec ids."""
    return {"channel": [c for c in _channel_options(ctx) if _is_real_channel(c)],
            "timepoint": _timepoint_options(ctx), "fov": _fov_options(ctx)}


def playground_repopulate_dropdowns(ctx) -> None:
    """Refresh the frame selectors from the loaded dataset (idempotent).

    The well is *not* a combo here — it is driven by the ever-present sidebar
    plate (single-well on this tab); see :func:`playground_sync_selected_well`.
    """
    st = ctx.state.playground
    wells = _well_options(ctx)
    options = frame_options(ctx)
    st.well = st.well or (wells[0] if wells else None)
    for name, offered in options.items():
        setattr(st, name, getattr(st, name) or (offered[0] if offered else None))
    binder = ctx.widgets.get_or_none("_playground_binder")
    if binder is not None:
        binder.store.frame_options = options
        binder.refresh()


# ── sidebar-plate well selection (single-well tab) ───────────────────────────

def playground_first_selected_well(ctx):
    """Lowest-plate-rank well in the current sidebar selection (``None`` if the
    selection is empty). The Playground is single-well, so on entry from a
    multi-well tab this picks a stable, well-ordered representative."""
    from domain.selections_format import well_rank
    wells = [w for w in ctx.state.selection.selected_wells
             if w in ctx.state.dataset.well_paths]
    return min(wells, key=well_rank) if wells else None


def playground_sync_selected_well(ctx) -> None:
    """Adopt the sidebar plate's selected well as the frame's well and re-render.

    Wired as the Playground's ``on_selection_changed`` hook, so a click on the
    ever-present sidebar plate drives the rendered frame. No-op (keeps the
    current frame) when nothing is selected or the well is unchanged."""
    tok = playground_first_selected_well(ctx)
    st = _st(ctx)
    if tok is None or tok == st.well:
        return
    st.well = tok
    playground_on_change(ctx)


def opening_well(ctx) -> str | None:
    """The well the page works on when it is opened: the plate's selection, else the well it was on (the first, at first)."""
    return playground_first_selected_well(ctx) or _st(ctx).well


def playground_activate(ctx) -> None:
    """Refresh the frame selectors, then reconcile the sidebar plate with the
    frame's single well and render. Called when the Playground sub-tab becomes
    active; mirrors smFISH's collapse-to-one-well activation so exactly one well
    is lit on the plate and it matches what's rendered."""
    playground_repopulate_dropdowns(ctx)
    keep = opening_well(ctx)
    sel = ctx.state.selection
    if keep is not None and sel.selected_wells != {keep}:
        from review.core.selection_controller import set_selected_wells
        set_selected_wells(ctx, {keep}, commit=False)
    _st(ctx).well = keep
    playground_on_change(ctx)


# ── widgets → state ──────────────────────────────────────────────────────────

def refresh_controls(ctx) -> None:
    """Re-read every spec control of the page from the state (``ui.controls.binding.Binder``)."""
    binder = ctx.widgets.get_or_none("_playground_binder")
    if binder is not None:
        binder.refresh()


def _read_widgets_into_state(ctx) -> None:
    """Pull the one hand-built control's value into state: the colormap picker. Every other control is a spec that
    writes the state as it is changed (``controls.py``), so headless tests can set ``ctx.state.playground`` fields
    directly."""
    st = _st(ctx)
    lut = getattr(ctx.window, "_playground_cmap_cb", None)
    if lut is not None and hasattr(lut, "lut"):
        name = lut.lut()
        st.cmap_name = (name + "_r") if (hasattr(lut, "isReversed") and lut.isReversed()) else name


def apply_seg_texts(st) -> None:
    """Turn the two StarDist threshold entries (as typed, ``seg_prob_text`` / ``seg_nms_text``) into state.

    Blank / ``auto`` means the pretrained model's own default — the same rule the
    CLI and the Analyze form use, applied by the same
    ``pipeline.stardist.parse_threshold``. An out-of-range entry is *reported*,
    not quietly treated as blank: silently segmenting with a different threshold
    than the one on screen is the substitution this codebase keeps banning.
    """
    from pipeline.stardist import parse_threshold
    errors: list[str] = []
    for text, field, label in (
        (st.seg_prob_text, "seg_prob_thresh", "Probability"),
        (st.seg_nms_text, "seg_nms_thresh", "Overlap (NMS)"),
    ):
        try:
            setattr(st, field, parse_threshold(text))
        except ValueError:
            setattr(st, field, None)
            errors.append(label)
    st.seg_param_error = (
        f"{' and '.join(errors)} must be between 0 and 1 — using the model's "
        f"default instead" if errors else "")


# ── LUT ──────────────────────────────────────────────────────────────────────

def _resolve_lut(ctx, arr):
    """Parse the playground LUT min/max entries ('auto'/blank/number); fall back to
    the array's min/max. Mirrors review_image_resolve_lut."""
    st = _st(ctx)

    def _num(text, fallback):
        txt = str(text or "").strip().lower()
        if not txt or txt == "auto":
            return fallback
        try:
            return float(txt)
        except ValueError:
            return fallback
    a = np.asarray(arr, dtype=np.float32)
    lo = _num(st.lut_min_text, float(a.min()) if a.size else 0.0)
    hi = _num(st.lut_max_text, float(a.max()) if a.size else 1.0)
    if hi <= lo:
        hi = lo + 1.0
    # NB: do NOT write the computed range back over an "auto" entry. Keeping
    # "auto" live means every correction-parameter change re-derives the window
    # from the current frame, so subtle changes (e.g. robust_mesh tile/sigma)
    # are reflected on screen instead of being masked by a stale, locked LUT.
    return lo, hi


def _set_status(win, text: str) -> None:
    from review.core.ui_helpers import set_widget_text
    set_widget_text(win, "_playground_status", text)


def _set_count(win, text: str) -> None:
    from review.core.ui_helpers import set_widget_text
    set_widget_text(win, "_playground_count", text)


def _set_frame_status(ctx, text: str) -> None:
    """Write the read-out from ``playground_on_change``, sweep line included.

    Every exit from that fan-out comes through here, which is the whole point.
    Three of its four exits are early returns that never reach
    :func:`_status_text` at all — no frame, no background well chosen, a
    reference field still building — and the sweep's own sentence was lost on
    all four: it was written with :func:`_set_status` and then this fan-out
    ran and overwrote it. Measured on the real widget, a completed sweep left
    the read-out saying "No raw image for the selected frame." while its
    dialog stood open full of curve.

    Only the sweep's lines are appended here. ``_describe_segmentation`` stays
    inside ``_status_text`` and so is still dropped by those three early
    returns — the same defect, one control over, and not this change's to make
    without measuring it.
    """
    _st(ctx).status_text = "\n".join([text, *_describe_sweep(ctx)]).strip()
    _set_status(ctx.window, _st(ctx).status_text)
    sync_lut_slider(ctx, _resolve_lut)    # the LUT's slider spans the frame just drawn (design tracker P3)


# ── the shared status-row progress bar ───────────────────────────────────────
#
# The same widget smFISH's Apply-to-All and the dataset load drive
# (``features/smfish/tab_view.py``), reached the same way, so the app reports
# every long job in one place instead of one per tab. All three helpers run on
# the GUI thread; the workers reach them only through the bridge's queued
# ``progress`` / ``stage`` signals.

def _show_progress(ctx, total: int) -> None:
    """Show the bar. ``total <= 0`` means indeterminate — for a job whose length
    is genuinely unknown, which is honest where a fake percentage is not."""
    bar = ctx.widgets.get_or_none("_progress_bar")
    if bar is None:
        return
    bar.setRange(0, max(0, int(total)))
    bar.setValue(0)
    bar.show()


def _step_progress(ctx, done: int, total: int) -> None:
    bar = ctx.widgets.get_or_none("_progress_bar")
    if bar is None:
        return
    if bar.maximum() != max(1, int(total)):
        bar.setRange(0, max(1, int(total)))
    bar.setValue(int(done))


def _hide_progress(ctx) -> None:
    """Called on **every** exit path, including failure. A bar left running
    after a job died is its own false statement about what is happening."""
    bar = ctx.widgets.get_or_none("_progress_bar")
    if bar is None:
        return
    bar.setRange(0, 1)
    bar.setValue(0)
    bar.hide()


def _count_text(facts: dict) -> str:
    """The Cells read-out: how many objects this render actually drew.

    A second *formatting* of ``display_facts`` — the dict :func:`_render`
    records — never a second derivation, so it cannot disagree with the
    paragraph read-out or with the picture. It is the number the two StarDist
    thresholds are tuned against, which is why it gets a line of its own instead
    of living five lines into a paragraph.

    Every branch that has no count prints ``—``, never ``0``: a frame whose
    labels went stale, or that has no mask at all, has an *unknown* number of
    cells, and printing zero for it would be a measurement the tab never made.
    """
    if not facts:
        return "Cells: —"
    if facts.get("stale_labels"):
        return "Cells: — (stale — press Segment)"
    if facts.get("provenance", "none") == "none":
        return "Cells: — (no mask)"

    kept, found = facts.get("labels_kept", 0), facts.get("labels_in", 0)
    line = f"Cells: {kept} drawn"
    if kept != found:
        line += f" (QC dropped {found - kept} of {found})"
    # Only with the per-cell rule is "above" a statement about cells; under the
    # per-pixel and footprint rules no per-cell verdict was reached, so there is
    # no subset to name.
    if facts.get("binary_rule") == "per-cell" and facts.get("above") is not None:
        thr = facts.get("threshold")
        thr_txt = "—" if thr is None else f"{float(thr):g}"
        line += f"  ·  {facts['above']} above {thr_txt}"
    if not facts.get("shape_ok"):
        line += "  ⚠ mask does not fit this frame"
    return f"{line}\n({facts.get('provenance')})"


# ── the status line: what is on screen, and what produced it ─────────────────

_STAGE_LABELS = {"raw": "Raw", "flatfield": "Flat-field only",
                 "corrected": "Corrected"}


def _correction_text(st, ff_mode: str, bg_method: str) -> str:
    """The correction actually applied, with the parameter that fed it.

    Names the *effective* modes rather than the widget values, so a stage that
    silently drops the background half (or a loose image that cannot do a
    reference-well correction) reads as what ran, not what was asked for.
    """
    radius_methods = ("top_hat", "sliding_disk", "robust_mesh", "fft_bandpass")
    bg = f"{bg_method} r={st.radius:g}" if bg_method in radius_methods else bg_method
    return f"{ff_mode} + {bg}"


def _range_text(arr) -> str:
    """min–max and mean of the displayed array.

    Load-bearing, not decoration. The LUT re-derives its window from this array
    on every render while it reads ``auto``, so a background change can leave
    the picture looking identical while the data underneath moved — for
    ``fov_median``, a scalar subtraction, the two are pixel-identical after
    auto-scaling. These numbers are how a correction proves it ran.
    """
    if arr is None:
        return "range —"
    a = np.asarray(arr, dtype=np.float32)
    if not a.size:
        return "range —"
    return (f"range {float(a.min()):.4g}–{float(a.max()):.4g} "
            f"(mean {float(a.mean()):.4g})")


def _threshold_source(st) -> str:
    """Where the binary threshold came from — the two are easy to confuse."""
    return ("set on this tab" if st.threshold is not None
            else "this channel's ON threshold")


_PROVENANCE_PHRASE = {
    "pipeline mask": ("the mask a pipeline run already saved for this frame. It "
                      "does NOT change when you change a correction — nothing "
                      "here re-segments it"),
    "live StarDist": "labels this tab computed with the thresholds above",
    "none": "none",
}


def _cells(n: int) -> str:
    return f"{n} label" if n == 1 else f"{n} labels"


def _describe_mask(facts: dict) -> str:
    """What mask was calculated, in words, including what was thrown away."""
    provenance = facts.get("provenance", "none")
    if provenance == "none":
        return "Mask: none — nothing to outline or fill."
    parts = [f"Mask: {provenance} — {_PROVENANCE_PHRASE[provenance]}.",
             f"{_cells(facts['labels_in'])} found."]
    kept, total = facts["labels_kept"], facts["labels_in"]
    if kept != total:
        parts.append(f"QC size filter kept {kept} of {total}.")
    if not facts["shape_ok"]:
        mh, mw = facts["mask_shape"] or (0, 0)
        fh, fw = facts["frame_shape"]
        parts.append(f"⚠ It does NOT match this frame (mask {mw}×{mh}, frame "
                     f"{fw}×{fh}), so it cannot be used per cell.")
    return " ".join(parts)


def _describe_shown(facts: dict) -> str:
    """What is actually on screen, naming *which* rule drew it."""
    if not facts["binary"]:
        if facts["outlines"] and facts["labels_kept"]:
            if facts.get("dashed"):
                return (f"Shown: the image, with dashed outlines around {_cells(facts['labels_kept'])} — the run's, "
                        f"measured on another view.")
            return (f"Shown: the image, with outlines around "
                    f"{_cells(facts['labels_kept'])}.")
        if facts["outlines"]:
            return "Shown: the image only — outlines are on, but there is no mask."
        return "Shown: the image only — outlines are off."

    thr = facts["threshold"]
    thr_txt = "—" if thr is None else f"{float(thr):g}"
    rule = facts["binary_rule"]
    # Naming the fill colour matters as much as naming the rule: one colour per
    # label is how touching cells stay countable, and all-white is how two of
    # them read as one object.
    paint = ("each label in its own color" if facts.get("label_colors")
             else "white")
    if rule == "per-cell":
        return (f"Shown: binary — {paint} where a label's MEAN intensity in this "
                f"image exceeds {thr_txt} ({facts['threshold_source']}). "
                f"{facts['above']} of {facts['labels_kept']} pass.")
    if rule == "per-pixel":
        return (f"Shown: binary — but with no usable mask this is a PER-PIXEL "
                f"threshold: every pixel above {thr_txt} is white. There are no "
                f"labels to color, and it is not a per-cell measurement.")
    return (f"Shown: binary — every labelled pixel is filled, {paint} "
            f"({_cells(facts['labels_kept'])}); the threshold is not used.")


def _status_text(ctx, frame_lbl: str, ff_mode: str, bg_method: str,
                 refusal: str = "") -> str:
    """The read-out: what was calculated, and what is on screen, in words.

    Every ambiguity this tab can produce is spelled out here rather than left to
    be inferred from the picture — because the picture cannot show any of them.
    Binary mode in particular renders three different rules identically (see
    :func:`_binary_rule`), the outlines can come from a pipeline run or from
    this tab, and the LUT auto-scales so a correction can move the data without
    moving the image. Call it *after* ``_render``, which records the facts.
    """
    st = _st(ctx)
    facts = st.display_facts or {}
    stage = _STAGE_LABELS.get(st.source, st.source)
    correction = ("no correction applied on this stage" if st.source == "raw"
                  else _correction_text(st, ff_mode, bg_method))
    lines = [f"Frame: {frame_lbl}",
             *([side_line] if (side_line := _side.sentence(ctx)) else []),
             *([tuning] if (tuning := _zbar.tuning_line(ctx)) else []),
             f"Stage: {stage} — {correction}",
             f"Image: {_range_text(st.display_arr)}",
             _describe_mask(facts),
             _describe_shown(facts)]
    if refusal:
        lines.append(f"⚠ {refusal}")
    lines += _describe_segmentation(ctx)
    return "\n".join(lines)


# ── main render ──────────────────────────────────────────────────────────────

def _loose_stack_depth(path: str) -> int:
    """How many planes the loose file holds; 1 for a file that is not a TIFF stack (or not readable as one).

    Only the page count is read, never a pixel. A PNG, a colour TIFF or a corrupt file answers 1 here and goes down
    the single-image read, which names its own failure.
    """
    from pipeline.zstack import page_count
    try:
        return page_count(Path(path))
    except Exception as exc:
        # Deliberately broad, for the reason _load_loose_frame's read is: any imaging library raises its own type
        # for "not a TIFF". Not silent — logged, and the single-image read that follows says what it could not open.
        from core.safe import swallowed
        swallowed(f"playground: could not count the planes of {path!r}: {exc}", level=logging.DEBUG)
        return 1


def _loose_depth(ctx, path: str) -> int:
    """:func:`_loose_stack_depth`, once per file (kept in ``image_cache`` beside the frames, which a dataset swap clears)."""
    cache = _st(ctx).image_cache
    key = ("loose", path, "depth")
    if key not in cache:
        cache[key] = _loose_stack_depth(path)
    return cache[key]


def _load_loose_frame(ctx, path: str, read: ZRead | None = None) -> np.ndarray | None:
    """Load one image file straight from disk, cached by path and read.

    A single-page file is read by the pipeline's own ``load_2d_gray``, so the array is what a batch run would have
    segmented rather than a lookalike read. A file of several planes has no run to say which one was measured, so it
    is opened as its max projection (the default whenever a stack is met) through the pipeline's ``load_2d_reduced``,
    or as the plane or projection *read* names when the Z bar asks for one (``zbar_view.loose_read``);
    :func:`_loose_frame_note` names it for the status line. The read is part of the cache key, so a plane cannot be served for
    a projection. Cached in ``image_cache`` because ``playground_on_change``'s correction memo is keyed on the returned
    object's ``id()`` — a fresh array per call would miss it every time and re-run the (~1.8 s at 1024²) correction on every
    keystroke.
    """
    depth = _loose_depth(ctx, path)
    if read is None and depth > 1:
        read = ZRead("max")
    if depth <= 1:
        read = None
    cache = _st(ctx).image_cache
    key = ("loose", path, read)
    if key in cache:
        return cache[key]
    try:
        if read is not None:
            spec = ZSpec(read.kind, read.plane_index if read.kind == "plane" else None, None)
            arr = load_2d_reduced(Path(path), spec, phase=False).image
        else:
            arr = load_2d_gray(Path(path))
    except Exception as exc:
        # Deliberately broad: the user can point this at any file, and each
        # imaging library raises its own type for "that is not an image I can
        # read" (tifffile's TiffFileError descends straight from Exception, not
        # OSError). Not silent — it is logged here and named in the status line
        # by the caller, so a file that will not open says so.
        from core.safe import swallowed
        swallowed(f"playground: could not read loose image {path!r}: {exc}")
        return None
    cache[key] = arr
    return arr


def _loose_frame_note(ctx, path: str, read: ZRead | None = None) -> str:
    """``"max projection of 11 planes"`` / ``"plane 6 of 11"`` for a loose stack, ``""`` for a single-page file."""
    depth = _loose_depth(ctx, path)
    if depth <= 1:
        return ""
    read = read or ZRead("max")
    if read.kind == "plane":
        return f"plane {plane_number(read.plane_index)} of {depth}"
    return f"{read.kind} projection of {depth} planes"


def _resolve_frame(ctx):
    """The frame to work on: ``(raw, label, frame_key)``, or ``(None, msg, None)``.

    Two sources, in priority order. A loose image opened from disk wins — it is
    an explicit "work on this file" act and does not need a dataset at all. With
    no loose image, the frame is the dataset one addressed by the sidebar plate's
    well plus the channel / timepoint / FOV combos.
    """
    st = _st(ctx)
    view = _zbar.shared_view(ctx)
    st.z_frame = None
    loose = str(st.loose_image_path or "").strip()
    if loose:
        depth = _loose_depth(ctx, loose)
        z = st.z_frame = _zbar.loose_z(view, depth)
        name = Path(loose).name
        if z.read is not None and z.read.kind == "plane" and z.read.plane_index >= depth:
            return None, ragged_text(plane_number(z.read.plane_index), "this file", depth), None
        raw = _load_loose_frame(ctx, loose, z.read)
        if raw is None:
            return None, f"Could not read {name}.", None
        # An arbitrary file has no pipeline-produced segmentation, so the only
        # mask it can show is one the live preview computes.
        st.mask_arr = None
        note = _loose_frame_note(ctx, loose, z.read)
        # The read is part of the key: the live preview's labels and the correction memo describe one view of the file.
        return raw, f"{name}: {note}" if note else name, ("loose", loose, z.read)

    if not (st.well and st.channel and st.timepoint and st.fov):
        return None, "Select a well, channel, timepoint, and FOV — or open a single image.", None
    if ctx.state.dataset.data_dir is None:
        return None, "Load a dataset first, or open a single image.", None
    # The frame the Z bar asks for: ``As measured`` (the default) is the frame the run measured, which R1's door resolves per
    # field from the dataset's ``z`` block and the field's recorded plane (a best-focus dataset shows the plane the run chose on
    # the segmentation channel); a plane or a projection is read from the raw input. The live correction and segmentation run
    # on whichever is shown, and the status line says so (``zbar_view.tuning_line``).
    notes: dict = {}
    decode_errors: set = set()
    try:
        z = st.z_frame = _zbar.dataset_z(ctx, st.image_cache, st.well, st.channel, st.timepoint, st.fov)
        if z.view.kind == "plane" and 0 < z.depth <= z.view.plane_index:
            return None, ragged_text(plane_number(z.view.plane_index), st.channel.upper(), z.depth), None
        raw = _load_array(ctx, st.image_cache, st.well, st.channel, st.timepoint,
                          st.fov, use_tophat=False, z_view=z.view, frame_notes=notes,
                          decode_errors=decode_errors)
    except (NotImplementedError, ValueError) as exc:
        # A whole-volume run, a malformed ``z`` block or an unmeetable read raises out of the door rather than
        # reading as a frame that failed to decode; say which, in the status line.
        return None, f"The frame the run measured cannot be shown: {exc}", None
    if raw is None:
        field = (st.well, str(st.timepoint), str(st.fov))
        if field in notes:
            return None, notes[field], None
        if field in decode_errors:
            # Found but undecodable: a plane the run recorded that the archive lacks, or a corrupt member. Said as
            # such, not as a frame that was never captured.
            if is_look_only(z.view):
                return None, "The plane could not be read from its archive.", None
            return None, "The frame the run measured could not be read from its archive.", None
        return None, "No raw image for the selected frame.", None
    # Deliberately NOT passed through ``review.data.mask_source.edit_frame_mask`` (tracker row E4, D14): this stored
    # mask is the reference the live segmentation is compared against while parameters are tuned ("pipeline mask"),
    # and the pipeline regenerates masks from the raw frame, never from the Track editor's corrections, so the
    # comparison has to stay with what the run produced.
    st.mask_arr = _load_mask_array(ctx, st.image_cache, st.well, st.timepoint, st.fov)
    # The resolved read is part of the key (None: page 0, a 2-D dataset): two views of one field are two frames, so the live
    # preview's labels (``_seg_key``) and the frame-local threshold are never carried from one plane to another.
    return (raw,
            f"{st.well} {st.channel} t{st.timepoint} fov{st.fov}",
            (st.well, st.channel, st.timepoint, st.fov, z.read))


def correction_controls_enabled(stage: str) -> dict[str, bool]:
    """Which Correction controls the chosen stage actually consults.

    The stage is a master switch, not a view option: ``raw`` returns before any
    correction runs, and ``flatfield`` applies only the flat-field half — radius,
    small-px and the two mesh values are *background* parameters
    (``correct_single_frame`` passes them to ``_subtract_background_step`` and
    nowhere else), so they are dead there too.

    Returned as a mapping rather than decided inline in the widget builder so the
    rule is testable without constructing the tab, and so the builder cannot
    drift from what :func:`_effective_correction_modes` actually does.
    """
    flat_or_corrected = stage in ("flatfield", "corrected")
    corrected = stage == "corrected"
    return {
        "flatfield": flat_or_corrected,
        "background": corrected,
        "background_params": corrected,      # radius / small px / mesh ratio+sigma
        "background_well": flat_or_corrected,
    }


def _effective_correction_modes(ctx, *, loose: bool,
                                stage: str | None = None) -> tuple[str, str, str]:
    """``(flatfield_mode, background_method, refusal)`` for a stage.

    *stage* defaults to the one on screen; the Segment button passes
    ``"corrected"`` explicitly, because the pipeline segments the corrected
    channel whatever the Playground happens to be displaying.

    The reference-well modes (``empty_well`` / ``basic``) estimate their field
    from a whole reference well, which a lone file on disk does not have. Rather
    than render an uncorrected frame while the controls still claim a correction
    is applied, those modes are dropped for loose images and *named* in the
    returned refusal so the status line can say what did not run.
    """
    st = _st(ctx)
    stage = stage or st.source
    ff_mode = st.flatfield_mode if stage in ("flatfield", "corrected") else "none"
    bg_method = st.background_method if stage == "corrected" else "none"
    if not loose:
        return ff_mode, bg_method, ""
    dropped: list[str] = []
    if ff_mode in ("empty_well", "basic"):
        dropped.append(f"flat-field {ff_mode}")
        ff_mode = "none"
    if bg_method == "empty_well":
        dropped.append("background empty_well")
        bg_method = "none"
    if not dropped:
        return ff_mode, bg_method, ""
    return ff_mode, bg_method, (
        f"{' and '.join(dropped)} need a loaded plate to sample — not applied")


class _RefFields(NamedTuple):
    """What the reference-well cache can supply for one set of modes.

    ``ff_mode`` / ``bg_method`` come back **downgraded to** ``"none"`` when the
    field that mode needs is absent, so a caller cannot ask
    ``correct_single_frame`` for a correction it has no field for — which is a
    silent no-op inside ``apply_flatfield`` — nor report a mode that did not run.
    """

    ff_mode: str
    bg_method: str
    ff: object
    bg: object
    pending: bool        # a needed field has not been built yet → build it
    refusal: str         # a needed field was attempted and cannot be built


def _needs_reference(ff_mode: str, bg_method: str) -> bool:
    """True when these *effective* modes need a field estimated from a whole
    reference well. Derived from the effective modes, not the widget values, so
    it cannot disagree with :func:`_effective_correction_modes` about the stage."""
    return ff_mode in ("empty_well", "basic") or bg_method == "empty_well"


def _reference_keys(well, chan: str, ff_mode: str, bg_method: str):
    """``(ff_key, bg_key)`` — the cache keys these modes need, None where they
    need nothing.

    The flat-field key carries the mode because ``basic`` and ``empty_well``
    estimate **different** fields from the same frames
    (``estimate_basic_flatfield`` versus ``normalize_flatfield(B)``); a key
    without it hands one mode the other's field. The additive background field
    has a single estimator, so its key does not need one.
    """
    ff_key = ("ff", well, chan, ff_mode) if ff_mode in ("empty_well", "basic") else None
    bg_key = ("bg", well, chan) if bg_method == "empty_well" else None
    return ff_key, bg_key


def reference_token(st, ff_mode: str, bg_method: str) -> tuple:
    """What identifies the reference fields a correction with these (resolved) modes used: their cache keys and the count of
    fields filed so far (``PlaygroundState.ref_generation``). A memo keyed on this is invalidated by a field that is rebuilt
    under the same key, which an ``id()`` of the array is not reliably (the allocator can place the new array where the old
    one was)."""
    return (_reference_keys(st.background_well, (st.channel or "").lower(), ff_mode, bg_method), st.ref_generation)


def pixel_text(arr, px: int, py: int) -> str | None:
    """The hover tooltip's text for image pixel (*px*, *py*) of *arr*, or ``None`` when it is off the image."""
    a = np.asarray(arr)
    if not (0 <= px < a.shape[1] and 0 <= py < a.shape[0]):
        return None
    return f"({px}, {py})  =  {float(a[py, px]):.1f}"


def _reference_fields_for(ctx, *, ff_mode: str, bg_method: str, chan: str) -> _RefFields:
    """Resolve the reference fields these modes need, from the cache alone.

    The single seam both the render path and the Segment button go through, so
    the frame on screen and the frame handed to StarDist can never be corrected
    differently. It never builds anything — it reports ``pending`` and lets the
    caller decide (the render path starts a worker; the Segment button refuses
    and says to wait).
    """
    st = _st(ctx)
    well = st.background_well
    ff_key, bg_key = _reference_keys(well, chan, ff_mode, bg_method)
    needed = [k for k in (ff_key, bg_key) if k is not None]
    if not needed:
        return _RefFields(ff_mode, bg_method, None, None, False, "")
    if any(k not in st.ref_fields and k not in st.ref_missing for k in needed):
        return _RefFields(ff_mode, bg_method, None, None, True, "")

    ff = st.ref_fields.get(ff_key) if ff_key is not None else None
    bg = st.ref_fields.get(bg_key) if bg_key is not None else None
    dropped: list[str] = []
    reasons: list[str] = []
    if ff_key is not None and ff is None:
        dropped.append(f"flat-field {ff_mode}")
        reasons.append(st.ref_missing.get(ff_key, "no field"))
        ff_mode = "none"
    if bg_key is not None and bg is None:
        dropped.append(f"background {bg_method}")
        reasons.append(st.ref_missing.get(bg_key, "no field"))
        bg_method = "none"
    if not dropped:
        return _RefFields(ff_mode, bg_method, ff, bg, False, "")
    return _RefFields(ff_mode, bg_method, ff, bg, False,
                      f"{' and '.join(dropped)} could not be built from well "
                      f"{well} ({reasons[0]}) — not applied")


def _join_refusals(*parts: str) -> str:
    return "; ".join(p for p in parts if p)


def playground_on_change(ctx) -> None:
    """Reload + recorrect + rerender on any selector / param / toggle change."""
    st = _st(ctx)
    win = ctx.window
    _read_widgets_into_state(ctx)

    raw, frame_lbl, frame_key = _resolve_frame(ctx)
    _zbar.sync_z(ctx)               # the bar, the chip and the phone's Show follow the frame (hidden for a 2-D frame)
    _side.sync(ctx)                 # so do the Side views boxes
    if raw is None:
        st.raw_arr = None
        # Nothing is rendered on this path, so the facts from the previous frame
        # would otherwise keep a count on screen beside a blank canvas.
        st.display_facts = {}
        st.base_rgb = None
        _set_frame_status(ctx, frame_lbl)    # frame_lbl carries the reason
        show_canvas_message(ctx, frame_lbl)  # …and the canvas says it, where the frame would be
        _set_count(win, _count_text(st.display_facts))
        return
    st.raw_arr = np.asarray(raw, dtype=np.float32)
    # The decoded frame's identity, for the correction memo — see _corrected_frame.
    ctx.runtime.playground.raw_id = id(raw)
    loose = bool(str(st.loose_image_path or "").strip())

    # The binary threshold is per-frame: when the frame identity changes, drop
    # any local override so the control falls back to the channel's app-wide
    # ThreshFracOn default, and refresh the displayed value.
    if getattr(ctx.runtime.playground, "frame_key", None) != frame_key:
        ctx.runtime.playground.frame_key = frame_key
        st.threshold = None
        refresh_controls(ctx)       # the Threshold shows the new frame's default

    # Raw — no correction. Every Correction control is inert here; the stage
    # control greys them out, and the status names the stage so it is legible
    # why nothing responds.
    if st.source == "raw":
        _render(ctx, st.raw_arr)
        _set_frame_status(ctx, _status_text(ctx, frame_lbl, "none",
                                           "none", ""))
        return

    ff_mode, bg_method, refusal = _effective_correction_modes(ctx, loose=loose)
    chan_lower = (st.channel or "").lower()
    ff = bg = None
    if not loose and _needs_reference(ff_mode, bg_method):
        if not st.background_well:
            _set_frame_status(
                ctx, "Pick a background well for empty_well / basic.")
            _render(ctx, st.raw_arr)
            return
        ref = _reference_fields_for(ctx, ff_mode=ff_mode, bg_method=bg_method,
                                    chan=chan_lower)
        if ref.pending:
            _build_reference_then_render(ctx, chan_lower, ff_mode=ff_mode,
                                         bg_method=bg_method)
            return
        # Downgraded where a field could not be built, so what follows corrects
        # — and reports — only what it actually has a field for.
        ff_mode, bg_method, ff, bg = ref.ff_mode, ref.bg_method, ref.ff, ref.bg
        refusal = _join_refusals(refusal, ref.refusal)

    corrected = _corrected_frame(ctx, ff_mode=ff_mode, bg_method=bg_method,
                                 ff=ff, bg=bg)
    _render(ctx, corrected)
    _set_frame_status(ctx, _status_text(ctx, frame_lbl, ff_mode, bg_method,
                                        refusal))


def _corrected_frame(ctx, *, ff_mode: str, bg_method: str, ff, bg, store: bool = True):
    """``correct_single_frame`` for these settings, memoized.

    Shared by the render path and the Segment button so a preview and the
    segmentation drawn over it can never come from different pixels.

    The memo key carries the frame's identity via
    ``ctx.runtime.playground.raw_id`` — ``id()`` of the pre-``np.asarray`` object
    ``_resolve_frame`` returned. That is a valid proxy for "same decoded frame"
    ONLY because ``image_discovery.open_imgref_as_array``'s decode cache returns
    the same array object on a hit, and ``_load_loose_frame`` caches by path for
    the same reason. ``id(st.raw_arr)`` would NOT work — that is a fresh
    ``np.asarray(...)`` every call, never stable.

    *store* is False when the Segment button computes a correction for a stage
    that is not the one on screen: caching it would evict the displayed frame's
    entry and make the next render recompute (~1.8 s at 1024²) for nothing.
    """
    st = _st(ctx)
    key = (getattr(ctx.runtime.playground, "raw_id", None), ff_mode, bg_method,
           st.radius, st.fft_small, st.mesh_ratio, st.mesh_sigma, reference_token(st, ff_mode, bg_method))
    if key == st.last_correction_key and st.last_corrected_arr is not None:
        return st.last_corrected_arr
    corrected = pm.correct_single_frame(
        st.raw_arr, flatfield_mode=ff_mode, background_method=bg_method,
        radius=st.radius, fft_small=st.fft_small, mesh_ratio=st.mesh_ratio,
        mesh_sigma=st.mesh_sigma, ff_field=ff, bg_field=bg)
    if store:
        st.last_correction_key = key
        st.last_corrected_arr = corrected
    return corrected


def _effective_threshold(ctx) -> float:
    """Frame-local binary threshold: the user's override if set, else the
    channel's app-wide ThreshFracOn as a read-only default (never written back).

    Deliberately the *intensity* cutoff whatever Property the plots are showing.
    This number is applied to image pixels — ``_cells_above`` compares it against
    each label's mean intensity in the frame on screen — so a spot-count cutoff
    would be measured against the wrong quantity entirely. At its -1 default it
    would pass every cell and paint the whole frame, while the stepper beside it
    (built with ``minimum=0``) clamped the display to 0.
    """
    st = _st(ctx)
    if st.threshold is not None:
        return float(st.threshold)
    try:
        from review.core.channel_state_controller import get_thresh_frac_on
        return float(get_thresh_frac_on(ctx, (st.channel or "").lower()))
    except Exception:
        return 0.0


def _qc_size_filtered(mask, min_area: float, max_area: float):
    """Return *mask* with labels whose pixel area falls outside [min_area,
    max_area] zeroed out (0 = no bound). Mirrors the pipeline's size-based
    debris gate so the Playground can preview it. Returns the mask unchanged
    when no bound is set."""
    if mask is None or (min_area <= 0 and max_area <= 0):
        return mask
    center = np.asarray(mask, dtype=np.int32)
    counts = np.bincount(center.ravel())
    keep = np.ones(counts.shape[0], dtype=bool)
    if min_area > 0:
        keep &= counts >= float(min_area)
    if max_area > 0:
        keep &= counts <= float(max_area)
    keep[0] = True                         # background label stays 0 either way
    drop = np.where(~keep)[0]
    if drop.size == 0:
        return center
    out = center.copy()
    out[np.isin(center, drop)] = 0
    return out


def _cells_above(arr, mask, threshold: float) -> set | None:
    """Label ids whose mean intensity in *arr* exceeds *threshold* (per-cell
    gate over the precomputed mask). None when the mask doesn't match the frame."""
    center = np.asarray(mask, dtype=np.int32)
    if center.shape[:2] != np.asarray(arr).shape[:2]:
        return None
    ids = np.unique(center)
    ids = ids[ids > 0]
    if ids.size == 0:
        return set()
    from scipy import ndimage as ndi
    means = np.atleast_1d(ndi.mean(np.asarray(arr, dtype=np.float32),
                                   labels=center, index=ids))
    return {int(i) for i, m in zip(ids, means) if float(m) > threshold}


def _mask_source(ctx):
    """``(mask, provenance)`` for the overlay — and *which* mask it is.

    The outlines come from one of two very different things and look identical
    either way, so the caller has to be able to say which:

    * ``"pipeline mask"`` — the mask a run already produced, read out of the
      dataset's output zip. **It does not respond to anything in the Correction
      section**, because changing a correction does not re-segment. A user
      watching outlines that cannot move needs to be told why.
    * ``"live StarDist"`` — labels this tab computed, and only while they still
      describe the frame and settings on screen.
    * ``"none"`` — nothing to draw.

    With live mode on and the labels stale, this returns nothing rather than
    quietly falling back to the pipeline's mask: showing one mask under a status
    line that describes another is a substitution the user cannot detect.
    """
    st = _st(ctx)
    if st.seg_live:
        if st.seg_labels is not None and not _seg_is_stale(ctx):
            return st.seg_labels, "live StarDist"
        return None, "none"
    if st.mask_arr is not None:
        return st.mask_arr, "pipeline mask"
    return None, "none"


def _label_count(mask) -> int:
    """How many non-zero labels a mask holds (0 for no mask)."""
    if mask is None:
        return 0
    ids = np.unique(np.asarray(mask, dtype=np.int32))
    return int((ids > 0).sum())


def _binary_rule(mask, above_ids, threshold, shape_ok: bool) -> str:
    """Which of ``build_frame_rgb``'s three binary rules this render will take.

    They produce identical-looking white-on-black and mean completely different
    things, and the choice is made silently by what happens to be available:

    * ``per-cell`` — a label is filled when its MEAN intensity clears the
      threshold. What the pipeline's cell gating means.
    * ``per-pixel`` — no usable mask, so every *pixel* above the threshold is
      filled. Not a cell measurement at all.
    * ``footprint`` — a mask but no per-cell verdict; every labelled pixel is
      filled and the threshold is not consulted.

    Naming the rule is the whole point of the read-out: a user cannot tell these
    apart by looking.
    """
    if mask is not None and shape_ok and above_ids is not None:
        return "per-cell"
    if threshold is not None:
        return "per-pixel"
    return "footprint"


def _render(ctx, arr) -> None:
    st = _st(ctx)
    st.display_arr = np.asarray(arr, dtype=np.float32)
    lo, hi = _resolve_lut(ctx, arr)
    # Apply the QC size-based cleanup to the mask before display, so the overlay
    # and binary reflect the debris gate.
    source_mask, provenance = _mask_source(ctx)
    qc_mask = _qc_size_filtered(source_mask, st.qc_min_area, st.qc_max_area)
    mask = qc_mask if (st.show_overlay or st.binary_mask) else None
    above_ids = None
    thr = None
    shape_ok = (qc_mask is not None
                and np.asarray(qc_mask).shape[:2] == np.asarray(arr).shape[:2])
    if st.binary_mask:
        thr = _effective_threshold(ctx)
        if qc_mask is not None:
            above_ids = _cells_above(arr, qc_mask, thr)
    st.display_facts = {
        "provenance": provenance,
        # Live labels exist but describe a different frame/settings, so
        # ``_mask_source`` dropped them. Recorded separately because provenance
        # is "none" here for the same reason it is when there was never a mask
        # at all, and those two must not read as the same thing — one has no
        # cells, the other has an unknown number.
        "stale_labels": bool(st.seg_live and st.seg_labels is not None
                             and _seg_is_stale(ctx)),
        "labels_in": _label_count(source_mask),
        "labels_kept": _label_count(qc_mask),
        "shape_ok": bool(shape_ok),
        "mask_shape": None if source_mask is None else tuple(
            np.asarray(source_mask).shape[:2]),
        "frame_shape": tuple(np.asarray(arr).shape[:2]),
        "outlines": bool(st.show_overlay),
        "binary": bool(st.binary_mask),
        # Only true where there were labels to colour — the per-pixel fallback
        # has none, so the read-out must not claim colours it did not draw.
        "label_colors": bool(st.binary_label_colors and shape_ok),
        "threshold": thr,
        "threshold_source": _threshold_source(st),
        "above": None if above_ids is None else len(above_ids),
        "binary_rule": _binary_rule(qc_mask, above_ids, thr, shape_ok),
    }
    # The pipeline's outlines belong to the frame the run measured: on a plane or a projection it did not, they are dashed.
    z = st.z_frame
    dashed = bool(provenance == "pipeline mask" and st.show_overlay and not st.binary_mask
                  and z is not None and z.stacks and is_look_only(z.view))
    st.display_facts["dashed"] = dashed
    st.base_rgb = build_playground_rgb(
        arr, mask, lo=lo, hi=hi, cmap_name=st.cmap_name, binary=st.binary_mask,
        show_boundary=st.show_overlay and not dashed, tint=tuple(st.tint_color),
        above_ids=above_ids, threshold=thr,
        label_colors=bool(st.binary_label_colors))
    if dashed:
        _zbar.paint_dashed_outline(st.base_rgb, mask)
    _set_count(ctx.window, _count_text(st.display_facts))
    render_playground_display(ctx)


def file_reference_fields(st, well, chan: str, ff_key, bg_key, ff_field, bg_field) -> None:
    """Keep what a build for *ff_key* / *bg_key* (:func:`_reference_keys`) made of *well*'s frames.

    A build that produced nothing is recorded as ATTEMPTED, with a reason. Leaving the key simply absent would respawn the
    worker on the next keystroke, forever; recording it as built would silently correct with no field at all. Both were the
    shape of the bug this replaced.
    """
    why = f"no usable {chan.upper()} frames in well {well}"
    for key, field in ((ff_key, ff_field), (bg_key, bg_field)):
        if key is not None and field is None:
            st.ref_missing[key] = why
        elif key is not None:
            st.store_reference(key, field)
    if bg_key is None and bg_field is not None:
        # The empty_well flat-field estimates B on the way to B/mean(B), so the additive field is already paid for — cache
        # it under its own key rather than re-sampling the well if the background is switched to empty_well next.
        st.store_reference(("bg", well, chan), bg_field)


def _build_reference_then_render(ctx, chan_lower: str, *, ff_mode: str,
                                 bg_method: str) -> None:
    """Kick off the reference-field worker; re-render when it lands.

    The modes and the well are captured **here**, at request time, and the
    result is filed under keys built from those captures — never from live
    state. A dropdown changed while the worker runs would otherwise file the
    field under the settings in force when it returned, i.e. under settings it
    was not computed for.
    """
    st = _st(ctx)
    req_well = st.background_well
    ff_key, bg_key = _reference_keys(req_well, chan_lower, ff_mode, bg_method)
    _set_status(ctx.window, f"Building {ff_mode}/{bg_method} model "
                            f"from well {req_well}…")
    # Determinate: the build's cost is one decode per sampled frame, and it
    # knows how many it will attempt.
    _show_progress(ctx, 1)

    def _on_progress(done: int, total: int) -> None:
        _step_progress(ctx, done, total)
        _set_status(ctx.window, f"Building {ff_mode}/{bg_method} model from "
                                f"well {req_well}… ({done}/{total} frames)")

    def _on_done(well, chan, ff_field, bg_field):
        _hide_progress(ctx)
        file_reference_fields(st, well, chan, ff_key, bg_key, ff_field, bg_field)
        playground_on_change(ctx)

    def _on_failed(msg):
        _hide_progress(ctx)
        _set_status(ctx.window, f"Model build failed: {msg}")

    ctx.runtime.playground.ref_bridge = request_reference_fields(
        ctx, req_well, chan_lower,
        flatfield_mode=ff_mode, background_method=bg_method,
        on_done=_on_done, on_failed=_on_failed, on_progress=_on_progress)


# ── live StarDist preview ────────────────────────────────────────────────────

def _thr_text(value) -> str:
    return "model" if value is None else f"{float(value):g}"


def _seg_key(ctx, *, with_prob_thresh: bool = True) -> tuple:
    """Identity of what a set of live labels describes.

    Everything that decides the pixels StarDist is fed (the frame, the display
    stage, the correction and its parameters) plus the two thresholds. Derived
    from state alone — no array ``id()`` — so it stays comparable across the
    worker-thread round trip that computes the labels.

    *with_prob_thresh* is False for the threshold **sweep**, which varies that
    one value by design and would otherwise mark its own curve stale the
    moment the user typed the number the curve was drawn to help them choose.
    Everything else in the key still applies to a sweep, and applies harder:
    a sweep runs for minutes with every control live.
    """
    st = _st(ctx)
    loose = bool(str(st.loose_image_path or "").strip())
    # Pinned to "corrected": segmentation always runs on the corrected frame
    # whatever stage is displayed, so the display stage must NOT appear here —
    # switching Raw ↔ Corrected would otherwise mark labels stale that describe
    # exactly the same pixels.
    ff_mode, bg_method, _ = _effective_correction_modes(ctx, loose=loose,
                                                        stage="corrected")
    if not loose and _needs_reference(ff_mode, bg_method):
        # The RESOLVED modes, so labels computed while a reference field was
        # missing (the correction downgraded to none) are not mistaken for
        # labels computed with it once the field exists.
        ref = _reference_fields_for(ctx, ff_mode=ff_mode, bg_method=bg_method,
                                    chan=(st.channel or "").lower())
        ff_mode, bg_method = ref.ff_mode, ref.bg_method
    return (getattr(ctx.runtime.playground, "frame_key", None),
            ff_mode, bg_method, st.radius, st.fft_small, st.mesh_ratio,
            st.mesh_sigma, None if loose else st.background_well,
            st.seg_prob_thresh if with_prob_thresh else None,
            st.seg_nms_thresh)


def _seg_is_stale(ctx) -> bool:
    """True when live labels exist but were computed for a different frame or
    different settings than the ones now on screen."""
    st = _st(ctx)
    return st.seg_labels is not None and st.seg_key != _seg_key(ctx)


def _describe_segmentation(ctx) -> list[str]:
    """The live preview's own state, as read-out lines.

    It can be in five states and each has to be distinguishable: a bad threshold
    typed in, off, running, holding labels for this frame, or holding STALE
    ones. The stale case is the reason this exists — those labels are not drawn,
    so without a line saying why, the overlay would simply be missing.
    """
    st = _st(ctx)
    lines: list[str] = []
    if st.seg_param_error:
        # Reported whether or not the preview is on: the number in the box is
        # not the number being used, and only saying so in live mode would let
        # a typo sit there looking accepted.
        lines.append(f"⚠ {st.seg_param_error}")
    if not st.seg_live:
        return lines
    if st.seg_running:
        lines.append("StarDist running…")
    elif st.seg_labels is None:
        lines.append(st.seg_status or "StarDist: press Segment to run.")
    elif _seg_is_stale(ctx):
        lines.append("⚠ StarDist labels are stale (the frame or the settings "
                     "changed since they were computed) — press Segment again.")
    else:
        lines.append(st.seg_status)
    return lines


def _describe_sweep(ctx) -> list[str]:
    """The threshold sweep's own state, as read-out lines.

    Contributed to the read-out by :func:`_set_frame_status`, which is the one
    writer every exit from ``playground_on_change`` goes through — including
    the three early returns that never reach ``_status_text`` at all. The
    sweep used to write its sentence with :func:`_set_status` and then call
    ``playground_on_change`` to redraw the frame, which rebuilt the whole
    read-out and overwrote it. So the result sentence, the "Stopped after N of
    M … so far" form of it, the stage-mismatch note appended to it, and
    "Threshold curve failed: …" were all written and then lost within the same
    turn of the event loop, leaving the user with a dialog full of curve and a
    read-out describing only the frame.
    """
    st = _st(ctx)
    if st.sweep_running:
        # The progress ticks write this themselves between repaints; saying it
        # here too keeps it on screen if anything else repaints mid-sweep.
        return [st.sweep_status or "Threshold curve: sweeping…"]
    if not st.sweep_status:
        return []
    curve = st.sweep_curve
    if st.sweep_key is not None and st.sweep_key != _sweep_key(ctx):
        # The counterpart of ``_seg_is_stale``, and keyed the same way for the
        # same reason, now that this sentence survives a repaint: a curve
        # measured on one set of pixels, left under a read-out describing
        # another, is a measurement presented as belonging to pixels it never
        # saw. Keyed on the frame ALONE this missed every settings change —
        # switch the background method, move the mesh ratio, or edit the NMS
        # threshold (which moves every count on the curve) and the read-out
        # went on asserting the old numbers with no warning at all.
        #
        # The dialog is still open showing that curve, so the honest move is
        # to name what it describes rather than to drop the sentence and leave
        # the picture unexplained. The subject is the human-readable half of
        # the key; where nothing about the frame's address changed it is the
        # settings that moved, and the sentence says so.
        subject = getattr(curve, "subject", "") if curve is not None else ""
        what = (f"describes {subject}" if subject and subject != _sweep_subject(ctx)
                else "was measured with different settings")
        return [f"⚠ Threshold curve {what}, not what is on screen — sweep "
                f"again for this one.",
                st.sweep_status]
    return [st.sweep_status]


def _segmentation_frame(ctx):
    """``(array, note)`` — the frame StarDist should see.

    Always the **corrected** frame, whatever stage the tab is displaying,
    because that is what the pipeline segments. Segmenting the raw frame because
    the view happened to be on Raw — and reporting the nucleus count identically
    — is the silent substitution this returns a *note* to prevent: when the
    stage on screen is not the one segmented, the caller says so.

    ``(None, reason)`` when the corrected frame cannot be built, which happens
    only for the reference-well modes before their field exists.
    """
    st = _st(ctx)
    if st.raw_arr is None:
        return None, "Nothing to segment yet — open an image or pick a frame."
    loose = bool(str(st.loose_image_path or "").strip())
    ff_mode, bg_method, _refusal = _effective_correction_modes(
        ctx, loose=loose, stage="corrected")

    ff = bg = None
    refusal = ""
    if not loose and _needs_reference(ff_mode, bg_method):
        if not st.background_well:
            return None, ("The corrected frame needs the empty_well / basic "
                          "reference field — pick a Bg well and let it build first.")
        # The same resolver the render path uses, so the pixels StarDist sees are
        # corrected exactly as the ones on screen.
        ref = _reference_fields_for(ctx, ff_mode=ff_mode, bg_method=bg_method,
                                    chan=(st.channel or "").lower())
        if ref.pending:
            return None, ("The corrected frame needs the empty_well / basic "
                          "reference field — let it finish building first.")
        ff_mode, bg_method, ff, bg = ref.ff_mode, ref.bg_method, ref.ff, ref.bg
        refusal = ref.refusal

    # Only cache when this IS the displayed correction; otherwise the memo's one
    # slot would evict the frame on screen and cost a full recompute on the next
    # render.
    arr = _corrected_frame(ctx, ff_mode=ff_mode, bg_method=bg_method, ff=ff,
                           bg=bg, store=st.source == "corrected")
    notes = []
    if st.source != "corrected":
        notes.append(f"segmented the corrected frame (you are viewing "
                     f"{_STAGE_LABELS.get(st.source, st.source)})")
    if refusal:
        notes.append(refusal)
    return arr, _join_refusals(*notes)


def adopt_labels(ctx, labels, key: tuple) -> None:
    """Show *labels*, computed for the frame and settings *key* names (:func:`_seg_key`), as the page's live ones."""
    st = _st(ctx)
    st.seg_running = False
    st.seg_labels = labels
    st.seg_key = key
    n = int(np.max(labels)) if getattr(labels, "size", 0) else 0
    st.seg_status = (f"StarDist: {n} nuclei "
                     f"(prob={_thr_text(st.seg_prob_thresh)}, "
                     f"nms={_thr_text(st.seg_nms_thresh)})")
    if st.seg_stage_note:
        st.seg_status = f"{st.seg_status} — {st.seg_stage_note}"
    playground_on_change(ctx)


def playground_segment_now(ctx) -> None:
    """Run StarDist on the corrected frame, on a worker thread.

    Explicitly button-driven: inference is seconds per frame and
    ``playground_on_change`` fires on every keystroke, so running it implicitly
    would make the tab unusable.
    """
    st = _st(ctx)
    win = ctx.window
    if st.seg_running:
        return
    if st.sweep_running:
        # Belt as well as the greyed-out button: both reach the session's one
        # model, and this is the path a keyboard shortcut or a future caller
        # would take past the button.
        _set_status(win, "A threshold curve is running — press Stop first, or "
                         "wait for it to finish.")
        return
    # Re-render first, so the pixels handed to StarDist are the ones the current
    # widget values produce. Without it a control edited since the last render
    # would go into ``_seg_key`` while the frame still held the previous
    # settings — labels tagged as describing settings they were not computed
    # under, which is the exact confusion ``seg_key`` exists to prevent. Cheap:
    # the correction is memoized, so an unchanged frame costs a blit.
    playground_on_change(ctx)
    arr, note = _segmentation_frame(ctx)
    if arr is None:
        _set_status(win, note)
        return
    st.seg_stage_note = note
    st.seg_live = True
    st.seg_running = True
    key = _seg_key(ctx)
    _set_status(win, "StarDist: segmenting… (the first run of a session also "
                     "loads TensorFlow — ~10-30 s, and it stays resident)")
    # Indeterminate: one frame's inference has no interior milestones to count,
    # and the wait is dominated by a one-off model load whose length depends on
    # the machine. A percentage here would be invented.
    _show_progress(ctx, 0)

    def _on_stage(name: str) -> None:
        # The model-load phase is the long one and happens once per session;
        # reporting it identically to the segmentation leaves the first Segment
        # looking like a hang.
        _set_status(win, f"StarDist: {name}…")

    def _on_done(labels) -> None:
        _hide_progress(ctx)
        adopt_labels(ctx, labels, key)

    def _on_failed(msg: str) -> None:
        # Hidden here too, which is the whole point of doing it per branch: the
        # commonest failure in a fresh environment is "StarDist is not
        # installed", and a bar still sweeping under that message would say the
        # work continues.
        _hide_progress(ctx)
        st.seg_running = False
        st.seg_labels = None
        st.seg_key = None
        st.seg_status = f"StarDist failed: {msg}"
        playground_on_change(ctx)

    ctx.runtime.playground.seg_bridge = request_stardist_labels(
        arr, prob_thresh=st.seg_prob_thresh, nms_thresh=st.seg_nms_thresh,
        on_done=_on_done, on_failed=_on_failed, on_stage=_on_stage)


def _sweep_subject(ctx) -> str:
    """What the sweep measured, for the figure's own title.

    A loose image names its file; a dataset frame names the four things that
    address it. Without this, three consecutive sweeps repaint the same window
    into three indistinguishable pictures — and the window has a Save button,
    so they leave for a lab notebook with no attribution at all.
    """
    st = _st(ctx)
    if st.loose_image_path:
        from pathlib import Path as _Path
        return _Path(st.loose_image_path).name
    parts = [st.channel, st.well,
             f"FOV {st.fov}" if st.fov else None, st.timepoint]
    return " · ".join(str(p) for p in parts if p)


def _sweep_key(ctx) -> tuple:
    """Identity of the pixels a threshold curve describes.

    Two halves, and each covers the other's blind spot. ``_seg_key`` carries
    the correction, its parameters, the background well and the NMS threshold
    — everything that changes the pixels without changing which frame they
    came from — minus the probability threshold, which the sweep varies by
    design. ``_sweep_subject`` carries the address, read straight off the
    selectors: ``_seg_key``'s own frame identity is
    ``ctx.runtime.playground.frame_key``, which only the render fan-out
    refreshes, so a key built from it alone is stale in exactly the window
    where a selector has moved and nothing has repainted yet.
    """
    return (_sweep_subject(ctx), _seg_key(ctx, with_prob_thresh=False))


def _set_sweep_buttons(win, *, running: bool) -> None:
    """Offer Stop while a sweep runs, and not the sweep button twice.

    Done here, explicitly, rather than through ``playground_on_change``: that
    fan-out reflects the *frame*, and nothing in it has ever looked at
    ``seg_running`` either. Describing this as handled by a fan-out that does
    not handle it is the branch-that-exists mistake (CLAUDE.md §7.7), and the
    symptom would be a dead Stop button and a second sweep started over the
    first.
    """
    btn = getattr(win, "_playground_sweep_btn", None)
    stop = getattr(win, "_playground_sweep_stop_btn", None)
    seg = getattr(win, "_playground_segment_btn", None)
    if seg is not None:
        # Segment and the sweep share the session's one model — see
        # ``services.frame_preview._MODEL_LOCK`` for what a second thread in
        # there costs, and why waiting for it is not an acceptable answer for
        # a button press.
        seg.setEnabled(not running)
    if btn is not None:
        btn.setEnabled(not running)
    if stop is not None:
        stop.setVisible(running)
        stop.setEnabled(running)


def playground_sweep_now(ctx) -> None:
    """Sweep the probability threshold over the displayed frame, on a worker.

    Button-driven for the same reason ``playground_segment_now`` is, and more
    so: a sweep is *M* segmentations, so it is the longest thing this tab can
    start. It runs on the **corrected** frame, the one segmentation runs on, so
    the curve and the Segment button describe the same pixels.

    The result is a curve, never a recommendation — see
    :mod:`review.domain.threshold_sweep` for the measurement behind that.
    """
    from services.frame_preview import model_prob_threshold
    from review.domain.threshold_sweep import (
        NOT_SWEPT_FLAT, curve_from_counts, sweep_grid,
    )
    st = _st(ctx)
    win = ctx.window
    if st.sweep_running:
        return
    if st.seg_running:
        _set_status(win, "A segmentation is still running — wait for it to "
                         "finish before sweeping.")
        return
    # Same re-render as the Segment path, and for the same reason: the pixels
    # swept must be the ones the current widget values produce.
    playground_on_change(ctx)
    arr, note = _segmentation_frame(ctx)
    if arr is None:
        _set_status(win, note)
        _set_sweep_buttons(win, running=False)
        return

    grid = sweep_grid()
    # Captured HERE, at dispatch, not when the sweep finishes. The tab stays
    # fully interactive for the minutes a sweep takes — nothing disables the
    # frame selectors or the threshold boxes — so a subject read in the
    # completion callback names whatever the user has clicked on since, the
    # figure is titled with a frame it never saw, and the staleness check
    # compares that title against itself and finds nothing. Same for the
    # user's own threshold: read late, the dashed line marks a value that was
    # never the one in force.
    subject = _sweep_subject(ctx)
    current = st.seg_prob_thresh
    # The whole identity, not just the address. A sweep is only valid for the
    # pixels it ran on, and the correction, its parameters, the background
    # well and the NMS threshold all decide those — NMS most sharply, since it
    # moves every count on the curve and sits three rows above the button. The
    # probability threshold is the one component left out, because the sweep
    # varies it by design.
    st.sweep_key = _sweep_key(ctx)
    st.sweep_running = True
    st.sweep_stop = False
    st.sweep_status = f"Threshold curve: 0 of {len(grid)}…"
    _set_sweep_buttons(win, running=True)
    _set_status(win, "Threshold curve: sweeping… (the first run of a session "
                     "also loads TensorFlow — ~10-30 s, and it stays resident)")
    _show_progress(ctx, 0)

    def _on_progress(done: int, total: int) -> None:
        st.sweep_status = f"Threshold curve: {done} of {total}…"
        _set_status(win, st.sweep_status)

    def _finish(counts) -> None:
        _hide_progress(ctx)
        st.sweep_running = False
        _set_sweep_buttons(win, running=False)
        # ``None`` means the frame was refused rather than swept — it has no
        # dynamic range, so the network was never run on it. Nineteen zeros
        # would say the network ran everywhere and found nothing, which is a
        # different statement and the one the user would act on.
        not_swept = NOT_SWEPT_FLAT if counts is None else ""
        counts = list(counts or ())
        curve = curve_from_counts(
            grid[:len(counts)], counts, not_swept=not_swept,
            current=current,
            # Read off the model that was just loaded to run the sweep, not
            # written down: a literal here would be a fourth copy of a number
            # that lives in the weights' own thresholds.json.
            model_default=model_prob_threshold(),
            subject=subject,
            requested=len(grid), requested_span=(grid[0], grid[-1]))
        st.sweep_curve = curve
        # A new curve has no picked point: a ring carried over from the last
        # one would mark a threshold this measurement never had clicked.
        st.sweep_picked = None
        # A sweep the user stopped is still evidence, and saying how far it got
        # is the difference between a partial curve and a wrong one.
        # ``describe`` already says "Stopped after N of M ... so far" when the
        # sweep was cut short, and it is the same sentence the figure carries.
        # Prefixing a second one here made the status line say it twice.
        st.sweep_status = curve.describe()
        if note:
            st.sweep_status = f"{st.sweep_status} — {note}"
        _show_sweep_curve(ctx)
        # ``playground_on_change`` rebuilds the whole read-out, and every one
        # of its exits goes through ``_set_frame_status``, which appends
        # ``_describe_sweep``. Writing the line here as well would be written
        # and then overwritten by the same value — and was, for a while, the
        # other way round.
        playground_on_change(ctx)

    def _on_failed(msg: str) -> None:
        _hide_progress(ctx)
        st.sweep_running = False
        _set_sweep_buttons(win, running=False)
        st.sweep_curve = None
        st.sweep_status = f"Threshold curve failed: {msg}"
        playground_on_change(ctx)

    ctx.runtime.playground.sweep_bridge = _worker.request_threshold_sweep(
        arr, grid, nms_thresh=st.seg_nms_thresh, on_done=_finish,
        on_failed=_on_failed, on_progress=_on_progress,
        should_stop=lambda: bool(st.sweep_stop))


def _show_sweep_curve(ctx) -> None:
    """Open or repaint the curve window, with clicks wired to a pick."""
    st = _st(ctx)
    _sweep_view.show_threshold_curve(
        ctx, st.sweep_curve, on_pick=lambda t: playground_sweep_pick(ctx, t),
        picked=st.sweep_picked)


def playground_sweep_pick(ctx, threshold: float) -> None:
    """A point clicked on the threshold curve: segment the frame at it.

    The curve answers "how many", and the question a user is actually asking
    is "which ones" — so a click turns a point on the plot into outlines on the
    image. The picked value is written **into the Probability box**, not held
    beside it, and the Segment button's own path then runs: the box stays the
    one source of truth for the threshold in force, the read-out names it
    (``prob=…``) exactly as it does after a typed value, and the labels are
    keyed on it, so typing a different number afterwards marks them stale the
    usual way rather than leaving outlines from a threshold no longer shown.

    Refused, with a sentence, when the curve was measured on other pixels
    (picking a threshold off one frame's curve and showing it on another is
    the substitution the stale check exists to name) and while either worker
    is busy — both reach the session's one model. Nothing changes in any of
    those cases, including the box.
    """
    st = _st(ctx)
    win = ctx.window
    curve = st.sweep_curve
    if curve is None or not getattr(curve, "points", None):
        return
    if st.sweep_running or st.seg_running:
        _set_status(win, "Still running — wait for it to finish before "
                         "picking a threshold off the curve.")
        return
    if st.sweep_key is not None and st.sweep_key != _sweep_key(ctx):
        _set_status(win, "⚠ This threshold curve was measured on a different "
                         "frame or settings than the one on screen — sweep "
                         "again before picking from it.")
        return
    threshold = float(threshold)
    st.seg_prob_text = f"{threshold:g}"
    apply_seg_texts(st)
    refresh_controls(ctx)
    st.sweep_picked = threshold
    _show_sweep_curve(ctx)
    playground_segment_now(ctx)
    if st.seg_running:
        _set_status(win, f"StarDist: segmenting at prob={threshold:g}, picked "
                         f"on the threshold curve…")


def playground_sweep_stop(ctx) -> None:
    """Ask a running sweep to stop after the threshold it is on.

    Sets a flag the worker polls rather than killing the thread: the counts
    gathered so far are returned and drawn, because a partial curve the user
    asked for is evidence and throwing it away spends their wait for nothing.
    """
    _st(ctx).sweep_stop = True


def playground_open_loose_image(ctx, path: str) -> None:
    """Adopt *path* as the frame, leaving dataset mode."""
    st = _st(ctx)
    st.loose_image_path = str(path) or None
    st.seg_labels = None
    st.seg_key = None
    st.last_correction_key = None
    st.last_corrected_arr = None
    playground_on_change(ctx)


def playground_clear_loose_image(ctx) -> None:
    """Drop the loose image and go back to the dataset-driven frame."""
    st = _st(ctx)
    st.loose_image_path = None
    st.seg_labels = None
    st.seg_key = None
    st.last_correction_key = None
    st.last_corrected_arr = None
    playground_on_change(ctx)


def _event_xy(event):
    try:
        pos = event.position()          # Qt6 QMouseEvent
        return float(pos.x()), float(pos.y())
    except AttributeError:
        return float(event.x()), float(event.y())


def playground_pan_press(ctx, event) -> None:
    """Record the drag origin so the next moves pan relative to it."""
    st = _st(ctx)
    mx, my = _event_xy(event)
    ctx.runtime.playground.pan_drag = (mx, my, float(st.pan_x), float(st.pan_y))


def playground_pan_move(ctx, event) -> None:
    """Pan the image by the drag delta (view is kept in state, so it persists
    across source/parameter changes)."""
    drag = getattr(ctx.runtime.playground, "pan_drag", None)
    if drag is None:
        return
    st = _st(ctx)
    mx, my = _event_xy(event)
    sx, sy, ox, oy = drag
    st.pan_x = ox + (mx - sx)
    st.pan_y = oy + (my - sy)
    render_playground_display(ctx)


def playground_hover(ctx, event) -> None:
    """Show a tooltip with the hovered pixel's intensity in the displayed frame."""
    st = _st(ctx)
    win = ctx.window
    arr = st.display_arr
    disp = getattr(win, "_playground_disp", None)
    label = getattr(win, "_playground_image_label", None)
    if arr is None or disp is None or label is None:
        return
    a = np.asarray(arr)
    nw, nh, iw, ih = disp["nw"], disp["nh"], disp["iw"], disp["ih"]
    mx, my = _event_xy(event)
    # The pixmap is centred in the (possibly larger) label.
    off_x = max(0, (label.width() - nw) // 2)
    off_y = max(0, (label.height() - nh) // 2)
    px = int((mx - off_x) * iw / max(nw, 1))
    py = int((my - off_y) * ih / max(nh, 1))
    text = pixel_text(a, px, py)
    if text is None:
        return
    from PySide6.QtGui import QCursor
    from PySide6.QtWidgets import QToolTip
    QToolTip.showText(QCursor.pos(), text)


# ── the other threshold this tab helps choose ───────────────────────────────


def _correction_subject(ctx) -> str:
    """The correction the measured pixels went through, for the figure's title.

    The subject already named the channel, well, FOV, timepoint and mask
    provenance — and **not** the corrections, which change the value. Measured
    against the raw frame, five of the seven correction methods move
    ``edge_focus`` by 2.6 % or less, but ``fft_bandpass`` moves it **1.27x**.
    So a saved figure could not be told from one measured on a
    differently-corrected frame, in the one case where that matters most.
    """
    st = _st(ctx)
    flat = str(st.flatfield_mode or "none")
    back = str(st.background_method or "none")
    return f"flat-field {flat} · background {back}"


def _nuclear_token(ctx) -> str:
    """The channel the pipeline measured focus on, lowercased, or ``""``."""
    info = getattr(ctx.state.dataset, "pipeline_info", None) or {}
    return str(info.get("nuclear_token") or "").strip().lower()


def _focus_caveats(ctx) -> tuple[str, ...]:
    """What is true of this curve and would mislead a reader who did not know.

    **The channel.** This tab measures whatever channel is selected here, with
    this tab's own Correction dropdowns — which is the tab's whole purpose,
    tuning a channel's corrections and seeing the result. The ``qc_edge_focus``
    column that Cell Gating's cut applies to is always the **nuclear** channel
    with the run's settings. Measured on identical optics, geometry and mask,
    a dim textured reporter reads 1.78x the nuclear channel's median with an
    eightfold p5-p95 spread, so a cut read off the wrong channel's curve and
    typed into Cell Gating can exclude every cell in the nuclear population.
    Nothing on the figure said so; the channel appeared in the title, where it
    reads as provenance rather than as a warning.

    **The column.** This measurement comes from pixels, not from the CSV, so
    the curve draws perfectly well for a dataset that carries no focus column
    at all — cut marked, counts live — and the number a user takes from it
    cannot be applied to anything without re-running the plate. Cell Gating
    says that; this did not, which is the "a number with no way to act on it"
    the user asked about.

    Neither is a refusal. Both curves are real measurements, and the tab is
    entitled to draw them; what is qualified is what may be concluded.
    """
    from pipeline.field_quality_record import FOCUS_COLUMN

    st = _st(ctx)
    out: list[str] = []

    nuclear = _nuclear_token(ctx)
    shown = str(st.channel or "").strip().lower()
    if nuclear and shown and shown != nuclear:
        out.append(
            f"Measured on {shown.upper()}. The cut in Cell Gating applies to "
            f"the {nuclear.upper()} channel the run measured, whose values "
            f"differ — do not carry this number across without checking it "
            f"against {nuclear.upper()}.")

    from review.data.focus_gate import focus_measured_on

    measured_on = focus_measured_on(ctx)
    if measured_on:
        out.append(
            f"The cut in Cell Gating applies to focus measured {measured_on}, as the run measured it. This curve is "
            f"measured on the frame shown here, which can be on another scale.")

    # Read off any cached well: the column is written for every row or for
    # none, so one frame answers it. ``None`` (nothing cached yet) says
    # nothing rather than guessing, the same three-answer rule the Cell
    # Gating panel follows.
    cache = getattr(ctx.state.dataset, "cache", None) or {}
    frames = [df for df in cache.values() if df is not None and len(df)]
    if frames and not any(FOCUS_COLUMN in getattr(df, "columns", ())
                          for df in frames):
        out.append(
            "This dataset carries no per-cell focus column, so a cut chosen "
            "here cannot be applied to it. Re-run with Analyze ▸ Quality "
            "Control ▸ Measure per-cell focus to record one.")
    return tuple(out)


def playground_focus_now(ctx) -> None:
    """Draw the per-cell focus distribution for the frame on screen.

    The sibling of :func:`playground_sweep_now` for the *other* number this
    application asks a user to pick, and deliberately much cheaper: the sweep
    is M segmentations, while this is one measurement per outline over a mask
    that already exists. It runs on the GUI thread for that reason — measured,
    a few hundred nuclei on a 2048² frame is well inside a repaint — and a
    worker would buy nothing but a second staleness problem.

    It measures **the mask the overlay is currently showing**, through
    :func:`_mask_source`, so the outlines a user can see and the values they
    are about to threshold on are the same objects. A pipeline mask is as
    valid a subject as a live segmentation here — this is a question about
    focus, not about detection — but which one was used goes into the figure's
    title, because a mask that cannot respond to the Correction controls and
    one that can are different evidence.

    Like the threshold curve, it recommends nothing. See
    :mod:`review.domain.focus_distribution` for the measurement that refused
    to, which is sharper than the sweep's: the obvious automatic rule discards
    two fifths of a clean plate's good cells and keeps three quarters of a
    uniformly defocused one's bad ones, with nothing able to tell the two
    apart.
    """
    from review.domain.focus_distribution import (
        NO_CELLS, distribution_from_values,
    )

    st = _st(ctx)
    win = ctx.window
    # Same re-render as the sweep and Segment paths: the pixels measured must
    # be the ones the current widget values produce.
    playground_on_change(ctx)
    arr, note = _segmentation_frame(ctx)
    mask, provenance = _mask_source(ctx)
    if arr is None:
        _set_status(win, note)
        return
    if mask is None:
        # Not an error and not an empty plot: the user pressed a button and is
        # owed the reason, and "there is no mask on screen" is a different
        # statement from "no outline could be measured".
        dist = distribution_from_values((), subject=_sweep_subject(ctx),
                                        declined=NO_CELLS)
        _focus_view.show_focus_distribution(ctx, dist)
        return

    from pipeline.field_quality import cell_focus_by_label

    values = list(cell_focus_by_label(arr, mask).values())
    params = getattr(getattr(ctx.state, "qc", None), "params", None)
    # The user's OWN cut, from the gate that will actually apply it, rather
    # than a number this tab keeps of its own. Two copies of a threshold is
    # how the plot comes to mark a line the filter is not using.
    cut = None if params is None else params.focus_min
    subject = _sweep_subject(ctx)
    # Which mask, in the title: a pipeline mask and a live segmentation are
    # different evidence and the plot is savable.
    subject = f"{subject} · {provenance}" if subject else provenance
    subject = f"{subject} · {_correction_subject(ctx)}"
    dist = distribution_from_values(values, cut=cut, subject=subject,
                                    caveats=_focus_caveats(ctx))
    st.focus_distribution = dist
    _focus_view.show_focus_distribution(ctx, dist)
    _set_status(win, dist.describe())


# ── Nanowell array: the Analyze settings a well implies ─────────────────────
# Two sources, the same measurement (``nanowell_compute``): one well's raw
# archive, stitched as a run stitches it, or the frame on screen at a pixel size
# the user gives. Both run off the GUI thread — stitching and the contrast search
# take seconds on a real well — and land in ``nanowell_view``'s window.

def _set_nanowell_busy(ctx, busy: bool) -> None:
    ctx.runtime.playground.nanowell_running = busy
    for attr in ("_playground_nw_archive_btn", "_playground_nw_frame_btn"):
        btn = ctx.widgets.get_or_none(attr)
        if btn is not None:
            btn.setEnabled(not busy)


def _start_nanowell_search(ctx, job, what: str) -> None:
    """Run *job()* (returning a ``NanowellSuggestion``) off the GUI thread and show the result."""
    from core.worker_bridge import run_off_thread

    if getattr(ctx.runtime.playground, "nanowell_running", False):
        _set_status(ctx.window, "A nanowell search is already running.")
        return
    _set_nanowell_busy(ctx, True)
    _set_status(ctx.window, f"Searching {what} for a nanowell array…")

    def _done(suggestion) -> None:
        _set_nanowell_busy(ctx, False)
        _set_status(ctx.window, "Nanowell array found: the suggested Analyze settings are in its window."
                    if suggestion.ok else f"No nanowell array: {suggestion.reason}")
        _nanowell_view.show_nanowell_suggestion(ctx, suggestion)

    def _failed(message: str) -> None:
        _set_nanowell_busy(ctx, False)
        _set_status(ctx.window, f"The nanowell search failed: {message}")

    # Held on the runtime slice: a collected bridge never delivers.
    ctx.runtime.playground.nanowell_bridge = run_off_thread(job, on_done=_done, on_failed=_failed)


def playground_nanowell_archive_dir(ctx) -> tuple[str, str]:
    """``(folder, file)`` to open the archive picker at: the loaded dataset's ``in/``, on the selected well's
    archive when it has one; ``("", "")`` with no dataset."""
    from review.data.image_discovery import find_plain_well_zips_in_dir

    in_dir = getattr(ctx.state.dataset, "in_dir", None)
    if not in_dir or not Path(in_dir).is_dir():
        return "", ""
    well = _st(ctx).well
    zips = find_plain_well_zips_in_dir(Path(in_dir), well) if well else []
    return str(in_dir), (str(zips[0]) if zips else "")


def playground_nanowell_from_archive(ctx, path: str) -> None:
    """Stitch the well archive at *path* and suggest the Nanowells settings for its array."""
    from domain.image_identity import load_schema

    nc = _nanowell_compute

    path = Path(path)
    fields = sep = z_spec = None
    in_dir = getattr(ctx.state.dataset, "in_dir", None)
    if in_dir and Path(in_dir).resolve() == path.parent.resolve():
        # The loaded dataset's own archive: read its names with the dataset's filename schema, and locate its tiles
        # as its own run did (its Z handling; none when it recorded none).
        info = getattr(ctx.state.dataset, "pipeline_info", None) or {}
        schema = load_schema(info)
        fields, sep = schema.fields, schema.sep
        z_spec = ZSpec.from_block(info.get("z")) or nc.DATASET_READ_PAGE_0

    def job():
        montage = nc.montage_from_archive(path, fields=fields, sep=sep, z_spec=z_spec)
        if not montage.ok:
            return nc.NanowellSuggestion(False, montage.reason, source=path.name)
        suggestion = nc.suggest_from_image(
            montage.image, montage.um_per_px, covered=montage.covered, record_places_tiles=True,
            source=f"well {montage.well} ({path.name}), {montage.channel} at {montage.timepoint}, stitched")
        suggestion.facts = montage.facts + suggestion.facts
        suggestion.notes = montage.notes + suggestion.notes
        return suggestion

    _start_nanowell_search(ctx, job, path.name)


def playground_nanowell_from_frame(ctx) -> None:
    """Suggest the Nanowells settings from the raw frame on screen, at the pixel size typed beside the button."""
    nc = _nanowell_compute

    win = ctx.window
    edit = ctx.widgets.get_or_none("_playground_nw_px_edit")
    text = edit.text().strip() if edit is not None else ""
    try:
        px = float(text)
    except ValueError:
        px = float("nan")
    if not (np.isfinite(px) and px > 0):
        _set_status(win, "Type the frame's pixel size (µm per pixel) beside From this frame: every length the "
                         "search reports is measured in it.")
        return
    raw, label, _key = _resolve_frame(ctx)
    if raw is None:
        _set_status(win, label)
        return
    image = np.array(raw, dtype=np.float32)        # a copy: the worker must not share the cache's array
    if image.ndim != 2:
        _set_status(win, f"{label} is not a single 2-D plane, so no array can be searched in it.")
        return
    _start_nanowell_search(
        ctx, lambda: nc.suggest_from_image(image, px, source=f"{label} at {px:g} µm per pixel"), label)
