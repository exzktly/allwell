"""Plotting › Bar Plots' Group by, Pool replicates, Show, Bins, Show significance, Bracket label and Reset order are
rendered from specs (``review/features/barplot/controls.py``), driven through the real page builder in the minimal
shell (CLAUDE.md §7.8 rule 3).

The Smooth slider's value lived only in the slider, which the renderer and the saved view each read; it is
``BarPlotState.violin_smooth`` now. The page's saved-view block lives in ``barplot/view_state_io.py``, behind the
registry's hook. What is asserted is that a user's choice reaches the state, that a state set elsewhere (a restored
view, a reset) reaches the control, and that a greyed control says why. Each starts from values the wrong
implementation (a control connected to nothing, one that is not re-read) would not show: a bin count of 12 against 30,
a smoothness of 150 against 100.
"""

from __future__ import annotations

import pytest

pytest.importorskip("PySide6")


@pytest.fixture
def page(qtbot, mini_dataset):
    from tests._minimal_shell import build_page

    ctx, _window, _frame, _bands = build_page(qtbot, "Bar Plots", mini_dataset)
    ctx.state.selection.selected_wells = set(sorted(ctx.state.dataset.well_paths)[:2])
    return ctx


from tests.test_bar_histogram_in_the_tab import _shown  # noqa: E402


def _w(ctx, name):
    return ctx.widgets.get(name)


def test_every_spec_is_rendered_once(page):
    """The page's own specs are rendered with the page; the Statistics and Fold change pages are specs only, so each
    is built for the inspector when its row opens and its specs are held by the same binder then."""
    from review.core import statistics_specs
    from review.core.fold_change_specs import specs_for
    from review.features.barplot import ratio_baseline_view
    from review.features.barplot.controls import SPECS
    from tests._fold_change_page import open_row

    def rendered():
        return sorted(b.spec.id for b in _w(page, "_bar_binder").controls())

    own = sorted(s.id for s in SPECS if s.id != "pool")
    assert rendered() == own, "a page that is built when its row opens was built with the page"
    open_row(page, "Statistics")
    assert rendered() == sorted(own + ["pool"] + [s.id for s in statistics_specs.specs()])
    open_row(page, "Fold change")
    from PySide6.QtCore import QCoreApplication, QEvent

    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)      # the Statistics page it replaced is gone
    assert rendered() == sorted(own + [s.id for s in specs_for("bar").values()]
                                + [s.id for s in ratio_baseline_view.specs().values()])


def test_group_by_reaches_the_plot_state_and_a_restored_mode_reaches_the_control(page):
    from review.features.barplot import view_state_io as bio

    seg = _w(page, "_bar_group_mode_btn")
    assert page.state.plot.bar_group_mode == "well" and seg.currentData() == "well"
    seg.setCurrentByData("timepoint")
    assert page.state.plot.bar_group_mode == "timepoint"
    bio.apply_bar(page, {"group_mode": "well"})
    assert seg.currentData() == "well"


def test_show_and_bins_reach_the_state_and_bins_is_shown_only_under_histogram(page):
    """Bins is a setting the bars do not offer, so it is hidden under them rather than greyed (#1388 phone-sheet tracker row P20)."""
    from review.features.barplot import _per_cell_mode as pcm

    seg, spin = _w(page, "_bar_show_seg"), _w(page, "_hist_bins_spin")
    assert seg.currentData() == "bars" and not _shown(spin)
    seg.setCurrentIndex(pcm.MODE_KEYS.index("histogram"))
    bar = page.state.bar
    assert (bar.swarm, bar.violin, bar.histogram) == (False, False, True)
    assert _shown(spin) and spin.isEnabled()

    spin.setValue(12)
    assert bar.hist_bins == 12, "the box was typed in and the state kept 30"


def test_smooth_is_state_and_a_restore_moves_the_slider(page):
    from review.features.barplot import view_state_io as bio

    slider = _w(page, "_violin_slider")
    assert page.state.bar.violin_smooth == 100 and slider.value() == 100
    slider.setValue(150)
    assert page.state.bar.violin_smooth == 150
    assert bio.snapshot_bar(page)["violin_smooth"] == 150
    bio.apply_bar(page, {"violin_smooth": 9999})                  # outside the slider's range: clamped, not dropped
    assert page.state.bar.violin_smooth == 200 and slider.value() == 200


def test_the_significance_pair_follows_the_state_and_the_label_says_why_it_is_greyed(page):
    from review.features.barplot.controls import LABEL_REASON

    switch, label = _w(page, "_bar_significance_btn"), _w(page, "_bar_significance_label_cb")
    assert not label.isEnabled() and label.toolTip().endswith(LABEL_REASON)
    switch.setChecked(True)
    assert page.state.plot.show_significance is True and label.isEnabled()
    label.setCurrentIndex(label.findData("p"))
    assert page.state.plot.significance_label_mode == "p"

    page.state.plot.show_significance = False                      # what a restore writes, then asks the page to re-read
    page.state.plot.significance_label_mode = "both"
    assert page.features.call("barplot.refresh_controls", page) is True
    assert not switch.isChecked() and label.currentData() == "both" and not label.isEnabled()


def test_reset_order_is_greyed_without_an_order_and_clears_one(page):
    from review.features.barplot.controller import refresh_bar_layout_btn_state
    from review.features.barplot.controls import NO_ORDER_REASON

    button = _w(page, "_bar_reset_order_btn")
    assert not button.isEnabled() and button.toolTip().endswith(NO_ORDER_REASON)
    page.state.plot.bar_order = ["A02", "A01"]
    refresh_bar_layout_btn_state(page)
    assert button.isEnabled()
    button.click()
    assert page.state.plot.bar_order is None and not button.isEnabled()


def test_pool_replicates_is_greyed_without_a_replicate_set_and_says_why(page):
    from review.features.barplot.controls import NO_REPLICATE_SET

    from tests._fold_change_page import open_row

    open_row(page, "Statistics")
    pool = _w(page, "_bar_pool_reps_btn")
    assert not pool.isEnabled() and pool.toolTip().endswith(NO_REPLICATE_SET)


def test_the_saved_view_is_reached_through_the_registry_and_keeps_its_keys(page):
    from review.features.barplot import view_state_io as bio

    snapshot, apply = page.features.get("Bar Plots").view_state_io()
    assert snapshot is bio.snapshot_bar and apply is bio.apply_bar
    page.state.bar.hist_bins = 12
    saved = snapshot(page)
    assert {"swarm", "violin", "histogram", "hist_bins", "violin_smooth", "group_mode", "pool_replicates",
            "bar_err_kind", "bar_show_mode", "bar_color_mode", "bar_width", "bar_group_spacing",
            "swarm_spacing"} <= set(saved)
    assert saved["hist_bins"] == 12 and saved["group_mode"] == "well"

    assert page.features.call("barplot.reset_view", page) is True
    assert page.state.bar.hist_bins == 30 and _w(page, "_hist_bins_spin").value() == 30


def test_reset_order_is_a_row_captioned_order_with_reset_at_its_right(page):
    """The user's decision for the phone sheet: not a loose "Reset order" between the rows, but a row
    *Order* whose control is a *Reset* button at the row's right; a screen reader still hears the whole command.
    Wrong implementations: the button keeping "Reset order" beside an *Order* caption, the row left uncaptioned, or
    the button stretched across the row."""
    from PySide6.QtWidgets import QLabel

    button = _w(page, "_bar_reset_order_btn")
    assert button.text() == "Reset" and button.accessibleName() == "Reset order"
    row = button.parentWidget()
    assert row.objectName() == "InspectorRow"
    captions = [label for label in row.findChildren(QLabel) if label.buddy() is button]
    assert [label.text() for label in captions] == ["Order"]
    row.resize(400, row.sizeHint().height())
    row.layout().activate()
    assert button.geometry().right() >= row.contentsRect().right() - 1 and button.width() < row.width() // 2
