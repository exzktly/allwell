"""A Statistics test with no use for a picker hides the picker *and its caption*.

The band builds a caption and its control as one group; hiding only the combo left "Control", "Pair by" and "and"
standing over nothing on a Welch t-test (the design-language reconciliation, row D32). Driven through the real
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
