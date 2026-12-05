"""Scatter's Timepoints page writes the selection the plot reads, however long it has been open (#1385 review row A1).

The page stays open in the inspector while the user clicks wells, and a well click runs
``controller.update_scatter_menus``, which puts a new timepoint dict in the runtime. The page captured the dict it
was opened with, so after the first well click every tick wrote to a dict nothing read: the boxes changed, the
plot did not. Driven through the real Timepoints button and the real refresh, on both Scatter modes.
"""

from __future__ import annotations

import pytest

pytest.importorskip("PySide6")


@pytest.mark.parametrize("button, attr", [("_scatter_tp_button", "tp_selections"),
                                          ("_scatter_agg_tp_button", "agg_tp_selections")])
def test_a_tick_after_a_well_click_reaches_the_plot(qtbot, mini_dataset, monkeypatch, button, attr):
    from review.core import inspector_pages
    from review.features.scatter import controller
    from tests._minimal_shell import build_page

    ctx, _window, _frame, _bands = build_page(qtbot, "Scatter Plot", mini_dataset)
    controller.update_scatter_menus(ctx)
    opened = {}
    monkeypatch.setattr(inspector_pages, "open_multi_select", lambda _ctx, _anchor, **kw: opened.update(kw))
    ctx.widgets.get(button).click()
    items = opened["items"]
    assert len(items) >= 2, "the dataset has one timepoint, so a tick cannot be told from no tick"

    controller.update_scatter_menus(ctx)                  # what a well click on the plate runs
    opened["on_change"](items[:-1])                       # untick the last timepoint on the page still open
    live = getattr(ctx.runtime.scatter, attr)
    assert live[items[-1]] is False and all(live[tp] for tp in items[:-1]), live
