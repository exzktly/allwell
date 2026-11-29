"""Scatter Plot's Layout and Color by time are rendered from specs (``review/features/scatter/controls.py``), driven
through the registry's real builder in the minimal shell, and offered only in the mode they belong to.

Layout used to live only in its combo box, which the renderer read by its text; it is ``ScatterState.layout`` now,
so the assertions are on the state and on the figure the state draws.
"""

from __future__ import annotations

import pytest

pytest.importorskip("PySide6")


@pytest.fixture
def page(qtbot, mini_dataset):
    from tests._minimal_shell import build_page

    ctx, _window, _frame, _bands = build_page(qtbot, "Scatter Plot", mini_dataset)
    ctx.state.selection.selected_wells = set(sorted(ctx.state.dataset.well_paths)[:2])
    ctx.runtime.scatter.set_mode("cells")
    return ctx


def test_choosing_separate_axes_reaches_the_state_and_stacks_the_panels(page):
    from review.features.scatter.controller import redraw_scatter_orchestrate

    combo = page.widgets.get("_scatter_layout_cb")
    redraw_scatter_orchestrate(page)
    overlaid = len(page.widgets.get("_scatter_fig").axes)
    combo.setCurrentText("Separate axes")
    assert page.state.scatter.layout == "Separate axes"
    stacked = len(page.widgets.get("_scatter_fig").axes)
    assert stacked == 2 and stacked > overlaid, (overlaid, stacked)


def test_a_mode_change_offers_only_that_mode_s_controls(page):
    binder = page.widgets.get("_scatter_binder")
    layout = binder.bound("layout")
    assert layout.widget.property("specWanted")
    page.runtime.scatter.set_mode("aggregate")
    assert not layout.widget.property("specWanted") and layout.widget.isHidden()
    page.runtime.scatter.set_mode("cells")
    assert layout.widget.property("specWanted") and not layout.widget.isHidden()


def test_color_by_time_set_elsewhere_moves_its_switch(page):
    from review.persistence import view_state

    switch = page.widgets.get("_scatter_color_by_tp_btn")
    assert not switch.isChecked() and switch.knobPosition == 0.0
    view_state._apply_scatter(page, {"color_by_tp": True})      # a restored view
    assert page.state.scatter.color_by_tp is True
    assert switch.isChecked() and switch.knobPosition == 1.0


def test_cells_in_gates_narrows_the_cloud_and_says_so(page):
    """*Cells: All | In gates* (it was the *Apply gates* switch on the band, which the design language allows only
    in an inspector row). In gates reaches the state the collector reads, and the figure says gate-filtered."""
    from review.features.scatter.controller import redraw_scatter_orchestrate

    seg = page.widgets.get("_scatter_apply_gates_btn")
    assert seg.currentData() is False
    seg.setCurrentIndex(1)
    assert page.state.scatter.apply_gates_to_points is True
    redraw_scatter_orchestrate(page)
    fig = page.widgets.get("_scatter_fig")
    texts = [t.get_text() for t in fig.texts] + [ax.get_title() for ax in fig.axes] + \
            [ax.get_xlabel() for ax in fig.axes]
    assert any("gate-filtered" in t for t in texts), texts
