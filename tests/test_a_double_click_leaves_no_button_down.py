"""``tests._qt_input.double_click`` leaves the pointer as a real double click does, and no test calls the raw one.

``QTest.mouseDClick`` ends with the second press and no release; the window it clicked is then deleted by its test,
and the next window shown in the process gets no Enter event from a pointer move. That failed
``test_home_empty_state.py``'s hover test in every lane that ran ``test_heatmap_layout_panel.py`` before it.
"""
from __future__ import annotations

import ast
from pathlib import Path

from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QCursor, QGuiApplication
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QPushButton, QWidget

from tests._qt_input import double_click
from tests._repo_scan import parse_source


class _Hover(QWidget):
    def __init__(self):
        super().__init__()
        self.entered = 0
        self.button = QPushButton("x", self)
        self.button.move(50, 50)
        self.resize(300, 300)

    def enterEvent(self, event):
        self.entered += 1


def _pointer_state() -> str:
    """What Qt's process-wide pointer state is right now, for a failure message that names what an earlier test left.

    Read only, never reset: resetting at the start of the test would hide the leak this file exists to catch.
    """
    popup, grabber = QApplication.activePopupWidget(), QWidget.mouseGrabber()
    visible = [type(w).__name__ for w in QApplication.topLevelWidgets() if w.isVisible()]
    return (f"buttons held={QGuiApplication.mouseButtons()}, cursor at {QCursor.pos()}, open popup={popup}, "
            f"mouse grabber={grabber}, visible top-level windows={visible}")


def _a_later_window_sees_the_pointer_arrive(qtbot, click) -> bool:
    first = _Hover()
    qtbot.addWidget(first)
    first.show()
    qtbot.waitExposed(first)
    click(first.button, Qt.LeftButton, Qt.NoModifier, QPoint(5, 5))
    first.close()
    first.deleteLater()
    QApplication.processEvents()
    second = _Hover()
    qtbot.addWidget(second)
    second.show()
    qtbot.waitExposed(second)
    try:
        QTest.mouseMove(second, QPoint(1, 1))
        QTest.mouseMove(second.button, QPoint(5, 5))
        return second.entered > 0 and second.button.underMouse()
    finally:
        # The raw call leaves its second press held; release it, after the reading, so the next test in this worker
        # does not inherit a pointer with a button down (that failed test_home_empty_state's hover test).
        QTest.mouseRelease(second.button, Qt.LeftButton, Qt.NoModifier, QPoint(5, 5))


def test_a_window_shown_after_a_double_click_still_sees_the_pointer_arrive(qtbot):
    before = _pointer_state()
    assert _a_later_window_sees_the_pointer_arrive(qtbot, double_click), f"pointer state on entry: {before}"


def test_the_raw_double_click_is_the_one_that_does_not(qtbot):
    """The measured fault itself: if Qt ever fixes it, this fails and the helper's release can go."""
    assert not _a_later_window_sees_the_pointer_arrive(qtbot, QTest.mouseDClick)


def raw_double_clicks(tree: ast.AST) -> list[int]:
    """Line numbers where *tree* reaches ``mouseDClick`` by any spelling this guard can read.

    Caught: the attribute (``QTest.mouseDClick``, an alias ``T.mouseDClick``, ``qtbot.mouseDClick``), a string-constant
    ``getattr(x, "mouseDClick")`` and ``from PySide6.QtTest import mouseDClick`` style imports of the name.
    Not caught: a name built at run time (``getattr(QTest, prefix + "DClick")``) -- no syntax tree can read that.
    """
    lines = []
    for n in ast.walk(tree):
        if isinstance(n, ast.Attribute) and n.attr == "mouseDClick":
            lines.append(n.lineno)
        elif (isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id in {"getattr", "hasattr"}
              and len(n.args) >= 2 and isinstance(n.args[1], ast.Constant) and n.args[1].value == "mouseDClick"):
            lines.append(n.lineno)
        elif isinstance(n, ast.ImportFrom) and any(a.name == "mouseDClick" for a in n.names):
            lines.append(n.lineno)
    return lines


def unreleased_presses(tree: ast.AST) -> list[tuple[str, int]]:
    """``(function name, line)`` of each function in *tree* that calls ``mousePress`` more often than ``mouseRelease``.

    Qt's process-wide button state is set by ``QTest.mousePress`` / ``qtbot.mousePress`` and cleared only by a
    ``mouseRelease`` (a ``mouseClick`` does both). A test that presses and, because an assertion raised in between,
    never releases leaves a button down for every later test in the worker -- the failure that
    ``test_a_window_shown_after_a_double_click_still_sees_the_pointer_arrive`` reports.

    Decidable: the count of the two attribute names (any receiver, so ``QTest``, an alias and ``qtbot`` all count) inside
    one function body, nested functions counted with their own. Not decidable here, and not claimed: whether the release
    sits in a ``finally`` (a release after an assert still counts as paired, and an assert that raises first skips it),
    a press or release reached through a helper in another function, and events built by hand with ``QMouseEvent`` and
    sent straight to a widget (those never reach Qt's button state, so they leak nothing).
    """
    found = []
    for fn in ast.walk(tree):
        if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        own, stack = [], list(fn.body)
        while stack:
            n = stack.pop()
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
                continue
            own.append(n)
            stack.extend(ast.iter_child_nodes(n))
        attrs = [n for n in own if isinstance(n, ast.Attribute)]
        presses = [n.lineno for n in attrs if n.attr == "mousePress"]
        releases = [n for n in attrs if n.attr == "mouseRelease"]
        if len(presses) > len(releases):
            found.append((fn.name, presses[0]))
    return found


def test_no_test_presses_a_button_it_does_not_release():
    here = Path(__file__).parent
    offenders = []
    for path in sorted(here.glob("*.py")):
        if path.name == Path(__file__).name:
            continue
        offenders += [f"{path.name}:{ln} ({name})" for name, ln in unreleased_presses(parse_source(path))]
    assert offenders == [], f"a press with no release in the same function leaves a button down: {offenders}"


def test_no_test_calls_the_raw_double_click():
    # Every test module sits directly in tests/ (tests/fixtures, perf and visual hold data and benchmarks, and
    # tests/_repo_scan's surface is application packages, which excludes tests/ altogether), so this globs tests/*.py.
    here = Path(__file__).parent
    offenders = []
    for path in sorted(here.glob("*.py")):
        if path.name in {Path(__file__).name, "_qt_input.py"}:
            continue
        offenders += [f"{path.name}:{ln}" for ln in raw_double_clicks(parse_source(path))]
    assert offenders == [], f"use tests._qt_input.double_click, which ends with the release: {offenders}"
