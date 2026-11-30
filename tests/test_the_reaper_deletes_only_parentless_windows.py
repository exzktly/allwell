"""The test harness's widget reaper deletes only the windows a test left that have no parent.

A combo box's popup list is a top-level ``QFrame`` parented to its combo. The reaper used to delete every new window
in turn, so it deleted the combo's window — freeing the popup — and then the popup's stale wrapper: a segfault that
took a worker down and left CI's fast lane hung at 99% until its cap (PR #1386, seen first in
``tests/test_phone_sheet_rebuilds_spec_controls.py``). Run in a subprocess, since the failure is a crash; the loop makes
it certain rather than likely, and the windows are handed over popup lists first, the order that crashes.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

pytest.importorskip("PySide6")

_REPO = Path(__file__).resolve().parent.parent

_SCRIPT = r"""
import sys
sys.path.insert(0, {repo!r})
sys.path.insert(0, {tests!r})
import shiboken6
from PySide6.QtWidgets import QApplication, QComboBox, QVBoxLayout, QWidget
import conftest

app = QApplication.instance() or QApplication([])
for _ in range(200):
    before = {{conftest._cpp_id(w) for w in app.topLevelWidgets()}}
    window = QWidget()
    QVBoxLayout(window)
    for _ in range(3):
        combo = QComboBox(window)
        combo.addItems(["a", "b"])
        combo.view()                      # makes the popup list: a window with a parent
        window.layout().addWidget(combo)
    window.show()
    # The popup lists first: deleting one of them and then its combo's window is the double delete. Qt's own order of
    # top-level windows decides it in a test run, so the order is fixed here.
    windows = app.topLevelWidgets()
    ordered = [w for w in windows if w.parentWidget() is not None] + [w for w in windows if w.parentWidget() is None]

    class _App:
        def topLevelWidgets(self):
            return ordered

    conftest.delete_new_windows(_App(), before)
    assert not shiboken6.isValid(window), "the test's window was left alive"

# A window whose parent outlives the test is still deleted: nothing else would.
keeper = QWidget()
keeper.show()
before = {{conftest._cpp_id(w) for w in app.topLevelWidgets()}}
from PySide6.QtWidgets import QDialog
dialog = QDialog(keeper)
dialog.show()
conftest.delete_new_windows(app, before)
assert not shiboken6.isValid(dialog), "a dialog parented to a window from before the test was left running"
assert shiboken6.isValid(keeper)
print("reaped")
"""


def test_a_combo_s_popup_list_is_not_deleted_after_its_window():
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen")
    script = _SCRIPT.format(repo=str(_REPO), tests=str(_REPO / "tests"))
    done = subprocess.run([sys.executable, "-c", script], env=env, capture_output=True, text=True, timeout=120)
    assert done.returncode == 0 and "reaped" in done.stdout, (
        f"the reaper crashed or failed (exit {done.returncode}): {done.stderr[-800:]}")
