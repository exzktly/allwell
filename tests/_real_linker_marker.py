"""Which test functions reach ``tests/_track_real.py``, and which of those lack ``@pytest.mark.real_linker``.

The slow lane's ``real-linker`` job selects ``-m real_linker``, so a test that asks the helper whether the linker is
usable and is not marked would never run there. This reads a test file's syntax tree and names such tests, whatever the
import form (``from tests import _track_real [as x]``, ``import tests._track_real [as x]``,
``from tests._track_real import f [as g]``), in a class as well as at module level, and through any function of the file
the test calls. Used by ``tests/test_the_real_linker_job_cannot_skip.py``; held by ``tests/test_guards_bite.py``.
"""
from __future__ import annotations

import ast

MODULE = "tests._track_real"
MARK = "real_linker"


def _dotted(node: ast.AST) -> str:
    parts = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if isinstance(node, ast.Name):
        parts.append(node.id)
        return ".".join(reversed(parts))
    return ""


def _bindings(tree: ast.Module) -> tuple[set[str], set[str]]:
    """``(module_names, function_names)``: dotted names that mean the helper module, and bare names that are its functions."""
    modules: set[str] = set()
    functions: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name == MODULE:
                    modules.add(alias.asname or MODULE)
        elif isinstance(node, ast.ImportFrom) and node.level == 0:
            for alias in node.names:
                if node.module == "tests" and alias.name == "_track_real":
                    modules.add(alias.asname or "_track_real")
                elif node.module == MODULE:
                    functions.add(alias.asname or alias.name)
    return modules, functions


def imports_helper(tree: ast.Module) -> bool:
    modules, functions = _bindings(tree)
    return bool(modules or functions)


def _is_mark(expr: ast.AST) -> bool:
    expr = expr.func if isinstance(expr, ast.Call) else expr
    return isinstance(expr, ast.Attribute) and expr.attr == MARK


def _marks_in(body: list[ast.stmt]) -> bool:
    for stmt in body:
        if isinstance(stmt, ast.Assign) and any(getattr(t, "id", "") == "pytestmark" for t in stmt.targets):
            value = stmt.value
            if _is_mark(value) or (isinstance(value, (ast.List, ast.Tuple)) and any(_is_mark(e) for e in value.elts)):
                return True
    return False


def unmarked_tests(tree: ast.Module) -> list[str]:
    """Names of test functions (module level or in a class) that reach the helper without the ``real_linker`` marker."""
    modules, helpers = _bindings(tree)
    if not (modules or helpers):
        return []
    entries: list[tuple[ast.FunctionDef, list[ast.AST]]] = []   # a function and its enclosing classes

    def collect(body, classes):
        for node in body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                entries.append((node, classes))
            elif isinstance(node, ast.ClassDef):
                collect(node.body, [*classes, node])
    collect(tree.body, [])
    by_name: dict[str, list[ast.FunctionDef]] = {}
    for fn, _ in entries:
        by_name.setdefault(fn.name, []).append(fn)

    def direct(fn) -> bool:
        for node in ast.walk(fn):
            if isinstance(node, ast.Name) and node.id in helpers:
                return True
            if isinstance(node, ast.Attribute):
                dotted = _dotted(node.value)
                if dotted and dotted in modules:
                    return True
        return False

    def callees(fn) -> set[str]:
        names = set()
        for node in ast.walk(fn):
            if isinstance(node, ast.Name):
                names.add(node.id)
            elif isinstance(node, ast.Attribute):
                names.add(node.attr)
        return names & by_name.keys()

    def reaches(fn, seen) -> bool:
        if id(fn) in seen:
            return False
        seen.add(id(fn))
        return direct(fn) or any(reaches(c, seen) for name in callees(fn) for c in by_name[name])

    found = []
    for fn, classes in entries:
        if not fn.name.startswith("test_") or not reaches(fn, set()):
            continue
        marked = (any(_is_mark(d) for d in fn.decorator_list) or _marks_in(tree.body)
                  or any(any(_is_mark(d) for d in c.decorator_list) or _marks_in(c.body) for c in classes))
        if not marked:
            found.append(fn.name)
    return sorted(found)
