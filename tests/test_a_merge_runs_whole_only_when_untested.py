"""A push to ``main`` selects against ``HEAD^1`` only for a merge that was tested; everything else runs whole.

``scripts/merge_scope.py`` answers from the history alone, so every case here is a history built with real ``git``
commands, each one chosen so that a rule missing one condition answers it differently. The ``plan`` job's step is then
run as GitHub runs it (``tests/test_ci_asks_the_plan_once.py``'s helpers) for each event. What cannot be tested here is
GitHub: the values it puts in ``github.event.before``, and how it treats the concurrency group.
"""
from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

from tests.test_ci_asks_the_plan_once import (CI, GATED, LANES, MEMBER, ROOT, _bash, _env_block, _git, _how, _load,
                                              _lists, _run_block, _step, _write, repo)  # noqa: F401 — repo: a fixture

SCOPE = _load("merge_scope")


def _out(root: Path, *args: str) -> str:
    return subprocess.run(["git", *args], cwd=root, capture_output=True, text=True, check=True).stdout.strip()


def _commit(root: Path, rel: str, text: str, message: str = "change") -> str:
    _write(root, rel, text)
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", message)
    return _out(root, "rev-parse", "HEAD")


def _merge(root: Path, branch: str = "work") -> str:
    """*branch* merged into ``main`` with a merge commit; what ``main`` was at before."""
    _git(root, "checkout", "-q", "main")
    before = _out(root, "rev-parse", "HEAD")
    _git(root, "merge", "-q", "--no-ff", "-m", f"merge {branch}", branch)
    return before


@pytest.fixture()
def history(tmp_path):
    """``main`` with one commit, and ``work`` cut from its tip with one commit, checked out."""
    root = tmp_path / "history"
    root.mkdir()
    _git(root, "init", "-q", "-b", "main")
    _commit(root, "a.py", "A = 1\n", "base")
    _git(root, "checkout", "-q", "-b", "work")
    _commit(root, "b.py", "B = 1\n")
    return root


def _asked(root: Path, before: str | None) -> tuple[bool, str]:
    return SCOPE.merge_was_tested("HEAD", root, before=before)


TESTED = (True, "the merged branch held the tip of main and the merge changed nothing in it")


def _refused(root: Path, before: str | None, reason: str) -> None:
    tested, said = _asked(root, before)
    assert (tested, said.startswith(reason)) == (False, True), said


LACKED = "the merged branch did not hold the tip of main"
EDITED = "the merge's tree is not the merged branch's tree"
SHAPE = "not a two-parent merge"
MORE = "the push holds more than this merge"


def test_a_branch_cut_from_the_tip_is_tested(history):
    before = _merge(history)
    assert _asked(history, before) == TESTED
    assert _asked(history, None) == TESTED


def test_a_branch_main_moved_past_is_not_tested(history):
    _git(history, "checkout", "-q", "main")
    _commit(history, "c.py", "C = 1\n")
    before = _merge(history)
    _refused(history, before, LACKED)


def test_a_branch_that_merged_main_into_itself_first_is_tested(history):
    _git(history, "checkout", "-q", "main")
    _commit(history, "c.py", "C = 1\n")
    _git(history, "checkout", "-q", "work")
    _git(history, "merge", "-q", "--no-ff", "-m", "update", "main")
    before = _merge(history)
    assert _asked(history, before) == TESTED


def test_equal_trees_do_not_make_a_branch_that_lacked_the_tip_tested(history):
    """``main`` gained the very change the branch also made: the merged tree is the branch's, which CI never built
    on this ``main``."""
    _commit(history, "c.py", "C = 1\n")
    _git(history, "checkout", "-q", "main")
    _commit(history, "c.py", "C = 1\n", "the same change")
    before = _merge(history)
    assert _out(history, "rev-parse", "HEAD^{tree}") == _out(history, "rev-parse", "work^{tree}")
    _refused(history, before, LACKED)


def test_a_merge_edited_while_it_was_made_is_not_tested(history):
    _git(history, "checkout", "-q", "main")
    before = _out(history, "rev-parse", "HEAD")
    _git(history, "merge", "-q", "--no-ff", "--no-commit", "work")
    _commit(history, "a.py", "A = 2\n", "merge, edited")
    assert len(_out(history, "rev-list", "--parents", "-n", "1", "HEAD").split()) == 3
    _refused(history, before, EDITED)


def test_a_squash_merge_is_not_tested(history):
    _git(history, "checkout", "-q", "main")
    before = _out(history, "rev-parse", "HEAD")
    _git(history, "merge", "-q", "--squash", "work")
    _git(history, "commit", "-q", "-m", "squashed")
    assert _out(history, "rev-parse", "HEAD^{tree}") == _out(history, "rev-parse", "work^{tree}")
    _refused(history, before, SHAPE)


def test_a_direct_commit_is_not_tested(history):
    _git(history, "checkout", "-q", "main")
    before = _out(history, "rev-parse", "HEAD")
    _commit(history, "c.py", "C = 1\n")
    _refused(history, before, SHAPE)


def test_an_octopus_merge_is_not_tested_though_its_first_two_parents_would_be(history):
    _git(history, "checkout", "-q", "-b", "other", "main")
    other = _commit(history, "c.py", "C = 1\n")
    _git(history, "checkout", "-q", "main")
    before = _out(history, "rev-parse", "HEAD")
    merged = _out(history, "-c", "user.name=t", "-c", "user.email=t@t", "commit-tree", "work^{tree}",
                  "-p", "main", "-p", "work", "-p", other, "-m", "octopus")
    _git(history, "reset", "-q", "--hard", merged)
    _refused(history, before, SHAPE)


def test_a_push_of_two_merges_is_not_tested(history):
    """Each merge alone would be; selecting against ``HEAD^1`` would leave the first one's changes out."""
    first_before = _merge(history)
    _git(history, "checkout", "-q", "-b", "second")
    _commit(history, "c.py", "C = 1\n")
    second_before = _merge(history, "second")
    _refused(history, first_before, MORE)
    assert _asked(history, second_before) == TESTED


@pytest.mark.parametrize("before, reason", [
    ("", "the push does not say what main was at before it"),
    ("0" * 40, "git could not answer: "),
    ("f" * 40, "git could not answer: "),
], ids=["empty", "a-new-branch", "a-commit-that-is-not-here"])
def test_a_push_that_cannot_say_where_main_was_is_not_tested(history, before, reason):
    _merge(history)
    _refused(history, before, reason)


def _object(root: Path, rev: str) -> Path:
    sha = _out(root, "rev-parse", rev)
    return root / ".git" / "objects" / sha[:2] / sha[2:]


@pytest.mark.parametrize("missing", ["HEAD^2", "HEAD^1", "HEAD^2^{tree}"])
def test_an_object_that_cannot_be_read_is_not_tested_and_raises_nothing(history, missing):
    _merge(history)
    _git(history, "branch", "-q", "-D", "work")
    _object(history, missing).unlink()
    _refused(history, None, "git could not answer: ")


def test_a_shallow_checkout_is_not_tested(history, tmp_path):
    _merge(history)
    shallow = tmp_path / "shallow"
    subprocess.run(["git", "clone", "-q", "--depth", "1", history.as_uri(), str(shallow)], check=True)
    _refused(shallow, None, SHAPE)


def test_no_git_and_no_repository_are_not_tested(history, tmp_path, monkeypatch):
    _refused(tmp_path / "nowhere", None, "git could not answer: ")
    monkeypatch.setenv("PATH", "")
    _refused(history, None, "git could not answer: ")


@pytest.mark.parametrize("moved, status, said", [
    (False, 0, "merge scope: tested — "), (True, SCOPE.UNTESTED, "merge scope: not tested — " + LACKED),
], ids=["tested", "not-tested"])
def test_the_command_line_answers_by_its_status(history, moved, status, said):
    if moved:
        _git(history, "checkout", "-q", "main")
        _commit(history, "c.py", "C = 1\n")
    before = _merge(history)
    _write(history, "scripts/merge_scope.py", (ROOT / "scripts" / "merge_scope.py").read_text(encoding="utf-8"))
    done = subprocess.run([sys.executable, "scripts/merge_scope.py", "--before", before], cwd=history,
                          capture_output=True, text=True)
    assert (done.returncode, done.stdout.startswith(said)) == (status, True), done.stdout + done.stderr
    assert SCOPE.UNTESTED == 3


def test_the_command_line_will_not_answer_without_before(history):
    _merge(history)
    _write(history, "scripts/merge_scope.py", (ROOT / "scripts" / "merge_scope.py").read_text(encoding="utf-8"))
    done = subprocess.run([sys.executable, "scripts/merge_scope.py"], cwd=history, capture_output=True, text=True)
    assert done.returncode not in (0, SCOPE.UNTESTED), done.stdout + done.stderr


# ── the plan job's step, run for each event ──────────────────────────────────

WHOLE = {"scope": "code", **dict.fromkeys(LANES, "whole")}


def _pushed(root: Path, branch: str = "work") -> tuple[str, str]:
    """*branch* merged and pushed: ``(before, HEAD^1)``. ``origin/main`` is the merge itself, as in a checkout of a
    push, so a selection against it would find nothing changed."""
    before = _merge(root, branch)
    _git(root, "update-ref", "refs/remotes/origin/main", "main")
    return before, _out(root, "rev-parse", "HEAD^1")


def _plan(root: Path, tmp_path: Path, event: str, before: str = "", full_ci: str = "false", base_ref: str = ""):
    step = _step("plan", "Which lanes can this change reach?")
    assert _env_block(step) == {
        "EVENT": "${{ github.event_name }}", "BASE_REF": "${{ github.base_ref }}",
        "FULL_CI": "${{ contains(github.event.pull_request.labels.*.name, 'full-ci') }}",
        "BEFORE": "${{ github.event.before }}"}
    done, output, _ = _bash(root, tmp_path, _run_block(step), EVENT=event, FULL_CI=full_ci, BASE_REF=base_ref,
                            BEFORE=before)
    assert done.returncode == 0, done.stdout + done.stderr
    return output


def test_a_tested_merge_selects_against_its_first_parent(repo, tmp_path):
    _commit(repo, "remote_app.py", "def f():\n    return 2\n")
    before, first = _pushed(repo)
    output = _plan(repo, tmp_path, "push", before)
    assert output == {"scope": "code", "base": first, **dict.fromkeys(LANES, "false"), "remote": "true"}
    assert _lists(tmp_path) == {"remote": [f"tests/{MEMBER['remote']}"]}


def test_an_untested_merge_runs_every_lane_whole(repo, tmp_path):
    _commit(repo, "remote_app.py", "def f():\n    return 2\n")
    _git(repo, "checkout", "-q", "main")
    _commit(repo, "unread.py", "X = 2\n")
    before, _first = _pushed(repo)
    assert _plan(repo, tmp_path, "push", before) == WHOLE


def test_a_push_of_two_tested_merges_runs_every_lane_whole(repo, tmp_path):
    _commit(repo, "remote_app.py", "def f():\n    return 2\n")
    before = _merge(repo)
    _git(repo, "checkout", "-q", "-b", "second")
    _commit(repo, "unread.py", "X = 2\n")
    _pushed(repo, "second")
    assert _plan(repo, tmp_path, "push", before) == WHOLE


@pytest.mark.parametrize("event, full_ci", [
    ("workflow_dispatch", "false"), ("schedule", "false"), ("pull_request", "true"),
], ids=["dispatch", "another-event", "full-ci"])
def test_a_dispatch_and_the_label_are_whole_on_a_head_that_a_push_would_narrow(repo, tmp_path, event, full_ci):
    _commit(repo, "remote_app.py", "def f():\n    return 2\n")
    before, _first = _pushed(repo)
    assert _plan(repo, tmp_path, event, before, full_ci, base_ref="main") == WHOLE


def test_a_pull_request_selects_against_its_base_branch_without_asking_about_the_merge(repo, tmp_path):
    _commit(repo, "remote_app.py", "def f():\n    return 2\n")
    (repo / "scripts" / "merge_scope.py").unlink()
    _git(repo, "commit", "-q", "-am", "no merge_scope")
    output = _plan(repo, tmp_path, "pull_request", base_ref="main")
    assert (output["base"], output["remote"]) == ("origin/main", "true")


@pytest.mark.parametrize("answers", [
    "raise SystemExit(1)\n",
    "import no_such_module\n",
    "print('merge scope: tested — yes')\nraise SystemExit(1)\n",
    "print('merge scope: tested — yes')\nraise SystemExit(3)\n",
    "print('merge scope: not tested — no')\n",
    "print('tested')\n",
    "pass\n",
], ids=["exits-1", "crashes", "says-tested-and-fails", "says-tested-and-exits-3", "says-not-tested-and-exits-0",
        "another-word", "says-nothing"])
def test_a_merge_question_without_a_clear_yes_runs_every_lane_whole(repo, tmp_path, answers):
    _commit(repo, "remote_app.py", "def f():\n    return 2\n")
    before, _first = _pushed(repo)
    (repo / "scripts" / "merge_scope.py").write_text(answers, encoding="utf-8")
    assert _plan(repo, tmp_path, "push", before) == WHOLE


@pytest.mark.parametrize("rel, text, scope, fast", [
    ("CLAUDE.md", "words\n", "docs-only", "true"),
    ("version.py", '__version__ = "1.0.1"\n', "version-only", "false"),
], ids=["docs-only", "version-only"])
def test_a_tested_merge_takes_its_scope_from_the_same_base(repo, tmp_path, rel, text, scope, fast):
    _commit(repo, rel, text)
    before, first = _pushed(repo)
    output = _plan(repo, tmp_path, "push", before)
    assert output == {"scope": scope, "base": first, **dict.fromkeys(GATED, "false"), "fast": fast}


def test_the_base_the_plan_publishes_is_one_the_lane_job_and_the_scripts_accept(repo, tmp_path):
    """The fast lane's first step puts it in ``ALLWELL_SCOPE_BASE``, which ``scripts/test.sh`` asks the scope and the
    docs lane under. ``origin/main`` there is the merge itself, under which the change would read as none at all."""
    _commit(repo, "CLAUDE.md", "words\n")
    before, _first = _pushed(repo)
    output = _plan(repo, tmp_path, "push", before)
    done, _, env = _bash(repo, tmp_path, _run_block(_how("fast")), PLAN_RESULT="success", PLAN=output["fast"],
                         SCOPE=output["scope"], BASE=output["base"])
    assert done.returncode == 0, done.stdout + done.stderr
    asked = subprocess.run([sys.executable, "scripts/change_scope.py"], cwd=repo, capture_output=True, text=True,
                           env={**os.environ, **env})
    assert asked.stdout.strip() == "docs-only", asked.stdout + asked.stderr


# ── the triggers ─────────────────────────────────────────────────────────────


def _workflow() -> str:
    text = (ROOT / CI).read_text(encoding="utf-8")
    return "\n".join(line for line in text.splitlines() if not line.lstrip().startswith("#"))


def test_the_workflow_can_be_dispatched():
    triggers = _workflow().split("\non:\n", 1)[1].split("\nconcurrency:\n", 1)[0]
    assert re.search(r"^  workflow_dispatch:$", triggers, re.M), triggers
    assert "  pull_request:\n" in triggers and "  push:\n    branches: [main]\n" in triggers


def _group(event: str, ref: str, run_id: int) -> str:
    """The concurrency group GitHub would compute: ``&&`` and ``||`` return an operand there as in Python."""
    block = _workflow().split("\nconcurrency:\n", 1)[1].split("\njobs:", 1)[0]
    written = re.search(r"^  group: (.*)$", block, re.M).group(1)

    def value(found: re.Match) -> str:
        said = found.group(1).replace("&&", "and").replace("||", "or")
        for name, held in (("github.event_name", event), ("github.ref", ref), ("github.run_id", run_id)):
            said = re.sub(rf"{re.escape(name)}(?![\w])", repr(held), said)
        return str(eval(said, {"__builtins__": {}}))  # noqa: S307 — the repository's own workflow

    return re.sub(r"\$\{\{ (.*?) \}\}", value, written)


def test_no_push_or_dispatch_shares_a_concurrency_group_and_a_pull_requests_runs_do():
    main = "refs/heads/main"
    runs = [_group("push", main, 1), _group("push", main, 2), _group("workflow_dispatch", main, 3),
            _group("pull_request", "refs/pull/7/merge", 4)]
    assert len(set(runs)) == 4, runs
    assert _group("pull_request", "refs/pull/7/merge", 5) == runs[3]
    assert _group("pull_request", "refs/pull/8/merge", 6) != runs[3]
