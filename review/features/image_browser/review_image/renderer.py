"""Review-image preview pipeline (image load → render → display).

Extracted from ``ReviewApp`` so the GUI class no longer owns image
decoding, boundary computation, or pixmap composition. Each function takes
``app`` (ReviewApp) for state access.
"""

from __future__ import annotations

import html as _html
import logging
from dataclasses import dataclass

from ui import theme
from util.fov import sort_key as fov_sort_key
from PySide6.QtCore import Qt
from PySide6.QtGui import QImage, QPixmap

from core import debug_flags as _debug_flags
from review.data.data_loading import extract_well_token as _extract_well_token
from review.data.mask_source import edit_frame_mask, mask_signature
from review.data.volume_mask import is_volume, look_only, shown_plane
from review.domain.z_view import (
    EDIT_LOOK_ONLY, NO_FOCUS_RECORD, STAGE_NAMES, THRESHOLD_LOOK_ONLY, ZRead, ZView, is_look_only, is_measured_plane,
    look_only_reason, ragged_text, volume_default_plane,
)
# collect.py is the (Qt-free) data half of this feature and never imports the
# renderer, so these resolve at module scope — no deferred cycle-break needed.
from review.features.image_browser.review_image.collect import (
    EXCLUSION_LAYERS,
    flatfield_field_async,
    review_build_exclusion_reasons,
    review_build_include_map,
    review_build_mfi_map,
    review_build_size_class_map,
    review_build_threshold_map,
    review_collect_timepoints,
    review_norm_fov,
    review_resolve_image_refs,
)
from review.features.image_browser.review_image.worker import request_decode

_logger = logging.getLogger("review")

try:
    import numpy as _np
    _NP_AVAILABLE = True
except ImportError:
    _np = None  # type: ignore[assignment]
    _NP_AVAILABLE = False

try:
    from PIL import Image as _PILImage
    _PIL_AVAILABLE = True
except ImportError:
    _PIL_AVAILABLE = False


def update_preview(win, well_label: str | None) -> None:
    """Legacy win-typed entry: bridge to the ctx-native preview pipeline.

    Kept so the still-win callers (registry ``_activate_segmentation``,
    ``preview_view``, ``channel_state_controller``) call it unchanged.
    """
    update_preview_ctx(win._ctx, well_label)


def update_preview_ctx(ctx, well_label: str | None) -> None:
    """Load images for *well_label* and render the inline montage.

    Same re-entry guard as refresh_review_image: update_preview drives the FOV
    combo, whose signal handler calls back into the review-image refresh path,
    which can re-enter update_preview through the channel / well plate callbacks.
    """
    if ctx.state.preview.update_in_progress:
        return
    ctx.state.preview.update_in_progress = True
    try:
        _update_preview_impl(ctx, well_label)
    finally:
        ctx.state.preview.update_in_progress = False


def _update_preview_impl(ctx, well_label: str | None) -> None:
    # Local imports keep this module standalone-importable without paying
    # the cost of dragging in runtime_app at module load time.
    from review.core.ui_helpers import set_combo_values as _set_combo_values

    widgets = ctx.widgets
    state = ctx.state
    # Switching wells keeps the current zoom/pan — browsing well-to-well
    # shouldn't snap the view back to fit each time. (FOV / timepoint / channel
    # changes go through refresh_review_image directly and still reset.)
    state.review_image.preserve_view_on_refresh = True

    channel_switch_debug = _debug_flags.review_image_channel_switch_debug_enabled()
    if well_label is None:
        well_lbl = widgets.get_or_none("_preview_well_lbl")
        if well_lbl is not None:
            well_lbl.setText("No well selected")
        ri_well_lbl = widgets.get_or_none("_review_image_well_lbl")
        if ri_well_lbl is not None:
            ri_well_lbl.setText("No well selected")
        fov_menu = widgets.get_or_none("_review_image_fov_menu")
        if fov_menu is not None:
            _offer(fov_menu, [], _set_combo_values)
        tp_menu = widgets.get_or_none("_review_image_tp_menu")
        if tp_menu is not None:
            _offer(tp_menu, [], _set_combo_values)
        state.preview.fluor = state.preview.overlay = state.preview.mask = {}
        status = widgets.get_or_none("_review_image_status")
        if status is not None:
            status.setText("Select a well in the left panel.")
        if channel_switch_debug:
            _logger.debug("[RI-CHSW step 4] update_preview early return: no well selected")
        return

    tok = _extract_well_token(well_label) or well_label
    well_lbl = widgets.get_or_none("_preview_well_lbl")
    if well_lbl is not None:
        well_lbl.setText(tok)
    ri_well_lbl = widgets.get_or_none("_review_image_well_lbl")
    if ri_well_lbl is not None:
        ri_well_lbl.setText(tok)

    active_image_channel = ""
    try:
        active_image_channel = str(state.channel.active_image_channel or "").strip().lower()
        if channel_switch_debug:
            _logger.debug(
                "[RI-CHSW step 4] update_preview start well=%r active_channel=%r",
                well_label, active_image_channel,
            )
        fluor, overlay, mask, tophat_fluor = state.images.images_for_well(
            well_label, active_image_channel)
    except Exception as _exc:
        _logger.exception("Unexpected error searching images for %r: %s", well_label, _exc)
        fluor, overlay, mask, tophat_fluor = {}, {}, {}, {}
    state.preview.fluor = fluor
    state.preview.overlay = overlay
    state.preview.mask = mask
    state.preview.tophat_fluor = tophat_fluor
    if channel_switch_debug:
        _logger.debug(
            "[RI-CHSW step 4] update_preview refs loaded well=%r active_channel=%r fluor=%d tophat=%d overlay=%d mask=%d",
            well_label, active_image_channel,
            len(fluor), len(tophat_fluor), len(overlay), len(mask),
        )

    all_fovs = sorted(
        {
            fov_norm
            for refs in (fluor, overlay, mask, tophat_fluor)
            for (fov, _tp) in refs.keys()
            for fov_norm in [review_norm_fov(fov)]
            if fov_norm
        },
        key=fov_sort_key,
    )
    if channel_switch_debug:
        fov_var = widgets.get_or_none("_preview_fov_var")
        _logger.debug(
            "[RI-CHSW step 4] update_preview candidate_fovs=%s selected_fov_before=%r",
            all_fovs,
            fov_var.currentText() if fov_var is not None else "—",
        )

    if not (fluor or overlay or mask or tophat_fluor):
        tok = _extract_well_token(well_label) or well_label
        dirs = f"in={state.dataset.in_dir}  out={state.dataset.data_dir}"
        msg = f"No images found for {tok}. Searched: {dirs}"
        _logger.warning(msg)
        # An empty result and a scan that failed before it read anything are two
        # different answers, and this path used to leave the *previous* well's
        # status text on screen for both — so the canvas showed one well and the
        # line beneath it described another. Say which of the two happened, here,
        # where the draw that would normally rewrite the line never runs.
        status = widgets.get_or_none("_review_image_status")
        if status is not None:
            shortfall = _scan_shortfall_suffix(ctx)
            status.setText(
                (f"No images could be read for {tok}.{shortfall}") if shortfall
                else f"No images found for {tok}. Searched: {dirs}"
            )
        return

    fov_menu = widgets.get_or_none("_review_image_fov_menu")
    if fov_menu is not None:
        _offer(fov_menu, all_fovs, _set_combo_values)

    if channel_switch_debug:
        _logger.debug("[RI-CHSW step 4->6] triggering refresh_review_image after preview reload")
    refresh_review_image_ctx(ctx)


def refresh_review_image_ctx(ctx) -> None:
    """ctx-native entry point for the Review Image refresh.

    A8 D4: the whole draw web (``collect`` data helpers + the pixmap-service
    leaves) is ctx-native, so this walks ``ctx`` directly — no app bridge. The
    re-entry guard flag lives on the review-image runtime scratch.
    """
    from review.core.ui_helpers import set_combo_values as _set_combo_values

    if ctx.runtime.review_image.label is None:
        return
    # Re-entry guard: refresh_review_image programmatically updates the
    # FOV / TP combos, whose currentIndexChanged signal re-invokes this
    # function. Without the guard, a Review-CSV double-click that walks
    # tab/sub-tab/FOV/TP all at once can stack signal callbacks deep
    # enough to trip RecursionError. Skip the nested call -- the outer
    # invocation will redraw with the final state.
    if ctx.runtime.review_image.refresh_in_progress:
        return
    ctx.runtime.review_image.refresh_in_progress = True
    try:
        _refresh_review_image_impl(ctx, _set_combo_values, channel_switch_debug=_debug_flags.review_image_channel_switch_debug_enabled(), image_load_debug=_debug_flags.review_image_load_debug_enabled())
    finally:
        ctx.runtime.review_image.refresh_in_progress = False


def refresh_review_image(win) -> None:
    """App-native compatibility entry — bridge to the ctx-native refresh.

    Kept so the many still-win callers (renderer toggles, controller cell
    edits, crop / registry / preview-panel / channel-switch handlers) invoke it
    unchanged; the body reaches the context via ``win._ctx`` (the win→ctx
    direction), never the ``win``-escape-hatch field on the context."""
    refresh_review_image_ctx(win._ctx)


#: What an FOV or Timepoint picker reads with nothing to offer: an empty, disabled picker saying so, not a "—" item
#: that could be chosen and was read back as a sentinel (#1385 review row F11c).
NONE_TO_PICK = "none"


def _offer(menu, values, set_values) -> None:
    """Fill an FOV or Timepoint picker with *values*, or empty and disable it with :data:`NONE_TO_PICK`."""
    set_values(menu, list(values or []))
    if hasattr(menu, "setPlaceholderText"):
        menu.setPlaceholderText(NONE_TO_PICK)
    if hasattr(menu, "setEnabled"):
        menu.setEnabled(bool(values))
    # A combo with a placeholder keeps no item current after it is filled (index -1), where an empty one picks
    # the first: pick it, quietly, as filling it always did.
    if values and hasattr(menu, "currentIndex") and menu.currentIndex() < 0:
        blocked = menu.blockSignals(True)
        try:
            menu.setCurrentIndex(0)
        finally:
            menu.blockSignals(blocked)


def _resolve_review_fov_tp(ctx, widgets, status, _set_combo_values, *, well, channel_switch_debug: bool) -> tuple | None:
    """Resolve + validate the active (fov_raw, fov, tp_raw, tp) for the redraw.

    Drives the FOV/TP combos, normalises both tokens, and writes the abort
    status line + debug log on an invalid selection. Returns the 4-tuple, or
    ``None`` when the FOV or timepoint is missing (caller then aborts the draw).
    Split out of ``_refresh_review_image_impl`` to keep that orchestrator's
    cyclomatic complexity in check (A8 D4)."""
    from review.core.ui_helpers import norm_timepoint as _norm_timepoint

    fov_raw = ""
    fov_menu = widgets.get_or_none("_review_image_fov_menu")
    if fov_menu is not None:
        fov_raw = str(fov_menu.currentText() or "").strip()
    if not fov_raw:
        fov_var = getattr(ctx.window, "_preview_fov_var", None)
        if fov_var is not None:
            fov_raw = str(fov_var.currentText() or "").strip()
    fov = review_norm_fov(fov_raw)
    if not fov_raw or not fov:
        if status is not None:
            status.setText("No FOV selected.")
        if channel_switch_debug:
            _logger.debug(
                "[RI-CHSW step 6] refresh_review_image aborted: invalid fov raw=%r norm=%r",
                fov_raw, fov,
            )
        return None

    tp_values = review_collect_timepoints(ctx, fov)
    if channel_switch_debug:
        _logger.debug(
            "[RI-CHSW step 6] refresh_review_image start well=%r selected_fov_raw=%r normalized_fov=%r active_channel=%r",
            well, fov_raw, fov, ctx.state.channel.active_image_channel,
        )
    tp_menu = widgets.get_or_none("_review_image_tp_menu")
    _offer(tp_menu, tp_values, _set_combo_values)
    if tp_values and tp_menu.currentText() not in tp_values:
        tp_menu.setCurrentText(tp_values[0])
    tp_raw = str(tp_menu.currentText() or "").strip()
    tp = _norm_timepoint(ctx, tp_raw)
    if not tp_raw or not tp:
        if status is not None:
            status.setText("No timepoint selected.")
        if channel_switch_debug:
            _logger.debug(
                "[RI-CHSW step 6] refresh_review_image aborted: invalid timepoint raw=%r norm=%r",
                tp_raw, tp,
            )
        return None
    return fov_raw, fov, tp_raw, tp


def _refresh_review_image_impl(ctx, _set_combo_values, *, channel_switch_debug: bool, image_load_debug: bool) -> None:
    from review.core.channel_state_controller import (
        get_all_fluor_gates, on_cutoff_for_column,
    )

    widgets = ctx.widgets
    state = ctx.state
    # First, so every early return below leaves the stepper and the cell tools right for the shown view: greyed with their
    # reason while it is a plane or a projection, and put back when it is not. Whether a tool can act on a *measured* frame
    # depends on that frame's label map, which an early return never reads; a drawn frame sets that itself.
    apply_threshold_look_only(ctx)
    sync_cell_tools_to_view(ctx)
    well = state.preview.selected_well
    status = widgets.get_or_none("_review_image_status")
    if well is None:
        if channel_switch_debug:
            _logger.debug("[RI-CHSW step 6] refresh_review_image aborted: no selected well")
        return

    resolved = _resolve_review_fov_tp(
        ctx, widgets, status, _set_combo_values,
        well=well, channel_switch_debug=channel_switch_debug,
    )
    if resolved is None:
        return
    fov_raw, fov, tp_raw, tp = resolved

    fluor_ref, mask_ref = review_resolve_image_refs(ctx, fov_raw=fov_raw, tp_raw=tp_raw)
    if image_load_debug:
        fluor_path = getattr(fluor_ref, "full_path_str", str(fluor_ref)) if fluor_ref is not None else None
        mask_path = getattr(mask_ref, "full_path_str", str(mask_ref)) if mask_ref is not None else None
        _debug_flags.debug_with_source(
            _logger, "Review Image load attempt well=%s fov=%s tp=%s fluor_path=%s",
            well, fov, tp, fluor_path,
        )
        _debug_flags.debug_with_source(
            _logger, "Review Image load attempt well=%s fov=%s tp=%s mask_path=%s",
            well, fov, tp, mask_path,
        )
    if fluor_ref is None:
        if status is not None:
            status.setText(
                "No image for the selected FOV / timepoint"
                + ("" if mask_ref is None else " (a label map exists, but nothing to draw it over)") + "."
            )
        apply_look_only(ctx)
        if channel_switch_debug:
            _logger.debug(
                "[RI-CHSW step 6] refresh_review_image missing refs fluor_ref=%r mask_ref=%r",
                fluor_ref, mask_ref,
            )
        return
    # No label map is not "nothing to show": the image is drawn without outlines and the shortfall is said
    # (ARCHITECTURE §6.2l). A nanowell run never writes one.
    no_mask = mask_ref is None
    state.review_image.is_tif = str(getattr(fluor_ref, "name", "")).lower().endswith((".tif", ".tiff"))
    if not _NP_AVAILABLE:
        if status is not None:
            status.setText("Could not render review image (numpy unavailable).")
        return

    try:
        zf = z_frame(ctx, well=well, fov_raw=fov_raw, tp_raw=tp_raw, fluor_ref=fluor_ref)
    except (ValueError, NotImplementedError) as exc:
        # A ``z`` block the decode door refuses (a whole-volume run, a plane run with no plane): the frame is not drawn,
        # and the sentence says why, as the chip does not guess a plane either.
        if status is not None:
            status.setText(f"Could not render review image ({exc})")
        _hide_z_chip(ctx)
        sync_z_bar(ctx, ZFrame(None, 0, None, None, False, False))     # no usable bar either, as for smFISH and the Playground
        return
    sync_z_bar(ctx, zf)
    update_z_chip(ctx, zf, well=well, fov_raw=fov_raw, tp_raw=tp_raw)
    if zf.placeholder:
        _draw_z_placeholder(ctx, status, zf.placeholder)
        return
    # A whole-volume dataset's label image is the stack of the measured planes: its plane view reads the page of the shown
    # plane (by its acquisition index, so a strided run's page is found through the stack's own plane list), a projection draws
    # the union of the cells' footprints, and the corrections made on this plane are the ones applied (§6.14).
    volume = is_volume(ctx)
    volume_plane = shown_plane(zf.read) if volume else None
    # The "flatfield" stage and "raw" stage resolve the SAME raw file ref, so
    # the source mode must be part of the cache key or they would collide.
    image_source = state.review_image.image_source
    cache_key = (
        getattr(fluor_ref, "full_path_str", id(fluor_ref)),
        getattr(mask_ref, "full_path_str", id(mask_ref)),
        image_source,
        # Which plane of a stack, or which reduction of its planes: two planes of one field are two frames.
        zf.read,
        # The saved mask corrections (``review.data.mask_source``): saving one changes the file, so the decoded
        # outline below is read again.
        mask_signature(ctx, well, plane=volume_plane),
    )
    cached = state.review_image.frame_cache
    if cached is not None and cached.get("key") == cache_key:
        fluor_arr = cached["fluor_arr"]
        center = cached["center"]
        boundary = cached["boundary"]
    else:
        # A plane the run did not measure has no corrected image: it is read from the raw member, as the view's outlines are
        # not drawn (the corrected stack and the label stack hold the measured planes only).
        image_ref = zf.raw_ref if volume and zf.unmeasured and zf.raw_ref is not None else fluor_ref
        fluor_raw, why = _decode_frame(ctx, image_ref, zf.read)
        flatfield_pending = False
        mask_raw = None
        footprint_outline = None
        if fluor_raw is not None:
            if no_mask or (volume and zf.unmeasured):
                mask_raw = _np.zeros(_np.shape(fluor_raw)[:2], dtype=_np.int32)
            elif volume:
                mask_raw, footprint_outline, why = _decode_volume_mask(ctx, mask_ref, zf)
            else:
                mask_raw, why = _decode_frame(ctx, mask_ref, None)
        if fluor_raw is None or mask_raw is None:
            if status is not None:
                status.setText(f"Could not render review image ({why}).")
            return
        fluor_arr = _np.asarray(fluor_raw, dtype=_np.float32)
        # Flat-field validation view: apply ONLY the selected flat-field to the
        # raw frame (recomputed on the fly), before any background/top-hat. A
        # no-op when the mode resolves to no field (e.g. flatfield="none").
        if image_source == "flatfield":
            import pipeline.flatfield as _ffc
            field, flatfield_pending = flatfield_field_async(
                ctx, str(state.channel.active_image_channel or ""), fluor_arr, tp, well,
                lambda: refresh_review_image_ctx(ctx))
            fluor_arr = _np.asarray(_ffc.apply_flatfield(fluor_arr, field), dtype=_np.float32)
        center_int = _np.rint(_np.asarray(mask_raw)).astype(_np.int32, copy=False)
        # What the page outlines, hovers and counts is the mask as the saved corrections leave it, while the
        # Tracking feature is in the build; the original image otherwise.
        center_int = edit_frame_mask(ctx, well, fov_raw, tp_raw, center_int, plane=volume_plane)
        padded = _np.pad(center_int, 1, mode="constant", constant_values=0)
        center = padded[1:-1, 1:-1]
        boundary = (center > 0) & (
            (center != padded[:-2, 1:-1]) |
            (center != padded[2:, 1:-1]) |
            (center != padded[1:-1, :-2]) |
            (center != padded[1:-1, 2:])
        )
        if footprint_outline is not None:
            boundary = footprint_outline         # a projection outlines each cell's own footprint, not the max-projected ids
        if not flatfield_pending:      # the frame drawn while the field builds is not the flat-field's: draw it again when it lands
            state.review_image.frame_cache = {
                "key": cache_key,
                "fluor_arr": fluor_arr,
                "center": center,
                "boundary": boundary,
            }

    ic_key = (well, fov, tp, state.review_image.override_version)
    include_by_nid = state.review_image.include_cache.get(ic_key)
    if include_by_nid is None:
        include_by_nid = review_build_include_map(ctx, center, well, fov, tp)
        if len(state.review_image.include_cache) > 32:
            state.review_image.include_cache.clear()
        state.review_image.include_cache[ic_key] = include_by_nid

    # Which layer removed each excluded cell, for the "Why removed" overlay
    # and the hover readout. Built only when the overlay asks for it, since it
    # reads the well's rows; the include map above is derived from the same
    # function, so the two cannot disagree about who is out.
    reasons_by_nid = None
    if getattr(state.review_image, "show_exclusion_layers", False):
        reasons_by_nid = review_build_exclusion_reasons(ctx, center, well, fov, tp)
    # Published for the hover readout. An outline can only be one colour, so
    # the picture can name one layer per cell and no more -- and three
    # docstrings and the button's own tooltip promised a readout that "names
    # every layer that dropped it" while no such readout existed anywhere: the
    # hover emitted position, channel value, cell id and MFI and nothing about
    # exclusion, so a cell failing three layers was a dead end. The tuple
    # ``collect`` goes to the trouble of building was discarded except for
    # ``layers[0]``.
    state.review_image.exclusion_reasons_by_nid = reasons_by_nid

    # Per-cell MFI for the hover tooltip — the displayed channel's
    # {chan}_mean_intensity keyed by nucleus id. Rebuilt each refresh so it
    # tracks the active channel / FOV / timepoint; empty for non-fluor overlays.
    state.review_image.mfi_by_nid = review_build_mfi_map(ctx, center, well, fov, tp)

    above_by_nid: dict[int, bool] | None = None
    if binary_wanted(ctx):
        fluor_gates = get_all_fluor_gates(ctx)
        # Part of the cache key, so it has to be the cutoff
        # ``review_build_threshold_map`` will actually apply — otherwise a
        # cached map computed under a different cutoff is served back.
        threshold = on_cutoff_for_column(ctx, state.channel.active_val_col)
        tm_key = (
            well, fov, tp, state.review_image.override_version,
            state.channel.active_val_col, threshold,
            tuple(sorted(fluor_gates.items())),
        )
        above_by_nid = state.review_image.threshold_map_cache.get(tm_key)
        if above_by_nid is None:
            above_by_nid = review_build_threshold_map(ctx, center, well, fov, tp)
            if len(state.review_image.threshold_map_cache) > 32:
                state.review_image.threshold_map_cache.clear()
            state.review_image.threshold_map_cache[tm_key] = above_by_nid

    size_classes = _size_classes_here(ctx, center, well, fov, tp)

    preserve_view = bool(state.review_image.preserve_view_on_refresh)
    state.review_image.preserve_view_on_refresh = False
    if channel_switch_debug:
        _logger.debug("[RI-CHSW step 6->7] draw_review_image preserve_view=%s", preserve_view)
    draw_review_image(
        ctx,
        fluor_arr, center, include_by_nid,
        fit_lut=False, preserve_view=preserve_view, boundary=boundary,
        above_by_nid=above_by_nid, exclusion_reasons=reasons_by_nid,
        size_classes=size_classes, unmeasured=zf.unmeasured,
    )
    apply_look_only(ctx, has_label_map=not no_mask)
    if no_mask:
        _draw_without_label_map(ctx, status, well, fov_raw, tp_raw)


#: The status line under a plane the run did not measure: the image is the file's, and no cell belongs to it.
UNMEASURED_PLANE_STATUS = ("Showing channel {channel}. The run did not measure this plane, so no cells are outlined; "
                           "switch Show to As measured to see the measured cells.")

#: Why a frame has no outlines and the cell tools are off. ``{overlays}`` is the sentence about nanowell overlays.
NO_LABEL_MAP_NANOWELL = ("No label map: this nanowell run records cells as points, not outlines.{overlays} "
                         "“Delete cell”, “Crop cells” and “Edit” are unavailable.")
NO_LABEL_MAP = "No label map for this frame: the image is shown without outlines. “Delete cell”, “Crop cells” and “Edit” are unavailable."
OVERLAYS_NOT_IN_BUILD = " Nanowell overlays are not in this build."


#: Why Delete cell, Crop cells and Edit are off when the frame has no label map. Switching Show cannot fix it, so it wins
#: over :data:`~review.domain.z_view.EDIT_LOOK_ONLY` when both hold.
NO_LABEL_MAP_REASON = "This frame has no label map, so there are no outlined cells to act on."


#: The registered names of the buttons that act on outlined cells.
CELL_TOOLS = ("_review_image_delete_btn", "_review_image_crop_btn", "_review_image_edit_btn")


def set_cell_editing(ctx, enabled: bool, why: str | None = None) -> None:
    """Enable or disable Delete cell, Crop cells and Edit ▾ — they act on outlined cells, and a frame with no
    label map has none. A disabled one says why in its tooltip: *why*, or the no-label-map reason."""
    why = why or NO_LABEL_MAP_REASON
    for name in CELL_TOOLS:
        btn = ctx.widgets.get_or_none(name)
        if btn is None:
            continue
        if not enabled and btn.isCheckable() and btn.isChecked():
            btn.setChecked(False)
        btn.setEnabled(enabled)
        base = btn.property("enabledToolTip")
        if base is None:
            btn.setProperty("enabledToolTip", btn.toolTip())
            base = btn.toolTip()
        btn.setToolTip(base if enabled else why)


def apply_threshold_look_only(ctx) -> None:
    """Grey the ON-threshold stepper, with its reason, while the view is a plane or a projection; put it back after.

    The tooltip is touched only here: it is written when this function greys the stepper, and on the way back it is
    recomputed as ``refresh_thresh_frac_quick_edit`` writes it (the count tip or the intensity tip, which follow the
    selected Property) rather than restored from a copy taken earlier, so an ordinary refresh under *As measured* leaves
    whatever the quick-edit last wrote."""
    from review.core.channel_state_controller import ON_COUNT_TIP, ON_INTENSITY_TIP, quick_edit_cutoff_is_count

    stepper = ctx.widgets.get_or_none("_review_thresh_frac_stepper")
    if stepper is None:
        return
    shown_look_only = look_only(ctx)
    greyed = bool(stepper.property("lookOnlyGreyed"))
    if shown_look_only:
        stepper.setProperty("lookOnlyGreyed", True)
        stepper.setEnabled(False)
        stepper.setToolTip(look_only_reason(THRESHOLD_LOOK_ONLY, volume=is_volume(ctx)))
    elif greyed:
        stepper.setProperty("lookOnlyGreyed", False)
        stepper.setEnabled(True)
        stepper.setToolTip(ON_COUNT_TIP if quick_edit_cutoff_is_count(ctx) else ON_INTENSITY_TIP)


def apply_look_only(ctx, *, has_label_map: bool = True) -> None:
    """Put the controls that act on the measured image in the state the shown view allows (\u00a76.4 rule 3): the cell tools
    and the ON-threshold stepper are greyed, with the reason, while the view is a plane or a projection. A frame with no
    label map keeps its own reason, which switching Show would not fix."""
    if not has_label_map:
        set_cell_editing(ctx, False)
    elif look_only(ctx):
        set_cell_editing(ctx, False, look_only_reason(EDIT_LOOK_ONLY, volume=is_volume(ctx)))
    else:
        set_cell_editing(ctx, True)
    apply_threshold_look_only(ctx)


def couple_stage_to_z_view(ctx, view) -> None:
    """Stage and Z are one decision (§6.4 rule 4): Corrected and Flat-field images exist only as measured, so a plane or a
    projection reads the raw image. Leaving *As measured* forces the stage to ``raw`` and keeps the user's stage in
    ``stage_before_look``; returning to it puts that stage back. The caller redraws; this changes the state only, and
    drops the channel's brightness range as a change of stage does (the ranges differ between stages)."""
    ri = ctx.state.review_image
    before = ri.image_source
    if is_look_only(view) and not is_volume(ctx):      # a volume's Stage is free in every view: its corrected image exists per plane
        if ri.image_source != "raw":
            if ri.stage_before_look is None:
                ri.stage_before_look = ri.image_source
            ri.image_source = "raw"
    elif ri.stage_before_look is not None:
        ri.image_source = ri.stage_before_look
        ri.stage_before_look = None
    if ri.image_source != before:
        chan = str(ctx.state.channel.active_image_channel or "").lower()
        ctx.state.image_view.lut_by_channel.pop(chan, None)


def stage_word(ctx) -> str | None:
    """The Stage's name when it is not the default, for the chip (``Raw``); ``None`` on the default (Corrected)."""
    source = str(ctx.state.review_image.image_source)
    return None if source == "corrected" else STAGE_NAMES.get(source)


def sync_cell_tools_to_view(ctx) -> None:
    """Grey the cell tools, with the reason, while the view is a plane or a projection; put them back when it is not.

    For a refresh that returns before it has read a frame's label map (no well, no image, a decode that failed): whether the
    tools can act on a *measured* frame is then unknown, so they are left as the last frame left them, except that a tool this
    function greyed for a look-only view is not left saying so once the view is the measured one."""
    reason = look_only_reason(EDIT_LOOK_ONLY, volume=is_volume(ctx))
    if look_only(ctx):
        set_cell_editing(ctx, False, reason)
        return
    for name in CELL_TOOLS:
        btn = ctx.widgets.get_or_none(name)
        if btn is not None and not btn.isEnabled() and btn.toolTip() == reason:
            set_cell_editing(ctx, True)
            return


# ── the Z bar's side of the page: which plane is read, what the bar and the chip say, what a step does ───────────────

@dataclass(frozen=True)
class ZFrame:
    """What the shown frame's Z handling comes to, for one refresh."""

    #: What the decode door is asked for: ``None`` is page 0 (a 2-D dataset, and a dataset from before the Z work).
    read: ZRead | None
    #: The planes of the raw member the bar steps through, ``0`` when the field has no raw member here.
    depth: int
    #: The plane a ``plane`` or ``best_focus`` run measured this field on (0-based), ``None`` for a projection run.
    measured_index: int | None
    #: The field's quality record (``None`` when the run recorded none), for the chip.
    record: dict | None
    phase: bool
    #: Whether the dataset's images are stacks, so the bar and the chip are on the page at all.
    stacks: bool
    #: A sentence drawn in the image's place when the frame cannot be shown (``""`` when it can).
    placeholder: str = ""
    #: Whether the shown plane is one the run did not measure (a plane view the run's range or stride left out): drawn with
    #: no outlines at all, because they belong to the measured planes.
    unmeasured: bool = False
    #: The acquisition's number of each of the file's ``depth`` pages, and the acquired stack's plane count, for a file holding
    #: only some of the acquired planes; ``None`` when the file's own numbering is the acquisition's.
    numbers: tuple[int, ...] | None = None
    total: int | None = None
    #: The raw member of the shown field (the planes the bar steps through), for a plane the run did not measure, whose corrected
    #: image does not exist; ``None`` with no raw member here.
    raw_ref: object = None


def _decode_volume_mask(ctx, mask_ref, zf: ZFrame) -> tuple:
    """``(labels, footprint outline or None, why)`` of a whole-volume field's label stack for the shown view: the page of the
    shown plane (:func:`review.data.volume_mask.plane_slice`), or, under a projection, the maximum of the planes' labels with
    the outline of every cell's own footprint. ``(None, None, sentence)`` when it cannot be read."""
    from review.data.dataset_dims import source_planes
    from review.data.volume_mask import footprints, plane_slice
    from review.data.zip_members import ZReadError

    kept = source_planes(ctx)[0]
    if zf.read is not None and zf.read.kind == "plane":
        try:
            arr = plane_slice(mask_ref, shown_plane(zf.read), kept)
        except ZReadError as exc:
            return None, None, str(exc)
        if arr is None:
            return None, None, _why_undecodable(ctx, mask_ref, None)
        return arr, None, ""
    found = footprints(mask_ref, kept)
    if found is None:
        return None, None, _why_undecodable(ctx, mask_ref, None)
    return found[0], found[1], ""


def _has_stacks(ctx) -> bool:
    """Whether the dataset holds stacks, asked once per dataset (``dataset_dims.dataset_offers_z_bar``, the rule the three
    single-frame viewers share)."""
    from review.data.dataset_dims import dataset_offers_z_bar

    return dataset_offers_z_bar(ctx)


def z_frame(ctx, *, well: str, fov_raw: str, tp_raw: str, fluor_ref=None) -> ZFrame:
    """Resolve the Z handling of the shown field: the read the door is given, the depth the bar steps through, and what stands
    in the image's place when the view cannot be shown.

    A dataset of 2-D images is the plain frame (``read`` ``None``, no bar, no chip), so it reads and draws as it always did.
    Raises ``ValueError`` / ``NotImplementedError`` for a ``z`` block the door refuses (``review.domain.z_view.resolve``)."""
    from review.core.ui_helpers import norm_timepoint
    from review.core.z_bar_view import NEEDS_IN_FOLDER
    from review.data import frame_load
    from review.data.image_repository import ImageRepository
    from review.data.image_resolver import resolve_ref_by_fov_tp
    from pipeline.zstack import plane_number

    state = ctx.state
    if not _has_stacks(ctx):
        return ZFrame(None, 0, None, None, False, False)
    view = state.image_view.z_view
    info = state.dataset.pipeline_info or {}
    z_block = info.get("z") or {"handling": None}
    volume = z_block.get("handling") == "volume"
    chan = str(state.channel.active_image_channel or "").strip().lower()
    # The planes are the raw member's, whatever Stage is chosen: the saved corrected image is one measured plane.
    raw_ref = resolve_ref_by_fov_tp(state.preview.fluor, fov_raw=fov_raw, tp_raw=tp_raw,
                                    norm_timepoint=lambda t: norm_timepoint(ctx, t))
    depth = ImageRepository.page_count(raw_ref) if raw_ref is not None else 0
    frame = frame_load.resolve_frame(ctx, well=well, fov=fov_raw, tp=tp_raw, chan_lower=chan, depth=depth)
    record, measured_index, numbers, total = frame.record, frame.measured_index, frame.numbers, frame.total
    phase = frame.phase
    if volume and view.kind == "measured":
        view = _open_volume_on_plane(ctx, z_block, depth, numbers)        # there is no As measured: it opens on a plane (§6.14 rule 1)
    read = frame_load.read_for_field(ctx, view, well, chan, tp_raw, fov_raw)
    if volume and view.kind == "plane" and read is not False:
        # A plane of a volume is read by its acquisition index, so the raw member, the corrected stack and the label stack, which
        # hold different pages of the same planes, each find it through their own plane list.
        from review.data.dataset_dims import source_planes

        read = ZRead("plane", shown_plane(ZRead("plane", view.plane_index), numbers), acquisition=True,
                     kept=source_planes(ctx)[0])
    placeholder = ""
    if read is False:
        # A best-focus field with no recorded plane: page 0 would be a plane the run did not measure. Only the raw member
        # needs the plane; the saved corrected image is the measured one.
        read = None
        if fluor_ref is not None and ImageRepository.page_count(fluor_ref) > 1:
            placeholder = NO_FOCUS_RECORD
    elif volume or is_look_only(view):
        if raw_ref is None:
            placeholder = NEEDS_IN_FOLDER
        elif view.kind == "plane" and view.plane_index >= depth:
            placeholder = ragged_text(plane_number(view.plane_index), chan.upper(), depth)
    unmeasured = (not placeholder and depth > 0 and view.kind == "plane"
                  and not is_measured_plane(view.plane_index, z_block, field_record=record, well=well,
                                            numbers=numbers))
    return ZFrame(read, depth, measured_index, record, phase, True, placeholder, unmeasured, numbers, total, raw_ref)


def _open_volume_on_plane(ctx, z_block: dict, depth: int, numbers: tuple[int, ...] | None) -> ZView:
    """The plane view a whole-volume dataset opens on (its middle measured plane, a page of the shown member), made the shared
    view so the bar and the chip say it. Never restored from disk: ``ImageViewState.reset_for_new_dataset`` clears it."""
    index = volume_default_plane(z_block)
    page = 0 if index is None else (numbers.index(index + 1) if numbers is not None and index + 1 in numbers else index)
    view = ZView("plane", max(0, min(int(page), max(depth - 1, 0))))
    ctx.state.image_view.set_z_view(view)
    return view


def sync_z_bar(ctx, zf: ZFrame) -> None:
    """Put the Z bar in the state the shown field allows: gone for a dataset of 2-D images, disabled with the reason where the
    field has one plane or the dataset's ``in/`` folder is not there, and otherwise holding the field's depth."""
    from review.core.z_bar_view import NEEDS_IN_FOLDER

    bar = ctx.widgets.get_or_none("_review_image_z_bar")
    if bar is None:
        return
    bar.sync(stacks=zf.stacks, depth=zf.depth, measured_index=zf.measured_index, numbers=zf.numbers, total=zf.total,
             no_input_reason=NEEDS_IN_FOLDER)
    sync_phone_show(ctx)


def sync_phone_show(ctx) -> None:
    """The phone's *Show* item follows the bar (``review.core.z_bar_view.sync_phone_show``): offered only on a phone and only
    for a dataset that holds stacks, and disabled with the bar's own reason where the bar is unavailable."""
    from review.core.z_bar_view import sync_phone_show as sync

    sync(ctx.widgets.get_or_none("_review_image_phone_show"), ctx.widgets.get_or_none("_review_image_z_bar"))


def update_z_chip(ctx, zf: ZFrame, *, well: str, fov_raw: str, tp_raw: str) -> None:
    """Say on the image's corner chip what is shown against what the run measured (hidden for a dataset of 2-D images)."""
    from review.core.z_bar_view import update_chip

    chip = ctx.widgets.get_or_none("_review_image_z_chip")
    if chip is None:
        return
    update_chip(chip, ctx, zf, stage=stage_word(ctx), well=well)
    place_z_chip(chip)


def place_z_chip(chip) -> None:
    """The chip sits over the image's top-left corner, above the image and out of the mouse's way."""
    chip.adjustSize()
    chip.move(theme.Spacing.sm, theme.Spacing.sm)
    chip.raise_()


def _hide_z_chip(ctx) -> None:
    chip = ctx.widgets.get_or_none("_review_image_z_chip")
    if chip is not None:
        chip.hide()


def _draw_z_placeholder(ctx, status, text: str) -> None:
    """Draw *text* in the image's place: a frame that cannot be shown is not replaced by another plane's. The cell tools act
    on nothing, so they are greyed (with the view's reason while it is a plane or a projection, otherwise this one)."""
    rt = ctx.runtime.review_image
    ri = ctx.state.review_image
    rt.base_rgb = None
    ri.base_pil = None
    ri.last_fluor_arr = None
    label = rt.label
    if label is not None:
        label.setPixmap(QPixmap())
        label.setText(text)
        label._raw_arr = label._mask_arr = None
        if rt.canvas is not None:
            label.resize(rt.canvas.viewport().size())
    if status is not None:
        status.setText(text)
    if look_only(ctx):
        set_cell_editing(ctx, False, look_only_reason(EDIT_LOOK_ONLY, volume=is_volume(ctx)))
    else:
        set_cell_editing(ctx, False, text)


def _why_undecodable(ctx, ref, z) -> str:
    """The sentence for a member the decode door answered with ``None``: the missing codec by name, else the file by name."""
    from pipeline.tiff_codecs import MissingCodecError
    from review.data.image_repository import ImageRepository
    from review.data.zip_members import ZReadError

    name = getattr(ref, "name", None) or "the image"
    try:
        # A Z read makes the door say a missing codec instead of answering ``None``: ask for page 0 that way, uncached.
        ImageRepository.array(ref, greyscale=True, z=z or ZRead("plane", 0), cache=False)
    except (ZReadError, MissingCodecError) as exc:
        return str(exc)
    except Exception as exc:                       # reported on the frame, not swallowed
        return f"{name} could not be read: {exc}"
    return f"{name} could not be decoded: the file may be corrupt or truncated"


def _decode_frame(ctx, ref, z) -> tuple:
    """``(array, "")`` for *ref* read at *z*, or ``(None, sentence)`` saying why it could not be: the door's swallowed
    failure (a corrupt file) and the ones it raises (a missing codec, a plane the member does not have) all reach the
    frame's status line."""
    from pipeline.tiff_codecs import MissingCodecError
    from review.data.zip_members import ZReadError

    try:
        # ``z`` is ``None`` for the measured frame, which the door reads as page 0 (its default).
        arr = ctx.state.images.array(ref, greyscale=True, z=z)
    except (ZReadError, MissingCodecError) as exc:
        return None, str(exc)
    if arr is None:
        return None, _why_undecodable(ctx, ref, z)
    return arr, ""


def _shown_field(ctx) -> tuple | None:
    """``(well, fov_raw, tp_raw)`` of the frame on the canvas, read from the pickers without driving them, or ``None``."""
    well = ctx.state.preview.selected_well
    fov_menu = ctx.widgets.get_or_none("_review_image_fov_menu")
    tp_menu = ctx.widgets.get_or_none("_review_image_tp_menu")
    if well is None or fov_menu is None or tp_menu is None:
        return None
    fov_raw, tp_raw = str(fov_menu.currentText() or "").strip(), str(tp_menu.currentText() or "").strip()
    return (well, fov_raw, tp_raw) if fov_raw and tp_raw else None


def on_z_view_changed(ctx, view) -> None:
    """The shared Z view changed (a step on this page's bar, or another viewer's): couple Stage to Show, say what is shown on
    the chip, bring the band's Stage control and the cell tools in line, and redraw.

    A page that is not on screen is redrawn when it is next shown (``_activate_segmentation``). On screen, a plane that is
    not in the decode cache is decoded off the UI thread with the planes beside it (``review_image.worker``) and the page is
    redrawn when it lands; anything else is redrawn at once."""
    couple_stage_to_z_view(ctx, view)
    apply_threshold_look_only(ctx)
    sync_cell_tools_to_view(ctx)
    binder = ctx.widgets.get_or_none("_review_image_binder")
    if binder is not None:
        binder.refresh()
    label = ctx.runtime.review_image.label
    if label is None or not label.isVisible():
        return
    shown = _shown_field(ctx)
    if shown is None:
        refresh_review_image_ctx(ctx)
        return
    well, fov_raw, tp_raw = shown
    fluor_ref, _mask_ref = review_resolve_image_refs(ctx, fov_raw=fov_raw, tp_raw=tp_raw)
    try:
        zf = z_frame(ctx, well=well, fov_raw=fov_raw, tp_raw=tp_raw, fluor_ref=fluor_ref)
    except (ValueError, NotImplementedError):
        refresh_review_image_ctx(ctx)                # the refresh says why the frame cannot be drawn
        return
    update_z_chip(ctx, zf, well=well, fov_raw=fov_raw, tp_raw=tp_raw)
    if fluor_ref is None or zf.read is None or zf.placeholder:
        refresh_review_image_ctx(ctx)
        return
    request_decode(ctx, fluor_ref, zf.read, zf.depth, redraw=refresh_review_image_ctx)


def _draw_without_label_map(ctx, status, well, fov_raw, tp_raw) -> None:
    """Say why there are no outlines, and on a nanowell run draw its cells as points and its nanowells' rims —
    through the Nanowells feature's service, never an import; a build without it says so."""
    from review.data.observations import is_nanowell_dataset

    if not is_nanowell_dataset(ctx):
        if status is not None:
            status.setText(NO_LABEL_MAP)
        return
    from review.data.observations import nanowell_views_available

    in_build = nanowell_views_available(ctx)
    overlay = ctx.features.query("segmentation.nanowell_overlay", ctx, well, fov_raw, tp_raw, default=None)
    text = NO_LABEL_MAP_NANOWELL.format(overlays="" if in_build else OVERLAYS_NOT_IN_BUILD)
    if overlay is not None and overlay.note:
        text += " " + overlay.note
    if status is not None:
        status.setText(text)
    if overlay is None:
        return
    rgb = getattr(ctx.runtime.review_image, "base_rgb", None)
    if rgb is None:
        return
    painted = paint_nanowell_overlay(rgb, overlay)
    ctx.runtime.review_image.base_rgb = painted
    ctx.state.review_image.base_pil = _PILImage.fromarray(painted, mode="RGB") if _PIL_AVAILABLE else None
    render_review_image_display(ctx)


def paint_nanowell_overlay(rgb, overlay):
    """*rgb* with each nanowell's rim as a one-pixel circle and each counted cell as a small dot.

    Rims in the border token, cells in the accent token: points read as points, never as outlines."""
    from matplotlib.colors import to_rgb

    from ui import theme

    out = _np.array(rgb, copy=True)
    h, w = out.shape[:2]
    rim = _np.array([int(round(255 * c)) for c in to_rgb(theme.Colors.hairline)], dtype=_np.uint8)
    dot = _np.array([int(round(255 * c)) for c in to_rgb(theme.Colors.accent)], dtype=_np.uint8)
    for x, y, r, _state in overlay.rims:
        n = max(32, int(2 * _np.pi * r))
        t = _np.linspace(0.0, 2 * _np.pi, n, endpoint=False)
        cols = _np.rint(x + r * _np.cos(t)).astype(int)
        rows = _np.rint(y + r * _np.sin(t)).astype(int)
        keep = (cols >= 0) & (cols < w) & (rows >= 0) & (rows < h)
        out[rows[keep], cols[keep]] = rim
    for x, y in _np.asarray(overlay.points, dtype=float).reshape(-1, 2):
        c0, r0 = int(round(x)), int(round(y))
        out[max(0, r0 - 1):min(h, r0 + 2), max(0, c0 - 1):min(w, c0 + 2)] = dot
    return out


def _edit_notice_suffix(ctx) -> str:
    """The saved mask edits of the well on the canvas, as the plots state them (``mask_source.edit_notice``), leading
    space included; ``""`` for a well with none (or a build without the Tracking feature)."""
    from review.data.mask_source import edit_notice_line

    notice = edit_notice_line(ctx, [ctx.state.preview.selected_well])
    return f"  ·  {notice}" if notice else ""


def _scan_shortfall_suffix(ctx) -> str:
    """The status-line clause naming a truncated image scan, or ``""``.

    ``find_well_images_and_masks`` returns
    :class:`~review.data.zip_members.ScanResult` inventories that carry
    their own provenance: ``partial`` is True when the walk over the archive or
    folder stopped early, and ``reason`` says why. A truncated inventory is the
    same shape as a complete one — a short dict of real images — so the FOV and
    timepoint menus built from it are simply shorter, with nothing on screen to
    distinguish "this well holds two fields" from "the scan reached two fields
    and then hit a bad CRC". Reading the flag here is what puts the difference
    where the user is already looking.

    The four maps are checked together because any one of them being short
    makes the displayed frame potentially the wrong one: a missing mask draws no
    boundaries, a missing top-hat frame silently falls back to raw.
    """
    st = getattr(ctx, "state", None)
    preview = getattr(st, "preview", None)
    if preview is None:
        return ""
    maps = (
        getattr(preview, "fluor", None),
        getattr(preview, "tophat_fluor", None),
        getattr(preview, "overlay", None),
        getattr(preview, "mask", None),
    )
    reasons = [
        str(getattr(m, "reason", "") or "")
        for m in maps
        if getattr(m, "partial", False)
    ]
    if not reasons:
        return ""
    why = "; ".join(dict.fromkeys(r for r in reasons if r)) or "a scan stopped short"
    return (
        "  ·  WARNING: this well's image list is INCOMPLETE — "
        f"{why}. Fields or timepoints the well holds may be missing from the "
        "menus above, so what is shown is not the whole well."
    )


def look_only_dash_mask(h: int, w: int):
    """Where a look-only view's outlines are painted: the pixels on every other diagonal band, so an outline of any
    direction is broken into dashes. The dash length is derived from the image size as the crop rectangle's is
    (``_draw_crop_outline``), long enough never to subsample into a solid line at low zoom."""
    t = max(2, int(round(min(h, w) / 200)))
    dash = max(2 * t, int(round(min(h, w) / 25)))
    yy, xx = _np.indices((h, w))
    return ((yy + xx) // dash) % 2 == 0


def binary_wanted(ctx) -> bool:
    """Whether the binary threshold render is asked for *and* allowed: the switch is on and the view is the measured one.
    The threshold is a gate set on the measured pixels (§6.4 rule 3)."""
    return bool(ctx.state.review_image.binary_mask) and not look_only(ctx)


def draw_review_image(
    ctx,
    fluor_arr,
    mask_arr,
    include_by_nid: dict[int, bool],
    *,
    fit_lut: bool = False,
    preserve_view: bool = False,
    boundary=None,
    above_by_nid: dict[int, bool] | None = None,
    exclusion_reasons: dict[int, tuple] | None = None,
    size_classes: tuple | None = None,
    unmeasured: bool = False,
) -> None:
    """Paint the frame and its outlines on the Review Image canvas.

    *unmeasured* says the shown plane is one the run did not measure (``ZFrame.unmeasured``): the image is drawn with **no
    outlines of any kind** (neither the solid ones of a measured frame nor the dashed ones of a look-only view, which would
    suggest the plane was segmented), no focused-cell highlight and no legend, the label keeps no mask so that the hover
    and a click find no cell, and the status line says why."""
    # A8 D4: ctx-native pixmap compositor. Typed view/colour state lives on
    # ``ctx.state.review_image`` / ``ctx.state.image_view``; the QLabel host +
    # decoded RGB buffer are the ``ctx.runtime.review_image`` scratch; the LUT
    # boxes / status label are Qt widgets reached through ``ctx.widgets`` (the
    # registered status label) or ``ctx.window`` (the unregistered LUT entries).
    from review.core.channel_state_controller import active_channel_label
    state = ctx.state
    if _debug_flags.review_image_channel_switch_debug_enabled():
        _logger.debug(
            "[RI-CHSW step 7] draw_review_image channel=%r fit_lut=%s preserve_view=%s",
            state.channel.active_image_channel,
            fit_lut, preserve_view,
        )
    arr = _np.asarray(fluor_arr, dtype=_np.float32)
    state.review_image.last_fluor_arr = arr
    m = _np.asarray(mask_arr)
    if fit_lut:
        lo, hi = float(arr.min()), float(arr.max())
        if hi <= lo:
            hi = lo + 1.0
        state.image_view.lut_by_channel[str(state.channel.active_image_channel or "").lower()] = (lo, hi)
    else:
        lo, hi = review_image_resolve_lut(ctx, arr)
    # The Brightness page, when it is open, shows the range actually applied and the channel's name: the binder reads
    # both from the state (``controls.LUT``), so the user always sees the real numbers (not a stale "auto") and edits
    # start from the current range.
    _refresh_image_page(ctx)
    base = ((_np.clip(arr, lo, hi) - lo) / (hi - lo) * 255).astype(_np.uint8)
    h, w = base.shape

    if m.dtype != _np.int32 or m.ndim != 2:
        center = _np.rint(m).astype(_np.int32, copy=False)
    else:
        center = m
    if boundary is None:
        padded = _np.pad(center, 1, mode="constant", constant_values=0)
        center_view = padded[1:-1, 1:-1]
        boundary = (center_view > 0) & (
            (center_view != padded[:-2, 1:-1]) |
            (center_view != padded[2:, 1:-1]) |
            (center_view != padded[1:-1, :-2]) |
            (center_view != padded[1:-1, 2:])
        )

    # ``above_by_nid is None`` means the per-cell threshold could not be
    # EVALUATED for this field — no rows cover it, the row keys did not resolve,
    # the well has no rows at all (``review_build_threshold_map`` returns None
    # for each). Coercing that to ``{}`` painted the identical all-black
    # silhouette the renderer paints for "measured, and no cell passed", which
    # is a measurement. So the binary view is declined instead: the ordinary
    # intensity image is drawn and the status line says the threshold is
    # unmeasured, which nothing can mistake for a plate of negative cells.
    # While the view is a plane or a projection the threshold is not drawn at all, whatever the switch holds: a
    # stale ``True`` would paint a map of numbers no gate was set on (``binary_wanted``).
    threshold_unmeasured = binary_wanted(ctx) and above_by_nid is None
    binary_mask_mode = binary_wanted(ctx) and not threshold_unmeasured
    # A plane or a projection is a look at the image, not the one the outlines were measured on: they are dashed.
    dash = look_only_dash_mask(h, w) if look_only(ctx) else None
    if unmeasured:
        # No outline of any kind: they belong to the measured planes. Everything below that paints one reads ``boundary``.
        boundary = _np.zeros_like(boundary, dtype=bool)
        exclusion_reasons = None
        size_classes = None
        sel_nid = None
    else:
        if dash is not None:
            boundary = boundary & dash
        sel_nid = _focused_nucleus_here(ctx)

    if binary_mask_mode:
        rgb = _np.zeros((h, w, 3), dtype=_np.uint8)
        above_ids = [int(nid) for nid, ab in above_by_nid.items() if ab]
        if above_ids:
            above_arr = _np.fromiter(above_ids, dtype=center.dtype, count=len(above_ids))
            above_mask = _np.isin(center, above_arr)
            rgb[above_mask] = _np.array([255, 255, 255], dtype=_np.uint8)
    else:
        tint = state.review_image.tint_color
        tr, tg, tb = (max(0, min(255, int(c))) for c in tint)
        rgb = _np.empty((h, w, 3), dtype=_np.uint8)
        if (tr, tg, tb) == (255, 255, 255):
            rgb[..., 0] = base
            rgb[..., 1] = base
            rgb[..., 2] = base
        else:
            base_f = base.astype(_np.float32)
            rgb[..., 0] = _np.clip(base_f * (tr / 255.0), 0, 255).astype(_np.uint8)
            rgb[..., 1] = _np.clip(base_f * (tg / 255.0), 0, 255).astype(_np.uint8)
            rgb[..., 2] = _np.clip(base_f * (tb / 255.0), 0, 255).astype(_np.uint8)

        included_ids = [int(nid) for nid, inc in include_by_nid.items() if inc]
        if included_ids:
            included_arr = _np.fromiter(included_ids, dtype=center.dtype, count=len(included_ids))
            include_mask = _np.isin(center, included_arr)
        else:
            include_mask = _np.zeros(center.shape, dtype=bool)
        show_outline = bool(state.review_image.show_outline)
        if show_outline:
            draw_boundary = boundary & include_mask
            boundary_color = _np.asarray(state.review_image.boundary_color, dtype=_np.uint8)
            rgb[draw_boundary] = boundary_color
            _paint_size_class_outlines(rgb, draw_boundary, center, size_classes)
        # Excluded cells get an outline too, in the ink of the layer that
        # removed them -- the only place in the app that says WHICH one did.
        # Drawn whether or not the kept cells' outline is on, because the
        # question "why is this one gone" is asked of a picture where the
        # answer is invisible by construction.
    # **Both modes, once, outside the branch.** The overlay used to be drawn
    # inside the ``else`` above, so turning it on in Binary mode computed every
    # reason -- a full row fetch and verdict walk per refresh -- and then threw
    # them away, while the switch went on reading on. A toggle
    # that is on and does nothing is §7.6 exactly, and Binary is the mode where
    # the question is asked most, because a binary mask is already a picture of
    # which cells counted. Hoisting it here is what makes that unrepeatable:
    # there is no longer a branch that can forget to call it, which is a
    # stronger guarantee than a test per branch. The structure is pinned by
    # ``test_exclusion_layers_overlay``, so a later re-branch has to argue with
    # a guard rather than pass quietly.
    _paint_exclusion_outlines(
        rgb, boundary, center, exclusion_reasons,
        on=bool(getattr(state.review_image, "show_exclusion_layers", False)))
    # Last, so the cell being inspected is never hidden under a layer ink --
    # in either mode, which the branched version also had to get right twice.
    if sel_nid is not None:
        sel_color = _np.asarray(state.review_image.selected_color, dtype=_np.uint8)
        focus = focused_outline(boundary, center, int(sel_nid))
        rgb[focus if dash is None else focus & dash] = sel_color

    _draw_crop_outline(ctx, rgb)
    ctx.runtime.review_image.base_rgb = _np.ascontiguousarray(rgb)
    state.review_image.base_pil = (
        _PILImage.fromarray(rgb, mode="RGB") if _PIL_AVAILABLE else None
    )
    if not preserve_view:
        state.review_image.zoom = 1.0
        state.review_image.pan_x = 0.0
        state.review_image.pan_y = 0.0
    render_review_image_display(ctx)
    label = ctx.runtime.review_image.label
    if label is not None:
        label._mask_arr = None if unmeasured else center      # no mask: the hover and a click find no cell
        label._raw_arr = arr
    apply_review_image_cursor(ctx)
    suffix = f"  ·  highlighted nucleus {sel_nid}" if sel_nid is not None else ""
    status = ctx.widgets.get_or_none("_review_image_status")
    if status is not None:
        if unmeasured:
            text = UNMEASURED_PLANE_STATUS.format(channel=state.channel.active_image_channel.upper())
        elif threshold_unmeasured:
            text = (
                "Binary mask UNAVAILABLE: the per-cell threshold for "
                f"{active_channel_label(ctx)} could not be evaluated for this "
                "field, so the plain image is shown instead — an all-black "
                "frame here would have meant no cell passed, which is not what "
                f"was measured.{suffix}"
            )
        elif binary_mask_mode:
            text = (
                f"Binary mask: cells above threshold for {active_channel_label(ctx)} shown white.{suffix}"
            )
        else:
            text = (
                f"Showing channel {state.channel.active_image_channel.upper()} with included cell boundaries.{suffix}"
            )
        text = f"{text}{_scan_shortfall_suffix(ctx)}{_edit_notice_suffix(ctx)}"
        legend = _exclusion_legend_html(
            ctx, exclusion_reasons,
            on=bool(getattr(state.review_image, "show_exclusion_layers", False)))
        sizes_key = _size_class_legend_html(
            size_classes, include_by_nid,
            on=bool(state.review_image.show_outline) and not binary_mask_mode)
        legend = "<br>".join(part for part in (sizes_key, legend) if part)
        if legend:
            # Rich text only when there is a legend to draw, and the plain part
            # is escaped because Qt switches the whole label to HTML the moment
            # one tag appears in it.
            status.setText(f"{_html.escape(text)}<br>{legend}")
        else:
            status.setText(text)
    if _debug_flags.review_image_channel_switch_debug_enabled():
        _logger.debug(
            "[RI-CHSW step 7] draw_review_image complete status_channel=%r zoom=%.3f pan=(%.1f, %.1f)",
            state.channel.active_image_channel,
            float(state.review_image.zoom),
            float(state.review_image.pan_x),
            float(state.review_image.pan_y),
        )


def _crop_applies_to_displayed_frame(ctx) -> bool:
    """Whether the Crop scope names the frame currently on the canvas.

    The crop's scope is a property of the dataset, not of the view, so the box
    can be armed for wells and timepoints the canvas is not showing. Drawing the
    same solid outline either way would state that these cells are being
    filtered when they are not — see the outline's own dashed branch.

    The answer is the crop layer's own ``crop_covers_frame``, which judges the
    frame from the scope and the well's rows — the same inputs the ``Crop_Pass``
    verdict uses. Comparing the tokens here instead was wrong in both
    directions: a scope holding a raw ``T24`` read as out-of-scope while cells
    were being excluded, and a frame whose CSV has no timepoint column read as
    in-scope while no row of it could match.
    """
    from review.core.frame_scope import current_frame
    from review.features.crop.controller import crop_covers_frame
    well, fov, tp = current_frame(ctx)
    return crop_covers_frame(ctx, well, fov, tp)


def _draw_crop_outline(ctx, rgb) -> None:
    """Draw the active crop rectangle as an outline on ``rgb``.

    The region is in mask-pixel (row, col) space — the same coordinate system as
    ``rgb`` for the displayed FOV — so it maps directly. No-op when no crop is
    set. A distinct cyan edge keeps it readable over both the red boundaries and
    the white binary mask.

    When the Crop scope does not name the displayed frame the same rectangle is
    drawn dashed and dimmed: the crop exists and is worth showing where it sits,
    but nothing in this frame is excluded by it, and a solid box saying
    otherwise is the kind of silent substitution §7 of CLAUDE.md is about.
    """
    region = ctx.state.dataset.crop_region
    if not region:
        return
    in_scope = _crop_applies_to_displayed_frame(ctx)
    h, w = rgb.shape[:2]
    r0, c0, r1, c1 = region
    r0 = max(0, min(h - 1, int(r0)))
    r1 = max(0, min(h - 1, int(r1)))
    c0 = max(0, min(w - 1, int(c0)))
    c1 = max(0, min(w - 1, int(c1)))
    if r1 <= r0 or c1 <= c0:
        return
    color = (_np.array([0, 220, 255], dtype=_np.uint8) if in_scope
             else _np.array([0, 110, 128], dtype=_np.uint8))
    # Draw the border as bands scaled to the image size (~0.5% of the smaller
    # dimension, min 2 px) so it survives the downscale when zoomed out — a
    # single-pixel edge subsamples away and the crop looks like it vanished.
    t = max(2, int(round(min(h, w) / 200)))
    # Out of scope, the same band is broken into dashes. Dimming alone reads as
    # a rendering artefact at low zoom; a dashed edge does not, and the two
    # together survive both the downscale and a bright background. The dash is
    # long enough (8×) that it never subsamples into a solid line.
    dash = 0 if in_scope else max(2 * t, int(round(min(h, w) / 25)))

    def _band(rl, rh, cl, ch) -> None:
        rl, rh = max(0, rl), min(h, rh)
        cl, ch = max(0, cl), min(w, ch)
        if rh <= rl or ch <= cl:
            return
        if not dash:
            rgb[rl:rh, cl:ch] = color
            return
        # Step along the band's long axis, painting one dash in every two.
        if (ch - cl) >= (rh - rl):
            for start in range(cl, ch, 2 * dash):
                rgb[rl:rh, start:min(ch, start + dash)] = color
        else:
            for start in range(rl, rh, 2 * dash):
                rgb[min(rh, start):min(rh, start + dash), cl:ch] = color
    _band(r0, r0 + t, c0, c1 + 1)            # top
    _band(r1 - t + 1, r1 + 1, c0, c1 + 1)    # bottom
    _band(r0, r1 + 1, c0, c0 + t)            # left
    _band(r0, r1 + 1, c1 - t + 1, c1 + 1)    # right


def render_review_image_display(ctx, *, pan_only: bool = False) -> None:
    # A8 E4-review: ctx-native pixmap-service leaf. The QLabel host, QScrollArea
    # canvas, decoded RGB buffer and cached scale are live objects read via
    # ``ctx.runtime.review_image``; view geometry (zoom/pan/base_pil) is typed
    # state on ``ctx.state.review_image``.
    rt = ctx.runtime.review_image
    label = rt.label
    if label is None:
        return
    ri = ctx.state.review_image
    rgb = rt.base_rgb
    if rgb is None and ri.base_pil is None:
        return
    if _debug_flags.review_image_channel_switch_debug_enabled():
        _logger.debug(
            "[RI-CHSW step 7] render_review_image_display start pan_only=%s",
            pan_only,
        )
    if rgb is not None:
        ih, iw = rgb.shape[:2]
    else:
        iw, ih = ri.base_pil.size
    canvas = rt.canvas
    vp = canvas.viewport()
    cw = max(1, vp.width())
    ch = max(1, vp.height())
    fit = min(cw / max(iw, 1), ch / max(ih, 1))
    # The whole field is scaled into one pixmap, so the zoom is held to what a
    # pixmap can hold here -- every route to a zoom (a jump to a cell, the
    # buttons, a restored view) passes through this one place.
    ceiling = zoom_ceiling(iw, ih, fit)
    if float(ri.zoom) > ceiling:
        ri.zoom = ceiling
    scale = max(0.05, fit * max(0.1, float(ri.zoom)))
    nw, nh = max(1, int(iw * scale)), max(1, int(ih * scale))

    cached_scale = rt.scale
    existing_pm = label.pixmap()
    rebuild = not pan_only or existing_pm is None or existing_pm.isNull() or cached_scale != scale

    if rebuild:
        if rgb is not None:
            buf = rgb if rgb.flags["C_CONTIGUOUS"] else _np.ascontiguousarray(rgb)
            qimg = QImage(
                buf.data, iw, ih, 3 * iw, QImage.Format_RGB888,
            ).copy()
            pm = QPixmap.fromImage(qimg)
            if (nw, nh) != (iw, ih):
                pm = pm.scaled(
                    nw, nh, Qt.IgnoreAspectRatio, Qt.FastTransformation,
                )
        else:
            img = ri.base_pil
            shown = img.resize((nw, nh), _PILImage.NEAREST)
            if shown.mode != "RGBA":
                shown = shown.convert("RGBA")
            data = shown.tobytes("raw", "RGBA")
            qimg = QImage(
                data, nw, nh, 4 * nw, QImage.Format_RGBA8888,
            ).copy()
            pm = QPixmap.fromImage(qimg)
        label.setPixmap(pm)
        label.resize(max(nw, cw), max(nh, ch))
        rt.scale = scale
    pan_x = float(ri.pan_x)
    pan_y = float(ri.pan_y)
    hbar = canvas.horizontalScrollBar()
    vbar = canvas.verticalScrollBar()
    cx = max(0, (max(nw, cw) - cw) // 2) - int(pan_x)
    cy = max(0, (max(nh, ch) - ch) // 2) - int(pan_y)
    hbar.setValue(max(hbar.minimum(), min(hbar.maximum(), cx)))
    vbar.setValue(max(vbar.minimum(), min(vbar.maximum(), cy)))
    # Force a synchronous repaint when the pixmap actually changed. setPixmap
    # only schedules an async update(); toggles like Binary/Outline live inside
    # the "View ▾" QMenu popover, whose nested event loop swallows that deferred
    # paint until the menu closes (previously the change showed only after a
    # tab switch forced a redraw). Gated on ``rebuild`` so pan-only reuse — which
    # already repaints via the scrollbar move — stays free of the extra paint.
    if rebuild:
        vp = canvas.viewport()
        if vp is not None:
            vp.repaint()
    refresh_review_image_zoom_label(ctx)
    if _debug_flags.review_image_channel_switch_debug_enabled():
        _logger.debug(
            "[RI-CHSW step 7] render_review_image_display done img=%sx%s shown=%sx%s scale=%.4f rebuild=%s",
            iw, ih, nw, nh, scale, rebuild,
        )


def refresh_review_image_zoom_label(ctx) -> None:
    """Sync the Segmentation control row's zoom readout with the view state.

    Called from the one place every zoom path funnels through — the display
    render — so the buttons, the scroll wheel, and the jump-to-nucleus zoom all
    keep the readout honest without each having to remember to update it. The
    label is absent until the Segmentation panel builds, and in profiles that
    ship no Segmentation tab at all, hence the ``get_or_none``.
    """
    lbl = ctx.widgets.get_or_none("_review_image_zoom_lbl")
    if lbl is None:
        return
    lbl.setText(f"{float(ctx.state.review_image.zoom) * 100:.0f}%")


def review_image_resolve_lut(ctx, arr) -> tuple[float, float]:
    """The brightness window to draw *arr* in: the channel's saved range (``image_view.lut_by_channel``, the one the
    other image viewers share and the Brightness page edits), else the data's own, which is then saved."""
    chan = str(ctx.state.channel.active_image_channel or "").lower()
    saved = ctx.state.image_view.lut_by_channel.get(chan)
    if saved is not None and saved[1] > saved[0]:
        return saved
    lo = float(arr.min())
    hi = float(arr.max())
    if hi <= lo:
        hi = lo + 1.0
    ctx.state.image_view.lut_by_channel[chan] = (lo, hi)
    return lo, hi


def review_image_set_lut(ctx, low, high) -> None:
    """Apply a range typed on the Brightness page. A bound left open (``None``) falls back to the data's own, so editing
    one side alone still takes effect; a range whose high is not above its low is refused and the window stays as it
    was."""
    arr = ctx.state.review_image.last_fluor_arr
    if arr is None:
        return
    arr_np = _np.asarray(arr, dtype=_np.float32)
    lo = float(arr_np.min()) if low is None else float(low)
    hi = float(arr_np.max()) if high is None else float(high)
    if hi > lo:
        ctx.state.image_view.lut_by_channel[str(ctx.state.channel.active_image_channel or "").lower()] = (lo, hi)
    ctx.state.review_image.preserve_view_on_refresh = True
    refresh_review_image_ctx(ctx)


# Default swatch colours for the Review Image overlays (boundary / selected /
# tint). Was ``ReviewApp._REVIEW_IMAGE_COLOR_DEFAULTS`` — moved here so the
# ctx-native colour helpers own it without naming the god-object.
_REVIEW_IMAGE_COLOR_DEFAULTS = {
    "boundary": (255, 64, 64),
    "selected": (255, 230, 64),
    "tint": (255, 255, 255),
}


def review_image_get_color(ctx, which: str) -> tuple[int, int, int]:
    """The current RGB for a Review Image overlay slot (boundary/selected/tint): ``ReviewImageState.<which>_color``,
    the field the drawing reads."""
    return tuple(getattr(ctx.state.review_image, f"{which}_color"))


def review_image_zoom_fit(ctx) -> None:
    """Reset the Review Image canvas to 1× / no pan and re-render."""
    ctx.state.review_image.zoom = 1.0
    ctx.state.review_image.pan_x = 0.0
    ctx.state.review_image.pan_y = 0.0
    render_review_image_display(ctx)


def toggle_selected_review_cell(ctx) -> None:
    """Flip include-edit (delete) mode — the Delete cell tool."""
    set_review_image_include_mode(
        ctx, not ctx.state.review_image.include_edit_mode
    )


def apply_review_image_cursor(ctx) -> None:
    """Set the Review Image cursor based on include-edit mode.

    ForbiddenCursor (the ⊘ 'no entry' icon) indicates remove-cell mode;
    PointingHandCursor indicates normal select/highlight mode. Applied
    to both the label and the scroll viewport so it does not flicker
    back to the arrow over scrollbar gutters or padding.

    A8 D4: ctx-native — edit-mode flags read off typed ``ctx.state``; the QLabel
    host + QScrollArea canvas are the ``ctx.runtime.review_image`` scratch.
    """
    enabled = bool(
        ctx.state.review_image.include_edit_mode
        or ctx.state.review_image.crop_edit_mode
    )
    cursor = Qt.CrossCursor if enabled else Qt.PointingHandCursor
    label = ctx.runtime.review_image.label
    if label is not None:
        label.setCursor(cursor)
    canvas = ctx.runtime.review_image.canvas
    if canvas is not None:
        canvas.setCursor(cursor)
        vp = canvas.viewport()
        if vp is not None:
            vp.setCursor(cursor)



def refresh_review_image_binary_btn(ctx) -> None:
    btn = ctx.runtime.review_image.binary_btn
    if btn is None:
        return
    on = bool(ctx.state.review_image.binary_mask)
    btn.setChecked(on)
    btn.setToolTip(
        "Binary mask: cells above the active threshold are drawn white,\n"
        "cells below are drawn black, on a black background.\n"
        "Uses the same gating as the bar plots, filtered to the\n"
        "displayed FOV/timepoint."
    )
    btn.style().unpolish(btn)
    btn.style().polish(btn)



def review_image_auto_lut(ctx) -> None:
    arr = ctx.state.review_image.last_fluor_arr
    if arr is None or not _NP_AVAILABLE:
        return
    arr_np = _np.asarray(arr, dtype=_np.float32)
    lo = float(arr_np.min())
    hi = float(arr_np.max())
    if hi <= lo:
        hi = lo + 1.0
    ctx.state.image_view.lut_by_channel[str(ctx.state.channel.active_image_channel or "").lower()] = (lo, hi)
    ctx.state.review_image.preserve_view_on_refresh = True
    refresh_review_image_ctx(ctx)



def set_review_image_source(ctx, mode: str) -> None:
    """Set which image stage the Review Image canvas shows.

    ``mode`` is one of ``"raw"`` (unprocessed fluorescence), ``"flatfield"``
    (raw with only the selected flat-field applied — recomputed on the fly to
    validate the flat-field step before any background subtraction), or
    ``"corrected"`` (the saved final = flat-field + background/top-hat image,
    the default).
    """
    if mode not in ("raw", "flatfield", "corrected"):
        return
    ctx.state.review_image.image_source = mode
    # LUT ranges differ between stages, so drop the active channel's cached LUT
    # so the new stage gets a fresh auto-fit instead of a stale clip.
    chan = str(ctx.state.channel.active_image_channel or "").lower()
    ctx.state.image_view.lut_by_channel.pop(chan, None)
    ctx.state.review_image.preserve_view_on_refresh = True
    refresh_review_image_ctx(ctx)



def _armed_note(ctx) -> str:
    """`` Editing plane 6 of 11. A cell here is one object through its planes.`` while a cell tool is armed on a plane of a
    whole-volume dataset, ``""`` anywhere else (§6.13)."""
    from review.data.dataset_dims import source_planes
    from review.domain.z_view import edit_notice

    view = ctx.state.image_view.z_view
    if not is_volume(ctx) or view.kind != "plane":
        return ""
    info = ctx.state.dataset.pipeline_info or {}
    total = source_planes(ctx)[1] or (info.get("z") or {}).get("planes_total")
    number = _plane_number_of_page(ctx, view.plane_index)
    return " " + edit_notice(number, int(total) if total else None)


def _plane_number_of_page(ctx, page: int) -> int:
    """The number a person reads for page *page* of the shown field's raw member: the acquisition's own when the file is a cut."""
    from review.data.dataset_dims import source_numbering
    from review.data.image_repository import ImageRepository
    from review.data.image_resolver import resolve_ref_by_fov_tp
    from review.core.ui_helpers import norm_timepoint

    shown = _shown_field(ctx)
    if shown is None:
        return int(page) + 1
    _well, fov_raw, tp_raw = shown
    raw_ref = resolve_ref_by_fov_tp(ctx.state.preview.fluor, fov_raw=fov_raw, tp_raw=tp_raw,
                                    norm_timepoint=lambda t: norm_timepoint(ctx, t))
    numbers, _total = source_numbering(ctx, ImageRepository.page_count(raw_ref)) if raw_ref is not None else (None, None)
    return int(numbers[page]) if numbers is not None and 0 <= page < len(numbers) else int(page) + 1


def set_review_image_include_mode(ctx, enabled: bool) -> None:
    enabled = bool(enabled)
    ctx.state.review_image.include_edit_mode = enabled
    if enabled and ctx.state.review_image.crop_edit_mode:
        # Mutually exclusive with crop-draw mode so an armed rubber band is
        # unambiguous on release. Clear it directly (avoids importing the crop
        # controller, which imports this module).
        ctx.state.review_image.crop_edit_mode = False
        crop_btn = ctx.runtime.review_image.crop_btn
        if crop_btn is not None:
            crop_btn.setChecked(False)
    apply_review_image_cursor(ctx)
    btn = ctx.runtime.review_image.delete_btn
    if btn is not None:
        btn.setChecked(enabled)
    if enabled:
        ctx.notify.set_status(
            "Delete mode ON — click a cell to exclude it, or drag a rectangle to bulk-exclude." + _armed_note(ctx)
        )
    else:
        ctx.notify.set_status("Delete mode OFF.")



def refresh_review_image_outline_btn(ctx) -> None:
    btn = ctx.runtime.review_image.outline_btn
    if btn is None:
        return
    on = bool(ctx.state.review_image.show_outline)
    btn.setChecked(on)
    btn.style().unpolish(btn)
    btn.style().polish(btn)



def invalidate_review_image_frame_cache(ctx) -> None:
    """Drop the decoded fluor / mask / boundary cache.

    Call on data load (well paths change) and on dataset re-scan so the
    next refresh re-decodes from disk.
    """
    ctx.state.review_image.frame_cache = None
    ctx.state.review_image.include_cache.clear()
    ctx.state.review_image.override_version += 1
    # The dataset-wide answers kept beside the frame cache (does it hold stacks, which planes do its files hold) are the
    # previous dataset's once the data is swapped. This runs before the on_dataset_loaded hooks, and smFISH's hook reads them
    # before Image Browser's own ``clear_caches`` runs, so they are dropped here, not only there.
    ctx.state.review_image.has_stacks = None
    ctx.state.review_image.source_planes = None



def toggle_review_image_binary_mask(ctx) -> None:
    """Flip the binary-mask overlay on/off and refresh the canvas."""
    ctx.state.review_image.binary_mask = not bool(
        ctx.state.review_image.binary_mask
    )
    refresh_review_image_binary_btn(ctx)
    ctx.state.review_image.preserve_view_on_refresh = True
    refresh_review_image_ctx(ctx)



#: Ink for each exclusion layer, keyed by the label
#: ``collect.EXCLUSION_LAYERS`` gives it. Design tokens, never literals
#: (ARCHITECTURE §8).
#:
#: **Each answer needs its own colour, and the first draft had five for six.** "Outside the
#: crop" and "outside the scatter gates" were both the muted text ink (#5F6B7C) — the same
#: pixel value, CIE76 ΔE of exactly 0 — so the overlay could not distinguish
#: the two layers its own button promises to distinguish. That ink was
#: also the darkest ink in the set (relative luminance 0.144), painted as a
#: one-pixel stroke on a dark fluorescence frame, so the two layers that shared
#: a colour were also the two hardest to see.
#:
#: These six were chosen by measuring rather than by eye: every pairwise CIE76
#: ΔE is at least **31**, and every relative luminance at least **0.28**, which
#: is what a single-pixel outline needs against this app's plot surface. The
#: numbers are asserted by ``tests/test_exclusion_overlay.py`` so a later
#: palette edit cannot quietly collapse two answers back into one.
#:
#: Two tokens are deliberately absent. ``accent2`` is reserved by the plate's
#: colour vocabulary and forbidden for anomaly use, and this overlay borrows
#: that rule rather than inventing a second one. ``success`` is the app's own
#: "good" token, and every cell this overlay marks has been *removed* — green
#: for a failure state reads as the opposite of what happened, and on a
#: green-tinted channel it is close to invisible besides.
#:
#: ``text_secondary`` is borrowed from elsewhere in the palette, which is stated
#: here so the borrowing is visible: a neutral grey for the one verdict neither
#: the user nor a threshold on this panel made.
#:
#: **Every ink is also measured against the two outlines the overlay draws that
#: are not layers**: the red round every kept cell (``boundary_color``) and the
#: yellow round the focused cell (``selected_color`` / ``Colors.focused_cell``).
#: Three inks failed that: "deleted here" (``danger``, ΔE 28 from the kept-cell
#: red), "out of focus" (the borrowed ``heatmap_selection``, ΔE 21 from it) and
#: the FOV yellow (ΔE 5 from the focused outline). They are
#: ``exclusion_deleted``, ``exclusion_focus`` and the new ``exclusion_fov``,
#: each chosen as the candidate furthest from everything else drawn.
#:
#: The seventh, a field excluded by hand in QC triage, is ``ink_light`` (white),
#: and it was chosen the same way: of every theme token not already used and
#: not reserved, it is the only one whose ΔE to all six others clears the 31
#: floor (35.1; the next best, the near-white label then drawn on the accent, was 30.1). Its luminance is 1.0.
#:
#: The tenth, a cell of a nanowell whose rim was out of focus, is
#: ``exclusion_nanowell_focus`` (pink): of the candidates measured, the one
#: furthest from all nine others (ΔE 34.2), at luminance 0.35.
def _layer_inks():
    from ui import theme
    return {
        "deleted here": theme.Colors.exclusion_deleted,
        "removed in the track editor": theme.Colors.exclusion_mask_edit,
        "below the intensity gate": theme.Colors.exclusion_intensity,
        "in the excluded saved cells": theme.Colors.exclusion_saved_cells,
        "debris gate": theme.Colors.warn,
        "outside the crop": theme.Colors.stale,
        "outside the scatter gates": theme.Colors.accent,
        "field flagged by the run": theme.Colors.text_secondary,
        "out of focus": theme.Colors.exclusion_focus,
        "nanowell rim out of focus": theme.Colors.exclusion_nanowell_focus,
        "touches the image border": theme.Colors.exclusion_border,
        "field excluded in QC triage": theme.Colors.ink_light,
        "field not in the FOV selection": theme.Colors.exclusion_fov,
        "not in the chosen size class": theme.Colors.exclusion_population,
    }


def _size_rule(ctx):
    """Cell Gating's size-class rule (``QCParams.size_classes``), through the QC layer's own accessor so a dataset
    whose parameters are not yet seeded reads its saved rule; ``None`` in a build without the QC layer."""
    from review.core.population_band import qc_params
    from review.domain.size_classes import SizeClassRule

    params = qc_params(ctx)
    rule = getattr(params, "size_classes", None)
    return rule if isinstance(rule, SizeClassRule) else None


def _size_classes_here(ctx, center, well: str, fov: str, tp: str) -> tuple | None:
    """``(rule, {nid: class})`` for the displayed field, the map ``None`` when the cells could not be classified
    (no area column, no rows); ``None`` as a whole when no complete size-class rule is set, so the outlines are
    drawn as they always were. Cached per field, override version and rule."""
    rule = _size_rule(ctx)
    if rule is None or not rule.active():
        return None
    cache = ctx.state.review_image.size_class_cache
    key = (well, fov, tp, ctx.state.review_image.override_version, rule.key())
    if key not in cache:
        if len(cache) > 32:
            cache.clear()
        cache[key] = review_build_size_class_map(ctx, center, well, fov, tp, rule)
    return rule, cache[key]


def _paint_size_class_outlines(rgb, draw_boundary, center, size_classes) -> None:
    """Re-ink the kept cells' outline pixels (*draw_boundary*) of each cell in a size class in its class's colour
    (``theme.size_class_inks``); a kept cell in neither keeps the ordinary outline. A no-op without a rule or
    without classes."""
    if not size_classes or not size_classes[1]:
        return
    _rule, by_nid = size_classes
    for k, (ink, _name) in enumerate(theme.size_class_inks()):
        ids = [nid for nid, cls in by_nid.items() if cls == k]
        if not ids:
            continue
        mask = draw_boundary & _np.isin(center, _np.asarray(ids, dtype=center.dtype))
        rgb[mask] = _np.asarray(_rgb_of(ink), dtype=_np.uint8)


def _size_class_legend_html(size_classes, include_by_nid, *, on: bool) -> str:
    """The colour key for the size-class outlines, with how many kept cells of this field are in each class and in
    neither — or why the outlines are not coloured by class although a rule is set. ``""`` with no complete rule,
    or with the kept cells' outline off (nothing coloured to explain)."""
    if not on or not size_classes:
        return ""
    rule, by_nid = size_classes
    muted = theme.Colors.text_secondary
    if by_nid is None:
        return (f'<span style="color:{muted}">Size classes: this well\'s table has no cell area or nucleus id '
                "column, so the outlines are not colored by class.</span>")
    kept = [nid for nid, inc in (include_by_nid or {}).items() if inc]
    counts = [sum(1 for nid in kept if by_nid.get(nid) == k) for k in range(len(rule.labels))]
    neither = len(kept) - sum(counts)
    keys = [f'<span style="color:{ink}">\u25a0</span> {_html.escape(label)} ({n:,})'
            for (ink, _name), label, n in zip(theme.size_class_inks(), rule.labels, counts)]
    keys.append(f"in neither, the usual outline ({neither:,})")
    return f'<span style="color:{muted}">Size classes:</span> ' + " &nbsp; ".join(keys)


def _exclusion_legend_html(ctx, exclusion_reasons, *, on: bool) -> str:
    """The colour key for the overlay, or what it found when there is none.

    **The overlay shipped with no legend anywhere.** The button's tooltip named
    the six layers in prose and never said which colour was which, so the
    picture used six inks the user had no way to read. The Home plate, one
    feature over, refuses to draw its marker without a legend row for exactly
    this reason; this borrows that invariant rather than inventing a second.

    Only the layers **present in this field** are listed, so the key is short
    and every entry answers a cell the user can actually see. And when the
    overlay is on with nothing excluded, that is said out loud: the picture is
    simply unchanged, which is indistinguishable from a toggle that does not
    work (§0.5 — degraded output must be visible in the artifact).
    """
    if not on:
        return ""
    present: list[str] = []
    for layers in (exclusion_reasons or {}).values():
        if layers and layers[0] not in present:
            present.append(layers[0])
    if not present:
        return (f'<span style="color:{theme.Colors.text_secondary}">'
                "Why removed: nothing in this field is excluded.</span>")
    inks = _layer_inks()
    order = [label for _col, label in EXCLUSION_LAYERS if label in present]
    keys = " &nbsp; ".join(
        f'<span style="color:{inks[label]}">\u25a0</span> {_html.escape(label)}'
        for label in order)
    return (f'<span style="color:{theme.Colors.text_secondary}">Why removed:</span> '
            f"{keys}")


def _paint_exclusion_outlines(rgb, boundary, center, exclusion_reasons, *,
                              on: bool) -> None:
    """Outline each excluded cell in the ink of the layer that removed it.

    Shared by both draw modes so the toggle cannot mean one thing in the
    intensity view and nothing at all in the binary one. A no-op when the
    overlay is off or nothing is excluded; the *caller* is what says so on
    screen, because a picture that is simply unchanged cannot.
    """
    if not on or not exclusion_reasons:
        return
    inks = _layer_inks()
    for nid, layers in exclusion_reasons.items():
        if not layers:
            continue
        # The FIRST layer names the outline, and the hover readout names them
        # all: an outline can only be one colour, and manual comes first in
        # that roster because it is the one a click undoes.
        ink = inks.get(layers[0])
        if ink is None:
            continue
        rgb[boundary & (center == int(nid))] = _np.asarray(
            _rgb_of(ink), dtype=_np.uint8)


def _rgb_of(hex_colour) -> tuple:
    h = str(hex_colour).lstrip("#")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


def refresh_review_image_layers_btn(ctx) -> None:
    btn = ctx.runtime.review_image.layers_btn
    if btn is None:
        return
    on = bool(ctx.state.review_image.show_exclusion_layers)
    btn.setChecked(on)
    btn.setToolTip(
        "Color each excluded cell by the layer that removed it — you\n"
        "deleted it, the debris gate, the crop, the scatter gates, the\n"
        "run's field verdict, or the focus cut. The color key appears\n"
        "under the picture, listing only the layers this field actually\n"
        "has cells for.\n"
        "\n"
        "Inclusion is the AND of all six, so a cell can fail more than one.\n"
        "An outline can only be one color, so it shows the first — hover a\n"
        "cell to read every layer that dropped it. That also means clicking\n"
        "a cell back in CANNOT restore one a verdict column removed —\n"
        "raise the threshold, or turn that layer off, instead.\n"
        "\n"
        "Works in Binary mask mode too."
    )


def toggle_review_image_exclusion_layers(ctx) -> None:
    """Flip the why-was-this-removed colouring on/off and refresh."""
    ctx.state.review_image.show_exclusion_layers = not bool(
        ctx.state.review_image.show_exclusion_layers
    )
    refresh_review_image_layers_btn(ctx)
    ctx.state.review_image.preserve_view_on_refresh = True
    refresh_review_image_ctx(ctx)


def toggle_review_image_outline(ctx) -> None:
    """Flip the cell-outline overlay on/off and refresh the canvas."""
    ctx.state.review_image.show_outline = not bool(
        ctx.state.review_image.show_outline
    )
    refresh_review_image_outline_btn(ctx)
    ctx.state.review_image.preserve_view_on_refresh = True
    refresh_review_image_ctx(ctx)



def _refresh_image_page(ctx) -> None:
    """The Segmentation page's controls show the state again (an open Brightness or Colors page included)."""
    binder = ctx.widgets.get_or_none("_review_image_binder")
    if binder is not None:
        binder.refresh()


def review_image_set_color(ctx, which: str, rgb: tuple[int, int, int]) -> None:
    rgb_clamped = tuple(max(0, min(255, int(c))) for c in rgb)
    setattr(ctx.state.review_image, f"{which}_color", rgb_clamped)
    _refresh_image_page(ctx)                        # the swatch shows the colour it holds
    ctx.state.review_image.preserve_view_on_refresh = True
    refresh_review_image_ctx(ctx)



def reset_review_image_colors(ctx) -> None:
    """Restore the default colors for boundary / selection / tint."""
    for which, default in _REVIEW_IMAGE_COLOR_DEFAULTS.items():
        setattr(ctx.state.review_image, f"{which}_color", tuple(default))
    _refresh_image_page(ctx)
    ctx.state.review_image.preserve_view_on_refresh = True
    refresh_review_image_ctx(ctx)



def focused_outline(boundary, center, nid: int):
    """The focused cell's outline: its own boundary pixels and the ring just outside them.

    Twice the width of every other cell's outline, so the yellow reads as a
    different mark from the red round the cell's neighbours at any zoom — at
    the fit view a one-pixel yellow line beside one-pixel red ones was easy to
    miss. The outer ring takes no pixel of the cell itself.
    """
    cell = center == nid
    grown = cell.copy()
    grown[1:, :] |= cell[:-1, :]
    grown[:-1, :] |= cell[1:, :]
    grown[:, 1:] |= cell[:, :-1]
    grown[:, :-1] |= cell[:, 1:]
    return (boundary & cell) | (grown & ~cell)


def _focused_nucleus_here(ctx) -> int | None:
    """The focused cell's nucleus id when it lies in the field on screen, else ``None``.

    Segmentation keeps no "selected nucleus" of its own: it outlines the app's
    focused cell (``review/core/cell_focus.py``) whenever that cell is in the
    field shown, so a cell focused on any page is outlined here, and a number
    left over from another field can never land on this field's cell of the
    same id.
    """
    from review.core.cell_focus import focused_cell, focused_nucleus_in
    if focused_cell(ctx) is None:
        return None
    from review.core.frame_scope import current_frame
    return focused_nucleus_in(ctx, *current_frame(ctx))


#: How much of the canvas's shorter side the focused cell spans after a jump to it.
_CELL_VIEW_SHARE = 0.4
#: The furthest a jump zooms in, as a multiple of the fit-to-window view: a
#: cell a few pixels across is not blown up to fill the screen.
_MAX_CELL_ZOOM = 40.0
#: The longest side, in pixels, the scaled field may reach. The renderer scales
#: the whole field into one pixmap rather than only the part in view, so the
#: pixmap's size is the zoom's real cost: at 40x a 2048 px field in a 1000 px
#: canvas is a 32,000 px square, 4 GB built on the GUI thread. 8192 px a side is
#: 256 MB at most and still several screen pixels to an image pixel.
_MAX_PIXMAP_SIDE = 8192


def zoom_ceiling(iw: int, ih: int, fit: float) -> float:
    """The largest zoom (a multiple of *fit*) the renderer will draw an *iw* x *ih* field at.

    :data:`_MAX_CELL_ZOOM`, lowered so the scaled field's longest side stays
    within :data:`_MAX_PIXMAP_SIDE`; never below 1, the fit view itself.
    """
    side = max(1, int(iw), int(ih)) * max(float(fit), 1e-9)
    return float(max(1.0, min(_MAX_CELL_ZOOM, _MAX_PIXMAP_SIDE / side)))


def zoom_review_image_to_selected_nucleus_ctx(ctx, zoom: float | None = None) -> bool:
    """ctx-native entry point (kept for the cell-browser caller)."""
    return zoom_review_image_to_selected_nucleus(ctx, zoom)


def cell_zoom(extent_px: float, fit: float, view_px: float) -> float:
    """The zoom (a multiple of the fit-to-window scale) at which a cell *extent_px*
    image pixels across spans :data:`_CELL_VIEW_SHARE` of *view_px* screen pixels.

    A fixed zoom does not zoom in on a cell: 3x the fit view of a 2048 px field
    in a 1000 px canvas is about one screen pixel per image pixel, which left a
    30 px nucleus 30 px on screen — where it already was, near enough.
    """
    want = _CELL_VIEW_SHARE * max(1.0, float(view_px)) / max(1.0, float(extent_px))
    return float(min(_MAX_CELL_ZOOM, max(1.0, want / max(fit, 1e-9))))


def zoom_review_image_to_selected_nucleus(ctx, zoom: float | None = None) -> bool:
    """Zoom in on the focused cell and centre it; ``False`` when it is not in the field shown.

    With no *zoom* the cell is sized to the canvas (:func:`cell_zoom`).
    """
    # A8 E4-review: ctx-native pixmap-service leaf. The QLabel host + QScrollArea
    # canvas + decoded RGB buffer are live objects on ``ctx.runtime.review_image``;
    # zoom/pan/base_pil are typed state on ``ctx.state.review_image``.
    rt = ctx.runtime.review_image
    label = rt.label
    canvas = rt.canvas
    if label is None or canvas is None:
        return False
    ri = ctx.state.review_image
    nid = _focused_nucleus_here(ctx)
    mask_arr = getattr(label, "_mask_arr", None)
    if nid is None or mask_arr is None:
        return False
    ys, xs = _np.where(mask_arr == int(nid))
    if len(xs) == 0 or len(ys) == 0:
        return False
    cx = float(xs.mean())
    cy = float(ys.mean())
    rgb = rt.base_rgb
    if rgb is not None:
        ih, iw = rgb.shape[:2]
    else:
        img = ri.base_pil
        if img is None:
            return False
        iw, ih = img.size
    vp = canvas.viewport()
    cw = max(1, vp.width())
    ch = max(1, vp.height())
    fit = min(cw / max(iw, 1), ch / max(ih, 1))
    if zoom is None:
        extent = max(int(xs.max() - xs.min()) + 1, int(ys.max() - ys.min()) + 1)
        zoom = cell_zoom(extent, fit, min(cw, ch))
    ri.zoom = float(min(zoom_ceiling(iw, ih, fit), max(1.0, zoom)))
    scale = max(0.05, fit * max(0.1, float(ri.zoom)))
    nw, nh = max(1, int(iw * scale)), max(1, int(ih * scale))
    # The renderer derives the scrollbar value as
    #     scroll = max(0, (max(nw, cw) - cw) // 2) - int(pan)
    # and the QLabel host's pixmap sits at x=0 inside it when the
    # scaled image exceeds the viewport (nw > cw), so the centring
    # formula has to be pan = nw/2 - cx*scale (and likewise for y).
    # The old `cw/2 - base_x - cx*scale` form mis-offset the pan by
    # roughly (nw - cw)/2 px once you zoomed in, which is why the
    # yellow nucleus ended up off-screen.
    ri.pan_x = (nw / 2.0) - (cx * scale)
    ri.pan_y = (nh / 2.0) - (cy * scale)
    render_review_image_display(ctx)
    return True


def review_image_zoom_step(ctx, direction: int) -> None:
    ctx.state.review_image.zoom = next_zoom_step(float(ctx.state.review_image.zoom), direction)
    render_review_image_display(ctx)


#: The zoom buttons' stops, as multiples of the fit-to-window view.
_ZOOM_STEPS = (0.25, 0.33, 0.5, 0.67, 0.75, 1.0, 1.25, 1.5, 2.0, 3.0, 4.0)


def next_zoom_step(cur: float, direction: int) -> float:
    """The zoom one button press from *cur*: the next stop in *direction*.

    A jump to a cell zooms past the last stop (:func:`cell_zoom`), so a press
    from there goes to the next stop the right way — snapping to the nearest
    stop first made "zoom in" from 12x land on 4x — and zooming further in
    past the stops goes up by half again, to :data:`_MAX_CELL_ZOOM` -- which the
    renderer lowers to :func:`zoom_ceiling` for a field too large to scale that far.
    """
    if direction > 0:
        above = [z for z in _ZOOM_STEPS if z > cur + 1e-9]
        return above[0] if above else min(_MAX_CELL_ZOOM, cur * 1.5)
    if direction < 0:
        below = [z for z in _ZOOM_STEPS if z < cur - 1e-9]
        return below[-1] if below else _ZOOM_STEPS[0]
    return cur

