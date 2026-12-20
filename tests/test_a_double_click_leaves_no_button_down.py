"""``tests._qt_input.double_click`` leaves the pointer as a real double click does, and no test calls the raw one.

``QTest.mouseDClick`` ends with the second press and no release; the window it clicked is then deleted by its test,
and the next window shown in the process gets no Enter event from a pointer move. That failed
``test_home_empty_state.py``'s hover test in every lane that ran ``test_heatmap_layout_panel.py`` before it.
"""
from __future__ import annotations

import ast
from pathlib import Path

from PySide6.QtCore import QPoint, Qt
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
    assert _a_later_window_sees_the_pointer_arrive(qtbot, double_click)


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
