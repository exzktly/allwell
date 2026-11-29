"""Dataset tools: the commands about the open dataset, in one named place.

Five commands used to be five unlabelled icons in the title bar's right-hand
cluster — copy analysis, reveal the dataset's folder, storage, reset view,
reset analysis — beside six others, and in phone layout they could not be
reached at all (the icons were hidden as fat-finger targets). They are one list
now, *Dataset tools*, reached from where the dataset is named: at the desk the
last group of the dataset menu at the head of the rail, in phone layout a
full-screen list behind ``⋯`` › *Dataset tools*.

A :class:`Tool` is a label, a sentence, the callable, and whether it is
**destructive**. In the phone's list a destructive tool asks first, in an
alert in the middle of the screen, and does nothing until it is confirmed —
which is the condition the resets returned to the phone on.

Pane-free: the window builds the list and hands it over.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QDialog, QLabel, QMessageBox, QPushButton, QVBoxLayout, QWidget

from ui import theme
from ui.controls import spec as k
from ui.controls.binding import Binder
from ui.controls.build import render_rows
from ui.controls.spec import ControlSpec, Placement
from ui.dialog_state import DialogState

#: The caption the group carries in the dataset menu and the list's title.
TITLE = "Dataset tools"


@dataclass(frozen=True)
class Tool:
    label: str
    about: str
    run: Callable[[], None]
    destructive: bool = False


def confirmed(parent: QWidget | None, tool: Tool) -> bool:
    """Ask before a destructive tool runs. ``True`` only on an explicit yes."""
    answer = QMessageBox.question(
        parent, tool.label.rstrip("…"),
        f"{tool.about}\n\nContinue?",
        QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
        QMessageBox.StandardButton.Cancel)
    return answer == QMessageBox.StandardButton.Yes


class _ToolRows:
    """The rows host: each tool's button with what it does under it."""

    def __init__(self, parent: QWidget, layout, abouts: list[str]) -> None:
        self._parent, self._layout, self._abouts = parent, layout, list(abouts)

    def add_row(self, _caption: str, *widgets: QWidget) -> QWidget:
        self._layout.addWidget(widgets[0])
        about = QLabel(self._abouts.pop(0), self._parent)
        about.setProperty("textRole", "help")
        about.setWordWrap(True)
        self._layout.addWidget(about)
        return widgets[0]


class DatasetToolsList(QDialog):
    """The tools as a list of buttons, each with what it does under it.

    A window of its own, which phone layout shows full screen
    (``ui/phone_window.py``). Choosing a tool closes the list first and runs
    the tool afterwards, so the tool's own dialog is never a window opened from
    this one."""

    def __init__(self, parent: QWidget | None, tools: list[Tool]) -> None:
        super().__init__(parent)
        self.setWindowTitle(TITLE)
        self.setObjectName("DatasetToolsList")
        lay = QVBoxLayout(self)
        s = theme.Spacing
        lay.setContentsMargins(s.lg, s.lg, s.lg, s.lg)
        lay.setSpacing(s.sm)
        self.state = DialogState().attach(self)
        self.binder = Binder(self.state)
        self._tools = {f"tool_{i}": tool for i, tool in enumerate(tools)}
        specs = [ControlSpec(id=tool_id, kind=k.ACTION, label=tool.label, place=Placement(k.DIALOG_BODY),
                             button=k.DESTRUCTIVE if tool.destructive else k.DEFAULT,
                             on_press=lambda s, t=tool: s.call("_choose", t))
                 for tool_id, tool in self._tools.items()]
        built = render_rows(_ToolRows(self, lay, [t.about for t in tools]), specs, self.binder)
        self.buttons: dict[str, QPushButton] = {t.label: built[i].widget for i, t in self._tools.items()}
        for button in self.buttons.values():
            button.setAutoDefault(False)        # a list of commands has no primary: Enter runs none of them
        self.binder.refresh()
        lay.addStretch(1)

    def _choose(self, tool: Tool) -> None:
        if tool.destructive and not confirmed(self, tool):
            return
        self.accept()
        QTimer.singleShot(0, tool.run)


def open_list(parent: QWidget | None, tools: list[Tool]) -> DatasetToolsList:
    """Show the list. Non-blocking: the caller's menu has already closed."""
    dialog = DatasetToolsList(parent, tools)
    dialog.setModal(True)
    dialog.show()
    return dialog
