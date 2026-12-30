# Lane selector, second round: implementation tracker

This is a tracker in the sense of CLAUDE.md §6.1, and it is also the specification of the work. It is written so that
a worker who has read none of the conversation that produced it can take one row and finish it. When every row is
done, a pull request costs one selector run instead of one per lane, a lane that nothing reaches starts no runner, a
merge that changed nothing a pull request had not already tested does not run every lane again, the fast lane runs a
whole-tree guard only when a file it reads changed, and the last use of the application by the conftest that the
selector could not see is written down.

The pull request that closes the last row deletes this file and says so in its body. Counts are derived from the rows;
no total is typed anywhere. Line numbers drift: find the named function first.

## Scope

- Smallest: about 3 h. Rows L0, L1 and L2 only: one plan for every gate, and one CI job that asks it. That removes the
  repeated selector runs and the runner each skipped lane boots, and changes nothing about what a merge guarantees.
- Full: about 8 h of wall time with three workers, every row below.
- Choice: Full, with L3 built as option B (a push to `main` runs every lane whole only when the merged pull request
  was not up to date with `main`). The user chose this on 2026-12-30.

Estimate: 8 h of wall time with three workers in two waves and a short third. About 2 h of it is the whole lanes run
once on the integration branch (row L6); a row's own worker never runs a whole lane (section 3).

Critical path: L0 -> L1 -> L2 -> L3 -> L6.

L1, L4a and L5 start together from the head of `claude/sweet-cerf-oswkdi`, without waiting for L0 to merge. L2 and L4b follow, and L3 is alone at the end because it edits
the same job L2 creates. Three workers shorten the path by the L4 and L5 chains only; the chain above is serial.

## 1. Rows

States: `open`, `doing`, `done` (with the evidence named), `declined` (with the reason written here and at the site).
A row moves in the same commit as its code. Section 4 specifies each row under the same id.

| Row | Item | Files it owns | Depends | State | Evidence / notes |
|---|---|---|---|---|---|
| L0 | The first round is on `main`: the selector's `AUTOUSE_SEAMS` roster and the job-at-a-time comparison of `ci.yml` | none (a pull request already written on `claude/sweet-cerf-oswkdi`) | – | doing | Pull request #1451, open and green: CI ran every lane whole at `0ba478a` and all nine jobs passed |
| L1 | One plan answers every gate, and later questions at the same commits read it instead of computing it again | `scripts/lane_plan.py` (new), `scripts/lane_needed.py::main` and `select`, `scripts/test.sh`, `scripts/preflight.sh`, `tests/test_one_plan_answers_every_gate.py` (new) | L0 | done | Branch `claude/lane-l1` at `636667346`, hand-off `wip/lane-l1-handoff`. First review rejected it (a failed `git ls-files` and an edit undone meanwhile each stored a plan that skipped tests); accepted at `6bd550a46`. Plan and `select()` agree on six merges for every gate; `tests/test_one_plan_answers_every_gate.py` |
| L2 | CI asks the plan once, in one job, and a lane nothing reaches starts no runner | `.github/workflows/ci.yml`, `tests/test_ci_asks_the_plan_once.py` (new), `tests/test_a_ci_job_reaches_its_own_lane.py` | L1 | doing | Branch `claude/lane-l2` at `a72435922`, hand-off `wip/lane-l2-handoff`. First review rejected it (nothing asserted the plan step's env, so the `full-ci` label could be lost unnoticed); accepted at `a72435922`. `tests/test_ci_asks_the_plan_once.py`. Owed here after L3: the stub `gh` checks its `--jq` filter, the log names the docs lane, a reason is one line. Done when GitHub has run it |
| L3 | A push to `main` runs every lane whole only when the merged pull request was not up to date with `main` | `scripts/merge_scope.py` (new), the plan job in `.github/workflows/ci.yml`, `tests/test_a_merge_runs_whole_only_when_untested.py` (new) | L2 | doing | Branch `claude/lane-l3`, hand-off `wip/lane-l3-handoff`. First review rejected `237468d1e`: a push narrowed past a run on `main` that never finished, which four of the last twelve did not. Fix round: narrow only after a successful run for the merge before |
| L4a | Measure what the fast lane's always-run files cost and which of them read only part of the tree | none (a measurement, reported in this row) | L0 | done | 2026-12-30, at `0ba478a`, one serial run on a shared container: 288 always-run files (262 "reads the whole source tree", 18 a computed import, 8 a walk of the repository), 5,308 tests, 1,168 s of wall time, of which 10.6 s is the shared parse. The rule L4b first described, literal `roots=`, could narrow 5 files (37 s). 127 of the 262 import only `REPO_ROOT` or a parser from `tests/_repo_scan`; 60 of those also walk nothing, start no process and import nothing by a computed name, and cost 112 s |
| L4b | A test that only borrows the parser or the root path from `tests/_repo_scan` is selected like any other | `scripts/lane_needed.py::_reads_whole_tree` and `always_run`, `tests/test_a_borrowed_parser_is_no_whole_tree_guard.py` (new) | L4a | declined | Built on `claude/lane-l4b` at `2187c7131` and measured: the conditions under which a file can safely leave the always-run set hold for 3 files that cost 0.4 s, not the 60 files and 112 s of L4a's bound, for about 130 lines of analysis in the selector. A looser rule left out 9 files, 4 of them wrongly (they parse `module.__file__`). The reason is also written at `_reads_whole_tree` |
| L5 | The conftest's use of the remote layer's thread owners by class name is declared, and a change to one runs the remote lane whole | `tests/_lanes.py`, `tests/_autouse_seams.py`, `scripts/lane_needed.py::_seam_runs_whole`, `tests/test_autouse_seams_are_declared.py`, `tests/test_guards_bite.py` | L0 | done | Branch `claude/lane-l5`, hand-off `wip/lane-l5-handoff`. First review rejected it (a body edit in `services/remote_upload.py` ran every lane whole); accepted at `5434c2346`. `tests/test_autouse_seams_are_declared.py` |
| L6 | Integration: the rows merged on one branch, the documents reconciled, every lane run whole once, one pull request | `CLAUDE.md` §2, `_Docs/Markdowns/ARCHITECTURE.md` §10, this file (deleted) | L3, L4b, L5 | open | |

## 2. What is true before the work starts

Measured on 2026-12-30 at `d576c74`, the head of `claude/sweet-cerf-oswkdi`. Reproduce a figure before relying on it
(CLAUDE.md §6.1, the last paragraph).

- `python scripts/lane_needed.py <gate>` takes 2 s to 100 s a question, the fast gate the longest, and builds the same
  import graph and the same `namers` index each time. `scripts/preflight.sh` and CI ask it once per gate, six times.
- `ci.yml` has one job per lane (`test`, `nanowell`, `features`, `remote`, `public-data`, `gl`) and an `agent` job.
  Each gated job checks the repository out, sets Python up and runs `scripts/lane_needed.py <gate>` itself in a step
  named for the gate, before installing anything. A lane nothing reaches therefore still costs a runner, a checkout
  and a selector run.
- Every job's gate step answers "the whole lane" when `github.event_name` is not `pull_request`, so each merge to
  `main` runs all six lanes whole whatever the pull request already ran. `main` receives merge commits (`Merge pull
  request #N from …`), and the version-bump commit that follows each one is pushed with the workflow's own token and
  starts no workflow.
- `scripts/lane_needed.py::always_run` adds about 259 fast-lane files to every code change: files that use
  `tests/_repo_scan`, that walk the repository themselves, or that import by a computed name. What they cost in worker
  seconds has not been measured; that is row L4a.
- `tests/conftest.py::_RUN_THREAD_OWNERS` names two classes of the remote layer by string (`Fetcher`,
  `_UploadHeartbeat`), and the autouse teardown calls `cancel()` / `stop()` on any live thread whose owner has one of
  those class names and reads `_stop` and `_sidecar_done` on it. Neither the import graph nor
  `tests/_autouse_seams.py` sees that, so a change to those methods selects per file.

## 3. Rules for every worker

These are the lessons of CLAUDE.md §6.2 to §6.4 applied to this work. They are part of every row's brief.

1. **Work, run and read only inside your own worktree**, on a branch named `claude/lane-<row>` cut from the branch
   the row's `Depends` names: the head of `claude/sweet-cerf-oswkdi` for L1, L4a and L5, and the unfinished row's own
   branch for the others. When that branch gains commits, merge them in; do not wait for it to merge first.
2. **Touch only the files your row owns.** If the row needs another file, say so in the report and stop; two rows
   editing one function is how this work would lose a change. `scripts/lane_needed.py` is shared by L1, L4b and L5,
   each in the one function its row names, so that the three merge without a conflict.
3. **No feature code.** Every row is a harness change (CLAUDE.md §6.4 #2). Nothing under `review/`, `analyze/`,
   `datasets/`, `pipeline/`, `services/`, `ui/`, `widgets/`, `core/`, `domain/`, `util/` or `startup/` changes, and a
   probe edit made there to ask the selector a question is reverted with `git checkout` before committing.
4. **Do not run a whole lane.** Each of these branches changes the harness, so `scripts/test.sh` with no arguments
   runs about 26,000 tests. A row's worker runs, always through `scripts/test.sh <files>`: its own new test file; the
   selector's files (`tests/test_a_gated_lane_runs_on_what_changed.py`, `tests/test_autouse_seams_are_declared.py`,
   `tests/test_a_ci_job_reaches_its_own_lane.py`, `tests/test_change_scope.py`, `tests/test_the_lanes_combine.py`,
   `tests/test_runs_state_their_cost_first.py`, `tests/test_guards_bite.py`,
   `tests/test_the_fast_lane_stays_fast.py`); the guard family of CLAUDE.md §2 as a set; and `ruff check .`. The whole
   lanes run once, in row L6.
5. **Reproduce before changing.** Each row's first step in section 4 is a command whose output the report quotes.
6. **Every new branch of the code has a test that fails when the branch is broken.** Run `python
   scripts/diff_mutants.py` on the committed row and paste its last line; each `SURVIVED` statement gets a test or a
   sentence saying why losing it changes nothing. Section 4 also names mutations to make by hand for each row.
7. **Parse through `tests/_repo_scan.parse_source`**, never `ast.parse(path.read_text())`, for any file of the
   repository (`tests/test_the_fast_lane_stays_fast.py` fails otherwise). A source the test builds itself is parsed
   with `ast.parse`.
8. **A selection must be the same before and after a change that only makes it faster.** L1 proves it by comparing
   `select()` with the plan's answer for every gate on at least five merges of `main`, the file lists equal.
9. **Documents describe what is true now** (CLAUDE.md §6). Each row edits the paragraphs of CLAUDE.md §2 and
   ARCHITECTURE.md §10 that state its rule, with no "now", "previously" or version marker; L6 reads the result whole.
10. **The report** names the commit, the commands run and their last lines, the mutation results, every new
    user-visible string, and what was not checked.

## 4. The rows

### L0. The first round is on `main`

Nothing to build. The row is done when the pull request from `claude/sweet-cerf-oswkdi` has merged and
`git cat-file -e origin/main:tests/_autouse_seams.py` succeeds. No row waits
for that: each is cut from this branch's head and merges its later changes in. Only L6's pull request does.

### L1. One plan answers every gate

**Reproduce.** On a branch with one application file changed, time `python scripts/lane_needed.py <gate>` for each
of `fast`, `nanowell-e2e`, `nanowell-features`, `remote`, `public-data` and `gl`, and quote the six times.

**Build.** A new `scripts/lane_plan.py` with:

- `build(base, root)`: computes the changed paths, the `Tree` and `namers` once, calls the selector for every gate in
  `tests/_lanes.py::GATES`, and returns `{gate: {"files": [...], "whole": reason or None, "why": {...}}}` with the
  key it was built under.
- The key: the base commit's hash, the hash of the head tree including uncommitted changes (`git stash create`, or
  `git write-tree` on a temporary index as CLAUDE.md §6 describes for the backup loop; never the user's own index),
  and the hash of the selector's own sources (`scripts/lane_needed.py`, `scripts/lane_plan.py`,
  `scripts/change_scope.py`, `tests/_lanes.py`). A plan whose key differs is never read.
- `load(base, root)` / `save(plan, root)`: one JSON file per key under
  `${TMPDIR:-/tmp}/allwell-lane-plans/`, written to a temporary name and renamed into place, so two runs starting
  together never read half a file.
- `python scripts/lane_plan.py [--base REF] [--json]`: prints every gate's answer, one line a gate, and exits 0.

`scripts/lane_needed.py::main` reads a plan with a matching key before computing, and computes and saves one when
none matches. Its output and exit codes (0 run, 3 nothing reached, anything else could not decide) do not change, and
`ALLWELL_LANE_PLAN=0` makes it compute without reading or writing. `scripts/test.sh` and `scripts/preflight.sh` call
it as they do today and so gain the plan without knowing of it.

The selector's functions must stay usable with a scratch tree, as the existing tests use them (`select(gate, base,
root=...)`): the plan is a layer above `select`, and `select` itself reads no file under the temp directory.

**Tests** (`tests/test_one_plan_answers_every_gate.py`), on a scratch repository as
`tests/test_a_ci_job_reaches_its_own_lane.py` builds one:

- the plan's answer for each gate equals `select(gate, base, root)`, for a change that reaches some files, one that
  reaches none, and one that runs a lane whole;
- a second question at the same commits builds no `Tree` (spy on its constructor);
- each part of the key, changed alone, makes the stored plan unread: a new commit on the base, an uncommitted edit, an
  edit to `tests/_lanes.py` (CLAUDE.md §7.7 #3; add the three to
  `tests/test_reuse_is_keyed_completely.py` if its roster is the place for them, with a reason each);
- a truncated or unreadable plan file is computed again and replaced, and never raises;
- `ALLWELL_LANE_PLAN=0` reads and writes nothing.

**Mutations to make by hand.** Drop each part of the key in turn; make `load` return a plan whatever its key; make
`main` ignore `ALLWELL_LANE_PLAN`; make `save` write in place instead of renaming. Each must turn a test red.

**Evidence the row needs.** The six times before and after on the same change, run side by side (CLAUDE.md §2,
*Finding where a lane's time goes*, item 7), and the equality of rule 8 over five merges.

### L2. CI asks the plan once

**Reproduce.** Quote, from a recent pull request's checks, the duration of a gated job whose gate answered "nothing
reached" (`gh api repos/exzktly/allwell/commits/<sha>/check-runs`).

**Build.** A job `plan` in `ci.yml` that checks out with `fetch-depth: 0`, sets Python up, installs nothing, runs
`python scripts/lane_plan.py --base "origin/${{ github.base_ref }}" --json` and `python scripts/change_scope.py`, and
publishes as job outputs, for each lane, whether it runs and the files it runs, and the change's scope. Each lane's job
gets `needs: plan` and an `if:` on its output, and passes the plan's files to `scripts/test.sh <flag>` the way the job
does today. A job skipped by `if:` reports as skipped, which GitHub's required checks accept.

Keep, because other things rest on them:

- exactly one job per lane whose steps run `scripts/test.sh <flag>` with the flag of
  `tests/_lanes.py::LANE_FLAGS` (the job-at-a-time comparison finds a lane's job by that text);
- the fallback: when the plan job fails or its output is empty, every lane runs whole. A selector that breaks must
  cost time, never coverage;
- the `full-ci` label and the `ALLWELL_SHARD` split of the fast lane;
- the harness gate in the lint job (`scripts/change_scope.py --harness-gate`) and its label.

The plan job itself is "what the workflow sets for every job" for the comparison in
`scripts/lane_needed.py::ci_change_reaches`: a change to it must run every lane whole. Extend that function and
`tests/test_a_ci_job_reaches_its_own_lane.py` so that it does, and say in the test why.

A job output is limited in size. If a lane's file list can exceed it, publish the list as an artifact, or have each
lane's job read the plan again from the same key (it is then a cache hit only if the job restores the plan file); pick
one, measure the largest list (the fast gate reached 1,388 files for a theme change), and write the choice down.

**Tests** (`tests/test_ci_asks_the_plan_once.py`), reading `ci.yml` as text, since PyYAML is not installed where the
gate runs:

- one job runs `scripts/lane_plan.py`, and no other job runs `scripts/lane_needed.py`;
- every job that runs `scripts/test.sh` needs `plan`;
- every lane of `LANE_FLAGS` has an output the plan job sets and its job reads;
- each lane's job runs whole when the plan job's result is not `success`.

**Mutations to make by hand.** Remove one lane's `needs`; make one lane's `if:` read another lane's output; delete the
fallback. Each must turn a test red.

**Evidence the row needs.** This row can only be seen working on GitHub. Its report says so, and L6's pull request
is where it is read: a lane nothing reached shows as skipped and the others ran the files the plan named.

### L3. A merge runs every lane whole only when it was not tested

**The rule (option B).** A pull request's CI runs on the merge of its head with the base as the base stood then. When
the pull request's branch already contained the tip of `main` at the moment it merged, the merge commit's tree is the
tree CI ran on, and running every lane whole again measures nothing new. When `main` had moved since, the merged tree
was never run, and a clean automatic merge is no evidence that two changes agree (CLAUDE.md §6, *Another session may
be in your files*).

So, on a push to `main` whose head is a merge commit with two parents:

- **up to date** (`git merge-base HEAD^1 HEAD^2` is `HEAD^1`, and `git rev-parse HEAD^{tree}` equals
  `HEAD^2^{tree}`): the lanes select against `HEAD^1`, as the pull request did;
- **anything else** runs every lane whole, as today: a merge whose branch lacked the tip of `main`, a tree that
  differs from the branch's, a squash or a direct push (one parent), an octopus merge, a shallow checkout in which a
  parent is missing, or a command that fails.

**What this gives up, stated so nobody is surprised.** Today the whole run on every merge is also where selection's
blind spots are caught: a module named by a computed string, a data file read at run time, one test disturbed by
another on the same worker (CLAUDE.md §2). Under this rule those are caught only on a merge that was not up to date
and under a `full-ci` label. The user chose this, and L6 writes it into CLAUDE.md §2 in those words. The weekly
scheduled review ("Weekly adversarial code review", Fridays) is the remaining whole run: its instructions ask for
every CI lane run whole on GitHub once a week. So that it can start one without a pull request, this row also gives
`ci.yml` a `workflow_dispatch` trigger, under which every lane runs whole (a dispatch is neither a pull request nor a
tested merge), and the row's test file holds that.

**Build.** `scripts/merge_scope.py` with one function, `merge_was_tested(head="HEAD", root=REPO) -> tuple[bool, str]`
(the answer and its reason), and a command line that prints the reason and exits 0 for tested and 3 for not. The plan
job calls it on a push and, when the merge was tested, builds the plan with `--base HEAD^1`; otherwise it publishes
"whole" for every lane. The checkout needs both parents (`fetch-depth: 0` already gives them).

**Tests** (`tests/test_a_merge_runs_whole_only_when_untested.py`), each on a scratch repository built with real
`git` commands, since the rule is a statement about history:

- a branch cut from the tip of `main` and merged with `--no-ff`: tested;
- the same branch merged after `main` gained a commit: not tested;
- a branch that merged `main` into itself first and was then merged: tested;
- a merge commit whose tree was edited during the merge (`git merge --no-commit`, an edit, a commit): not tested;
- a squash merge and a direct commit: not tested;
- a repository where `HEAD^2` cannot be read: not tested, with the reason, and no exception.

Order the cases so that each wrong rule picks something else (CLAUDE.md §7.8 #2): "any merge commit is tested" must
fail the second, "the trees are equal" alone must fail a case where the tree is equal but the base was not the
parent, and "the base is the parent" alone must fail the edited-merge case.

**Mutations to make by hand.** Drop the merge-base test; drop the tree comparison; return tested on a failing
command; treat one parent as tested. Each must turn a test red.

### L4a. Measure the always-run floor

No code. Run, on a branch with one application file changed:

```bash
python scripts/lane_needed.py fast          # how many files are selected, and how many of them always run
ALLWELL_TEST_WORKERS=0 scripts/test.sh $(always-run files, from scripts/lane_needed.py::always_run) --durations=0
```

and report in this row: the number of always-run files; their summed setup, call and teardown seconds; the ten most
expensive; and, for each file, which of the roots in `tests/_repo_scan.py::PACKAGE_ROOTS` its guards actually read
(from the arguments it passes to `python_sources` / `parsed_sources`, or "every root").

**The decision the row makes.** If the always-run files cost under 60 s of worker time, or fewer than a third of
them read less than every root, L4b is `declined` with those numbers, here and in a comment at `always_run`. Otherwise
L4b is built, and this row lists the files it would narrow.

### L4b. A borrowed parser is no whole-tree guard

`_reads_whole_tree` answers yes for any import from `tests/_repo_scan`. That module is also where a test gets
`REPO_ROOT` and `parse_source`, which read nothing by themselves, so a layout test that parses one named file runs on
every change to anything. L4a measured what narrowing by declared roots would save (5 files, 37 s) and what this would
(at most 60 files, 112 s), so this is what is built.

**Reproduce.** Call `always_run` on the fast roster and count the files whose only names from `_repo_scan` are
`REPO_ROOT`, `parse_source` and `parse_source_transient`; quote the count and three of them.

**Build.** A file leaves the always-run set only when all of these hold; anything else, or anything unclear, keeps it:

- every name it takes from `_repo_scan` is one of a short declared set (`REPO_ROOT`, the two parsers, and any other
  that reads no file it was not handed, each checked by reading it), under any alias, and it does not import the module
  itself or `*`;
- it lists or walks no directory, whatever the receiver: `glob`, `rglob`, `iterdir`, `listdir`, `scandir`, `os.walk`,
  `Path.walk`. `_ROOTISH` looks for the root's name inside the call, so `REVIEW = REPO_ROOT / "review"` followed by
  `REVIEW.rglob(...)` escapes it; today such a file is kept only by the import. `ast.walk` is no walk of a directory;
- it starts no process and imports nothing by a computed name;
- it opens no path it computes: a path built from a loop variable, a parameter or a call's result keeps the file. A
  path written as literals under `REPO_ROOT` is found by `namers`, which selects the file when that path changes. Check
  that `namers` really finds each spelling these files use (`REPO_ROOT / "review" / "x.py"` as well as one string);
  a spelling it misses keeps the file always-run;
- it imports no test helper that does any of the above. `tests/` helpers that walk the tree on a caller's behalf
  (`tests/_layout_checks.py` and others) make the caller a whole-tree reader.

The reason `always_run` gives for the files that stay does not change.

**Tests** (`tests/test_a_borrowed_parser_is_no_whole_tree_guard.py`): each condition above, alone, on a synthetic file,
keeps it always-run; a file that meets all of them is left out and is still selected when the one file it names, or an
application module it imports, changes; an aliased reader (`from tests._repo_scan import python_sources as src`) keeps
the file.

**Proof that nothing went quiet.** For every real file this leaves out, list the repository files it opens at run time
(an audit hook on `open`; the measurement's own record is in the coordinator's scratch directory), and show that a
change to each one selects it. A file for which this cannot be shown stays always-run. Report the list, how many
files left the set, and their seconds from L4a's record.

**Mutations to make by hand.** Drop each condition in turn. Each must turn a test red.

### L5. The thread owners are declared

**Reproduce.** On a scratch branch add a line to `services/…::Fetcher.cancel` (find the class by name) and run
`python scripts/lane_needed.py remote` and `python scripts/lane_needed.py nanowell-e2e`. Quote both. Revert.

**Build.**

- `tests/_lanes.py`: a third way of using the application beside `REPLACED` and `CALLED`, for a class the conftest
  finds by its name on a live object, and rows for the attributes the teardown reads and calls on `Fetcher` and
  `_UploadHeartbeat` (`cancel`, `stop`, `_stop`, `_sidecar_done`), each with its reason, and each naming the lanes it
  runs whole. Only the remote lane's tests create those objects, so the row runs the **remote lane** whole and leaves
  the others selecting per file; write that reason in the row. Whether the fast lane holds a test that creates one is
  to be measured (`grep` for the two class names under `tests/`, checked against `tests/_lanes.py`'s rosters), and the
  rows say what was found.
- `tests/_autouse_seams.py`: read a module-level table whose keys are class names and whose values are lambdas over
  an owner object, and report the attributes each lambda touches under the class that defines that name. The class is
  resolved by searching the first-party tree for a class of that name; two classes of one name, or none, is
  `UNKNOWN`, which fails the roster test until a person decides.
- `scripts/lane_needed.py::_seam_runs_whole`: take the gate, and answer whole for such a row only for the lanes it
  names.

**Tests.** In `tests/test_autouse_seams_are_declared.py`: the real conftest's table is declared name for name; a new
key in the table with no row fails; a lambda that starts to call a new method fails; a row for a method the lambda no
longer touches fails as stale; on a scratch tree, a change to a declared method runs the named lane whole and another
lane per file, and a change to an undeclared method of the same class runs neither whole. In
`tests/test_guards_bite.py`: the evasions (a new key, a new attribute, a class name that resolves to two classes).

**Mutations to make by hand.** Ignore the gate in `_seam_runs_whole`; read only the first lambda of each pair; resolve
a class name to the first class found. Each must turn a test red.

### L6. Integration

1. Merge the rows' branches into one, `claude/lane-selector-round-2`, in dependency order, resolving any conflict by
   editing the markers (CLAUDE.md §6).
2. Read CLAUDE.md §2 and ARCHITECTURE.md §10 whole against the code: the commands table (`scripts/lane_plan.py`,
   `scripts/merge_scope.py`), the paragraph on what runs a lane whole, the sentences that say CI runs every lane whole
   on each push to `main` (there are several; `grep -n "push to .main." CLAUDE.md _Docs/Markdowns/ARCHITECTURE.md`),
   the comments at the top of `ci.yml`, and the timing table if a measured figure moved.
3. Re-run each row's reproduction on the merged branch and record what it answers.
4. Run every lane whole once, one heavy lane at a time (CLAUDE.md §6.4 #3): `scripts/test.sh`, then `--remote`,
   `--nanowell`, `--nanowell-features`, `--public-data`, `--gl`, watched as CLAUDE.md §2 describes and finished with
   `ALLWELL_RESUME=1` if a run is cut off.
5. Reconcile: re-read every row of this tracker against the tree, not against the reports.
6. Delete this file in the same pull request, open the pull request last, and say in its body that the tracker is
   gone, what L3 gives up, and what was run at which commit. It is a harness-only pull request: no label is needed
   unless a reviewer finds feature code in it.
7. Read the pull request's own CI as the evidence for L2: the plan job ran once and each lane's job ran what it
   named. Read the first merge to `main` afterwards as the evidence for L3, and say in the pull request which of the
   two cases it was.

## 5. Who works on what, and when

| Wave | Rows | Why together |
|---|---|---|
| 1 | L1, L4a, L5 | No shared function: L1 owns `main` and the new plan module, L5 owns `_seam_runs_whole` and the seam files, L4a writes no code |
| 2 | L2, L4b | L2 needs L1's command; L4b needs L4a's list. L2 owns `ci.yml`, L4b owns `always_run` and `_repo_scan` |
| 3 | L3 | It edits the plan job L2 creates, so it follows L2 and runs alone |
| 4 | L6 | One session, no workers |

**Before the first worker starts**, the coordinator does these, in the same turn as the launch (CLAUDE.md §6 and §6.3):

- commits this file to the branch the workers are cut from, so each one can read its row;
- starts the ten-minute backup loop: a snapshot of every tree under `.claude/worktrees/*` to `wip/<agent-dir>`, the
  transcripts, a `wip/<row>-handoff` branch per open row, and the test-run records;
- arms one 60-minute check-in, whose message says to run `python scripts/fleet_status.py`, and keeps the usage-limit
  restart armed;
- gives each worker its row's section, section 3, and its own worktree. Builders run on Sonnet, reviewers on Opus.

**Tests on the shared container.** CLAUDE.md §6.3 #7 asks every worker to run its branch's own selection before
reporting. Here that selection is the whole lane, because every row is a harness change, so rule 4 of section 3 stands
in for it and must include every whole-tree guard: the guard family and the files that use `tests/_repo_scan`. No
worker starts while a whole lane still holds every slot of the test gate, or it only waits.

When a row reports, its review starts and the next unblocked row starts in the same turn.

A first review of each row follows the brief of CLAUDE.md §6.2 #2 with a budget of 3M weighted tokens, and is given
this tracker's section for the row as the claim to check. A row that is rejected twice goes to a stronger model for
its next fix round (CLAUDE.md §6.2 #3).
