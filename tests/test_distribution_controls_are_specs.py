"""Plotting › Distribution's controls are rendered from specs (``review/features/distribution/controls.py``), driven
through the real page builder in the minimal shell (CLAUDE.md §7.8 rule 3).

Mode and Layout used to live only in their combo boxes: the renderer, the export and the saved view each read the
combo's text. They are ``DistributionState`` fields now, so what is asserted is that the user's choice reaches the
state *and* the figure, and that a state set elsewhere (a restored view) reaches the control.
"""

from __future__ import annotations

from tests._summary_text import as_read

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


def _open_replicates(ctx):
    """Press the Replicates row, as a user does: its panel is built for the inspector when it opens
    (``inspector_panels.make_spec_panel``), so its Pool switch exists only while it is on show."""
    from review.core import inspector_panels

    assert inspector_panels.press(ctx.widgets.get("_distribution_replicates_btn")), "the panel did not open"
    return ctx.widgets.get("_distribution_pool_cb")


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

    switch = _open_replicates(page)
    dc.redraw_distribution(page)
    assert switch.isEnabled()
    page.state.selection.selections = []
    page.state.selection.selected_wells = set(sorted(page.state.dataset.well_paths)[:2])
    dc.redraw_distribution(page)
    assert not switch.isEnabled() and switch.toolTip().endswith(NO_REPLICATE_SET)


def test_the_replicates_row_reads_what_the_switch_says(page):
    row = page.widgets.get("_distribution_replicates_btn")
    assert as_read(row).startswith("Replicates: Pooled")
    _open_replicates(page).setChecked(False)
    assert as_read(row).startswith("Replicates: Each well")


def test_the_replicates_panel_is_built_for_the_inspector_and_deleted_when_it_leaves(page):
    """A spec panel is the inspector's own page: built when it opens, deleted when it leaves, rebuilt showing the state
    as it is now. A panel lent and given back would survive the pop; one rebuilt from a stale copy would show the old
    value; a binder that kept the deleted switch's record would hold two Pool controls after reopening."""
    import shiboken6
    from PySide6.QtCore import QCoreApplication, QEvent

    from review.core import inspector_service

    first = _open_replicates(page)
    assert inspector_service.inspector(page).isAncestorOf(first)
    first.setChecked(False)
    inspector_service.pop(page)
    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    assert not shiboken6.isValid(first), "the page outlived its leaving"
    binder = page.widgets.get("_distribution_binder")
    assert binder.store.read("distribution.pool_replicates") is False, "the choice outlives the page that took it"
    binder.refresh()
    assert [b.spec.id for b in binder.controls()].count("pool") == 0

    again = _open_replicates(page)
    assert again is not first and not again.isChecked(), "the rebuilt switch shows the state, not a default"
    assert [b.spec.id for b in binder.controls()].count("pool") == 1


def test_the_bins_end_at_what_a_figure_can_show(page, caplog):
    """The box says its limits and stops there, a saved view past them is brought back to the nearest one, and the figure has
    that many bins. Never tried with a count that is dangerous: the limit is asserted before a number one past it is typed."""
    from review.features.distribution import view_state_io as io

    box, st = page.widgets.get("_distribution_bins_spin"), page.state.distribution
    assert (box.minimum(), box.maximum()) == (2, 5000)
    assert box.toolTip() == ("How many bins the histogram splits the figure's range into, from 2 to 5,000. "
                             "More would be finer than the figure has pixels.")
    box.setValue(5001)
    assert st.bins == box.value() == 5000
    st.mode = "Histogram"
    for asked, held in ((5001, 5000), (1, 2), ("12", 12), (300, 300)):
        caplog.clear()
        io.apply_distribution(page, {"bins": asked, "mode": "Histogram"})
        assert st.bins == box.value() == held
        said = [r.getMessage() for r in caplog.records if "bins" in r.getMessage()]
        assert said == (["Distribution: the saved view asks for 5001 bins, and the figure is drawn with 5000, the most it takes."]
                        if asked == 5001 else [])
