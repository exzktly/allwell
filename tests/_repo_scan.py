"""One definition of "every Python source file in the app" for the AST guards.

Three guards landed in the same branch with three different scan surfaces —
12 root modules, 4 package roots + 3 root modules, and 5 package roots with no
root modules at all. Each was written for the defect in front of it, and each
was therefore blind somewhere another one could see: the divider guard could not
see `analyze/form_chrome.py`, which builds dividers, and the well-token guard
could not see `pipeline/` or `process_microscopy.py`, which are the call sites
its own docstring cites as the reason the rule exists.

A hand-written roster of what to scan rots exactly the way
`test_architecture_contracts.PIPELINE_FILES` did before this branch replaced it
with a directory walk. So the surface is derived here, once: every package
directory that holds application code, plus every module at the repository root
that is not a script, a test, or a build artifact.
"""

from __future__ import annotations

import ast
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent

#: Package directories holding application code. `tests/` is excluded (a test
#: may build the very thing a guard forbids in order to measure it), and
#: `_Docs/`, `assets/`, `profiles/` hold no application Python (`_Docs/` holds build
#: hooks and the teaching material's reproduction scripts, neither imported by the app).
#:
#: `scripts/` used to be excluded as "dev tooling, not shipped". That was not
#: true of all of it: it held the 1,225-line remote bootstrap (now `services/remote_bootstrap.py`), is listed in
#: `_Docs/_Installation/build_all_well.sh`, ships inside the bundle, and runs
#: at runtime — `all_well_launcher._dispatch` loads it by file path when the
#: Remotes dialog provisions a host. Every guard built on this module was
#: therefore blind to it. The rest of `scripts/` is genuinely dev tooling and
#: costs nothing to scan alongside it.
PACKAGE_ROOTS = (
    "agent",
    "review",
    "widgets",
    "datasets",
    "analyze",
    "services",
    "pipeline",
    "util",
    "ui",
    "startup",
    "core",
    "domain",
    "scripts",
)

#: Root-level modules that are application code. Derived by exclusion rather
#: than listed by hand, so a new one is covered the day it appears.
_ROOT_EXCLUDE = {"conftest.py", "setup.py"}


def root_modules() -> list[Path]:
    return sorted(
        p for p in REPO_ROOT.glob("*.py")
        if p.name not in _ROOT_EXCLUDE and not p.name.startswith("test_")
    )


def python_sources(*, roots: tuple[str, ...] = PACKAGE_ROOTS,
                   include_root_modules: bool = True) -> list[Path]:
    """Every application source file, deduplicated and stably ordered."""
    out: list[Path] = []
    for root in roots:
        directory = REPO_ROOT / root
        if not directory.is_dir():
            continue
        out.extend(p for p in sorted(directory.rglob("*.py"))
                   if "__pycache__" not in p.parts)
    if include_root_modules:
        out.extend(root_modules())
    return out


def rel(path: Path) -> str:
    return path.relative_to(REPO_ROOT).as_posix()


# ── Parsing ──────────────────────────────────────────────────────────────────
#
# Parsing the tree costs about 2.8 s (479 files, 7 MB, 767k nodes), and roughly
# sixty guards in the fast lane each want the whole of it. Parsed once per
# process rather than once per guard, that is three minutes of the lane's wall
# clock — it was the second-largest cost in it, behind the widgets every test
# used to leave behind.
#
# The cache is keyed on the source *text*, not on the path, the name it is asked for under, or its stat.
# Reading the whole tree costs 0.026 s against 2.8 s to parse it, so re-reading
# every time is close to free — and it is the only key that cannot go stale.
# `tests/test_guards_bite.py` rewrites a synthetic file in place between cases;
# a path+mtime+size key answers those from the previous parse whenever the
# filesystem's timestamp granularity is coarser than the gap between the two
# writes and the sizes happen to match, and a guard silently measuring the file
# it was handed one case ago is exactly the "green for the wrong reason" this
# module's guards exist to prevent.
#
# The trees are SHARED. Read them; never mutate one. No guard does today —
# nothing in `tests/` assigns to a node, transforms a tree, or hangs a
# `.parent` off it — and `tests/test_guards_bite.py` keeps the cache honest
# about handing back the same object.


_TREES: dict[str, ast.Module] = {}


def _parse_text(source: str, filename: str) -> ast.Module:
    """The one tree for this *source text*, whatever name it is asked for under.

    The cache is keyed on the text alone. A name is only a label on a syntax error — no node records it — and when it
    was part of the key, a guard that read a repository file's text and parsed it under the default name ("<unknown>") got a second, separate tree of the
    whole application: 650 MB for the life of the worker, because ``test_figure_pref_keys`` did exactly that beside the
    other guards' ``parse_source``. Keyed on the text, the two calls are one tree.
    """
    tree = _TREES.get(source)
    if tree is None:
        tree = ast.parse(source, filename=filename)
        _TREES[source] = tree
        _SHARED[id(tree)] = [tree, None]
    return tree


# ── Walking ──────────────────────────────────────────────────────────────────
#
# Parsing once per process left the other half of every guard's cost: walking.
# ``ast.walk`` is a generator written in Python, and a guard that wants every
# call, import or attribute in the tree walks all of it — so 150-odd guards each
# walked the same shared trees again, and the walk was most of what they spent.
# A shared tree is never mutated (see above), so its walk is the same sequence
# every time: the first walk of each shared module is recorded and later walks
# replay the list, in the same order. Any other node — a subtree, a tree a test
# built itself — walks as it always did. ``tests/test_guards_bite.py`` holds the
# replay to the walk it replaces, node for node.
_SHARED: dict[int, list] = {}
_ast_walk = ast.walk


def _walk(node):
    entry = _SHARED.get(id(node))
    if entry is None or entry[0] is not node:
        return _ast_walk(node)
    if entry[1] is None:
        entry[1] = list(_ast_walk(node))
    return iter(entry[1])


ast.walk = _walk


def parse_text(source: str, filename: str = "<unknown>") -> ast.Module:
    """The parsed module for repository *source* text, from the same per-process cache as :func:`parse_source`.

    For a guard that is handed a file's text rather than its path — usually because its own bite test hands it
    synthetic text too. The tree is shared: read it, never mutate it.

    Known gap: this knows only the text, not where it came from, so ``parse_text(path.read_text())`` on a file under
    ``tests/`` is cached, which ``parse_source`` and ``parse_source_transient`` deliberately do not do (2,100 such files
    are ~860 MB). No caller does it today; a guard that reads ``tests/`` files must go through ``parse_source`` or
    ``parse_source_transient`` with the path."""
    return _parse_text(source, filename)


_TESTS_DIR = (REPO_ROOT / "tests").resolve()


def _is_a_test_file(path: Path) -> bool:
    return _TESTS_DIR in path.resolve().parents


def parse_source(path: Path | str) -> ast.Module:
    """The parsed module at ``path``, from a per-process cache.

    Use this instead of ``ast.parse(path.read_text())`` anywhere a guard walks
    a file that belongs to the repository. Sources the test *builds* — the
    synthetic violations in ``test_guards_bite.py``, a snippet in a docstring —
    are one-offs with nothing to share, and go on calling ``ast.parse``
    directly.

    A file under ``tests/`` is the exception to "cached": it is parsed on every call and not kept (see
    :func:`parse_source_transient`), so no guard can leave the suite's own 860 MB of trees resident in a worker.
    """
    path = Path(path)
    if _is_a_test_file(path):
        # A file under tests/ is never kept: 2,100 of them are ~860 MB of trees, and eleven tests in ten files each walk them all.
        return parse_source_transient(path)
    return _parse_text(path.read_text(encoding="utf-8"), str(path))


def parse_source_transient(path: Path | str) -> ast.Module:
    """The parsed module at ``path`` for a guard that reads each file once and keeps none of them.

    A tree already in the shared cache is returned as it is; any other is parsed and **not** cached, so a guard that
    walks every file under ``tests/`` (2,100 files, 22 MB of text) holds one tree at a time and frees it, instead of
    leaving ~860 MB of syntax trees resident in the worker for every file that runs after it. Use it only where the
    caller looks at a tree once, in a loop, and drops it; a tree that is kept or read twice belongs in
    :func:`parse_source`. The result is not a shared tree: it may be walked, and nothing here replays its walk."""
    path = Path(path)
    source = path.read_text(encoding="utf-8")
    tree = _TREES.get(source)
    return tree if tree is not None else ast.parse(source, filename=str(path))


def parsed_sources(*, roots: tuple[str, ...] = PACKAGE_ROOTS,
                   include_root_modules: bool = True,
                   ) -> list[tuple[Path, ast.Module]]:
    """Every application source file paired with its parsed tree."""
    return [(p, parse_source(p))
            for p in python_sources(roots=roots,
                                    include_root_modules=include_root_modules)]
