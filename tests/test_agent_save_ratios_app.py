"""A ratio an agent makes through the real worker, then the same dataset in the real app. Slow lane."""

from __future__ import annotations

import json

import pytest

from tests._agent_worker import AgentProcess
from tests.fixtures.mini_dataset import CELLS_PER_TP, build_mini_dataset, cell_dapi, cell_gfp

pytestmark = [pytest.mark.slow, pytest.mark.timeout(400)]

KEY, CUTOFF = "ratio:G/D", 0.525


def _ratios(well: str) -> list[float]:
    """GFP over DAPI of the well's cells at 24 h, in the order they are numbered."""
    return [round(cell_gfp(well, 24.0, c), 4) / round(cell_dapi(well, 24.0, c), 4) for c in range(1, CELLS_PER_TP + 1)]


def test_a_ratio_is_drawn_at_once_and_the_app_has_it_afterwards(tmp_path, viewer_app):
    from tests.test_agent_worker_app import _snapshot

    folder = build_mini_dataset(tmp_path / "plate")
    before = _snapshot(folder)
    unnamed = {"kind": "Bar Plots", "timepoints_h": [24.0], "groups": [{"name": "a", "wells": ["A02"]}]}
    draw = {**unnamed, "channel": KEY}
    with AgentProcess(tmp_path) as worker:
        assert "save_ratios" in worker.hello["methods"]
        assert worker.ask("open_dataset", path=str(folder))["ok"]
        page = worker.ask("draw_plot", **unnamed)["result"]["drawn"]
        assert worker.ask("draw_plot", **draw)["error"]["kind"] == "refused"
        made = worker.ask("save_ratios", add=[{"name": "G/D", "numerator": "gfp", "denominator": "dapi"}])["result"]
        assert (made["ratios"][0]["cells"], made["ratios"][0]["cells_without_a_value"]) == (72, 0)
        assert "above the ON threshold (50) in any well" in worker.ask("draw_plot", **draw)["error"]["message"]
        assert worker.ask("draw_plot", **unnamed)["result"]["drawn"] == page, "a request that names nothing is as it was"
        changed = {name for name, digest in _snapshot(folder).items() if before.get(name) != digest}
        assert changed <= {"persistence.json", "provenance.jsonl"}
        assert worker.ask("save_cell_rules", cells={"on_cutoffs": {KEY: CUTOFF}})["ok"]
        row = worker.ask("draw_plot", **draw)["result"]["drawn"]["values"][0]
        on = sum(v > CUTOFF for v in _ratios("A02"))
        assert 0 < on < CELLS_PER_TP and (row["n_cells_on"], row["n_cells"]) == (on, CELLS_PER_TP)

    viewer_app._load_path(folder)
    viewer_app._drain_pending_centre_builders()
    panel = viewer_app._ctx.widgets.get_or_none("_ratio_panel")
    table = panel._table
    assert [table.cellWidget(0, 0).text(), *(table.cellWidget(0, c).currentText() for c in range(1, 5))] == [
        "G/D", "gfp", "mean_intensity", "dapi", "mean_intensity"]
    # Applied untouched, it is still the agent's; given another floor, it is the person's.
    for floor, marked in ((0.0, True), (2.0, False)):
        table.cellWidget(0, 5).setValue(floor)
        panel._on_apply()
        viewer_app._persistence.flush_all()
        (entry,) = json.loads((folder / "persistence.json").read_text())["ratios"]
        assert (entry["epsilon"], entry.get("made_by") == "agent") == (floor, marked)
