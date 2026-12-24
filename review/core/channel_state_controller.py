"""Channel-state controller.

Hoisted out of `review.runtime_app` so the dropdown / threshold /
metric-combo machinery stops growing on the god-object. The four
methods these functions replace were ~360 lines combined and owned
most of the "dropdown disagrees with the plot" bug surface (audit
findings H7, H10, M7, L9).

Convention follows the architecture document (§5.5): each function
takes `app` (the `ReviewApp` instance) as its first positional
argument; runtime_app keeps thin shim methods that just delegate
here. No `runtime_app` import inside this module — every collaborator
is reachable via dynamic attributes on `app`.
"""

from __future__ import annotations

import logging
from collections.abc import Iterable
import math  # noqa: F401 — keeps parity with the original method bodies

import pandas as pd

from core import debug_flags as _debug_flags
from review.data.dataset_dims import dataset_is_volume
from review.data.data_loading import (
    detect_fluor_channels,
    detect_nuclear_channel_token,
    detect_review_image_channels,
    detect_shape_features,
    detect_smfish_channels,
    detect_smfish_spots3d_channels,
    merge_fluor_channels,
    normalize_channel_tokens,
)
from review.domain.channel_roles import default_fluor_channel, order_fluor_channels
from review.domain.gating_state import (
    FRAC_BANK, COUNT_BANK, CUTOFF_BANKS, SPOTS3D_BANK, CutoffBank, bank_counts_voxels, count_bank_for_metric, cutoff_bank, fluor_gate_for, fluor_gate_in_force,
    resolve_gate_key,
)
from review.domain.heatmap_metrics import (
    METRIC_MEAN_ALL, METRICS_NEEDING_CUTOFF,
)
from review.domain.metric_registry import COLUMN_METRIC_CHANNELS, channel_supports_metric
from review.domain.ratio_models import (
    RatioMetric, is_ratio_key, ratio_name_from_key)
from pipeline.shape_features import is_shape_column
from review.domain.size_classes import shape_column_label
from core.safe import swallowed
from ui import theme
from ui.controls.spec import Option

_logger = logging.getLogger("review")


# ── Threshold / channel-list recompute ──────────────────────────────────────


# Re-entrancy guard for :func:`recalculate_threshold`.
#
# ``set_active_channel`` calls ``recalculate_threshold``, which calls
# ``update_channel_selector``, which calls ``set_active_channel`` again whenever
# the active channel is no longer one of the valid plot channels — a dataset
# swap, a pipeline run that changed the channel set. The cycle terminates
# (the second ``set_active_channel`` installs a valid channel, so the third
# ``update_channel_selector`` does not recurse), but the nested pass redid the
# whole recompute: the cell-gating hydration from ``pipeline_info.json`` — which runs ``load_from_pipeline_info``
# twice on its own — and the seven ``on_channel_changed`` feature hooks, all
# against a channel the outer pass is about to correct anyway.
#
# Skipping the nested pass is safe because everything in
# ``recalculate_threshold`` that depends on the active channel happens *after*
# ``update_channel_selector`` returns: ``normalize_metric``, ``sync_val_col``
# and the gating hydration all run in the outer frame, with the channel the
# nested call installed.
#
# A module-level set of context ids rather than runtime state: this is
# GUI-thread-only control flow, and ``AppRuntime`` fixes its namespaces in
# ``__slots__``.
_RECALC_IN_PROGRESS: set[int] = set()


def recalculate_threshold(ctx) -> None:
    """Re-detect channels from the loaded CSVs, sync combos, and rebuild
    the (lo, hi) intensity range used by the threshold sliders.

    Replaces ``partial(recalculate_threshold, ReviewApp)``.

    A8: **fully ctx-native** — the former single god-object unwrap is gone. Rows
    load through ``get_rows(ctx)``; typed reads/writes go through ``ctx.state``;
    ``update_channel_selector`` is ctx-native; the metric-selector frames resolve
    via ``ctx.widgets``; the gating reload calls ``load_from_pipeline_info(ctx)``
    with the tab-built signal read off ``ctx.runtime.cell_gating``; and the
    ``_features`` ``on_channel_changed`` hook fan-out now dispatches ``ctx`` (all
    seven hooks — bar / stats / distribution / heatmap / multivariate / spatial /
    scatter — take ctx, guarding widget existence via ``ctx.widgets.has``)."""
    if id(ctx) in _RECALC_IN_PROGRESS:
        return
    _RECALC_IN_PROGRESS.add(id(ctx))
    try:
        _recalculate_threshold(ctx)
    finally:
        _RECALC_IN_PROGRESS.discard(id(ctx))


def _sample_frame(ctx) -> pd.DataFrame:
    """One well's frame, for channel detection: a held one when any is held.

    Detection reads column names and the first row's ``channel`` value, which
    every well of a run shares, so any well answers. With the row cache bounded
    the first well need not be held, and reading it from disk on every
    recalculation — every channel switch — would cost a well read each time for
    an answer a held frame already has.
    """
    from review.data.data_loading import get_rows

    dataset = ctx.state.dataset
    held = [label for label in dataset.well_paths if label in dataset.cache]
    label = held[0] if held else next(iter(dataset.well_paths), None)
    return get_rows(ctx, label) if label is not None else pd.DataFrame()


def _recalculate_threshold(ctx) -> None:
    """The body of :func:`recalculate_threshold`, one re-entrancy check in."""
    sample_df = _sample_frame(ctx)
    detected = detect_fluor_channels(sample_df)
    detected_smfish = detect_smfish_channels(sample_df)
    detected_spots3d = detect_smfish_spots3d_channels(sample_df)
    pipeline_fluor_raw = [
        str(tok).strip().lower()
        for tok in (
            ctx.state.dataset.pipeline_info.get("fluor_tokens", [])
            if isinstance(ctx.state.dataset.pipeline_info, dict) else []
        )
        if str(tok).strip()
    ]
    pipeline_fluor = normalize_channel_tokens(pipeline_fluor_raw)
    detected = normalize_channel_tokens(detected)
    seg_tok = ""
    if isinstance(ctx.state.dataset.pipeline_info, dict):
        seg_tok = str(ctx.state.dataset.pipeline_info.get("nuclear_token", "") or "").strip().lower()
    if not seg_tok:
        seg_tok = detect_nuclear_channel_token(sample_df)
    info = ctx.state.dataset.pipeline_info
    # The phase channel is listed, last, but is never the channel a plot opens on
    # while any other exists (``review/domain/channel_roles``).
    fluor_channels = order_fluor_channels(merge_fluor_channels(pipeline_fluor, detected, seg_tok), info)
    if fluor_channels:
        ctx.state.channel.fluor_channels = fluor_channels
        if not ctx.state.channel.active_channel:
            ctx.state.channel.active_channel = default_fluor_channel(fluor_channels, info)
        if not ctx.state.channel.active_image_channel:
            ctx.state.channel.active_image_channel = default_fluor_channel(fluor_channels, info)
    ctx.state.channel.seg_channel_token = seg_tok
    ctx.state.channel.review_image_channels = detect_review_image_channels(
        sample_df, ctx.state.channel.fluor_channels, seg_tok,
    )
    # Populate the available shape-feature columns before the dropdown is built
    # so they appear in the "Shape Features" section.
    ctx.state.channel.shape_features = detect_shape_features(sample_df) + _class_channels(ctx)

    # The smFISH channel set has to be current *before* update_channel_selector
    # runs: that call ends in refresh_metric_combo_for_channel, which greys out
    # the "smFISH Count" item for any channel not in this set. Assigning it
    # afterwards left the item disabled against freshly-detected smFISH columns
    # until something else re-ran the refresh — so after a pipeline run (or an
    # Apply Global Threshold, which recalculates through here once the count
    # columns exist) the user had to change the channel and change it back
    # before smFISH Count could be picked.
    channel_state = ctx.state.channel
    channel_state.smfish_channels = set(normalize_channel_tokens(detected_smfish))
    channel_state.smfish_spots3d_channels = set(normalize_channel_tokens(detected_spots3d))
    update_channel_selector(ctx)

    # Let ChannelState re-assert its invariants: drop a stale smfish_count
    # metric the new channel can't support, and re-derive the value column
    # (a no-op while a ratio is active).
    channel_state.normalize_metric()
    channel_state.sync_val_col()

    # Update metric selector visibility (back-compat: per-tab frames).
    for frame_attr in ("_metric_selector_frame", "_metric_selector_frame_bar"):
        _frame = ctx.widgets.get_or_none(frame_attr)
        if _frame is not None:
            _frame.hide()

    # Always refresh timepoint menus regardless of whether intensity
    # values exist — single-timepoint experiments still need the bar menu.
    # Per-feature channel-change refresh (timepoint menus + scatter redraw) is
    # dispatched through the registry's ``on_channel_changed`` hooks — each hook
    # body (and its ``hasattr`` guard) is the relocated block that used to sit
    # here; see ``features/registry.py``. Cell-gating reload stays inline below
    # (it is interleaved with the core ``_load_gating_from_pipeline_info`` call
    # and runs only after the no-data early return).
    feats = ctx.features
    if feats is not None:
        for _desc in feats.with_hook("on_channel_changed"):
            _desc.on_channel_changed(ctx)

    # Hydrate persisted gating params from pipeline_info.json.
    from review.persistence.cell_gating import load_from_pipeline_info
    load_from_pipeline_info(ctx)
    cell_gating_rt = getattr(getattr(ctx, "runtime", None), "cell_gating", None)
    if cell_gating_rt is not None and cell_gating_rt.fluor_gate_edits is not None:
        ctx.features.call("cell_gating.load_cell_areas", ctx)
        # cell_gating_load_cell_areas rebuilds the per-channel fluor-gate rows
        # for the freshly-detected channels as fresh (default 0.0) edits, which
        # discards the values the load above just wrote. Re-apply the persisted
        # gating params onto the rebuilt rows — otherwise a cold open shows the
        # saved gates/thresholds but never applies them until the user
        # re-toggles a field. (The saved value is always current — every gate
        # edit persists immediately — so re-applying never clobbers a live edit.)
        load_from_pipeline_info(ctx)
        # Both cutoff banks, not just the intensity one: a stale count edit that
        # survives the rebuild is copied back into the typed slice by the next
        # ``_cell_gating_sync_gate_state`` and then persisted, which destroys the
        # saved ThreshCountOn (or ThreshSpots3DOn).
        for bank in CUTOFF_BANKS:
            ctx.features.call(bank.load_service, ctx)


# ── Active channel switching ────────────────────────────────────────────────


def set_active_channel(ctx, channel: str) -> None:
    """Switch the active fluorescent channel and trigger a scope-aware redraw.

    ``channel`` may be a real channel token (e.g. ``"gfp"``) or a ratio
    key (``"ratio:<name>"``). Ratios bypass the per-channel metric
    selector and route reads through ``resolve_value``.

    Replaces ``partial(set_active_channel, ReviewApp)``.

    A8/D-thresh: ctx-native — typed state reads off ``ctx.state.channel``, every
    combo/frame resolves through ``ctx.widgets``, the channel_changed announce
    goes on ``ctx.bus``, and the threshold recompute / stats-cache / quick-edit
    fan-out all take ``ctx``. No god-object unwrap here (the one seam lives in
    ``recalculate_threshold``).
    """
    from review.core.selection_controller import invalidate_stats_cache
    if not channel or channel == "—":
        return
    # ChannelState owns the channel/metric/val_col invariant — the mutators
    # below perform the pure state transition (and report whether anything
    # changed); this controller keeps the widget-sync that must stay in Qt.
    channel_state = ctx.state.channel
    if is_ratio_key(channel):
        ratio = channel_state.resolve_ratio(channel)
        if ratio is None:
            return
        if not channel_state.set_active_ratio(ratio):
            return
        # Hide the per-cell metric selector — ratios encode their own metrics.
        for frame_attr in ("_metric_selector_frame", "_metric_selector_frame_bar"):
            frame = ctx.widgets.get_or_none(frame_attr)
            if frame is not None:
                frame.setVisible(False)
    elif is_shape_column(channel):
        # Shape features are a single per-cell value (like ratios) — the column
        # name is the value column, and the per-cell metric selector doesn't apply.
        if not channel_state.set_active_shape_feature(channel):
            return
        for frame_attr in ("_metric_selector_frame", "_metric_selector_frame_bar"):
            frame = ctx.widgets.get_or_none(frame_attr)
            if frame is not None:
                frame.setVisible(False)
    else:
        # set_active_channel resets a stale ratio / smFISH metric so the new
        # channel composes a real column, and re-derives the value column.
        if not channel_state.set_active_channel(channel):
            return
        # Sync every metric combo to the (possibly reset) active metric so a
        # freshly-visible non-ratio channel shows the right Property label.
        from review.data.metric_labels import METRIC_KEY_TO_LABEL
        label = METRIC_KEY_TO_LABEL.get(channel_state.active_metric, "Mean Intensity")
        for cb_attr in ("_metric_var", "_metric_cb", "_metric_cb_bar"):
            cb = ctx.widgets.get_or_none(cb_attr)
            if cb is None:
                continue
            idx = find_metric_item(cb, label)
            if idx < 0:
                continue
            blocked = cb.blockSignals(True)
            try:
                cb.setCurrentIndex(idx)
            finally:
                cb.blockSignals(blocked)
    # Keep all plot-tab channel selectors in sync so switching channel on
    # one tab is reflected on the others.
    target_label = active_channel_label(ctx)
    for attr in ("_chan_cb_line", "_chan_cb_bar", "_chan_cb_distribution", "_chan_cb_heatmap"):
        cb = ctx.widgets.get_or_none(attr)
        if cb is None:
            continue
        if str(cb.currentText() or "") == target_label:
            continue
        idx = cb.findText(target_label)
        if idx >= 0:
            blocked = cb.blockSignals(True)
            try:
                cb.setCurrentIndex(idx)
            finally:
                cb.blockSignals(blocked)
    # Reset threshold to the range of the new channel.
    recalculate_threshold(ctx)
    invalidate_stats_cache(ctx)
    refresh_metric_combo_for_channel(ctx)
    # Keep the band's ThreshFracOn quick-edit showing the new channel's value.
    refresh_thresh_frac_quick_edit(ctx)
    # Announce on the bus. The RedrawCoordinator subscriber coalesces the
    # redraw — visible scope now, the other marked dirty for redraw on tab
    # switch (see redraw_coordinator.py / fold_change_scopes.py).
    ctx.bus.channel_changed.emit(channel_state)
    cdf_lbl = ctx.widgets.get_or_none("_cdf_chan_lbl")
    if cdf_lbl is not None:
        cdf_lbl.setText(f"({target_label} x range)")
    bar_ylim_lbl = ctx.widgets.get_or_none("_bar_ylim_chan_lbl")
    if bar_ylim_lbl is not None:
        bar_ylim_lbl.setText(f"{target_label} y:")


# ── Property/metric combo refresh ───────────────────────────────────────────


def refresh_metric_combo_for_channel(ctx) -> None:
    """Reshape every Property combo to match the active channel.

    For ratio channels each combo collapses to a single ``Calculated
    Val`` entry; for real channels the full intensity set is restored
    with ``smFISH Count`` greyed out when the channel isn't an smFISH
    one. Per-tab combos (heatmap / stats) follow the global channel.

    Replaces ``partial(refresh_metric_combo_for_channel, ReviewApp)``.

    A8/D1: ctx-native — the channel label composes off ``ctx.state.channel``
    (the ctx ``active_channel_label`` leaf), the per-tab Property combos resolve
    through ``ctx.widgets`` (registered in centre_view / lineplot / barplot), and
    the stats fan-out already takes ``ctx``. No god-object unwrap.
    """
    try:
        channel_label = active_channel_label(ctx)
    except Exception:
        channel_label = ""
    smfish_chan = ctx.state.channel.active_channel
    for attr in ("_metric_cb", "_metric_cb_bar"):
        populate_metric_combo(ctx,
            ctx.widgets.get_or_none(attr),
            channel_entry=channel_label,
            smfish_channel=smfish_chan,
        )
    # The band's pair is specs: their lists and their choice are re-read from the state.
    refresh_plotting_band(ctx)
    # Stats has its own channel combo, so its Property combo follows that one.
    refresh_stats_property_combo(ctx)


# ── Channel-selector / dropdown sync ────────────────────────────────────────


def _class_channels(ctx) -> list[str]:
    """The size classes' share and ratio columns (``size_classes.class_columns``) while Cell Gating's rule is
    complete and the analysis is not restricted to one class. Under a Population of one class the other class is
    out of every aggregate, so a share would read 1 (or 0) everywhere and the ratio would have nothing to divide
    by: neither is offered then, and the figure footer says so (``population_band.population_line``)."""
    from review.core.population_band import qc_params
    from review.domain.size_classes import SizeClassRule, class_columns

    params = qc_params(ctx)
    rule = getattr(params, "size_classes", None)
    if not isinstance(rule, SizeClassRule) or params.population_rule() is not None:
        return []
    return class_columns(rule)


def sync_class_channels(ctx) -> None:
    """List each size class's share and the classes' ratio among the shape-feature channels — the current rule's
    only, and none under a one-class Population (:func:`_class_channels`) — and refresh the channel dropdowns when
    the list moved. Called after every QC edit, since naming, renaming or clearing a class, or choosing a population,
    changes it. A plot channel that left the list is replaced by the first fluorescence channel, so no plot goes on
    drawing a column the list no longer offers."""
    from review.domain.size_classes import is_class_column

    current = list(ctx.state.channel.shape_features or [])
    wanted = [c for c in current if not is_class_column(c)] + _class_channels(ctx)
    if wanted == current:
        return
    ctx.state.channel.shape_features = wanted
    update_channel_selector(ctx)
    active = ctx.state.channel.active_channel
    channels = list(ctx.state.channel.fluor_channels or [])
    if is_class_column(active) and active not in wanted and channels:
        set_active_channel(ctx, default_fluor_channel(channels, ctx.state.dataset.pipeline_info))


def update_channel_selector(ctx) -> None:
    """Refresh the channel dropdown values and selection to match loaded data.

    Replaces ``partial(update_channel_selector, ReviewApp)``.
    """
    # Imported here rather than at module scope. ``ui_helpers`` pulls in
    # PySide6, and this module is imported by ``domain/stats_compute`` — which
    # is meant to be Qt-free and whose docstring says so. A module-scope import
    # made ``import review.domain.fold_change`` fail with
    # ``ImportError: libQt6Core.so.6`` on a machine with no Qt libraries, one
    # hop away from anything ``test_qt_free_layers`` could see. These two are
    # the only Qt-touching names this module needs, and only in this function.
    from review.core.ui_helpers import (
        set_combo_values,
        set_combo_values_sectioned,
    )

    real_labels = [ch.upper() for ch in ctx.state.channel.fluor_channels]
    ratio_labels = [ratio_label_for(ctx, _r) for _r in ctx.state.channel.ratio_metrics]
    # Shape features are channel-independent virtual channels shown under their
    # own dropdown section; their key is the shape_* column itself.
    shape_cols = list(ctx.state.channel.shape_features or [])
    shape_labels = [shape_column_label(c) for c in shape_cols]
    labels = (real_labels + ratio_labels + shape_labels) or ["—"]
    # Map the dropdown label back to the underlying channel key used by
    # set_active_channel (real token, ratio:<name> key, or shape_* column).
    ctx.state.channel.label_to_channel_key = {ch.upper(): ch for ch in ctx.state.channel.fluor_channels}
    for r in ctx.state.channel.ratio_metrics:
        ctx.state.channel.label_to_channel_key[ratio_label_for(ctx, r)] = r.key()
    for col, lbl in zip(shape_cols, shape_labels):
        ctx.state.channel.label_to_channel_key[lbl] = col
    # Montage/preview includes the segmentation channel token.
    seg_tok = ctx.state.channel.seg_channel_token or ""
    montage_chans = list(ctx.state.channel.fluor_channels)
    if seg_tok and seg_tok not in montage_chans:
        montage_chans.append(seg_tok)
    montage_labels = [ch.upper() for ch in montage_chans] or ["—"]
    review_labels = [ch.upper() for ch in (ctx.state.channel.review_image_channels or ctx.state.channel.fluor_channels)] or ["—"]
    # Plot tabs: real + ratio channels inline, shape features under their own
    # section header. Image tabs (preview/review) never get shape features.
    plot_sections = [("", real_labels + ratio_labels)]
    if shape_labels:
        plot_sections.append(("Shape Features", shape_labels))
    have_any = bool(real_labels or ratio_labels or shape_labels)
    # Response's Channel is not here: it is a spec whose options are :func:`plot_channel_options` (the same entries as
    # every plot combo) and whose selection is the tab's own, re-read by its binder on the redraw this refresh leads to.
    # The band's Channel is not here either: it is a spec whose options are the same list, re-read by ``refresh_plotting_band``.
    for attr in ("_chan_cb_line", "_chan_cb_bar", "_chan_cb_distribution", "_chan_cb_heatmap"):
        cb = ctx.widgets.get_or_none(attr)
        if cb is not None:
            if have_any:
                set_combo_values_sectioned(cb, plot_sections)
            else:
                set_combo_values(cb, ["—"])
    _prev_cb = ctx.widgets.get_or_none("_chan_cb_preview")
    if _prev_cb is not None:
        set_combo_values(_prev_cb, montage_labels)
    # The review-image channel combo builds lazily (Segmentation is an Image
    # Browser sub-tab), so it can still be the None default at dataset-load time;
    # it is (re)populated when the sub-tab first builds. See
    # image_browser.controller.build_image_browser_subtab.
    _ri_cb = ctx.widgets.get_or_none("_review_image_chan_cb")
    if _ri_cb is not None:
        set_combo_values(_ri_cb, review_labels)
    active_label = active_channel_label(ctx)

    def _pick_valid(current: str, candidates: list[str], fallback_label: str) -> str:
        if current in candidates and current != "—":
            return current
        if fallback_label in candidates and fallback_label != "—":
            return fallback_label
        if candidates and candidates[0] != "—":
            return candidates[0]
        return "—"

    # Plot tabs: only measurement channels. Prefer the restored/active label
    # over the combo's current text so a saved channel survives a dataset
    # reopen — at load time the combo still shows its default (just-repopulated)
    # text, which would otherwise win over the channel we restored. Falls back
    # to the current text when the saved channel is stale (gone in this dataset).
    _plot_var = ctx.widgets.get_or_none("_plot_chan_var")
    plot_label = _pick_valid(active_label, labels, _plot_var.currentText() if _plot_var is not None else "")
    if _plot_var is not None:
        _plot_var.setCurrentText(plot_label)

    # Image tabs: each validates against its own channel universe.
    active_image_label = ctx.state.channel.active_image_channel.upper()
    montage_var = ctx.widgets.get_or_none("_montage_chan_var")
    if montage_var is not None:
        montage_label = _pick_valid(montage_var.currentText(), montage_labels, active_image_label)
        montage_var.setCurrentText(montage_label)
    else:
        montage_label = "—"
    review_var = ctx.widgets.get_or_none("_review_image_chan_var")
    if review_var is not None:
        review_label = _pick_valid(review_var.currentText(), review_labels, active_image_label)
        review_var.setCurrentText(review_label)
    else:
        review_label = "—"

    # Keep active image channel anchored only when the current value is invalid.
    if active_image_label not in montage_labels and active_image_label not in review_labels:
        fallback_image_label = montage_label if montage_label != "—" else review_label
        if fallback_image_label != "—":
            set_active_image_channel(ctx, fallback_image_label.lower())

    # Keep active channel anchored to a valid plot channel.
    if active_label not in labels:
        if plot_label != "—":
            set_active_channel(ctx, channel_key_for_label(ctx, plot_label))
        else:
            # No valid plot channel — clear active state explicitly.
            ctx.state.channel.active_channel = ""

    # The band's Channel and Property are specs: re-read them against the (now-valid) active channel.
    # Refresh the global Property combo's per-item enable state now that
    # the channel list has changed.
    refresh_metric_combo_for_channel(ctx)

    # Same trick for the Segmentation tab's channel combo and the
    # back-compat Movie Montage combo — _pick_valid above preserves
    # currentText when valid, but if _active_image_channel has drifted,
    # the dropdown would disagree with the image actually drawn. Snap
    # the currentIndex so the first user click triggers the redraw.
    active_image_label_final = (ctx.state.channel.active_image_channel or "").upper()
    for _attr in ("_review_image_chan_cb", "_chan_cb_preview"):
        cb = ctx.widgets.get_or_none(_attr)
        if cb is None or not hasattr(cb, "findText"):
            continue
        idx = cb.findText(active_image_label_final) if active_image_label_final else -1
        if idx >= 0 and cb.currentIndex() != idx:
            blocked = cb.blockSignals(True)
            try:
                cb.setCurrentIndex(idx)
            finally:
                cb.blockSignals(blocked)

    # Back-compat sync.
    _chan_var = ctx.widgets.get_or_none("_chan_var")
    if _chan_var is not None:
        from review.core.tab_controller import current_centre_tab
        tab_label = current_centre_tab(ctx)
        if tab_label == "Segmentation":
            _chan_var.setCurrentText(review_label)
        else:
            _chan_var.setCurrentText(plot_label)


def set_active_image_channel(ctx, channel: str, *, preserve_review_view: bool = False) -> None:
    """Switch image-display channel for Movie Montage and Review Image."""
    channel_switch_debug = _debug_flags.review_image_channel_switch_debug_enabled()
    if channel_switch_debug:
        _logger.debug(
            "[RI-CHSW step 3] set_active_image_channel requested=%r current=%r preserve_review_view=%s",
            channel,
            ctx.state.channel.active_image_channel,
            preserve_review_view,
        )
    if not channel or channel == "—":
        return
    # review_image / preview are Image Browser slices — None when it is disabled.
    _review_image = ctx.state.feature_slice("review_image")
    _preview = ctx.state.feature_slice("preview")
    if channel == ctx.state.channel.active_image_channel:
        if preserve_review_view and _review_image is not None:
            _review_image.preserve_view_on_refresh = True
            if _preview is not None and _preview.selected_well:
                ctx.features.call("review_image.refresh", ctx)
        if channel_switch_debug:
            _logger.debug(
                "[RI-CHSW step 3] no-op channel switch; active remains=%r preserve_review_view=%s",
                ctx.state.channel.active_image_channel,
                preserve_review_view,
            )
        return
    prev_channel = ctx.state.channel.active_image_channel
    ctx.state.channel.active_image_channel = channel
    ch_upper = channel.upper()
    ri_chan_var = ctx.widgets.get_or_none("_review_image_chan_var")
    if ri_chan_var is not None:
        ri_chan_var.setCurrentText(ch_upper)
    # The Brightness page (when open) follows the channel's saved range through its binder, caption included.
    lut_binder = ctx.widgets.get_or_none("_review_image_binder")
    if lut_binder is not None:
        lut_binder.refresh()
    if preserve_review_view and _review_image is not None:
        _review_image.preserve_view_on_refresh = True
    if _preview is not None and _preview.selected_well:
        if channel_switch_debug:
            _logger.debug(
                "[RI-CHSW step 3->4] reloading preview for selected_well=%r",
                _preview.selected_well,
            )
        ctx.features.call("review_image.update_preview", ctx,
                          _preview.selected_well)
    if channel_switch_debug:
        _logger.debug(
            "[RI-CHSW step 3] set_active_image_channel updated before=%r after=%r",
            prev_channel,
            ctx.state.channel.active_image_channel,
        )



def sync_metric_combos(ctx, metric: str) -> None:
    """Push *metric* (an ``active_metric`` key like ``"smfish_count"``) into
    every metric-combo widget the app knows about, without retriggering the
    change handler.

    Used by ``set_active_metric`` after a real metric change and by
    ``persistence.view_state.apply_state`` after a restore-time direct
    assignment. The latter bypasses ``set_active_metric``'s early-return
    when the field is already at the target value, so without this helper
    the dropdown reverts to the combo's default ("Mean Intensity") on app
    reopen and the user has to "wiggle" the dropdown to force a sync.

    A8/D-thresh: ctx-native — every metric combo resolves through
    ``ctx.widgets`` (all five are registered by their tab builders).
    """
    from review.data.metric_labels import METRIC_KEY_TO_LABEL
    label = METRIC_KEY_TO_LABEL.get(metric, "Mean Intensity")
    for attr in ("_metric_var", "_metric_cb", "_metric_cb_bar"):
        cb = ctx.widgets.get_or_none(attr)
        if cb is None:
            continue
        try:
            current = metric_combo_label(cb)
        except Exception:
            swallowed()  # silent except
            continue
        if current == label:
            continue
        idx = find_metric_item(cb, label)
        if idx < 0:
            continue
        blocked = cb.blockSignals(True)
        try:
            cb.setCurrentIndex(idx)
        finally:
            cb.blockSignals(blocked)
    # The band's Property and the Statistics Property are specs whose value is the active metric: they re-read rather than
    # being set.
    refresh_plotting_band(ctx)
    refresh_stats_property_combo(ctx)


def set_active_metric(ctx, metric: str) -> None:
    """Switch the active intensity property and redraw.

    A8/D-thresh: ctx-native — the metric/val_col mutation lands on
    ``ctx.state.channel``, the stale-cache recovery clears
    ``ctx.state.dataset.cache`` directly, and the combo-sync / threshold /
    stats / redraw fan-out all take ``ctx``. No god-object unwrap.
    """
    from review.core.plot_orchestrator import redraw_every_scope
    from review.core.selection_controller import invalidate_stats_cache
    channel = ctx.state.channel
    if metric == channel.active_metric:
        return
    channel.active_metric = metric
    if not is_ratio_key(channel.active_val_col) and not is_shape_column(channel.active_val_col):
        channel.active_val_col = f"{channel.active_channel}_{channel.active_metric}"
    active_val_col = channel.active_val_col
    if not is_ratio_key(active_val_col) and not is_shape_column(active_val_col):
        cache = getattr(ctx.state.dataset, "cache", {}) or {}
        first_df = next(iter(cache.values()), None)
        if (
            first_df is not None
            and active_val_col not in first_df.columns
            and not any(c.lower() == active_val_col.lower() for c in first_df.columns)
        ):
            _logger.warning(
                "set_active_metric: active_val_col=%r not present in first "
                "cached well DataFrame (channel=%r, metric=%r). Dropping "
                "the per-well DataFrame cache and re-reading from disk to "
                "recover from a stale cache (e.g. pre-normalisation "
                "mixed-case headers). Cached columns were: %s",
                active_val_col,
                channel.active_channel,
                metric,
                sorted(first_df.columns.tolist()),
            )
            # Drop the per-well DataFrame cache (the ctx-native equivalent of
            # ``app._invalidate_dataset_cache()`` — a bare ``cache.clear()``).
            ctx.state.dataset.cache.clear()
    sync_metric_combos(ctx, metric)
    refresh_metric_combo_for_channel(ctx)
    refresh_heatmap_aggregation_options(ctx)
    recalculate_threshold(ctx)
    # The quick-edit Steppers take their target — and therefore their caption,
    # range and value — from this metric, so switching it without re-syncing
    # them leaves a box displaying the intensity cutoff while typing into it
    # writes the count one. That is the exact substitution ``set_on_cutoff``
    # exists to prevent, so the refresh belongs here and not only on the tab
    # switch that used to be the first thing to correct it.
    refresh_thresh_frac_quick_edit(ctx)
    invalidate_stats_cache(ctx)
    # Every plot draws the active Property, so every plot is repainted — through
    # the one fan-out rather than a list of tab names. ``redraw_app`` alone
    # reaches Line, Distribution and Heat Map, so a leaf absent from the list
    # beside it drew the *previous* property until something else repainted it:
    # Response reached its figure only via ``on_activate``, which meant
    # switching Property while it was on screen changed nothing until the user
    # left the tab and came back.
    redraw_every_scope(ctx)



def metric_combo_label(cb) -> str:
    """The stored Property label a metric combo holds: its current item's data (the label every saved selection and every
    ``METRIC_LABEL_TO_KEY`` lookup uses) when it has one, else its text. A combo may show other words than the label (``smFISH
    Count (voxels)`` in a whole-volume dataset), so what it shows is never what is looked up."""
    data = cb.currentData()
    return str(data if isinstance(data, str) and data else cb.currentText() or "")


def find_metric_item(cb, label: str) -> int:
    """The index of the item of metric combo *cb* that stands for the stored Property *label* (by data, else by text);
    ``-1`` when it has none."""
    idx = cb.findData(label)
    return idx if idx >= 0 else cb.findText(label)


def populate_metric_combo(
    ctx,
    cb,
    *,
    channel_entry: str,
    smfish_channel: str | None = None,
    include_fraction: bool = False,
) -> None:
    """Repopulate a Property combo to match the channel context.

    ``include_fraction`` appends both synthetic entries — ``Fraction above
    threshold`` and ``Events above threshold`` — because every surface that
    can plot one can plot the other: both are taken over the same ON cutoff
    (the share of cells above it, and how many there are) and resolve to the
    same column.

    Ratio channels (resolved via ``_label_to_channel_key``) collapse the
    combo to a single ``Calculated Val`` entry — ratios are a single
    computed value per cell, so the intensity flavours don't exist for
    them. Real channels get the full ``METRIC_ORDER`` set (optionally
    appended with those two synthetic entries) with ``smFISH Count`` greyed
    out unless ``smfish_channel``
    names a channel in ``_smfish_channels``.

    The current selection is preserved when the previous label still
    exists in the new item list; otherwise we fall back to the label
    for ``_active_metric``.
    """
    if cb is None:
        return
    # A8: pure typed-state read — the combo (``cb``) is passed in, and the only
    # app touch is the channel slice, so read it off ``ctx.state`` directly with
    # no god-object unwrap.
    channel = ctx.state.channel
    from review.data.metric_labels import (
        METRIC_KEY_TO_LABEL, METRIC_LABEL_TO_KEY, CALCULATED_VAL_LABEL,
        FRACTION_LABEL, EVENTS_LABEL, listable_metric_labels, metric_display_label,
    )
    mapped_key = channel.label_to_channel_key.get(channel_entry)
    is_ratio = bool(mapped_key and is_ratio_key(mapped_key))
    is_shape = bool(mapped_key and is_shape_column(mapped_key))

    prev = metric_combo_label(cb)
    blocked = cb.blockSignals(True)
    try:
        cb.clear()
        if is_ratio or is_shape:
            # A single computed value per cell — no intensity-metric flavours.
            cb.addItem(CALCULATED_VAL_LABEL)
            cb.setCurrentIndex(0)
            # Shape features have no metric choice at all; disable the combo so
            # it reads as inert rather than a one-item dropdown.
            cb.setEnabled(not is_shape)
            return
        volume = dataset_is_volume(ctx)
        items = listable_metric_labels(volume=volume)
        if include_fraction:
            items += [FRACTION_LABEL, EVENTS_LABEL]
        # Each item shows its words for this dataset (``smFISH Count (voxels)`` in a whole-volume run) and keeps the stored
        # label as its data, which is what every reader of the combo resolves (``metric_combo_label``).
        for label in items:
            cb.addItem(metric_display_label(METRIC_LABEL_TO_KEY.get(label, ""), volume=volume) or label, label)
        cb.setEnabled(True)
        if prev in items:
            cb.setCurrentIndex(find_metric_item(cb, prev))
        else:
            fallback = METRIC_KEY_TO_LABEL.get(
                channel.active_metric, "Mean Intensity"
            )
            idx = find_metric_item(cb, fallback)
            if idx >= 0:
                cb.setCurrentIndex(idx)
        # Case-insensitive by way of the shared helper: the scatter and stats
        # combos pass the displayed label ("GFP") where this one passes the
        # normalised token ("gfp"), and a raw ``in`` test against the
        # normalised set greyed smFISH Count out for good on the upper-case
        # side. Each metric that exists only where its column does (the two
        # smFISH counts) is greyed for a channel without that column.
        for key in COLUMN_METRIC_CHANNELS:
            idx = find_metric_item(cb, METRIC_KEY_TO_LABEL[key])
            if idx < 0 or channel_supports_metric(key, smfish_channel or "", channel):
                continue
            # Greyed through the combo's own item data (the flags a
            # QStandardItemModel keeps at ``Qt.UserRole - 1``), never through a
            # ``model.item()`` wrapper: a QStandardItem is no QObject, so the
            # binding is never told Qt freed it on the next ``clear()``, and the
            # stale wrapper answers for whatever Qt allocates at that address
            # next. On CI that was a QAction the Scatter page's toolbar was
            # building: ``'QStandardItem' object has no attribute 'connect'``,
            # and the whole Scatter Plot page failed to build (CLAUDE.md
            # §7.10 #7). The refill above left the row with the default flags,
            # so only the disabled case writes anything. Qt is imported here, not
            # at module scope, for the reason ``update_channel_selector`` gives.
            from PySide6.QtCore import Qt
            cb.setItemData(idx, int(Qt.ItemFlag.ItemIsSelectable.value), Qt.UserRole - 1)
    finally:
        cb.blockSignals(blocked)



#: A section header in an :class:`Option` list: shown, never chosen (its value cannot match a state value).
HEADER_PREFIX = "header:"
NO_CHANNEL = "—"
SHAPE_HEADER = "Shape Features"
NO_SMFISH_TIP = "This channel has no smFISH count column."
#: What a greyed column-bound Property says, where it is not :data:`NO_SMFISH_TIP`: the 3-D spot count exists in a whole-volume
#: dataset only once Apply global threshold has written it.
NO_SPOTS3D_TIP = "This channel has no 3-D spot count column yet: Apply global threshold on the smFISH page writes it."
NO_COLUMN_TIPS = {"smfish_spots3d": NO_SPOTS3D_TIP}
NO_PROPERTY_CHOICE = "A calculated value has one property, so there is nothing to choose."


def plot_channel_options(ctx) -> list[Option]:
    """The Channel list of a plot tab as :class:`Option` entries — what :func:`update_channel_selector` puts in the
    plot combos: the fluorescence channels and the ratios inline (upper-case, as the rest of the app shows them), the
    shape features under a ``— Shape Features —`` header that cannot be chosen; ``—`` when the dataset has none."""
    real = [ch.upper() for ch in (ctx.state.channel.fluor_channels or [])]
    ratios = [ratio_label_for(ctx, r) for r in (ctx.state.channel.ratio_metrics or [])]
    shapes = [shape_column_label(c) for c in (ctx.state.channel.shape_features or [])]
    out = [Option(label, label) for label in real + ratios]
    if shapes:
        out.append(Option(HEADER_PREFIX + SHAPE_HEADER, f"— {SHAPE_HEADER} —", enabled=False))
        out += [Option(label, label) for label in shapes]
    return out or [Option(NO_CHANNEL, NO_CHANNEL)]


def stats_channel_options(ctx) -> list[Option]:
    """The Statistics Channel list: every measurement column, so any value can be compared — the channels, an smFISH
    channel's ``(spots)`` entry, the ratios, and the shape features (no header: the list is flat)."""
    out: list[str] = []
    for ch in list(ctx.state.channel.fluor_channels or []):
        out.append(ch.upper())
        if ch in ctx.state.channel.smfish_channels:
            out.append(f"{ch.upper()} (spots)")
    out.extend(ratio_label_for(ctx, r) for r in (ctx.state.channel.ratio_metrics or []))
    out.extend(shape_column_label(c) for c in (ctx.state.channel.shape_features or []))
    return [Option(label, label) for label in (out or [NO_CHANNEL])]


def metric_options(ctx, *, channel_entry: str, smfish_channel: str | None = None,
                   include_fraction: bool = False) -> list[Option]:
    """The Property list for *channel_entry* as :class:`Option` entries — what :func:`populate_metric_combo` puts in
    a Property combo. A ratio or shape feature has one computed value per cell, so its list is the single
    ``Calculated Val`` entry; a real channel gets every metric (and, with *include_fraction*, the fraction and the
    count of cells above the ON cutoff), with ``smFISH Count`` greyed — and saying why — for a channel that carries no
    count column."""
    from review.data.metric_labels import (
        CALCULATED_VAL_LABEL, EVENTS_LABEL, FRACTION_LABEL, METRIC_LABEL_TO_KEY, listable_metric_labels,
        metric_display_label)

    channel = ctx.state.channel
    mapped = channel.label_to_channel_key.get(channel_entry)
    if mapped and (is_ratio_key(mapped) or is_shape_column(mapped)):
        return [Option(CALCULATED_VAL_LABEL, CALCULATED_VAL_LABEL)]
    volume = dataset_is_volume(ctx)
    labels = listable_metric_labels(volume=volume) + ([FRACTION_LABEL, EVENTS_LABEL] if include_fraction else [])
    out = []
    for label in labels:
        key = METRIC_LABEL_TO_KEY.get(label, "")
        supported = channel_supports_metric(key, smfish_channel or "", channel)
        out.append(Option(label, metric_display_label(key, volume=volume) or label, enabled=supported,
                          tip="" if supported else NO_COLUMN_TIPS.get(key, NO_SMFISH_TIP)))
    return out


def metric_disabled_reason(ctx, *, channel_entry: str) -> str | None:
    """Why the Property list is inert for *channel_entry*, or ``None``: a shape feature has no property choice at
    all, so the control is greyed rather than a one-entry list."""
    mapped = ctx.state.channel.label_to_channel_key.get(channel_entry)
    return NO_PROPERTY_CHOICE if mapped and is_shape_column(mapped) else None


def metric_choice(ctx, current: str, options: list[Option]) -> str:
    """The Property label to show over *options*: *current* while it is on offer (and enabled), else the label of the
    active metric, else the first entry — the fallback :func:`populate_metric_combo` applies."""
    from review.data.metric_labels import METRIC_KEY_TO_LABEL

    usable = [o.value for o in options if o.enabled]
    if current in usable:
        return current
    fallback = METRIC_KEY_TO_LABEL.get(ctx.state.channel.active_metric, "Mean Intensity")
    if fallback in usable:
        return fallback
    return usable[0] if usable else ""


def refresh_heatmap_aggregation_options(ctx) -> None:
    """Grey out the threshold-based heatmap aggregations for metrics that have
    no cutoff of their own.

    "Mean above threshold" and "Fraction above threshold" need a cutoff the
    active Property is actually measured against. Mean intensity has one
    (ThreshFracOn) and the spot counts have one (ThreshCountOn), so both offer
    these aggregations — the heat map computes them the same way the bar, line
    and scatter paths already do. Total / Max / Min / Std do not: ThreshFracOn is
    a *mean* intensity, and cutting a total (area × mean) with it would silently
    misapply a number from another scale. Those stay disabled and fall back to
    "Mean (all cells)".

    The rule is ``metric_registry.metric_has_own_cutoff``, not an equality
    against mean intensity: that spelling also disabled the counts, on the
    premise that the only per-channel cutoff was a brightness, which stopped
    being true when counts got their own.

    The aggregation is ``HeatmapState.aggregation`` and its control is a spec
    (``review/features/heatmap/controls.py``) whose options offer these rows
    only while the active Property has a cutoff, by the same rule; this
    function is the part that moves the *state*: if the chosen aggregation
    just became unavailable it falls back to "Mean (all cells)", and the
    page's controls are re-read so the list and the choice show it.

    A8: takes ``ctx``; the slice comes from ``ctx.state`` and the binder from
    ``ctx.widgets``, so it names no god-object.
    """
    hm = ctx.state.feature_slice("heatmap")
    if hm is None:
        return
    from review.domain.metric_registry import metric_has_own_cutoff
    thresholdable = metric_has_own_cutoff(ctx.state.channel.active_metric)
    # If the currently selected aggregation just went unavailable, fall
    # back to "Mean (all cells)" so the heatmap stays valid.
    if not thresholdable and str(hm.aggregation or "") in METRICS_NEEDING_CUTOFF:
        hm.aggregation = METRIC_MEAN_ALL
    binder = ctx.widgets.get_or_none("_heatmap_binder")
    if binder is not None:
        binder.refresh()



def refresh_stats_property_combo(ctx) -> None:
    """Re-read the Statistics page's controls: its Property list follows its Channel, and its value is the app's
    active metric (``features/stats/controls.py``). A no-op while the tab is unbuilt."""
    binder = ctx.widgets.get_or_none("_stats_binder")
    if binder is not None:
        binder.refresh()



def on_plot_channel_selected(ctx, source=None) -> None:
    """Channel-switch handler for line/bar/distribution/heatmap plot tabs.

    Each plot tab connects its channel combobox via a lambda that
    captures the source combobox and passes it as ``source`` here.
    ``QObject.sender()`` is unreliable when the slot is a Python
    lambda in PySide6, and ``app._plot_chan_var`` is bound to the
    line-tab combobox only — so falling back to either of those
    leaks the line-tab value when other tabs change channels and
    ``_set_active_channel`` short-circuits because the "new" channel
    equals the current one. Prefer the explicit ``source`` widget.

    A8/D-thresh: fully ctx-native — the source combo's text, the ``sender()``
    fallback (via ``ctx.window`` — the QMainWindow qua Qt object), the
    ``_plot_chan_var`` last-resort read (``ctx.widgets``), and the
    label→key + set_active_channel handoff all route through ``ctx``.
    """
    label = ""
    if source is not None and hasattr(source, "currentText"):
        try:
            label = str(source.currentText() or "")
        except Exception:
            label = ""
    if not label:
        try:
            sender = ctx.window.sender()
        except Exception:
            sender = None
        if sender is not None and hasattr(sender, "currentText"):
            try:
                label = str(sender.currentText() or "")
            except Exception:
                label = ""
    if not label:
        plot_chan_var = ctx.widgets.get_or_none("_plot_chan_var")
        label = plot_chan_var.currentText() if plot_chan_var is not None else ""
    # Route real channels and ratios via the label→key map so ratio
    # selections (e.g. "GFP/MCHERRY") resolve to a ``ratio:<name>`` key.
    set_active_channel(ctx, channel_key_for_label(ctx, label))



def refresh_ratio_panel(ctx) -> None:
    """Fill the Ratios page's table from the state, where the page is built. An edit not applied yet is lost."""
    panel = ctx.widgets.get_or_none("_ratio_panel")
    if panel is not None:
        try:
            panel.refresh_from_app()
        except Exception:
            swallowed()  # was: pass (silent except)


def set_ratio_metrics(ctx, ratios: Iterable[RatioMetric]) -> None:
    """Replace the ratio list and rebuild the index + UI."""
    # The typed channel slice sets the catalogue + rebuilds the ratio index in
    # lockstep (the two must never disagree).
    ctx.state.channel.set_ratio_metrics(list(ratios))
    # Cached replicate-set statistics are keyed on the ratio's *definition*
    # (``stats_compute._ratio_cache_sig``), but a name reused for an edited
    # ratio produces the same ``active_val_col``, so drop the cache outright
    # here as the other twelve state-mutating sites do. Without this, editing a
    # ratio in place left the grouped bars showing the old numbers while the
    # per-well bars beside them recomputed.
    from review.core.selection_controller import invalidate_stats_cache
    invalidate_stats_cache(ctx)
    refresh_ratio_panel(ctx)
    # Cell Gating shows one row per fluor channel + one per ratio. Pull
    # the ratio rows into the table whenever the ratio set changes.
    if ctx.widgets.has("_cell_gating_fluor_gate_edits"):
        try:
            ctx.features.call("cell_gating.load_cell_areas", ctx)
        except Exception:
            swallowed()  # was: pass (silent except)
    # Ratio additions become virtual channel entries in every plot-tab
    # combo (including Plotting's band chip), so refresh those now —
    # otherwise the new ratio doesn't appear in the dropdown until the
    # next dataset reload.
    # ctx-native: update_channel_selector self-guards on missing widgets
    # (get_or_none per combo), so no app-attr guard is needed. The stale
    # ``hasattr(app, ...)`` here referenced an undefined ``app`` (this function
    # takes ``ctx``), raising NameError and aborting the ratio/channel refresh —
    # which left the channel selectors empty.
    try:
        update_channel_selector(ctx)
    except Exception:
        swallowed()  # was: pass (silent except)



def set_band_metric(ctx, metric_label: str) -> None:
    """Handle a choice in the Plotting band's Property: switch the active metric to the one *metric_label* names."""
    from review.data.metric_labels import METRIC_LABEL_TO_KEY

    metric = METRIC_LABEL_TO_KEY.get(str(metric_label or ""), "mean_intensity")
    # smFISH count only makes sense on smfish channels; gracefully fall back to mean intensity so the user sees a redraw
    # instead of an empty plot.
    if not channel_supports_metric(metric, ctx.state.channel.active_channel, ctx.state.channel):
        metric = "mean_intensity"
    set_active_metric(ctx, metric)


def refresh_plotting_band(ctx) -> None:
    """Re-read the Plotting band's Channel and Property (specs: ``review/core/plotting_band.py``) from the channel state.
    A no-op while the band is unbuilt."""
    binder = ctx.widgets.get_or_none("_plotting_binder")
    if binder is not None:
        binder.refresh()


def col_for_scatter_axis(ctx, channel_entry: str, metric_key: str) -> str:
    """Map a ``(channel_entry, metric_key)`` pair to a CSV column or ratio key.

    **In core, not in a feature.** This is the channel vocabulary's own rule —
    it reads ``label_to_channel_key`` and branches on ``is_ratio_key`` /
    ``is_shape_column``, and there is nothing about a scatter in it. It lived in
    ``features/scatter/controller`` because that tab needed it first, so the
    Response tab reaching for it had to be a function-local feature import —
    a cycle workaround for a cycle that does not exist, which is what the
    deferred-import budget exists to refuse. Both tabs import it from here.

    Ratio channels collapse to the ratio key regardless of metric (ratios
    don't carry a metric suffix). Otherwise builds ``<channel>_<metric>``.
    ``metric_key`` may be ``fraction_above_threshold`` or
    ``events_above_threshold`` (the synthetic keys the agg scatter and Response
    Curves offer) — downstream aggregation treats them as a Fraction-On or an
    events-above count against the channel's mean-intensity column.
    """
    from review.data.metric_labels import SYNTHETIC_METRIC_KEYS

    mapped_key = ctx.state.channel.label_to_channel_key.get(channel_entry)
    if mapped_key and is_ratio_key(mapped_key):
        return mapped_key
    # Shape features are a single per-cell value (the ``shape_*`` column itself);
    # they carry no metric suffix, like ratios.
    if mapped_key and is_shape_column(mapped_key):
        return mapped_key
    if metric_key in (*SYNTHETIC_METRIC_KEYS, *COLUMN_METRIC_CHANNELS):
        # Fraction-on and events-above use MFI as the underlying value
        # column (the ON cutoff is defined on it); each smFISH count
        # uses its dedicated column. (.lower(): CSV cols are lower-case.)
        if metric_key in COLUMN_METRIC_CHANNELS:
            return f"{channel_entry.lower()}_{metric_key}"
        return f"{channel_entry.lower()}_mean_intensity"
    return f"{channel_entry.lower()}_{metric_key}"


def channel_key_for_label(ctx, label: str) -> str:
    """Map a dropdown label back to the ``_set_active_channel`` argument.

    Real channels return their lowercase token; ratios return their
    ``ratio:<name>`` key.

    A8/D-thresh: ctx-native — pure ``ctx.state.channel`` + the ctx
    ``ratio_label_for`` leaf."""
    channel = ctx.state.channel
    mapping = channel.label_to_channel_key
    if label in mapping:
        return mapping[label]
    # Fallback when the dropdown was populated before ``_label_to_channel_key``
    # was built. Resolve a ratio label to its ``ratio:<name>`` key straight from
    # the ratio metrics (the same label the map is keyed on, disambiguation
    # included) BEFORE assuming a real channel — otherwise a ratio read in this
    # window is lossily lowercased into a bogus real-channel token like
    # ``"gfp/mcherry"`` (audit X5).
    for r in getattr(channel, "ratio_metrics", None) or []:
        if label == ratio_label_for(ctx, r):
            return r.key()
    # Otherwise assume a real channel and lowercase the label.
    return str(label or "").lower()



def get_all_fluor_gates(ctx) -> dict[str, float]:
    """The FluorGating floors **in force**, per loaded channel (``0.0`` = off).

    Returns a dict mapping channel name -> gate threshold, e.g., {"gfp": 10.0, "mcherry": 20.0}.
    Used by aggregate_with_threshold_df to apply consistent gating across all channels.

    While scatter gates define inclusion every value is off
    (``domain.gating_state.fluor_gate_in_force``): the floors are replaced in
    that mode, so an aggregate that still applied the stored one counted a
    smaller population than the Cell Gating tab reports. What the tab holds —
    for saving — is :func:`stored_fluor_gates`.

    A8 teardown: pure typed state (post-R6 the values live on
    ``ctx.state.cell_gating``), so it takes ``ctx`` — the shared render leaf every
    plot's gating reads."""
    return {
        channel: get_fluor_gate(ctx, channel)
        for channel in ctx.state.channel.fluor_channels
    }


def stored_fluor_gates(ctx) -> dict[str, float]:
    """The FluorGating floors the Cell Gating tab **holds**, whatever the inclusion mode.

    For persistence only: a block saved while scatter gates define inclusion
    must still carry the floors, or switching the mode back after a reload
    would find them gone. Nothing that filters cells reads this — that is
    :func:`get_all_fluor_gates`."""
    return {
        channel: fluor_gate_for(ctx.state.cell_gating, channel)
        for channel in ctx.state.channel.fluor_channels
    }



def seg_channel_token_of(ctx) -> str:
    """The dataset's nuclear/segmentation channel token, or ``""``.

    Read defensively: the threshold leaves are reached from unit tests that
    stand ``ctx.state`` up as a minimal namespace carrying only the slices that
    leaf needs, and an absent token simply means "no channel is the nuclear
    one". The token itself is seeded from ``pipeline_info.json``'s
    ``nuclear_token`` by :func:`recalculate_threshold`.
    """
    channel_state = getattr(ctx.state, "channel", None)
    return str(getattr(channel_state, "seg_channel_token", "") or "")


def _gating_row_key(ctx, channel: str) -> str:
    """The Cell Gating row key *channel* is stored under.

The rule is ``domain.gating_state.resolve_gate_key``, which reads the typed
    slice and knows nothing about the tab that edits it — so the cutoff
    accessors here resolve a gate key without ``core/`` naming the Cell Gating
    feature at all.
    """
    return resolve_gate_key(ctx.state.cell_gating, channel)


def get_thresh_frac_on(ctx, channel: str | None = None) -> float:
    """Get ThreshFracOn threshold. Uses active channel if not specified.

    This is the ON cutoff for the *fluorescence-intensity* metrics only; the
    integer count metrics carry their own (:func:`get_thresh_count_on`), and
    neither is reached directly by a plot path — they go through
    :func:`on_cutoff_for_column`.

    A8 teardown: pure typed state, so it takes ``ctx``. Post-R6 the per-channel
    ThreshFracOn cutoffs live on the ``CellGatingState`` slice; a channel with no
    configured cutoff falls back to its default — 50.0 for a readout channel,
    0.0 for the nuclear/segmentation channel, per
    :func:`review.domain.gating_state.default_thresh_frac_on`."""
    if channel is None:
        channel = ctx.state.channel.active_channel
    from review.domain.gating_state import default_thresh_frac_on
    key = _gating_row_key(ctx, channel)
    tf = ctx.state.cell_gating.thresh_frac_on
    if key in tf:
        return tf[key]
    if not getattr(ctx.state.cell_gating, "starting_cutoffs", True):
        return float("-inf")
    return default_thresh_frac_on(channel, seg_channel_token_of(ctx))


def _get_count_cutoff(ctx, bank: CutoffBank, channel: str | None = None) -> float:
    """The ON cutoff of a count *bank* for a channel (the active one by default); the one reader behind
    :func:`get_thresh_count_on` and :func:`get_thresh_spots3d_on`.

    A channel with no configured cutoff falls back to the bank's default, which sits below the minimum a tally can take so
    every cell, including the zero-spot ones, is in the ON population.

    Read defensively: this is reached from leaves whose unit tests stand the cell-gating slice up as a minimal namespace
    carrying only the map they need.
    """
    if channel is None:
        channel = ctx.state.channel.active_channel
    key = _gating_row_key(ctx, channel)
    stored = getattr(ctx.state.cell_gating, bank.values_attr, None) or {}
    if key in stored:
        return float(stored[key])
    return bank.default(channel, "")


def get_thresh_count_on(ctx, channel: str | None = None) -> float:
    """Get ThreshCountOn — the ON cutoff for the integer *count* metrics (the voxel count): a cell is "on" when its spot
    tally exceeds this. See :func:`_get_count_cutoff`."""
    return _get_count_cutoff(ctx, COUNT_BANK, channel)


def get_thresh_spots3d_on(ctx, channel: str | None = None) -> float:
    """Get ThreshSpots3DOn — the ON cutoff for the 3-D spot count (``<channel>_smfish_spots3d``), kept apart from
    :func:`get_thresh_count_on` because a cell's voxels and the spots they form are tallies of different things. See
    :func:`_get_count_cutoff`."""
    return _get_count_cutoff(ctx, SPOTS3D_BANK, channel)


def count_cutoff_for_metric(ctx, metric_key: str, channel: str | None = None) -> float:
    """The count cutoff of *metric_key* (``smfish_spots3d`` reads its own; any other count metric reads ThreshCountOn)."""
    return _get_count_cutoff(ctx, count_bank_for_metric(metric_key), channel)


def _names_a_ratio(val_col) -> bool:
    return isinstance(val_col, str) and is_ratio_key(val_col)


def on_cutoff_for_column(ctx, val_col: str, *, channel: str | None = None) -> float:
    """The ON cutoff *val_col* is measured against — the one resolver.

    Every aggregate plot path (bar, line, scatter-aggregate, heatmap, stats,
    export) reduces its values through ``value > cutoff``, and each used to pick
    that cutoff for itself. They disagreed: a spot tally was handed the channel's
    fluorescence cutoff, which starts at 50.0 and sits above the entire range a
    count can occupy, so the ON population came back empty and the plot drew
    nothing at all.

    ``cutoff_kind_for_column`` classifies the column and this turns the answer
    into a number: shape/morphology keeps every cell, counts read their own cutoff (ThreshCountOn for the voxel count,
    ThreshSpots3DOn for the 3-D spot count), intensities read ThreshFracOn. ``tests/test_on_cutoff_sweep.py`` fails when a
    path reaches for one of those accessors directly instead.

    ``channel`` defaults to the token carried by the column itself, so a caller
    holding a per-axis channel (the scatter-aggregate tab) passes it and the ones
    following the app's active channel need not.

    A ratio's key names itself: its cutoff is the one Cell Gating keeps for the
    ratio, or the starting value with none saved, whichever channel is active.
    The aggregate scatter alone handles a ratio in front of this resolver.
    """
    from review.domain.metric_registry import (
        CUTOFF_COUNT, CUTOFF_NONE, cutoff_kind_for_column,
    )
    kind = cutoff_kind_for_column(val_col)
    if kind == CUTOFF_NONE:
        return -1.0
    if channel is None:
        from review.data.metric_labels import split_metric_col
        parts = split_metric_col(val_col) if isinstance(val_col, str) else None
        channel = val_col if _names_a_ratio(val_col) else parts[0] if parts else ctx.state.channel.active_channel
    if kind == CUTOFF_COUNT:
        from review.domain.metric_registry import count_metric_of_column
        return count_cutoff_for_metric(ctx, count_metric_of_column(val_col), channel)
    return get_thresh_frac_on(ctx, channel)


def on_cut_not_set(ctx, val_col: str, *, channel: str | None = None) -> bool:
    """Whether *val_col*'s ON cutoff is one nobody set **and** that cuts nothing.

    A channel with no stored ThreshFracOn falls back to its default. For the
    segmentation channel that default is 0.0 — no cut — so "fraction of cells
    above threshold" is 1.0 and "events above threshold" is the cell count, for
    every well, by construction. Drawn as bars they look like a measurement. A
    nanowell run hits this on its first plot: its segmentation channel is the
    phase channel, and every intensity column is above 0.

    A cutoff the user stored is data, including a deliberate 0. A readout
    channel's non-zero default (50.0) is a real cut and keeps drawing. Counts
    and shape columns are not intensity cuts and never qualify.
    """
    from review.domain.gating_state import default_thresh_frac_on
    from review.domain.metric_registry import CUTOFF_INTENSITY, cutoff_kind_for_column

    if cutoff_kind_for_column(val_col) != CUTOFF_INTENSITY:
        return False
    if channel is None:
        from review.data.metric_labels import split_metric_col
        parts = split_metric_col(val_col) if isinstance(val_col, str) else None
        channel = val_col if _names_a_ratio(val_col) else parts[0] if parts else ctx.state.channel.active_channel
    # Read defensively, as ``get_thresh_count_on`` is: unit tests stand the state up as a bare namespace.
    stored = getattr(getattr(ctx.state, "cell_gating", None), "thresh_frac_on", None)
    if stored is None or _gating_row_key(ctx, channel) in stored:
        return False
    if not getattr(ctx.state.cell_gating, "starting_cutoffs", True):
        # No starting value either, so nothing says which cells are ON unless scatter gates do.
        from review.domain.stats_compute import _thresh_on_col
        return _thresh_on_col(ctx) is None
    return default_thresh_frac_on(channel, seg_channel_token_of(ctx)) == 0.0


def ensure_cell_gating_tab_built(ctx) -> bool:
    """Materialize the lazily-built Cell Gating sub-tab and return whether its
    widget maps now exist.

    The Cell Gating tab is only constructed on first activation, but persistence
    load and the plotting-tab ThreshFracOn quick-edit both need its QLineEdit
    maps to exist *now* (so the loaded/edited value has a widget to seed). This
    is the single ``app``-bound bundling seam for that lazy build: it force-flips
    the centre stack to the tab's page (``ctx.runtime.centre.build_pending``) and
    builds the sub-tab. Fully ``ctx``-native — the fluor-edits map (the "tab is
    built" signal) reads through ``ctx.runtime.cell_gating`` and the lazy-build
    closure through ``ctx.runtime.centre``, so persistence and the quick-edit
    call this instead of unwrapping the app themselves.
    """
    if ctx.runtime.cell_gating.fluor_gate_edits is None:
        build = ctx.runtime.centre.build_pending
        if callable(build):
            build("Home")
        # The builder finds its frame through the runtime, and the drain may not
        # have reached this tab yet, so seed it from Home's frame map. Absent
        # entirely means a build without the tab: nothing to materialize.
        if ctx.runtime.cell_gating.subtab_frame is None:
            frames = ctx.runtime.home.frames or {}
            ctx.runtime.cell_gating.subtab_frame = frames.get("Cell Gating")
        if ctx.runtime.cell_gating.subtab_frame is None:
            return False
        ctx.features.call("cell_gating.build_subtab", ctx)
    return ctx.runtime.cell_gating.fluor_gate_edits is not None


def set_thresh_frac_on(ctx, value, channel: str | None = None) -> None:
    """Set ThreshFracOn for a channel (the active channel by default).

    Writes *through* the Cell Gating tab's edit — the single source of truth that
    persistence reads from — then runs the existing change handler (validate →
    save → persist → redraw). This is the write half of the plotting-tab
    quick-edit; editing here stays consistent with the Cell Gating tab,
    Auto-threshold, stats, and exports. No-op until a dataset is loaded.

    A8 / Epic-cellgating: fully ``ctx``-native — the lazy tab build routes
    through :func:`ensure_cell_gating_tab_built` (the one app-bound seam) and the
    edits map is reached via ``ctx.runtime.cell_gating`` (the same stamped
    handle, without naming the god-object here).
    """
    if not ctx.state.dataset.data_dir:
        return
    if channel is None:
        channel = ctx.state.channel.active_channel
    if not channel or channel == "—":
        return
    # The Cell Gating tab is built lazily; materialize it so its edits dict exists.
    if not ensure_cell_gating_tab_built(ctx):
        return
    _write_gating_edit(ctx, channel, value, kind="frac")


def _set_count_cutoff(ctx, bank: CutoffBank, value, channel: str | None = None) -> None:
    """Set a count *bank*'s cutoff for a channel (the active one by default), through the same Cell Gating edit surface as
    :func:`set_thresh_frac_on`. Only the channels that carry the bank's column have an edit, so this no-ops for any other."""
    if not ctx.state.dataset.data_dir:
        return
    if channel is None:
        channel = ctx.state.channel.active_channel
    if not channel or channel == "—":
        return
    if not ensure_cell_gating_tab_built(ctx):
        return
    _write_gating_edit(ctx, channel, value, kind=bank.kind)


def set_thresh_count_on(ctx, value, channel: str | None = None) -> None:
    """Set ThreshCountOn for a channel (the active channel by default): the count-metric half of
    :func:`set_thresh_frac_on`. See :func:`_set_count_cutoff`."""
    _set_count_cutoff(ctx, COUNT_BANK, value, channel)


def set_thresh_spots3d_on(ctx, value, channel: str | None = None) -> None:
    """Set ThreshSpots3DOn for a channel (the active channel by default): the 3-D spot count's own cutoff. See
    :func:`_set_count_cutoff`."""
    _set_count_cutoff(ctx, SPOTS3D_BANK, value, channel)


def _write_gating_edit(ctx, channel: str, value, *, kind: str) -> None:
    """Push *value* through the Cell Gating edit for *channel* and fire its handler.

    The edit widget is the Cell Gating tab's, so pushing a value into it has to
    tell that tab to act on it. That happens through the feature-service lookup
    rather than an import: a build without the tab has no edits to find and
    returns above, and a build with it gets its handler run.
    """
    bank = cutoff_bank(kind)
    edits = getattr(ctx.runtime.cell_gating, bank.edits_attr, None) or {}
    edit = edits.get(resolve_gate_key(ctx.state.cell_gating, channel))
    if edit is None:
        return
    blocked = edit.blockSignals(True)
    try:
        edit.setText(str(float(value)))
    finally:
        edit.blockSignals(blocked)
    if bank is FRAC_BANK:
        # A person moved a quick-edit, so the number is theirs even where it is the one the channel starts at.
        ctx.state.cell_gating.own_cutoffs.add(resolve_gate_key(ctx.state.cell_gating, channel))
    ctx.features.call(bank.changed_service, ctx)


def set_on_cutoff(ctx, value, channel: str | None = None) -> None:
    """Set whichever ON cutoff the active metric is measured against.

    The write half of the quick-edit Steppers. They show one box whose meaning
    follows the selected Property, so the write has to follow it too: pointing
    the display at the count cutoff while the write still landed in
    ThreshFracOn would destroy the user's intensity cutoff and leave the count
    one untouched — a box that reads one number and edits another.

    Decided by the same predicate the display sync uses, ``channel`` included,
    so the two cannot disagree about a channel that has no count cutoff to write.
    """
    if quick_edit_cutoff_is_count(ctx, channel):
        _set_count_cutoff(ctx, count_bank_for_metric(ctx.state.channel.active_metric), value, channel)
    else:
        set_thresh_frac_on(ctx, value, channel)


def quick_edit_cutoff_is_count(ctx, channel: str | None = None) -> bool:
    """True when a quick-edit Stepper is editing the *count* cutoff.

    The Steppers carry no Property picker of their own, so they follow the app's
    active metric — a spot-count readout retargets them onto ThreshCountOn.

    ``channel`` matters for the one quick-edit that has its own channel picker.
    A channel without the active count's column (``_smfish_count``, or ``_smfish_spots3d`` for the 3-D spot count, which has
    its own cutoff) has no count cutoff and no Cell
    Gating field to write through, so retargeting there would caption the box
    "ON spots", show a value it cannot store, and drop the user's edit on the
    floor. Such a channel keeps the intensity cutoff, which it does have.
    """
    from review.domain.metric_registry import CUTOFF_COUNT, cutoff_kind_for_metric_key
    metric = ctx.state.channel.active_metric
    if cutoff_kind_for_metric_key(metric) != CUTOFF_COUNT:
        return False
    if channel is None:
        return True
    return channel_supports_metric(metric, channel, ctx.state.channel)


def quick_edit_cutoff(ctx, channel: str | None = None) -> float:
    """The cutoff an ON-cutoff quick-edit shows and edits: ThreshCountOn while
    :func:`quick_edit_cutoff_is_count` says so, else ThreshFracOn — picked by
    the same predicate :func:`set_on_cutoff` writes by, so the number shown is
    the number written. The read half of the Plotting band's ON cutoff spec
    (``review/core/plotting_band.py``)."""
    if quick_edit_cutoff_is_count(ctx, channel):
        return float(count_cutoff_for_metric(ctx, ctx.state.channel.active_metric, channel))
    return float(get_thresh_frac_on(ctx, channel))


#: The ON-cutoff quick-edits' tooltip while they edit the spot-count cutoff (ThreshCountOn).
ON_COUNT_TIP = (
    "A cell is ON when its spot count is above this — drives the "
    "fraction-on series and the binary overlay. -1 counts every cell, "
    "including the ones carrying no spots. Same value as the Cell Gating "
    "tab's ThreshCountOn."
)
#: The tooltip while they edit the voxel count's cutoff in a whole-volume dataset, where ThreshCountOn counts voxels.
ON_VOXELS_TIP = (
    "A cell is ON when its voxel count (the voxels of the cell above the smFISH threshold) is above this — drives the "
    "fraction-on series and the binary overlay. -1 counts every cell, including the ones carrying no voxels. "
    "Same value as the Cell Gating tab's ThreshCountOn, the voxel count's cutoff."
)
#: The ON-cutoff quick-edits' tooltip while they edit the intensity cutoff (ThreshFracOn).
ON_INTENSITY_TIP = (
    "ON/OFF intensity threshold for the active channel — cells above it "
    "count toward the fraction-above- and mean-above-threshold series. "
    "Edits the same value as the Cell Gating tab's ThreshFracOn."
)


#: The tooltip while they edit the 3-D spot count's cutoff (ThreshSpots3DOn), a cutoff of its own beside the voxel count's.
ON_SPOTS3D_TIP = (
    "A cell is ON when its 3-D spot count (connected spots, each counted once) is above this — drives the "
    "fraction-on series and the binary overlay. -1 counts every cell, including the ones carrying no spots. "
    "Same value as the Cell Gating tab's ThreshSpots3DOn, which is separate from the voxel count's ThreshCountOn."
)


#: Each count bank's quick-edit tooltip by :attr:`CutoffBank.kind`: ``(its words, its words where it counts voxels)``.
_QUICK_EDIT_COUNT_TIPS = {"count": (ON_COUNT_TIP, ON_VOXELS_TIP), "spots3d": (ON_SPOTS3D_TIP, ON_SPOTS3D_TIP)}


def count_cutoff_tip(bank: CutoffBank, volume: bool) -> str:
    """The Plotting band quick-edit's words for *bank*'s cutoff, in a dataset that is a whole-volume run when *volume*
    (:data:`_QUICK_EDIT_COUNT_TIPS`): the one place the Cell Gating box and its header ask for the voxel wording, so a
    further volume bank is not labelled ThreshCountOn."""
    spots_tip, voxels_tip = _QUICK_EDIT_COUNT_TIPS[bank.kind]
    return voxels_tip if bank_counts_voxels(bank, volume) else spots_tip


def quick_edit_cutoff_tip(ctx, channel: str | None = None) -> str:
    """The tooltip of an ON-cutoff quick-edit, by the cutoff it edits now (:func:`quick_edit_cutoff_is_count`)."""
    if not quick_edit_cutoff_is_count(ctx, channel):
        return ON_INTENSITY_TIP
    bank = count_bank_for_metric(ctx.state.channel.active_metric)
    return count_cutoff_tip(bank, quick_edit_cutoff_is_voxels(ctx, channel))


def quick_edit_cutoff_is_voxels(ctx, channel: str | None = None) -> bool:
    """True when a quick-edit is editing the voxel count's cutoff in a whole-volume dataset: the count it cuts is of voxels
    there (Cell Gating heads it "voxel count"), so the box is captioned and explained as that and not as spots."""
    return (quick_edit_cutoff_is_count(ctx, channel)
            and bank_counts_voxels(count_bank_for_metric(ctx.state.channel.active_metric), dataset_is_volume(ctx)))


def on_cutoff_caption(count: bool, *, voxels: bool = False) -> str:
    """What an ON-cutoff quick-edit is called while it edits the count cutoff (*count*; *voxels* when that count is the
    voxel count of a whole-volume dataset) or the intensity one."""
    if count and voxels:
        return "ON voxels"
    return "ON spots" if count else "ON threshold"


def refresh_thresh_frac_quick_edit(ctx) -> None:
    """Sync the ON-cutoff quick-edits to the active channel's cutoff.

    There are three of these quick-edits — Plotting's band, the Segmentation
    (Review Image) controls row, and the Image Table controls row — all editing
    one per-channel value. *Which* value follows the selected Property: an
    intensity metric edits ThreshFracOn, a spot count edits ThreshCountOn. The
    caption and the range move with the target in the same pass, so the number on
    screen is always the number being written.

    The Plotting band's is a control spec (``review/core/plotting_band.py``,
    ``ON_CUTOFF``) on the band's binder: its caption, range, places, tooltip and
    value are read from the state by the binder, which sets the range before the
    value, and its row and page are retitled by the binder's own after-refresh
    hook. So for it this re-reads the binder (:func:`refresh_plotting_band`).

    The other two are hand-built ``Stepper``s, synced here: the range has to
    widen *before* the value is set, because ``Stepper.setValue`` clamps to it
    and the count default is negative — a stepper still pinned at ``minimum=0``
    would silently display 0, which means "cells with at least one spot" rather
    than "every cell". Signals are blocked so this display sync doesn't loop
    back through the write handler (``Stepper.setValue`` emits
    ``valueChanged``). No-op for any stepper that hasn't been built yet.

    A8/D-thresh: ctx-native — the status-chip refresh and the cutoff read both
    take ``ctx``, and each quick-edit stepper resolves through ``ctx.widgets``.
    """

    def _sync(attr: str, *, channel: str | None = None,
              label_attr: str | None = None) -> None:
        stepper = ctx.widgets.get_or_none(attr)
        if stepper is None:
            return
        count = quick_edit_cutoff_is_count(ctx, channel)
        value = (count_cutoff_for_metric(ctx, ctx.state.channel.active_metric, channel) if count
                 else get_thresh_frac_on(ctx, channel))
        blocked = stepper.blockSignals(True)
        try:
            stepper.setRange(-1.0 if count else 0.0, 1e9)
            stepper.setDecimals(0 if count else 1)
            stepper.setSingleStep(1.0)
            # No unit inside the box: the caption beside it already reads "ON
            # spots", so a suffix repeats in the one place the user is typing.
            stepper.setSuffix("")
            stepper.setValue(float(value))
            stepper.setToolTip(quick_edit_cutoff_tip(ctx, channel))
            # setRange / setDecimals / setSuffix each re-run Stepper._update_size,
            # which resets the width bounds — undoing the setFixedWidth its host
            # row applied at build time and reflowing the band. Re-pin it —
            # through ``pinWidth``, which in phone layout's touch mode keeps the
            # width the − / + need instead of the desk's.
            stepper.pinWidth(theme.Metrics.stepper_w)
        finally:
            stepper.blockSignals(blocked)
        lbl = ctx.widgets.get_or_none(label_attr) if label_attr else None
        if lbl is not None:
            lbl.setText(on_cutoff_caption(count, voxels=quick_edit_cutoff_is_voxels(ctx, channel)))

    # The Plotting band's quick-edit has no channel picker of its own — it edits
    # the app's ACTIVE channel; its binder re-reads it, its row and its page.
    refresh_plotting_band(ctx)
    # The Segmentation quick-edit follows the active channel too.
    _sync("_review_thresh_frac_stepper", label_attr="_review_thresh_frac_lbl")

    # The Image Table quick-edit has its OWN channel dropdown, so it must follow
    # THAT channel — not the active one. Syncing it to the active channel here was
    # clobbering the user's per-channel value with the active channel's (often 0),
    # so a threshold set on the Image Table appeared to reset to zero.
    # It also decides count-vs-intensity from that channel: a channel with no
    # spot-count column keeps the intensity cutoff, which is the only one it has.
    it_cb = ctx.widgets.get_or_none("_image_table_thresh_chan_cb")
    it_chan = (it_cb.currentText().strip().lower() or None) if it_cb is not None else None
    _sync("_image_table_thresh_frac_stepper", channel=it_chan,
          label_attr="_image_table_thresh_frac_lbl")


def get_fluor_gate(ctx, channel: str) -> float:
    """The FluorGating floor in force for a channel (``0.0`` = off).

    A8 teardown: reads the typed ``CellGatingState`` slice (post-R6), so it takes
    ``ctx``. The slice defaults an unset channel to 0.0 (gate off) — the same
    value the old tab-not-built guard returned — independent of whether the
    lazily-built Cell Gating tab exists. Off for every channel while scatter
    gates define inclusion, like :func:`get_all_fluor_gates`."""
    return fluor_gate_in_force(ctx.state.cell_gating, channel)



def active_channel_label(ctx) -> str:
    """Return the dropdown label corresponding to the active channel.

    A8 teardown: pure ``ctx.state.channel`` + the ctx ``ratio_label_for`` leaf."""
    active_val_col = ctx.state.channel.active_val_col
    if is_ratio_key(active_val_col):
        ratio_name = ratio_name_from_key(active_val_col)
        for r in ctx.state.channel.ratio_metrics:
            if r.name == ratio_name:
                return ratio_label_for(ctx, r)
        return ratio_name.upper()
    if is_shape_column(active_val_col):
        return shape_column_label(active_val_col)
    return ctx.state.channel.active_channel.upper()



def ratio_label_for(ctx, ratio: RatioMetric) -> str:
    """Return the dropdown label for a ratio (e.g. ``"GFP/MCHERRY"``).

    Disambiguates by appending ``[name]`` if two ratios share a label.

    A8 teardown: pure ``ctx.state.channel``."""
    base = ratio.display_label()
    same_base = [r for r in ctx.state.channel.ratio_metrics if r.display_label() == base]
    if len(same_base) > 1:
        return f"{base} [{ratio.name}]"
    return base



def on_metric_selected(ctx) -> None:
    """Handle the per-tab (legacy hidden) metric selector change.

    A8/D-thresh: ctx-native — the metric combo resolves through ``ctx.widgets``
    and the set_active_metric handoff takes ``ctx``."""
    from review.data.metric_labels import METRIC_LABEL_TO_KEY
    metric_var = ctx.widgets.get_or_none("_metric_var")
    metric_label = metric_combo_label(metric_var) if metric_var is not None else ""
    metric = METRIC_LABEL_TO_KEY.get(metric_label, "mean_intensity")
    set_active_metric(ctx, metric)



