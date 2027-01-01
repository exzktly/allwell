"""A module that a build profile can remove is not imported at module scope from outside its feature.

``profiles/full.toml`` says which files each feature owns. A build that leaves a feature out does not have them, so a
module-level import of one of them from anywhere else stops that build from starting.
"""
from __future__ import annotations

import ast
import tomllib
from pathlib import Path

from tests._repo_scan import parse_source, python_sources
from tests.test_code_run_without_the_whole_repository_imports import _at_module_scope, _module_of

ROOT = Path(__file__).resolve().parents[1]

#: (importer, target) -> why a build that removes the target's feature still starts.
ALLOWED = {
    ("review/features/agent/draw_multivariate.py", "review/domain/multivariate_compute.py"):
        "draw_multivariate is loaded only when the agent draws a multivariate figure, which a build without that feature "
        "never offers",
}


def _owners(path: str, features: list[dict]) -> set[str]:
    return {f["name"] for f in features for owned in f.get("paths", ())
            if path == owned or path.startswith(owned.rstrip("/") + "/")}


def _imports_of_removable_modules(root: Path, files, features: list[dict]) -> set[tuple[str, str]]:
    """``(importer, target)`` for each module-level import that reaches into a feature the importer is no part of."""
    found = set()
    for path in files:
        rel = path.relative_to(root).as_posix()
        mine = _owners(rel, features)
        for node in _at_module_scope(parse_source(path)):
            if isinstance(node, ast.Import):
                names = [alias.name for alias in node.names]
            else:
                names = [f"{_module_of(node, rel)}.{alias.name}" for alias in node.names]
            for name in names:
                for parts in (name.split("."), name.split(".")[:-1]):
                    stem = root.joinpath(*parts)
                    file = next((f for f in (stem.with_suffix(".py"), stem / "__init__.py") if f.is_file()), None)
                    if file:
                        target = file.relative_to(root).as_posix()
                        if _owners(target, features) - mine:
                            found.add((rel, target))
                        break
    return found


def _application_files() -> list[Path]:
    return python_sources()


def _features() -> list[dict]:
    return tomllib.loads((ROOT / "profiles" / "full.toml").read_text(encoding="utf-8"))["feature"]


def test_no_module_imports_a_removable_module_at_module_scope():
    found = _imports_of_removable_modules(ROOT, _application_files(), _features())
    assert not found - set(ALLOWED), "\n".join(f"{a} -> {b}" for a, b in sorted(found - set(ALLOWED)))


def test_every_allowed_import_is_still_made():
    assert not set(ALLOWED) - _imports_of_removable_modules(ROOT, _application_files(), _features())
