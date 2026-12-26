"""Saving and restoring the Scatter Plot page's choices.

The page's state is its ``ScatterState`` (the sub-tab, the eight axis pickers, Layout, Color by time, the gate
options), the runtime timepoint selections of its two pages and the highlighted saved-cell set; a saved view is taken
from that state and written back into it, never read off a combo box or pushed into one. Reached through the registry's
``view_state_io`` hook, so ``persistence`` never names this feature, and a reset through the ``scatter.reset_view``
service.

The block's keys and spellings are the ones saved views have always carried (``ch_x``, ``metric_x``, ``ch_y``,
``metric_y``, ``timepoint``, ``agg_ch_x`` … ``agg_metric_y``, ``mode``, ``layout``, ``color_by_tp``, ``gates_hidden``,
``apply_gates_to_points``, ``highlight_saved_cells``, ``tp_selections``, ``agg_tp_selections``), and the nanowell axes
(``nw_x`` … ``agg_nw_y``). An axis key is written
only for a page that is built, as it always was. The one widget read left is the hidden legacy timepoint combo
(``_scatter_tp_cb``), whose text is the ``timepoint`` key: export code still reads that combo.
"""

from __future__ import annotations

import logging
from typing import Any

from core.safe import swallow, swallowed
from review.features.scatter import _axes
from review.features.scatter.controls import LAYOUTS

_logger = logging.getLogger("review")

#: ``key -> (kind, axis, aggregate page, a widget the page registers, which says it is built)``.
_AXIS_KEYS = {f"{'agg_' if agg else ''}{kind}_{axis}": (kind, axis, agg)
              for agg in (False, True) for kind in ("ch", "metric") for axis in ("x", "y")}
#: The key order a restore applies them in: a Property is judged against the channel restored just before it.
_AXIS_ORDER = ("ch_x", "metric_x", "ch_y", "metric_y", "agg_ch_x", "agg_metric_x", "agg_ch_y", "agg_metric_y")
#: The nanowell pickers' metrics, which the axes are under Observations: Nanowells. ``""`` is the page's default pair.
_NANOWELL_KEYS = ("nw_x", "nw_y", "agg_nw_x", "agg_nw_y")


def _built(ctx, agg: bool) -> bool:
    """Whether the page is built: its axis pickers are specs of an inspector page that exists only while open, so the
    page's own canvas says it."""
    return ctx.widgets.get_or_none("_scatter_agg_canvas" if agg else "_scatter_canvas") is not None


def card_for_view(ctx, block: dict):
    """The plot card a saved view's *block* is drawn on: each sub-tab has its own. A block that names none is the per-cell
    page, which is the one the tab opens on."""
    return ctx.widgets.get_or_none("_scatter_agg_card" if block.get("mode") == "aggregate" else "_scatter_card")


def _combo_text(ctx, attr: str) -> str | None:
    w = ctx.widgets.get_or_none(attr)
    if w is None:
        return None
    try:
        return str(w.currentText())
    except Exception:
        return None


def _restore_highlight(ctx, name) -> None:
    """Restore the highlighted saved-cell set; a set deleted since is named, not dropped."""
    from review.core.cell_sets import find, set_highlighted
    sets = getattr(ctx.state, "cell_sets", None)
    if sets is None:
        return
    if name and find(ctx, str(name)) is None:
        set_highlighted(ctx, None)
        sets.missing_highlight = str(name)
    else:
        set_highlighted(ctx, str(name) if name else None)


def snapshot_scatter(ctx) -> dict:
    out: dict[str, Any] = {}
    for key in _AXIS_ORDER:
        kind, axis, agg = _AXIS_KEYS[key]
        if _built(ctx, agg):
            out[key] = (_axes.axis_channel(ctx, axis, agg) if kind == "ch" else _axes.axis_metric_label(ctx, axis, agg))
    st = ctx.state.feature_slice("scatter")
    if st is not None:
        out.update({key: str(getattr(st, key) or "") for key in _NANOWELL_KEYS if _built(ctx, key.startswith("agg_"))})
    tp = _combo_text(ctx, "_scatter_tp_cb")
    if tp is not None:
        out["timepoint"] = tp
    # Which sub-tab (per-cell vs aggregate) was active, plus the per-cell display choices (Layout, "Color by time" and
    # "Show gates") — all of them shape the rendered scatter.
    _sc = ctx.state.feature_slice("scatter")
    if _sc is not None:
        if _sc.mode:
            out["mode"] = str(_sc.mode)
        out["layout"] = str(_sc.layout)
        out["color_by_tp"] = bool(_sc.color_by_tp)
        out["gates_hidden"] = bool(_sc.gates_hidden)
        out["apply_gates_to_points"] = bool(_sc.apply_gates_to_points)
        _sets = getattr(ctx.state, "cell_sets", None)
        out["highlight_saved_cells"] = _sets.highlight if _sets is not None else None
        store = getattr(ctx.widgets.get_or_none("_scatter_binder"), "store", None)
        if store is not None and store.nanowells():
            page = "aggregate" if _sc.mode == "aggregate" else "cells"
            words = {o.value: o.label for o in store.nw_metric_options(page)}
            # What the figure's two axes are called, for a saved plot's caption (x, then y).
            out["nw_axis_labels"] = [words.get(key, key) for key in store.nw_axes(page)]
    # Per-timepoint multi-select checkboxes for each sub-tab (the dataset-wide timepoint filter the user can toggle).
    for key, sel in (
        ("tp_selections", ctx.runtime.scatter.tp_selections),
        ("agg_tp_selections", ctx.runtime.scatter.agg_tp_selections),
    ):
        if isinstance(sel, dict) and sel:
            out[key] = {str(k): bool(v) for k, v in sel.items()}
    return out


def _match(value: str, options) -> str | None:
    """The entry of *options* a saved *value* names — exactly, else ignoring case (a channel saved as ``gfp`` before the
    lists displayed ``GFP``) — or ``None`` when the dataset does not offer it."""
    values = [o.value for o in options if o.enabled]
    if value in values:
        return value
    low = str(value).lower()
    return next((v for v in values if str(v).lower() == low), None)


def apply_scatter(ctx, state: dict) -> None:
    """Restore *state* into the page's state, then have the controls re-read it."""
    st = ctx.state.feature_slice("scatter")
    if st is not None:
        for key in _AXIS_ORDER:
            if key not in state:
                continue
            kind, axis, agg = _AXIS_KEYS[key]
            options = (_axes.channel_options(ctx, agg) if kind == "ch" else _axes.metric_options(ctx, axis, agg))
            hit = _match(str(state[key]), options)
            if hit is not None:         # what this dataset or build does not offer is left as it is
                setattr(st, key, hit)
        for key in _NANOWELL_KEYS:
            if isinstance(state.get(key), str):     # one this dataset lacks draws as the default (``ScatterStore.nw_axes``)
                setattr(st, key, state[key])
    if "timepoint" in state:
        combo = ctx.widgets.get_or_none("_scatter_tp_cb")
        if combo is not None:
            with swallow("view_state: could not set the scatter timepoint combo"):
                index = combo.findText(str(state["timepoint"]))
                if index >= 0:
                    combo.setCurrentIndex(index)
    # Restore the per-timepoint multi-select filters, intersected with the timepoints the current dataset actually has
    # (a saved tp may be gone).
    for skey, live in (
        ("tp_selections", ctx.runtime.scatter.tp_selections),
        ("agg_tp_selections", ctx.runtime.scatter.agg_tp_selections),
    ):
        saved = state.get(skey)
        if isinstance(saved, dict) and isinstance(live, dict):
            for tp_str in live:
                if tp_str in saved:
                    live[tp_str] = bool(saved[tp_str])
    # Refresh the timepoint-selector summary labels so the restored filter is reflected in the UI. The two display
    # refreshers are ctx-native functions the scatter builders stash on ``ctx.runtime.scatter``.
    for ref in (ctx.runtime.scatter.tp_display_refresh, ctx.runtime.scatter.agg_tp_display_refresh):
        if callable(ref):
            try:
                ref(ctx)
            except Exception:
                swallowed()
    # Display toggles: the typed state is the source of truth every renderer reads.
    if st is not None:
        # A record from before the layout was kept says nothing about it, and leaves it as it is.
        if state.get("layout") in LAYOUTS:
            st.layout = state["layout"]
        if "color_by_tp" in state:
            st.color_by_tp = bool(state["color_by_tp"])
        if "gates_hidden" in state:
            st.gates_hidden = bool(state["gates_hidden"])
        if "highlight_saved_cells" in state:
            _restore_highlight(ctx, state["highlight_saved_cells"])
        if "apply_gates_to_points" in state:
            st.apply_gates_to_points = bool(state["apply_gates_to_points"])
    # Every control of the page is a spec bound to that state: one refresh shows them.
    binder = ctx.widgets.get_or_none("_scatter_binder")
    if binder is not None:
        binder.refresh()
    # The active sub-tab goes last: it repopulates the lists (a stored choice is kept where still offered) and redraws.
    mode = state.get("mode")
    set_mode = ctx.runtime.scatter.set_mode
    if mode and callable(set_mode):
        try:
            set_mode(str(mode))
        except Exception:
            swallowed()


def reset_scatter(ctx) -> None:
    """The page's axis choices back to the page's defaults (``""``); the hidden timepoint shim to its first entry."""
    st = ctx.state.feature_slice("scatter")
    if st is not None:
        for key in (*_AXIS_ORDER, *_NANOWELL_KEYS):
            setattr(st, key, "")
    combo = ctx.widgets.get_or_none("_scatter_tp_cb")
    if combo is not None:
        try:
            if combo.count() > 0:
                combo.setCurrentIndex(0)
        except Exception:
            swallowed()
    binder = ctx.widgets.get_or_none("_scatter_binder")
    if binder is not None:
        binder.refresh()
