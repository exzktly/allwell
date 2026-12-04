"""The inputs a pane builds by hand, rather than from a control spec, only move down.

A control written as a ``ui.controls`` spec is rendered by the one builder and kept on its page's state by the one
binder, so a change to how a kind of input looks, sizes itself, behaves on a phone or reports why it is disabled is
an edit in one place. An input a pane constructs itself (``QComboBox(parent)``) takes none of that, and each such
change is a sweep that has to find it. Some are right to be hand-built: rows a user adds and removes, a dialog with
no page state behind it, a table's cell editors. The point is that their number is known and does not grow.

This ratchet counts, per pane file and per kind, the constructions of an input widget: a Qt input class, or any class
in ``widgets/``, ``ui/`` or a pane that derives from one (the app's ``SpinBox``, ``ValueCombo``, ``ToggleSwitch`` …),
counted as the kind it derives from. A file may hold no more of a kind than its budget; a new file starts at zero; and a budget above what
its file holds fails until it is lowered, so a conversion is locked in by the commit that makes it.
"""

from __future__ import annotations

import ast
from collections import Counter

from tests import _repo_scan
from tests._repo_scan import parse_source, python_sources, rel

#: The panes: the packages that build pages. ``ui/`` and ``widgets/`` are where the builders and the shared input
#: widgets themselves live, so they construct these by design.
PANE_ROOTS = ("review", "analyze", "datasets")

#: The input kinds a ``ui.controls`` spec can render, plus the spin boxes, which ``widgets.spin_box`` wraps.
KINDS = frozenset({"QComboBox", "QLineEdit", "QCheckBox", "QRadioButton", "QSpinBox", "QDoubleSpinBox"})


def _name(node) -> str | None:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return node.attr
    return None


def _derived_kinds(roots=("widgets", "ui") + PANE_ROOTS) -> dict[str, str]:
    """``{class name: the input kind it derives from}`` for every class under *roots* that subclasses one, however
    many steps down (``widgets.spin_box.DoubleSpinBox``, ``widgets.value_combo.ValueCombo``): the app builds most of
    its inputs from these, so a count of the Qt names alone measured none of its spin boxes."""
    bases: dict[str, list[str]] = {}
    # The whole tree, through the module rather than the name imported above: the classes a pane may build from are
    # the tree's, whichever files the count itself is pointed at (the bite cases point it at one).
    for path in _repo_scan.python_sources(roots=roots, include_root_modules=False):
        for node in ast.walk(parse_source(path)):
            if isinstance(node, ast.ClassDef):
                bases.setdefault(node.name, []).extend(n for n in map(_name, node.bases) if n)
    kinds = {kind: kind for kind in KINDS}
    changed = True
    while changed:
        changed = False
        for cls, names in bases.items():
            if cls in kinds:
                continue
            kind = next((kinds[n] for n in names if n in kinds), None)
            if kind is not None:
                kinds[cls] = kind
                changed = True
    return kinds


def hand_built(tree: ast.Module, kinds: dict[str, str] | None = None) -> Counter:
    """``{kind: count}`` of *tree*'s constructions of an input: a call of one of :data:`KINDS` or of a class derived
    from one (*kinds*, from :func:`_derived_kinds`), counted as the kind it derives from. A name imported under an
    alias (``import QComboBox as Combo``) is read as the name it stands for."""
    kinds = kinds if kinds is not None else {kind: kind for kind in KINDS}
    aliases = {a.asname: a.name for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)
               for a in node.names if a.asname}
    kinds = dict(kinds)
    for node in ast.walk(tree):                 # and the file's own subclasses, in the order they are defined
        if isinstance(node, ast.ClassDef):
            kind = next((kinds[aliases.get(n, n)] for n in map(_name, node.bases) if aliases.get(n, n) in kinds), None)
            if kind is not None:
                kinds[node.name] = kind
    found: Counter = Counter()
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            name = _name(node.func)
            kind = kinds.get(aliases.get(name, name))
            if kind is not None:
                found[kind] += 1
    return found


def counts() -> dict[str, dict[str, int]]:
    """``{file: {kind: count}}`` over the panes, files and kinds with none left out."""
    kinds = _derived_kinds()
    out = {}
    for path in python_sources(roots=PANE_ROOTS, include_root_modules=False):
        found = hand_built(parse_source(path), kinds)
        if found:
            out[rel(path)] = dict(sorted(found.items()))
    return out


#: Each pane file's hand-built inputs today, by kind. Only ever lowered.
BUDGET: dict[str, dict[str, int]] = {
    "analyze/bg_map.py": {"QRadioButton": 1},
    "analyze/channel_rows.py": {"QCheckBox": 2, "QComboBox": 1},
    "analyze/form.py": {"QLineEdit": 1},
    "analyze/form_chrome.py": {"QLineEdit": 1},
    "analyze/nanowell_preview.py": {"QCheckBox": 1, "QComboBox": 3},
    "analyze/qc_section.py": {"QComboBox": 2},
    "analyze/remote_dialog.py": {"QCheckBox": 2, "QComboBox": 2, "QLineEdit": 11, "QSpinBox": 4},
    "analyze/run_footer.py": {"QComboBox": 1},
    "analyze/seg_params.py": {"QComboBox": 3},
    "analyze/well_scope.py": {"QComboBox": 1},
    "datasets/concatenate/view.py": {"QRadioButton": 2},
    "datasets/core/channel_roles_row.py": {"QComboBox": 1},
    "datasets/core/log_panel.py": {"QCheckBox": 1},
    "datasets/czi_import/view.py": {"QCheckBox": 1},
    "datasets/subset/view.py": {"QCheckBox": 1},
    "review/core/fold_change_pairing_view.py": {"QComboBox": 1},
    "review/core/fold_change_variable_pairing_view.py": {"QCheckBox": 1, "QComboBox": 2},
    "review/core/saved_selections.py": {"QLineEdit": 1},
    "review/core/split_view.py": {"QComboBox": 1},
    "review/features/barplot/ratio_baseline_view.py": {"QCheckBox": 1},
    "review/features/barplot/tab_view.py": {"QComboBox": 3},
    "review/features/batch_export/base_panel.py": {"QLineEdit": 1},
    "review/features/batch_export/variable_select_panel.py": {"QComboBox": 2},
    "review/features/distribution/tab_view.py": {"QComboBox": 1},
    "review/features/export/_order_lists_view.py": {"QLineEdit": 1},
    "review/features/export/properties_view.py": {"QComboBox": 3},
    "review/features/heatmap/tab_view.py": {"QComboBox": 1},
    "review/features/home/cell_gating/controller.py": {"QLineEdit": 3},
    "review/features/home/cell_gating/saved_cells_view.py": {"QComboBox": 1, "QLineEdit": 1},
    "review/features/home/cell_gating/tab_view.py": {"QRadioButton": 1},
    "review/features/home/labels/tab_view.py": {"QLineEdit": 1},
    "review/features/home/ratios/tab_view.py": {"QComboBox": 2, "QDoubleSpinBox": 1, "QLineEdit": 1},
    "review/features/home/variables/editor_view.py": {"QLineEdit": 1},
    "review/features/home/variables/plate_view.py": {"QComboBox": 2, "QSpinBox": 1},
    "review/features/image_browser/cell_browser/criteria_view.py": {"QComboBox": 2, "QLineEdit": 2},
    "review/features/image_browser/cell_browser/sort_view.py": {"QComboBox": 1},
    "review/features/image_browser/cell_browser/tab_view.py": {"QCheckBox": 1},
    "review/features/image_browser/image_table/builder_view.py": {"QCheckBox": 3, "QComboBox": 3, "QLineEdit": 1},
    "review/features/image_browser/image_table/tab_view.py": {"QComboBox": 1},
    "review/features/image_browser/playground/nanowell_view.py": {"QLineEdit": 1},
    "review/features/image_browser/playground/tab_view.py": {"QComboBox": 1},
    "review/features/lineplot/tab_view.py": {"QComboBox": 2},
    "review/features/nanowell/sections_panel.py": {"QComboBox": 1},
    "review/features/nanowell/subset_view.py": {"QComboBox": 4, "QDoubleSpinBox": 2},
    "review/features/nanowell/window_view.py": {"QCheckBox": 1, "QComboBox": 1, "QLineEdit": 2},
    "review/features/preview/panel_view.py": {"QComboBox": 1},
    "review/features/qc/nanowell_focus_view.py": {"QCheckBox": 1, "QSpinBox": 1},
    "review/features/qc/size_class_view.py": {"QLineEdit": 3},
    "review/features/scatter/cell_viewer_view.py": {"QComboBox": 2, "QLineEdit": 2},
    "review/features/scatter/cells_tab_view.py": {"QComboBox": 1},
}


def test_no_pane_file_hand_builds_more_inputs_than_its_budget():
    over = []
    for path, kinds in counts().items():
        for kind, n in kinds.items():
            allowed = BUDGET.get(path, {}).get(kind, 0)
            if n > allowed:
                over.append(f"  {path}: {kind} {n} > {allowed}")
    assert not over, (
        "These files construct more input widgets than their budget. Write the control as a ui.controls spec, "
        "rendered by the page's builder and bound by its binder (ARCHITECTURE §8, The control specs):\n"
        + "\n".join(sorted(over)))


def test_every_budget_is_the_count_the_tree_holds():
    """A budget above the count would let a hand-built input back in unnoticed: lower it to what the file holds."""
    found = counts()
    slack = []
    for path, kinds in BUDGET.items():
        for kind, allowed in kinds.items():
            n = found.get(path, {}).get(kind, 0)
            if allowed > n:
                slack.append(f"  {path}: {kind} {allowed} -> {n}")
    assert not slack, "These budgets are above what their file now holds. Lower each to the count:\n" + "\n".join(
        sorted(slack))
