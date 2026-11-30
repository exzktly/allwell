"""``widgets/multi_select.py`` and ``widgets/saved_selections_list.py`` stay bare widgets (tracker row G18, declined).

A spec for either would put app knowledge in ``widgets/``: the multi-select already offers ``bindingAdapter()`` and
``bindingSetOptions()``, which is all a spec needs of it (``ui.controls.build.adopt``, row R29), and the saved-selections
list holds no single value to bind: it is a list of entries edited by nine entry-level signals, each answered by its own
controller command, with a composing page of its own. What this file holds is the decision, so it cannot erode:

* neither module imports anything of the application (a pane, ``core``, ``services``, ``analyze``, ``ui.controls``);
* the multi-select's adapter does what ``adopt`` relies on;
* the saved-selections list has one consumer, the Groups tab, which wires its signals in one place.

Name the wrong implementation that still passes: a ``widgets/`` module that imported a pane lazily, inside a function, passes a
module-level import check, so the scan reads every import statement in the tree, whatever its depth.
"""

from __future__ import annotations

import ast

import pytest

from tests._repo_scan import REPO_ROOT, parse_source, parsed_sources, rel

APP = ("review", "analyze", "datasets", "core", "services", "pipeline", "domain", "startup", "ui.controls",
       "ui.help_topics", "process_microscopy", "allwell")


def _imports(tree: ast.AST) -> set[str]:
    found: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found |= {a.name for a in node.names}
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            found.add(node.module)
            found |= {f"{node.module}.{a.name}" for a in node.names}
    return found


@pytest.mark.parametrize("module", ["widgets/multi_select.py", "widgets/saved_selections_list.py"])
def test_the_widget_imports_nothing_of_the_application(module):
    imported = _imports(parse_source(REPO_ROOT / module))
    offenders = sorted(m for m in imported if any(m == a or m.startswith(a + ".") for a in APP))
    assert offenders == [], f"{module} knows the application: {offenders}"


def test_the_multi_select_button_offers_what_adopt_needs():
    from PySide6.QtWidgets import QApplication

    from ui.controls.spec import Option
    from widgets.multi_select import MultiSelectButton

    QApplication.instance() or QApplication([])
    button = MultiSelectButton(None, noun="metrics")
    button.bindingSetOptions([Option("a", "Area"), Option("p", "Perimeter"), Option("s", "Solidity")])
    get, set_, signal = button.bindingAdapter()
    seen = []
    signal.connect(lambda *_a: seen.append(get()))
    set_(["s", "a"])
    assert get() == ["a", "s"] and seen == [["a", "s"]]          # option order, one change signal
    button.bindingSetOptions([Option("a", "Area"), Option("p", "Perimeter")])
    assert get() == ["a"] and len(seen) == 1                      # a refill is not the user choosing


def test_the_saved_selections_list_is_built_by_the_groups_tab_alone():
    builders = []
    for path, tree in parsed_sources():
        name = rel(path)
        if name == "widgets/saved_selections_list.py":
            continue
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and getattr(node.func, "id", getattr(node.func, "attr", "")) == "SavedSelectionsList":
                builders.append(name)
    assert builders == ["review/features/home/groups/tab_view.py"], builders
    wired = parse_source(REPO_ROOT / "review/features/home/groups/selections_view.py")
    assert any(isinstance(n, ast.FunctionDef) and n.name == "wire_selections_list" for n in ast.walk(wired))
