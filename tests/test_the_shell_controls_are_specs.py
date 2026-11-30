"""The window's own controls are specs on one shell binder, and each is driven through the real window.

``ui/shell_controls.py``: the title bar (the Review / Analyze / Datasets bar, Refresh, the presentation toggle, Help,
the remote-node indicator), the rail's section list and the phone strip keep their values on ``ShellState`` behind one
binder. Each is a custom widget adopted into its spec, so its look is unchanged. What is asserted is the loop the
binder closes: a press writes the state and does what the control always did; a state set elsewhere moves the control
without a press; and the owner's own report (the pane stack changing, the notebook's page changing) is shown.

Builds the whole window, so it is in the slow lane: ``scripts/test.sh tests/test_the_shell_controls_are_specs.py -m ""``.
"""

from __future__ import annotations

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QWidget

pytestmark = pytest.mark.slow


@pytest.fixture
def window(qapp):
    from tests._page_render_case import start_window

    win = start_window(qapp)
    win.resize(1400, 900)
    win.show()
    for _ in range(10):
        QApplication.processEvents()
    yield win
    win.close()
    win.deleteLater()
    for _ in range(5):
        QApplication.processEvents()


def _settle() -> None:
    for _ in range(4):
        QApplication.processEvents()


def _press_mode(window, mode: str) -> None:
    from core.panes import pane_index

    segments = window._mode_seg.findChildren(QWidget, "ModeSegment")
    QTest.mouseClick(segments[pane_index(mode)], Qt.LeftButton)
    _settle()


# ── the mode ─────────────────────────────────────────────────────────────────

def test_pressing_analyze_writes_the_state_and_switches_the_pane(window):
    """Wrong implementations: a bar that shows Analyze while the pane stays on Review (connected to nothing), and a pane
    that switches with the state left on Review."""
    review, shell = window._review, window._shell
    assert shell.state.mode == "review" and review.currentMode() == "review"
    _press_mode(window, "analyze")
    assert shell.state.mode == "analyze"
    assert review._central_pane_stack.currentIndex() == 1 and review.currentMode() == "analyze"
    assert window._mode_seg.currentData() == "analyze"
    _press_mode(window, "datasets")
    assert (shell.state.mode, review._central_pane_stack.currentIndex()) == ("datasets", 2)
    assert window._mode_seg.currentData() == "datasets"


def test_the_state_set_from_code_moves_the_bar_and_the_pane_moves_the_state(window):
    review, shell = window._review, window._shell
    shell.note(mode="analyze")                          # an owner's report: the bar follows, with no press
    assert window._mode_seg.currentData() == "analyze"
    shell.note(mode="review")
    review._central_pane_stack.setCurrentIndex(2)       # the pane changed some other way (a restored place, the history)
    _settle()
    assert shell.state.mode == "datasets" and window._mode_seg.currentData() == "datasets"
    assert [s.property("active") for s in window._mode_seg.findChildren(QWidget, "ModeSegment")] == [False, False, True]


def test_the_mode_bar_is_written_through_the_binder_and_nothing_mirrors_it(window):
    """A write through the store is a press: the pane switches and the state follows."""
    window._shell.binder.write("shell.mode", "analyze")
    _settle()
    assert window._review.currentMode() == "analyze" and window._shell.state.mode == "analyze"


# ── the presentation toggle ──────────────────────────────────────────────────

def test_the_presentation_toggle_round_trips_through_the_state(window):
    shell = window._shell
    button = window._present_btn
    assert not button.isChecked() and shell.state.presentation == "screen"
    QTest.mouseClick(button, Qt.LeftButton)
    _settle()
    assert shell.state.presentation == "publication" and button.isChecked()
    assert window._present_mode == "publication"
    assert "currently publication" in button.toolTip(), "the control words its own tooltip; the binder leaves it"
    QTest.mouseClick(button, Qt.LeftButton)
    _settle()
    assert shell.state.presentation == "screen" and not button.isChecked() and window._present_mode == "screen"


def test_the_presentation_state_set_from_code_moves_the_button(window):
    shell = window._shell
    shell.note(presentation="publication")
    assert window._present_btn.isChecked()
    shell.note(presentation="screen")
    assert not window._present_btn.isChecked()


# ── the commands ─────────────────────────────────────────────────────────────

@pytest.mark.parametrize("button, command", [("_refresh_btn", "refresh"), ("_help_btn", "help"),
                                             ("_remote_node_btn", "remote")])
def test_a_command_button_runs_the_action_its_owner_registered(window, button, command):
    """Pressed for real: the spec's press reaches the registered handler. Wrong implementation: a button still connected
    to the handler itself, which a replaced action would not reach."""
    calls: list[str] = []
    window._shell.actions[command] = lambda: calls.append(command)
    QTest.mouseClick(getattr(window, button), Qt.LeftButton)
    _settle()
    assert calls == [command]


def test_the_help_button_still_opens_the_drawer(window):
    assert window._help_drawer is None
    QTest.mouseClick(window._help_btn, Qt.LeftButton)
    _settle()
    assert window._help_drawer is not None


def test_every_title_bar_control_is_a_spec_on_the_shell_binder(window):
    bound = {b.spec.id for b in window._shell.binder.controls()}
    assert {"shell_mode", "shell_present", "shell_refresh", "shell_help", "shell_remote"} <= bound
    for widget in (window._mode_seg, window._present_btn, window._refresh_btn, window._help_btn,
                   window._remote_node_btn):
        assert widget.property("specId"), f"{type(widget).__name__} was never adopted"
