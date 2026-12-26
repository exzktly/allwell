"""The window that asks the person to approve what an AI agent wants to start, when the agent's own app cannot ask them.

``agent/mcp_server/approval_windows.py`` starts it as a process of its own (``python allwell_agent.py --ask-the-person``; the packaged app:
``AllWell --run-agent-worker --ask-the-person``), sends one JSON line with the question, and reads one word back: ``yes`` or ``no``.
Any other end, a computer without a screen among them, prints nothing.

It opens over whatever the person is doing, so nothing typed can answer it: *Approve* is no default button, takes no focus from the
keyboard, and is off for the first moment. Closing the window or pressing Escape is a no.
"""

from __future__ import annotations

import json
import os
import sys
import threading

from PySide6.QtCore import QObject, Qt, QTimer, Signal
from PySide6.QtWidgets import QApplication, QDialog, QPlainTextEdit, QWidget

from ui import buttons, dialog_chrome, text_roles

#: How long *Approve* stays off, so that a click meant for what was there a moment ago does not land on it.
NOT_YET_MS = 1000


class ApprovalWindow(QDialog):
    def __init__(self, text: str, yes: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("All-Well: approve this?")
        self.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, True)
        column = dialog_chrome.frame(self, "Approve this?")
        column.addWidget(text_roles.help_text(
            "The AI agent connected to All-Well asks to do this. Nothing starts unless you press Approve.", self))
        self.question = QPlainTextEdit(text, self)
        self.question.setReadOnly(True)
        column.addWidget(self.question, 1)
        if yes:
            column.addWidget(text_roles.help_text(f"Approve means: {yes}.", self))
        self.approve = buttons.default("Approve", self)
        self.cancel = buttons.default("Cancel", self)
        for button in (self.approve, self.cancel):
            button.setAutoDefault(False)
            button.setDefault(False)
        self.approve.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.approve.setEnabled(False)
        self.approve.clicked.connect(self.accept)
        self.cancel.clicked.connect(self.reject)
        column.addWidget(dialog_chrome.footer(self, None, self.approve, self.cancel))
        QTimer.singleShot(NOT_YET_MS, self.approve, lambda: self.approve.setEnabled(True))
        dialog_chrome.size_within_screen(self, 620, 520)
        self.question.setFocus()


class _Gone(QObject):
    """Told when the server that asked has ended."""

    happened = Signal()


def _has_a_screen() -> bool:
    if os.environ.get("QT_QPA_PLATFORM", "").startswith(("offscreen", "minimal")):
        return False
    return not sys.platform.startswith("linux") or bool(os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"))


def ask(requests, replies) -> int:
    """Read the question from *requests*, show it, and write the answer to *replies*."""
    if not _has_a_screen():
        return 3
    question = json.loads(requests.readline())
    app = QApplication.instance() or QApplication([])
    from startup.app_fonts import register_qt_fonts
    from ui import theme
    from ui.palette_setting import apply_startup_palette

    register_qt_fonts()
    apply_startup_palette()
    app.setStyleSheet(theme.qss())
    window, gone = ApprovalWindow(question["text"], question["yes"]), _Gone()
    gone.happened.connect(window.reject)

    def watch() -> None:
        requests.read()                 # returns when the server closes its end, or is gone
        gone.happened.emit()

    threading.Thread(target=watch, daemon=True, name="aw-approval-server-gone").start()
    window.show()
    window.raise_()
    window.activateWindow()
    replies.write("yes\n" if window.exec() == QDialog.DialogCode.Accepted else "no\n")
    replies.flush()
    return 0
