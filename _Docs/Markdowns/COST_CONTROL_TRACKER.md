# Cost control tracker

This tracker turns one session's case study into guards that keep the same costs from coming back anywhere in the
repository. CLAUDE.md §6.1 sanctions it. It is deleted by the pull request that closes its last row.

Rows are worked in the order of the *Critical path* line. A row reaches `done` only with evidence: the test that pins
it, shown failing on a deliberate break of the code it covers. Counts below are derived from the rows, never typed.

## Scope

- Smallest: about 2 h, rows C2 (heavy lanes queue and use every free slot), C4 (one status script, rarer check-ins)
  and C6 (diff-only, budgeted reviews). They cut the two largest repeat costs, slow test lanes and the coordinator's
  check-ins.
- Full: about 4 h, every open row below, C2 to C7 except the removed C1, as one pull request (two if C2 and C3
  are better reviewed apart).
- Choice: the full version, worked from this tracker in a new session (2026-12-23). The user removed C1 (a new
  session per body of work) the same day.

Estimate: about 4 h of wall time. C0 is merged (#1427). Each row is built and proven by its own worker with no
separate review round, unless the row says otherwise.

Critical path: C0 → C2 → C3 → C6

## Rows

| Row | Item | What it changes | Depends | Evidence | State |
|---|---|---|---|---|---|
| C0 | Cost guards (merged as #1427) | (1) `scripts/test.sh` warns, and `scripts/preflight.sh` fails unless `ALLWELL_HARNESS_WITH_FEATURE=1` is set, when a branch changes harness files and feature code together. (2) `scripts/test.sh` prints an estimated run time from recorded runs before it starts, with a second line when the estimate is over 45 minutes. (3) `tests/test_trackers_state_their_cost.py` requires each new tracker to have a Scope section, an `Estimate:` line, and a `Critical path:` that matches its rows' Depends column. Trackers already on main are exempt by name. | — | The guards' own tests, cases in `tests/test_guards_bite.py`, and a mutation of each branch shown red (24 mutations, each red) | done |
| C2 | Heavy lanes queue one at a time, each using every free slot | The container-wide gate in `scripts/test.sh` stops granting one slot per heavy run beside other heavy runs. A heavy run (a whole fast lane, or over 5,000 tests) waits for the gate, then takes all free slots, and its worker count becomes that number unless `ALLWELL_TEST_WORKERS` was set by hand. Light runs (a few files) still take one slot. The gate says on stderr why a run is waiting and what it will get. CLAUDE.md §2 and ARCHITECTURE.md §10.4 describe the new rule. | C0 | `tests/test_test_runs_share_a_gate.py` cases: two heavy runs queue rather than overlap; a heavy run alone gets every free slot; a light run beside a heavy one still starts; a hand-set worker count wins. Each case is shown red on a mutation. Shown red: 25 mutations of the gate and of the size rule, each by a named test; one more found a line that changed nothing, which is gone. | done |
| C3 | Tests that fail when the code they cover is broken, checked mechanically | A new `scripts/diff_mutants.py`. For each statement the branch adds to a non-test Python file (compared with `origin/main`), it makes one mutant: delete the statement, negate a condition, or replace a returned value with `None`. It runs the test files `scripts/lane_needed.py fast` selects for that file, and reports every mutant that no test kills, by file:line. It is bounded (a cap on mutants, a timeout per mutant) and uses `scripts/test.sh` so the gate applies. Builders run it before they report, and it replaces asking a reviewer to find untested branches. The §6.2 done-checklist names it. | C2 | Its own tests: a fixture repository where a covered statement's mutant is killed and an uncovered statement's survives and is reported; the cap and timeout are honoured `tests/test_diff_mutants.py`; shown red: 9 mutations by hand, and the script run on this branch, where it named two untested branches in C4, both tested now, one of them a wrong answer. | done |
| C4 | One status script; rarer check-ins | A new `scripts/fleet_status.py` prints the §6.3 item 9 status table from the worktrees (`.claude/worktrees/*`: branch, head, age, dirty), the run records (each lane's progress, failures, verdict from `lane_status.py`), the test gate's slots, free disk, and the backup loop's last pass. A check-in becomes one command. CLAUDE.md §2's *Waiting on a long run* and §6 set the cadence: every 60 minutes while an agent or a CI run is in flight, and none otherwise. A check-in that finds nothing new re-arms without a message. | — | Its tests over fixture worktrees and records, with right and wrong answers differing (a hung run, a dirty tree, a finished lane). `tests/test_fleet_status.py`; shown red: 15 mutations of the script, each by a named test | done |
| C5 | A dataset or fixture row records what is in the data first | The C0 tracker guard gains a rule: a row whose Item or What mentions a dataset, sample, archive or fixture must have a *Data checked* note (what was measured in the data, and when) before it leaves `open`. | C0 | Guard cases in `tests/test_guards_bite.py`: a dataset row in progress without the note fails, and one with it passes. **Data checked:** the row builds no dataset, so there was none to measure, 2026-12-23. Shown red: 8 mutations of the rule, each by a named case | done |
| C6 | Reviews read the diff, within a budget | A review brief template in CLAUDE.md §6.2. A first review reads the diff and the files it calls, not the whole feature. It runs `scripts/diff_mutants.py` (C3) rather than hand mutation. It reports within a stated token budget, about 3M weighted for an ordinary row, and asks before it exceeds that. The case study's figure goes beside it: reviews were 33% of the session's tokens, and single reviews reached 10–14M. | C3 | The CLAUDE.md text; `tests/test_doc_version_sync.py` and the docs lane pass The brief is in §6.2 item 2. | done |
| C7 | Harness changes land first, in their own pull request | The C0 warning becomes a failure in CI as well as in preflight, with the same override, when a pull request mixes harness and feature files. CLAUDE.md §6.4 rule 2 points at it. | C0 | A test of the CI step's decision function on mixed, harness-only and feature-only diffs Shown red: 7 mutations of the decision, of preflight and of the CI step, whose own script the test runs. | done |

Counts: 7 done, 0 in progress, 0 open. (C1, a new session per body of work, was removed by the user on 2026-12-23.)

## The case study these rows come from

These are measured on 2026-12-23 from the session's transcripts (`~/.claude/projects/<session>.jsonl` and its
`subagents/`) and from the run records in `/tmp/allwell-test-reports`. A script that reproduces them is described
under *Method*. Tokens are weighted as input 1, cache write 1.25, cache read 0.1 and output 5. That is an assumption
about relative price, so read the shares rather than the absolute numbers. Agent durations include idle time before a
resume.

**The whole session (2026-12-10 to 2026-12-23, the Z-stack work and then the sample datasets):**

- 1,416M weighted tokens across 659 agents and the coordinator.
- Reviews took 33% (286 agents), builds 32% (200), fix rounds 15% (136), the coordinator 17% and research 4%.
- 71% of the coordinator's tokens went on turns triggered by notifications, check-ins and agent reports, not by the
  user.
- Test runs: 65 were the size of a whole fast lane (15,000 or more tests). They took 56 hours in total, with a median
  of 61 minutes each, and 17 never finished. With two xdist workers the median was 29 minutes; CLAUDE.md §2's figure
  for four workers on a quiet container is about 4 minutes.

**The sample datasets alone (about 15 hours of wall time, for a request for "a quick way to download demo movies"):**

- About 77M weighted tokens: agents 65M (build and fix 39M, review 19M, research and design 8M) and the coordinator
  12M over 298 turns, each re-reading a median of 357k tokens of context.
- Test runs: 16 whole-lane runs, 16.8 hours.

What went wrong, and which rows answer it:

- **In planning** (the largest share):
  - an eleven-row design built whole, where one page with download and hand-off would have met the request (C0's
    Scope rule, CLAUDE.md §6.4 rule 1);
  - harness edits on the feature branch, which made every later round a whole-lane run (C0, C7);
  - a dataset built in before its contents were checked (C5);
  - a dependency chain presented as parallel work (C0's critical-path rule);
  - no estimate, and none restated when it slipped (C0).
- **In implementation:**
  - every first review rejected its row, largely over tests that a mutation left green (C3, C6);
  - one-worker lanes beside other lanes (C2);
  - row merges that broke tests in other rows (C3 run on the integration branch).
- **In coordination:**
  - check-ins every 30–35 minutes, each re-reading the whole context (C4);
  - the work run inside a twelve-day session (no row: the user removed C1).

## Method

The token figures sum the `usage` of each distinct assistant message, de-duplicated by message id, in the session's
JSONL and in each `subagents/<agent>.jsonl`. The agent's model and description come from the agent's `.meta.json`. A
coordinator turn is attributed to "notification" when the user entry before it carries a system notification, a task
notification or an agent message. The test figures come from each `.results` file's header (lane, commit, start), its
modification time (end), its collected count and its `finished` line. Re-measure before quoting the numbers in new
work: they describe this session only.
