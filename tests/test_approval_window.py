"""The window an AI agent's request is approved in (``ui/approval_window.py``), where the agent's own app shows no forms.

Wrong implementations these reject: a window a key pressed for something else approves, one whose *Approve* takes a click at the moment it
appears, and one that says yes when it is closed or when nobody could see it.
"""

from __future__ import annotations

import io
import os
import subprocess
import sys

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtWidgets import QDialog  # noqa: E402

from tests._repo_scan import REPO_ROOT  # noqa: E402
from ui import approval_window as A  # noqa: E402


@pytest.fixture
def window(qtbot):
    it = A.ApprovalWindow("Run All-Well's analysis?\nRuns on: hpc.", "Yes, run this analysis")
    qtbot.addWidget(it)
    it.show()
    return it


def test_it_shows_the_question_and_only_a_click_approves(window, qtbot):
    assert window.question.toPlainText() == "Run All-Well's analysis?\nRuns on: hpc." and window.question.isReadOnly()
    assert not window.approve.isEnabled(), "off at first"
    qtbot.waitUntil(window.approve.isEnabled, timeout=3000)
    for key in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space):
        for widget in (window.question, window):
            qtbot.keyClick(widget, key)
    assert window.isVisible() and window.result() == 0
    window.approve.click()
    assert window.result() == QDialog.DialogCode.Accepted


@pytest.mark.parametrize("way", ["cancel", "escape", "close"])
def test_every_other_way_out_is_a_no(window, qtbot, way):
    qtbot.waitUntil(window.approve.isEnabled, timeout=3000)
    {"cancel": window.cancel.click, "escape": lambda: qtbot.keyClick(window, Qt.Key.Key_Escape), "close": window.close}[way]()
    assert not window.isVisible() and window.result() == QDialog.DialogCode.Rejected


def test_without_a_screen_nothing_is_answered():
    replies = io.StringIO()
    assert A.ask(io.StringIO('{"text": "t", "yes": "y"}\n'), replies) != 0 and replies.getvalue() == ""


def test_the_worker_s_command_with_the_flag_is_the_window_and_not_the_worker():
    done = subprocess.run([sys.executable, str(REPO_ROOT / "allwell_agent.py"), "--ask-the-person"], input=b"{}\n", capture_output=True,
                          timeout=60, env={**os.environ, "QT_QPA_PLATFORM": "offscreen"})
    assert done.returncode == 3 and done.stdout == b""
