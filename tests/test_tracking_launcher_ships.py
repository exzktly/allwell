"""The launcher script is found as a file, from source and in a frozen app (tracker row L9)."""

from __future__ import annotations

import ast
import sys

from review.features.tracking._motile_env import launcher_path
from tests._repo_scan import REPO_ROOT, parse_source

SPEC = REPO_ROOT / "_Docs" / "_Installation" / "all_well.spec"


def test_from_source_the_launcher_path_is_the_file_in_the_repository():
    path = launcher_path()
    assert path == REPO_ROOT / "review" / "features" / "tracking" / "_motile_launcher.py"
    assert path.is_file()


def test_in_a_frozen_app_the_path_is_under_meipass_not_under_the_module_file(monkeypatch, tmp_path):
    monkeypatch.setattr(sys, "_MEIPASS", str(tmp_path), raising=False)
    assert launcher_path() == tmp_path / "review" / "features" / "tracking" / "_motile_launcher.py"


def test_the_specs_package_loop_ships_the_whole_review_package():
    loops = [
        n for n in ast.walk(parse_source(SPEC))
        if isinstance(n, ast.For) and isinstance(n.target, ast.Name) and n.target.id == "_pkg"
        and isinstance(n.iter, ast.Tuple)
    ]
    assert len(loops) == 1
    assert "review" in {e.value for e in loops[0].iter.elts if isinstance(e, ast.Constant)}
