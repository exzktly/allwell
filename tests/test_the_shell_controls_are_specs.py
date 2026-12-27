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

# Each test builds the whole window, and the first phone-layout window's setup alone measured 134 s in a whole-file run (about 21 s
# for each after it, 20 s for a test alone): the 90 s limit ``scripts/test.sh`` gives every test is for a pure-logic test, not this.
pytestmark = [pytest.mark.slow, pytest.mark.timeout(300)]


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
    # ``start_window`` applies the start-up palette (the grey one), as ``allwell.main`` does; put the blue baseline back, or the
    # layout guard fails this test and every file after it reads grey. Only the colour tokens are put back, not the application
    # sheet: ``QApplication.setStyleSheet`` re-polishes every live widget, and this file's windows are never reclaimed, so each
    # call is slower than the last (measured, run alone and whole: 20 s for the first test, then 22 of 42 test phases timed out at
    # the 90 s limit in that call). The next ``start_window`` applies the sheet itself.
    from ui import theme
    theme.apply_theme("blue")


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
    review._central_pane_stack.setCurrentIndex(1)       # the pane moved some other way: the owner's own change, no press
    _settle()
    assert review.currentMode() == "analyze"
    assert shell.state.mode == "analyze" and window._mode_seg.currentData() == "analyze"
    review._central_pane_stack.setCurrentIndex(0)
    _settle()
    assert shell.state.mode == "review" and window._mode_seg.currentData() == "review"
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


def test_the_presentation_the_owner_sets_from_code_moves_the_button_and_the_app(window):
    """The owner's own setter, not a report poked into the state: the app's ``_present_mode`` moves with the button and
    the state (tracker row V8). Wrong implementations: a button that follows a state the app never acted on."""
    shell = window._shell
    window._set_presentation("publication")
    _settle()
    assert window._present_mode == "publication"
    assert shell.state.presentation == "publication" and window._present_btn.isChecked()
    window._set_presentation("screen")
    _settle()
    assert window._present_mode == "screen"
    assert shell.state.presentation == "screen" and not window._present_btn.isChecked()


# ── the commands ─────────────────────────────────────────────────────────────

@pytest.mark.parametrize("button, command", [("_refresh_btn", "refresh"), ("_help_btn", "help"),
                                             ("_remote_node_btn", "remote"), ("_mcp_btn", "mcp")])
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


def test_the_mcp_button_opens_one_window_and_brings_it_back(window):
    assert window._mcp is None
    assert window._mcp_btn.text() == "" and window._mcp_btn.accessibleName().startswith("MCP: ")
    QTest.mouseClick(window._mcp_btn, Qt.LeftButton)
    _settle()
    first = window._mcp
    assert first.window.isVisible() and first.window.parent() is window
    first.window.close()
    QTest.mouseClick(window._mcp_btn, Qt.LeftButton)
    _settle()
    assert window._mcp is first and first.window.isVisible()
    first.window.close()


def test_every_title_bar_control_is_a_spec_on_the_shell_binder(window):
    bound = {b.spec.id for b in window._shell.binder.controls()}
    assert {"shell_mode", "shell_present", "shell_refresh", "shell_help", "shell_remote", "shell_mcp"} <= bound
    for widget in (window._mode_seg, window._present_btn, window._refresh_btn, window._help_btn,
                   window._remote_node_btn, window._mcp_btn):
        assert widget.property("specId"), f"{type(widget).__name__} was never adopted"


# ── the rail's section list ─────────────────────────────────────────────────

def _sections(window):
    return list(window._review._section_nav.items())


def _press_row(window, key: str) -> None:
    QTest.mouseClick(window._review._section_nav._rows[key], Qt.LeftButton)
    _settle()


def test_pressing_a_rail_row_writes_the_section_and_shows_the_page(window):
    """Wrong implementations: a rail that highlights a row while the notebook stays on its page, and a notebook that
    changes with the state still naming the old section."""
    review, shell = window._review, window._shell
    other = next(k for k in _sections(window) if k != review._notebook.currentName())
    _press_row(window, other)
    assert review._notebook.currentName() == other
    assert shell.state.section == other and review._section_nav.currentKey() == other


def test_the_section_the_notebook_shows_is_the_one_the_rail_shows(window):
    review, shell = window._review, window._shell
    target = next(k for k in _sections(window) if k != review._notebook.currentName())
    review._notebook.setCurrentByName(target)            # changed from code, as a restored place or a shortcut does
    _settle()
    assert shell.state.section == target and review._section_nav.currentKey() == target


def test_a_section_the_owner_shows_moves_the_rail_without_a_press(window):
    """The notebook is the owner of the section: it is shown from code, and the rail and the state follow it. The
    notebook's page moved too (tracker row V8), so this is not a state the app does not hold."""
    review, shell = window._review, window._shell
    target = next(k for k in _sections(window) if k != review._section_nav.currentKey())
    review._notebook.setCurrentByName(target)
    _settle()
    assert review._notebook.currentName() == target
    assert review._section_nav.currentKey() == target and shell.state.section == target


def test_a_choice_split_view_declines_leaves_the_rail_where_it_was(window, monkeypatch):
    """The owner declines (Split View leaves the rail's choice alone): the notebook stays, and the rail, which follows the
    state, is put back on the row it was on rather than left on the one pressed."""
    from review.core import tab_controller as tc

    review = window._review
    before = review._notebook.currentName()
    other = next(k for k in _sections(window) if k != before)
    monkeypatch.setattr(tc, "split_nav_intercept", lambda _ctx, _key: True)
    _press_row(window, other)
    assert review._notebook.currentName() == before
    assert review._section_nav.currentKey() == before and window._shell.state.section == before


def test_the_rail_is_a_spec_on_the_shell_binder(window):
    assert "shell_section" in {b.spec.id for b in window._shell.binder.controls()}
    assert window._review._section_nav.property("specId") == "shell_section"


# ── the phone strip ─────────────────────────────────────────────────────────

@pytest.fixture
def phone_window(qapp):
    """The real window in phone layout, on a phone-shaped screen."""
    from allwell import AllWellApp
    from core import phone_layout
    from tests._screens import PHONE_UPRIGHT, FakeScreen, place
    from ui import theme

    with FakeScreen(PHONE_UPRIGHT) as screen:
        win = AllWellApp(None)
        win.show()
        place(win, screen.rect, qapp)
        win._phone.desk_button.click()
        _settle()
        assert phone_layout.is_on()
        yield win
        # Through the shell, with its restyle: the bare ``phone_layout.set_on(False)`` leaves the touch unit on, which the layout
        # guard reports against this test.
        win._phone.set_on(False)
        theme.apply_ui_scale(1.0)
        win.close()
        win.deleteLater()


def test_the_strip_s_buttons_are_specs_on_the_shell_binder(phone_window):
    phone, shell = phone_window._phone, phone_window._shell
    bound = {b.spec.id: b.widget for b in shell.binder.controls()}
    assert bound["shell_navigator"] is phone.menu_button
    assert bound["shell_wells"] is phone.wells_button
    assert bound["shell_controls"] is phone.controls_button
    assert bound["shell_share"] is phone.share_button


def test_the_menu_button_writes_the_state_and_follows_the_drawer(phone_window):
    """Pressed for real; and when the drawer is closed by its owner (a section picked in it), the button follows the state
    with no hand-set check mark. Wrong implementation: a button that stays checked after the drawer closed."""
    phone, shell = phone_window._phone, phone_window._shell
    assert not shell.state.navigator_open and not phone.menu_button.isChecked()
    phone.menu_button.click()
    _settle()
    assert shell.state.navigator_open and phone.menu_button.isChecked() and phone._h.navigator_open()
    phone.close_drawer()
    _settle()
    assert not shell.state.navigator_open and not phone.menu_button.isChecked() and not phone._h.navigator_open()


@pytest.mark.parametrize("button, name, field", [("controls_button", "controls", "controls_open"),
                                                   ("wells_button", "wells", "wells_open")])
def test_a_sheet_button_writes_what_it_is_pressed_to_and_follows_what_its_owner_reports(
        phone_window, button, name, field):
    """Whether a page has a sheet to open depends on the dataset, so the action is the recorder here and the press is
    real: pressing checks nothing by hand, the action is handed the new value, and the button shows the state the owner
    reports (the sheet opening, or closing by its own Close)."""
    phone, shell = phone_window._phone, phone_window._shell
    widget = getattr(phone, button)
    seen: list[bool] = []
    shell.actions[name] = seen.append
    widget.setEnabled(True)                              # the owner enables it when the page has something for it
    widget.click()
    _settle()
    assert seen == [True]
    assert not getattr(shell.state, field) and not widget.isChecked(), "the press checked the button by hand"
    shell.note(**{field: True})                          # the owner opened the sheet
    assert widget.isChecked()
    shell.note(**{field: False})                         # the sheet's own Close
    assert not widget.isChecked()


@pytest.mark.parametrize("button, usable, reason", [
    ("wells_button", "wells_usable", "This page has no wells to pick"),
    ("controls_button", "controls_usable", "This page has no controls"),
    ("share_button", "share_usable", "This page has nothing to share")])
def test_a_strip_button_the_page_cannot_use_is_greyed_with_its_reason_and_loses_it_when_enabled(
        phone_window, button, usable, reason):
    """The shell state says whether the page has something for the button; the binder greys it, puts the reason on its
    tooltip as every greyed spec's is, and takes both away when it is usable. Wrong implementation: a button its owner greys
    with no reason shown (the every-page spec check fails on it), or a reason left on once the page has something."""
    from ui.controls.binding import REASON_PROPERTY

    widget, shell = getattr(phone_window._phone, button), phone_window._shell
    shell.note(**{usable: False})
    assert not widget.isEnabled()
    assert widget.property(REASON_PROPERTY) == reason and widget.toolTip().endswith(reason)
    shell.note(**{usable: True})
    assert widget.isEnabled()
    assert widget.property(REASON_PROPERTY) == "" and reason not in widget.toolTip()


def test_a_tap_on_a_greyed_strip_button_shows_its_reason(phone_window):
    """Tracker row V9: on the real phone strip, tapping the greyed Controls button shows "This page has no controls"
    beside it, since a phone never hovers. Wrong implementation: the reason left on a tooltip nothing ever shows."""
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QToolTip

    widget, shell = phone_window._phone.controls_button, phone_window._shell
    shell.note(controls_usable=False)
    assert not widget.isEnabled()
    QToolTip.hideText()
    QTest.mouseClick(widget, Qt.MouseButton.LeftButton, pos=QPoint(4, 4))
    _settle()
    assert QToolTip.isVisible() and QToolTip.text() == "This page has no controls"
    QToolTip.hideText()


def test_the_phone_shell_reports_what_each_page_has_and_the_strip_follows(phone_window, monkeypatch):
    """Through the owner's own refresh: a page with no Share menu greys Share, with the reason, and a page with one
    enables it again."""
    phone, shell = phone_window._phone, phone_window._shell
    monkeypatch.setattr(phone, "_current_share", lambda: None)
    phone.refresh()
    assert not shell.state.share_usable and not phone.share_button.isEnabled()
    assert phone.share_button.toolTip().endswith("This page has nothing to share")
    assert phone.share_button.toolTip().startswith("Share: save the figure")
    monkeypatch.setattr(phone, "_current_share", lambda: object())
    phone.refresh()
    assert shell.state.share_usable and phone.share_button.isEnabled()
    assert phone.share_button.toolTip() == "Share: save the figure, copy it, or save its data"
