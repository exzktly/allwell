"""Saving and restoring the Bar Plots page's choices.

The page's state is its ``BarPlotState`` and the bar options on the shared ``PlotState`` that its controls show
(``controls.py``); a saved view is taken from that state and written back into it, never read off a widget or pushed
into one. Reached through the registry's ``view_state_io`` hook, so ``persistence`` never names this feature, and a
reset through the ``barplot.reset_view`` service.

The block's keys and spellings are the ones saved views have always carried. The one widget read left is the hidden
legacy timepoint combo (``_bar_tp_cb``), whose text is the ``timepoint`` key: export code still reads that combo, and
the authoritative selection is ``tp_selections``.
"""

from __future__ import annotations

from review.core.multi_pickers import refresh_face
import logging
from typing import Any

from core.safe import swallow, swallowed
from review.core.ui_helpers import multiselect_button_text
from review.domain.bar_colors import BAR_COLOR_MODES
from review.features.barplot import _per_cell_mode as pcm
from review.features.barplot.controller import refresh_controls

_logger = logging.getLogger("review")


def _combo_text(ctx, attr: str) -> str | None:
    w = ctx.widgets.get_or_none(attr)
    if w is None:
        return None
    try:
        return str(w.currentText())
    except Exception:
        return None


def snapshot_bar(ctx) -> dict:
    out: dict[str, Any] = {}
    tp = _combo_text(ctx, "_bar_tp_cb")
    if tp is not None:
        out["timepoint"] = tp
    sels = ctx.state.bar.tp_selections
    if isinstance(sels, dict) and sels:
        out["timepoint_selections"] = {k: bool(v) for k, v in sels.items()}
    _bar = ctx.state.feature_slice("bar")
    if _bar is not None:
        out["swarm"] = bool(_bar.swarm)
        out["violin"] = bool(_bar.violin)
        out["histogram"] = bool(getattr(_bar, "histogram", False))
        out["hist_bins"] = int(getattr(_bar, "hist_bins", 30))
        out["violin_smooth"] = int(getattr(_bar, "violin_smooth", 100))
        # *Then relative to*, by variable and value **id** — a renamed value
        # restored by label would silently point at a different condition.
        # Written only when on, so an older reader finds nothing it misreads.
        if _bar.relative_to_on():
            out["relative_to"] = {
                "variable_id": str(_bar.rel_variable_id),
                "value_id": str(_bar.rel_value_id),
                "within": [str(v) for v in (_bar.rel_within or [])],
            }
    plot = getattr(ctx.state, "plot", None)
    if plot is not None:
        if hasattr(plot, "bar_group_mode"):
            out["group_mode"] = str(plot.bar_group_mode)
        if hasattr(plot, "bar_pool_replicates"):
            out["pool_replicates"] = bool(plot.bar_pool_replicates)
        if hasattr(plot, "bar_err_kind"):
            out["bar_err_kind"] = str(plot.bar_err_kind)
        if hasattr(plot, "bar_show_mode"):
            out["bar_show_mode"] = str(plot.bar_show_mode)
        if hasattr(plot, "bar_color_mode"):
            out["bar_color_mode"] = str(plot.bar_color_mode)
        # Properties → Bars: the bar width (0.0 = automatic) and the spacing
        # inside a timepoint group. A saved figure reopened at another width
        # is the same data drawn differently, which is what a view file exists
        # to prevent.
        if hasattr(plot, "bar_width"):
            out["bar_width"] = float(plot.bar_width)
        if hasattr(plot, "bar_group_spacing"):
            out["bar_group_spacing"] = float(plot.bar_group_spacing)
        if hasattr(plot, "swarm_spacing"):
            out["swarm_spacing"] = float(plot.swarm_spacing)
        # The user's drag-to-reorder bar layout. ``ordered_bar_keys``
        # falls back to the canonical order when the saved list doesn't
        # cover the current dataset's keys, so an empty / stale list is
        # benign.
        order = getattr(plot, "bar_order", None)
        if isinstance(order, list) and order:
            out["bar_order"] = [str(k) for k in order]
    return out


def _set_combo_if_valid(ctx, attr: str, value: str) -> None:
    w = ctx.widgets.get_or_none(attr)
    if w is None:
        return
    with swallow("view_state: could not set the bar timepoint combo"):
        items = [w.itemText(i) for i in range(w.count())]
        if value in items:
            w.setCurrentText(value)
            return
        low = str(value).lower()
        for it in items:
            if it.lower() == low:
                w.setCurrentText(it)
                return


def apply_bar(ctx, state: dict) -> None:
    """Restore *state* into the page's state, then have the controls re-read it. Nothing redraws here."""
    if "timepoint" in state:
        _set_combo_if_valid(ctx, "_bar_tp_cb", str(state["timepoint"]))
    if "timepoint_selections" in state and isinstance(state["timepoint_selections"], dict):
        try:
            # Intersect with the dataset's current timepoint keys so a saved
            # selection from a slightly differently-formatted run doesn't leave
            # orphan keys that the popup ignores. ``update_bar_tp_menu`` keys
            # via ``f"{t:.4g}"``; we keep whatever is in the saved file as the
            # authoritative selection unless the key is no longer present.
            current = dict(ctx.state.bar.tp_selections or {})
            saved = {str(k): bool(v) for k, v in state["timepoint_selections"].items()}
            merged = {k: (saved[k] if k in saved else False) for k in current}
            # When the saved set covers every current timepoint (common when
            # nothing's changed between runs), use it verbatim.
            if set(saved.keys()) >= set(current.keys()):
                merged = {k: saved.get(k, False) for k in current}
            ctx.state.bar.tp_selections = merged or saved
        except Exception:
            swallowed()  # was: pass (silent except)
        # Sync the hidden back-compat combo + the picker button's "Timepoints: …
        # selected" readout so every downstream reader (export, status text, the
        # popup itself) reflects the restored selection.
        try:
            sels = ctx.state.bar.tp_selections or {}
            hidden = ctx.widgets.get_or_none("_bar_tp_cb")
            if hidden is not None and sels:
                for tp_str in sorted(sels.keys(), key=lambda s: float(s)):
                    if sels[tp_str]:
                        hidden.setCurrentText(tp_str)
                        break
            btn = ctx.widgets.get_or_none("_bar_tp_button")
            if btn is not None:
                refresh_face(btn, multiselect_button_text("Timepoints", sels))
        except Exception:
            _logger.debug("view_state: bar tp post-restore sync failed", exc_info=True)
    _bar = ctx.state.feature_slice("bar")
    if _bar is not None:
        _restore_bar_mode(_bar, state)
        # Absent means off: a saved view written before the setting existed,
        # or with it off, restores as stage 1 alone.
        rel = state.get("relative_to")
        rel = rel if isinstance(rel, dict) else {}
        _bar.rel_variable_id = str(rel.get("variable_id", "") or "")
        _bar.rel_value_id = str(rel.get("value_id", "") or "")
        within = rel.get("within")
        _bar.rel_within = ([str(v) for v in within if v]
                           if isinstance(within, (list, tuple)) else [])
        if "violin_smooth" in state:
            try:
                _bar.violin_smooth = pcm.clamp_smooth(state["violin_smooth"])
            except (TypeError, ValueError):
                swallowed()
    plot = getattr(ctx.state, "plot", None)
    if plot is not None:
        if "group_mode" in state and str(state["group_mode"]) in ("well", "timepoint"):
            plot.bar_group_mode = str(state["group_mode"])
        if "pool_replicates" in state:
            plot.bar_pool_replicates = bool(state["pool_replicates"])
        if str(state.get("bar_err_kind")) in ("none", "sem", "sd", "ci95"):
            plot.bar_err_kind = str(state["bar_err_kind"])
        if str(state.get("bar_show_mode")) in ("mean", "mean_spread", "all_pts"):
            plot.bar_show_mode = str(state["bar_show_mode"])
        if str(state.get("bar_color_mode")) in BAR_COLOR_MODES:
            plot.bar_color_mode = str(state["bar_color_mode"])
        restore_bar_geometry(plot, state)
        if "bar_order" in state and isinstance(state["bar_order"], list):
            plot.bar_order = [str(k) for k in state["bar_order"]]
    refresh_controls(ctx)


def restore_bar_geometry(plot, state: dict) -> None:
    """Properties → Bars from a saved view, keeping only values that can be drawn.

    A width outside ``[0, 1]``, a group spacing outside ``[0, 5]`` or a
    beeswarm point spacing outside ``[0, 5]`` is not a layout, it is a damaged
    file; each is dropped on its own so a bad width does not also take a good
    spacing with it, and the field keeps its current value.
    """
    for key, lo, hi in (("bar_width", 0.0, 1.0), ("bar_group_spacing", 0.0, 5.0),
                        ("swarm_spacing", 0.0, 5.0)):
        if key not in state:
            continue
        try:
            value = float(state[key])
        except (TypeError, ValueError):
            swallowed()
            continue
        if lo <= value <= hi:
            setattr(plot, key, value)


def _restore_bar_mode(bar, state: dict) -> None:
    """The Bar tab's per-cell mode (``swarm`` / ``violin`` / ``histogram``) and the histogram's bin count.

    The three flags are one choice, so a block that names any of them sets all three, an absent key meaning off: a
    view saved before the histogram existed says ``violin: true`` and nothing about histograms, and applied over a
    live histogram it must not leave both on. A damaged block with two on keeps one, histogram before violin before
    beeswarm — the order ``_per_cell_mode.per_cell_mode`` reads them in. ``hist_bins`` is kept only as a whole
    number in the Bins box's range (2–200); anything else leaves the current count."""
    if any(k in state for k in ("swarm", "violin", "histogram")):
        histogram = state.get("histogram") is True
        violin = state.get("violin") is True and not histogram
        bar.histogram = histogram
        bar.violin = violin
        bar.swarm = state.get("swarm") is True and not (histogram or violin)
    bins = state.get("hist_bins")
    if isinstance(bins, int) and not isinstance(bins, bool) and 2 <= bins <= 200:
        bar.hist_bins = bins


def reset_bar(ctx) -> None:
    """The page's choices back to a new session's (the plot-level bar options are reset with the plot state)."""
    _bar = ctx.state.feature_slice("bar")
    if _bar is None:
        return
    _bar.swarm = False
    _bar.violin = False
    _bar.histogram = False
    _bar.hist_bins = 30
    _bar.violin_smooth = 100
    _bar.rel_variable_id = ""
    _bar.rel_value_id = ""
    _bar.rel_within = []
    refresh_controls(ctx)
