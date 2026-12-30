"""CI asks the selector once, in one job, and a plan that is broken or silent runs the lanes rather than skipping them.

``.github/workflows/ci.yml``'s ``plan`` job computes every lane's answer (``scripts/lane_plan.py``) and publishes one
word a lane: ``false`` (nothing reached), ``true`` (the files the change reaches) or ``whole``. Each lane's job reads
its own word. Only ``false`` from a plan job that succeeded skips anything.

The workflow is read as text, since PyYAML is not installed where the fast lane runs on GitHub. The ``run:`` scripts
are then executed as GitHub runs them (``bash -e``), in a scratch repository, with the values GitHub would put in their
``env:``. What cannot be tested here is GitHub itself: that a job with a false ``if:`` is skipped, and that the plan
file arrives in the lane's job as an artifact.
"""
from __future__ import annotations

import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest
from tests import _lanes

ROOT = Path(__file__).resolve().parents[1]
CI = ".github/workflows/ci.yml"
LANES = tuple(_lanes.LANE_FLAGS)
GATED = tuple(lane for lane in LANES if lane != "fast")


def _load(name: str):
    spec = importlib.util.spec_from_file_location(f"{name}_asks_once", ROOT / "scripts" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


_SELECTOR = _load("lane_needed")
#: Each job's text by id, comment lines left out, as the selector reads the workflow.
JOBS = _SELECTOR._workflow_parts((ROOT / CI).read_text(encoding="utf-8"))[1]
#: The job that runs each lane.
JOB_OF = {lane: _SELECTOR._lane_job(JOBS, flag) for lane, flag in _lanes.LANE_FLAGS.items()}


def _steps(job: str) -> list[str]:
    body = JOBS[job].split("    steps:\n", 1)[1]
    return ["      - " + step for step in body.split("      - ")[1:]]


def _step(job: str, name: str) -> str:
    found = [step for step in _steps(job) if step.startswith(f"      - name: {name}")]
    assert len(found) == 1, f"job {job} has {len(found)} steps called {name!r}"
    return found[0]


def _run_block(step: str) -> str:
    return textwrap.dedent(step.split("        run: |\n", 1)[1])


def _env_block(step: str) -> dict[str, str]:
    block = step.split("        env:\n", 1)[1].split("        run:", 1)[0]
    return dict(line.strip().split(": ", 1) for line in block.splitlines() if line.strip())


def _job_if(job: str) -> str | None:
    found = re.search(r"^    if: \$\{\{ (.*) \}\}$", JOBS[job], re.M)
    return found.group(1) if found else None


def _how(lane: str) -> str:
    return _step(JOB_OF[lane], "How much of the lane?")


# ── the shape of the workflow ────────────────────────────────────────────────


def test_one_job_runs_the_selector_and_no_other_job_asks_it():
    assert [job for job, body in JOBS.items() if "scripts/lane_plan.py" in body] == ["plan"]
    assert [job for job, body in JOBS.items() if "scripts/lane_needed.py" in body] == []


def test_the_plan_job_installs_nothing():
    assert "pip install" not in JOBS["plan"] and "install_qt" not in JOBS["plan"]
    assert "fetch-depth: 0" in JOBS["plan"] and 'python-version: "3.11"' in JOBS["plan"]


def test_every_lane_has_an_output_the_plan_job_sets_and_its_job_reads():
    declared = dict(re.findall(r"^      ([a-z0-9-]+): \$\{\{ steps\.plan\.outputs\.([a-z0-9-]+) \}\}$",
                               JOBS["plan"], re.M))
    assert declared == {name: name for name in ("scope", *LANES)}
    for lane in LANES:
        assert _env_block(_how(lane)) == {
            "PLAN_RESULT": "${{ needs.plan.result }}", "PLAN": f"${{{{ needs.plan.outputs.{lane} }}}}",
            "BASE_REF": "${{ github.base_ref }}"}, lane


def test_every_job_that_runs_a_lane_needs_the_plan():
    for lane in LANES:
        assert "\n    needs: plan\n" in "\n" + JOBS[JOB_OF[lane]] + "\n", lane
    assert len(set(JOB_OF.values())) == len(LANES), JOB_OF


def _starts(job: str, result: str, word: str, cancelled: bool = False) -> bool:
    """The job's ``if:`` evaluated for a plan job that ended *result* and published *word* for every lane."""
    condition = _job_if(job)
    assert condition is not None, f"job {job} has no `if:`: a failed plan job would skip it"
    # A condition with no status function carries an implied success(), so a failed `needs` skips the job.
    assert "cancelled()" in condition or "always()" in condition, condition
    python = condition.replace("!cancelled()", str(not cancelled)).replace("&&", "and").replace("||", "or")
    python = python.replace("needs.plan.result", repr(result))
    python = re.sub(r"needs\.plan\.outputs\.[a-z0-9-]+", repr(word), python)
    return bool(eval(python, {"__builtins__": {}}))  # noqa: S307 — the repository's own workflow


@pytest.mark.parametrize("result, word, starts", [
    ("success", "false", False), ("success", "true", True), ("success", "whole", True), ("success", "", True),
    ("failure", "false", True), ("failure", "", True), ("skipped", "", True), ("cancelled", "false", True),
])
@pytest.mark.parametrize("lane", GATED)
def test_only_a_successful_plan_that_says_false_skips_a_gated_job(lane, result, word, starts):
    assert _starts(JOB_OF[lane], result, word) is starts
    assert _starts(JOB_OF[lane], result, word, cancelled=True) is False


@pytest.mark.parametrize("lane", GATED)
def test_a_gated_job_is_skipped_by_its_own_lanes_word(lane):
    assert re.findall(r"needs\.plan\.outputs\.([a-z0-9-]+)", _job_if(JOB_OF[lane])) == [lane]


def test_the_fast_lane_job_always_starts_and_skips_steps_instead():
    """A matrix job skipped by a job-level ``if:`` reports once under its unexpanded name, so the two required checks
    ``part 1 of 2`` and ``part 2 of 2`` would never report."""
    assert _job_if(JOB_OF["fast"]) == "!cancelled()"


def test_the_job_names_branch_protection_requires_are_unchanged():
    names = {job: re.search(r"^    name: (.*)$", body, re.M).group(1) for job, body in JOBS.items()}
    assert names == {
        "plan": "which lanes run", "lint": "ruff", "test": "pytest (fast lane, part ${{ matrix.shard }} of 2)",
        "nanowell": "pytest (nanowell detection, end to end)", "features": "pytest (nanowell pages and data)",
        "remote": "pytest (remote and HPC)", "public-data": "pytest (public data)",
        "agent": "pytest (agent server)", "gl": "pytest (GL)"}


def test_the_plan_file_is_uploaded_from_and_restored_to_where_the_selector_reads_it(monkeypatch):
    monkeypatch.delenv("TMPDIR", raising=False)
    stored = str(_load("lane_plan")._path({"any": "key"}).parent)
    upload = _step("plan", "Keep the plan for the lane jobs")
    assert "actions/upload-artifact@v4" in upload and f"path: {stored}\n" in upload + "\n"
    assert "name: lane-plan\n" in upload and "continue-on-error: true" in upload
    for lane in LANES:
        restore = _step(JOB_OF[lane], "Restore the plan")
        assert "actions/download-artifact@v4" in restore and f"path: {stored}" in restore.splitlines()[-1], lane
        assert "name: lane-plan\n" in restore and "continue-on-error: true" in restore, lane
        step_id = re.search(r"^        id: (\w+)$", _how(lane), re.M).group(1)
        assert f"if: steps.{step_id}.outputs.narrow == 'true'\n" in restore, lane
        steps = _steps(JOB_OF[lane])
        order = [steps.index(_how(lane)), steps.index(restore)]
        order.append(next(i for i, step in enumerate(steps) if f"scripts/test.sh {_lanes.LANE_FLAGS[lane]}" in step))
        assert order == sorted(order), lane


def test_the_fast_lane_installs_and_runs_only_when_its_step_says_run():
    for name in ("Install Qt system libraries", "Install Python dependencies", "Run fast lane"):
        assert "if: steps.much.outputs.run == 'true'\n" in _step("test", name), name


def test_a_gated_job_that_started_runs_its_lane_without_a_further_condition():
    for lane in GATED:
        conditions = [step for step in _steps(JOB_OF[lane]) if re.search(r"^        if:", step, re.M)]
        assert [step.splitlines()[0] for step in conditions] == ["      - name: Restore the plan"], lane


# ── the scripts, run ─────────────────────────────────────────────────────────


def _git(root: Path, *args: str) -> None:
    env = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t",
           "GIT_COMMITTER_EMAIL": "t@t"}
    subprocess.run(["git", *args], cwd=root, env=env, capture_output=True, text=True, check=True)


def _write(root: Path, rel: str, text: str) -> None:
    (root / rel).parent.mkdir(parents=True, exist_ok=True)
    (root / rel).write_text(text, encoding="utf-8")


#: In each gated lane's roster, a test file of the scratch repository that imports the lane's own module.
MEMBER = {lane: sorted(_lanes.GATES[lane][0][0])[0] for lane in GATED}


@pytest.fixture()
def repo(tmp_path):
    root = tmp_path / "repo"
    for rel in ("scripts/lane_needed.py", "scripts/lane_plan.py", "scripts/change_scope.py", "tests/_lanes.py",
                ".gitignore", CI):
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT / rel, root / rel)
    for lane in GATED:
        module = lane.replace("-", "_") + "_app"
        _write(root, f"{module}.py", "def f():\n    return 1\n")
        _write(root, f"tests/{MEMBER[lane]}", f"from {module} import f\n\n\ndef test_f():\n    assert f()\n")
    _write(root, "unread.py", "X = 1\n")
    _write(root, "version.py", '__version__ = "1.0.0"\n')
    _git(root, "init", "-q", "-b", "main")
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", "base")
    _git(root, "update-ref", "refs/remotes/origin/main", "main")
    _git(root, "checkout", "-q", "-b", "work")
    return root


def _change(root: Path, rel: str, text: str) -> None:
    _write(root, rel, text)
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", "change")


def _bash(root: Path, tmp_path: Path, script: str, **env: str) -> tuple[subprocess.CompletedProcess, dict, dict]:
    """*script* run as GitHub runs a step; with it, what it wrote to ``GITHUB_OUTPUT`` and ``GITHUB_ENV``."""
    for name in ("output", "env"):
        (tmp_path / name).write_text("", encoding="utf-8")
    (tmp_path / "runner").mkdir(exist_ok=True)
    base = {k: v for k, v in os.environ.items() if not k.startswith(("ALLWELL_", "GITHUB_"))}
    done = subprocess.run(
        ["bash", "-e", "-c", script], cwd=root, capture_output=True, text=True, timeout=120,
        env={**base, "PATH": f"{Path(sys.executable).parent}{os.pathsep}{base['PATH']}",
             "GITHUB_OUTPUT": str(tmp_path / "output"), "GITHUB_ENV": str(tmp_path / "env"),
             "RUNNER_TEMP": str(tmp_path / "runner"), "TMPDIR": str(tmp_path / "runner"), **env})
    read = {name: dict(line.split("=", 1) for line in (tmp_path / name).read_text().splitlines())
            for name in ("output", "env")}
    return done, read["output"], read["env"]


def _plan(root: Path, tmp_path: Path, event: str = "pull_request", full_ci: str = "false"):
    step = _step("plan", "Which lanes can this change reach?")
    assert set(_env_block(step)) == {"EVENT", "FULL_CI", "BASE_REF"}
    return _bash(root, tmp_path, _run_block(step), EVENT=event, FULL_CI=full_ci, BASE_REF="main")


def test_the_plan_step_names_the_lanes_the_change_reaches(repo, tmp_path):
    _change(repo, "remote_app.py", "def f():\n    return 2\n")
    done, output, _ = _plan(repo, tmp_path)
    assert done.returncode == 0, done.stdout + done.stderr
    assert output == {"scope": "code", "fast": "false", "nanowell-e2e": "false", "nanowell-features": "false",
                      "remote": "true", "public-data": "false", "gl": "false"}


def test_the_plan_step_says_false_for_every_lane_nothing_reaches(repo, tmp_path):
    _change(repo, "unread.py", "X = 2\n")
    done, output, _ = _plan(repo, tmp_path)
    assert done.returncode == 0, done.stdout + done.stderr
    assert output == {"scope": "code", **dict.fromkeys(LANES, "false")}


def test_the_plan_step_says_whole_for_a_harness_change(repo, tmp_path):
    _write(repo, "tests/requirements-dev.txt", "pytest\n")
    _change(repo, "unread.py", "X = 2\n")
    done, output, _ = _plan(repo, tmp_path)
    assert done.returncode == 0, done.stdout + done.stderr
    assert output == {"scope": "code", **dict.fromkeys(LANES, "whole")}


def test_a_base_that_cannot_be_compared_is_whole(repo, tmp_path):
    step = _step("plan", "Which lanes can this change reach?")
    done, output, _ = _bash(repo, tmp_path, _run_block(step), EVENT="pull_request", FULL_CI="false",
                            BASE_REF="no-such-branch")
    assert done.returncode == 0, done.stdout + done.stderr
    assert output == {"scope": "code", **dict.fromkeys(LANES, "whole")}


@pytest.mark.parametrize("event, full_ci", [("push", "false"), ("pull_request", "true")], ids=["push", "full-ci"])
def test_a_push_or_the_full_ci_label_is_whole_without_asking(repo, tmp_path, event, full_ci):
    (repo / "scripts" / "lane_plan.py").write_text("raise SystemExit(1)\n", encoding="utf-8")
    done, output, _ = _plan(repo, tmp_path, event, full_ci)
    assert done.returncode == 0, done.stdout + done.stderr
    assert output == {"scope": "code", **dict.fromkeys(LANES, "whole")}


@pytest.mark.parametrize("planner", ["raise SystemExit(1)\n", "print('not a plan')\n", "pass\n"],
                         ids=["crashes", "prints-no-json", "prints-nothing"])
def test_a_broken_selector_fails_the_plan_job_and_publishes_no_lane(repo, tmp_path, planner):
    """A failed job is what every lane's job runs whole for."""
    (repo / "scripts" / "lane_plan.py").write_text(planner, encoding="utf-8")
    done, output, _ = _plan(repo, tmp_path)
    assert done.returncode != 0
    assert set(output) <= {"scope"}, output


def test_a_docs_only_change_runs_the_fast_lanes_steps(repo, tmp_path):
    _change(repo, "CLAUDE.md", "words\n")
    done, output, _ = _plan(repo, tmp_path)
    assert done.returncode == 0, done.stdout + done.stderr
    assert (output["scope"], output["fast"], output["remote"]) == ("docs-only", "true", "false")


def test_a_version_only_change_skips_the_fast_lane(repo, tmp_path):
    _change(repo, "version.py", '__version__ = "1.0.1"\n')
    done, output, _ = _plan(repo, tmp_path)
    assert done.returncode == 0, done.stdout + done.stderr
    assert output == {"scope": "version-only", **dict.fromkeys(LANES, "false")}


_NARROW = ({"narrow": "true"}, {"ALLWELL_SCOPE_BASE": "origin/main"})
_WHOLE_LANE = ({}, {"ALLWELL_FULL_LANE": "1"})


@pytest.mark.parametrize("result, word, narrowed", [
    ("success", "true", True), ("success", "whole", False), ("success", "", False),
    ("failure", "true", False), ("failure", "false", False), ("skipped", "", False),
], ids=["selected", "whole", "output-empty", "plan-failed", "plan-failed-saying-false", "plan-skipped"])
@pytest.mark.parametrize("lane", GATED)
def test_a_gated_lane_is_narrowed_only_by_a_successful_plan_that_says_true(tmp_path, lane, result, word, narrowed):
    done, output, env = _bash(tmp_path, tmp_path, _run_block(_how(lane)), PLAN_RESULT=result, PLAN=word,
                              BASE_REF="main")
    assert done.returncode == 0, done.stdout + done.stderr
    assert (output, env) == (_NARROW if narrowed else _WHOLE_LANE)


@pytest.mark.parametrize("result, word, output_, env_", [
    ("success", "true", {"run": "true", "narrow": "true"}, {"ALLWELL_SCOPE_BASE": "origin/main"}),
    ("success", "false", {"run": "false"}, {}),
    ("success", "whole", {"run": "true"}, {"ALLWELL_FULL_LANE": "1"}),
    ("success", "", {"run": "true"}, {"ALLWELL_FULL_LANE": "1"}),
    ("failure", "false", {"run": "true"}, {"ALLWELL_FULL_LANE": "1"}),
    ("failure", "true", {"run": "true"}, {"ALLWELL_FULL_LANE": "1"}),
], ids=["selected", "nothing-reached", "whole", "output-empty", "plan-failed-saying-false", "plan-failed"])
def test_how_much_of_the_fast_lane(tmp_path, result, word, output_, env_):
    done, output, env = _bash(tmp_path, tmp_path, _run_block(_how("fast")), PLAN_RESULT=result, PLAN=word,
                              BASE_REF="main")
    assert done.returncode == 0, done.stdout + done.stderr
    assert (output, env) == (output_, env_)


def test_a_lanes_job_reads_the_stored_plan_and_does_not_select_again(repo, tmp_path):
    """The plan job's directory is carried to another, as the artifact is, and its answer for the remote lane is
    replaced there by a name no selection could give. The selector, asked as ``scripts/test.sh`` asks it in the
    lane's job, gives that name back: it read the file."""
    _change(repo, "remote_app.py", "def f():\n    return 2\n")
    done, output, _ = _plan(repo, tmp_path)
    assert done.returncode == 0, done.stdout + done.stderr
    carried = tmp_path / "lane-job" / "allwell-lane-plans"
    shutil.copytree(tmp_path / "runner" / "allwell-lane-plans", carried)
    (stored,) = carried.glob("*.json")
    plan = json.loads(stored.read_text(encoding="utf-8"))
    assert plan["gates"]["remote"]["files"] == [f"tests/{MEMBER['remote']}"]
    plan["gates"]["remote"].update(files=["tests/test_only_in_the_file.py"],
                                   why={"tests/test_only_in_the_file.py": "stored"})
    stored.write_text(json.dumps(plan), encoding="utf-8")
    done, _, env = _bash(repo, tmp_path, _run_block(_how("remote")), PLAN_RESULT="success", PLAN=output["remote"],
                         BASE_REF="main")
    asked = subprocess.run(
        [sys.executable, "scripts/lane_needed.py", "remote", "--files"], cwd=repo, capture_output=True, text=True,
        env={**{k: v for k, v in os.environ.items() if not k.startswith("ALLWELL_")}, **env,
             "TMPDIR": str(tmp_path / "lane-job")})
    assert asked.stdout.split() == ["tests/test_only_in_the_file.py"], asked.stdout + asked.stderr
    script = (ROOT / "scripts" / "test.sh").read_text(encoding="utf-8")
    assert 'python scripts/lane_needed.py "$GATE" --files' in script
    assert "python scripts/lane_needed.py fast --files" in script
