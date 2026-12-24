"""``suggest_cutoff`` against the optimizer's window in a real app: the same settings give the same number, and only the window
applies it."""

from __future__ import annotations

import json

import pytest

from agent.protocol import CellRules, SaveCellRules, SuggestCutoff
from review.features.agent._cutoffs import own_cutoff
from tests._panel_jobs import wait_for_panel_jobs
from tests.fixtures.compare_dataset import build_compare_dataset
from tests.test_agent_draw_plot_app import _let_saves_run_out


def _set(ctx, name: str, value):
    """*value* in one of the window's own controls."""
    edit = ctx.widgets.get_or_none(f"_cell_gating_opt_{name}_edit")
    if edit is not None:
        edit.setText(value)
        return
    combo = ctx.widgets.get(f"_cell_gating_opt_{name}_combo")
    at = next(i for i in range(combo.count()) if combo.itemData(i) == value)
    combo.setCurrentIndex(at)


@pytest.mark.timeout(400)
def test_the_window_and_the_agent_find_the_same_cutoff(viewer_app, qtbot, tmp_path):
    folder = build_compare_dataset(tmp_path / "plate")
    viewer_app._load_path(folder)
    viewer_app._notebook.setCurrentByName("Home")
    _let_saves_run_out()
    ctx = viewer_app._ctx
    rt = ctx.runtime.cell_gating
    at_24, all_of_them = {"timepoint": ("hours", 24.0)}, {"well_a": "C04", "well_b": "B02"}
    for asked, page in (
            ({"positive_well": "C04", "negative_well": "B02"}, all_of_them),
            ({"timepoint_h": 24.0}, at_24),
            ({"timepoint_h": 24.0, "baseline_first": True, "control": "C01", "control_operator": "subtract",
              "order": "t0_first"},
             {**at_24, "fc_baseline": "__t0__", "fc_ctrl_op": "subtract", "fc_control": "C01",
              "fc_order": "t0_first"}),
            ({"timepoint_h": 24.0, "specificity_weight": 5.0, "value_min": 60.0},
             {**at_24, "fc_baseline": None, "fc_control": "—", "weight": "5", "min": "60"})):
        before, held = json.loads((folder / "pipeline_info.json").read_text()), dict(ctx.state.cell_gating.thresh_frac_on)
        got = ctx.features.query("agent.suggest_cutoff", ctx, SuggestCutoff(**{"channel": "gfp", "positive_well": "B02", "negative_well": "C04", **asked}))
        _let_saves_run_out()
        assert json.loads((folder / "pipeline_info.json").read_text()) == before and ctx.state.cell_gating.thresh_frac_on == held
        for name, value in {"channel": "gfp", "well_a": "B02", "well_b": "C04", **page}.items():
            _set(ctx, name, value)
        rt.opt_btn.click()
        wait_for_panel_jobs(qtbot, ctx)
        _let_saves_run_out()
        said = rt.opt_result_label.text()
        assert said.startswith("Optimized gfp"), said
        assert float(rt.thresh_frac_edits["gfp"].text()) == got["suggested_cutoff"] == own_cutoff(ctx, "gfp"), asked
        arms = got["in_words"][1].split(" cuts scored")[0]
        assert arms in said, "the same line, but for what became of the number"
        assert json.loads((folder / "pipeline_info.json").read_text())["cell_gating"]["thresh_frac_on"]["gfp"] == got["suggested_cutoff"]
    # The two steps an agent takes instead of the button.
    ctx.features.query("agent.save_cell_rules", ctx, SaveCellRules(cells=CellRules(on_cutoffs={"gfp": None})))
    assert own_cutoff(ctx, "gfp") is None
    ctx.features.query("agent.save_cell_rules", ctx, SaveCellRules(cells=CellRules(on_cutoffs={"gfp": got["suggested_cutoff"]})))
    assert own_cutoff(ctx, "gfp") == got["suggested_cutoff"]
