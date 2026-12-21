"""A file's module-scoped fixture that shows a window and never closes it does not leave it visible for the next file.

The per-test reaper keeps every window that existed when its test began, which includes a module fixture's, so only the
file-level fixture in ``conftest.py`` can take such a window off the screen. Left visible, it sat under the cursor for the
rest of the worker's files, and ``test_a_double_click_leaves_no_button_down.py`` (a later file's first window gets an
Enter event from a pointer move) failed in whole-lane runs while passing alone.
"""
from __future__ import annotations

from PySide6.QtWidgets import QWidget

from tests import conftest


def _shown(qtbot) -> QWidget:
    w = QWidget()
    qtbot.addWidget(w)
    w.show()
    qtbot.waitExposed(w)
    return w


def test_a_window_shown_since_the_file_began_is_hidden_at_its_end(qtbot):
    before = conftest._visible_window_addresses()
    leaked = _shown(qtbot)
    assert conftest._hide_windows_this_file_left_visible(before) == ["QWidget"]
    assert not leaked.isVisible()


def test_a_window_visible_when_the_file_began_is_left_alone(qtbot):
    kept = _shown(qtbot)
    before = conftest._visible_window_addresses()
    assert conftest._hide_windows_this_file_left_visible(before) == []
    assert kept.isVisible()


def test_a_child_window_is_not_hidden_behind_its_parent(qtbot):
    parent = _shown(qtbot)
    before = conftest._visible_window_addresses()
    from PySide6.QtCore import Qt
    child = QWidget(parent, Qt.Window)
    child.show()
    qtbot.waitExposed(child)
    assert conftest._hide_windows_this_file_left_visible(before) == []
    assert child.isVisible()
