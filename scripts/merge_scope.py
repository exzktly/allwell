"""Was the merge at the head of ``main`` a tree its pull request's CI could have run on?

The ``plan`` job of ``.github/workflows/ci.yml`` asks this on a push to ``main``. Tested: the lanes select against
``HEAD^1``, the diff the merge brought in. Not tested: every lane runs whole.

A merge is **tested** only when all of this holds:

- the pushed commit is a merge of exactly two parents;
- ``HEAD^1`` is the commit ``main`` was at before the push (``github.event.before``), so the push holds that one
  merge and nothing under it;
- the merge base of the two parents is ``HEAD^1``: the merged branch already held the tip of ``main``;
- the merge's tree is the tree of ``HEAD^2``: merging changed nothing.

Anything else, and any question git cannot answer, is **not tested**.

**What this establishes.** A pull request's CI runs on the merge of its head into its base. A head that holds the tip
of ``main`` also holds every earlier tip (``main`` is never rewound), so merging it into any of them gives the head's
own tree: whatever CI ran on that head, it ran on the tree that is now on ``main``.

**What it does not establish.** That CI ran on that head at all, finished, or passed: the run may be red, cancelled,
superseded or never started, and a pull request based on another branch selects against that branch. It was also
usually narrowed by selection. None of this is relied on. The push run selects the whole diff ``HEAD^1..HEAD`` itself
and runs what that reaches, so those files are run on this tree again; a red pull request shows as a red ``main``.
That holds only while no later push cancels the run, so ``ci.yml`` puts every push in a concurrency group of its own.

**What is left unrun** is what selection cannot follow: a module named by a computed string, a data file read at run
time, one test disturbed by another on the same worker. A merge that is not tested, a ``full-ci`` label and a
``workflow_dispatch`` run every lane whole.

    python scripts/merge_scope.py --before SHA     # prints the reason; exit 0 tested, 3 not tested
"""
from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent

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


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--before", required=True, help="what the branch was at before the push (github.event.before)")
    args = parser.parse_args(argv)
    tested, reason = merge_was_tested(before=args.before)
    print(f"merge scope: {'tested' if tested else 'not tested'} — {reason}")
    return 0 if tested else UNTESTED


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
