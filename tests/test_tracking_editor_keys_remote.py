"""The editor's tool keys as a remote-desktop session delivers them, and the key log that shows what reached the window.

A user on Windows over a remote session reported that M and L did nothing in *Correct tracks* while the Merge and Link
buttons worked. That could not be reproduced on a local display, so the editor now reads a tool's letter however Qt hands it
over (a layout-group flag on the bare letter, a key code Qt cannot name with the letter as its text), says so when a tool's
letter arrives with Ctrl, Alt or Meta held instead of doing nothing, and writes one log line per key when
``ALLWELL_DEBUG_KEYS=1`` so the next report can say exactly what Qt read.
"""

from __future__ import annotations

import logging

import pytest
from PySide6.QtCore import QEvent, Qt
from PySide6.QtGui import QKeyEvent
from PySide6.QtWidgets import QApplication

from review.features.tracking import editor_keys_view as ek
from tests.test_tracking_editor_tools import Page, clean_memo, desk  # noqa: F401 — the editor fixtures' autouse halves


def _press(widget, key, text="", mods=Qt.NoModifier, repeat=False) -> None:
    QApplication.sendEvent(widget, QKeyEvent(QEvent.KeyPress, key, mods, text, repeat))
    QApplication.sendEvent(widget, QKeyEvent(QEvent.KeyRelease, key, mods, text, repeat))


@pytest.fixture
def page(qtbot, tmp_path):
    return Page(qtbot, tmp_path)


@pytest.mark.parametrize("where", ["canvas", "button"])
def test_a_tool_letter_with_the_layout_group_flag_is_still_the_bare_letter(page, where):
    target = page.canvas if where == "canvas" else page.tools.button("Draw")   # the canvas's handler, then the window's filter
    _press(target, Qt.Key_M, "m", Qt.GroupSwitchModifier)
    assert page.tools.tool == "Merge"
    _press(target, Qt.Key_L, "l", Qt.KeypadModifier | Qt.GroupSwitchModifier)
    assert page.tools.tool == "Link"


@pytest.mark.parametrize("where", ["canvas", "button"])
def test_a_key_qt_cannot_name_is_read_from_the_letter_it_typed(page, where):
    target = page.canvas if where == "canvas" else page.tools.button("Draw")
    _press(target, Qt.Key_unknown, "l")
    assert page.tools.tool == "Link"
    _press(target, Qt.Key_unknown, "M")                             # Caps Lock on: the text is upper case
    assert page.tools.tool == "Merge"
    _press(target, Qt.Key_unknown, "é")                             # not a tool's letter: nothing armed, nothing raised
    assert page.tools.tool == "Merge"


def test_a_tool_letter_with_ctrl_or_alt_held_arms_nothing_and_says_which_key_was_read_as_held(page):
    _press(page.canvas, Qt.Key_M, "\r", Qt.ControlModifier)
    assert page.tools.tool is None
    assert page.editor.message_text() == ("M was read with Ctrl held, so Merge was not armed: its key is the bare letter. If "
                                          "you are not holding Ctrl, press and release it once.")
    _press(page.canvas, Qt.Key_L, "l", Qt.AltModifier)
    assert page.tools.tool is None
    assert page.editor.message_text().startswith("L was read with Alt held, so Link was not armed")


def test_ctrl_with_a_standard_edit_letter_and_a_letter_that_is_no_tool_say_nothing(page):
    page.key(Qt.Key_D)                                              # leave a known notice to compare against
    before = page.editor.message_text()
    for key in (Qt.Key_C, Qt.Key_X, Qt.Key_S):                      # copy, cut, save: also Cut, Remove and Swap's letters
        _press(page.canvas, key, "", Qt.ControlModifier)
    _press(page.canvas, Qt.Key_Q, "", Qt.ControlModifier)           # no tool's letter
    _press(page.canvas, Qt.Key_M, "", Qt.ControlModifier, repeat=True)   # a held key's repeats do not repeat the notice
    assert page.editor.message_text() == before
    assert page.tools.tool == "Draw"


def test_the_key_log_writes_one_line_per_key_naming_what_qt_read(qtbot, tmp_path, monkeypatch, caplog):
    monkeypatch.setenv(ek.KEY_DEBUG_ENV, "1")
    caplog.set_level(logging.INFO, logger=ek.__name__)
    page = Page(qtbot, tmp_path)
    assert any("editor key log on" in r.getMessage() for r in caplog.records)
    caplog.clear()
    _press(page.tools.button("Draw"), Qt.Key_M, "m", Qt.GroupSwitchModifier)
    lines = [r.getMessage() for r in caplog.records if r.getMessage().startswith("editor key:")]
    assert lines == [
        "editor key: to=ToolSegment key=0x4d text='m' letter='M' modifiers=0x40000000 held=none vk=0x0 scan=0x0 repeat=False "
        "tool=None"]
    caplog.clear()
    _press(page.canvas, Qt.Key_L, "l")                              # the canvas's own keys are logged too
    assert [r.getMessage() for r in caplog.records][0].startswith("editor key: to=_Canvas key=0x4c text='l'")
    assert page.tools.tool == "Link"


def test_without_the_variable_nothing_is_logged(page, caplog):
    caplog.set_level(logging.INFO, logger=ek.__name__)
    _press(page.canvas, Qt.Key_M, "m")
    assert not [r for r in caplog.records if r.getMessage().startswith("editor key")]
    assert page.tools.tool == "Merge"


@pytest.mark.parametrize("value, on", [("1", True), ("true", True), ("ON", True), ("0", False), ("", False), ("no", False)])
def test_the_variable_is_read_as_a_switch(monkeypatch, value, on):
    monkeypatch.setenv(ek.KEY_DEBUG_ENV, value)
    assert ek.key_debug_enabled() is on
