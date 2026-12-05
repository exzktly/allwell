"""Scatter's two modes each fill the inspector with their own pages, in the real app (#1385 review rows C1, C2).

Both modes are the one page, "Scatter Plot", with a band slot each. A mode change is not a page change, so the
inspector kept the other mode's Appearance page — style edits went to a figure not on screen (C1). And arriving
on Scatter in One-per-well mode, the inspector is filled while the band still shows the last page, so neither
mode's controls were shown and the Cells page's Appearance answered for the page (C2).
"""

from __future__ import annotations

from PySide6.QtCore import QCoreApplication

import pytest

pytest.importorskip("PySide6")


def _points_switch(ctx):
    """The switch on the Points page, which is built when its row opens: the page the inspector shows."""
    from review.core import inspector_service as svc

    from PySide6.QtWidgets import QWidget

    page = svc.inspector(ctx).currentWidget()
    (found,) = [w for w in page.findChildren(QWidget) if w.property("specId") == "plotting_points"]
    return found


def _pump():
    for _ in range(5):
        QCoreApplication.processEvents()


def _show(app, name):
    app._notebook.setCurrentByName("Plotting")
    app._plotting_notebook.setCurrentByName(name)
    _pump()


def _styled(ctx) -> list:
    """The figures whose style panel the Appearance tab holds."""
    from review.core import appearance_tab
    from review.core import inspector_service as svc

    held = svc.inspector(ctx).tabWidget("appearance")
    keys = {appearance_tab.figure_key_of(b) for b in list(appearance_tab._buttons)}
    return sorted(k for k in keys if held is not None and appearance_tab.panel_for(ctx, k) is held)


def test_a_mode_change_swaps_the_appearance_page_and_keeps_the_data_page(loaded_app):
    from review.core import inspector_service as svc
    from review.core.band_fixed_actions import group_of, page_actions

    app = loaded_app
    ctx = app._ctx
    app.resize(1600, 1000)
    app.show()
    _show(app, "Scatter Plot")
    ctx.runtime.scatter.set_mode("cells")
    svc.close(ctx)
    _pump()
    group_of(page_actions(ctx)).segment("appearance").click()
    _pump()
    assert _styled(ctx) == ["scatter_cells"]
    ctx.widgets.get("_plotting_scatter_points_btn").click()
    _pump()
    insp = svc.inspector(ctx)
    assert (insp.currentTab(), insp.currentKey()) == ("data", "Points")

    view = _points_switch(ctx)                              # the mode switch on the Points page
    view.setCurrentIndex(1 - max(0, view.currentIndex()))
    _pump()
    assert ctx.state.scatter.mode == "aggregate"
    assert (insp.currentTab(), insp.currentKey()) == ("data", "Points"), "the mode change lost the page it was made on"
    assert _styled(ctx) == ["scatter_agg"], "Appearance still edits the other mode's figure"


def test_arriving_in_one_per_well_mode_shows_that_mode_s_appearance(loaded_app, monkeypatch):
    from review.core import appearance_tab, inspector_panels
    from review.core import inspector_service as svc

    app = loaded_app
    ctx = app._ctx
    app.resize(1600, 1000)
    app.show()
    _show(app, "Scatter Plot")
    ctx.runtime.scatter.set_mode("cells")
    _pump()
    ctx.runtime.scatter.set_mode("aggregate")
    _pump()
    _show(app, "Bar Plots")
    svc.open_tab(ctx, "appearance")
    _pump()
    assert _styled(ctx) == ["bar"]
    # Which style answers is decided while the inspector is filled, before the band shows the page's slot. Which one
    # a wrong rule then picked depended on a WeakSet's order, so the decision itself is read at that moment.
    cells_style = next(b for b in list(appearance_tab._buttons) if appearance_tab.figure_key_of(b) == "scatter_cells")
    asked = []
    real_fill = svc._fill_roots

    def fill(c, h):
        asked.append(inspector_panels._is_current(c, cells_style))
        return real_fill(c, h)

    monkeypatch.setattr(svc, "_fill_roots", fill)
    _show(app, "Scatter Plot")
    assert asked and not any(asked), "the Cells page's style answered for the page in One-per-well mode"
    assert _styled(ctx) == ["scatter_agg"], "arriving in One-per-well mode showed the Cells page's Appearance"


def test_a_mode_change_drops_the_other_mode_s_pages_from_the_data_tab(loaded_app):
    """A page the Cells mode pushed on the Data tab (its Timepoints) stayed under Points after a switch to One per
    well, so Back landed on it and its ticks edited a plot not on screen (#1385 review row G1)."""
    from review.core import inspector_service as svc

    app = loaded_app
    ctx = app._ctx
    app.resize(1600, 1000)
    app.show()
    _show(app, "Scatter Plot")
    ctx.runtime.scatter.set_mode("cells")
    svc.close(ctx)
    _pump()
    ctx.widgets.get("_scatter_tp_button").click()
    _pump()
    ctx.widgets.get("_plotting_scatter_points_btn").click()
    _pump()
    insp = svc.inspector(ctx)
    assert [insp.currentTab(), insp.currentKey(), insp.depth()] == ["data", "Points", 2]
    view = _points_switch(ctx)
    view.setCurrentIndex(1 - max(0, view.currentIndex()))
    _pump()
    assert ctx.state.scatter.mode == "aggregate"
    assert (insp.currentKey(), insp.depth()) == ("Points", 1), "the Cells mode's Timepoints page is still under Points"
