"""May the push at the head of ``main`` test only the diff its merge brought in?

The ``plan`` job of ``.github/workflows/ci.yml`` asks this on a push to ``main``. Tested: the lanes select against
``HEAD^1``. Not tested: every lane runs whole.

A push is **tested** only when all of this holds:

- the pushed commit is a merge of exactly two parents;
- ``HEAD^1`` is the commit ``main`` was at before the push (``github.event.before``), so the push holds that one
  merge and nothing under it;
- the merge base of the two parents is ``HEAD^1``: the merged branch already held the tip of ``main``;
- the merge's tree is the tree of ``HEAD^2``: merging changed nothing;
- the run before it succeeded: walking ``HEAD^1``'s first-parent line past the commits that have no run and change
  nothing but the ``__version__`` line (the version bump, whose push starts none), the first other commit has a
  ``ci.yml`` push run, and it is completed with the conclusion ``success``.

Anything else, and any question git or the API cannot answer, is **not tested**.

**What the merge conditions establish.** A pull request's CI runs on the merge of its head into its base. A head that
holds the tip of ``main`` also holds every earlier tip (``main`` is never rewound), so merging it into any of them
gives the head's own tree: whatever CI ran on that head, it ran on the tree that is now on ``main``. They do not
establish that CI ran on that head at all, finished, or passed: the run may be red, cancelled, superseded or never
started, a pull request based on another branch selects against that branch, and it was usually narrowed by selection.
None of this is relied on: the push run selects the whole diff ``HEAD^1..HEAD`` itself and runs what that reaches.

**What the earlier run establishes.** A narrowed push run tests its own merge's diff and no earlier one, and a run
can be lost: a job cancelled at its time cap or by hand, a runner outage, ``[skip ci]`` in the title a merge commit
carries. Each success rested on the success before it, back to a whole run, so a successful push run covers every diff
up to its commit, and one that did not succeed makes the next push run whole. A red ``main`` therefore keeps running
whole until it is green, which is intended. So does a merge made while the run before it is still going.

**What is left unrun** is what selection cannot follow: a module named by a computed string, a data file read at run
time, one test disturbed by another on the same worker. A push that is not tested and a ``workflow_dispatch`` run
every lane whole, and so does a ``full-ci`` label on a pull request; a merged pull request's label does not carry over
to its push.

    GH_TOKEN=... python scripts/merge_scope.py --before SHA --repo OWNER/NAME   # prints the reason; 0 tested, 3 not
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(REPO), str(REPO / "scripts")]
from change_scope import VERSION_FILE, VERSION_ONLY, classify, only_version_assignment  # noqa: E402
from util.bounded_run import run_bounded  # noqa: E402

#: The workflow whose push runs are what an earlier commit of ``main`` was tested by.
WORKFLOW = "ci.yml"

#: The command line's exit status for a merge that is not tested: its own, so that a script that fails to load (1)
#: or is called wrongly (2) is never read as an answer. Only 0 is read as tested.
UNTESTED = 3


def _git(root: Path, *args: str) -> str:
    return subprocess.run(["git", *args], cwd=root, capture_output=True, text=True, encoding="utf-8",
                          check=True).stdout.strip()


def merge_was_tested(head: str = "HEAD", root: Path = REPO, before: str | None = None) -> tuple[bool, str]:
    """``(tested, reason)`` for the commit *head*. *before*, the commit the branch was at before the push, must be
    its first parent when it is given; ``None`` judges the merge alone."""
    try:
        parents = _git(root, "rev-list", "--parents", "-n", "1", f"{head}^{{commit}}").split()[1:]
        if len(parents) != 2:
            return False, f"not a two-parent merge: {head} shows {len(parents)} parent(s)"
        first, second = parents
        if before is not None:
            if not before:
                return False, "the push does not say what main was at before it"
            if _git(root, "rev-parse", "--verify", f"{before}^{{commit}}") != first:
                return False, "the push holds more than this merge: main was not at its first parent before it"
        if _git(root, "merge-base", first, second) != first:
            return False, "the merged branch did not hold the tip of main"
        if _git(root, "rev-parse", "--verify", f"{head}^{{tree}}") != _git(root, "rev-parse", "--verify",
                                                                           f"{second}^{{tree}}"):
            return False, "the merge's tree is not the merged branch's tree"
    except (OSError, subprocess.SubprocessError, ValueError) as exc:
        said = (getattr(exc, "stderr", None) or str(exc)).strip()
        return False, f"git could not answer: {said}"
    return True, "the merged branch held the tip of main and the merge changed nothing in it"


def _version_bump(root: Path, parent: str, commit: str) -> bool:
    """Whether *commit* changes the ``__version__`` line and nothing else against *parent*, by
    ``scripts/change_scope.py``'s test. An empty commit is not one."""
    paths = _git(root, "diff", "--name-only", "--no-renames", parent, commit).split()
    if paths != [VERSION_FILE]:
        return False
    diff = _git(root, "diff", "-U0", "--no-renames", parent, commit, "--", VERSION_FILE)
    lines = [line[1:] for line in diff.splitlines() if line[:1] in "+-" and not line.startswith(("+++", "---"))]
    return bool(lines) and classify(paths, only_version_assignment(lines)) == VERSION_ONLY


def previous_run_succeeded(root: Path, start: str, fetch: Callable[[str], dict]) -> tuple[bool, str]:
    """``(succeeded, reason)`` for the push run of the first commit, on *start*'s first-parent line, that has one or
    is more than a version bump: a version set by hand and pushed has a run, and it counts. *fetch* takes a commit's hash and returns the API's list of that commit's push runs
    (:func:`api_runs`). A re-run is the same run in that list, showing its latest attempt."""
    try:
        for line in _git(root, "log", "--first-parent", "--format=%H %P", start).splitlines():
            commit, *parents = line.split()
            if not parents:                     # the first commit, or the end of a shallow history
                return False, "no earlier commit of main that should have had a run was found"
            runs = [run for run in fetch(commit)["workflow_runs"]
                    if run["head_sha"] == commit and run["event"] == "push"]
            if runs:
                break
            if not _version_bump(root, parents[0], commit):
                return False, f"{commit} has no {WORKFLOW} push run"
        for run in runs:
            if (run["status"], run["conclusion"]) != ("completed", "success"):
                return False, f"the run of {commit} is {run['status']}, conclusion {run['conclusion']}"
    except Exception as exc:  # noqa: BLE001 — git, the network or the answer's shape: none of them may read as success
        said = (getattr(exc, "stderr", None) or f"{type(exc).__name__}: {exc}").strip()
        return False, f"the earlier run could not be looked up: {said}"
    return True, f"the run of {commit} succeeded"


def api_runs(repo: str, commit: str) -> dict:
    """GitHub's list of *commit*'s push runs of :data:`WORKFLOW` on ``main``, through ``gh`` (``GH_TOKEN``)."""
    url = f"repos/{repo}/actions/workflows/{WORKFLOW}/runs?head_sha={commit}&event=push&branch=main&per_page=100"
    return json.loads(run_bounded(["gh", "api", url], capture_output=True, text=True, encoding="utf-8",
                                  check=True, timeout=60).stdout)


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--before", required=True, help="what the branch was at before the push (github.event.before)")
    parser.add_argument("--repo", required=True, help="the repository on GitHub, OWNER/NAME")
    args = parser.parse_args(argv)
    tested, reason = merge_was_tested(before=args.before)
    if tested:
        tested, earlier = previous_run_succeeded(REPO, "HEAD^1", lambda commit: api_runs(args.repo, commit))
        reason = f"{reason}; {earlier}" if tested else earlier
    print(f"merge scope: {'tested' if tested else 'not tested'} — {reason}")
    return 0 if tested else UNTESTED


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
