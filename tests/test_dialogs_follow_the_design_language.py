"""The dialogs and windows of the design language (#1375): a title, cards, and one row of actions at the foot.

Each is built through its real constructor — never a stand-in with the attributes the code happens to read — and
asked what a person would see: the title in the page-title role, the cards that hold the content, the one button of
the primary kind (or none, where the action is destructive), the foot row ending in the action that finishes the
dialog, and no Qt button box left over from before. Then the action is pressed, because a dialog whose primary is
drawn right and wired to nothing is the defect §7.6 of CLAUDE.md names.

What each test would let through: a dialog that still builds a ``QDialogButtonBox`` (``no_button_box``), one whose
title is a bare ``QLabel`` (``title_role``), one whose action is a default button (``primaries``), one whose cards
are a plain ``QWidget`` (the ``Card`` roster), and one whose foot lists the action first (``foot_buttons``).
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

pytest.importorskip("PySide6")

from PySide6.QtWidgets import QCheckBox, QDialog, QDialogButtonBox, QPushButton, QWidget  # noqa: E402

from tests.test_local_storage import home, populated  # noqa: E402,F401
from ui import dialog_chrome  # noqa: E402
from widgets.card import Card  # noqa: E402


def title_role(dialog) -> str:
    """The role of the dialog's page title label, and its words."""
    label = dialog.page_header.titleLabel()
    return f"{label.property('textRole')}:{label.text()}"


def primaries(dialog) -> list[str]:
    return [b.text() for b in dialog.findChildren(QPushButton) if b.property("variant") == "primary"]


def cards(dialog) -> list[str]:
    return [c.title() for c in dialog.findChildren(Card)]


def foot(dialog):
    """The dialog's foot row: the last widget of its outer column."""
    row = dialog.layout().itemAt(dialog.layout().count() - 1).widget()
    assert row is not None and row.objectName() == "ActionRow", "the dialog does not end in a foot row"
    return row


def foot_buttons(dialog) -> list[QPushButton]:
    row = foot(dialog)
    if hasattr(row, "items"):           # an ActionRow (an OverflowRow): its items in order
        return [w for w in row.items() if isinstance(w, QPushButton)]
    lay = row.layout()
    return [lay.itemAt(i).widget() for i in range(lay.count()) if isinstance(lay.itemAt(i).widget(), QPushButton)]


def no_button_box(dialog) -> bool:
    return not dialog.findChildren(QDialogButtonBox)


# ── Reset analysis ──────────────────────────────────────────────────────────

def test_reset_analysis_is_a_titled_card_of_options_with_reset_last(qtbot):
    from review.core.reset_scopes_view import ResetAnalysisDialog
    from review.persistence.reset_scopes import ANALYSIS_SCOPES

    dialog = ResetAnalysisDialog()
    qtbot.addWidget(dialog)
    assert title_role(dialog) == "pageTitle:Reset analysis"
    assert cards(dialog) == ["What to discard"]
    assert no_button_box(dialog)
    # Reset throws work away, so it is the destructive kind and the dialog holds no accent-filled button.
    assert primaries(dialog) == []
    assert [(b.text(), b.property("variant")) for b in foot_buttons(dialog)] == [
        ("Cancel", "default"), ("Reset", "destructive")]
    assert len(dialog.findChildren(QCheckBox)) == len(ANALYSIS_SCOPES)


def test_reset_analysis_pressing_reset_accepts_with_what_is_ticked(qtbot):
    from review.core.reset_scopes_view import ResetAnalysisDialog

    dialog = ResetAnalysisDialog()
    qtbot.addWidget(dialog)
    keys = dialog.selected_keys()
    assert keys, "nothing is ticked by default"
    dialog.binder.bound(f"reset_{keys[0]}").widget.setChecked(False)
    dialog._reset_btn.click()
    assert dialog.result() == QDialog.Accepted and dialog.selected_keys() == keys[1:]


def test_reset_analysis_says_why_reset_is_off_when_nothing_is_ticked(qtbot):
    from review.core.reset_scopes_view import ResetAnalysisDialog

    dialog = ResetAnalysisDialog()
    qtbot.addWidget(dialog)
    for key in dialog.selected_keys():
        dialog.binder.bound(f"reset_{key}").widget.setChecked(False)
    assert not dialog._reset_btn.isEnabled()
    assert foot(dialog).reason() == "Tick at least one item to discard."
    dialog._cancel_btn.click()
    assert dialog.result() == QDialog.Rejected


# ── Copy analysis ───────────────────────────────────────────────────────────

class _Fit:
    def __init__(self, key: str, title: str, status: str) -> None:
        self.key, self.title, self.status = key, title, status

    def describe(self) -> str:
        return f"{self.title}: {self.status}"


def _copy_dialog(qtbot):
    from review.core.recipe_view import CopyAnalysisDialog

    dialog = CopyAnalysisDialog([_Fit("gating", "Gating", "clean"), _Fit("ratios", "Ratios", "empty")], "plateA")
    qtbot.addWidget(dialog)
    return dialog


def test_copy_analysis_has_one_primary_and_it_is_the_last_thing_in_the_foot(qtbot):
    dialog = _copy_dialog(qtbot)
    assert title_role(dialog) == "pageTitle:Copy analysis"
    assert cards(dialog) == ["What to copy"] and no_button_box(dialog)
    assert primaries(dialog) == ["Copy"]
    assert [b.text() for b in foot_buttons(dialog)] == ["Cancel", "Copy"]
    assert "plateA" in dialog.page_header._detail.text()


def test_copy_analysis_pressing_copy_accepts_and_an_unusable_row_is_not_copied(qtbot):
    dialog = _copy_dialog(qtbot)
    ratios = dialog.binder.bound("copy_ratios").widget
    assert not ratios.isEnabled() and not ratios.isChecked()
    dialog._copy_btn.click()
    assert dialog.result() == QDialog.Accepted and dialog.selected_keys() == ["gating"]


def test_copy_analysis_says_why_copy_is_off_when_nothing_is_ticked(qtbot):
    dialog = _copy_dialog(qtbot)
    dialog.binder.bound("copy_gating").widget.setChecked(False)
    assert not dialog._copy_btn.isEnabled()
    assert foot(dialog).reason() == "Tick at least one item to copy."


# ── Storage ─────────────────────────────────────────────────────────────────

def test_storage_lists_what_it_clears_in_a_card_and_ends_with_close(populated, home, qtbot):  # noqa: F811
    from ui.local_storage_view import StorageDialog

    dialog = StorageDialog(None, dataset_dir=home / "plate")
    qtbot.addWidget(dialog)
    qtbot.waitUntil(lambda: dialog._clear_btn.isEnabled(), timeout=10_000)
    assert title_role(dialog) == "pageTitle:Storage"
    assert dialog.page_header._detail.text().endswith(".allwell")
    assert cards(dialog) == ["What to clear"] and no_button_box(dialog)
    assert primaries(dialog) == []
    assert [(b.text(), b.property("variant")) for b in foot_buttons(dialog)] == [
        ("Open folder", "default"), ("Clear 10.5 KB", "destructive"), ("Close", "default")]
    # The rows live in the card, not loose in the dialog.
    card = dialog.findChild(Card)
    assert all(card.isAncestorOf(box) for box in dialog._boxes.values()) and dialog._boxes


def test_storage_close_closes_it(populated, home, qtbot):  # noqa: F811
    from ui.local_storage_view import StorageDialog

    dialog = StorageDialog(None, dataset_dir=home / "plate")
    qtbot.addWidget(dialog)
    qtbot.waitUntil(lambda: dialog._clear_btn.isEnabled(), timeout=10_000)
    dialog.show()
    foot_buttons(dialog)[-1].click()
    assert not dialog.isVisible()


# ── The curve windows ───────────────────────────────────────────────────────

def _stub_ctx(**runtime):
    return SimpleNamespace(window=None, runtime=SimpleNamespace(**runtime))


def test_the_focus_window_is_a_titled_card_with_a_toolbar(qtbot):
    from review.core.focus_curve_view import show_focus_distribution

    ctx = _stub_ctx(review=SimpleNamespace(focus_curve_popup=None))
    dist = SimpleNamespace(declined=True, values=[], describe=lambda: "No frame has been measured yet.")
    show_focus_distribution(ctx, dist)
    popup = ctx.runtime.review.focus_curve_popup
    qtbot.addWidget(popup)
    assert title_role(popup) == "pageTitle:Focus distribution"
    assert cards(popup) == [""] and no_button_box(popup)
    assert popup.findChild(Card).isAncestorOf(popup._canvas), "the figure is not on the card"
    assert primaries(popup) == []
    # Shown again, it repaints the window it has rather than opening a second.
    show_focus_distribution(ctx, dist)
    assert ctx.runtime.review.focus_curve_popup is popup


def test_the_threshold_window_is_a_titled_card_and_a_pick_still_reaches_its_callback(qtbot):
    from review.features.image_browser.playground import sweep_curve_view as scv

    ctx = _stub_ctx(playground=SimpleNamespace(sweep_curve_popup=None))
    curve = SimpleNamespace(declined=True, points=[], describe=lambda: "No sweep has been run yet.")
    picks: list[float] = []
    scv.show_threshold_curve(ctx, curve, on_pick=picks.append)
    popup = ctx.runtime.playground.sweep_curve_popup
    qtbot.addWidget(popup)
    assert title_role(popup) == "pageTitle:Threshold curve"
    assert popup.findChild(Card).isAncestorOf(popup._canvas)
    assert popup._on_pick == picks.append


def test_the_optimizer_window_is_a_titled_card(qtbot, monkeypatch):
    import numpy as np

    from pipeline.threshold_optimize import OBJECTIVE_SUPPORTED
    from review.features.home.cell_gating import opt_curve_view as ocv

    monkeypatch.setattr(ocv, "get_rows", lambda _ctx, _well: [])
    values = np.linspace(0.0, 10.0, 40)
    monkeypatch.setattr(ocv, "_valid_values_for_channel", lambda *_a, **_k: values)
    ctx = SimpleNamespace(
        window=None, state=SimpleNamespace(channel=SimpleNamespace(ratio_index={})),
        runtime=SimpleNamespace(cell_gating=SimpleNamespace(opt_curve_popup=None, frame=None)))
    result = SimpleNamespace(objective=OBJECTIVE_SUPPORTED, weight=1.0, threshold=5.0)
    ocv._cell_gating_show_opt_curve_popup(
        ctx, channel_key="GFP", well_a="A01", well_b="B01", timepoint=None, lo=0.0, hi=10.0, steps=20, result=result)
    popup = ctx.runtime.cell_gating.opt_curve_popup
    qtbot.addWidget(popup)
    assert title_role(popup) == "pageTitle:Optimizer curve"
    assert popup.findChild(Card).isAncestorOf(popup._canvas)


def test_a_curve_window_is_one_window_with_the_figure_toolbar_under_the_card(qtbot):
    dialog, fig, canvas = dialog_chrome.curve_window(None, "A curve")
    qtbot.addWidget(dialog)
    from widgets.mpl_toolbar import MplToolbar

    toolbar = dialog.findChild(MplToolbar)
    assert toolbar is not None
    assert toolbar.y() >= 0 and dialog.layout().indexOf(toolbar) > dialog.layout().indexOf(dialog.findChild(Card))
    assert canvas.figure is fig


# ── Test detection ──────────────────────────────────────────────────────────

class _Tab(QWidget):
    """The Analyze tab as Test detection reads it: it is the parent and says why a run cannot start."""

    def _collect_run_options(self):
        raise ValueError("no input folder")


def test_test_detection_is_a_titled_window_with_run_as_its_one_primary_and_it_starts_a_run(qtbot):
    from analyze.nanowell_preview import NanowellPreviewWindow

    tab = _Tab()
    qtbot.addWidget(tab)
    window = NanowellPreviewWindow(tab, {"A01": Path("A01.zip")}, {"A01": ["t0"]})
    qtbot.addWidget(window)
    assert title_role(window) == "pageTitle:Test detection"
    assert cards(window) == ["Tile to test", "Result"]
    assert primaries(window) == ["Run"] and window._run_btn.property("variant") == "primary"
    setup = window.findChildren(Card)[0]
    assert setup.isAncestorOf(window._run_btn) and setup.isAncestorOf(window._well_cb)
    assert window.findChildren(Card)[1].isAncestorOf(window._summary)
    # Pressing it asks the tab for the run's options, and a tab that cannot give them is reported in the summary.
    window._run_btn.click()
    assert window._summary.text() == "The preview could not start: no input folder"


# ── The wording of the message boxes is held by tests/test_labels_are_sentence_case.py ──
