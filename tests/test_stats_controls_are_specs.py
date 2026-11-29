"""Statistics' band controls — Channel, Statistic, Timepoint, Test and the Control / Pair by / and pickers — are rendered
from specs (``review/features/stats/controls.py``), driven through the real page builder in the minimal shell (CLAUDE.md
§7.8 rule 3).

Each of them lived only in its combo box: the run, the report and the Bar plot's brackets each read the combo's text.
They are ``StatsState`` fields now, read through the controller's ``selected_*`` functions, so what is asserted is that
the user's choice reaches the state *and* what the run reads, and that a state set elsewhere reaches the control. The
fixture picks the value the default would not give (the second channel, the last timepoint, the fraction statistic).
"""

from __future__ import annotations

import pytest

pytest.importorskip("PySide6")


@pytest.fixture
def page(qtbot, mini_dataset):
    from tests._minimal_shell import build_page

    ctx, _window, _frame, _bands = build_page(qtbot, "Statistics", mini_dataset)
    return ctx


def _items(combo):
    return [combo.itemText(i) for i in range(combo.count())]


def test_every_spec_is_rendered_once(page):
    from review.features.stats.controls import SPECS

    assert sorted(b.spec.id for b in page.widgets.get("_stats_binder").controls()) == sorted(s.id for s in SPECS)


def test_the_statistic_the_user_picks_is_the_one_the_run_reads(page):
    from review.features.stats import controller as sc

    combo = page.widgets.get("_stats_statistic_cb")
    assert page.state.stats.statistic == "Mean (above threshold)" and sc.stats_active_statistic(page) == "mean"
    combo.setCurrentIndex(combo.findText("Fraction above threshold"))
    assert page.state.stats.statistic == "Fraction above threshold"
    assert sc.stats_active_statistic(page) == "fraction", "the choice reached the control's state but not the run"


def test_the_channel_the_user_picks_is_the_one_the_run_reads(page):
    from review.features.stats import controller as sc

    combo = page.widgets.get("_stats_channel_cb")
    items = _items(combo)
    assert len(items) >= 2, items
    other = items[-1]
    combo.setCurrentIndex(combo.findText(other))
    assert page.state.stats.channel == other and sc.stats_active_channel_entry(page) == other


def test_the_timepoint_the_user_picks_is_the_one_the_run_reads_and_survives_a_repopulate(page):
    from review.features.stats import controller as sc

    combo = page.widgets.get("_stats_tp_cb")
    items = _items(combo)
    assert len(items) > 1, "the mini dataset needs two timepoints for this to measure anything"
    combo.setCurrentIndex(combo.findText(items[-1]))
    assert page.state.stats.timepoint == items[-1] and sc.selected_timepoint(page) == items[-1]
    sc.stats_update_tp_menu(page)                      # a channel switch, or arriving on the tab
    assert combo.currentText() == items[-1] and page.state.stats.timepoint == items[-1]


def test_choosing_a_test_shows_its_pickers_and_renames_the_shared_one(page):
    from PySide6.QtWidgets import QLabel

    test = page.widgets.get("_stats_test_cb")
    control, pair = page.widgets.get("_stats_control_group"), page.widgets.get("_stats_var_a_group")
    test.setCurrentIndex(test.findText("Two-way ANOVA"))
    assert page.state.stats.test == "Two-way ANOVA"
    assert control.isHidden()                                             # no control group for an ANOVA
    assert not pair.isHidden() and pair.findChild(QLabel).text() == "Factor"
    test.setCurrentIndex(test.findText("Paired t-test"))
    assert pair.findChild(QLabel).text() == "Pair by"


def test_a_state_set_elsewhere_reaches_the_controls(page):
    from review.features.stats import controller as sc

    st = page.state.stats
    st.test, st.statistic = "Mann-Whitney U", "Median (above threshold)"
    sc.refresh_controls(page)
    assert page.widgets.get("_stats_test_cb").currentText() == "Mann-Whitney U"
    assert page.widgets.get("_stats_statistic_cb").currentText() == "Median (above threshold)"


def test_the_control_picker_offers_the_tabs_own_groups_and_its_pick_reaches_the_run(page):
    from review.domain.batch_models import BarGroup
    from review.features.stats import controller as sc

    page.state.stats.groups = [BarGroup("Ctrl", solo_wells=["A01", "A02"]), BarGroup("Drug", solo_wells=["B01", "B02"])]
    test = page.widgets.get("_stats_test_cb")
    test.setCurrentIndex(test.findText("Dunnett (vs control group)"))
    sc.stats_refresh_group_list(page)
    control = page.widgets.get("_stats_control_cb")
    assert _items(control) == ["Ctrl", "Drug"] and sc.selected_control(page) == "Ctrl"
    control.setCurrentIndex(control.findText("Drug"))
    assert page.state.stats.control == "Drug" and sc._chosen_variable(page, "_stats_control_cb") == "Drug"
