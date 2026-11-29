"""Plotting › Distribution's controls are rendered from specs (``review/features/distribution/controls.py``), driven
through the real page builder in the minimal shell (CLAUDE.md §7.8 rule 3).

Mode and Layout used to live only in their combo boxes: the renderer, the export and the saved view each read the
combo's text. They are ``DistributionState`` fields now, so what is asserted is that the user's choice reaches the
state *and* the figure, and that a state set elsewhere (a restored view) reaches the control.
"""

from __future__ import annotations

import pytest

pytest.importorskip("PySide6")


@pytest.fixture
def page(qtbot, mini_dataset):
    from domain.selections_format import make_selection
    from tests._minimal_shell import build_page

    ctx, _window, _frame, _bands = build_page(qtbot, "Distribution", mini_dataset)
    wells = sorted(ctx.state.dataset.well_paths)[:2]
    ctx.state.selection.selections = [make_selection(name="Treated", wells=wells)]
    return ctx


def _ylabels(ctx):
    return [ax.get_ylabel() for ax in ctx.widgets.get("_distribution_fig").axes]


def test_choosing_a_mode_reaches_the_state_and_the_figure(page):
    from review.features.distribution import controller as dc

    combo = page.widgets.get("_distribution_mode_cb")
    assert page.state.distribution.mode == "Histogram + KDE" and combo.currentText() == "Histogram + KDE"
    combo.setCurrentText("CDF")
    assert page.state.distribution.mode == "CDF"
    dc.redraw_distribution(page)
    assert "Cumulative fraction" in _ylabels(page)


def test_a_restored_layout_and_timepoint_reach_their_controls(page):
    from review.data.data_loading import get_all_timepoints
    from review.features.distribution import view_state_io as io

    tps = [float(t) for t in get_all_timepoints(page)]
    assert len(tps) > 1, "the mini dataset needs two timepoints for this to measure anything"
    io.apply_distribution(page, {"layout": "Faceted (one per group)", "timepoint": f"{tps[-1]:g}", "bins": 12})
    assert page.widgets.get("_distribution_layout_cb").currentText() == "Faceted (one per group)"
    assert page.widgets.get("_distribution_tp_cb").currentText() == f"{tps[-1]:g}"
    assert page.widgets.get("_distribution_bins_spin").value() == 12
    io.apply_distribution(page, {"layout": "Spiral", "mode": "Pie"})          # names nothing this build offers
    assert page.state.distribution.layout == "Faceted (one per group)"
    assert page.state.distribution.mode == "Histogram + KDE"


def test_the_pool_switch_is_greyed_without_a_set_and_says_why(page):
    from review.features.distribution import controller as dc
    from review.features.distribution.controls import NO_REPLICATE_SET

    switch = page.widgets.get("_distribution_pool_cb")
    dc.redraw_distribution(page)
    assert switch.isEnabled()
    page.state.selection.selections = []
    page.state.selection.selected_wells = set(sorted(page.state.dataset.well_paths)[:2])
    dc.redraw_distribution(page)
    assert not switch.isEnabled() and switch.toolTip().endswith(NO_REPLICATE_SET)


def test_the_replicates_row_reads_what_the_switch_says(page):
    row = page.widgets.get("_distribution_replicates_btn")
    assert row.text().startswith("Replicates: Pooled")
    page.widgets.get("_distribution_pool_cb").setChecked(False)
    assert row.text().startswith("Replicates: Each well")
