"""Plotting › Spatial's controls are rendered from specs (``review/features/spatial/controls.py``), driven through the
real page builder in the minimal shell (CLAUDE.md §7.8 rule 3).

What is asserted is that the user's choice reaches ``SpatialState`` and that what the page offers follows the level and
the visualisation: a control the current (level, viz) does not consume is hidden, the Metric and Timepoint are greyed
where they do not apply and say why.
"""

from __future__ import annotations

import pytest

pytest.importorskip("PySide6")


@pytest.fixture
def page(qtbot, mini_dataset):
    from tests._minimal_shell import build_page

    ctx, window, _frame, _bands = build_page(qtbot, "Spatial", mini_dataset)
    ctx.state.selection.selected_wells = {"A01", "A02"}
    return ctx, window


def _texts(combo) -> list[str]:
    return [combo.itemText(i) for i in range(combo.count())]


def test_the_visualisation_picker_is_captioned_plot_type(qtbot, mini_dataset):
    from PySide6.QtWidgets import QLabel

    from tests._minimal_shell import build_page

    ctx, _window, _frame, bands = build_page(qtbot, "Spatial", mini_dataset)
    cb = ctx.widgets.get("_sp_viz_cb")
    captions = [c for band in bands for c in band.findChildren(QLabel) if c.text() == "Plot type"]
    assert len(captions) == 1 and captions[0].parentWidget().isAncestorOf(cb), "not the caption over that picker"


def test_choosing_a_level_reaches_the_state_and_changes_what_the_page_offers(page):
    from review.features.spatial import state as sp_state

    ctx, window = page
    w, st = ctx.widgets.get, ctx.state.feature_slice("spatial")
    assert st.level == sp_state.LEVEL_CELL
    assert _texts(w("_sp_viz_cb")) == ["Spatial map", "NND histogram", "Ripley L(r) − r"]
    assert not w("_sp_method_cb").isVisibleTo(window) and not w("_sp_min_samples_spin").isVisibleTo(window)
    w("_sp_level_seg").setCurrentByData(sp_state.LEVEL_COLONY)
    assert st.level == sp_state.LEVEL_COLONY
    assert _texts(w("_sp_viz_cb")) == ["Spatial map", "Colony size histogram", "Per-colony distribution"]
    assert w("_sp_method_cb").isVisibleTo(window) and w("_sp_min_samples_spin").isVisibleTo(window)
    assert not w("_sp_summary_metric_cb").isVisibleTo(window)


def test_a_visualisation_that_ignores_the_metric_greys_it_and_says_why(page):
    from review.features.spatial import state as sp_state
    from review.features.spatial.controls import METRIC_UNUSED

    ctx, _window = page
    metric = ctx.widgets.get("_sp_metric_cb")
    viz = ctx.widgets.get("_sp_viz_cb")
    assert metric.isEnabled()
    viz.setCurrentIndex(viz.findData(sp_state.VIZ_NND_HISTOGRAM))
    assert ctx.state.feature_slice("spatial").viz == sp_state.VIZ_NND_HISTOGRAM
    assert not metric.isEnabled() and metric.toolTip().endswith(METRIC_UNUSED)
    viz.setCurrentIndex(viz.findData(sp_state.VIZ_SPATIAL_MAP))
    assert metric.isEnabled()


def test_summary_level_offers_its_own_choices_and_greys_the_timepoint(page):
    from review.features.spatial import state as sp_state
    from review.features.spatial.controls import TP_SUMMARY

    ctx, window = page
    w = ctx.widgets.get
    assert w("_sp_tp_cb").isEnabled()
    w("_sp_level_seg").setCurrentByData(sp_state.LEVEL_SUMMARY)
    assert not w("_sp_tp_cb").isEnabled() and w("_sp_tp_cb").toolTip().endswith(TP_SUMMARY)
    assert w("_sp_summary_metric_cb").isVisibleTo(window) and w("_sp_summary_display_cb").isVisibleTo(window)
    assert w("_sp_export_csv_act").isEnabled()
    w("_sp_summary_display_cb").setCurrentIndex(1)
    assert ctx.state.feature_slice("spatial").summary_display == sp_state.SUMMARY_DISPLAY_LINE


def test_the_colony_choices_reach_the_state(page):
    from review.features.spatial import state as sp_state

    ctx, _window = page
    w, st = ctx.widgets.get, ctx.state.feature_slice("spatial")
    w("_sp_level_seg").setCurrentByData(sp_state.LEVEL_COLONY)
    method = w("_sp_method_cb")
    method.setCurrentIndex(method.findData(sp_state.METHOD_SINGLE_LINKAGE))
    w("_sp_min_samples_spin").setValue(7)
    assert (st.colony_method, st.colony_min_samples) == (sp_state.METHOD_SINGLE_LINKAGE, 7)


def test_boundary_percent_is_offered_only_for_the_boundary_split(page):
    from review.features.spatial import state as sp_state

    ctx, window = page
    w = ctx.widgets.get
    spin = w("_sp_boundary_spin")
    w("_sp_level_seg").setCurrentByData(sp_state.LEVEL_INTRA)
    assert not spin.isVisibleTo(window)
    viz = w("_sp_viz_cb")
    viz.setCurrentIndex(viz.findData(sp_state.VIZ_BOUNDARY_INTERIOR))
    assert spin.isVisibleTo(window)


def test_the_timepoint_picker_lists_the_loaded_hours_and_follows_the_state(page):
    from review.features.spatial import controller as spc
    from review.features.spatial.collect import available_timepoints

    ctx, _window = page
    tps = [float(t) for t in available_timepoints(ctx)]
    assert len(tps) == 3, "the mini dataset needs three timepoints"
    combo = ctx.widgets.get("_sp_tp_cb")
    assert _texts(combo) == ["First available"] + [f"{t:g} h" for t in tps]
    combo.setCurrentIndex(3)
    st = ctx.state.feature_slice("spatial")
    assert st.timepoint == tps[2]
    st.timepoint = tps[0]                       # a restored view
    spc.refresh_controls(ctx)
    assert combo.currentText() == f"{tps[0]:g} h"


def test_recompute_is_on_the_display_page_and_recomputes(page, monkeypatch):
    from review.features.spatial import controller as spc

    ctx, _window = page
    calls: list[object] = []
    monkeypatch.setattr(spc, "sp_recompute", lambda c: calls.append(c))
    ctx.widgets.get("_sp_recompute_btn").click()
    assert calls == [ctx]


def test_the_decimal_fields_are_specs_that_write_their_state_and_follow_the_level(page):
    from review.features.spatial import state as sp_state

    ctx, window = page
    w, st = ctx.widgets.get, ctx.state.feature_slice("spatial")
    assert not w("_sp_eps_spin").isVisibleTo(window)
    w("_sp_level_seg").setCurrentByData(sp_state.LEVEL_COLONY)
    assert w("_sp_eps_spin").isVisibleTo(window)
    w("_sp_eps_spin").setValue(4.5)
    assert st.colony_eps_mult == 4.5
    w("_sp_level_seg").setCurrentByData(sp_state.LEVEL_INTRA)
    viz = w("_sp_viz_cb")
    viz.setCurrentIndex(viz.findData(sp_state.VIZ_BOUNDARY_INTERIOR))
    w("_sp_boundary_spin").setValue(30.0)
    assert st.boundary_pct == 30.0
    st.boundary_pct = 12.5                       # a restored view
    from review.features.spatial import controller as spc
    spc.refresh_controls(ctx)
    assert w("_sp_boundary_spin").value() == 12.5
