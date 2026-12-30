"""A change to the CI workflow runs the lanes whose own job changed, not every lane.

``.github/workflows/ci.yml`` holds one job per lane. It was matched by name as "part of the harness that runs the
lane", so any edit to it ran all six lanes whole: a cache key in the public-data job did, beside 60 files of feature
code, and so did adding the agent server's job. ``scripts/lane_needed.py::ci_change_reaches`` compares the workflow a
job at a time: a lane runs whole when the job that runs ``scripts/test.sh`` with its flag
(``tests/_lanes.py::LANE_FLAGS``) differs, when what the workflow sets outside any job does, when the job that plans
every lane does, and whenever that cannot be told. The plan job runs no lane itself, but each lane's job reads what it
says: an edit that made it publish ``false`` would skip a lane whose own job had not changed, so no run of the branch
would show it.
"""
from __future__ import annotations

import importlib.util
import os
import re
import shutil
import subprocess
import textwrap
from pathlib import Path

import pytest
from tests import _lanes

ROOT = Path(__file__).resolve().parents[1]
CI = ".github/workflows/ci.yml"


def _load(name: str):
    spec = importlib.util.spec_from_file_location(f"{name}_ci_jobs", ROOT / "scripts" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def lane():
    return _load("lane_needed")


WORKFLOW = textwrap.dedent("""\
    name: CI
    # What this workflow is for.
    on:
      pull_request:
    concurrency:
      group: ci
    jobs:
      plan:
        outputs:
          fast: ${{ steps.plan.outputs.fast }}
        steps:
          - run: python scripts/lane_plan.py --base main --json
      lint:
        steps:
          - run: ruff check .
      test:
        timeout-minutes: 25
        steps:
          - run: |
              scripts/test.sh --no-ui --junitxml=r.xml || true
      nanowell:
        steps:
          - run: scripts/test.sh --nanowell --junitxml=r.xml
      features:
        steps:
          - run: scripts/test.sh --nanowell-features --junitxml=r.xml
      remote:
        steps:
          # The remote lane.
          - run: scripts/test.sh --remote --junitxml=r.xml
    """)
LANES = ("fast", "nanowell-e2e", "nanowell-features", "remote")
EVERY = set(LANES)


def _reached(lane, old: str | None, new: str | None) -> set[str]:
    return {gate for gate in LANES if lane.ci_change_reaches(gate, old, new)}


@pytest.mark.parametrize("old, new, reached", [
    ("# What this workflow is for.", "# What it was for.", set()),
    ("      # The remote lane.\n", "", set()),
    ("ruff check .", "ruff check . --fix", set()),
    ("  test:\n", "  agent:\n    steps:\n      - run: scripts/test.sh tests/test_agent.py -m ''\n  test:\n", set()),
    ("--remote --junitxml=r.xml", "--remote --junitxml=other.xml", {"remote"}),
    ("--nanowell --junitxml=r.xml", "--nanowell --junitxml=other.xml", {"nanowell-e2e"}),
    ("--nanowell-features --junitxml=r.xml", "--nanowell-features -x --junitxml=r.xml", {"nanowell-features"}),
    ("timeout-minutes: 25", "timeout-minutes: 30", {"fast"}),
    ("group: ci", "group: ci-${{ github.ref }}", EVERY),
    ("  pull_request:\n", "  pull_request:\n  push:\n", EVERY),
    ("  remote:\n", "  hpc:\n", {"remote"}),
    ("ruff check .", "scripts/test.sh --remote tests/test_x.py", {"remote"}),
    ("scripts/test.sh --remote --junitxml=r.xml", "true", {"remote"}),
    ("jobs:\n", "", EVERY),
    ("--base main --json", "--base HEAD --json", EVERY),
    ("fast: ${{ steps.plan.outputs.fast }}", "fast: 'false'", EVERY),
    ("  plan:\n", "  planner:\n", EVERY),
    ("python scripts/lane_plan.py --base main --json", "true", EVERY),
    ("ruff check .", "python scripts/lane_plan.py", EVERY),
], ids=["a-comment", "a-comment-in-a-job", "a-job-that-runs-no-lane", "a-new-job", "the-remote-job", "the-nanowell-job",
        "the-features-job", "the-fast-job", "concurrency", "triggers", "the-job-renamed", "two-jobs-run-the-lane",
        "no-job-runs-the-lane", "no-jobs-table", "the-plan-command", "a-plan-output", "the-plan-job-renamed",
        "no-job-plans", "a-second-job-plans"])
def test_a_workflow_change_reaches_the_lanes_whose_job_it_changes(lane, old, new, reached):
    assert old in WORKFLOW
    assert _reached(lane, WORKFLOW, WORKFLOW.replace(old, new, 1)) == reached


def test_a_workflow_that_cannot_be_compared_runs_every_lane(lane):
    assert _reached(lane, None, WORKFLOW) == EVERY            # new on this branch
    assert _reached(lane, WORKFLOW, None) == EVERY            # deleted
    assert lane.ci_change_reaches("public-data", WORKFLOW, WORKFLOW)    # no job here runs it: cannot tell
    assert lane.ci_change_reaches("a-lane-with-no-flag", WORKFLOW, WORKFLOW)
    assert _reached(lane, WORKFLOW, WORKFLOW) == set()


def test_a_lane_two_jobs_run_is_never_compared_by_the_first_of_them(lane):
    """With two jobs running the remote lane, which one a change must touch to matter cannot be told: the lane runs
    whole for any change to the workflow, and the other lanes are compared as usual."""
    twice = WORKFLOW + "  again:\n    steps:\n      - run: scripts/test.sh --remote -k again\n"
    assert _reached(lane, twice, twice.replace("ruff check .", "ruff check . --fix", 1)) == {"remote"}


def test_a_table_after_the_jobs_is_every_jobs_again(lane):
    assert _reached(lane, WORKFLOW + "env:\n  A: 1\n", WORKFLOW + "env:\n  A: 2\n") == EVERY


def test_the_real_workflow_has_one_job_for_every_lane():
    """Each lane's flag is one ``scripts/test.sh`` takes and one job of the real workflow passes, so a change to the
    workflow is always compared and never falls back to running everything; and every gate has a flag."""
    lane = _load("lane_needed")
    assert set(_lanes.LANE_FLAGS) == set(lane.GATES)
    parts = lane._workflow_parts((ROOT / CI).read_text(encoding="utf-8"))
    assert parts is not None
    script = (ROOT / "scripts" / "test.sh").read_text(encoding="utf-8")
    jobs = {}
    for gate, flag in _lanes.LANE_FLAGS.items():
        assert re.search(rf"^\s*{re.escape(flag)}\)", script, re.M), f"scripts/test.sh has no {flag} lane"
        jobs[gate] = lane._lane_job(parts[1], flag)
        assert jobs[gate] is not None, f"no one job of {CI} runs scripts/test.sh {flag}"
        assert not lane.ci_change_reaches(gate, *[(ROOT / CI).read_text(encoding="utf-8")] * 2)
    assert len(set(jobs.values())) == len(jobs), jobs


def _git(root: Path, *args: str) -> None:
    env = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t",
           "GIT_COMMITTER_EMAIL": "t@t"}
    subprocess.run(["git", *args], cwd=root, env=env, capture_output=True, text=True, check=True)


@pytest.fixture()
def repo(tmp_path):
    root = tmp_path / "repo"
    for rel in ("scripts/lane_needed.py", "scripts/change_scope.py", "tests/_lanes.py", CI):
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT / rel, root / rel)
    (root / "app.py").write_text("X = 1\n", encoding="utf-8")
    _git(root, "init", "-q", "-b", "main")
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", "base")
    return root


def _asked(root: Path, gate: str) -> subprocess.CompletedProcess:
    return subprocess.run(["python", "scripts/lane_needed.py", gate, "--base", "main"], cwd=root,
                          capture_output=True, text=True)


def _edit(root: Path, old: str, new: str) -> None:
    text = (root / CI).read_text(encoding="utf-8")
    assert old in text, old
    (root / CI).write_text(text.replace(old, new, 1), encoding="utf-8")


def test_the_real_command_runs_one_lane_whole_for_its_own_job(repo):
    """Through ``scripts/lane_needed.py`` itself, on the real workflow: the remote job's change runs the remote
    lane whole and no other lane."""
    _edit(repo, "scripts/test.sh --remote --junitxml", "scripts/test.sh --remote -x --junitxml")
    done = _asked(repo, "remote")
    assert done.returncode == 0 and "needed, whole" in done.stdout and "the job that runs this lane, remote" \
        in done.stdout, done.stdout + done.stderr
    for gate in ("nanowell-e2e", "nanowell-features", "public-data", "gl"):
        done = _asked(repo, gate)
        assert done.returncode == 3, (gate, done.stdout, done.stderr)


def test_the_real_command_runs_every_lane_for_a_change_to_the_plan_job(repo):
    """On the real workflow: the plan job runs no lane, so only its being compared with every job catches this."""
    _edit(repo, 'word = "whole" if', 'word = "false" if')
    for gate in ("fast", "nanowell-e2e", "nanowell-features", "remote", "public-data", "gl"):
        done = _asked(repo, gate)
        assert done.returncode == 0 and "the job that plans every lane" in done.stdout, \
            (gate, done.stdout, done.stderr)


def test_the_real_command_runs_every_lane_for_what_every_job_is_given(repo):
    _edit(repo, "cancel-in-progress: true", "cancel-in-progress: false")
    for gate in ("fast", "nanowell-e2e", "remote", "gl"):
        done = _asked(repo, gate)
        assert done.returncode == 0 and "needed, whole" in done.stdout, (gate, done.stdout, done.stderr)


@pytest.mark.parametrize("old, new, mixed", [
    ("scripts/test.sh --remote --junitxml", "scripts/test.sh --remote -x --junitxml", True),
    ("ruff check .", "ruff check . --statistics", False),
], ids=["a-lane-job", "the-lint-job"])
def test_a_workflow_change_is_a_harness_change_only_where_it_runs_a_lane_whole(repo, old, new, mixed):
    """``scripts/change_scope.py --harness-gate`` fails a branch that changes the harness with feature code because
    every lane then runs whole. A CI change that runs no lane whole costs nothing of the kind."""
    _edit(repo, old, new)
    (repo / "app.py").write_text("X = 2\n", encoding="utf-8")
    env = {k: v for k, v in os.environ.items() if k != "ALLWELL_HARNESS_WITH_FEATURE"}
    done = subprocess.run(["python", "scripts/change_scope.py", "--harness-gate", "--base", "main"], cwd=repo,
                          capture_output=True, text=True, env=env)
    assert done.returncode == (4 if mixed else 0), done.stdout + done.stderr
