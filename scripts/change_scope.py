"""Classify a change by what it can affect: version-only, docs-only, or code.

The fast lane is ~11,000 tests, and a change that touches nothing but the version
number or prose cannot change the result of almost any of them. This script says
which of three scopes a change is in, so ``scripts/test.sh``,
``scripts/preflight.sh`` and CI can run only what the change can reach:

``version-only``
    Every changed path is ``version.py``, and every changed line in it is the
    ``__version__ = "..."`` assignment. No test runs and lint is skipped. The CI
    ``version bump`` job still runs, because it is the check that reads that line:
    it fails unless the number moved by exactly one well-formed increment.
``docs-only``
    Every changed path matches ``tests/_lanes.py::DOCS_ONLY_PATTERNS`` or is a
    version-only change to ``version.py``. Lint is skipped and the fast lane
    narrows to the **docs lane**: the test files that read those documents.
``code``
    Anything else, and every case this script cannot decide: no diff (git
    missing, an unknown base ref), or an empty diff. An unanswerable question
    runs everything; it must never quietly skip tests.

**The docs lane is computed, not written down**, so a new test that reads a
document joins it by reading the document. A test file is in it when, outside
its docstrings, a string constant names a docs token (the basename of any file a
docs-only pattern matches, or ``Markdowns`` / ``_Docs``), or when it imports
directly a first-party module whose own string constants do — which is how
``tests/test_help_topics.py`` joins through ``ui/help_topics.py``, the one app
module that reads the manual. Docstrings are excluded because hundreds of tests
cite ``ARCHITECTURE.md`` in prose without opening it. What this cannot see is a
test reaching a document two imports away. CI runs the full fast lane on a push
to ``main`` that ``scripts/merge_scope.py`` does not call tested, on a
``workflow_dispatch`` and under a ``full-ci`` label, which is where such a miss
is caught, as for the gated lanes.

    python scripts/change_scope.py [--base REF]   # prints the scope; the reason goes to stderr
    python scripts/change_scope.py --harness-warning   # exit 4, warning on stderr, when harness meets feature code
    python scripts/change_scope.py --harness-gate      # the same, as a check: exit 0 when ALLWELL_HARNESS_WITH_FEATURE is set
    python scripts/change_scope.py --docs-tests   # prints the docs lane, one test file per line

``--base`` defaults to ``$ALLWELL_SCOPE_BASE``, else ``origin/main``. The
comparison is ``REF...HEAD`` plus, locally, uncommitted and untracked files
(``lane_needed.changed_paths``).
"""
from __future__ import annotations

import argparse
import ast
import os
import re
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "tests"))
sys.path.insert(0, str(REPO / "scripts"))
from _lanes import _HARNESS, DOCS_ONLY_PATTERNS, VERSION_FILE  # noqa: E402
from lane_needed import (ALL, CI_FILE, CONFTEST, GATES, LANES_FILE, PYPROJECT, Tree, _conftest_reaches,  # noqa: E402
                         _fast_lanes_change, _imported_names, _module_file, _read, _source_at, affected_names,
                         changed_paths, ci_change_reaches, pytest_config_change)

VERSION_ONLY = "version-only"
DOCS_ONLY = "docs-only"
CODE = "code"

#: ``--harness-warning``'s exit status when the branch mixes harness and feature code: its own, so that a script
#: that fails to load (1) is never read as the finding.
MIXED = 4

#: Paths that are tooling, tests or prose-adjacent rather than the app: a harness change normally comes with its own
#: tests and scripts, and those do not make it a mixed branch.
_NOT_FEATURE = ("scripts/", "tests/", ".github/", ".claude/")
_NOT_FEATURE_FILES = (PYPROJECT, ".gitignore", VERSION_FILE)

#: A changed line of version.py that a version-only change may contain.
_VERSION_LINE = re.compile(r'^__version__ = "[^"]*"$')


def is_docs_path(path: str) -> bool:
    return any(re.search(pattern, path) for pattern in DOCS_ONLY_PATTERNS)


def classify(paths: list[str] | None, version_lines_only: bool = True) -> str:
    """The scope of a change to *paths*; *version_lines_only* says version.py's diff touches only ``__version__``.

    ``None`` (git could not say) and an empty list are both ``code``.
    """
    if not paths:
        return CODE
    if VERSION_FILE in paths and not version_lines_only:
        return CODE
    rest = [p for p in paths if p != VERSION_FILE]
    if not rest:
        return VERSION_ONLY
    if all(is_docs_path(p) for p in rest):
        return DOCS_ONLY
    return CODE


def version_diff_lines(base: str, root: Path = REPO) -> list[str] | None:
    """The added and removed lines of version.py against *base* (committed and working tree); None if git fails."""
    lines: list[str] = []
    for args in (["git", "diff", "-U0", "--no-renames", f"{base}...HEAD", "--", VERSION_FILE],
                 ["git", "diff", "-U0", "--no-renames", "HEAD", "--", VERSION_FILE]):
        try:
            out = subprocess.run(args, cwd=root, capture_output=True, text=True,
                                 encoding="utf-8", check=True).stdout
        except (OSError, subprocess.CalledProcessError):
            return None
        lines += [ln[1:] for ln in out.splitlines()
                  if ln[:1] in "+-" and not ln.startswith(("+++", "---"))]
    return lines


def only_version_assignment(lines: list[str] | None) -> bool:
    """True when every changed line is the ``__version__`` assignment (and git could answer)."""
    return lines is not None and all(_VERSION_LINE.match(ln.strip()) for ln in lines)


def docs_tokens(root: Path = REPO) -> set[str]:
    """Names that, in a string constant, mean code reads a docs-only file."""
    tokens = {"Markdowns", "_Docs"}
    for path in root.rglob("*.md"):
        rel = path.relative_to(root).as_posix()
        if is_docs_path(rel):
            tokens.add(path.name)
    return tokens


def _docstring_ids(tree: ast.Module) -> set[int]:
    ids: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and node.body:
            first = node.body[0]
            if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant):
                ids.add(id(first.value))
    return ids


def names_a_doc(tree: ast.Module, tokens: set[str]) -> bool:
    """True when a string constant outside the docstrings of *tree* contains one of *tokens*."""
    skip = _docstring_ids(tree)
    for node in ast.walk(tree):
        if (isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in skip
                and any(token in node.value for token in tokens)):
            return True
    return False


def docs_lane(root: Path = REPO, parsed=None) -> list[str]:
    """The test files (``tests/test_*.py``, repository-relative) that read a docs-only file, directly or through
    a first-party module they import directly. *parsed*, when given, maps a repository-relative path to its
    ``(text, tree)`` or ``None``: ``scripts/lane_needed.py`` passes the parses it has already made."""
    tokens = docs_tokens(root)
    reads: dict[str, bool] = {}

    def mentions(text: str) -> bool:
        # A string constant can only name a document if the text does somewhere: most files never do, and need
        # not be parsed to say so.
        return any(token in text for token in tokens)

    def module_reads(rel: str) -> bool:
        if rel not in reads:
            try:
                text = (root / rel).read_text(encoding="utf-8")
                reads[rel] = mentions(text) and names_a_doc(ast.parse(text), tokens)
            except (FileNotFoundError, SyntaxError, UnicodeDecodeError):
                reads[rel] = False
            except OSError:  # it is there and could not be read: say yes, so its tests run
                reads[rel] = True
        return reads[rel]

    lane = []
    for test in sorted((root / "tests").glob("test_*.py")):
        rel = test.relative_to(root).as_posix()
        got = parsed(rel) if parsed is not None else None
        if got is not None:
            text, tree = got
        else:
            try:
                text = test.read_text(encoding="utf-8")
                tree = ast.parse(text)
            except (OSError, SyntaxError, UnicodeDecodeError):
                lane.append(rel)  # cannot tell what it reads: run it
                continue
        if mentions(text) and names_a_doc(tree, tokens):
            lane.append(rel)
            continue
        for name in _imported_names(tree):
            target = _module_file(name, root)
            if target is not None and module_reads(target):
                lane.append(rel)
                break
    return lane


def scope(base: str, root: Path = REPO) -> tuple[str, str]:
    """``(scope, reason)`` for the change on this branch against *base*."""
    paths = changed_paths(base, root)
    if paths is None:
        return CODE, f"could not diff against {base}"
    if not paths:
        return CODE, f"no change against {base}"
    lines = version_diff_lines(base, root) if VERSION_FILE in paths else []
    result = classify(paths, only_version_assignment(lines))
    if result == VERSION_ONLY:
        return result, "only the version number changed"
    if result == DOCS_ONLY:
        return result, f"only documentation changed ({len(paths)} path(s))"
    other = [p for p in paths if not is_docs_path(p) and p != VERSION_FILE]
    if not other:
        return result, f"{VERSION_FILE} changes more than its __version__ line"
    return result, f"{len(other)} changed path(s) are code, e.g. {other[0]}"


def is_harness_change(path: str, base: str, root: Path = REPO) -> bool:
    """Whether the change to *path* runs a lane whole, by ``scripts/lane_needed.py``'s own rules: a harness pattern
    (``tests/_lanes.py::_HARNESS``), a changed ``[tool.pytest]`` table, a conftest hook or autouse fixture (or a
    conftest change that cannot be narrowed), changed harness patterns in ``tests/_lanes.py``, or a change to
    ``.github/workflows/ci.yml`` in a job that runs a lane or in what it sets for every job. A roster entry added to
    ``_lanes.py``, a ruff setting, or a CI job that runs no lane is none of these."""
    if any(re.search(pattern, path) for pattern in _HARNESS):
        return True
    if path not in (PYPROJECT, CONFTEST, LANES_FILE, CI_FILE):
        return False
    old, new = _source_at(base, path, root), _read(root, path)
    if path == CI_FILE:
        return any(ci_change_reaches(gate, old, new) for gate in GATES)
    if path == PYPROJECT:
        return bool(pytest_config_change(old, new))
    if path == LANES_FILE:
        return ALL in _fast_lanes_change(old, new)
    return bool(_conftest_reaches(affected_names(old, new), Tree(root, [CONFTEST]), set())[0])


def harness_mix(base: str, root: Path = REPO) -> tuple[list[str], list[str]] | None:
    """``(harness files, feature files)`` when the branch changes both, else ``None`` (also when git cannot say)."""
    harness: list[str] = []
    feature: list[str] = []
    for path in changed_paths(base, root) or []:
        if is_harness_change(path, base, root):
            harness.append(path)
        elif not (path.startswith(_NOT_FEATURE) or path in _NOT_FEATURE_FILES or is_docs_path(path)):
            feature.append(path)
    return (harness, feature) if harness and feature else None


def harness_warning(mix: tuple[list[str], list[str]]) -> str:
    harness, feature = mix
    more = f" and {len(feature) - 1} more" if len(feature) > 1 else ""
    return (f"WARNING: this branch changes the test harness ({', '.join(harness)}) together with feature code "
            f"({feature[0]}{more}). Every lane runs whole on this branch. Land the harness change on main first, "
            "in its own pull request.")


def harness_allowed(value: str | None) -> bool:
    """Whether ``ALLWELL_HARNESS_WITH_FEATURE`` allows the mix: ``1``, ``true`` or ``yes``. Any value at all once did, so
    ``ALLWELL_HARNESS_WITH_FEATURE=0`` let a mixed branch through (WEEKLY_REVIEW_DEC26_TRACKER.md H5)."""
    return (value or "").strip().lower() in {"1", "true", "yes"}


def harness_gate(mix: tuple[list[str], list[str]] | None, allowed: bool) -> tuple[int, str]:
    """``(exit status, message)`` of the check CI and ``scripts/preflight.sh`` run on *mix* (:func:`harness_mix`)."""
    if mix is None:
        return 0, "harness and feature code are not mixed"
    if allowed:
        return 0, f"{harness_warning(mix)} Allowed: ALLWELL_HARNESS_WITH_FEATURE is set."
    return MIXED, (f"{harness_warning(mix)} To keep them together, set ALLWELL_HARNESS_WITH_FEATURE=1 for "
                   "scripts/preflight.sh, and give the pull request the harness-with-feature label for CI.")


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--base", default=os.environ.get("ALLWELL_SCOPE_BASE") or "origin/main")
    parser.add_argument("--docs-tests", action="store_true", help="print the docs lane and exit")
    parser.add_argument("--harness-warning", action="store_true",
                        help="warn on stderr, exit 4, when the branch changes harness and feature code")
    parser.add_argument("--harness-gate", action="store_true",
                        help="exit 4 when the branch mixes them and ALLWELL_HARNESS_WITH_FEATURE is not set")
    args = parser.parse_args(argv)
    if args.harness_gate:
        status, message = harness_gate(harness_mix(args.base), harness_allowed(os.environ.get("ALLWELL_HARNESS_WITH_FEATURE")))
        print(message, file=sys.stderr)
        return status
    if args.harness_warning:
        mix = harness_mix(args.base)
        if mix is None:
            return 0
        print(f"scripts/test.sh: {harness_warning(mix)}", file=sys.stderr)
        return MIXED
    if args.docs_tests:
        print("\n".join(docs_lane()))
        return 0
    result, reason = scope(args.base)
    print(result, flush=True)  # before the reason, for a caller reading both from one pipe
    print(f"change scope: {result} — {reason}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
