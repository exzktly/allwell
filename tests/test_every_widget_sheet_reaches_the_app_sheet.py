"""Every reusable widget that writes its rules as a ``qss()`` has them carried in the application sheet.

``ui/component_qss.WIDGET_SHEETS`` is a hand-written list of the widget modules whose ``qss()`` the application
sheet includes, and ``ui/theme.qss`` calls two more itself (the notice and the status chip). A widget module given a
``qss()`` and left off both loses its rules silently: nothing raises, the widget simply draws unstyled (review row
D5).
"""

from __future__ import annotations

import ast

from tests._repo_scan import REPO_ROOT, parse_source


def _modules_with_a_sheet() -> set[str]:
    found = set()
    for path in sorted((REPO_ROOT / "widgets").glob("*.py")):
        if any(isinstance(n, ast.FunctionDef) and n.name == "qss" for n in parse_source(path).body):
            found.add(f"widgets.{path.stem}")
    return found


def _imported_by_the_theme() -> set[str]:
    """The ``widgets`` modules ``ui/theme.py`` imports — the ones whose ``qss()`` it calls itself."""
    found = set()
    for node in ast.walk(parse_source(REPO_ROOT / "ui" / "theme.py")):
        if isinstance(node, ast.ImportFrom) and node.module == "widgets":
            found.update(f"widgets.{a.name}" for a in node.names)
    return found


def test_every_widget_sheet_is_included():
    from ui.component_qss import WIDGET_SHEETS

    have = _modules_with_a_sheet()
    assert len(have) > 10, "found almost no widget sheets, so this measures nothing"
    left_out = sorted(have - set(WIDGET_SHEETS) - _imported_by_the_theme())
    assert not left_out, f"a widget's qss() the application sheet never includes (add it to WIDGET_SHEETS): {left_out}"


def test_the_roster_names_only_widgets_with_a_sheet():
    from ui.component_qss import WIDGET_SHEETS

    stale = sorted(set(WIDGET_SHEETS) - _modules_with_a_sheet())
    assert not stale, f"WIDGET_SHEETS names modules with no qss(): {stale}"
