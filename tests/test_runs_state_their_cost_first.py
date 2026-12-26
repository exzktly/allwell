"""``scripts/test.sh`` says what a run will cost before it starts, and ``scripts/preflight.sh`` refuses a branch that
mixes harness and feature changes.

A feature once took over twelve hours: its branch changed the harness beside the feature, so every lane ran whole on
every round, and runs of an hour and more were started without anyone having estimated them. These drive the real
scripts in a scratch repository, and the estimate against records written as ``tests/_results_log.py`` writes them.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import textwrap
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import change_scope as cs  # noqa: E402
import run_estimate as estimator  # noqa: E402

_CONFTEST = "import pytest\n\n\ndef helper():\n    return 1\n"
_PYPROJECT = "[tool.pytest.ini_options]\nminversion = '7'\n\n[tool.ruff]\nline-length = 100\n"


def _write(root: Path, rel: str, text: str) -> None:
    (root / rel).parent.mkdir(parents=True, exist_ok=True)
    (root / rel).write_text(text, encoding="utf-8")


def _append(root: Path, rel: str, text: str) -> None:
    _write(root, rel, ((root / rel).read_text(encoding="utf-8") if (root / rel).exists() else "") + text)


def _git(root: Path, *args: str) -> None:
    env = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t",
           "GIT_COMMITTER_EMAIL": "t@t"}
    subprocess.run(["git", *args], cwd=root, env=env, capture_output=True, check=True)


def _repo(tmp_path: Path) -> Path:
    root = tmp_path / "repo"
    for rel in ("scripts/test.sh", "scripts/preflight.sh", "scripts/change_scope.py", "scripts/lane_needed.py",
                "scripts/run_estimate.py", "tests/_lanes.py", "tests/_lane_files.py", "tests/_results_log.py"):
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT / rel, root / rel)
    _write(root, ".gitignore", "__pycache__/\n")
    _write(root, "app.py", "X = 1\n")
    _write(root, "pyproject.toml", _PYPROJECT)
    _write(root, "tests/conftest.py", _CONFTEST)
    _write(root, "tests/test_one.py", "def test_one():\n    pass\n")
    _git(root, "init", "-q", "-b", "main")
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", "base")
    _git(root, "checkout", "-q", "-b", "work")
    return root


_HARNESS_EDITS = {
    "test.sh": ("scripts/test.sh", "\n# edited\n"),
    "ci.yml": (".github/workflows/ci.yml", "name: ci\n"),
    "requirements-dev": ("tests/requirements-dev.txt", "pytest\n"),
    "conftest-hook": ("tests/conftest.py", "\n\ndef pytest_configure(config):\n    pass\n"),
    "conftest-autouse": ("tests/conftest.py", "\n\n@pytest.fixture(autouse=True)\ndef _auto():\n    pass\n"),
}


@pytest.mark.parametrize("edit", list(_HARNESS_EDITS))
def test_a_harness_change_beside_feature_code_is_named(tmp_path, edit):
    root = _repo(tmp_path)
    rel, text = _HARNESS_EDITS[edit]
    _append(root, rel, text)
    _write(root, "app.py", "X = 2\n")
    assert cs.harness_mix("main", root) == ([rel], ["app.py"])


def test_the_pytest_table_is_harness_and_a_ruff_setting_is_not(tmp_path):
    root = _repo(tmp_path)
    _write(root, "app.py", "X = 2\n")
    _write(root, "pyproject.toml", _PYPROJECT.replace("100", "120"))
    assert cs.harness_mix("main", root) is None
    _write(root, "pyproject.toml", _PYPROJECT.replace("'7'", "'8'"))
    assert cs.harness_mix("main", root) == (["pyproject.toml"], ["app.py"])


@pytest.mark.parametrize("edits", [
    {"scripts/test.sh": "\n# edited\n", "tests/test_one.py": "\n# its test\n", "CLAUDE.md": "notes\n",
     "scripts/tool.py": "X = 1\n"},
    {"app.py": "Y = 2\n"},
    {"app.py": "Y = 2\n", "tests/conftest.py": "\n\ndef helper_two():\n    return 2\n"},
    {"CLAUDE.md": "notes\n"},
], ids=["harness-only", "code-only", "code-and-a-conftest-helper", "docs-only"])
def test_an_unmixed_branch_gets_no_warning(tmp_path, edits):
    root = _repo(tmp_path)
    for rel, text in edits.items():
        _append(root, rel, text)
    assert cs.harness_mix("main", root) is None


def _env(tmp_path: Path, **extra: str) -> dict:
    env = {k: v for k, v in os.environ.items()
           if k not in ("ALLWELL_FULL_LANE", "ALLWELL_RESUME", "ALLWELL_HARNESS_WITH_FEATURE")}
    return {**env, "ALLWELL_SCOPE_BASE": "main", "ALLWELL_TEST_WORKERS": "0",
            "ALLWELL_TEST_RESULTS_DIR": str(tmp_path / "records"), **extra}


def _bash(root: Path, env: dict, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["bash", *args], cwd=root, env=env, capture_output=True, text=True, timeout=120)


_ONE = ("scripts/test.sh", "tests/test_one.py", "-p", "no:cacheprovider")


def test_test_sh_warns_on_a_mixed_branch_and_still_runs(tmp_path):
    root = _repo(tmp_path)
    _append(root, "scripts/test.sh", "\n# edited\n")
    run = _bash(root, _env(tmp_path), *_ONE)
    assert "WARNING" not in run.stderr and "1 passed" in run.stdout, run.stdout + run.stderr
    _write(root, "app.py", "X = 2\n")
    run = _bash(root, _env(tmp_path), *_ONE)
    assert ("scripts/test.sh: WARNING: this branch changes the test harness (scripts/test.sh) together with feature "
            "code (app.py). Every lane runs whole on this branch.") in run.stderr, run.stderr
    assert run.returncode == 0 and "1 passed" in run.stdout, run.stdout + run.stderr


def test_preflight_fails_on_a_mixed_branch_unless_overridden(tmp_path):
    root = _repo(tmp_path)
    _append(root, "scripts/test.sh", "\n# edited\n")
    _write(root, "app.py", "X = 2\n")
    failed = "FAILED: harness and feature code on one branch"
    run = _bash(root, _env(tmp_path), "scripts/preflight.sh", "--quick")
    assert failed in run.stderr and run.returncode == 1, run.stderr
    assert "WARNING: this branch changes the test harness" in run.stdout, run.stdout
    run = _bash(root, _env(tmp_path, ALLWELL_HARNESS_WITH_FEATURE="1"), "scripts/preflight.sh", "--quick")
    assert failed not in run.stderr and "Allowed: ALLWELL_HARNESS_WITH_FEATURE is set." in run.stdout, run.stdout
    # "0" says no: any value at all once allowed the mix (WEEKLY_REVIEW_DEC26_TRACKER.md H5)
    run = _bash(root, _env(tmp_path, ALLWELL_HARNESS_WITH_FEATURE="0"), "scripts/preflight.sh", "--quick")
    assert failed in run.stderr and run.returncode == 1, run.stderr
    _git(root, "checkout", "-q", "app.py")
    run = _bash(root, _env(tmp_path), "scripts/preflight.sh", "--quick")
    assert failed not in run.stderr and "not mixed" in run.stdout, run.stdout + run.stderr


@pytest.mark.parametrize(("edits", "allowed", "status"), [
    ({"scripts/test.sh": "\n# edited\n", "app.py": "Y = 2\n"}, False, 4),
    ({"scripts/test.sh": "\n# edited\n", "app.py": "Y = 2\n"}, True, 0),
    ({"scripts/test.sh": "\n# edited\n", "tests/test_one.py": "\n# its test\n"}, False, 0),
    ({"app.py": "Y = 2\n"}, False, 0),
], ids=["mixed", "mixed-and-allowed", "harness-only", "feature-only"])
def test_the_gate_fails_a_mixed_branch_only(tmp_path, edits, allowed, status):
    root = _repo(tmp_path)
    for rel, text in edits.items():
        _append(root, rel, text)
    assert cs.harness_gate(cs.harness_mix("main", root), allowed)[0] == status


def _ci_step(root: Path, tmp_path: Path, labels: str) -> subprocess.CompletedProcess:
    """Run ci.yml's own step in *root*, against ``origin/main``, with a ``gh`` that answers *labels*."""
    ci = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    step = ci.split("- name: Harness changes land in their own pull request\n", 1)[1].split("\n      # ", 1)[0]
    assert "if: github.event_name == 'pull_request'\n" in step
    script = textwrap.dedent(step.split("run: |\n", 1)[1])
    for expression, value in (("github.repository", "o/r"), ("github.event.number", "7"), ("github.base_ref", "main")):
        script = script.replace("${{ " + expression + " }}", value)
    assert "${{" not in script, script
    gh = tmp_path / "bin" / "gh"
    _write(tmp_path, "bin/gh", f"#!/bin/sh\n[ \"$2\" = repos/o/r/pulls/7 ] || exit 1\n{labels}\n")
    gh.chmod(0o755)
    _git(root, "update-ref", "refs/remotes/origin/main", "main")
    env = _env(tmp_path, PATH=f"{gh.parent}{os.pathsep}{os.environ['PATH']}")
    return _bash(root, env, "-e", "-o", "pipefail", "-c", script)       # as GitHub runs a step


def test_ci_fails_a_mixed_pull_request_unless_it_is_labelled(tmp_path):
    root = _repo(tmp_path)
    _append(root, "scripts/test.sh", "\n# edited\n")
    assert _ci_step(root, tmp_path, "echo minor").returncode == 0
    _write(root, "app.py", "X = 2\n")
    run = _ci_step(root, tmp_path, "echo minor; echo not-harness-with-feature")
    assert run.returncode == 4 and "give the pull request the harness-with-feature label" in run.stderr, run.stderr
    assert _ci_step(root, tmp_path, "exit 1").returncode == 4, "labels that cannot be read allowed the mix"
    run = _ci_step(root, tmp_path, "echo minor; echo harness-with-feature")
    assert run.returncode == 0 and "Allowed" in run.stderr, run.stderr


# ── the estimate ─────────────────────────────────────────────────────────────


def _record(directory: Path, lane: str, n: int, seconds: int, workers: int | None, *, ids=(),
            status: int | None = 0, hour: int = 1) -> None:
    """A recorded run of *n* tests that took *seconds*."""
    directory.mkdir(parents=True, exist_ok=True)
    stem = directory / f"{lane}-abc123-20260101T{hour:02d}0000Z"
    head = f"# lane={lane} commit=abc123 dirty=0" + (f" workers={workers}" if workers else "")
    lines = [f"{head} started=2026-01-01T{hour:02d}:00:00Z pid=1", f"# collected {n}", "passed\ttests/a.py::t"]
    if status is not None:
        lines.append(f"# finished exitstatus={status}")
    stem.with_suffix(".results").write_text("\n".join(lines) + "\n", encoding="utf-8")
    stem.with_suffix(".collected").write_text("".join(f"{i}\n" for i in ids), encoding="utf-8")
    ended = 1767225600 + hour * 3600 + seconds          # 2026-01-01T00:00:00Z, plus the start, plus the run
    os.utime(stem.with_suffix(".results"), (ended, ended))


def test_the_estimate_is_the_cost_per_test_of_this_lanes_runs_at_this_worker_count(tmp_path):
    for hour, seconds in enumerate((600, 660, 1200), start=1):
        _record(tmp_path, "fast", 1000, seconds, 2, hour=hour)
    _record(tmp_path, "fast", 1000, 6000, 4, hour=4)               # another worker count: not used
    _record(tmp_path, "remote", 1000, 9000, 2, hour=5)             # another lane
    _record(tmp_path, "fast", 1000, 9000, 2, status=2, hour=6)     # interrupted
    _record(tmp_path, "fast", 1000, 9000, 2, status=None, hour=7)  # still running
    assert estimator.estimate("fast", 2, None, tmp_path) == [
        "Expected about 11 min (from 3 recorded runs of this lane at 2 workers)"]


def test_the_estimate_counts_only_the_tests_about_to_run(tmp_path):
    ids = [f"tests/a.py::t{i}" for i in range(90)] + [f"tests/b.py::t{i}" for i in range(10)]
    _record(tmp_path, "fast", 100, 6000, 1, ids=ids)
    assert estimator.estimate("fast", 1, ["tests/b.py"], tmp_path)[0].startswith("Expected about 10 min")
    assert estimator.estimate("fast", 1, ["tests/a.py"], tmp_path)[0].startswith("Expected about 90 min")


def test_a_long_run_gets_a_second_line_and_another_worker_count_is_scaled_and_said(tmp_path):
    _record(tmp_path, "fast", 100, 2760, 2)                        # 46 min
    lines = estimator.estimate("fast", 2, None, tmp_path)
    assert len(lines) == 2 and lines[1].startswith("That is over 45 minutes")
    assert estimator.estimate("fast", 4, None, tmp_path) == [
        "Expected about 23 min (from 1 recorded run of this lane at other worker counts, scaled to 4 workers)"]


def test_no_history_says_so_including_records_with_no_worker_count(tmp_path):
    none = ["no recorded runs to estimate from"]
    assert estimator.estimate("fast", 2, None, tmp_path / "absent") == none
    _record(tmp_path, "fast", 100, 600, None)
    assert estimator.estimate("fast", 2, None, tmp_path) == none


def test_test_sh_records_its_worker_count_and_estimates_the_next_run_from_it(tmp_path):
    root = _repo(tmp_path)
    first = _bash(root, _env(tmp_path), *_ONE)
    assert "scripts/test.sh: no recorded runs to estimate from" in first.stderr, first.stderr
    record = next((tmp_path / "records").glob("files-*.results"))
    assert " workers=1 " in record.read_text(encoding="utf-8").splitlines()[0]
    time.sleep(1.1)                             # the next run's record needs a name of its own
    ended = time.time() + 120
    os.utime(record, (ended, ended))
    second = _bash(root, _env(tmp_path), *_ONE)
    assert "scripts/test.sh: Expected about 2 min (from 1 recorded run of this lane at 1 worker)" in second.stderr, \
        second.stderr
