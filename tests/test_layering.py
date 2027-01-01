"""Guardrails on what Review's lower layers import.

**The arrows.** ``review/persistence/`` imports nothing from ``review/core/`` or ``review/features/``, so it reads and
writes and returns what happened, and whoever called it shows that. ``review/domain/`` imports nothing from either.
``review/data/`` holds no Qt widget module. These three are held at any nesting, a module named in a string for a late
import included, with no exception. The rest of this file is the older module-level rule about ``review/features/``.

Business logic (``review.domain``), the data layer (``review.data``)
and the (de)serialization layer (``review.persistence``) are foundational —
features build on them, not the other way round. A module-level
``from review.features... import ...`` inside any of those layers is a
layering inversion (it couples core logic / persistence to a UI feature). This
test scans the AST of those layers and fails on any such import, locking in the
P3 + T1 cleanups so they can't silently regress.

Only *module-level* imports are checked: a function-local import is the
sanctioned escape hatch for a genuine, isolated cycle break.
"""

import ast
from pathlib import Path
from tests._repo_scan import parse_source

ROOT = Path(__file__).resolve().parent.parent / "review"
GUARDED_LAYERS = ("domain", "data", "persistence")
FORBIDDEN_PREFIX = "review.features"


def _module_level_imports(tree: ast.Module):
    """Yield ImportFrom/Import nodes that sit at module top level only."""
    for node in tree.body:
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            yield node


def _imports_feature(node) -> bool:
    if isinstance(node, ast.ImportFrom):
        mod = node.module or ""
        return mod == FORBIDDEN_PREFIX or mod.startswith(FORBIDDEN_PREFIX + ".")
    if isinstance(node, ast.Import):
        return any(
            alias.name == FORBIDDEN_PREFIX or alias.name.startswith(FORBIDDEN_PREFIX + ".")
            for alias in node.names
        )
    return False


def test_foundational_layers_do_not_import_features():
    offenders = []
    for layer in GUARDED_LAYERS:
        for path in sorted((ROOT / layer).rglob("*.py")):
            if "__pycache__" in path.parts:
                continue
            tree = parse_source(path)
            for node in _module_level_imports(tree):
                if _imports_feature(node):
                    target = (
                        node.module if isinstance(node, ast.ImportFrom)
                        else ", ".join(a.name for a in node.names)
                    )
                    offenders.append(f"{path.relative_to(ROOT.parent)}:{node.lineno} -> {target}")
    assert not offenders, (
        "Layering violation: review/{domain,data,persistence} must not "
        "import from review.features at module scope. Move the shared code "
        "down into domain/ or data/, or use a function-local import for a real "
        "cycle break:\n  " + "\n  ".join(offenders)
    )


# ── at any nesting, late-import strings included ────────────────────────────

#: Calls whose first argument is a module to import.
LATE_IMPORTERS = frozenset({"lazy", "lazy_names", "_lazy", "_lazy_names", "import_module", "__import__", "_import_attr",
                            "_lazy_projector"})

#: Layer under ``review/`` → the packages it imports nothing from.
UPWARD = {
    "persistence": ("review.core", "review.features", "review.runtime_app", "PySide6.QtWidgets", "widgets", "ui"),
    "domain": ("review.core", "review.features", "review.runtime_app", "PySide6.QtWidgets", "widgets"),
    "data": ("PySide6.QtWidgets", "widgets"),
}


def _named_modules(tree: ast.Module, package: str):
    """``(line, dotted name)`` for everything *tree* imports, at any nesting, by statement or by string."""
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                yield node.lineno, alias.name
        elif isinstance(node, ast.ImportFrom):
            base = package.split(".")[:len(package.split(".")) - node.level + 1] if node.level else []
            mod = ".".join([*base, node.module] if node.module else base)
            for alias in node.names:
                # ``from a import b`` may import the module ``a.b``.
                yield node.lineno, f"{mod}.{alias.name}"
        elif (isinstance(node, ast.Call) and node.args and isinstance(node.args[0], ast.Constant)
              and isinstance(node.args[0].value, str)):
            func = node.func
            if getattr(func, "id", getattr(func, "attr", "")) in LATE_IMPORTERS:
                yield node.lineno, node.args[0].value


def _upward_imports(review_root: Path) -> list[str]:
    offenders = []
    for layer, forbidden in UPWARD.items():
        for path in sorted((review_root / layer).rglob("*.py")):
            if "__pycache__" in path.parts:
                continue
            rel = path.relative_to(review_root.parent)
            package = ".".join(rel.parts[:-1])
            seen = set()
            for line, name in _named_modules(parse_source(path), package):
                if line not in seen and any(name == p or name.startswith(p + ".") for p in forbidden):
                    seen.add(line)
                    offenders.append(f"{rel}:{line} -> {name}")
    return offenders


def test_the_lower_layers_import_nothing_above_them():
    offenders = _upward_imports(ROOT)
    assert not offenders, (
        "review/persistence and review/domain import nothing from review/core, review/features or the window, and "
        "neither they nor review/data import a Qt widget, at any nesting. Move a pure function down, or return to the caller what happened and let it "
        "act:\n  " + "\n  ".join(offenders)
    )
