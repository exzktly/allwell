"""Two or more buttons laid side by side go in one shared row, never in a box layout of a page's own.

A row of buttons laid into a ``QHBoxLayout`` by hand is a row that only its own author can change. When the rule for
rows changed — *stay on one line, and put what does not fit in a ⋯ menu* (``widgets.overflow_row.OverflowRow``) — it
reached each such row only by someone converting that row, and the pull request that made the change converted them
one at a time ("Twelve more action rows"). The shared row is ``OverflowRow``, built for spec buttons by
``ui.controls.build.render_action_row``, and for a foot row with one primary by ``ui.page_chrome.ActionRow`` /
``ui.dialog_chrome.footer``. A change to what rows of buttons do is then one edit.

The scan, per function: a name bound to ``QHBoxLayout(...)``, and the buttons ``addWidget`` puts in it. A button is a
call to a text-button factory (``ui.buttons.default`` / ``primary`` / ``quiet`` / ``destructive`` / ``button`` /
``mode_tool``, ``ui_helpers.btn_*``, or ``QPushButton`` / ``QToolButton`` given text), a name or attribute this function bound to
one, or what ``render_actions`` returned. An icon button (``ui.buttons.icon_button``) is not counted: a glyph has no
menu entry to become, and a list row's pencil and ✕ act on that row, not as a row of commands.

Read as rows: ``QHBoxLayout`` and ``QBoxLayout``, bound by an assignment or an annotated one, and filled by
``addWidget`` or ``insertWidget``. What it cannot see: a row built across two functions, a button arriving through a
helper of the page's own, a layout reached through ``widget.layout()``, or buttons made in a loop from text held in a
variable (``QPushButton(label)``) — a name alone cannot be told from a parent (``QPushButton(self)``). Name the wrong implementation that still passes — a page that builds its
buttons in one helper and lays them out in another — and that is the case to add to ``tests/test_guards_bite.py`` if
it ever ships.

An exemption is a row here with its reason, never an absence.
"""

from __future__ import annotations

import ast

from tests._repo_scan import parse_source, python_sources, rel

#: Calls that make a button with text — the ones that would be one item of a row.
_BUTTON_ATTRS = {"default", "primary", "quiet", "destructive", "button", "mode_tool",
                 "btn_primary", "btn_secondary", "btn_card", "btn_danger",
                 "make_action_menu_button", "make_popover_button"}
#: A box layout, spelled either way: ``QBoxLayout(QBoxLayout.LeftToRight)`` lays a row as ``QHBoxLayout`` does.
_ROW_LAYOUTS = {"QHBoxLayout", "QBoxLayout"}
#: The calls that lay a widget into a box layout.
_LAY = {"addWidget", "insertWidget"}
_BUTTON_NAMES = _BUTTON_ATTRS | {"QPushButton", "QToolButton"}
_SPEC_BUTTONS = {"render_actions"}

#: ``(file, function)`` -> why its row of buttons is laid out by hand.
EXEMPT: dict[tuple[str, str], str] = {
    ("review/features/home/labels/tab_view.py", "build_label_grid"):
        "Add prefix / Add suffix: the phone form (set_labels_phone_form) lays the pair under the sentence at equal "
        "width, stretching each; a row that moved one into a ⋯ menu would leave a single half-width button.",
    ("widgets/selection_footer.py", "__init__"):
        "All / None beside the count: SelectionFooter is itself the one shared widget every plate picker uses, so a "
        "change to this row is already one edit; two one-word commands in a rail never need a ⋯.",
    ("review/core/fold_change_pairing_view.py", "build_pairing_window"):
        "Set all to ▾ / Auto-pair ▾ each open a menu at their own bottom-left corner (mapToGlobal) on click; as a ⋯ "
        "entry the menu would open at a hidden button. They become a row once each carries its menu with setMenu.",
}


def _func_name(node) -> str | None:
    f = node.func if isinstance(node, ast.Call) else None
    if isinstance(f, ast.Attribute):
        return f.attr
    if isinstance(f, ast.Name):
        return f.id
    return None


def _is_button_call(node) -> bool:
    """A call that makes a button with text. ``QPushButton`` / ``QToolButton`` count only when given text: one made
    with a parent alone (``QToolButton(self)``) is a glyph of a compound control — a stepper's − and +, a chip's ✕.
    A button passed through ``touch_glyph.mark(…)``, which returns it, is the button it marks."""
    if isinstance(node, ast.Call) and _func_name(node) == "mark" and len(node.args) == 1:
        return _is_button_call(node.args[0])
    if not (isinstance(node, ast.Call) and _func_name(node) in _BUTTON_NAMES):
        return False
    if _func_name(node) in ("QPushButton", "QToolButton"):
        first = node.args[0] if node.args else next((kw.value for kw in node.keywords if kw.arg == "text"), None)
        if isinstance(first, ast.Constant):
            return isinstance(first.value, str) and bool(first.value.strip())
        return isinstance(first, ast.JoinedStr)
    return True


def _key(node) -> str | None:
    if isinstance(node, (ast.Name, ast.Attribute)):
        return ast.unparse(node)
    return None


def _rows_of_buttons(fn) -> list[tuple[str, int]]:
    """``(layout, buttons)`` for each ``QHBoxLayout`` in *fn* that receives two or more buttons."""
    rows: set[str] = set()
    buttons: set[str] = set()          # names / attributes bound to a button
    lists: set[str] = set()            # names bound to a list of spec buttons
    loop_buttons: set[str] = set()     # loop targets over a list of spec buttons
    for node in ast.walk(fn):
        if isinstance(node, ast.AnnAssign) and node.value is not None:      # ``lay: QHBoxLayout = QHBoxLayout()``
            node = ast.Assign(targets=[node.target], value=node.value)
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if _func_name(node.value) in _ROW_LAYOUTS and _key(target):
                    rows.add(_key(target))
                if _is_button_call(node.value) and _key(target):
                    buttons.add(_key(target))
                if _func_name(node.value) in _SPEC_BUTTONS or (
                        isinstance(node.value, ast.Call) and _func_name(node.value) == "register"
                        and node.value.args and _is_button_call(node.value.args[-1])):
                    if isinstance(target, ast.Tuple):
                        buttons.update(k for k in map(_key, target.elts) if k)
                    elif _key(target) and _func_name(node.value) in _SPEC_BUTTONS:
                        lists.add(_key(target))
                    elif _key(target):
                        buttons.add(_key(target))
        elif isinstance(node, ast.For):
            it = node.iter
            if (_func_name(it) in _SPEC_BUTTONS or _key(it) in lists) and _key(node.target):
                loop_buttons.add(_key(node.target))
    counts: dict[str, int] = {}
    for node in ast.walk(fn):
        if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in _LAY
                and node.args):
            continue
        row = _key(node.func.value)
        if row not in rows:
            continue
        arg = node.args[0] if node.func.attr == "addWidget" else (node.args[1] if len(node.args) > 1 else None)
        if arg is None:
            continue
        if _is_button_call(arg) or _key(arg) in buttons:
            counts[row] = counts.get(row, 0) + 1
        elif _key(arg) in loop_buttons:
            counts[row] = counts.get(row, 0) + 2         # a loop lays every spec button of a list
    return [(row, n) for row, n in counts.items() if n >= 2]


def _violations() -> dict[tuple[str, str], str]:
    found = {}
    for path in python_sources():
        name = rel(path)
        if name.startswith("tests/"):
            continue
        tree = parse_source(path)
        for fn in ast.walk(tree):
            if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            for row, n in _rows_of_buttons(fn):
                found[(name, fn.name)] = f"{name}:{fn.lineno} {fn.name}: {n} buttons laid into {row}"
    return found


def test_no_row_of_buttons_is_laid_out_by_hand():
    found = {key: text for key, text in _violations().items() if key not in EXEMPT}
    assert not found, (
        "Rows of buttons laid into a QHBoxLayout by hand — use ui.controls.build.render_action_row for spec "
        "buttons, widgets.overflow_row.OverflowRow for others, or ui.page_chrome.ActionRow for a foot with a primary "
        "(or add an exemption with its reason):\n  " + "\n  ".join(sorted(found.values())))


def test_every_exemption_still_describes_a_row():
    """An exemption whose row was converted, or whose function moved, is a stale entry: it would exempt the next row
    written there without anyone deciding to."""
    live = set(_violations())
    stale = [f"{f}::{fn}" for f, fn in EXEMPT if (f, fn) not in live]
    assert not stale, "exemptions that no longer describe a hand-laid row of buttons: " + ", ".join(stale)
