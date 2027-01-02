"""Heatmap layout persistence — ``heatmap_layouts`` section of ``persistence.json``.

The section wraps the layouts in an object so visual settings (cmap, scale
mode, vmin/vmax, rep-set average, log scale, the per-cell ``±`` error, the
sample-map tick labels and the selected timepoint) persist alongside.
Legacy ``heatmap_layouts.json`` sidecars are migrated on first load by ``_doc``.

The timepoint is stored as a value, not as a position in the combo: adding
timepoints to a plate and reloading it (the add-timepoints workflow) rebuilds
that combo, so a saved index comes back naming a different hour. A saved value
this plate does not have restores nothing and says so rather than picking a
neighbour that would be indistinguishable from the real one.
"""

from __future__ import annotations

import math

from review.domain.heatmap_layout import layouts_from_dict
from review.domain.numeric import nearest_index
from review.persistence import _doc

# The widgets ``_saved_settings.apply_persisted_settings`` treats as proof that the Heat Map tab
# has been built. Named once so the save side and the restore side cannot come to
# disagree about what "built" means. Both live on the page's Display root, which
# is built with the page; the Statistics page's controls are not markers, being
# built for the inspector when that row opens.
_BUILT_MARKERS = ("_heatmap_cmap_cb", "_heatmap_scale_cb")


def _tab_was_built(app) -> bool:
    """Whether the Heat Map tab exists in this session.

    ``ctx.widgets.register`` also stamps ``app._<name>``, so these attributes
    appear exactly when the tab's controls do.
    """
    return any(getattr(app, name, None) is not None for name in _BUILT_MARKERS)


def _collect_settings(app) -> dict:
    hm = app._app_state.feature_slice("heatmap")
    if not _tab_was_built(app):
        # Nothing has been read out of the widgets, because there are none.
        # ``load_from_data_dir`` parks the file's settings on
        # ``hm.persisted_settings`` and ``apply_persisted_settings`` bails on
        # exactly this test, so the typed fields below are all still at their
        # dataclass defaults — reading them here and writing the answer to disk
        # replaced a saved ``{cmap: magma, scale_mode: Manual, vmin: 10.0,
        # vmax: 900.0, repset_avg: True, log_scale: True, tp_value: 72.0}`` with
        # ``{cmap: '', scale_mode: Auto, vmin: None, vmax: None,
        # repset_avg: False, log_scale: False, tp_value: None}``. Any save at
        # all did it: another section's autosave writes the whole document.
        #
        # So hand back what was loaded, unchanged. A reset clears the slice
        # (``state_defaults.restore_slice_defaults`` puts ``persisted_settings``
        # back to ``None``) before it saves, so a reset still empties the
        # section rather than being undone here.
        saved = getattr(hm, "persisted_settings", None) if hm is not None else None
        return dict(saved) if isinstance(saved, dict) else {}

    def _f(v) -> float | None:
        if isinstance(v, (int, float)) and math.isfinite(float(v)):
            return float(v)
        return None
    # The timepoint the page shows, by value and by position. The page draws the timepoint nearest the shared focus
    # timepoint (``review/core/timepoint_sync.py``), else the first; its list is rebuilt from the plate's timepoints
    # every time they change, so a position alone names a different hour after the add-timepoints workflow extends a
    # run — the value is what the user chose and the position is only where it happened to sit. ``None`` and ``0``
    # when the tab has never been built (no values).
    tp_values = list(hm.tp_values or []) if hm is not None else []
    shown = nearest_index(tp_values, app._app_state.plot.focus_timepoint)
    tp_index = shown if shown is not None else 0
    tp_value = float(tp_values[tp_index]) if 0 <= tp_index < len(tp_values) else None
    return {
        # cmap / vmin / vmax are the typed HeatmapState display stamps (D-persist;
        # they moved off the loose ``app._heatmap_*`` runtime attrs).
        "cmap": str((hm.cmap_name if hm is not None else "") or ""),
        "scale_mode": str((hm.scale_mode if hm is not None else "Auto") or "Auto"),
        "vmin": _f(hm.vmin) if hm is not None else None,
        "vmax": _f(hm.vmax) if hm is not None else None,
        "repset_avg": bool(hm.repset_avg if hm is not None else False),
        "log_scale": bool(hm.log_scale if hm is not None else False),
        "show_error": bool(hm.show_error if hm is not None else False),
        # Written even though it defaults to True, so a user who turned it off
        # gets it back off. The *read* side is what carries the default: a file
        # saved before this key existed has no opinion about it, and the tab
        # should behave for that plate the way it does for a new one.
        "label_from_sample_map": bool(
            hm.label_from_sample_map if hm is not None else True),
        # Selected timepoint, by value. ``tp_index`` is still written for
        # older builds reading this file, and is what a file written before
        # ``tp_value`` existed restores from; the value wins whenever it is
        # present.
        "tp_index": tp_index,
        "tp_value": tp_value,
    }


def save_to_data_dir(ctx) -> None:
    app = ctx.window  # transitional bridge (B4)
    if not app._app_state.dataset.data_dir:
        return
    layouts = list(ctx.runtime.heatmap.layouts or [])
    payload = {
        "layouts": [lay.to_dict() for lay in layouts],
        "settings": _collect_settings(app),
    }
    _doc.set_section(ctx, "heatmap_layouts", payload)


def load_from_data_dir(ctx) -> bool:
    """Read the section onto the runtime's layouts and the slice; False with no dataset open.

    ``review.features.heatmap._saved_settings.show_loaded`` puts what was read on the page."""
    app = ctx.window  # transitional bridge (B4)
    if not app._app_state.dataset.data_dir:
        return False
    data = _doc.take_section(ctx, "heatmap_layouts")
    # A plate with no saved arrangements has none — carrying the previous
    # plate's across the swap left layouts in the sidebar naming wells and
    # metrics this dataset may not have, and its persisted settings driving
    # this dataset's heat map. So an absent section clears rather than returns.
    if not isinstance(data, dict):
        data = {}
    ctx.runtime.heatmap.layouts = layouts_from_dict(data.get("layouts", []) or [])
    settings = data.get("settings", {}) or {}
    hm = app._app_state.feature_slice("heatmap")
    if isinstance(settings, dict) and hm is not None:
        # Deposit onto the typed slice; ``apply_persisted_settings`` reads it back
        # via ``ctx.state`` (was the loose ``app._heatmap_persisted_settings``).
        hm.persisted_settings = settings
        hm.restored_layout = None       # the previous dataset's view brought it
    return True
