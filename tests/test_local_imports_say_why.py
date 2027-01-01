"""A first-party import inside a function says why it is not at the top of its module.

An import belongs at the top of its module. One stays inside a function only for a reason the next reader cannot
guess from the line: it would close an import cycle, load a heavy package the module does not otherwise load, miss a
name that a test or the application replaces at its source, or tie a removable feature to the module. The reason is a
comment of the form ``tag: why``, the tag one of :data:`TAGS`, on the import's own line or above it (one comment covers the imports that
follow it without a gap). A module in which every such import has the same reason says so once, in a comment line
starting ``# local imports:``.

Third-party and standard-library imports are not checked: which of them is heavy enough to defer is visible from its
name.
"""

from __future__ import annotations

import ast
import re

from tests._repo_scan import parse_source, python_sources, rel

TAGS = ("cycle", "heavy", "optional", "replaced by tests", "rebound", "name", "start-up", "dispatch",
        "the feature can be removed")

_REASON = re.compile(r"#\s*(?:%s):\s+\S" % "|".join(map(re.escape, TAGS)))
_WHOLE_FILE = re.compile(r"^# local imports:\s*\S", re.MULTILINE)


def _first_party_names() -> frozenset[str]:
    return frozenset(rel(path).split("/")[0].removesuffix(".py") for path in python_sources())


def unexplained_imports(tree: ast.Module, source: str, first_party: frozenset[str]) -> list[int]:
    """Line numbers of the function-local first-party imports in ``source`` that give no reason."""
    if _WHOLE_FILE.search(source):
        return []
    lines = source.splitlines()
    inside = {node for function in ast.walk(tree) if isinstance(function, (ast.FunctionDef, ast.AsyncFunctionDef))
              for node in ast.walk(function) if isinstance(node, (ast.Import, ast.ImportFrom))}
    ending_at = {node.end_lineno: node for node in inside}
    found = []
    for node in inside:
        if isinstance(node, ast.ImportFrom):
            names = [node.module or ""] if not node.level else []
            local = bool(node.level)
        else:
            names, local = [alias.name for alias in node.names], False
        if not local and not any(name.split(".")[0] in first_party for name in names):
            continue
        first = node.lineno
        while first - 1 in ending_at:                   # the imports directly above share its comment
            first = ending_at[first - 1].lineno
        comments = [line for line in lines[first - 1:node.end_lineno] if "#" in line]
        above = first - 2
        while above >= 0 and lines[above].strip().startswith("#"):
            comments.append(lines[above])
            above -= 1
        if not any(_REASON.search(line) for line in comments):
            found.append(node.lineno)
    return sorted(found)


def test_every_local_first_party_import_says_why():
    first_party = _first_party_names()
    offenders = []
    for path in python_sources():
        if rel(path).startswith("scripts/"):
            continue
        tree = parse_source(path)
        offenders += [f"{rel(path)}:{line}" for line in
                      unexplained_imports(tree, path.read_text(encoding="utf-8"), first_party)]
    assert not offenders, (
        "A first-party import inside a function gives no reason. Move it to the top of its module, or say on the line "
        f"above why it cannot be there, as 'tag: why', the tag one of {TAGS}:\n  " + "\n  ".join(offenders))
