"""No application code takes a Python wrapper of a combo's model item (``model().item(…)``).

A ``QStandardItem`` is no QObject, so the binding is never told when Qt frees it — a combo frees every item on each
``clear()`` and refill. The wrapper Python still holds then answers for whatever Qt allocates at that address next: CI
saw ``TypeError: QWidget.event called with wrong argument types: QWidget.event(QStandardItem)`` raised from
``ControlBand.event`` on PR #1386, after the choice adapter greyed an option through ``model().item(row)``. The same
shape had been suspected before (``review/core/ui_helpers.py``, #1385 review row G8). Read and write an item's data and flags
through the combo instead — ``setItemData(row, flags, Qt.UserRole - 1)`` greys it — or through a ``QModelIndex``.

CLAUDE.md §7.10 #7 is the same rule for ``QLayoutItem``.
"""

from __future__ import annotations

import ast

from tests._repo_scan import parsed_sources, rel


def item_wrapper_calls(tree: ast.AST) -> list[int]:
    """Lines of every ``<expr>.model().item(…)`` / ``<expr>.model().itemFromIndex(…)`` call in *tree*."""
    found = []
    for node in ast.walk(tree):
        if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                and node.func.attr in ("item", "itemFromIndex")
                and isinstance(node.func.value, ast.Call)
                and isinstance(node.func.value.func, ast.Attribute)
                and node.func.value.func.attr == "model"):
            found.append(node.lineno)
    return found


def test_no_code_wraps_a_combo_s_model_item():
    sites = [f"{rel(path)}:{line}" for path, tree in parsed_sources() for line in item_wrapper_calls(tree)]
    assert not sites, ("a QStandardItem wrapper outlives its item and comes back as another object "
                       f"(write through setItemData or a QModelIndex): {sites}")


def test_the_guard_bites():
    bad = ast.parse("def f(w, row):\n    w.model().item(row).setEnabled(False)\n")
    also = ast.parse("def f(c, i):\n    it = c.model().itemFromIndex(i)\n")
    good = ast.parse("def f(w, row):\n    w.setItemData(row, 0, 255)\n    w.model().index(row, 0)\n")
    assert item_wrapper_calls(bad) == [2] and item_wrapper_calls(also) == [2] and item_wrapper_calls(good) == []
