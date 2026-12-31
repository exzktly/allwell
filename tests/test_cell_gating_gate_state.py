"""R6 characterization — gate values live on CellGatingState, widgets are a view.

The FluorGating / ThreshFracOn values used to be read straight off the Cell
Gating tab's QLineEdits (``edit.text()``); every consumer — the core channel
layer, the CDF plot, persistence, saved-plots capture — reached through the
widget maps. R6 makes the typed ``CellGatingState`` slice the source of truth:
the ``editingFinished`` handlers parse the edits into the slice, persistence
load writes the slice directly, and the accessors read the slice.

These tests lock the data-flow contract with *real* QLineEdits offscreen —
gate-value propagation is data flow, not paint, so a silent slice↔widget
divergence (the scientific-corruption failure mode) fails loudly here.
"""
from __future__ import annotations

from types import SimpleNamespace

import pytest

pytest.importorskip("PySide6")

from PySide6.QtWidgets import QLineEdit

from review.core.app_runtime import AppRuntime
from review.core.widget_registry import WidgetRegistry
from review.core.cell_gating_state import CellGatingState
from review.core.channel_state import ChannelState
from review.core.dataset_state import DatasetState
from review.core.plot_state import PlotState
from tests._real_state import app_state, real, viewer_ctx


def _app(fluor=(), thresh=(), *, state=None, with_edits=True):
    """Fake app: real QLineEdits + the typed slice (+ handler stubs)."""
    app = SimpleNamespace()
    app._app_state = app_state(
        cell_gating=state if state is not None else CellGatingState(),
        # The post-D-thresh change-handler mirrors the value onto the ctxbar
        # quick-edit via refresh_thresh_frac_quick_edit → get_thresh_frac_on,
        # which reads the active channel + its 50.0 threshold default off the
        # channel slice (no steppers registered here → the mirror is a no-op).
        channel=real(ChannelState, active_channel="gfp",
                                active_metric="mean_intensity",
                                active_val_col="gfp_mean_intensity",
                                smfish_channels=set()),
        plot=real(PlotState),
        # The thresh change-handler persists via cell_gating.save_to_pipeline_info
        # (now ctx-native); with no data dir it returns early, so the pure-logic
        # fan-out test never touches disk / the god-object save method.
        dataset=real(DatasetState, data_dir=None),
    )
    if with_edits:
        app._cell_gating_fluor_gate_edits = {k: QLineEdit(v) for k, v in fluor}
        app._cell_gating_thresh_frac_edits = {k: QLineEdit(v) for k, v in thresh}
    # Stubs for the thresh change-handler's downstream fan-out.
    app._calls = []
    app._invalidate_stats_cache = lambda: app._calls.append("invalidate")
    app._redraw = lambda: app._calls.append("redraw")
    app._event_bus = SimpleNamespace(
        plot_options_changed=SimpleNamespace(emit=lambda s: app._calls.append("emit")))
    # The gate accessors + handlers read the slice / live handles via ctx
    # (post-R6 pure state; runtime stamps back onto app._cell_gating_*).
    app._ctx = viewer_ctx(
        state=app._app_state, app=app, runtime=AppRuntime(app),
        widgets=WidgetRegistry(app),
        bus=app._event_bus, notify=SimpleNamespace(set_status=lambda m: None),
    )
    return app


def test_sync_parses_edits_into_slice(qtbot):
    from review.features.home.cell_gating.controller import _cell_gating_sync_gate_state
    app = _app(fluor=[("gfp", "12.5"), ("ratio:g_over_m", "3")],
               thresh=[("gfp", "40"), ("ratio:g_over_m", "60.5")])
    _cell_gating_sync_gate_state(app._ctx)
    st = app._app_state.cell_gating
    assert st.fluor_gates == {"gfp": 12.5, "ratio:g_over_m": 3.0}
    assert st.thresh_frac_on == {"gfp": 40.0, "ratio:g_over_m": 60.5}


def test_sync_keeps_last_committed_on_garbage(qtbot):
    # A stray keystroke must NOT silently disable a gate: the slice keeps the
    # last-committed value (the old widget-reading accessor returned the 0.0
    # default for unparsable text, quietly turning the gate off).
    from review.features.home.cell_gating.controller import (
        _cell_gating_sync_gate_state,
        cell_gating_get_fluor_gate,
    )
    st = CellGatingState(fluor_gates={"gfp": 12.5}, thresh_frac_on={"gfp": 40.0})
    app = _app(fluor=[("gfp", "oops")], thresh=[("gfp", "nope")], state=st)
    _cell_gating_sync_gate_state(app._ctx)
    assert st.fluor_gates["gfp"] == 12.5
    assert st.thresh_frac_on["gfp"] == 40.0
    assert cell_gating_get_fluor_gate(app._ctx, "gfp") == 12.5


def test_accessors_read_slice_with_defaults_and_ratio_resolution(qtbot):
    from review.features.home.cell_gating.controller import (
        cell_gating_get_fluor_gate,
        cell_gating_get_thresh_frac_on,
    )
    st = CellGatingState(
        fluor_gates={"gfp": 7.0, "ratio:top": 2.0},
        thresh_frac_on={"gfp": 33.0, "ratio:top": 66.0},
    )
    app = _app(state=st, with_edits=False)   # no widgets at all → slice suffices
    assert cell_gating_get_fluor_gate(app._ctx, "gfp") == 7.0
    assert cell_gating_get_thresh_frac_on(app._ctx, "gfp") == 33.0
    # Bare ratio name resolves onto the ratio: key (the active_channel form).
    assert cell_gating_get_fluor_gate(app._ctx, "top") == 2.0
    assert cell_gating_get_thresh_frac_on(app._ctx, "top") == 66.0
    # Unknown channel → the historical defaults.
    assert cell_gating_get_fluor_gate(app._ctx, "mcherry") == 0.0
    assert cell_gating_get_thresh_frac_on(app._ctx, "mcherry") == 50.0


def test_load_threshold_frac_on_pushes_slice_to_widgets(qtbot):
    from review.features.home.cell_gating.controller import cell_gating_load_threshold_frac_on
    st = CellGatingState(thresh_frac_on={"gfp": 33.0, "mcherry": 75.5})
    app = _app(thresh=[("gfp", "50.0"), ("mcherry", "50.0")], state=st)
    cell_gating_load_threshold_frac_on(app._ctx)
    assert app._cell_gating_thresh_frac_edits["gfp"].text() == "33.0"
    assert app._cell_gating_thresh_frac_edits["mcherry"].text() == "75.5"


def test_thresh_change_handler_syncs_then_fans_out(qtbot, monkeypatch):
    # The editingFinished flow end-to-end: edit text → handler → slice synced,
    # stats cache invalidated, redraw + plot_options_changed emitted.
    import review.features.home.cell_gating.controller as cg
    from review.features.home.cell_gating.controller import (
        cell_gating_get_thresh_frac_on,
        cell_gating_on_threshold_frac_on_change,
    )
    app = _app(fluor=[("gfp", "0.0")], thresh=[("gfp", "50.0")])
    # The ctx-native invalidation needs the full AppState; on this pure-logic
    # fake, stub it to record the fan-out step instead. A threshold edit keeps
    # the wells' populations, so it calls ``invalidate_threshold_results``.
    monkeypatch.setattr(cg, "invalidate_threshold_results",
                        lambda ctx: app._calls.append("invalidate"))
    # The fan-out now calls the ctx-native redraw_app orchestrator (was
    # ctx.app._redraw()); on this pure-logic fake, record the step instead.
    monkeypatch.setattr(cg, "redraw_app", lambda ctx: app._calls.append("redraw"))
    app._cell_gating_thresh_frac_edits["gfp"].setText("62.5")
    cell_gating_on_threshold_frac_on_change(app._ctx)
    assert app._app_state.cell_gating.thresh_frac_on["gfp"] == 62.5
    assert cell_gating_get_thresh_frac_on(app._ctx, "gfp") == 62.5
    assert app._calls == ["invalidate", "redraw", "emit"]


def test_thresh_change_handler_rejects_garbage_without_acting(qtbot):
    from review.features.home.cell_gating.controller import cell_gating_on_threshold_frac_on_change
    st = CellGatingState(thresh_frac_on={"gfp": 40.0})
    app = _app(fluor=[("gfp", "0.0")], thresh=[("gfp", "garbage")], state=st)
    cell_gating_on_threshold_frac_on_change(app._ctx)
    assert st.thresh_frac_on["gfp"] == 40.0   # untouched
    assert app._calls == []                    # no fan-out on invalid input


def test_editing_finished_signal_drives_the_sync(qtbot, monkeypatch):
    # The actual Qt wiring: editingFinished on a real QLineEdit connected the
    # way the build loop does it must land the value in the slice.
    import review.features.home.cell_gating.controller as cg
    from review.features.home.cell_gating.controller import cell_gating_on_threshold_frac_on_change
    monkeypatch.setattr(cg, "invalidate_threshold_results", lambda ctx: None)
    monkeypatch.setattr(cg, "redraw_app", lambda ctx: None)
    app = _app(fluor=[("gfp", "0.0")], thresh=[("gfp", "50.0")])
    edit = app._cell_gating_thresh_frac_edits["gfp"]
    edit.editingFinished.connect(
        lambda _c=app._ctx: cell_gating_on_threshold_frac_on_change(_c))
    edit.setText("71.25")
    edit.editingFinished.emit()
    assert app._app_state.cell_gating.thresh_frac_on["gfp"] == 71.25
