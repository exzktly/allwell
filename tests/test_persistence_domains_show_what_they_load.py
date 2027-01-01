"""A load that reads through ``review.persistence`` is put on screen by its caller.

The persistence module reads and returns; ``review/core`` then reaches the feature through a registry service. Each
half passes its own tests with the call between them gone, so these drive the caller and watch what it asks for.
"""

from __future__ import annotations

import json
from types import SimpleNamespace

from review.core.dataset_state import DatasetState  # noqa: E402
from review.core import persistence_domains
from review.core.cell_gating_controller import load_from_pipeline_info
from review.core.cell_gating_state import CellGatingState
from review.features.registry import build_feature_registry


def test_loading_the_heat_map_section_asks_the_heat_map_to_show_it(monkeypatch):
    from review.persistence import heatmap_layouts

    asked: list[str] = []
    ctx = SimpleNamespace(features=SimpleNamespace(call=lambda name, _ctx: asked.append(name)))
    monkeypatch.setattr(heatmap_layouts, "load_from_data_dir", lambda _ctx: True)
    persistence_domains._load_heatmap_layouts(ctx)
    assert asked == ["heatmap.show_loaded"]

    monkeypatch.setattr(heatmap_layouts, "load_from_data_dir", lambda _ctx: False)  # no dataset open
    persistence_domains._load_heatmap_layouts(ctx)
    assert asked == ["heatmap.show_loaded"]


def test_showing_the_heat_map_section_fills_the_layout_list_and_the_page(monkeypatch):
    """Without the second step a dataset saved with its own colour map and a log scale opens in the defaults."""
    from review.core.widget_registry import WidgetRegistry
    from review.features.heatmap import _saved_settings
    from review.features.heatmap.state import HeatmapState

    lut: list[tuple] = []
    window = SimpleNamespace()
    widgets = WidgetRegistry(window)
    widgets.register("_heatmap_layout_table", object())
    widgets.register("_heatmap_cmap_cb", SimpleNamespace(
        blockSignals=lambda _on: False, setLut=lambda name, reverse: lut.append((name, reverse))))
    saved = HeatmapState(persisted_settings={"cmap": "magma_r", "log_scale": True, "show_error": True, "vmax": 900.0})
    fresh = HeatmapState()
    assert (fresh.cmap_name, fresh.log_scale, fresh.show_error, fresh.vmax) != ("magma_r", True, True, 900.0)
    ctx = SimpleNamespace(window=window, widgets=widgets, state=SimpleNamespace(feature_slice=lambda _name: saved))
    listed: list = []
    monkeypatch.setattr(_saved_settings, "refresh_heatmap_layout_panel", listed.append)

    _saved_settings.show_loaded(ctx)
    assert listed == [ctx]
    assert (saved.cmap_name, saved.log_scale, saved.show_error, saved.vmax) == ("magma_r", True, True, 900.0)
    assert lut == [("magma", True)]


def test_loading_the_gating_block_asks_the_feature_to_show_it_and_start_the_pass(tmp_path, monkeypatch):
    from review.core import cell_gating_controller

    (tmp_path / "pipeline_info.json").write_text(json.dumps({"cell_gating": {"fluor_gates": {"gfp": 7.0}}}))
    monkeypatch.setattr(cell_gating_controller, "ensure_cell_gating_tab_built", lambda _ctx: True)
    monkeypatch.setattr(cell_gating_controller, "refresh_thresh_frac_quick_edit", lambda _ctx: None)
    asked: list[str] = []
    state = SimpleNamespace(dataset=DatasetState(data_dir=tmp_path, pipeline_info={}),
                            cell_gating=CellGatingState(),
                            channel=SimpleNamespace(fluor_channels=["gfp"], active_channel="gfp", ratio_index={}),
                            plot=SimpleNamespace(held_for=""))
    ctx = SimpleNamespace(
        state=state, notify=SimpleNamespace(set_status=lambda _m: None), widgets=SimpleNamespace(get_or_none=str),
        features=SimpleNamespace(call=lambda name, _ctx: asked.append(name)))
    assert load_from_pipeline_info(ctx)
    assert state.cell_gating.fluor_gates == {"gfp": 7.0}
    assert asked == ["cell_gating.apply_persisted_state"]

    asked.clear()
    assert cell_gating_controller._mirror_gating_to_widgets(ctx, run_worker=True)  # what a restore asks for
    assert asked == ["cell_gating.apply_persisted_state", "cell_gating.start_worker"]


def test_the_services_asked_for_are_the_features_own():
    from review.features.heatmap._saved_settings import show_loaded, sync_widgets_to_slice
    from review.features.home.cell_gating import controller

    features = build_feature_registry()
    assert features.service("heatmap.show_loaded") is show_loaded
    assert features.service("heatmap.sync_widgets") is sync_widgets_to_slice
    assert features.service("cell_gating.apply_persisted_state") is controller.cell_gating_apply_persisted_state
    assert features.service("cell_gating.start_worker") is controller.cell_gating_start_gating_worker
