"""The Background map's controls (tracker row G8) and the curve windows (G19) as control specs.

The Background map is driven through a real ``AnalyzeTab`` and the real windows it opens, shown with ``show()``, never
``exec()``. Each test names, in its docstring, the wrong implementation that would still pass a weaker version of it.

* The *Pair blanks…* button is a spec on the form's binder: offered while a correction reads a blank well, hidden (with
  its row and the summary under it) otherwise; pressing it opens the editor.
* The editor's mode (*Choose blank wells* / *Assign wells to a blank*) is ``bgmap.mode`` of the window's
  :class:`ui.dialog_store.DialogState`; the plate's gestures read it from there.
* The editor's foot is ``render_foot``'s: *Close* is the one primary and the default, so Enter does it; *Undo* is greyed
  with its reason while there is nothing to step back to.
* The curve windows have no control of their own to convert: a figure and its matplotlib toolbar. The test holds that,
  so a button added there later is made a spec rather than hand-built.
"""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QAbstractButton, QComboBox, QLineEdit, QPushButton, QSpinBox  # noqa: E402

from tests.test_analyze_background_map import choose_blanks, drag, qapp, tab  # noqa: E402,F401
from ui.controls.binding import bound_of  # noqa: E402


def _foot(window):
    """The window's foot buttons left to right: the push buttons and the Split plate… tool button, in layout order."""
    from ui.page_chrome import ActionRow

    row = window.findChild(ActionRow)
    lay = row.layout()
    return [lay.itemAt(i).widget() for i in range(lay.count()) if lay.itemAt(i).widget() is not None
            and isinstance(lay.itemAt(i).widget(), QAbstractButton)]


# ── the Pair blanks… button ──────────────────────────────────────────────

def test_pair_blanks_is_offered_only_while_a_correction_reads_a_blank(tab):
    """A predicate that is always true fails the first half; one never true fails the second; hiding only the button
    and leaving its row and the summary line shown fails the check that both rows go."""
    form_row, summary_row = tab._bg_map_rows
    tab._flatfield_cb.setValue("none")
    tab._background_cb.setValue("sliding_disk")
    assert form_row.isHidden() and summary_row.isHidden(), "the row and the summary line go together"

    tab._background_cb.setValue("empty_well")
    assert not form_row.isHidden() and not summary_row.isHidden()

    tab._background_cb.setValue("sliding_disk")
    tab._flatfield_cb.setValue("empty_well")                      # either correction offers it
    assert not form_row.isHidden() and not summary_row.isHidden()
    tab._flatfield_cb.setValue("none")
    assert form_row.isHidden() and summary_row.isHidden()


def test_pair_blanks_is_a_spec_and_opens_the_editor(tab):
    """A button connected to nothing leaves ``_bg_map_window`` as None; a hand-built button has no Bound record."""
    bound = bound_of(tab._bg_map_btn)
    assert bound is not None and bound.spec.id == "bg_map_pair"
    assert tab._bg_map_btn.text() == "Pair blanks…"
    assert tab._bg_map_window is None
    tab._bg_map_btn.click()
    assert tab._bg_map_window is not None and tab._bg_map_window.isVisible()


# ── the editor's mode ────────────────────────────────────────────────────

def test_the_mode_segments_carry_the_words_and_tips_they_always_had(tab):
    """A reworded segment, or a tip left behind on the radio buttons, fails here (the exact strings)."""
    tab._bg_map_btn.click()
    mode = tab._bg_map_mode
    assert [mode.segmentText(i) for i in range(mode.count())] == ["Choose blank wells", "Assign wells to a blank"]
    assert mode._buttons[0].toolTip() == ("Click a well to make it a blank, or click a blank to stop it being "
                                          "one. The Background well field follows.")
    assert mode._buttons[1].toolTip() == "Pick a blank below, then drag across the wells it corrects."
    assert bound_of(mode).spec.id == "bg_map_mode"
    assert tab._bg_map_state.read("bgmap.mode") == "blocks", "the editor opens assigning wells to a blank"


def test_pressing_a_mode_writes_the_state_and_changes_what_a_drag_does(tab):
    """The state alone is not the claim: a state written while the plate still read an old radio would leave the same
    gesture doing the same thing. So the *same drag* is made in each mode and the field is read after it."""
    tab._background_well_edit.setText("H12")
    tab._bg_map_btn.click()

    drag(tab, "G12")                                              # blocks mode: G12 is given to H12, not made a blank
    assert tab._background_well_edit.text() == "H12"
    assert tab._background_map["H12"] == ["G12"]

    choose_blanks(tab)                                            # a real press on the first segment
    assert tab._bg_map_state.read("bgmap.mode") == "blanks"
    drag(tab, "G12")
    assert tab._background_well_edit.text() == "H12, G12"

    tab._bg_map_mode._buttons[1].click()                          # and back
    assert tab._bg_map_state.read("bgmap.mode") == "blocks"
    drag(tab, "F12")
    assert tab._background_well_edit.text() == "H12, G12", "blocks mode named a blank"


def test_the_hint_follows_the_mode(tab):
    """A mode written to the state without the re-hint leaves the first line stale."""
    tab._background_well_edit.setText("H12")
    tab._bg_map_btn.click()
    assert tab._bg_map_hint.text().startswith("Pick a blank below")
    choose_blanks(tab)
    assert tab._bg_map_hint.text().startswith("Click the empty well(s) on the plate")


# ── the foot ─────────────────────────────────────────────────────────────

def test_close_is_the_one_primary_and_enter_does_it(tab):
    """Undo or Clear pairing as the default fails ``isDefault``; a Close that was only 'default' kind would leave
    Enter doing nothing (the window stays shown)."""
    tab._background_well_edit.setText("H12")
    tab._bg_map_btn.click()
    window = tab._bg_map_window
    by_text = {b.text(): b for b in _foot(window)}
    assert list(by_text) == ["Undo", "Split plate…", "Clear pairing", "Close"], "the order the foot always had"
    assert by_text["Close"].isDefault()
    # Split plate… is a menu tool button, which has no default; every other button of the foot is a push button.
    assert not any(b.isDefault() for t, b in by_text.items() if t != "Close" and isinstance(b, QPushButton))
    assert bound_of(by_text["Close"]).spec.button == "primary"
    QTest.keyClick(window, Qt.Key_Return)
    assert window.isHidden(), "Enter pressed Close"
    tab._bg_map_btn.click()
    assert tab._bg_map_window is window and window.isVisible(), "hidden, not destroyed: reopening finds the same window"


def test_undo_is_greyed_with_its_reason_until_there_is_something_to_undo(tab):
    """A plain ``setEnabled`` would leave no reason in the tip; a button never enabled would never step back."""
    from analyze.bg_map_controls import NOTHING_TO_UNDO

    tab._background_well_edit.setText("H12")
    tab._bg_map_btn.click()
    undo = tab._bg_map_undo_btn
    assert not undo.isEnabled()
    assert undo.toolTip() == f"Step back one drag, split or clear (Ctrl+Z).\n\n{NOTHING_TO_UNDO}"

    drag(tab, "A01", "A02")
    assert undo.isEnabled() and undo.toolTip() == "Step back one drag, split or clear (Ctrl+Z)."
    assert tab._background_map_value() == "H12=A01,A02"
    undo.click()
    assert tab._background_map_value() == ""
    assert not undo.isEnabled(), "the stack is empty again"


def test_clear_pairing_drops_the_map_and_keeps_its_tip(tab):
    """A Clear pairing wired to nothing leaves the map; one that dropped the blanks as well empties the field."""
    tab._background_well_edit.setText("H12")
    tab._bg_map_btn.click()
    drag(tab, "A01")
    clear = next(b for b in _foot(tab._bg_map_window) if b.text() == "Clear pairing")
    assert clear.toolTip() == "Drop the map and pool every blank into one reference."
    clear.click()
    assert tab._background_map == {"H12": []}
    assert tab._background_well_edit.text() == "H12"


def test_split_plate_stays_a_hand_built_menu_between_undo_and_clear(tab):
    """The one foot control that is not a spec: a menu worded from the plate. Its entries must still be built."""
    tab._background_well_edit.setText("H12, G12")
    tab._bg_map_btn.click()
    split = next(b for b in _foot(tab._bg_map_window) if b.text() == "Split plate…")
    assert bound_of(split) is None
    assert split.menu() is tab._bg_map_split_menu
    assert [a.text() for a in tab._bg_map_split_menu.actions()][0].startswith("One blank per row (A, B, C…)")


def test_every_other_button_of_the_editor_is_a_spec(tab):
    """A button added to the window by hand (a QPushButton with no Bound record) fails: it must be made a spec."""
    tab._background_well_edit.setText("H12")
    tab._bg_map_btn.click()
    from widgets.well_plate_selector import WellPlateSelector

    # The plate's own buttons (All 96, Invert, Clear) belong to the plate widget, which stays a widget.
    plates = tab._bg_map_window.findChildren(WellPlateSelector)
    hand_built = [b.text() for b in tab._bg_map_window.findChildren(QPushButton)
                  if bound_of(b) is None and not any(p.isAncestorOf(b) for p in plates)]
    assert hand_built == [], hand_built
    assert not tab._bg_map_window.findChildren(QComboBox) + tab._bg_map_window.findChildren(QSpinBox) \
        + tab._bg_map_window.findChildren(QLineEdit)


# ── G19: the curve windows ───────────────────────────────────────────────

def test_a_curve_window_holds_a_figure_and_its_toolbar_and_no_control_of_its_own(qtbot):
    """The window has nothing to convert. A button, box or field added to it by hand (any button outside the
    matplotlib toolbar, any input) fails here, so it is written as a spec instead; a window that dropped its toolbar
    fails the second assertion."""
    from ui import dialog_chrome
    from widgets.mpl_toolbar import MplToolbar

    dialog, fig, canvas = dialog_chrome.curve_window(None, "Focus distribution")
    qtbot.addWidget(dialog)
    dialog.show()
    toolbar = dialog.findChild(MplToolbar)
    assert toolbar is not None and toolbar.canvas is canvas
    from matplotlib.backends.backend_qtagg import NavigationToolbar2QT

    # The toolbar's buttons live in matplotlib's own navigation bar, which the window holds beside the MplToolbar.
    bars = [toolbar, *dialog.findChildren(NavigationToolbar2QT)]
    stray = [type(w).__name__ for w in dialog.findChildren(QAbstractButton)
             if not any(bar.isAncestorOf(w) for bar in bars)]
    inputs = dialog.findChildren(QComboBox) + dialog.findChildren(QSpinBox) + dialog.findChildren(QLineEdit)
    assert stray == [] and inputs == []
    assert dialog.windowTitle() == "Focus distribution" and not dialog.isModal()
