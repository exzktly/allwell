"""A Statistics test with no use for a picker hides the picker *and its caption*.

The band builds a caption and its control as one group; hiding only the combo left "Control", "Pair by" and "and"
standing over nothing on a Welch t-test (the design-language reconciliation). Driven through the real
Statistics page in the minimal shell, by choosing tests in its own Test combo.
"""

from __future__ import annotations

import pytest

pytest.importorskip("PySide6")


def test_a_test_s_pickers_show_and_hide_with_their_captions(qtbot, mini_dataset):
    from PySide6.QtWidgets import QApplication, QLabel

    from tests._minimal_shell import build_page

    ctx, window, _frame, _bands = build_page(qtbot, "Statistics", mini_dataset)
    test = ctx.widgets.get("_stats_test_cb")
    control = ctx.widgets.get("_stats_control_group")
    pair = ctx.widgets.get("_stats_var_a_group")

    def choose(label):
        index = test.findText(label)
        assert index >= 0, label
        test.setCurrentIndex(index)

    def caption(group):
        return group.findChild(QLabel).text()

    choose("t-test (Welch, unequal var)")
    QApplication.processEvents()
    assert not control.isVisibleTo(window) and not pair.isVisibleTo(window)
    choose("Dunnett (vs control group)")
    QApplication.processEvents()
    assert control.isVisibleTo(window) and caption(control) == "Control"
    assert not pair.isVisibleTo(window)
    choose("Paired t-test")
    QApplication.processEvents()
    assert pair.isVisibleTo(window) and caption(pair) == "Pair by" and not control.isVisibleTo(window)
    # The caption is renamed with the test, both ways: "Pair by" is also the caption the group is built with, so
    # only a test that reads another one can tell a rename from none (#1385 review row F4).
    choose("Two-way ANOVA")
    QApplication.processEvents()
    assert caption(pair) == "Factor"
    choose("Paired t-test")
    QApplication.processEvents()
    assert caption(pair) == "Pair by"


def test_the_caption_is_renamed_in_the_phone_form_too(qtbot, mini_dataset):
    """Phone layout's Controls sheet moves a group's caption into its form row, so a caption searched for in the
    group was not found there, kept its old text, and came back to the desk stale (#1385 review row F3)."""
    from PySide6.QtWidgets import QApplication

    from tests._minimal_shell import build_page

    ctx, _window, _frame, _bands = build_page(qtbot, "Statistics", mini_dataset)
    test = ctx.widgets.get("_stats_test_cb")
    band = ctx.widgets.get("_stats_ctrl")
    label = ctx.widgets.get("_stats_var_a_caption")

    def choose(text):
        index = test.findText(text)
        assert index >= 0, text
        test.setCurrentIndex(index)
        QApplication.processEvents()

    choose("Two-way ANOVA")
    assert label.text() == "Factor"
    band.setForm(True)
    assert not ctx.widgets.get("_stats_var_a_group").isAncestorOf(label), "the form left the caption in its group"
    choose("Paired t-test")
    assert label.text() == "Pair by", "the phone form's caption was not renamed"
    band.setForm(False)
    assert label.text() == "Pair by", "the desk got a stale caption back"
