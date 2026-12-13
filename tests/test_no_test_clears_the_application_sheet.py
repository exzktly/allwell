"""No test clears the application's style sheet with ``setStyleSheet("")``; it puts back the sheet it found.

**The crash.** The fast lane's second shard hung at 99 % until the job's cap because an xdist worker segfaulted
(``[gwN] node down: Not properly terminated``) in ``QApplication.setStyleSheet``, called from the autouse fixture of
``tests/test_tracking_editor_messages.py``. It reproduced on ``main`` with two files in one process, deterministically.
The native stack was ``QWidget::style()`` on a freed widget, reached from the style-sheet re-polish.

**The mechanism, measured in a ten-line script with no test code** (PySide6 6.7.3): set the application sheet, build a
widget (a ``QPushButton`` is enough), clear the sheet with ``setStyleSheet("")``, set the sheet again, delete the widget,
set the sheet once more. That last call crashes, every run. Clearing the sheet is the step that does it: replacing it with
a different non-empty sheet instead of ``""`` does not crash, and neither does leaving the clear out. Qt drops its
style-sheet caches when the last style-sheet style goes, and a widget re-polished by the sheet that follows is no longer
forgotten when it is deleted, so the next re-polish walks a freed widget.

It needs the sheet applied again while the widget lives. A test fixture's teardown runs before the widget reaper
(``conftest._reap_widgets_the_test_created``, set up first so torn down last), so every test that clears the sheet leaves
its widgets alive for whichever fixture restores a sheet next. ``tests/test_control_band_widget.py``'s module fixture
leaves the app sheet applied for the rest of the process, so ``before`` in ``test_tracking_editor_messages``'s fixture was
that sheet, and its 280 px test cleared it in its body: clear, then the fixture's restore, then the reaper's delete.

**The rule.** A test or fixture that applies the application sheet keeps what was there before
(``before = app.styleSheet()``) and puts that back, so a clear can only happen where there was nothing to clear, and a
set never follows a clear while a widget it styled is alive. This test finds every ``setStyleSheet("")`` on the
application in ``tests/`` and fails on it. (``widget.setStyleSheet("")`` on a single widget, which does not touch the
application's caches, is a different call and is not matched: only a receiver named for the application is.)
"""
from __future__ import annotations

import ast
from pathlib import Path

from tests._repo_scan import parse_source, parse_text

#: Names a test gives the QApplication: the ``qapp`` fixture, the shared ``styled_app``, and a local ``app``.
_APP_NAMES = frozenset({"qapp", "app", "styled_app", "application"})


def clears_of_the_application_sheet(tree: ast.AST) -> list[int]:
    """The line of every ``<app>.setStyleSheet("")`` or ``QApplication.instance().setStyleSheet("")`` in *tree*."""
    found = []
    for node in ast.walk(tree):
        if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "setStyleSheet"):
            continue
        if not (len(node.args) == 1 and isinstance(node.args[0], ast.Constant) and node.args[0].value == ""):
            continue
        receiver = node.func.value
        if isinstance(receiver, ast.Name) and receiver.id in _APP_NAMES:
            found.append(node.lineno)
        elif (isinstance(receiver, ast.Call) and isinstance(receiver.func, ast.Attribute)
              and receiver.func.attr == "instance"):
            found.append(node.lineno)
    return found


def test_no_test_clears_the_application_sheet():
    here = Path(__file__).parent
    offenders = []
    for path in sorted(here.glob("*.py")):
        if path == Path(__file__):
            continue
        offenders += [f"{path.name}:{line}" for line in clears_of_the_application_sheet(parse_source(path))]
    assert not offenders, (
        "these clear the application's style sheet, which crashes the next re-polish once the sheet is set again while a "
        "styled widget lives (see this file's docstring); keep `before = app.styleSheet()` and restore it:\n  "
        + "\n  ".join(offenders))


def test_the_scan_sees_each_way_of_writing_the_clear():
    """The guard bites: each spelling is found, a restore and a single widget's clear are not."""
    def lines(src):
        return clears_of_the_application_sheet(parse_text(src))

    assert lines('def f(qapp):\n    qapp.setStyleSheet("")\n') == [2]
    assert lines('def f():\n    app = QApplication.instance()\n    app.setStyleSheet("")\n') == [3]
    assert lines('def f():\n    QApplication.instance().setStyleSheet("")\n') == [2]
    assert lines('def f(styled_app):\n    styled_app.setStyleSheet("")\n') == [2]
    assert lines('def f(qapp, before):\n    qapp.setStyleSheet(before)\n') == []
    assert lines('def f(w):\n    w.setStyleSheet("")\n') == []
