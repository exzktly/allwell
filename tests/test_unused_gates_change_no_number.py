"""Drawn gates that no layer uses, in a dataset's file: every reader of them counts the cells it counts without them, and
every writer keeps them. A cutoff set to the value its channel starts at is kept the same way."""

from __future__ import annotations

import json
import logging

import pytest

from review.data.data_loading import df_included_mask
from review.features.agent._cutoffs import own_cutoff
from review.core.cell_gating_controller import load_from_pipeline_info, restore_gating_block
from tests._minimal_shell import load_dataset, minimal_shell
from tests.fixtures.compare_dataset import build_compare_dataset

GATE = {"name": "High", "x_col": "gfp_mean_intensity", "y_col": "mcherry_mean_intensity", "x0": 0.0, "x1": 999.0, "y0": 50.0, "y1": 999.0}
WELLS = ("A01", "B02", "C04")


def _block(folder) -> dict:
    return json.loads((folder / "pipeline_info.json").read_text())["cell_gating"]


def _opened(qtbot, folder, **block):
    build_compare_dataset(folder, cell_gating=block)
    ctx, _window = minimal_shell(qtbot)
    load_dataset(ctx, folder)
    load_from_pipeline_info(ctx)
    from review.features.home.cell_gating.controller import cell_gating_recompute_now

    cell_gating_recompute_now(ctx)
    return ctx


def _numbers(ctx) -> dict:
    """What the pages' own calls answer: which cells count, which are ON, what the cached statistics are keyed on, and the floors."""
    from review.domain.gating_state import fluor_floors_in_force
    from review.domain.stats_compute import _thresh_on_col, _gate_cache_sig
    from review.features.saved_cells.collect import gate_rows

    out = {w: (int(df_included_mask(ctx.state.repo.rows(w)).sum()), "Gate_On" in ctx.state.repo.rows(w)) for w in WELLS}
    used = [(r.includes, r.thresholds) for r in gate_rows(ctx)]
    return {"wells": out, "on": _thresh_on_col(ctx), "key": _gate_cache_sig(ctx), "floors": fluor_floors_in_force(ctx.state.cell_gating),
            "used": any(a or b for a, b in used)}


def test_unused_gates_count_as_none(qtbot, tmp_path):
    floor = {"fluor_gates": {"gfp": 60.0}}
    without = _numbers(_opened(qtbot, tmp_path / "without", **floor))
    kept = _opened(qtbot, tmp_path / "kept", **floor, scatter_gates=[GATE], scatter_gate_choices_gating=["High"])
    assert [g["name"] for g in kept.state.cell_gating.scatter_gates] == ["High"]
    assert _numbers(kept) == without
    # The gate would have left out other cells: the same file with its flag on.
    used = _numbers(_opened(qtbot, tmp_path / "used", **floor, scatter_gates=[GATE], use_scatter_gates=True))
    assert used["wells"] != without["wells"] and used["used"] and used["key"] is not None


def test_what_writes_the_file_beside_the_pages_keeps_them(tmp_path, monkeypatch):
    from pipeline.auto_threshold_pass import _apply_thresholds_to_pipeline_info
    from pipeline.zstack_record import merge_fetched_cell_gating
    from review.data import auto_threshold

    saved = {"scatter_gates": [GATE], "scatter_gate_choices_thresh": [], "thresh_frac_on": {"gfp": 50.0},
             "thresh_frac_on_set": ["gfp"]}
    folder = build_compare_dataset(tmp_path / "kept", cell_gating=saved)
    # A run's own estimates, on this computer.
    assert _apply_thresholds_to_pipeline_info(folder, {"gfp": 70.0, "mcherry": 33.0}, logging.getLogger()) == {"mcherry": 33.0}
    after = _block(folder)
    assert {k: after[k] for k in saved} == saved | {"thresh_frac_on": {"gfp": 50.0, "mcherry": 33.0}}
    # A run on another one: what it brings back meets what was here.
    (folder / "pipeline_info.json").write_text(json.dumps({"cell_gating": {
        "thresh_frac_on": {"gfp": 70.0}, "thresh_frac_on_auto": {"gfp": {"value": 70.0, "z_setting": {}}}}}))
    merge_fetched_cell_gating(folder / "pipeline_info.json", saved, None)
    assert {k: _block(folder)[k] for k in saved} == saved
    # Auto-threshold of the app, which rebuilds the block.
    monkeypatch.setattr(auto_threshold, "compute_auto_thresholds", lambda *_a, **_k: {"gfp": 70.0, "mcherry": 50.0, "dapi": 12.0})
    assert auto_threshold.apply_auto_thresholds_to_pipeline_info(folder, fluor_channels=["gfp", "mcherry", "dapi"]) == {
        "mcherry": 50.0, "dapi": 12.0}
    assert {k: _block(folder)[k] for k in saved} == saved | {
        "thresh_frac_on": {"gfp": 50.0, "mcherry": 50.0, "dapi": 12.0}, "thresh_frac_on_set": ["gfp", "mcherry"]}


@pytest.mark.parametrize(("block", "own"), [
    ({"thresh_frac_on": {"dapi": 0.0, "gfp": 71.0}}, {"dapi": None, "gfp": 71.0}),             # as a run writes it
    ({"thresh_frac_on": {"dapi": 0.0, "gfp": 50.0}, "thresh_frac_on_set": ["gfp"]}, {"dapi": None, "gfp": 50.0}),
    ({"thresh_frac_on": {"dapi": 0.0}, "thresh_frac_on_set": ["dapi", "gfp"]}, {"dapi": 0.0, "gfp": None}),
    ({"thresh_frac_on": {"dapi": 50.0}}, {"dapi": 50.0, "gfp": None}),
])
def test_a_starting_value_in_the_file_is_somebodys_only_when_it_says_so(qtbot, tmp_path, block, own):
    ctx = _opened(qtbot, tmp_path / "plate", **block)
    assert {ch: own_cutoff(ctx, ch) for ch in own} == own
    restore_gating_block(ctx, {"thresh_frac_on": {"mcherry": 44.0}})           # a saved plot's
    assert ctx.state.cell_gating.own_cutoffs == set()

