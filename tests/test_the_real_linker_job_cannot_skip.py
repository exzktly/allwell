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
from tests._real_linker_marker import imports_helper, unmarked_tests
from tests._repo_scan import parse_source

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = ROOT / ".github" / "workflows" / "slow-lane.yml"


def _job() -> dict:
    return yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))["jobs"]["real-linker"]


def _run_step() -> dict:
    return next(step for step in _job()["steps"] if step.get("name") == "Run the real-linker tests")


def _files_using_the_helper() -> dict[str, ast.Module]:
    found = {}
    for path in sorted((ROOT / "tests").glob("test_*.py")):
        if path.name == Path(__file__).name:
            continue
        if "_track_real" in path.read_text(encoding="utf-8") and imports_helper(parse_source(path)):
            found[path.name] = parse_source(path)
    return found


def test_a_missing_linker_skips_without_the_variable(monkeypatch):
    monkeypatch.delenv(real_linker.REQUIRED_VAR, raising=False)
    with pytest.raises(pytest.skip.Exception, match="no_such_package is not installed here"):
        real_linker.require_packages("no_such_package")


def test_a_missing_linker_fails_with_the_reason_when_required(monkeypatch):
    monkeypatch.setenv(real_linker.REQUIRED_VAR, "1")
    with pytest.raises((pytest.fail.Exception, pytest.skip.Exception)) as caught:
        real_linker.require_packages("no_such_package")
    assert caught.type is pytest.fail.Exception, "a required linker that is missing must fail, not skip"
    assert re.search("ALLWELL_TRACK_REQUIRED=1.*no_such_package is not installed here", str(caught.value))


def test_every_test_that_asks_for_the_linker_carries_the_marker():
    files = _files_using_the_helper()
    assert set(files) == {"test_track_step.py", "test_zstack_tracking_link.py", "test_zstack_public_tracking.py"}
    assert {name: unmarked_tests(tree) for name, tree in files.items() if unmarked_tests(tree)} == {}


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


def _pins(path: Path) -> dict[str, str]:
    found = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        match = re.match(r"(torch|torchvision)==([0-9.]+)(?:\+cpu)?\s*(?:#.*)?$", line.strip())
        if match:
            found[match.group(1)] = match.group(2)
    return found


def test_the_job_s_torch_pins_are_the_cellpose_file_s_without_the_cpu_suffix():
    ours = _pins(ROOT / ".github" / "requirements-real-linker-torch.txt")
    assert set(ours) == {"torch", "torchvision"}
    assert ours == _pins(ROOT / "requirements-remote-cellpose.txt")
