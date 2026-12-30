"""CI asks the selector once, in one job, and a plan that is broken or silent runs the lanes rather than skipping them.

``.github/workflows/ci.yml``'s ``plan`` job computes every lane's answer (``scripts/lane_plan.py``) and publishes one
word a lane: ``false`` (nothing reached), ``true`` (the files the change reaches) or ``whole``. Each lane's job reads
its own word. Only ``false`` from a plan job that succeeded skips anything. For ``true`` the plan job also writes the
lane's file list, which the lane's job hands to pytest; no lane job asks the selector, and one whose list did not
arrive runs its lane whole.

The workflow is read as text, since PyYAML is not installed where the fast lane runs on GitHub. The ``run:`` scripts
are then executed as GitHub runs them (``bash -e``), in a scratch repository, with the values GitHub would put in their
``env:``. What cannot be tested here is GitHub itself: that a job with a false ``if:`` is skipped, and that the file
lists arrive in the lane's job as an artifact.
"""
from __future__ import annotations

import importlib.util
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


def test_the_plan_step_is_given_these_values_and_no_others():
    assert _env_block(_step("plan", "Which lanes can this change reach?")) == {
        "EVENT": "${{ github.event_name }}",
        "FULL_CI": "${{ contains(github.event.pull_request.labels.*.name, 'full-ci') }}",
        "BASE_REF": "${{ github.base_ref }}",
        "GH_TOKEN": "${{ github.token }}",
        "REPOSITORY": "${{ github.repository }}",
        "NUMBER": "${{ github.event.number }}",
        "BEFORE": "${{ github.event.before }}"}


def test_the_plan_step_takes_nothing_from_github_inside_its_script():
    assert "${{" not in _run_block(_step("plan", "Which lanes can this change reach?"))


def test_the_plan_job_may_read_the_pull_request_and_the_runs_and_always_runs():
    assert "\n    permissions:\n      contents: read\n      pull-requests: read\n      actions: read\n    outputs:\n" in JOBS["plan"]
    assert not re.search(r"^    if:", JOBS["plan"], re.M)
    for name in ("Which lanes can this change reach?", "Keep the file lists for the lane jobs"):
        assert not re.search(r"^        if:", _step("plan", name), re.M), name


def _test_steps() -> dict[str, list[str]]:
    """Every step of every job that runs tests, by job."""
    return {job: found for job in JOBS
            if (found := [s for s in _steps(job) if "scripts/test.sh " in s or "-m pytest" in s]) and job != "plan"}


def test_no_job_or_test_step_may_fail_and_still_pass():
    assert set(_test_steps()) == {*JOB_OF.values(), "agent"}
    for job, body in JOBS.items():
        assert not re.search(r"^    continue-on-error:", body, re.M), job
    assert "continue-on-error" not in _step("plan", "Which lanes can this change reach?")
    for job, steps in _test_steps().items():
        for step in steps:
            assert "continue-on-error" not in step, (job, step.splitlines()[0])


@pytest.mark.parametrize("job", [*JOB_OF.values(), "agent"])
def test_every_job_gates_its_run_on_its_own_report(job):
    gated = [step for step in _test_steps()[job] if "--junitxml=" in step]
    assert len(gated) == 1, job
    (report,) = re.findall(r"--junitxml=(\S+)", gated[0])
    assert re.search(rf"^          python scripts/junit_gate\.py {re.escape(report)}$", gated[0], re.M), job


@pytest.mark.parametrize("job, name", [
    (JOB_OF["gl"], "ALLWELL_GL_REQUIRED"), (JOB_OF["public-data"], "ALLWELL_PUBLIC_DATA_REQUIRED"),
    ("agent", "ALLWELL_AGENT_REQUIRED"),
])
def test_a_job_that_must_not_skip_its_tests_says_so_where_it_runs_them(job, name):
    (step,) = [step for step in _test_steps()[job] if "--junitxml=" in step]
    assert _env_block(step)[name] == '"1"'


def test_every_lane_has_an_output_the_plan_job_sets_and_its_job_reads():
    declared = dict(re.findall(r"^      ([a-z0-9-]+): \$\{\{ steps\.plan\.outputs\.([a-z0-9-]+) \}\}$",
                               JOBS["plan"], re.M))
    assert declared == {name: name for name in ("scope", "base", *LANES)}
    for lane in LANES:
        scope = {"SCOPE": "${{ needs.plan.outputs.scope }}"} if lane == "fast" else {}
        assert _env_block(_how(lane)) == {
            "PLAN_RESULT": "${{ needs.plan.result }}", "PLAN": f"${{{{ needs.plan.outputs.{lane} }}}}",
            "BASE": "${{ needs.plan.outputs.base }}", **scope}, lane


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


def _run_step(lane: str) -> str:
    flag = f"scripts/test.sh {_lanes.LANE_FLAGS[lane]} "
    found = [step for step in _steps(JOB_OF[lane]) if flag in step]
    assert len(found) == 1, (lane, len(found))
    return found[0]


def test_the_file_lists_are_uploaded_and_fetched_from_one_place():
    upload = _step("plan", "Keep the file lists for the lane jobs")
    assert "actions/upload-artifact@v4" in upload and "path: ${{ runner.temp }}/lane-files\n" in upload + "\n"
    assert "name: lane-files\n" in upload and "continue-on-error: true" in upload and "overwrite: true" in upload
    for lane in LANES:
        fetch = _step(JOB_OF[lane], "Fetch the lane's file list")
        assert "actions/download-artifact@v4" in fetch and "path: ${{ runner.temp }}/lane-files" in fetch, lane
        assert "name: lane-files\n" in fetch and "continue-on-error: true" in fetch, lane
        step_id = re.search(r"^        id: (\w+)$", _how(lane), re.M).group(1)
        assert f"if: steps.{step_id}.outputs.narrow == 'true'\n" in fetch, lane
        assert f"NARROW: ${{{{ steps.{step_id}.outputs.narrow }}}}\n" in _run_step(lane), lane
        assert f'list="$RUNNER_TEMP/lane-files/{lane}.txt"' in _run_step(lane), lane
        steps = _steps(JOB_OF[lane])
        order = [steps.index(_how(lane)), steps.index(fetch), steps.index(_run_step(lane))]
        assert order == sorted(order), lane


def test_no_lane_job_keeps_or_asks_the_selector():
    for lane in LANES:
        assert "lane_needed" not in JOBS[JOB_OF[lane]] and "lane_plan" not in JOBS[JOB_OF[lane]], lane


def test_the_fast_lane_installs_and_runs_only_when_its_step_says_run():
    for name in ("Install Qt system libraries", "Install Python dependencies", "Run fast lane"):
        assert "if: steps.much.outputs.run == 'true'\n" in _step("test", name), name


def test_a_gated_job_that_started_runs_its_lane_without_a_further_condition():
    for lane in GATED:
        conditions = [step for step in _steps(JOB_OF[lane]) if re.search(r"^        if:", step, re.M)]
        assert [step.splitlines()[0] for step in conditions] == ["      - name: Fetch the lane's file list"], lane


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
                "scripts/merge_scope.py", "util/__init__.py", "util/bounded_run.py", "util/aw_safe.py", ".gitignore", CI):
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


def _gh(tmp_path: Path, answer: str) -> None:
    """A ``gh`` that runs *answer* for the labels of pull request 7 of ``o/r`` with a token, and fails otherwise."""
    _write(tmp_path, "stub/gh", '#!/bin/sh\necho "$@" >> ' + str(tmp_path / "gh-asked") + "\n"
           '[ "$*" = "api repos/o/r/pulls/7 --jq .labels[].name" ] && [ "$GH_TOKEN" = t ] || exit 9\n' + answer + "\n")
    (tmp_path / "stub" / "gh").chmod(0o755)


def _bash(root: Path, tmp_path: Path, script: str, **env: str) -> tuple[subprocess.CompletedProcess, dict, dict]:
    """*script* run as GitHub runs a step; with it, what it wrote to ``GITHUB_OUTPUT`` and ``GITHUB_ENV``."""
    for name in ("output", "env"):
        (tmp_path / name).write_text("", encoding="utf-8")
    (tmp_path / "runner").mkdir(exist_ok=True)
    base = {k: v for k, v in os.environ.items() if not k.startswith(("ALLWELL_", "GITHUB_", "GH_"))}
    if not (tmp_path / "stub" / "gh").exists():
        _gh(tmp_path, "true")                   # never the real gh: it would ask GitHub
    done = subprocess.run(
        ["bash", "-e", "-c", script], cwd=root, capture_output=True, text=True, timeout=120,
        env={**base, "PATH": os.pathsep.join([str(tmp_path / "stub"), str(Path(sys.executable).parent), base["PATH"]]),
             "GITHUB_OUTPUT": str(tmp_path / "output"), "GITHUB_ENV": str(tmp_path / "env"),
             "RUNNER_TEMP": str(tmp_path / "runner"), "TMPDIR": str(tmp_path / "runner"), **env})
    read = {name: dict(line.split("=", 1) for line in (tmp_path / name).read_text().splitlines())
            for name in ("output", "env")}
    return done, read["output"], read["env"]


def _plan(root: Path, tmp_path: Path, event: str = "pull_request", full_ci: str = "false", base: str = "main",
          script: str = ""):
    """The plan step run with the values GitHub would give it; *script* goes before it."""
    step = _step("plan", "Which lanes can this change reach?")
    return _bash(root, tmp_path, script + _run_block(step), EVENT=event, FULL_CI=full_ci, BASE_REF=base,
                 GH_TOKEN="t", REPOSITORY="o/r", NUMBER="7", BEFORE="")


def _lists(tmp_path: Path) -> dict[str, list[str]]:
    return {path.stem: path.read_text(encoding="utf-8").split()
            for path in (tmp_path / "runner" / "lane-files").glob("*.txt")}


def test_the_plan_step_names_the_lanes_the_change_reaches(repo, tmp_path):
    _change(repo, "remote_app.py", "def f():\n    return 2\n")
    done, output, _ = _plan(repo, tmp_path)
    assert done.returncode == 0, done.stdout + done.stderr
    assert output == {"scope": "code", "base": "origin/main", "fast": "false", "nanowell-e2e": "false", "nanowell-features": "false",
                      "remote": "true", "public-data": "false", "gl": "false"}
    assert _lists(tmp_path) == {"remote": [f"tests/{MEMBER['remote']}"]}


def test_the_plan_step_says_false_for_every_lane_nothing_reaches(repo, tmp_path):
    _change(repo, "unread.py", "X = 2\n")
    done, output, _ = _plan(repo, tmp_path)
    assert done.returncode == 0, done.stdout + done.stderr
    assert output == {"scope": "code", "base": "origin/main", **dict.fromkeys(LANES, "false")}
    assert _lists(tmp_path) == {}


def test_the_plan_step_says_whole_for_a_harness_change(repo, tmp_path):
    _write(repo, "tests/requirements-dev.txt", "pytest\n")
    _change(repo, "unread.py", "X = 2\n")
    done, output, _ = _plan(repo, tmp_path)
    assert done.returncode == 0, done.stdout + done.stderr
    assert output == {"scope": "code", "base": "origin/main", **dict.fromkeys(LANES, "whole")}


def test_a_base_that_cannot_be_compared_is_whole(repo, tmp_path):
    done, output, _ = _plan(repo, tmp_path, base="no-such-branch")
    assert done.returncode == 0, done.stdout + done.stderr
    assert output == {"scope": "code", "base": "origin/no-such-branch", **dict.fromkeys(LANES, "whole")}


def test_a_git_listing_that_fails_in_the_plan_job_runs_every_lane_whole(repo, tmp_path):
    """The real selector, with a ``git`` whose ``ls-files`` fails: it answers "could not decide" and exits 0, so it is
    the published words, not the job's result, that have to say whole. An empty listing read as "nothing reached"
    would skip every lane."""
    _change(repo, "unread.py", "X = 2\n")
    shim = tmp_path / "bin" / "git"
    _write(tmp_path, "bin/git", '#!/bin/sh\nfor a in "$@"; do [ "$a" = ls-files ] && exit 128; done\n'
                                f'exec {shutil.which("git")} "$@"\n')
    shim.chmod(0o755)
    done, output, _ = _plan(repo, tmp_path, script=f'export PATH="{shim.parent}:$PATH"\n')
    assert done.returncode == 0, done.stdout + done.stderr
    assert output == {"scope": "code", "base": "origin/main", **dict.fromkeys(LANES, "whole")}
    assert _lists(tmp_path) == {}


@pytest.mark.parametrize("event, full_ci", [("push", "false"), ("pull_request", "true")], ids=["push", "full-ci"])
def test_a_push_or_the_full_ci_label_is_whole_without_asking(repo, tmp_path, event, full_ci):
    (repo / "scripts" / "lane_plan.py").write_text("raise SystemExit(1)\n", encoding="utf-8")
    done, output, _ = _plan(repo, tmp_path, event, full_ci)
    assert done.returncode == 0, done.stdout + done.stderr
    assert output == {"scope": "code", **dict.fromkeys(LANES, "whole")}


_HAS_LABEL = "echo minor; echo full-ci"


@pytest.mark.parametrize("payload, answer, whole, warned", [
    ("false", _HAS_LABEL, True, False), ("true", "echo minor", True, False), ("false", "echo minor", False, False),
    ("false", "true", False, False), ("false", "echo full-ci-later; echo not-full-ci", False, False),
    ("false", "exit 1", False, True), ("true", "exit 1", True, False), ("false", "echo full-ci; exit 1", False, True),
], ids=["only-the-api", "only-the-event", "neither", "no-labels", "names-that-contain-it", "gh-fails",
        "gh-fails-and-the-event-has-it", "gh-answers-and-fails"])
def test_the_full_ci_label_is_read_from_the_event_and_from_the_api(repo, tmp_path, payload, answer, whole, warned):
    _change(repo, "unread.py", "X = 2\n")
    _gh(tmp_path, answer)
    done, output, _ = _plan(repo, tmp_path, full_ci=payload)
    assert done.returncode == 0, done.stdout + done.stderr
    selected = {} if whole else {"base": "origin/main"}
    assert output == {"scope": "code", **selected, **dict.fromkeys(LANES, "whole" if whole else "false")}
    assert ("::warning::the labels could not be read" in done.stdout) is warned, done.stdout


def test_a_push_asks_nothing_about_labels(repo, tmp_path):
    done, _, _ = _plan(repo, tmp_path, event="push")
    assert done.returncode == 0 and not (tmp_path / "gh-asked").exists(), done.stdout + done.stderr


@pytest.mark.parametrize("classifier", [
    "raise SystemExit(1)\n", "print('docs-only')\nraise SystemExit(1)\n", "print('everything')\n", "pass\n",
], ids=["crashes", "answers-and-crashes", "an-unknown-word", "says-nothing"])
def test_a_classifier_that_cannot_say_counts_the_change_as_code(repo, tmp_path, classifier):
    _change(repo, "remote_app.py", "def f():\n    return 2\n")
    _write(repo, "scripts/change_scope.py", classifier)
    _git(repo, "commit", "-q", "-am", "classifier")
    _git(repo, "update-ref", "refs/remotes/origin/main", "HEAD~1")
    done, output, _ = _plan(repo, tmp_path, base="main")
    assert done.returncode == 0, done.stdout + done.stderr
    assert output["scope"] == "code", output


def _stored_plan(repo: Path, **gates: dict) -> None:
    """A ``scripts/lane_plan.py`` that prints *gates* as the plan."""
    _write(repo, "scripts/lane_plan.py", f"import json\nprint(json.dumps({{'gates': {gates!r}}}))\n")


def test_the_log_says_why_each_lane_runs_or_does_not_and_the_output_holds_words_only(repo, tmp_path):
    files = [f"tests/test_{i:02d}.py" for i in range(17)]
    _stored_plan(repo, **{
        "fast": {"files": [], "whole": "a harness file changed", "why": {}},
        "remote": {"files": files, "whole": None, "why": {name: f"reason {name}" for name in files}},
        "gl": {"files": [], "whole": None, "why": {}}})
    done, output, _ = _plan(repo, tmp_path)
    assert done.returncode == 0, done.stdout + done.stderr
    assert output == {"scope": "code", "base": "origin/main", "fast": "whole", "remote": "true", "gl": "false"}
    written = (tmp_path / "output").read_text(encoding="utf-8").splitlines()
    assert all(re.fullmatch(r"[a-z0-9-]+=[a-z-]+|base=origin/main", line) for line in written), written
    log = done.stderr.splitlines()
    assert "fast: whole, 0 test files, whole: a harness file changed" in log
    assert "remote: true, 17 test files" in log and "gl: false, 0 test files" in log
    at = log.index("remote: true, 17 test files")
    assert log[at + 1:at + 17] == [f"   {name}  [reason {name}]" for name in files[:15]] + ["   … and 2 more"]


@pytest.mark.parametrize("scope, says", [("docs-only", "the docs lane"), ("version-only", "no tests")])
def test_the_log_says_what_the_fast_lane_runs_and_not_the_selection_it_ignores(repo, tmp_path, scope, says):
    _write(repo, "scripts/change_scope.py", f"print({scope!r})\n")
    _stored_plan(repo, fast={"files": ["tests/test_x.py"], "whole": None, "why": {"tests/test_x.py": "reached"}})
    done, _, _ = _plan(repo, tmp_path)
    assert done.returncode == 0, done.stderr
    assert f"fast: a {scope} change, {says}" in done.stderr.splitlines()
    assert "test_x.py" not in done.stderr


def test_a_reason_of_several_lines_is_logged_on_one(repo, tmp_path):
    """A line of the log that starts with ``::`` is a command to the runner."""
    said = "could not decide (X: a\n::set-output name=gl::false\n)"
    _stored_plan(repo, gl={"files": [], "whole": said, "why": {}},
                 remote={"files": ["tests/test_x.py"], "whole": None, "why": {"tests/test_x.py": "b\n::warning::c"}})
    done, _, _ = _plan(repo, tmp_path)
    assert done.returncode == 0, done.stderr
    log = done.stderr.splitlines()
    assert "gl: whole, 0 test files, whole: could not decide (X: a ::set-output name=gl::false )" in log
    assert "   tests/test_x.py  [b ::warning::c]" in log
    assert not [line for line in log if line.lstrip().startswith("::")]


@pytest.mark.parametrize("broken", [
    {"files": ["tests/test_x.py"], "whole": None},          # no reasons
    {"files": ["tests/test_x.py"], "whole": None, "why": {}},
    {"whole": None, "why": {}},
], ids=["no-why", "a-file-with-no-reason", "no-files"])
def test_one_malformed_gate_publishes_no_lane(repo, tmp_path, broken):
    good = {"files": ["tests/test_y.py"], "whole": None, "why": {"tests/test_y.py": "changed"}}
    _stored_plan(repo, fast=good, remote=broken, gl=good)
    done, output, _ = _plan(repo, tmp_path)
    assert done.returncode != 0, done.stdout + done.stderr
    assert output == {"scope": "code", "base": "origin/main"}, output
    assert _lists(tmp_path) == {}


@pytest.mark.parametrize("planner", [
    "raise SystemExit(1)\n", "print('not a plan')\n", "pass\n",
    "import subprocess\nraise subprocess.CalledProcessError(128, ['git', 'ls-files'])\n",
], ids=["crashes", "prints-no-json", "prints-nothing", "git-cannot-list-files"])
def test_a_broken_selector_fails_the_plan_job_and_publishes_no_lane(repo, tmp_path, planner):
    """A failed job is what every lane's job runs whole for."""
    (repo / "scripts" / "lane_plan.py").write_text(planner, encoding="utf-8")
    done, output, _ = _plan(repo, tmp_path)
    assert done.returncode != 0
    assert set(output) <= {"scope", "base"}, output


def test_a_docs_only_change_runs_the_fast_lanes_steps(repo, tmp_path):
    _change(repo, "CLAUDE.md", "words\n")
    done, output, _ = _plan(repo, tmp_path)
    assert done.returncode == 0, done.stdout + done.stderr
    assert (output["scope"], output["fast"], output["remote"]) == ("docs-only", "true", "false")


def test_a_version_only_change_skips_the_fast_lane(repo, tmp_path):
    _change(repo, "version.py", '__version__ = "1.0.1"\n')
    done, output, _ = _plan(repo, tmp_path)
    assert done.returncode == 0, done.stdout + done.stderr
    assert output == {"scope": "version-only", "base": "origin/main", **dict.fromkeys(LANES, "false")}


_NARROW = ({"narrow": "true"}, {"ALLWELL_SCOPE_BASE": "abc123"})
_WHOLE_LANE = ({}, {"ALLWELL_FULL_LANE": "1"})


@pytest.mark.parametrize("result, word, narrowed", [
    ("success", "true", True), ("success", "whole", False), ("success", "", False),
    ("failure", "true", False), ("failure", "false", False), ("skipped", "", False),
], ids=["selected", "whole", "output-empty", "plan-failed", "plan-failed-saying-false", "plan-skipped"])
@pytest.mark.parametrize("lane", GATED)
def test_a_gated_lane_is_narrowed_only_by_a_successful_plan_that_says_true(tmp_path, lane, result, word, narrowed):
    done, output, env = _bash(tmp_path, tmp_path, _run_block(_how(lane)), PLAN_RESULT=result, PLAN=word,
                              BASE="abc123")
    assert done.returncode == 0, done.stdout + done.stderr
    assert (output, env) == (_NARROW if narrowed else _WHOLE_LANE)


@pytest.mark.parametrize("result, word, scope, output_, env_", [
    ("success", "true", "code", {"run": "true", "narrow": "true"}, {"ALLWELL_SCOPE_BASE": "abc123"}),
    ("success", "true", "docs-only", {"run": "true"}, {"ALLWELL_SCOPE_BASE": "abc123"}),
    ("success", "false", "code", {"run": "false"}, {}),
    ("success", "whole", "code", {"run": "true"}, {"ALLWELL_FULL_LANE": "1"}),
    ("success", "", "code", {"run": "true"}, {"ALLWELL_FULL_LANE": "1"}),
    ("failure", "false", "code", {"run": "true"}, {"ALLWELL_FULL_LANE": "1"}),
    ("failure", "true", "code", {"run": "true"}, {"ALLWELL_FULL_LANE": "1"}),
], ids=["selected", "docs-only", "nothing-reached", "whole", "output-empty", "plan-failed-saying-false", "plan-failed"])
def test_how_much_of_the_fast_lane(tmp_path, result, word, scope, output_, env_):
    done, output, env = _bash(tmp_path, tmp_path, _run_block(_how("fast")), PLAN_RESULT=result, PLAN=word,
                              SCOPE=scope, BASE="abc123")
    assert done.returncode == 0, done.stdout + done.stderr
    assert (output, env) == (output_, env_)


# ── the step that runs a lane ────────────────────────────────────────────────


def _stub_test_sh(root: Path) -> None:
    """A ``scripts/test.sh`` that only says what it was given, and a gate that passes."""
    _write(root, "scripts/test.sh", '#!/bin/sh\necho "full=${ALLWELL_FULL_LANE:-} args=$*"\n')
    (root / "scripts" / "test.sh").chmod(0o755)
    _write(root, "scripts/junit_gate.py", "")


def _run_lane_step(root: Path, lane: str, narrow: str):
    script = _run_block(_run_step(lane))
    return _bash(root, root, script, NARROW=narrow)[0]


@pytest.mark.parametrize("lane", LANES)
def test_a_lane_hands_pytest_its_list_and_keeps_the_selector_out(tmp_path, lane):
    _stub_test_sh(tmp_path)
    listed = tmp_path / "runner" / "lane-files" / f"{lane}.txt"
    _write(tmp_path, f"runner/lane-files/{lane}.txt", "tests/test_x.py\n")
    done = _run_lane_step(tmp_path, lane, "true")
    assert done.returncode == 0, done.stdout + done.stderr
    (said,) = [line for line in done.stdout.splitlines() if line.startswith("full=")]
    assert said.startswith(f"full=1 args={_lanes.LANE_FLAGS[lane]} --junitxml="), said
    assert said.endswith(f" -p tests._lane_files --lane-files={listed}"), said
    assert "::warning::" not in done.stdout


@pytest.mark.parametrize("present", [None, ""], ids=["no-list", "an-empty-list"])
@pytest.mark.parametrize("lane", LANES)
def test_a_lane_whose_list_did_not_arrive_runs_whole(tmp_path, lane, present):
    _stub_test_sh(tmp_path)
    if present is not None:
        _write(tmp_path, f"runner/lane-files/{lane}.txt", present)
    done = _run_lane_step(tmp_path, lane, "true")
    assert done.returncode == 0, done.stdout + done.stderr
    assert "::warning::" in done.stdout
    (said,) = [line for line in done.stdout.splitlines() if line.startswith("full=")]
    assert said.startswith("full=1 ") and "--lane-files" not in said, said


@pytest.mark.parametrize("lane", LANES)
def test_a_lane_that_is_not_narrowed_is_left_as_its_first_step_set_it(tmp_path, lane):
    """Whole (``ALLWELL_FULL_LANE`` from the earlier step) or, for a docs-only change, narrowed by the script itself:
    either way this step adds nothing."""
    _stub_test_sh(tmp_path)
    done = _run_lane_step(tmp_path, lane, "")
    (said,) = [line for line in done.stdout.splitlines() if line.startswith("full=")]
    assert said.startswith("full= ") and "--lane-files" not in said, done.stdout + done.stderr


def test_the_real_test_script_runs_the_handed_list_and_asks_no_selector(repo, tmp_path):
    """The plan job's own list for the remote lane, through ``scripts/test.sh`` and pytest. The script also hands
    pytest the lane's whole roster; the list given last is the one that counts, so a second roster file, which fails,
    must not run. The selector is replaced by one that fails the run if anything asks it."""
    _change(repo, "remote_app.py", "def f():\n    return 2\n")
    done, output, _ = _plan(repo, tmp_path)
    assert done.returncode == 0 and output["remote"] == "true", done.stdout + done.stderr
    for rel in ("scripts/test.sh", "scripts/junit_gate.py", "tests/_lane_files.py"):
        shutil.copy2(ROOT / rel, repo / rel)
    _write(repo, "tests/__init__.py", "")
    _write(repo, "tests/conftest.py", "import pytest\n\n\ndef pytest_collection_modifyitems(items):\n"
                                      "    for item in items:\n        item.add_marker('remote_lane')\n")
    other = sorted(_lanes.GATES["remote"][0][0])[1]
    _write(repo, f"tests/{other}", "def test_not_selected():\n    assert False, 'ran'\n")
    selector = (repo / "scripts" / "lane_needed.py").read_text(encoding="utf-8")
    trap = f"def select(*_a, **_k):\n    open({str(tmp_path / 'asked')!r}, 'w').close()\n    raise SystemExit(9)\n\n\n"
    main = 'if __name__ == "__main__":'
    before, found, after = selector.rpartition(main)
    assert found and "raise SystemExit" in after
    _write(repo, "scripts/lane_needed.py", before + trap + found + after)
    held = {k: os.environ[k] for k in ("ALLWELL_TEST_GATE_HELD",) if k in os.environ}
    ran = _bash(repo, tmp_path, _run_block(_run_step("remote")), NARROW="true", ALLWELL_TEST_WORKERS="0", **held)[0]
    assert ran.returncode == 0, ran.stdout + ran.stderr
    assert "1 passed" in ran.stdout, ran.stdout + ran.stderr
    assert not (tmp_path / "asked").exists()
