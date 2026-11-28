"""Phone layout's touch sizes are the design tokens' sizes, not numbers of their own (design-language row D29).

``core/phone_layout.py`` states the touch sizes in phone points and ``ui/theme._touch_qss`` turns them into the
style sheet a phone gets. Before the redraw each was a literal that happened to equal a token (a gap of 8, a label
column of 112), so a token that moved left the phone where it was. Here a token is moved and the size is read back,
in a fresh interpreter for the constants (they are read when the module is first imported) and in this one for the
style sheet (read on every call).

The floor itself, ``TOUCH_MIN_PT``, is the only number: it is set by a thumb, not by the language, and every other size
is measured from it or from a spacing step.
"""

from __future__ import annotations

import ast
import json
import re
import subprocess
import sys

import pytest

from tests._repo_scan import REPO_ROOT, parse_source

#: Names whose value must be written from a token or from another of these, never as a number.
DERIVED = ("TOUCH_ROW_PT", "TOUCH_GAP_PT", "TOP_BAR_PT", "SCROLLBAR_PT", "SCROLL_HANDLE_PT", "SHEET_LABEL_PT")

_PROBE = """
import json
from ui.theme import Metrics, Spacing
Spacing.xs, Spacing.sm, Spacing.lg = 6, 10, 18
Metrics.form_label_w = 130
from core import phone_layout as p
print(json.dumps({n: getattr(p, n) for n in %r}))
""" % (("TOUCH_MIN_PT",) + DERIVED,)


def test_moving_a_token_moves_the_touch_size():
    out = subprocess.run([sys.executable, "-c", _PROBE], cwd=REPO_ROOT, capture_output=True, text=True, check=True,
                         env={"PYTHONPATH": str(REPO_ROOT), "QT_QPA_PLATFORM": "offscreen", "PATH": ""})
    got = json.loads(out.stdout.strip().splitlines()[-1])
    assert got == {
        "TOUCH_MIN_PT": 44,                # the thumb's floor: the one number that is not a token
        "TOUCH_ROW_PT": 44 + 6,            # one spacing step (xs) above the floor
        "TOUCH_GAP_PT": 10,                # the control gap (sm)
        "TOP_BAR_PT": 44 + 6 + 6,          # one more step
        "SCROLLBAR_PT": 18,                # the panel gutter (lg)
        "SCROLL_HANDLE_PT": 10,            # the control gap (sm)
        "SHEET_LABEL_PT": 130,             # the form's label column
    }


def test_the_style_sheet_reads_the_spacing_tokens_on_every_call(monkeypatch):
    from ui import theme

    base = theme._touch_qss(1.0)
    assert "QMenu::item {\n    padding: 12px 24px 12px 16px;\n    min-height: 24px;\n}" in base
    assert "QMenu::separator { height: 1px; margin: 4px 0px; }" in base
    assert "QCheckBox::indicator, QRadioButton::indicator {\n    width: 24px; height: 24px;" in base
    monkeypatch.setattr(theme.Spacing, "md", 16)
    monkeypatch.setattr(theme.Spacing, "xs", 8)
    moved = theme._touch_qss(1.0)
    assert "QMenu::item {\n    padding: 16px 24px 16px 16px;\n    min-height: 16px;\n}" in moved
    assert "QMenu::separator { height: 1px; margin: 8px 0px; }" in moved
    assert "QPushButton, QComboBox { padding-left: 16px; padding-right: 16px; }" in moved
    # A menu row is the touch row whatever the padding: the content is what takes up the rest.
    assert re.search(r"QMenu::item \{\s+padding: 16px \d+px 16px \d+px;\s+min-height: 16px;", moved)


def test_a_menu_item_is_a_touch_row_tall():
    """The padding the sheet gave a menu item left it 43 px at the Medium size, a pixel under the floor."""
    from PySide6.QtWidgets import QApplication, QMenu

    from core import phone_layout
    from ui import theme

    app = QApplication.instance() or QApplication([])
    menu = QMenu()
    menu.addAction("Export")
    menu.addAction("Rename")
    menu.setStyleSheet(theme._touch_qss(1.0))
    menu.ensurePolished()
    menu.show()
    try:
        assert menu.actionGeometry(menu.actions()[0]).height() >= phone_layout.TOUCH_ROW_PT, app
    finally:
        # Not deleteLater(): the lane's widget reaper deletes top-level widgets a test leaves, and a second
        # delete from here crashes the worker a few tests later.
        menu.close()


def _assigned_values(path) -> dict[str, ast.expr]:
    return {t.id: node.value for node in parse_source(path).body if isinstance(node, ast.Assign)
            for t in node.targets if isinstance(t, ast.Name)}


def test_the_derived_sizes_are_not_literals():
    values = _assigned_values(REPO_ROOT / "core" / "phone_layout.py")
    literal = [n for n in DERIVED if isinstance(values[n], ast.Constant)]
    assert not literal, f"core/phone_layout.py writes {literal} as numbers; derive them from ui.theme's tokens"
    assert isinstance(values["TOUCH_MIN_PT"], ast.Constant)


def _pt_literals(path, fn_name: str | None = None) -> list[str]:
    """Every ``pt(<nonzero number>)`` / ``self.pt(<nonzero number>)`` call in a file, or in one function of it."""
    tree = parse_source(path)
    if fn_name:
        tree = next(n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == fn_name)
    found = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call) or len(node.args) != 1:
            continue
        f = node.func
        name = f.id if isinstance(f, ast.Name) else f.attr if isinstance(f, ast.Attribute) else ""
        arg = node.args[0]
        if name == "pt" and isinstance(arg, ast.Constant) and isinstance(arg.value, (int, float)) and arg.value:
            found.append(f"{path.name}:{node.lineno} pt({arg.value})")
    return found


@pytest.mark.parametrize("path, fn", [(REPO_ROOT / "ui" / "theme.py", "_touch_qss"),
                                      (REPO_ROOT / "ui" / "phone_shell.py", None)])
def test_no_touch_length_is_written_as_a_number(path, fn):
    literals = _pt_literals(path, fn)
    assert not literals, ("a phone length is a spacing token or a touch size, scaled — never pt(<number>):\n  "
                          + "\n  ".join(literals))


def test_the_guard_sees_a_literal(tmp_path):
    src = tmp_path / "x.py"
    src.write_text("def _touch_qss(u):\n    def pt(n):\n        return n\n    return f'{pt(12)}'\n")
    assert _pt_literals(src, "_touch_qss") == ["x.py:4 pt(12)"]
