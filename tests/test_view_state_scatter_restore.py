"""Regression: scatter axis selections must persist across a session."""
from __future__ import annotations

import pytest

from review.core import view_state_controller as vs
from tests._scatter_axes import open_axes

pytestmark = pytest.mark.qt


def _selectable(cb):
    return [cb.itemText(i) for i in range(cb.count())
            if cb.itemText(i) and not cb.itemText(i).startswith("—")]


def test_scatter_axes_round_trip(loaded_app):
    app = loaded_app
    from review.core.tab_controller import on_tab_change

    assert app._notebook.setCurrentByName("Plotting")
    assert app._plotting_notebook.setCurrentByName("Scatter Plot")
    app._ctx.runtime.tab.last_tab_name = "Line Graphs"
    on_tab_change(app._ctx)

    reg = open_axes(app._ctx)               # the Axes page holds the pickers only while it is open
    items = _selectable(reg.get("_scatter_ch_x_cb"))
    if len(items) < 2:
        pytest.skip("dataset has <2 scatter channels")
    want_x, want_y = items[1], items[0]
    reg.get("_scatter_ch_x_cb").setCurrentText(want_x)
    reg.get("_scatter_ch_y_cb").setCurrentText(want_y)

    snap = vs.snapshot(app._ctx)
    assert snap["tabs"].get("Scatter Plot", {}).get("ch_x") == want_x, snap.get("tabs")

    # New session: reset to defaults, then restore + activate.
    reg.get("_scatter_ch_x_cb").setCurrentText(items[0])
    reg.get("_scatter_ch_y_cb").setCurrentText(items[0])
    vs.restore(app._ctx, snap)
    app._ctx.runtime.tab.last_tab_name = "Line Graphs"
    app._notebook.setCurrentByName("Plotting")
    app._plotting_notebook.setCurrentByName("Scatter Plot")
    on_tab_change(app._ctx)

    assert app._ctx.state.scatter.ch_x == want_x and app._ctx.state.scatter.ch_y == want_y
    reg = open_axes(app._ctx)               # a page opened now shows the restored choice
    assert reg.get("_scatter_ch_x_cb").currentText() == want_x
    assert reg.get("_scatter_ch_y_cb").currentText() == want_y


def test_scatter_metric_round_trip(loaded_app):
    app = loaded_app
    from review.core.tab_controller import on_tab_change

    assert app._notebook.setCurrentByName("Plotting")
    assert app._plotting_notebook.setCurrentByName("Scatter Plot")
    app._ctx.runtime.tab.last_tab_name = "Line Graphs"
    on_tab_change(app._ctx)

    reg = open_axes(app._ctx)
    mx = _selectable(reg.get("_scatter_metric_x_cb"))
    if len(mx) < 2:
        pytest.skip("dataset has <2 scatter metrics")
    want_mx, want_my = mx[1], mx[1]
    reg.get("_scatter_metric_x_cb").setCurrentText(want_mx)
    reg.get("_scatter_metric_y_cb").setCurrentText(want_my)

    snap = vs.snapshot(app._ctx)
    assert snap["tabs"].get("Scatter Plot", {}).get("metric_x") == want_mx, snap.get("tabs")

    reg.get("_scatter_metric_x_cb").setCurrentText(mx[0])
    reg.get("_scatter_metric_y_cb").setCurrentText(mx[0])
    vs.restore(app._ctx, snap)
    app._ctx.runtime.tab.last_tab_name = "Line Graphs"
    app._notebook.setCurrentByName("Plotting")
    app._plotting_notebook.setCurrentByName("Scatter Plot")
    on_tab_change(app._ctx)

    reg = open_axes(app._ctx)
    assert reg.get("_scatter_metric_x_cb").currentText() == want_mx
    assert reg.get("_scatter_metric_y_cb").currentText() == want_my


def test_scatter_agg_round_trip(loaded_app):
    app = loaded_app
    from review.core.tab_controller import on_tab_change

    assert app._notebook.setCurrentByName("Plotting")
    assert app._plotting_notebook.setCurrentByName("Scatter Plot")
    app._ctx.runtime.tab.last_tab_name = "Line Graphs"
    on_tab_change(app._ctx)

    cb = open_axes(app._ctx, "aggregate").get_or_none("_scatter_agg_ch_x_cb")
    if cb is None:
        pytest.skip("no aggregate scatter channel combo")
    items = _selectable(cb)
    if len(items) < 2:
        pytest.skip("dataset has <2 agg scatter channels")
    want = items[1]
    cb.setCurrentText(want)

    snap = vs.snapshot(app._ctx)

    cb.setCurrentText(items[0])
    vs.restore(app._ctx, snap)
    app._ctx.runtime.tab.last_tab_name = "Line Graphs"
    app._notebook.setCurrentByName("Plotting")
    app._plotting_notebook.setCurrentByName("Scatter Plot")
    on_tab_change(app._ctx)

    assert app._ctx.state.scatter.agg_ch_x == want
    assert open_axes(app._ctx, "aggregate").get("_scatter_agg_ch_x_cb").currentText() == want
