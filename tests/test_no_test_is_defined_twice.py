"""No test name is defined twice in one scope of a test file.

The second definition replaces the first, which then never runs, and nothing says so.
"""

from __future__ import annotations

import ast
from collections import Counter

from tests._repo_scan import REPO_ROOT, parse_source


def _twice(tree: ast.Module) -> list[str]:
    """The test functions and test classes that a later definition in the same module or class body replaces."""
    found = []
    for scope in [tree, *(n for n in ast.walk(tree) if isinstance(n, ast.ClassDef))]:
        names = Counter(n.name for n in scope.body
                        if isinstance(n, ast.FunctionDef | ast.AsyncFunctionDef) and n.name.startswith("test_")
                        or isinstance(n, ast.ClassDef) and n.name.startswith("Test"))
        found += [f"{getattr(scope, 'name', '<module>')}: {name}" for name, count in names.items() if count > 1]
    return found


def test_no_test_file_defines_a_test_twice():
    paths = sorted((REPO_ROOT / "tests").rglob("*.py"))
    assert len(paths) > 400, "the scan no longer finds the tests"
    found = [f"{path.relative_to(REPO_ROOT).as_posix()} {twice}" for path in paths for twice in _twice(parse_source(path))]
    assert found == [], "a later definition replaces the earlier one, which never runs:\n" + "\n".join(found)


def test_the_check_bites():
    source = """
def test_a(): pass
def test_a(x): pass
def helper(): pass
def helper(): pass
class TestB:
    def test_c(self): pass
    async def test_c(self): pass
class TestD:
    def test_c(self): pass
class TestD:
    pass
"""
    assert _twice(ast.parse(source)) == ["<module>: test_a", "<module>: TestD", "TestB: test_c"]
