"""A push to ``main`` selects against ``HEAD^1`` only when it is tested; everything else runs whole.

``scripts/merge_scope.py`` answers from the history and from the earlier commit's push run, so every case here is a
history built with real ``git`` commands, each one chosen so that a rule missing one condition answers it differently,
and the API's answers are handed to it: nothing here reaches the network. The ``plan`` job's step is then run as GitHub
runs it (``tests/test_ci_asks_the_plan_once.py``'s helpers) for each event, with a ``gh`` that answers from a table.
What cannot be tested here is GitHub: the values it puts in ``github.event.before``, what its API returns, and how it
treats the concurrency group and the job's permissions.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

from tests.test_ci_asks_the_plan_once import (CI, GATED, JOBS, LANES, MEMBER, ROOT, _bash, _env_block, _git, _how, _load,
                                              _lists, _run_block, _step, _write)
from tests.test_ci_asks_the_plan_once import repo as bare_repo  # noqa: F401 — a fixture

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
def test_the_command_line_answers_by_its_status(history, tmp_path, moved, status, said):
    _git(history, "checkout", "-q", "main")
    _commit(history, "c.py", "C = 0\n")
    _git(history, "checkout", "-q", "work")
    _git(history, "merge", "-q", "--no-ff", "-m", "update", "main")
    if moved:
        _git(history, "checkout", "-q", "main")
        _commit(history, "d.py", "D = 1\n")
    before = _merge(history)
    first = _out(history, "rev-parse", "HEAD^1")
    done = _cli(history, tmp_path, "--before", before, "--repo", "o/r", runs=json.dumps({first: ["success"]}))
    assert (done.returncode, done.stdout.startswith(said)) == (status, True), done.stdout + done.stderr
    assert SCOPE.UNTESTED == 3


def _cli(history: Path, tmp_path: Path, *args: str, runs: str = "") -> subprocess.CompletedProcess:
    for name in ("merge_scope.py", "change_scope.py", "lane_needed.py"):
        _write(history, f"scripts/{name}", (ROOT / "scripts" / name).read_text(encoding="utf-8"))
    for rel in ("tests/_lanes.py", "util/__init__.py", "util/bounded_run.py", "util/aw_safe.py"):
        _write(history, rel, (ROOT / rel).read_text(encoding="utf-8"))
    _write(tmp_path, "gh-bin/gh", GH)
    (tmp_path / "gh-bin" / "gh").chmod(0o755)
    env = {**os.environ, "PATH": f"{tmp_path / 'gh-bin'}{os.pathsep}{os.environ['PATH']}", "GH_TOKEN": "token",
           "RUNS": runs, "PYTHONDONTWRITEBYTECODE": "1"}
    return subprocess.run([sys.executable, "scripts/merge_scope.py", *args], cwd=history, capture_output=True,
                          text=True, env=env)


def test_the_command_line_says_why_the_earlier_run_does_not_count(history, tmp_path):
    before = _merge(history)
    # ``history``'s first commit is a root, which the walk cannot diff: put a second commit under the merge.
    _git(history, "reset", "-q", "--hard", before)
    _commit(history, "c.py", "C = 1\n")
    _git(history, "checkout", "-q", "work")
    _git(history, "merge", "-q", "--no-ff", "-m", "update", "main")
    before = _merge(history)
    first = _out(history, "rev-parse", "HEAD^1")
    done = _cli(history, tmp_path, "--before", before, "--repo", "o/r", runs="{}")
    assert (done.returncode, done.stdout) == (3, f"merge scope: not tested — {first} has no ci.yml push run\n")


@pytest.mark.parametrize("args", [(), ("--before", "x"), ("--repo", "o/r")], ids=["neither", "no-repo", "no-before"])
def test_the_command_line_will_not_answer_without_both_arguments(history, tmp_path, args):
    _merge(history)
    done = _cli(history, tmp_path, *args)
    assert done.returncode == 2, done.stdout + done.stderr


# ── the run before ───────────────────────────────────────────────────────────


def _run(sha: str, conclusion: str | None = "success", status: str = "completed", event: str = "push") -> dict:
    return {"head_sha": sha, "event": event, "status": status, "conclusion": conclusion}


def _api(**runs: list[dict]):
    """A fetch that answers from *runs*, by commit, and records what was asked."""
    asked: list[str] = []

    def fetch(sha: str) -> dict:
        asked.append(sha)
        return {"total_count": len(runs.get(sha, [])), "workflow_runs": runs.get(sha, [])}

    return fetch, asked


def _bump(root: Path, version: str) -> str:
    return _commit(root, "version.py", f'__version__ = "{version}"\n', f"Version {version}")


def _down_to(root: Path, commit: str) -> list[str]:
    """``HEAD`` and its first parents, newest first, ending with *commit*."""
    line = _out(root, "rev-list", "--first-parent", "HEAD").split()
    return line[:line.index(commit) + 1]


@pytest.fixture()
def bumped(history):
    """``main``: the first commit, a commit that was pushed and so had a run, and two bump commits on it."""
    _git(history, "checkout", "-q", "main")
    _bump(history, "1.0.0")
    ran = _commit(history, "c.py", "C = 1\n")
    _bump(history, "1.0.1")
    _bump(history, "1.0.2")
    return history, ran


def test_the_run_asked_about_is_that_of_the_first_commit_that_is_more_than_a_bump(bumped):
    history, ran = bumped
    fetch, asked = _api(**{ran: [_run(ran)]})
    assert SCOPE.previous_run_succeeded(history, "HEAD", fetch) == (True, f"the run of {ran} succeeded")
    assert asked == _down_to(history, ran)


@pytest.mark.parametrize("rel, text", [
    ("version.py", '__version__ = "1.0.2"\nDEBUG = True\n'),
    ("d.py", "D = 1\n"),
    ("", ""),
], ids=["version-py-changed-further", "another-file", "an-empty-commit"])
def test_a_commit_that_is_more_than_a_bump_is_not_stepped_over(bumped, rel, text):
    history, ran = bumped
    if rel:
        head = _commit(history, rel, text)
    else:
        _git(history, "commit", "-q", "--allow-empty", "-m", "nothing [skip ci]")
        head = _out(history, "rev-parse", "HEAD")
    fetch, asked = _api(**{ran: [_run(ran)]})
    assert SCOPE.previous_run_succeeded(history, "HEAD", fetch) == (False, f"{head} has no ci.yml push run")
    assert asked == [head]


@pytest.mark.parametrize("conclusion", ["success", "failure"])
def test_the_run_of_a_version_set_by_hand_counts(bumped, conclusion):
    """Its push ran every lane whole, so a red one may not be walked past to an older success, and a green one covers
    the commits of its push that have no run of their own."""
    history, ran = bumped
    _commit(history, "d.py", "D = 1\n")
    head = _bump(history, "2.0.0")
    fetch, asked = _api(**{ran: [_run(ran)], head: [_run(head, conclusion, "completed", "push")]})
    succeeded, reason = SCOPE.previous_run_succeeded(history, "HEAD", fetch)
    assert (succeeded, head in reason, asked) == (conclusion == "success", True, [head]), reason


def test_the_walk_follows_the_first_parent(history):
    before = _merge(history)
    merged = _out(history, "rev-parse", "HEAD")
    _bump(history, "1.0.0")
    fetch, asked = _api(**{merged: [_run(merged)]})
    assert SCOPE.previous_run_succeeded(history, "HEAD", fetch)[0], before
    assert asked == _down_to(history, merged)


def test_the_walk_does_not_go_up_a_merged_branch(bumped, monkeypatch):
    """A merge that brought in only the version number is stepped over, to its first parent. The branch's own commits
    are newer, so a walk in date order would reach one first."""
    history, ran = bumped
    monkeypatch.setenv("GIT_COMMITTER_DATE", "2090-01-01T00:00:00Z")
    _git(history, "checkout", "-q", "-b", "side")
    _commit(history, "d.py", "D = 1\n")
    _git(history, "rm", "-q", "d.py")
    _git(history, "commit", "-q", "-m", "take it back")
    _bump(history, "1.1.0")
    monkeypatch.delenv("GIT_COMMITTER_DATE")
    _merge(history, "side")
    fetch, asked = _api(**{ran: [_run(ran)]})
    assert SCOPE.previous_run_succeeded(history, "HEAD", fetch)[0]
    assert asked == _down_to(history, ran)


@pytest.mark.parametrize("runs, said", [
    ([], "has no ci.yml push run"),
    ([("success", "completed", "pull_request")], "has no ci.yml push run"),
    ([(None, "in_progress", "push")], "is in_progress, conclusion None"),
    ([(None, "queued", "push")], "is queued, conclusion None"),
    ([("success", "in_progress", "push")], "is in_progress, conclusion success"),
    ([("cancelled", "completed", "push")], "is completed, conclusion cancelled"),
    ([("failure", "completed", "push")], "is completed, conclusion failure"),
    ([("skipped", "completed", "push")], "is completed, conclusion skipped"),
    ([("timed_out", "completed", "push")], "is completed, conclusion timed_out"),
    ([("success", "completed", "push"), ("failure", "completed", "push")], "is completed, conclusion failure"),
], ids=["no-run", "another-event", "in-progress", "queued", "not-completed", "cancelled", "failure", "skipped",
        "timed-out", "one-of-two-failed"])
def test_only_a_completed_successful_push_run_counts(bumped, runs, said):
    history, ran = bumped
    fetch, _ = _api(**{ran: [_run(ran, *run) for run in runs]})
    succeeded, reason = SCOPE.previous_run_succeeded(history, "HEAD", fetch)
    assert (succeeded, reason.endswith(said), ran in reason) == (False, True, True), reason


def test_a_run_of_another_commit_in_the_answer_does_not_count(bumped):
    history, ran = bumped
    fetch, _ = _api(**{ran: [_run("f" * 40)]})
    assert SCOPE.previous_run_succeeded(history, "HEAD", fetch) == (False, f"{ran} has no ci.yml push run")


def _raising(sha):
    raise OSError("no network")


@pytest.mark.parametrize("fetch", [
    _raising, lambda sha: {}, lambda sha: None, lambda sha: {"workflow_runs": [{}]}, lambda sha: json.loads("<html>"),
    lambda sha: {"message": "Not Found"},
], ids=["raises", "no-list", "none", "a-run-without-fields", "not-json", "an-error"])
def test_an_answer_that_cannot_be_read_is_not_a_success(bumped, fetch):
    succeeded, reason = SCOPE.previous_run_succeeded(bumped[0], "HEAD", fetch)
    assert (succeeded, reason.startswith("the earlier run could not be looked up: ")) == (False, True), reason


def test_a_walk_that_finds_no_commit_is_not_a_success(history, tmp_path):
    root = tmp_path / "bumps"
    root.mkdir()
    _git(root, "init", "-q", "-b", "main")
    first = _bump(root, "1.0.0")
    second = _bump(root, "1.0.1")
    fetch, asked = _api(**{first: [_run(first)]})
    said = "no earlier commit of main that should have had a run was found"
    assert SCOPE.previous_run_succeeded(root, "HEAD", fetch) == (False, said)
    assert asked == [second]


def test_a_history_git_cannot_read_is_not_a_success(tmp_path):
    succeeded, reason = SCOPE.previous_run_succeeded(tmp_path, "HEAD", _api()[0])
    assert (succeeded, reason.startswith("the earlier run could not be looked up: ")) == (False, True), reason


def test_the_api_is_asked_for_the_workflows_push_runs_of_that_commit(monkeypatch):
    seen = []

    def run(args, **kwargs):
        seen.append((args, kwargs["check"], kwargs["timeout"]))
        return subprocess.CompletedProcess(args, 0, stdout='{"workflow_runs": []}')

    monkeypatch.setattr(SCOPE.subprocess, "run", run)
    assert SCOPE.api_runs("o/r", "abc") == {"workflow_runs": []}
    url = "repos/o/r/actions/workflows/ci.yml/runs?head_sha=abc&event=push&branch=main&per_page=100"
    assert seen == [(["gh", "api", url], True, 60)]


# ── the plan job's step, run for each event ──────────────────────────────────

WHOLE = {"scope": "code", **dict.fromkeys(LANES, "whole")}


@pytest.fixture()
def repo(bare_repo):
    """The scratch repository with a second commit on ``main``: the walk for the earlier run cannot diff a first
    commit, so ``HEAD^1`` of a merge must not be one."""
    _git(bare_repo, "checkout", "-q", "main")
    _commit(bare_repo, "earlier.py", "E = 1\n")
    _git(bare_repo, "update-ref", "refs/remotes/origin/main", "main")
    _git(bare_repo, "checkout", "-q", "-B", "work")
    return bare_repo


def _pushed(root: Path, branch: str = "work") -> tuple[str, str]:
    """*branch* merged and pushed: ``(before, HEAD^1)``. ``origin/main`` is the merge itself, as in a checkout of a
    push, so a selection against it would find nothing changed."""
    before = _merge(root, branch)
    _git(root, "update-ref", "refs/remotes/origin/main", "main")
    return before, _out(root, "rev-parse", "HEAD^1")


#: A ``gh`` that answers ``gh api <runs url>`` from ``$RUNS``, a JSON table of conclusions by commit; with no table,
#: it fails as ``gh`` does without access.
GH = """#!/usr/bin/env python3
import json, os, re, sys
if "/pulls/" in sys.argv[2]:
    sys.exit(0)                         # the step's read of the labels: there are none
if not os.environ.get("RUNS"):
    sys.exit("gh: Resource not accessible by integration (HTTP 403)")
assert os.environ["GH_TOKEN"] == "token" and sys.argv[1] == "api" and sys.argv[2].startswith("repos/o/r/")
sha = re.search(r"head_sha=([0-9a-f]+)", sys.argv[2]).group(1)
runs = [{"head_sha": sha, "event": "push", "status": "completed", "conclusion": said}
        for said in json.loads(os.environ["RUNS"]).get(sha, [])]
print(json.dumps({"workflow_runs": runs}))
"""


def _ran(root: Path, *revs: str, conclusion: str = "success") -> str:
    return json.dumps({_out(root, "rev-parse", rev): [conclusion] for rev in revs})


def _plan_run(root: Path, tmp_path: Path, event: str, before: str = "", full_ci: str = "false", base_ref: str = "",
              runs: str | None = None):
    """The plan step as GitHub runs it; the run of ``HEAD^1`` succeeded unless *runs* says otherwise."""
    step = _step("plan", "Which lanes can this change reach?")
    if runs is None:
        runs = _ran(root, "HEAD^1") if event == "push" else ""
    _write(tmp_path, "stub/gh", GH)          # where _bash puts its own gh: ahead of any real one
    (tmp_path / "stub" / "gh").chmod(0o755)
    done, output, _ = _bash(root, tmp_path, _run_block(step), EVENT=event, FULL_CI=full_ci, BASE_REF=base_ref,
                            BEFORE=before, REPOSITORY="o/r", NUMBER="7", GH_TOKEN="token", RUNS=runs)
    assert done.returncode == 0, done.stdout + done.stderr
    return output, done.stdout


def _plan(*args, **kwargs):
    return _plan_run(*args, **kwargs)[0]


def test_a_tested_merge_selects_against_its_first_parent(repo, tmp_path):
    _commit(repo, "remote_app.py", "def f():\n    return 2\n")
    before, first = _pushed(repo)
    output = _plan(repo, tmp_path, "push", before)
    assert output == {"scope": "code", "base": first, **dict.fromkeys(LANES, "false"), "remote": "true"}
    assert _lists(tmp_path) == {"remote": [f"tests/{MEMBER['remote']}"]}


def test_b_is_covered_before_anything_narrows_past_it(repo, tmp_path):
    """A up to date and narrow; B stale, so whole, and its run is lost; C up to date. B's diff is on ``main`` and no
    run finished over it, so C runs whole; once C's run succeeds, the push after it narrows again. The version bump
    lands on ``main`` after each merge and has no run."""
    runs: dict[str, list[str]] = {_out(repo, "rev-parse", "main"): ["success"]}

    def push(branch: str, rel: str, stale: bool = False) -> tuple[dict, str]:
        _git(repo, "checkout", "-q", "-B", branch, "main~1" if stale else "main")
        _commit(repo, rel, "X = 3\n")
        before, _first = _pushed(repo, branch)
        said = _plan_run(repo, tmp_path, "push", before, runs=json.dumps(runs))
        merged = _out(repo, "rev-parse", "HEAD")
        _bump(repo, f"1.0.{len(runs)}")
        return said, merged

    (output, _), a = push("a", "unread.py")
    assert output["remote"] == "false" and output["base"]
    runs[a] = ["success"]
    (output, said), b = push("b", "unread_b.py", stale=True)
    assert output == WHOLE and LACKED in said
    runs[b] = ["cancelled"]
    (output, said), c = push("c", "unread_c.py")
    assert output == WHOLE and f"the run of {b} is completed, conclusion cancelled" in said, said
    runs[c] = ["success"]
    (output, _), _d = push("d", "unread_d.py")
    assert output["remote"] == "false" and output["base"]


@pytest.mark.parametrize("runs", ["", "{}"], ids=["the-api-refuses", "no-run"])
def test_a_merge_without_an_earlier_success_runs_every_lane_whole(repo, tmp_path, runs):
    _commit(repo, "remote_app.py", "def f():\n    return 2\n")
    before, _first = _pushed(repo)
    assert _plan(repo, tmp_path, "push", before, runs=runs) == WHOLE


@pytest.mark.parametrize("event, full_ci, moved, why", [
    ("push", "false", True, "an untested push"), ("pull_request", "true", False, "the full-ci label"),
    ("workflow_dispatch", "false", False, "a workflow_dispatch event"),
], ids=["push", "full-ci", "dispatch"])
def test_the_log_gives_the_one_reason_every_lane_is_whole(repo, tmp_path, event, full_ci, moved, why):
    _commit(repo, "remote_app.py", "def f():\n    return 2\n")
    if moved:
        _git(repo, "checkout", "-q", "main")
        _commit(repo, "unread.py", "X = 2\n")
    before, _first = _pushed(repo)
    _output, said = _plan_run(repo, tmp_path, event, before, full_ci, base_ref="main")
    assert f"{why}: every lane whole" in said.splitlines(), said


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


def _block(key: str) -> str:
    """The workflow's top-level table *key*, its indented lines as written."""
    found = re.search(rf"^{key}:\n((?:  .*\n|\n)+)", _workflow() + "\n", re.M)
    return "\n".join(line for line in found.group(1).splitlines() if line.strip())


def test_the_workflow_runs_on_exactly_these_events():
    """Whole, so that a filter under ``push`` (a ``paths-ignore`` would leave merges without a run) cannot slip in."""
    assert _block("on") == "  pull_request:\n  push:\n    branches: [main]\n  workflow_dispatch:"


def test_concurrency_is_set_once_for_the_workflow_and_cancels():
    assert _block("concurrency") == (
        "  group: ci-${{ github.event_name == 'pull_request' && github.ref || github.run_id }}\n"
        "  cancel-in-progress: true")
    assert [job for job, body in JOBS.items() if re.search(r"^    concurrency:", body, re.M)] == []


def test_only_the_plan_job_narrows_its_token():
    """A job that names permissions gets those and no others, and one for the whole workflow would take from every
    job: the lint job reads the pull request's labels with the default token."""
    assert not re.search(r"^permissions:", _workflow(), re.M)
    assert [job for job, body in JOBS.items() if re.search(r"^    permissions:", body, re.M)] == ["plan"]


@pytest.mark.parametrize("event, ref", [("push", "main"), ("workflow_dispatch", "x$(touch${IFS}pwned)")],
                         ids=["push", "dispatch"])
def test_the_lint_job_does_not_paste_a_branch_name_into_its_script(tmp_path, event, ref):
    step = _step("lint", "Does this change hold code?")
    assert _env_block(step) == {"EVENT": "${{ github.event_name }}", "REF_NAME": "${{ github.ref_name }}"}
    script = _run_block(step)
    assert "github.ref_name" not in script and "github.event_name" not in script
    done, output, _ = _bash(tmp_path, tmp_path, script.replace("${{ github.base_ref }}", ""), EVENT=event,
                            REF_NAME=ref)
    assert (done.returncode, output) == (0, {"scope": "code"}), done.stderr
    assert f"a {event} event on {ref}: always lint" in done.stdout.splitlines()
    assert not (tmp_path / "pwned").exists()


@pytest.mark.parametrize("event", ["workflow_dispatch", "push"])
def test_the_agent_job_runs_on_a_dispatch_and_on_a_push(tmp_path, event):
    step = _step("agent", "Does this change touch the agent server?")
    script = (_run_block(step).replace("${{ github.event_name }}", event)
              .replace("${{ contains(github.event.pull_request.labels.*.name, 'full-ci') }}", "false"))
    assert "${{ github.base_ref }}" in script and "${{ github.event" not in script
    _write(tmp_path, "requirements-agent.txt", "mcp\n")
    done, output, _ = _bash(tmp_path, tmp_path, script.replace("${{ github.base_ref }}", "main"))
    assert (done.returncode, output) == (0, {"run": "true"}), done.stderr
    for name in ("Install both environments", "The server with the real worker"):
        assert "if: steps.agent.outputs.run == 'true'\n" in _step("agent", name), name
    assert not re.search(r"^    if:", JOBS["agent"], re.M)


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
