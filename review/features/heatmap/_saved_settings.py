"""Put the Heat Map settings a dataset or a saved view brought onto the page.

``review.persistence.heatmap_layouts`` reads and writes the section of ``persistence.json``; it leaves the loaded
settings on ``HeatmapState.persisted_settings``, and this puts them on the slice and the page's controls.
"""

from __future__ import annotations

import logging
import math

from core.safe import swallowed
from review.domain.saved_shapes import usable_heat_map_settings
from review.core.timepoint_sync import set_focus_tp
from review.features.heatmap.layout_view import refresh_heatmap_layout_panel

_logger = logging.getLogger("review")


def show_loaded(ctx) -> None:
    """Show what ``heatmap_layouts.load_from_data_dir`` has just read: the layout list, then the settings."""
    if hasattr(ctx.window, "_heatmap_layout_table"):
        try:
            refresh_heatmap_layout_panel(ctx)
        except Exception:
            swallowed()  # was: pass (silent except)
    apply_persisted_settings(ctx)


def sync_widgets_to_slice(ctx) -> None:
    """Re-read the heat-map page's controls from its slice.

    The slice and the controls have to agree, and only one of the two paths
    that write the slice was pushing. ``apply_persisted_settings`` sets both as
    it reads a saved block; ``reset_scopes.reset_view`` called
    ``restore_slice_defaults`` and stopped, so after a Reset View every heat-map
    control still showed what the user had set while the slice held the
    default. ``label_from_sample_map`` is the first setting on this slice that
    defaults to ``True``, so that gap turns a feature back **on** underneath an
    unchecked box, which reads as the feature ignoring its own control.

    The page's controls are specs kept on the slice by one binder
    (``review/features/heatmap/controls.py``), so re-reading them is one
    refresh of it; the Colour map, which is no spec, is the one widget the slice
    does not drive. Safe before the tab is built: with no binder there is
    nothing to refresh.
    """
    binder = ctx.widgets.get_or_none("_heatmap_binder")
    if binder is not None:
        binder.refresh()


def apply_persisted_settings(ctx) -> None:
    """Put any settings loaded from disk onto the heat-map slice and its controls.

    Safe to call before the heatmap tab is built — does nothing in that case.

    Fully ctx-native (D-persist): the loaded settings + the cmap/vmin/vmax
    display stamps live on the typed ``ctx.state.heatmap`` slice, and every
    widget handle resolves through ``ctx.widgets`` (they self-register at their
    heatmap tab build sites). Persistence names neither the god-object nor the
    never-serialised ``AppRuntime`` namespace.

    The settings are written to the slice, never into a widget: the page's
    controls are specs that read it (``sync_widgets_to_slice``). The Colour map
    is the one widget with no spec, so it is set directly.
    """
    hm = ctx.state.feature_slice("heatmap")
    settings = hm.persisted_settings if hm is not None else None
    if not isinstance(settings, dict) or not settings:
        return
    settings = usable_heat_map_settings(settings)
    cmap_cb = ctx.widgets.get_or_none("_heatmap_cmap_cb")
    scale_cb = ctx.widgets.get_or_none("_heatmap_scale_cb")
    # Bail until the tab is built; init/build will call us again.
    if cmap_cb is None and scale_cb is None:
        return

    cmap = str(settings.get("cmap") or "")
    if cmap and cmap_cb is not None:
        # ``_heatmap_cmap_cb`` is a LutSelector, not a QComboBox — use its
        # setLut(name, reversed) API and split the trailing "_r" convention
        # that the heatmap tab uses for reversed colormaps.
        base = cmap[:-2] if cmap.endswith("_r") else cmap
        rev = cmap.endswith("_r")
        blocked = cmap_cb.blockSignals(True)
        try:
            cmap_cb.setLut(base, rev)
        finally:
            cmap_cb.blockSignals(blocked)
        if hm is not None:
            hm.cmap_name = cmap

    if hm is not None:
        # A mode this build does not list (a file from a build that offered "Manual") is kept on the slice as saved,
        # as it always was; its control then keeps showing what it showed rather than a wrong one.
        hm.scale_mode = str(settings.get("scale_mode") or "Auto")
        for key in ("vmin", "vmax"):
            v = settings.get(key)
            if isinstance(v, (int, float)) and math.isfinite(float(v)):
                setattr(hm, key, float(v))
        hm.repset_avg = bool(settings.get("repset_avg", False))
        hm.log_scale = bool(settings.get("log_scale", False))
        # The per-cell ``±`` and the sample-map tick labels. The defaults here are
        # the dataclass defaults on ``HeatmapState`` and differ from each other —
        # a file that predates either key restores the tab's own behaviour rather
        # than a blanket False, which for the tick labels would silently turn the
        # feature off for every plate saved before it existed.
        hm.show_error = bool(settings.get("show_error", False))
        hm.label_from_sample_map = bool(settings.get("label_from_sample_map", True))

    # Selected timepoint. The page's timepoints are filled by
    # ``refresh_heatmap_timepoints`` (called just before this on tab build);
    # the caller's ``_redraw`` then renders the restored timepoint.
    if hm is not None and hm.tp_values:
        _restore_timepoint(ctx, hm, settings)
    sync_widgets_to_slice(ctx)


def _timepoint_index(tp_values: list, target: float) -> int | None:
    """Index of *target* in *tp_values*, or ``None`` when it is not there.

    Compared with a tolerance rather than ``==``: the values make a round trip
    through JSON and a timepoint read back from a CSV as ``23.999999999999996``
    is the same hour the user chose.
    """
    for i, value in enumerate(tp_values):
        try:
            if math.isclose(float(value), target, rel_tol=1e-9, abs_tol=1e-9):
                return i
        except (TypeError, ValueError):
            continue
    return None


def _restore_timepoint(ctx, hm, settings: dict) -> None:
    """Put the page back on the saved timepoint.

    By **value** whenever the saved settings carry one. The index this used to
    restore from is a position in a list the dataset owns, and the documented
    add-timepoints workflow (§9.7) re-runs a plate with extra timepoints and
    reloads it — which leaves every saved index pointing at a different hour,
    silently, on a tab whose whole output is one timepoint.

    A saved value that this plate no longer has is *not* fallen back to the
    index: the page is left where it was (the shared focus timepoint, else the
    first), and the mismatch is logged. Falling back would restore an arbitrary
    timepoint that looks exactly like a restored one. Only a file written before
    ``tp_value`` existed uses the index.

    The timepoint the page draws is the shared focus timepoint
    (``review/core/timepoint_sync.py``), so restoring it sets that, silently:
    Distribution agrees with the restored view, and nothing redraws here.
    """
    tp_value = settings.get("tp_value")
    tp_values = list(hm.tp_values or [])
    if isinstance(tp_value, (int, float)) and not isinstance(tp_value, bool):
        target = float(tp_value)
        if not math.isfinite(target):
            return
        index = _timepoint_index(tp_values, target)
        if index is None:
            _logger.info(
                "heatmap: the saved timepoint (%g) is not among this plate's "
                "timepoints (%s); showing the default one instead.",
                target, ", ".join(f"{float(v):g}" for v in tp_values) or "none",
            )
            return
    else:
        tp_idx = settings.get("tp_index")
        if not isinstance(tp_idx, int) or isinstance(tp_idx, bool):
            return
        index = max(0, min(tp_idx, len(tp_values) - 1))
    set_focus_tp(ctx, tp_values[index], emit=False)
