"""The slow lane's ``real-linker`` job runs the real tracking linker, and a skip there must read as a failure.

``tests/_track_real.py`` is the one helper that decides whether a real-linker test skips; ``ALLWELL_TRACK_REQUIRED=1``
makes it fail with the same reason. Every test that asks it carries ``@pytest.mark.real_linker`` (a function that calls
the helper, directly or through another function of its file), the job selects by that marker, and its ``--min-tests``
equals the number of tests the marker selects.
"""
from __future__ import annotations

import ast
import re
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

from tests import _track_real as real_linker
from tests._repo_scan import parse_source

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = ROOT / ".github" / "workflows" / "slow-lane.yml"
ALIAS = "real_linker"


def _job() -> dict:
    return yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))["jobs"]["real-linker"]


def _run_step() -> dict:
    return next(step for step in _job()["steps"] if step.get("name") == "Run the real-linker tests")


def _has_marker(node: ast.AST, tree: ast.Module) -> bool:
    def is_mark(expr: ast.AST) -> bool:
        expr = expr.func if isinstance(expr, ast.Call) else expr
        return isinstance(expr, ast.Attribute) and expr.attr == "real_linker"
    if any(is_mark(d) for d in getattr(node, "decorator_list", [])):
        return True
    for stmt in tree.body:   # module-level ``pytestmark = pytest.mark.real_linker``
        if isinstance(stmt, ast.Assign) and any(getattr(t, "id", "") == "pytestmark" for t in stmt.targets):
            value = stmt.value
            if is_mark(value) or (isinstance(value, (ast.List, ast.Tuple)) and any(is_mark(e) for e in value.elts)):
                return True
    return False


def unmarked_tests(tree: ast.Module) -> list[str]:
    """Test functions of *tree* that reach ``real_linker.*`` (directly or through a function of the file) unmarked."""
    functions = {n.name: n for n in tree.body if isinstance(n, ast.FunctionDef)}

    def calls(fn: ast.FunctionDef) -> tuple[bool, set[str]]:
        direct, names = False, set()
        for node in ast.walk(fn):
            if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id == ALIAS:
                direct = True
            elif isinstance(node, ast.Name) and node.id in functions:
                names.add(node.id)
        return direct, names

    graph = {name: calls(fn) for name, fn in functions.items()}

    def reaches(name: str, seen: set[str]) -> bool:
        if name in seen:
            return False
        seen.add(name)
        direct, names = graph[name]
        return direct or any(reaches(n, seen) for n in names)

    return sorted(name for name, fn in functions.items()
                  if name.startswith("test_") and reaches(name, set()) and not _has_marker(fn, tree))


def _files_using_the_helper() -> dict[str, ast.Module]:
    found = {}
    for path in sorted((ROOT / "tests").glob("test_*.py")):
        if path.name == Path(__file__).name:
            continue
        text = path.read_text(encoding="utf-8")
        if re.search(r"^from tests import .*\b_track_real\b", text, re.MULTILINE):
            found[path.name] = parse_source(path)
    return found


def test_a_missing_linker_skips_without_the_variable(monkeypatch):
    monkeypatch.delenv(real_linker.REQUIRED_VAR, raising=False)
    with pytest.raises(pytest.skip.Exception, match="no_such_package is not installed here"):
        real_linker.require_packages("no_such_package")


def test_a_missing_linker_fails_with_the_reason_when_required(monkeypatch):
    monkeypatch.setenv(real_linker.REQUIRED_VAR, "1")
    with pytest.raises(pytest.fail.Exception, match="ALLWELL_TRACK_REQUIRED=1.*no_such_package is not installed here"):
        real_linker.require_packages("no_such_package")


def test_every_test_that_asks_for_the_linker_carries_the_marker():
    files = _files_using_the_helper()
    assert set(files) == {"test_track_step.py", "test_zstack_tracking_link.py", "test_zstack_public_tracking.py"}
    assert {name: unmarked_tests(tree) for name, tree in files.items() if unmarked_tests(tree)} == {}


def test_a_helper_calling_test_without_the_marker_is_found():
    bad = ast.parse("from tests import _track_real as real_linker\n"
                    "def _probe():\n    real_linker.require_weights('ctc')\n"
                    "def test_new():\n    _probe()\n"
                    "@pytest.mark.real_linker\ndef test_marked():\n    _probe()\n")
    assert unmarked_tests(bad) == ["test_new"]


def test_the_job_selects_the_marker_requires_the_linker_and_expects_every_marked_test():
    job, step = _job(), _run_step()
    assert step["env"]["ALLWELL_TRACK_REQUIRED"] == "1"
    assert job["env"]["ALLWELL_TRACK_PYTHON"].endswith("/.allwell-track-venv/bin/python")
    assert "timeout-minutes" in job
    assert "-m real_linker" in step["run"]
    assert "junit_gate.py .pytest-real-linker.xml --fail-on-skip --min-tests" in step["run"]
    files = sorted(re.findall(r"tests/(test_\w+\.py)", step["run"]))
    assert files == sorted(_files_using_the_helper())
    expected = int(re.search(r"--min-tests (\d+)", step["run"]).group(1))
    done = subprocess.run([sys.executable, "-m", "pytest", "-p", "no:cacheprovider", "--collect-only", "-q", "-m", "real_linker",
                           *(f"tests/{name}" for name in files)], cwd=ROOT, capture_output=True, text=True, timeout=300)
    selected = re.search(r"(\d+)(?:/\d+)? tests? collected", done.stdout)
    assert selected and int(selected.group(1)) == expected, (done.stdout[-1500:], expected)
