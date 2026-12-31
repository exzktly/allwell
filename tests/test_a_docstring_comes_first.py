"""A docstring is the first statement of its function or class, or it is not a docstring.

A statement written above it (``app = ctx.window``, a signal declaration) leaves the string as a plain expression:
``help()``, ``__doc__`` and an editor's hover show nothing, and nothing at run time says so. Every function and class is
read, nested ones and methods included. Module docstrings are not read, and only the second statement of a body is
looked at: a string two or more statements down is not reported, since it usually documents the attribute above it.
"""

from __future__ import annotations

import ast

from tests._repo_scan import parse_source, python_sources, rel

_DEFINITIONS = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)


def _is_string(node: ast.stmt) -> bool:
    return (isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant)
            and isinstance(node.value.value, str))


def test_no_docstring_sits_below_a_statement():
    offenders = [
        f"{rel(path)}:{node.body[1].lineno} {node.name}"
        for path in python_sources()
        for node in ast.walk(parse_source(path))
        if isinstance(node, _DEFINITIONS) and len(node.body) > 1
        and _is_string(node.body[1]) and not _is_string(node.body[0])
    ]
    assert not offenders, (
        "These docstrings sit below a statement, so they are not docstrings. Move each above it:\n  "
        + "\n  ".join(offenders))
