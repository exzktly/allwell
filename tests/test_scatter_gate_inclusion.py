"""Scatter gates as the Cell-Gating inclusion population.

Covers the three pure seams the feature adds (no Qt): gates are stamped with
their axis columns at draw time, ``compute_gate_inclusion`` turns the union of
gates into a boolean mask, and the persistence block round-trips the gates +
mode flag through ``pipeline_info.json``.
"""

from __future__ import annotations

import json
from types import SimpleNamespace

import numpy as np
import pandas as pd

from review.core.app_runtime import AppRuntime


def _seed_cg(app):
    """Attach a typed ``CellGatingState`` to ``app._app_state``, seeding the
    scatter-gate geometry + use-flags + per-layer gate selections from any loose
    kwargs the fake set (Epic-cellgating: these are now typed state on
    ``ctx.state.cell_gating``). The slice is the live object the gating functions
    read/write; tests assert on ``app._app_state.cell_gating.*``."""
    from review.core.cell_gating_state import CellGatingState
    st = getattr(app, "_app_state", None)
    if st is None:
        st = SimpleNamespace()
        app._app_state = st
    if getattr(st, "cell_gating", None) is None:
        st.cell_gating = CellGatingState(
            scatter_gates=list(getattr(app, "_scatter_gates", []) or []),
            use_scatter_gates=bool(getattr(app, "_cell_gating_use_scatter_gates", False)),
            use_scatter_thresh=bool(getattr(app, "_cell_gating_use_scatter_thresh", False)),
            gating_choices=getattr(app, "_cell_gating_gating_choices", None),
            thresh_choices=getattr(app, "_cell_gating_thresh_choices", None),
        )
    return st.cell_gating


def _cg_ctx(app):
    """Wrap a pure-logic fake app in the minimal ctx shape the cell-gating
    functions consume (config on the typed ``ctx.state.cell_gating`` slice;
    ``ctx.runtime`` stamps back onto the app's live ``_cell_gating_*`` widgets)."""
    _seed_cg(app)
    app._ctx = SimpleNamespace(app=app, state=app._app_state, runtime=AppRuntime(app))
    return app._ctx

from review.domain.gates import compute_gate_inclusion as _gate_inclusion
from review.features.scatter.gating import _on_gate_drawn


def compute_gate_inclusion(df, gates, ratios=None):
    """These rows carry every column their gates name, so no nanowell join."""
    return _gate_inclusion(df, gates, ratios, nanowell_values=None)


def _mk_ctx(app):
    from types import SimpleNamespace
    from review.core.app_runtime import AppRuntime
    _seed_cg(app)
    return SimpleNamespace(
        app=app,
        state=app._app_state,
        runtime=AppRuntime(app),
        widgets=SimpleNamespace(
            get_or_none=lambda n: getattr(app, n, None),
            register=lambda n, w: (setattr(app, n, w), w)[1],
        ),
        notify=SimpleNamespace(set_status=lambda _m: None),
    )



# ── gate stamping ─────────────────────────────────────────────────────────────

def test_on_gate_drawn_stamps_axis_columns_from_interaction_cache():
    """A drawn gate records the metric columns of the axes it was drawn on so it
    can be re-applied to a dataframe out of context (Cell Gating inclusion)."""
    app = SimpleNamespace(
        _scatter_gates=[],
        _scatter_interaction_cache={
            "col_x": "gfp_mean_intensity",
            "col_y": "mcherry_mean_intensity",
        },
        _scatter_gate_redraw_cb=lambda _a: None,
    )
    _on_gate_drawn(_mk_ctx(app), SimpleNamespace(xdata=1.0, ydata=2.0),
                   SimpleNamespace(xdata=5.0, ydata=8.0))

    assert len(app._app_state.cell_gating.scatter_gates) == 1
    g = app._app_state.cell_gating.scatter_gates[0]
    assert g["x_col"] == "gfp_mean_intensity"
    assert g["y_col"] == "mcherry_mean_intensity"
    assert (g["x0"], g["x1"], g["y0"], g["y1"]) == (1.0, 5.0, 2.0, 8.0)


def test_on_gate_drawn_notifies_both_gate_changed_listeners():
    """Drawing a gate fires *both* the sidebar count callback and the Cell
    Gating summary callback, so the Cell Gating tab's gate summary stays live
    even though the gate was drawn on the Scatter tab."""
    calls: list[str] = []
    app = SimpleNamespace(
        _scatter_gates=[],
        _scatter_gate_count_cb=lambda: calls.append("count"),
        _scatter_gates_changed_cb=lambda: calls.append("summary"),
        _scatter_gate_redraw_cb=lambda _a: None,
    )
    _on_gate_drawn(_mk_ctx(app), SimpleNamespace(xdata=0.0, ydata=0.0),
                   SimpleNamespace(xdata=1.0, ydata=1.0))
    assert calls == ["count", "summary"]


def test_on_gate_drawn_assigns_default_name():
    """Gates are nameable: with no Qt canvas (headless), each gets the next
    default ``Gate N`` name so the Cell Gating dropdown always has a label."""
    app = SimpleNamespace(_scatter_gates=[], _scatter_gate_redraw_cb=lambda _a: None)
    _on_gate_drawn(_mk_ctx(app), SimpleNamespace(xdata=0.0, ydata=0.0),
                   SimpleNamespace(xdata=1.0, ydata=1.0))
    _on_gate_drawn(_mk_ctx(app), SimpleNamespace(xdata=2.0, ydata=2.0),
                   SimpleNamespace(xdata=3.0, ydata=3.0))
    assert [g["name"] for g in app._app_state.cell_gating.scatter_gates] == ["Gate 1", "Gate 2"]


def test_gate_only_shown_on_its_own_axes():
    """A gate is rendered/hittable only when the displayed axes match the ones it
    was drawn on (otherwise its box coords are meaningless)."""
    from review.features.scatter.gating import _gate_on_current_axes

    gate = {"x_col": "gfp_mean_intensity", "y_col": "mcherry_mean_intensity"}
    app = SimpleNamespace()
    app._scatter_axes_cols = ("gfp_mean_intensity", "mcherry_mean_intensity")
    assert _gate_on_current_axes(_mk_ctx(app), gate) is True
    app._scatter_axes_cols = ("shape_area", "shape_eccentricity")
    assert _gate_on_current_axes(_mk_ctx(app), gate) is False
    # No recorded axes yet → don't hide; unstamped gate → can't match → don't hide.
    app._scatter_axes_cols = None
    assert _gate_on_current_axes(_mk_ctx(app), gate) is True
    app._scatter_axes_cols = ("shape_area", "shape_eccentricity")
    assert _gate_on_current_axes(_mk_ctx(app), {"x0": 0, "x1": 1}) is True


def test_selected_scatter_gates_honours_choice():
    """Each layer's multi-select picks a set of names independently; None = all."""
    from review.features.home.cell_gating.controller import cell_gating_selected_scatter_gates
    g1 = {"x0": 0, "y0": 0, "x1": 1, "y1": 1, "name": "Gate 1"}
    g2 = {"x0": 2, "y0": 2, "x1": 3, "y1": 3, "name": "Gate 2"}
    g3 = {"x0": 4, "y0": 4, "x1": 5, "y1": 5, "name": "Gate 3"}
    app = SimpleNamespace(
        _scatter_gates=[g1, g2, g3],
        _cell_gating_gating_choices=None,        # all (union)
        _cell_gating_thresh_choices={"Gate 2"},  # independent thresh selection
    )
    ctx = _cg_ctx(app)
    assert cell_gating_selected_scatter_gates(ctx, "gating") == [g1, g2, g3]
    assert cell_gating_selected_scatter_gates(ctx, "thresh") == [g2]
    app._app_state.cell_gating.gating_choices = {"Gate 1", "Gate 3"}  # multi-select gating
    assert cell_gating_selected_scatter_gates(ctx, "gating") == [g1, g3]
    app._app_state.cell_gating.thresh_choices = set()                 # none for thresh
    assert cell_gating_selected_scatter_gates(ctx, "thresh") == []


def test_rename_gate_rejects_blank_and_duplicate_keeps_choice():
    from review.features.scatter.gating import rename_gate

    g1 = {"x0": 0, "y0": 0, "x1": 1, "y1": 1, "name": "Gate 1"}
    g2 = {"x0": 2, "y0": 2, "x1": 3, "y1": 3, "name": "Gate 2"}
    app = SimpleNamespace(
        _scatter_gates=[g1, g2],
        _cell_gating_gating_choices={"Gate 1"},
        _cell_gating_thresh_choices={"Gate 1"},
        _scatter_gate_redraw_cb=lambda _a: None,
    )
    assert rename_gate(_mk_ctx(app), 0, "") is False           # blank rejected
    assert rename_gate(_mk_ctx(app), 0, "Gate 2") is False      # duplicate rejected
    assert g1["name"] == "Gate 1"                       # unchanged
    assert rename_gate(_mk_ctx(app), 0, "Live") is True          # valid rename
    assert g1["name"] == "Live"
    # Both selection sets follow the rename so the gate stays selected.
    assert app._app_state.cell_gating.gating_choices == {"Live"}
    assert app._app_state.cell_gating.thresh_choices == {"Live"}


def test_on_gate_drawn_without_cache_leaves_columns_none():
    """No prior redraw (no interaction cache) ⇒ the gate is still created but its
    columns are None, so the inclusion pass simply skips it."""
    app = SimpleNamespace(_scatter_gates=[], _scatter_gate_redraw_cb=lambda _a: None)
    _on_gate_drawn(_mk_ctx(app), SimpleNamespace(xdata=0.0, ydata=0.0),
                   SimpleNamespace(xdata=1.0, ydata=1.0))
    g = app._app_state.cell_gating.scatter_gates[0]
    assert g["x_col"] is None and g["y_col"] is None


# ── compute_gate_inclusion ────────────────────────────────────────────────────

def _df():
    return pd.DataFrame({
        "gfp_mean_intensity":     [10.0, 100.0, 100.0, 500.0, np.nan],
        "mcherry_mean_intensity": [10.0, 100.0, 800.0, 500.0, 50.0],
    })


def test_inclusion_single_gate_membership():
    df = _df()
    gate = {"x0": 50.0, "x1": 200.0, "y0": 50.0, "y1": 200.0,
            "x_col": "gfp_mean_intensity", "y_col": "mcherry_mean_intensity"}
    mask = compute_gate_inclusion(df, [gate])
    # Only row 1 (100, 100) lies inside the box.
    assert mask.tolist() == [False, True, False, False, False]


def test_inclusion_is_union_of_gates():
    df = _df()
    g1 = {"x0": 50.0, "x1": 200.0, "y0": 50.0, "y1": 200.0,
          "x_col": "gfp_mean_intensity", "y_col": "mcherry_mean_intensity"}
    g2 = {"x0": 400.0, "x1": 600.0, "y0": 400.0, "y1": 600.0,
          "x_col": "gfp_mean_intensity", "y_col": "mcherry_mean_intensity"}
    mask = compute_gate_inclusion(df, [g1, g2])
    # row 1 inside g1, row 3 inside g2 → union.
    assert mask.tolist() == [False, True, False, True, False]


def test_inclusion_nan_rows_excluded():
    df = _df()
    # A wide gate that would cover row 4 if its NaN x compared True.
    gate = {"x0": 0.0, "x1": 1e9, "y0": 0.0, "y1": 1e9,
            "x_col": "gfp_mean_intensity", "y_col": "mcherry_mean_intensity"}
    mask = compute_gate_inclusion(df, [gate])
    assert not mask[4]  # NaN gfp never falls inside


def test_inclusion_gate_missing_columns_contributes_nothing():
    df = _df()
    no_cols = {"x0": 0.0, "x1": 1e9, "y0": 0.0, "y1": 1e9}            # never stamped
    absent = {"x0": 0.0, "x1": 1e9, "y0": 0.0, "y1": 1e9,
              "x_col": "not_a_column", "y_col": "mcherry_mean_intensity"}
    assert not compute_gate_inclusion(df, [no_cols]).any()
    assert not compute_gate_inclusion(df, [absent]).any()


def test_inclusion_no_gates_is_all_false():
    assert compute_gate_inclusion(_df(), []).tolist() == [False] * 5


# ── Gate_Pass inclusion layer ─────────────────────────────────────────────────

def test_gate_pass_layer_filters_by_default_but_not_for_scatter():
    from review.data.data_loading import df_included_mask

    df = pd.DataFrame({
        "Included":  [1, 1, 1, 1],
        "QC_Pass":   [1, 1, 1, 0],
        "Gate_Pass": [1, 0, 1, 1],
    })
    # Default composes Gate_Pass: rows 0 and 2 (row 1 gated out, row 3 QC-out).
    assert df_included_mask(df).tolist() == [True, False, True, False]
    # The per-cell scatter opts out of Gate_Pass → full cloud (QC still applies).
    assert df_included_mask(df, include_gate=False).tolist() == [True, True, True, False]


def test_gate_pass_absent_is_all_pass():
    from review.data.data_loading import df_included_mask

    df = pd.DataFrame({"Included": [1, 1], "QC_Pass": [1, 1]})
    assert df_included_mask(df).tolist() == [True, True]


def test_toggling_a_layer_enables_its_gates_button(qtbot, monkeypatch):
    """Ticking a mode's checkbox must enable that layer's Gates button live (not
    only after a tab re-entry) — regression for the button staying inactive."""
    import review.features.home.cell_gating.controller as cg
    from PySide6.QtWidgets import QCheckBox, QPushButton

    monkeypatch.setattr(cg, "cell_gating_start_gating_worker", lambda ctx: None)
    app = SimpleNamespace(
        _scatter_gates=[{"name": "Gate 1", "x_col": "a", "y_col": "b",
                         "x0": 0, "y0": 0, "x1": 1, "y1": 1}],
        _cell_gating_fluor_gate_edits={},
        _cell_gating_gate_summary=None,
        _cell_gating_gating_choices=None,
        _cell_gating_thresh_choices=None,
        _cell_gating_use_scatter_gates=False,
        _cell_gating_use_scatter_thresh=False,
        _cell_gating_use_scatter_gates_cb=QCheckBox(),
        _cell_gating_use_scatter_thresh_cb=QCheckBox(),
        _cell_gating_gating_gate_btn=QPushButton(),
        _cell_gating_thresh_gate_btn=QPushButton(),
    )
    ctx = _cg_ctx(app)
    cg._cell_gating_refresh_gate_filter(ctx)
    assert not app._cell_gating_gating_gate_btn.isEnabled()  # off → disabled

    app._cell_gating_use_scatter_gates_cb.setChecked(True)
    cg.cell_gating_on_use_scatter_gates_change(ctx)
    assert app._cell_gating_gating_gate_btn.isEnabled()       # now active
    assert not app._cell_gating_thresh_gate_btn.isEnabled()   # thresh still off

    app._cell_gating_use_scatter_thresh_cb.setChecked(True)
    cg.cell_gating_on_use_scatter_thresh_change(ctx)
    assert app._cell_gating_thresh_gate_btn.isEnabled()


# ── thresholding: fraction-on by gate (on_col) ────────────────────────────────

def test_aggregate_on_col_defines_fraction_on_by_gate():
    from review.data.data_loading import aggregate_with_threshold_df

    df = pd.DataFrame({
        "timepoint_hours": [0.0, 0.0, 0.0, 0.0],
        "area_px":         [1, 1, 1, 1],
        "gfp_mean_intensity": [10.0, 20.0, 30.0, 40.0],
        "Gate_On":         [1, 0, 1, 0],
    })
    # threshold=100 → nothing is above by value; the gate defines "on".
    by_value = aggregate_with_threshold_df(df, threshold=100.0,
                                           val_col="gfp_mean_intensity")
    assert by_value[0][3] == 0.0  # fraction_above by value → 0

    by_gate = aggregate_with_threshold_df(df, threshold=100.0,
                                          val_col="gfp_mean_intensity",
                                          on_col="Gate_On")
    pt = by_gate[0]
    assert pt[3] == 0.5            # fraction-on = 2/4 inside the gate
    assert pt[4] == 2             # n_above = gate members
    assert pt[1] == 20.0          # mean of the on (in-gate) population: (10+30)/2


# ── persistence round-trip ────────────────────────────────────────────────────

def test_gating_block_round_trips_scatter_gates(tmp_path):
    from review.domain.gating_state import (
        build_gating_block,
        read_gating_params,
        save_gating_to_pipeline_info,
    )

    gates = [{"x0": 1.0, "y0": 2.0, "x1": 3.0, "y1": 4.0,
              "x_col": "gfp_mean_intensity", "y_col": "mcherry_mean_intensity"}]
    block = build_gating_block({}, {}, scatter_gates=gates, use_scatter_gates=True)
    assert block["use_scatter_gates"] is True
    assert block["scatter_gates"] == gates

    # save merges into an existing sidecar; seed one.
    (tmp_path / "pipeline_info.json").write_text(json.dumps({"channels": ["gfp"]}))
    save_gating_to_pipeline_info(tmp_path, block)

    loaded = read_gating_params(tmp_path)
    assert loaded["use_scatter_gates"] is True
    assert loaded["scatter_gates"] == gates


def test_gating_block_keeps_gates_that_no_layer_uses():
    """Kept, with the choices of each layer, and with neither flag: a file that says gates and no flag uses none."""
    from review.domain.gating_state import build_gating_block

    gates = [{"x0": 1.0, "y0": 2.0, "x1": 3.0, "y1": 4.0, "x_col": "a", "y_col": "b", "name": "G"}]
    block = build_gating_block({}, {}, scatter_gates=gates, scatter_gate_choices_gating=["G"])
    assert block == {"scatter_gates": gates, "scatter_gate_choices_gating": ["G"]}
    assert build_gating_block({}, {}, scatter_gates=[], use_scatter_gates=True) == {}
