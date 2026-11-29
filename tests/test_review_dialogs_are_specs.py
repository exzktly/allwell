"""The Review-side dialogs are specs on a typed dialog state: the body's fields are bound to it, the foot is
``render_foot``'s (the primary is the default and Enter does it; a destructive command is red and never the default),
and what a dialog returns is read from the state. Each is opened with ``show()``, never ``exec()``."""

from __future__ import annotations

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QDialog  # noqa: E402


class _Fit:
    def __init__(self, key, title, status):
        self.key, self.title, self.status = key, title, status

    def describe(self):
        return f"{self.title}: {self.status}"


def test_copy_analysis_primary_is_the_default_and_the_ticks_reach_state(qtbot):
    from review.core.recipe_view import CopyAnalysisDialog

    dialog = CopyAnalysisDialog([_Fit("gating", "Gating", "clean"), _Fit("ratios", "Ratios", "clean"),
                                 _Fit("plots", "Plots", "empty")], "plateA")
    qtbot.addWidget(dialog)
    dialog.show()
    copy = dialog.foot["copy"].widget
    assert copy.isDefault() and not dialog.foot["cancel"].widget.isDefault()
    assert dialog.state.read("copy.gating") is True and dialog.state.read("copy.plots") is False
    dialog.binder.bound("copy_ratios").widget.setChecked(False)
    assert dialog.state.read("copy.ratios") is False        # reached the state, not only the box
    assert dialog.selected_keys() == ["gating"]
    QTest.keyClick(dialog, Qt.Key_Return)                   # Enter is the primary's
    assert dialog.result() == QDialog.Accepted


def test_copy_analysis_with_nothing_ticked_greys_copy_and_says_why(qtbot):
    from review.core.recipe_view import NOTHING_TICKED, CopyAnalysisDialog

    dialog = CopyAnalysisDialog([_Fit("gating", "Gating", "clean")], "plateA")
    qtbot.addWidget(dialog)
    dialog.show()
    dialog.binder.bound("copy_gating").widget.setChecked(False)
    copy = dialog.foot["copy"].widget
    assert not copy.isEnabled() and NOTHING_TICKED in copy.toolTip()


def test_reset_analysis_reset_is_destructive_and_never_the_default(qtbot):
    from review.core.reset_scopes_view import ResetAnalysisDialog
    from review.persistence.reset_scopes import ANALYSIS_SCOPES

    dialog = ResetAnalysisDialog()
    qtbot.addWidget(dialog)
    dialog.show()
    assert not dialog._reset_btn.isDefault()
    assert dialog._reset_btn.property("variant") == "destructive"
    assert dialog.selected_keys() == [s.key for s in ANALYSIS_SCOPES]
    first = ANALYSIS_SCOPES[0].key
    dialog.binder.bound(f"reset_{first}").widget.setChecked(False)
    assert dialog.state.read(f"reset.{first}") is False and first not in dialog.selected_keys()
    QTest.keyClick(dialog, Qt.Key_Return)                   # no default: Enter discards nothing
    assert dialog.result() != QDialog.Accepted
    dialog._reset_btn.click()
    assert dialog.result() == QDialog.Accepted
