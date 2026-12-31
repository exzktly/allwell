"""A saved plot opened in the window is drawn with its own gates; the gates of the dataset it does not have stay the dataset's.

Through the calls the pages make: the restore's ``_restore_thresholds``, then the save every gate edit asks for."""

from __future__ import annotations

import json
from types import SimpleNamespace

from review.data.data_loading import df_included_mask
from review.features.saved_plots.controller import _LiveState, _restore_thresholds
from review.core.cell_gating_controller import OWN_GATES_KEPT, save_to_pipeline_info
from tests.test_unused_gates_change_no_number import GATE, WELLS, _opened

#: The dataset's: one gate the plot also has, one of its own, and one the plot has by that name with other edges.
SHARED = {**GATE, "name": "Shared", "y0": 20.0}
MOVED = {**GATE, "name": "Moved", "x1": 700.0}
OLD_MOVED = {**MOVED, "x1": 300.0}
OWN = [SHARED, GATE, MOVED]
PLOTS = {"scatter_gates": [SHARED, OLD_MOVED], "use_scatter_gates": True, "use_scatter_thresh": True}


def _block(ctx) -> dict:
    return json.loads((ctx.state.dataset.data_dir / "pipeline_info.json").read_text()).get("cell_gating") or {}


def _gate(ctx):
    from review.features.home.cell_gating.controller import cell_gating_recompute_now

    cell_gating_recompute_now(ctx)
    return {w: int(df_included_mask(ctx.state.repo.rows(w)).sum()) for w in WELLS}


def test_the_next_save_keeps_them_unused_and_says_so(qtbot, tmp_path):
    ctx = _opened(qtbot, tmp_path / "plate", scatter_gates=OWN)
    told = []
    ctx.runtime.scatter.gates_changed_cb = lambda: told.append([g["name"] for g in ctx.state.cell_gating.scatter_gates])
    _restore_thresholds(ctx, PLOTS)
    cg = ctx.state.cell_gating
    assert cg.scatter_gates == PLOTS["scatter_gates"], "the figure is drawn with the plot's gates alone"
    assert _block(ctx)["scatter_gates"] == OWN, "opening a plot writes nothing"
    counted = _gate(ctx)

    said = []
    ctx.notify.set_status = said.append
    cg.thresh_frac_on["gfp"] = 61.0
    assert save_to_pipeline_info(ctx) is False
    kept = [*PLOTS["scatter_gates"], GATE, {**MOVED, "name": "Moved (2)"}]
    assert _block(ctx)["scatter_gates"] == cg.scatter_gates == kept
    assert _block(ctx)["scatter_gate_choices_gating"] == _block(ctx)["scatter_gate_choices_thresh"] == ["Moved", "Shared"]
    assert said == [OWN_GATES_KEPT.format("High, Moved (2)")]
    assert told == [["Shared", "Moved", "High", "Moved (2)"]], "the pages list them again"
    assert _gate(ctx) == counted, "no cell's verdict moved"

    cg.scatter_gates = [g for g in cg.scatter_gates if g["name"] != "High"]        # deleted by the person now
    save_to_pipeline_info(ctx)
    assert [g["name"] for g in _block(ctx)["scatter_gates"]] == ["Shared", "Moved", "Moved (2)"] and len(said) == 1


def test_a_layer_with_its_own_choice_or_switched_off_is_left_as_it_is(qtbot, tmp_path):
    ctx = _opened(qtbot, tmp_path / "plate", scatter_gates=[GATE])
    _restore_thresholds(ctx, {"scatter_gates": [SHARED], "use_scatter_gates": True, "scatter_gate_choices_gating": []})
    save_to_pipeline_info(ctx)
    cg = ctx.state.cell_gating
    assert (cg.gating_choices, cg.thresh_choices) == (set(), None)


def test_a_second_plot_leaves_only_the_datasets_own(qtbot, tmp_path):
    ctx = _opened(qtbot, tmp_path / "plate", scatter_gates=[GATE])
    _restore_thresholds(ctx, {"scatter_gates": [SHARED]})
    _restore_thresholds(ctx, {"thresh_frac_on": {"gfp": 70.0}})
    save_to_pipeline_info(ctx)
    assert _block(ctx)["scatter_gates"] == [GATE], "not the first plot's"


def test_the_deck_and_another_dataset_leave_none_behind(qtbot, tmp_path):
    ctx = _opened(qtbot, tmp_path / "plate", scatter_gates=[GATE])
    live = _LiveState(ctx)
    _restore_thresholds(ctx, {"scatter_gates": [SHARED]})
    assert ctx.state.cell_gating.own_gates_aside == [GATE]
    live.restore(ctx)
    assert (ctx.state.cell_gating.scatter_gates, ctx.state.cell_gating.own_gates_aside) == ([GATE], [])

    _restore_thresholds(ctx, {"scatter_gates": [SHARED]})
    held = _LiveState(ctx)                          # a deck written while a plot is open
    _restore_thresholds(ctx, {})
    held.restore(ctx)
    assert ctx.state.cell_gating.own_gates_aside == [GATE]
    from review.core.load_controller import _reset_gating_state
    # The reset reads the state through the window, which the shell's bare one lacks.
    _reset_gating_state(SimpleNamespace(window=SimpleNamespace(_app_state=ctx.state), runtime=ctx.runtime))
    assert ctx.state.cell_gating.own_gates_aside == []
