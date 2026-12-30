#!/usr/bin/env python3
"""Measure the application code against the code-quality audit's scorecard.

``python scripts/audit_scorecard.py`` prints one line per metric; ``--json`` prints the same numbers as JSON, and
``--compare <file.json>`` prints each metric beside the value stored in that file. Every metric is a count over the
application source (the entry points at the repository root and the packages in ``PACKAGES``), never over ``tests/``
or ``scripts/``, and lower is better for every one of them.

The audit this serves is tracked in ``_Docs/Markdowns/CODE_QUALITY_TRACKER.md``, whose baseline table was produced by
this script. It reads files and nothing else: it imports no application module and runs no test.
"""
from __future__ import annotations

import argparse
import ast
import hashlib
import io
import json
import re
import sys
import tokenize
from collections import Counter, defaultdict
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
PACKAGES = ("agent", "analyze", "core", "datasets", "domain", "pipeline", "review", "services", "startup", "ui",
            "util", "widgets")

#: Phrases that narrate how the code came to be, which belongs in ``git log``.
HISTORY = re.compile(r"\b(previously|used to|no longer|formerly|originally|an earlier version|was changed to|"
                     r"the reported bug|for the record)\b|# was:", re.I)
#: A reference to a tracker row, an audit item or a numbered incident.
TRACKER_TAG = re.compile(r"\b(tracker (row )?[A-Z]{1,3}\d+|audit [A-Z]{1,2}\d+|roll-up review|incident \d+|"
                         r"Phase \d+|CLAUDE\.md §)")
_BRANCHES = (ast.If, ast.For, ast.While, ast.ExceptHandler, ast.With, ast.IfExp, ast.comprehension, ast.Assert,
             ast.AsyncFor)
_FUNCTIONS = (ast.FunctionDef, ast.AsyncFunctionDef)


def sources() -> list[Path]:
    """Every application source file."""
    files = list(REPO_ROOT.glob("*.py"))
    for package in PACKAGES:
        files += (REPO_ROOT / package).rglob("*.py")
    return sorted(files)


def complexity(function: ast.AST) -> int:
    """The cyclomatic complexity the audit counted: one, plus one per branch and per extra boolean operand."""
    total = 1
    for node in ast.walk(function):
        if isinstance(node, _BRANCHES):
            total += 1
        elif isinstance(node, ast.BoolOp):
            total += len(node.values) - 1
    return total


def _call_name(node: ast.Call) -> str:
    func = node.func
    return func.id if isinstance(func, ast.Name) else getattr(func, "attr", "")


def _body_without_docstring(function: ast.AST) -> list[ast.stmt]:
    body = list(function.body)
    first = body[0] if body else None
    if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant) and isinstance(first.value.value, str):
        return body[1:]
    return body


class Scan:
    """The counts for the whole tree, filled one file at a time."""

    def __init__(self) -> None:
        self.count: Counter[str] = Counter()
        self.bodies: dict[str, int] = defaultdict(int)
        self.defined: dict[str, str] = {}
        self.used: set[str] = set()

    def add(self, path: Path) -> None:
        text = path.read_text(encoding="utf-8", errors="replace")
        tree = ast.parse(text)
        relative = path.relative_to(REPO_ROOT).as_posix()
        lines = text.count("\n") + 1
        self.count["lines"] += lines
        self.count["files_over_2000_lines"] += lines > 2000
        self._comments(text)
        self._suffix_contracts(relative, text, tree)
        for node in ast.walk(tree):
            self._node(node, relative)

    def _comments(self, text: str) -> None:
        for token in tokenize.generate_tokens(io.StringIO(text).readline):
            if token.type != tokenize.COMMENT:
                continue
            self.count["comment_lines"] += 1
            self.count["type_ignores"] += "type: ignore" in token.string
            self.count["was_pass_tags"] += "# was: pass" in token.string
            self.count["transitional_bridge_lines"] += "transitional bridge" in token.string
        for line in text.splitlines():
            self.count["history_phrase_lines"] += bool(HISTORY.search(line))
            self.count["tracker_tag_lines"] += bool(TRACKER_TAG.search(line))

    def _suffix_contracts(self, relative: str, text: str, tree: ast.Module) -> None:
        if not relative.startswith("review/features/"):
            return
        if relative.endswith("/renderer.py"):
            self.count["renderer_ctx_references"] += len(re.findall(r"\bctx\b", text))
        if relative.endswith("/state.py"):
            self.count["state_py_function_lines"] += sum(
                node.end_lineno - node.lineno + 1 for node in ast.walk(tree) if isinstance(node, _FUNCTIONS))

    def _node(self, node: ast.AST, relative: str) -> None:
        if isinstance(node, ast.Name):
            self.used.add(node.id)
        elif isinstance(node, ast.Attribute):
            self.used.add(node.attr)
        elif isinstance(node, ast.alias):
            self.used.add(node.name.rsplit(".", 1)[-1])
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            self.used.update(re.findall(r"[A-Za-z_][A-Za-z0-9_]{3,}", node.value)[:200])
        elif isinstance(node, ast.ExceptHandler):
            broad = node.type is None or (isinstance(node.type, ast.Name) and node.type.id in ("Exception",
                                                                                                 "BaseException"))
            self.count["broad_except_handlers"] += broad
        elif isinstance(node, ast.Call):
            self._call(node)
        if isinstance(node, (*_FUNCTIONS, ast.ClassDef)):
            self.defined.setdefault(node.name, relative)
            self.count["docstring_lines"] += (ast.get_docstring(node, clean=False) or "").count("\n")
        if isinstance(node, _FUNCTIONS):
            self._function(node)

    def _call(self, node: ast.Call) -> None:
        name = _call_name(node)
        self.count["getattr_with_default"] += name == "getattr" and len(node.args) == 3
        self.count["hasattr_calls"] += name == "hasattr"
        self.count["widget_lookups_by_string"] += name == "get_or_none"

    def _function(self, node: ast.AST) -> None:
        self.count["functions"] += 1
        length = node.end_lineno - node.lineno + 1
        args = node.args
        measured = complexity(node)
        self.count["functions_over_100_lines"] += length > 100
        self.count["functions_over_10_parameters"] += len(args.args) + len(args.kwonlyargs) + len(args.posonlyargs) > 10
        self.count["functions_at_complexity_40"] += measured == 40
        self.count["functions_over_complexity_40"] += measured > 40
        self.count["function_local_imports"] += sum(isinstance(inner, (ast.Import, ast.ImportFrom))
                                                    for inner in ast.walk(node))
        body = _body_without_docstring(node)
        if body and sum(part.end_lineno - part.lineno + 1 for part in body) >= 6:
            dumped = "".join(ast.dump(part, annotate_fields=False) for part in body)
            self.bodies[hashlib.md5(dumped.encode(), usedforsecurity=False).hexdigest()] += 1


def _words_in_tests() -> set[str]:
    words: set[str] = set()
    for folder in ("tests", "scripts"):
        for path in (REPO_ROOT / folder).rglob("*.py"):
            words.update(re.findall(r"[A-Za-z_][A-Za-z0-9_]{3,}", path.read_text(encoding="utf-8", errors="replace")))
    return words


def measure() -> dict[str, int | float]:
    """Every metric of the scorecard, by name."""
    scan = Scan()
    for path in sources():
        scan.add(path)
    unreferenced = [name for name in scan.defined
                    if len(name) >= 4 and not name.startswith("__") and name not in scan.used]
    in_tests = _words_in_tests()
    result: dict[str, int | float] = {name: scan.count[name] for name in sorted(scan.count)
                                      if name not in ("lines", "functions", "comment_lines", "docstring_lines")}
    result["definitions_referenced_nowhere"] = sum(name not in in_tests for name in unreferenced)
    result["definitions_referenced_only_by_tests"] = sum(name in in_tests for name in unreferenced)
    result["identical_function_bodies"] = sum(copies - 1 for copies in scan.bodies.values() if copies > 1)
    prose = scan.count["comment_lines"] + scan.count["docstring_lines"]
    result["comment_and_docstring_percent"] = round(100 * prose / scan.count["lines"], 1)
    return dict(sorted(result.items()))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--json", action="store_true", help="print the metrics as JSON")
    parser.add_argument("--compare", metavar="FILE", help="a JSON file of earlier metrics to print beside these")
    options = parser.parse_args(argv)
    now = measure()
    if options.json:
        json.dump(now, sys.stdout, indent=2)
        print()
        return 0
    before = json.loads(Path(options.compare).read_text(encoding="utf-8")) if options.compare else {}
    width = max(map(len, now))
    for name, value in now.items():
        earlier = f"{before[name]:>10} -> " if name in before else ""
        print(f"{name:<{width}}  {earlier}{value:>8}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
