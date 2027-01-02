# Code quality tracker — the findings of the codebase-wide audit at `52a4b1a`

This tracker turns the findings of a codebase-wide audit into rows a worker can carry out with no other context. The
audit read the application code (the entry points at the repository root and the packages `agent`, `analyze`, `core`,
`datasets`, `domain`, `pipeline`, `review`, `services`, `startup`, `ui`, `util` and `widgets`: 1,519 files and about
483,000 lines at commit `52a4b1a`) against a list of good coding practices, a list of mistakes that code written by an
AI assistant tends to make, and the rules that `_Docs/Markdowns/ARCHITECTURE.md` and `CLAUDE.md` state. It did not
read `tests/` or `scripts/` beyond measuring them, and it ran no test.

The audit found that the layering rules hold in the code, and that the implementation carries a consistent set of
habits that make it long, defensive and hard to read, a few of which can put a wrong number in the output without
saying so. The rows below are those findings. They are grouped by what kind of change they are, because that decides
how risky a row is and how it is verified:

- **A rows** fix a defect that can produce a wrong result or a crash. Each is small and stands alone.
- **B rows** remove defensive code that hides mistakes instead of preventing them.
- **C rows** change structure: a module in the wrong place, a function that does too much, a contract the code does
  not keep.
- **D rows** remove code that nothing uses.
- **H rows** remove comments that tell the history of the code instead of explaining the code.
- **Z1** measures the result.

The counts of rows in each state are derived from the State column and are deliberately not typed here.

## Scope

- Smallest: the A rows, the D rows and the H rows (the defects, the unused code and the history comments), about 8 h
  of wall time with three workers.
- Full: every row, about 60 h of wall time with three workers, most of it in B1 to B4, C1, C3, C9, C16 and C18, which
  each touch hundreds of call sites or a function of several hundred lines.
- Choice: Full, every row, chosen by the user on 2026-12-30 when the two sizes above were put side by side.

Estimate: 58 to 78 h of wall time in all for the chosen, full version, of which 23 h have passed. Measured at
2026-12-31 17:00 UTC: 34 of 73 rows are merged and five more are accepted; about a third of the rows were rejected
at least once, and three took four rounds. Since the user's ruling of 05:50 UTC two workers build at a time. A batch
takes 3 to 6 h from its start to its merge: a build of 1 to 2 h, a review of 10 to 30 min, a fix round for one batch
in three, and an hour or more of test runs, most of it spent waiting for the shared container. The rows left form a
chain of about eight batches (B1b, then C4, C9 and C17, C16, C22, H1, H2, Z1), which is 35 to 55 h; the rows beside
it fit in the second slot. The first figure, 60 h with three workers, was a plan. Each worker runs its own files, never the whole
lane (CLAUDE.md §6.4 #3). The coordinator tells the user when the expected finish moves by more than half again
(CLAUDE.md §6.3 #8, §6.4 #6).

Critical path: A1 -> B1a -> C9 -> C16 -> C22 -> H1 -> H2 -> Z1

The critical path is about 31 h of the 60 on its own (A1 1 h, B1a 3 h, C9 6 h, C16 8 h, C22 5 h, H1 5 h, H2 2 h, Z1 1 h), and
more workers do not shorten it: its rows touch the same files one after another. What parallel workers shorten is
everything beside it. Two things keep the chain from being longer than it must be: B1, C16 and H1 are each split by
package among the workers when their turn comes (see the rounds below), and a row that depends on an unfinished row is
based on that row's branch head and merges its later changes in, so no worker waits for an acceptance (CLAUDE.md §6.2).

## Rulings that bind the rows

These are decisions of the user. A worker follows them and does not reopen them.

1. **History comments (binds H1 to H4, and every other row that touches a comment).** Remove a comment or a docstring
   passage that tells the history of the code: what the code used to do, which incident or bug report led to it, which
   version, pull request, tracker row or audit item introduced it. Keep a passage, rewritten in the present tense, when
   it tells the reader how to avoid a bug: a constraint the code must keep, an order that must not change, an input
   that breaks the obvious implementation. The test for each passage is: *would a person changing this code make a
   mistake without it?* If yes, keep the constraint and drop the story. If no, delete it. For example, "the worker's
   first act used to clear this flag, which lost a Stop pressed before the thread was scheduled" becomes "Cleared here,
   on the caller's thread: a Stop pressed before the worker thread is scheduled must survive".
2. **The recommended readings are approved.** Where a row below says "Ruling:", the user has approved the
   recommended reading written there (2026-12-30): A2 reports a failed curation layer on the status line; A3 writes
   `NaN`, not `0.0`, for a region area that could not be computed, and the gate still passes such rows; A4 records in
   `pipeline_info.json` the channels whose flat-field or background field was requested and not applied; D2 keeps the
   view accessors that tests use to assert what a view shows and deletes the other test-only definitions with their
   tests. A worker still lists every user-visible string it adds or changes in its report.
3. **A17: flat-field the frames given to segmentation in combined `empty_well` mode too** (2026-12-31). When
   flat-field and background are both `empty_well`, the frames handed on to the seeded watershed and to Cellpose are
   flat-fielded, as they are when flat-field is `empty_well` with any other background method. The saved and measured
   image keeps its combined correction, computed from the unmodified raw frame.
4. **A12, a Disable box hidden under blank wells (ruled by the user):** the boxes stay visible. Under *From blank
   well(s)* each channel's **Disable** box is shown, with a note beside it that disabling the step there also leaves
   out the flat-field when both corrections come from blank wells. The tick applies exactly as it does today, so no
   saved job's numbers change. The pre-flight strip says before the run which channels will be left uncorrected.
   The alternative, a hidden box that does not apply, was declined because it changes what saved jobs compute.
5. **A15, scoring a merged plate (ruled by the user):** Merge plates keeps both plates' field-quality records, and
   each plate's fields are scored only against their own plate, so every record carries the plate it came from and
   the plate-relative metrics are compared within one source plate and timepoint. Pooling two plates imaged with
   different focus flagged 43 of 48 good fields on a small second plate and hid a truly soft field on each of two
   equal plates, in the review's simulation at `cb89e5697`.
6. **A18, a damaged curation file** (user, 2026-12-31): before the first save over a file that could not be read, keep
   it beside the new one under a name that says what it is (`cell_overrides.unreadable-<date>.json`), and say so on
   the status line. The kept copy is never rewritten or deleted.
7. **A22, *Run on* a server that cannot be used** (user, 2026-12-31): the run does not start. The form names the
   server and what is wrong with its entry in `remotes.toml`; the user corrects it or picks Local. The choice never
   changes to Local by itself.
8. **A28, closing the window while a Datasets job runs** (user, 2026-12-31): ask first, on the desk and on the phone,
   for every job, naming it. If the user goes on, the job is stopped, the process ends without an abort, and output
   that is not complete is marked as unfinished.
9. **Every row is built.** Asked whether the structural rows C1, C2, C3, C5, C8, C12, C14, C15, C18, C21 and C25 could wait for
   later, the user answered "Complete all work" (2026-12-31, Pacific time). None is dropped or put off for its cost, and a weekly
   quota that runs out pauses the work until it resets.
10. **How many workers** (user, 2027-01-01): one builder at a time, and at most four agents in all, only until the weekly quota
    resets (2027-01-02, 10:00 AM Pacific time). From then on the standing rules for parallel work apply again (CLAUDE.md section
    6.5): up to four builders on rows that share no file, plus their reviewers, under ten agents in all. Work stays in this
    session's own container.

## The inspector branch, worked on at the same time

`claude/intelligent-albattani-prnka8` (237 commits from `52a4b1a97`, 196 files; no pull request on 2026-12-31) changes
59 files that this work also changes. A trial merge at `b79e7b804` conflicts in ten: `ARCHITECTURE.md`,
`fold_change_controls_view.py`, `fold_change_specs.py`, `group_by_controller.py`, `inspector_service.py`,
`domain/fold_change.py`, `response/controller.py`, `scatter/cell_viewer_view.py`, `tests/test_guards_bite.py` and
`tests/test_response_tab.py`; C4 adds `barplot/renderer.py`. A second
trial at `760764859` (that branch at `cb29814e6`) conflicts in fifteen. One break is not a conflict: row D2 removed
`CollapsibleSection.contentLayout`, which that branch now calls in `review/features/tracking/_viewer_sections.py` and
`viewer_view.py`, so the merge must put it back.

Whichever branch reaches `main` second merges `main` and resolves these. C16, H1 and H2 touch nearly every file, so
they start after that branch has reached `main` and been merged here, or, if it is not ready by then, knowing the cost.
C22 follows C16 and Z1 follows H2, so they wait with them. H3 rewrites `ARCHITECTURE.md`, which already conflicts, so it
waits too. The user was asked whether to drop C16 to save its 5 to 10 hours and decided to keep it (2026-12-31).

**The trigger.** That branch has reached `main` when, after `git fetch origin main claude/intelligent-albattani-prnka8`,
`git merge-base --is-ancestor origin/claude/intelligent-albattani-prnka8 origin/main` succeeds. If the branch has been
deleted, or was merged as one squashed commit, look for its pull request as merged on GitHub and for
`review/features/tracking/_viewer_sections.py` on `origin/main`. The coordinator checks this at every hourly check-in and
before it starts a batch. Merging that pull request is the user's decision; no session of this work merges it.

**It has merged**, as pull request 1455 (`ef6aa7acd`, 2026-12-31 23:43 UTC). Steps 2 and 3 are done on
`claude/quality-merge-main` (`a4446964e`), built beside the batches in flight and not after them; the full lanes of step 4
wait until those batches have joined it, so that they run once.

**What to do then, in this order.**

1. Let the batches in flight finish and merge into the integration branch; start none of the waiting rows yet.
2. In a worktree of its own, on `claude/quality-merge-main` from the integration branch, merge `origin/main`. Resolve by
   editing the conflict markers, never with `--ours` or `--theirs` on a whole file. The two large ones are
   `scatter/cell_viewer_view.py` and `tests/test_guards_bite.py`. Where C4 moved code out of `barplot/renderer.py`, carry
   that branch's change to the file the code is in now.
3. Put back `CollapsibleSection.contentLayout`, and search that branch's changes for every other name this work removed or
   renamed (rows D1, D2, D3, C4, C9, C17), in strings as well as in code.
4. Run `ruff check .`, the guard family, and every lane in full on the merged tree (`ALLWELL_FULL_LANE=1`), then the
   full-app tests of the track viewer, the cell viewer and fold change. An Opus reviewer reads the resolved files.
5. Merge into the integration branch, measure the scorecard again (that branch's code moves the counts), and record the
   new starting figures of C16, H1, H2 and H3 in their rows.
6. Start C16 (it also needs C17), then C22, H1, H2; H3 may go beside them. Z1 is last.

**If that branch is not in `main` when every other row is done**, stop and ask the user whether to wait or to go on and
take the larger conflicts.

## Rules for every worker

Read this section before starting any row. Follow every numbered rule in it. It replaces any need to read `CLAUDE.md` in full; where a row needs more,
the row says which section.

1. **Work only inside your own git worktree**, on a branch named `claude/quality-<row id in lower case>` based on the
   integration branch your brief names. Never run, read or edit in another checkout.
2. **Reproduce the finding before changing anything.** Each row describes the code as it stood at `52a4b1a`, and line
   numbers will have moved. Open the code, confirm the finding is still true, and if it is only partly true, fix the
   true part and write in your report what you measured. If it is not true at all, change nothing and report that.
3. **Do not change behaviour unless the row says so.** B, C, D and H rows are behaviour-preserving. If a change would
   alter a number, a file's contents, a label or a log line a user reads, stop and report it as a question.
4. **Never edit the test harness**: `tests/conftest.py`, `tests/_lanes.py`, `scripts/test.sh`, `scripts/preflight.sh`,
   `pyproject.toml`, `tests/requirements-dev.txt`, anything under `.github/`. A change there makes every later row run
   the whole test suite. If a row seems to need one, report it instead.
5. **Run tests only through `scripts/test.sh`**, never `python -m pytest` and never a bare `pytest`. To run named
   files: `scripts/test.sh tests/test_a.py tests/test_b.py`, three files at most a call, which never waits in the
   queue. Never pass `-m slow`, and never interrupt a run you started. **A builder in the shared container does not
   run `scripts/test.sh` with no arguments**: that selection is 12,000 to 16,000 tests and 20 to 25 minutes, heavy
   runs go one at a time, and in round 1 the builders spent most of their time queued behind one another. The
   coordinator runs it once for each batch, on the batch's final commit, before merging. A builder in a cloud session
   of its own (see "Extra sessions") has the container to itself and does run it, once, after its last commit.
6. **A fix has a test that fails without it.** For an A row, write the test first, watch it fail with an
   `AssertionError` that says what the defect is, then fix the code. For the other rows, the existing tests must stay
   green, and where you delete a branch or a function you must show that nothing reached it: `grep -rnw <name>` over
   the whole repository, `tests/` included.
7. **A test asserts the value, not a property of it**, and its input must be one where the right and the wrong
   implementation give different answers. Before keeping a test, name the wrong implementation that would still pass
   it; if one comes to mind, the test is not finished.
8. **Tests that build a fake `ctx` or host with `types.SimpleNamespace` are part of the problem B rows fix.** When a
   test breaks because the code no longer tolerates a missing attribute, give the test the real state object (for
   example `review.core.dataset_state.DatasetState()`), never put the tolerance back.
9. **Before you report**, run, in this order: `ruff check .`; the guard family as one command,
   `scripts/test.sh tests/test_optional_returns_declared.py tests/test_no_unbound_names.py tests/test_no_silent_except.py
   tests/test_safe_helpers_used_right.py tests/test_architecture_contracts.py tests/test_layering.py
   tests/test_guardrails.py tests/test_complexity_ratchet.py tests/test_monolith_budgets.py
   tests/test_stale_app_attrs.py tests/test_doc_version_sync.py tests/test_ctx_app_burndown.py`; then every test file
   that imports a module you changed (`grep -rl "<module>" tests/`), three files a call; then, for each new branch
   of the code, break it by hand, name the test that failed, and restore it (`python scripts/diff_mutants.py` over a
   whole row's diff does not finish; give it one commit's paths with a 20-minute limit if you use it). All of it
   after your last commit: a figure in a report belongs to a commit.
10. **Budgets only move down.** `tests/test_monolith_budgets.py`, `tests/test_complexity_ratchet.py` and
    `tests/test_guardrails.py` hold line counts and complexity allowlists. When your change shrinks a file or takes a
    function under the threshold, lower the number or remove the allowlist entry in the same commit. Never raise one.
11. **Documentation moves with the code.** If you move, rename or remove a module, or change a contract, edit the
    section of `_Docs/Markdowns/ARCHITECTURE.md` that describes it so that it states what is true now. Write no
    version number and no note of when something changed. After a move, run
    `scripts/rename_sweep_check.sh <old path> <new path>`.
12. **Commit and push to your branch; open no pull request.** One commit per coherent change, with a message in full
    sentences. Update this tracker's row (State and Evidence) in the same commit as the fix. Leave `version.py` alone.
13. **The container is shared.** Other workers' test runs go on beside yours. `scripts/test.sh` queues runs so they
    cannot exhaust memory, and says on stderr when yours is waiting; wait for it. Leave `ALLWELL_TEST_WORKERS` and
    `ALLWELL_TEST_GATE` unset. Never delete anything under `/tmp/pytest-of-*` or `/tmp/aw-bt`, whatever it looks like:
    it may be another run's. Never stop a process by a pattern (`pkill -f`, `pgrep -f`); stop only a process you
    started, by its pid. Never rewrite a shell script that may be running: write the new file beside it and `mv` it
    over.
14. **Keep heavy work off the UI thread.** A change that makes a Qt slot read files, start a process or loop over
    every well or a whole image volume is a defect, even when the tests pass.
15. **Use inputs where right and wrong differ.** For this codebase that means, where the code under test can meet
    them: two or more of whatever the code loops over, nothing selected, one replicate, an uneven Z cut, a strided
    array, a missing pixel size, a `numpy.float32` where a `float` is expected, a path with a space, an archive that
    also holds `.DS_Store` and a directory entry. Never only the single, even, well-formed input.
16. **Read what earlier reviews found.** The section "What reviews have found" below lists the kinds of defect
    reviewers of this tracker's rows have already rejected work for. Check your own change for each before reporting.
17. **A row that is one edit made at many sites is done by a script.** B1a, B1b, B1c, B2, C14, C16, C18, H1 and H2
    are sweeps. Write a rewriting script over the syntax tree (`ast` to find and decide, exact source positions to
    edit, so comments and layout survive), keep it in your scratch folder and out of the repository, and have it
    print every site it changed and every site it left with the reason. Run it one package at a time, run that
    package's tests, fix or revert what they reject, commit. The script decides only what is decidable (the object's
    class declares the field; the import creates no cycle, checked by importing the module afterwards); what it
    cannot decide it lists and leaves for you to read. Put the script's text in your report, since the review reads
    the script and a sample of its edits, not every edit.
18. **Report** in this form: the row id; what you measured when you reproduced the finding; what you changed, with
    `file:line`; the test that pins it and the failure message it gave before the fix; the output of
    `python scripts/audit_scorecard.py` for the metric the row names; each branch you broke by hand and the test that failed; every
    user-visible string you added or changed; anything you did not do, and why.

A row's State is one of `open`, `in progress`, `review`, `done`, `ruling` (waiting for the user), `deferred` (with the
reason) or `declined` (with the reason, also written at the site in the code). A row goes to `done` only when a
reviewer other than its builder has accepted it.

## Baseline scorecard

Produced by `python scripts/audit_scorecard.py` at `52a4b1a`. Every metric counts application code only, and lower is
better for each. Z1 runs the same command and adds a column. The JSON form (`--json`) of this table is in the Z1 brief
so that `--compare` can read it.

| Metric | Baseline | Rows that move it |
|---|---|---|
| `broad_except_handlers` | 961 | B3, B4 |
| `comment_and_docstring_percent` | 21.2 | H1, H2, H3 |
| `definitions_referenced_nowhere` | 75 | D1 |
| `definitions_referenced_only_by_tests` | 189 | D2 |
| `files_over_2000_lines` | 19 | C3, C22 |
| `function_local_imports` | 4509 | C4, C16 |
| `functions_at_complexity_40` | 15 | C3 |
| `functions_over_100_lines` | 235 | C3 |
| `functions_over_10_parameters` | 133 | C1, C2 |
| `functions_over_complexity_40` | 9 | C3 |
| `getattr_with_default` | 3041 | B1a, B1b, B1c, C8, C9 |
| `hasattr_calls` | 259 | B2, C7, C8 |
| `history_phrase_lines` | 1171 | H1, H3 |
| `identical_function_bodies` | 12 | C12, C13, C15 |
| `renderer_ctx_references` | 637 | C4 |
| `state_py_function_lines` | 1139 | C5 |
| `tracker_tag_lines` | 610 | H2 |
| `transitional_bridge_lines` | 61 | C14 |
| `type_ignores` | 73 | C11 |
| `was_pass_tags` | 135 | B3 |
| `widget_lookups_by_string` | 554 | C18 |

The audit also gave each of seven dimensions a judgment from 1 (poor) to 5 (good), from reading the code:
architecture 3.5, implementation 3, readability 2, conciseness 2, reusability 3, modularity 3, over-engineering 3. Z1
judges them again by the same method.

## Rows

Every row has a branch and a hand-off branch, named from its id in lower case. A worker builds on
`claude/quality-<batch>`, where the batch is named in the rounds below, and the row's hand-off branch is
`wip/quality-<id>-handoff` (for example `wip/quality-c9-handoff`). The hand-off branch exists from the moment the row
leaves `open`; the coordinator's backup loop rebuilds it every ten minutes as the row's branch head plus one commit
that adds `_handoff/<id>/` with a `README.md` (where the row stands, what comes next, which rulings bind it),
`transcripts/` (the gzipped transcript of every agent that worked on the row) and `notes/` (its briefs and review
reports). A new session, or a different assistant, can pick a row up from that branch alone. The folder is never
merged: it is absent from the integration branch.

| Id | Item | Depends | State | Evidence |
|---|---|---|---|---|
| A1 | `process_image_group` hands its arguments to `process_volume_group` with `**locals()` |  | done | `process_image_group` names every argument and `**_not_used` is gone. `tests/test_volume_path_is_passed_every_argument.py` failed before the fix with `AssertionError: ['_not_used'] == []`; it asserts each value arrives as itself. The patched binding is listed in `BINDING_SEAMS`. |
| A2 | Six curation loads share one `try`, so one failure skips the rest unseen |  | done | Confirmed: a failing `load("cell_overrides")` left saved cells, field exclusions and triage unread with nothing on screen, and a corrupt file never raised at all because each loader caught its own read error. Each layer now loads on its own; a loader answers `False`, or the name of the part it lost, for a file or section that is there and unreadable. One `Loaded with N item(s) missing: …; …` line, in one toast with the load's other notices, names those layers, the wells field exclusions, QC thresholds or the crop could not be applied to, a `persistence.json` or `pipeline_info.json` that cannot be used at all, the malformed sections of a readable `persistence.json`, and saved-view gaps; it is posted again after the load's gating pass. The previous dataset's QC thresholds and saved cells are reset before the wells open, and its gating pass is cancelled (left running, it marked 18 cells in each of three wells of the next dataset as not included). A load that raises hides its bar and says so. Pinned by `tests/test_a_dataset_load_that_fails_part_way.py` with real corrupt files, with and without gating. Not covered: single bad records dropped inside a readable file, and what a later save does to an unreadable one. |
| A3 | `qc_region_area` is written as `0.0` when it could not be computed |  | done | Built as ruled: `compute_region_areas` and the record writer give `NaN`, and `compute_qc_pass` already passes a `NaN` row, so no gate code changed. `tests/test_uncomputed_region_area_is_not_zero.py` failed before the fix with `AssertionError: an area that was not computed reads as {1: 0.0, 2: 0.0}`; its gate test passed before and after (it pins the unchanged behaviour). |
| A4 | A frame whose flat-field is missing is saved as if corrected |  | done | Built as ruled: `pipeline/correction_shortfall.py` warns once per kind and channel per process and adds `uncorrected` to each field's quality record; `pipeline_info.json` totals it under `field_quality.uncorrected`. `test_a_correction_the_run_could_not_apply_is_named_in_pipeline_info` failed before the fix with `AssertionError: GFP was written uncorrected twice and the record says None`. A combined `empty_well` run also records the flat-field a channel with its background step disabled does not get (`test_a_disabled_top_hat_in_combined_mode_leaves_the_flatfield_unapplied_and_says_so`, failed first with `assert None == {'flatfield': {'GFP': 3}}`); which correction applies there is unchanged. The segmentation channel is corrected twice, for segmentation and for the saved and measured image, so a disabled first copy has its own kind, `segmentation_input`, and only the second decides the channel's `flatfield` record (`test_a_run_reports_the_saved_image_and_the_segmentation_input_separately` runs the command line on two workers; it failed first with `AssertionError: assert {'flatfield': {'DAPI': 6}} == {'segmentation_input': {'DAPI': 6}}`). It also holds that every saved image is identical and that every label image, and the per-cell area, intensities, region area and focus, are not, so the sentence says the numbers can differ rather than calling the measurements corrected. `test_region_area_and_focus_are_read_from_the_segmentation_copy` holds which columns come from the uncorrected copy, and `test_a_resumed_field_still_counts_in_the_total` that a field read back from its checkpoint is counted. The FOV checkpoint schema is 3, so fields saved by an older build are reprocessed once on resume; nanowell timepoint checkpoints share the schema and are measured again once too. Not covered: `fft_bandpass` with no usable cutoff and `fov_median` / `robust_mesh` with no finite pixels warn per frame, name no channel and are not in the record, because they use no field. |
| A5 | Remote shell scripts interpolate paths without quoting |  | done | Confirmed at every named site (`_log_would_delete`, upload verification, `_remote_file_size`, cache GC `listing_script`) and at more: the `glob_script` callers (CSV, finished-wells, tracking and nanowell listings), the hold log header, a `$VAR` scratch folder and the env name echoed by the conda guard. `tests/test_remote_scripts_quote_paths.py`, 15 of its 16 cases failing before the fix; remote lane 2245 passed, 57 skipped. An `ssh_alias` starting with `-` is refused. Review round at 8844fdd fixed: `release_batch`'s two listings quote the output folder, and `tests/test_remote_listings_are_quoted.py` holds every listing path in `services/` (red on those two sites first); `alias_refusal` is used by the loader (which leaves out only the bad entry), `write_remote`, the form, Test SSH and the bootstrap; three listing scripts run in a local bash. Review round at dfefe34 fixed: `RemoteHost.ssh_argv` and the rsync transport refuse the alias (and a host after `user@` that starts with `-`), so Fetch and Setup SSH Key start nothing and say why; the checkpoint probe quotes a recorded scratch folder literally and reads only the host's setting by the export's rule; the guard follows the text of every script `services/` sends, through its builders, and turns red on an unquoted folder in `remote_final_pass.py` and `remote_finished_wells.py`; a left-out entry is named in Manage Remotes, in a saved job's error and by the bootstrap, and no save replaces it. Every new condition broken by hand, each with a test that died; at 48b2ae5 the remote lane 2278 passed, 57 skipped, the guard family 67 passed. After that, `allwell-remote` prints the reason and exits 2, and a run driven with such a host, up to its first ssh and up to its launch, single-shot and batched, with and without a scheduler, starts nothing and ends with the reason. Review round at 2b5aeb2 fixed: the guard starts at the two calls every remote command goes through, follows every caller's arguments, and fails on a shape it cannot follow; it then takes away each quoting call in `services/` in turn: of 207, 181 are noticed and 26 are harmless to lose, in 24 rows with a reason each, and 13 rows name what is unquoted on purpose. It found the well names in the resume, listing and nanowell-release scripts and the running wells in the final pass, now quoted. A quote in the scheduler command (`--comment='5" gel $(…)'`) no longer breaks the launch script (it did before this row, at dfefe34 too); a granted node's job id must be a number, where it is read and where `sbatch` answers. `alias_refusal` also refuses a space, a control or invisible character and an empty host or user. A save or a delete keeps the comment above the next entry, and finds a header written with quotes or followed by a comment (both faults were there at dfefe34). Not in this row: the remote folder in an rsync argument is unquoted, which matters on rsync before 3.2.4. |
| A6 | The field name for crash diagnostics is a module global shared by threads |  | done | `pipeline/stardist.py`: the label is held in a `threading.local` and read through `fov_label()`. `tests/test_seg_fov_label_is_per_thread.py` failed before the fix with `AssertionError: {'A01_f1': 'B02_f7'} != {'A01_f1': 'A01_f1'}`. |
| A7 | `_process_groups_in_worker` declares two return values and returns four |  | done | Annotation and docstring now name the four values returned; the one caller (`process_well_zip_task`) unpacks four. No new test (the row needs none). |
| A8 | `LoadProgress` is entered by hand with no `try`/`finally` |  | done | Confirmed: an unguarded `load("sample_variables")` that raised left the progress bar on screen. The span is now `_restore_loaded_dataset` inside `with LoadProgress`; `_load_directory_held` went from complexity 48 to 22. Pinned by `tests/test_a_dataset_load_that_fails_part_way.py`. |
| A9 | The OME importer's default experiment name differs from the other importers' |  | done | Measured: the one application caller (`datasets/ome_import/apply.py`) always passes a name, `params.experiment or strip_ome_suffix(src.name)`, so no plate was mislabelled; only a direct call got `"ome"`. The parameter of `explode_ome_tiff` is now required. `tests/test_ome_explode.py` pins that (`DID NOT RAISE TypeError` before) and that two sources converted with a blank name keep their own. |
| A10 | Docstrings pushed below a statement are no longer docstrings |  | done | An AST scan found 22 (20 functions under `review/core` and `review/persistence` plus `build_image_table_tab`, and the class `PackedConverterController`); all moved first, and `tests/test_a_docstring_comes_first.py` holds it, with bite cases in `tests/test_guards_bite.py`. |
| A11 | A remote folder is passed to rsync unquoted, and rsync older than 3.2.4 lets the remote shell split it | A5 | done | Reproduced with rsync 2.6.9, 3.0.9, 3.1.3, 3.2.3 (upstream and Debian 11's), 3.2.4 to 3.2.7 and 3.4.1 (upstream sources built in the scratch folder) through a local stand-in for ssh: below 3.2.4 a space splits the path and `$(touch stray)` ran on the host side; from 3.2.4 a space and `;` are safe but a backtick, a newline and `[...]` still are not. All 13 places now call `remote_transport.rsync_remote` (backslash escapes; `--old-args` from 3.2.4, `--no-s` on 3.0 to 3.2.3, also for a `~` path), measured on each version with 31 folder names, upload, file and folder pulls. `tests/test_rsync_remote_paths.py` holds the words and that no rsync command names a remote path another way; the container has no rsync, so no test transfers. openrsync was not measured. The six follow-ups from A5's review are done: the guard fails on templates filled by name and follows every part of `posixpath.join`, and 182 of its 182 noticed calls name the file that lost its quoting (142 before). After the first review: a re-anchored nanowell CSV is pulled by its real name (a `my plate` prefix had handed the `*_<well>` pattern to rsync), a failed `--version` probe is not cached, an `sbatch` answer with a number on a line keeps its record, and `~` after the start and a leading `:` are dealt with. Not covered: rsync below 3.0 refuses several `host:path` sources in one command, as before, so the tracking pull of two or more files fails there. |
| A12 | The per-channel "Disable" boxes are hidden when background is `empty_well`, and a box ticked earlier still applies | A4 | done | Reproduced through the real form: ticked under Top-hat, the flag reached `_collect_run_spec` under *From blank well(s)* **and under *Field median*** with both boxes hidden. The boxes now show under every method but None (where a tick has no effect), with the note under blank wells, and the pre-run strip names the channels a tick leaves uncorrected. The sentence says, per segmentation method, what runs on the uncorrected copy (StarDist and classical: the nuclei; seeded watershed: the nuclei only, cells grown on the cytoplasm image; Cellpose: the cell outlines, nucleus channel unchanged; Label-free: nothing). Pinned by `tests/test_analyze_disable_boxes.py`, whole sentences. |
| A13 | `tests/test_home_plate_colors.py` builds a widget with no `QApplication`, so it aborts its worker when it runs first |  | done | Reproduced at `91bbbe872`: `scripts/test.sh tests/test_home_plate_colors.py` three times gave 5 failed, 12 passed each time (the five are one crash repeated); after the fix 13 passed, three times. A syntax-tree scan followed by running each of its 103 candidates alone found 10 other such tests, in 8 other files, which crashed in the same way; all 11 now take `qapp` and pass alone. No guard: deciding from the syntax tree gave 103 candidates of which 92 build no widget. The scan follows calls through imported names only, so a widget built by a method on an object is not covered. |
| A14 | `test_the_rail_reaches_n_of_n` fails with "OverflowRow already deleted" after two other files in the same process |  | done | Reproduced at `91bbbe872`: the three-file command failed 4 of 5; either of the first two files with the third passed 3 of 3, so no earlier test leaves a widget behind. The stale reference was application code: `widgets/plate_progress.py` stored the bound method `self._well_tooltip` on its own child plate (dashboard -> plate -> grid -> `_tooltip_provider` -> dashboard), so a dropped dashboard lived until the cyclic collector ran, which could be inside `OverflowRow.event` of the dashboard's own plate row. The plate now holds it weakly. No path in the application today drops a parentless dashboard (each is built with a parent), so a user could not reach the error. After: the command passed 10 of 10. `tests/test_a_dashboard_dies_with_its_last_reference.py`: 6 of its 7 failed before the fix. The converter, CZI and ND2 dashboards are never freed at all (signal lambdas), which is a leak and not this error. |
| A15 | Concatenate drops or misreports the uncorrected-frames record (`field_quality`) of the second dataset | A4 | done | Reproduced at `2982cda70`: a block only in dataset 2 was absent; a clean dataset 1 with an uncorrected dataset 2 read with no shortfall; Merge plates kept dataset 1's block (silent when only dataset 1 had one). `field_quality_record.combine_blocks` now adds both blocks for Concatenate and Merge plates and names a dataset with no usable record in `record_notes`; both tools warn. Pinned by `tests/test_concatenate_field_quality.py`. Fix round after review of `cb89e5697`: each block is cut to the wells and timepoints its dataset holds before combining (a stale well erased the other plate's uncorrected frames); notes state what they cover and are retired once measured or cut; Review scores a merged plate's plate-relative metrics within each source plate; the status line no longer reads clean over gaps. Third round, after review of `fb323611e`: which plate each well came from is the sidecar's own `plate_sources` block (`pipeline/plate_sources.py`), which every kind of run leaves in place, because tags on the field records were lost when a run replaced them (48/12 wells at focus 0.43/0.36 flag none after a full, `--only_wells`, incremental and forced run, local and remote; without the list over 20 fields); Cell Gating counts the fields too few to compare; notes name a folder and not its path, and cover fields of view. Pinned by `tests/test_plate_sources.py`. Fourth round, after review of `45be7ce93`: Concatenate listed the added dataset as one plate, so a later timepoint of a merged plate pooled its plates (12 of 96 good fields flagged, in place and in a new dataset); `join_over_time` now puts an added well on the plate the list has it on, and Concatenate in place gives the plates and flags (0) that adding the images to `in/` by hand does; a malformed list is warned of. Data checked: the inputs are synthetic sidecars built by the tests, whose field-quality blocks were read back before and after (no public dataset bears on it), 2026-12-31. |
| A16 | Subset copies the source plate's `field_quality` totals without narrowing them to the wells it keeps | A4 | done | Reproduced at `2982cda70` through `execute_plan`: keeping 2 of 6 wells wrote 12 of 12 fields across 6 wells, 6 uncorrected DAPI frames, and Review scored all 6 wells. `field_quality_record.narrow_block` now cuts the block to the kept wells, timepoints and fields; one with no per-field entries keeps no totals and says `NOT NARROWED`. Pinned by `tests/test_subset_field_quality.py`. Fix round after review of `cb89e5697`: a part-measured well left with no field is no longer reported as analysed before field quality was recorded, its missing count is what the kept images lack (else called an upper bound), and the subset warns of notes, kept uncorrected frames and partly measured wells. Data checked: the inputs are synthetic sidecars built by the tests, whose field-quality blocks were read back before and after (no public dataset bears on it), 2026-12-31. |
| A17 | With flat-field and background both `empty_well` and nothing disabled, the fluorescence frames given to the seeded watershed and to Cellpose are raw, and nothing records it | A4 | done | Reproduced first on an unevenly lit synthetic 128×128 plate with nine cells (StarDist stood in for; the watershed real): in combined mode the returned frames equalled the raw input, and the seeded-watershed outlines differed from a flat-field-only run by 756 of 16,384 label pixels (same 9 cells; 4,725 against 5,481 cell pixels; three cells 364, 361 and 346 px against 609), so area, every intensity column, region area, focus and the shape columns differed. After the fix: 0 pixels. Cellpose is not installed, so it was not run; its nuclei-channel image is checked by stubbing the model call. `_correct_image_group` returns the flat-fielded frames in combined mode and corrects the saved images from the unmodified raw. A missing field for a frame segmentation reads, the segmentation channel's included in either mode, is `segmentation_unflatfielded`; A4's disabled-step case keeps `segmentation_input`, so no stored record changes meaning. Each well's `.aw_settings/<well>.json` names the rule (`segmentation_frames_rule`) when this version wrote the well whole; an incremental run, a refused or failed well and a fetch merged into local rows leave it as it was, and no reuse reads it (`test_the_command_line_names_the_rule_only_for_the_wells_it_measured_whole`, `test_a_fetch_keeps_the_host_s_rule_only_when_it_is_true_of_the_rows_here`). A folder-wide key was built first and removed: two reviews found it true over wells it was not true of (a stopped forced run; a failed download; a disabled segmentation step). Checkpoint schema 4. `tests/test_combined_mode_flatfields_segmentation_input.py` pins it; its first form passed against the old behaviour and documented the difference. |
| A18 | After a curation file fails to load, a later save can overwrite the unreadable file with the new, nearly empty state | A2 | done | Named by the A2 fixer at `8dc79b98e` for `cell_overrides.json` and `cell_sets.json`, by reading; not reproduced. The fresh review of A2 was asked to drive the real save path. Reproduced through `load_directory`, each layer's save call and `flush_all`; close is `save_before_close`, switch a second `load_directory`. A file cut mid-record, after *edit / close / switch*: `cell_overrides.json` **lost** / kept / kept; `cell_sets.json` **lost** / kept / kept; `persistence.json` holding field exclusions, triage decisions, QC thresholds or the crop region, kept as `persistence.unreadable-1.json` / kept / kept; a truncated legacy `qc_params.json` kept / kept / kept. A malformed section in a readable `persistence.json`, for each of those four layers: **replaced** by the edit / kept / kept. The same results at `f7ad97952`, before A2. The change that keeps a copy waits for the user's ruling and is not built. Built: a refused edit of gates, ON cutoffs or fields of view with `pipeline_info.json` there now shows the warning sample definitions show (`registry.say_not_saved`), pinned by `test_a_refused_gating_edit_is_said_on_screen` and `test_a_gating_edit_that_is_not_refused_says_nothing`. Accepted at `8f7a67737`: the file is copied beside itself before the first save over it, and is taken over section by section once it can be read. |
| A19 | A `persistence.json` that is not UTF-8 aborts the whole load | A2 | done | Reproduced through the real load: the load stopped with `UnicodeDecodeError` and `Could not finish loading … — see the log.` `_doc.read` and the migration of old sidecars now treat undecodable bytes as an unreadable file, which A2's line names, and a file with a byte-order mark is read. The same narrow handler sat in eight other readers (`sample_variables`, `sample_definitions`, two in `gating_state`, `viewer_state`, `smfish_frames`, `pipeline_info_compute`, and the old `qc_params.json`) and is widened there (`util.json_write.JSON_READ_ERRORS`); since those readers then answer as if there were no file, the load asks once whether `pipeline_info.json` is unreadable and names it, and no save replaces it. A `persistence.json` that reads again (repaired, or a first read that failed once) is neither set aside nor written over by a later save, and the first save refused for it is said on the status line and in a toast; an old `ratios.json`, `heatmap_layouts.json` or `line_order.json` repaired beside it is absorbed. The toast of a long report is cut to six short items. Pinned by the `not_utf8`, whole-document, reads-again, repaired-sidecar and byte-order-mark tests of `tests/test_a_dataset_load_that_fails_part_way.py`. |
| A20 | A single bad record or value inside a readable curation file is dropped without being named | A2 | done | Named by the A2 fixer: a dropped row, or `"min_area": "large"` becoming unset; only whole files and sections are reported. Reporting half built: each of cell overrides, saved cell sets and their cells, field exclusions, triage decisions and QC thresholds counts what it could not use, and a saved view of schema 999 and a wrong-typed block of a readable `pipeline_info.json` are named; the good records load (tests at the end of `tests/test_a_dataset_load_that_fails_part_way.py`). The half about keeping a copy of the file before a later save waits for A18. Not covered, because none of them is one of the six curation loaders: a single wrong-typed value inside the gating block (`cell_gating._write_gating_block_to_slice` skips `"high"` and coerces `"5"`), bad entries inside sample definitions and sample variables, and the other view sections. Data checked: 2026-12-31, each bad record was written into the mini dataset the test builds and loaded through `load_directory`. |
| A21 | "Save to Saved Plots" shows a failed save as a success toast | C11 | done | Reproduced through the real card before the fix: with no dataset and with an unwritable `saved_plots` folder the hover buttons and Share's *Save to Saved Plots* showed *Save failed: …* in the success colour; the full app lets a user reach it (Plotting ▸ Heat Map with nothing loaded, Share ▸ Save to Saved Plots). `save_figure_to_gallery` returns `widgets.outcome.Outcome`, which replaces `CopyResult`; the card's toast, the Image Table, the Cell Inspector, Batch Export's count and the agent's refusal read it. `tests/test_a_failed_save_is_typed.py`, `tests/test_cell_inspector_app.py::test_the_save_button_says_what_the_save_did`, `tests/test_batch_export_destinations.py` (a refused record, and a batch part refused and part filed), a handler that returns no `Outcome` is toasted as a failure (`tests/test_a_failed_save_is_typed.py`), the copy default of a build without the library is a failure (`tests/test_plot_card_actions_a8.py`), `tests/test_agent_save_plot_app.py`. |
| A22 | Four messages are untrue for a server left out of `remotes.toml` | A5 | done | Reproduced at `ec81de571` with one good and one left-out entry in both orders: `Unknown place to run 'bad'. Available: this computer, good.`, `Unknown saved connection 'bad'. Available: good.`, *Run on* reading `Local` with no line after a reload, and `allwell-remote` and the probe saying none is configured. Each now says A5's sentence; *Run on* keeps the server and the line under Run says why before Run is pressed, also for an entry that changes while the app is open; a saved job, a queued run, the MCP window and a request naming no place do the same; the job-closed line needs a submitted job (a refused launch and a full cache hit submit none). `tests/test_a_left_out_server_is_said_to_be_left_out.py` and new cases in `tests/test_a_remote_run_says_how_it_ended.py` and `tests/test_remote_spawn_phases.py`. A server deleted from the file stays chosen, and a file unreadable at start, or gone or emptied after that, leaves *Not chosen*, also in a form put back after a job's edit. |
| A23 | The application aborts when a cancelled gating pass outlives the pass that replaces it | A2 | done | Reproduced by the fourth review of A2 at `9d57c1843` through the real load, with one well slowed (`QThread: Destroyed while thread is still running`, then `Fatal Python error: Aborted`); starting two passes in a row aborts the same way on the merge base with `main`. Fixed on batch `a-review` at `c7f05a2e2`: `core/worker_bridge.py::keep_until_finished` holds a cancelled worker until its thread ends, and the pass that replaces it waits for it on its own thread; tests in a child process for another dataset, the same dataset again and the window closing. Quitting is row A25. |
| A24 | A gating pass run on the UI thread does not wait for the pass it cancels | A23 | done | Reproduced: with the old pass held in the first, a middle or the last well, that well ended with the old gates' verdict. `GatingWorker` now checks for a cancel and writes under one lock that `cancel` takes. `tests/test_a_gating_pass_on_the_ui_thread_outranks_the_one_it_cancels.py`. |
| A25 | Quitting while a gating pass is still inside a well aborts the process | A23 | done | Reproduced through `allwell.main()`: exit code -6 with a pass held in a well. Quitting now waits at most 5 s in all for kept threads after the window has gone, then flushes the log and ends with the event loop's exit code without destroying a thread (`core/worker_bridge.py::exit_past_running_threads`); an ordinary quit waits for nothing. `tests/test_quitting_with_a_pass_still_running_ends_cleanly.py`; the review measured 5.6 s and exit codes 0 and 7 through the real `main`. The Datasets workers are row A28. |
| A26 | A refused save is announced on the very reopen that repairs it, or over another dataset | A19 | done | Reproduced by the A19 review at `c7f05a2e2`: nothing is lost, but the notice tells the user to do what they have just done, or says "this dataset" of the one they left. Reproduced through the real load: after a repair, reopening the folder and opening another one both showed `persistence.json could not be read when this dataset was opened …`, raised by the outgoing view's save, with no edit made. Now a reopening with no edit says nothing; one after an edit says `Changes to <name> made before it was reopened were not saved; make them again.`; opening another folder names the dataset left. Both follow the load's own lines, after its gating pass too, and are said when the new load raises. Pinned by `test_the_refused_save_is_said_only_where_it_is_true` and its neighbours (12 fail without the change), and the `section in doc` sites by the two `test_a_null_section_*` tests. Data checked: 2026-12-31, the mini dataset with a `persistence.json` cut short and then restored, opened through the real load; the outgoing save refused it. |
| A27 | A cancelled gating pass writes the previous dataset's hand exclusions onto the next one | A24 | done | Reproduced before the fix: with X's pass held in its last step and Y opened and re-gated, Y's A02 had 5 cells with `Curation_Pass == 0` (expected 0); with the exclusions cleared during the step, A02 and B02 each kept 5. The step now takes and writes each well's frame under the pass's lock and reads each override after taking the frame; on two 3,000,000-row wells with 400,000 exclusions the longest hold was 11.1 ms of a 16.2 s step. `tests/test_a_cancelled_gating_pass_writes_no_curation.py`, `tests/test_quitting_with_a_pass_still_running_ends_cleanly.py`. Data checked: 2026-12-31, two synthetic datasets with the same well names, five cells excluded by hand in each of the first one's two wells and none in the second. |
| A28 | Closing the window while a Datasets tool runs can abort the process | A25 | done | Reproduced through `allwell.main()` in child processes, with no question in any case: a sample preparation, Zip Loose Folder in place and an undo aborted (exit -6), the first two leaving a folder with no mark; five other writers kept the process alive with no window until the whole job had run. Now the close asks once, naming the job, at the desk and on the phone; a job still running 5 s after the window has gone is cut off with exit 0; Sample Data and Zip Loose Folder in place leave an unfinished mark. `tests/test_closing_while_a_datasets_job_runs.py`, `tests/test_a_datasets_job_is_known_to_the_close.py`. A stopped Zip Loose Folder in place is finished by running it there again (`tests/test_zip_in_place_stopped_is_finished_from_the_app.py`): with the recorded schema and separator, and only once every image of the schema is in a whole archive; an image is deleted only when the archive on disk reads back the same one, and a folder without the mark is left as it always was. Data checked: 2027-01-01, small plates and archives the tests and probes write, run through the real worker and read back byte for byte: every image was on disk or in a whole archive after a hard exit or a full-disk error at five points of a rewrite (no public dataset bears on it). |
| A29 | Three remote defects the A11 review confirmed: several rsync sources on rsync 2.6.9, a Delete that does nothing, a `~user` folder | A11 | done | Reproduced at `f5a2c9b05` with the real functions and rsync reported as 2.6.9: one command with four remote sources; `delete_remote` returned False for dotted keys and for an inline table, the file unchanged; a `~bo/s` staging folder loaded and was quoted `'~bo/s'`; `Submitted batch job 4002` lost its record. Now one command per file below 3.0 (the only rsync command in `services/` with several remote sources: the uploads, the code sync and the record copies name several local ones), a refusal for each form of Delete, `~user` refused by the form and the entry left out of the file's servers, and the record kept for any whole number with `scancel N` only for `sbatch`'s own line or a number that nothing else in the answer competes with (the first review found four answers that named a wrong one). Pinned in `tests/test_track_remote_fetch.py`, `tests/test_remote_config_writer.py`, `tests/test_remote_dialog.py`, `tests/test_remote_hold_request.py`. |
| A30 | A gating pass changes widgets from its worker thread | A27 | done | `GatingWorker` calls `drop_cached_statistics`; `refresh_inclusion_controls` runs on the interface thread when a pass ends, and raises anywhere else. Measured on the mini dataset with every page built: one pass made 269 widget calls off the interface thread before, 0 after; no other worker pass measured made any. Pinned by `tests/test_a_gating_pass_touches_no_widget.py` and `tests/test_a_curation_write_goes_to_the_frame_it_read.py`. |
| A31 | A batched remote nanowell run writes a cutoff of 0 for the wrong channel | B1a | done | Reproduced at `f5a2c9b05` on a nanowell run made by `main` from the form's argv: single shot wrote `{'phase': 0.0}`, the pass after batches warned of no usable image pairs; with `GFP` as the form's nuclear channel and also a fluorescence channel it wrote `{'gfp': 0.0}` and Review counted 1 of 1 cells ON (0 of 1 at the default 50). Now built by `flag_options_from_argv`, which needs no input folder: thresholds and lines match the single shot. Well-plate runs (Otsu, control wells, switched off, seeded watershed): the same before and after. `--nanowell_format` is the flag the pass had not been given. No other pipeline settings are built by hand from an argv in `services/`. Pinned in `tests/test_zstack_remote.py`. |
| A32 | The main window replaces the load report on its status line at once | A20 | done | Confirmed in the real `AllWellApp` by the A20 review, the same at `7a2d30e2f` and `079ad347b`: after a load with one bad override and one bad threshold the line read `Loaded: d1`; only the 12-second toast carried the report. The load now records in `DatasetState.reported_for` that its line holds a report, and the window leaves the line alone for that folder. A toast also writes the status line, so a refused save of the dataset left no longer replaces `Could not finish loading …`; a load that raises puts the replicate unit back to wells and refreshes the controls. Pinned by `tests/test_the_load_report_stays_on_the_main_window.py` (full-app; all of its first five tests failed before the change). Data checked: 2026-12-31, the mini dataset with a `cell_overrides.json` cut short, loaded in the real `AllWellApp`. |
| A33 | Bad gates and cutoffs vanish without a word, and a gating reload says what is not true | A20 | done | Confirmed by the A20 review at `079ad347b`: gates `"high"`, `"5"` and `true` load as nothing, 5.0 and 1.0; when `pipeline_info.json` becomes unreadable during a session, gates of 500 and a cutoff of 12 become empty and the screen says "Review now shows the saved values". `persistence/cell_gating.usable_block` now leaves unset, and the load report counts, what is of the wrong type. A sidecar that cannot be read takes nothing off the screen and the save says so; the first save after a repair says it is saved, or that the file's other values replaced the edits. A reset the file refuses is reported as `FAILED: gating`. Pinned by `tests/test_gates_and_cutoffs_that_cannot_be_used.py` (45 of its first 48 cases failed before the change). Data checked: 2026-12-31, the mini dataset with one bad entry of each kind, and with `pipeline_info.json` cut short, removed, and holding a number in the block's place. After review: an edit the file refuses to take is held through a channel switch until a save lands, one not saved because the file is gone is said, one reading of the file serves each check, and a load that fails after its view is restored leaves the dataset's replicate unit. |
| A34 | The Tracking editor does not say what a deleted cell took out of the tracks | D2 | done | Found by the D1/D2 review: `review/data/track_store.py::removal_notes` words it and nothing calls it. Built at `dc6783dca`: `tests/test_tracking_editor_says_what_an_edit_removed.py` (real `ReviewApp` and editor): erase, redo, redraw on a plane. Data checked: the tracked fixture's nucleus 2 divides into 3 and 4 after 01h30m, 2027-01-01. Review fixes: an undone or discarded redraw is not announced, and the cells named after an edit are those the corrected links left without a parent, a merge included. |
| A35 | The main window names the wrong dataset, and never shows its counts | A32 | done | Confirmed by the A32 review at `ea29c037a` in the real `AllWellApp`. Built at `e6aaf0244`: `tests/test_the_window_names_the_loaded_dataset.py` (real `AllWellApp`), which failed before the fix. Data checked: a one-well dataset loaded beside an empty folder and a second dataset, 2027-01-01. Review fixes: every load ends in `load_directory`, which tells the window, Home's Reload and a failing one included. |
| A36 | A dataset whose load failed is saved over when it is left | A32 | done | Confirmed by the A32 review at `ea29c037a`: a saved `use_fov_replicates: true` became `false`. Accepted at `06d1ea97d`. Data checked: 2026-12-31, the synthetic mini dataset with every kind of saved section in it, stopped at several points of the load, and 2,000 random sequences of saves, repairs and reopenings. |
| A37 | The end of a gating pass wipes the notes about incomplete wells and unusable field labels | A32 | done | Confirmed by the A32 review at `ea29c037a`. Built at `9b12a7ba7`: `tests/test_the_load_report_stays_on_the_main_window.py` with a gating pass held open until the load has ended; three notes and a failed load's sentence were lost before the fix. Data checked: the app's mini dataset with each note produced in it, 2027-01-01. |
| A38 | Restoring a Saved Plots record drops unusable gates without a word | A33 | done | Read by the A33 review at `ea29c037a`, not run: `restore_gating_block` discards the list of what was lost. Built at `adeca205f`: Reproduced: one bad floor or scatter gate beside a good one was dropped with no word. `tests/test_a_restored_saved_plot_names_the_gates_it_left_out.py` (real `ReviewApp`, the card's *Restore settings*). Data checked: the app's mini dataset with one bad gate among good ones, 2027-01-01. |
| A39 | The flat-field preview estimates its field from another plane of a stack cut to some planes | B1b | done | Confirmed by the B1b review at `f12cc46a6` with `_estimate_flatfield` on a 5-page file holding planes 3, 5, 7, 9 and 11 of 12. Built at `84eb6c5fa`: `tests/test_the_flat_field_preview_reads_the_runs_planes.py` (real `ReviewApp`; a plane, a range and a stride), all four failing before the fix. Data checked: a 5-page stack holding planes 2, 4, 6, 8 and 10 of 12 with its acquisition record, 2027-01-01. |
| A40 | After a failed load, an edit replaces the saved groups, gates and field selection in `pipeline_info.json`; malformed rows in a readable section are dropped at the next save | A18 | done | Confirmed by the A18 review at `8a3a770c0`: `X_GROUP` became `NEW_GROUP`; one bad ratio, selection and junk entry vanished with no copy or message. Fixed: the three saved blocks of `pipeline_info.json` are noted (stopped load, bad row, wrong type, unreadable file) and the file is copied before a block is saved over (`keep_copy.may_replace_block`); `persistence/losses.py` counts dropped rows for the load report. `tests/test_saved_blocks_and_rows_are_kept.py` failed before (no copy, `[] == ['pipeline_info.unreadable-1.json']`). A block absent at opening, or whose loader raised or got nothing, is kept too; each reader reports what it leaves out, so older forms get no message (`tests/test_what_a_load_did_not_get_is_kept.py`, `tests/test_healthy_saved_work_gets_no_message_and_no_copy.py`). What a session wrote stays known after a writer that records nothing (a spot threshold, the end of a run), and a block another window wrote during a save is still copied (`keep_copy.record_of`, `tests/test_a_session_knows_the_blocks_it_wrote.py`, 13 of 19 failed before: four copies of the session's own work). Data checked: mini dataset with one selection, one variable and one gate block, and with one bad row in each, 2027-01-01; twenty healthy datasets saved byte for byte as at 418477b10 apart from minted ids and times, 2027-01-01. |
| A41 | Opening a dataset within the save delay writes the new dataset's Z setting into the old one's saved quality cuts | A18 | done | Confirmed by the A18 review at `8a3a770c0` and on `adf2e7355`: a focus cut of 0.09 was stamped `middle` instead of `max` and deleted when the dataset was next opened. Fixed: `load_path` hands the new folder's `in_dir`, `pipeline_info`, extractor and smFISH channels to `load_directory`, which takes them on after the outgoing save and only for a folder with wells. `tests/test_leaving_a_dataset_saves_it_under_its_own_settings.py` and its `_app` file failed before the change (`(0.09, 'middle') == (0.09, 'max')`; the real app lost the cut). Data checked: two mini datasets, Z handling `max` and `middle` over 5 planes, 2027-01-01. |
| A42 | `tests/test_track_feature_removable.py` fails on `main`: its list of Tracking options is out of date, and sixteen of the tests that must survive the feature fail without it | - | done | Confirmed while merging pull request 1455: the same two tests and the same sixteen inner tests fail on `main` at `1abb6d21c` and on the merged code. Fixed with C24 on `claude/quality-c24`. |
| A43 | One malformed row in a readable section of `persistence.json` is dropped with no copy, and Concatenate replaces a destination `persistence.json` that it cannot read | A18 | done | Confirmed by the second A18 review at `4709f5c4d`: ratios, saved selections, heat map layouts and Saved Plots each lost one bad row; `carry_inclusion` replaced an unreadable file, a JSON list, and a good file that starts with a byte-order mark. Fixed: a bad row or value in ratios, saved selections, heat map layouts, Saved Plots, line order, Batch Export groups, Nanowells, Multivariate and the saved view is named by the load and `persistence.json` is copied before it is saved over (`persistence/losses.py`); `inclusion_carry` reads utf-8-sig and copies an unreadable or non-object destination (`domain/kept_copy.py`), and Concatenate's summary names the copy. `tests/test_a_bad_row_in_a_saved_section_is_kept.py` (9 of 10 failed before) and `tests/test_carried_inclusion_keeps_a_copy.py`. The load's report comes from the readers themselves (`lost` lists, `domain/saved_shapes.py`, `usable_view`), not a second parse; the dataset tools read a source with a byte-order mark. Data checked: mini dataset with two bad sections at once; destination files cut short, a list, non-UTF-8 and with a byte-order mark, 2027-01-01. |
| A44 | The Tracking editor jumps to the first frame after a mask edit lands, and loads leave smaller things unsaid | A34, A35 | review | Items 1, 4, 5, 6 and 7 reproduced and fixed, each with a test; items 2 and 3 do not happen (2 has a sibling that did, the recent-dataset list, fixed). Data checked: the tracked-dataset fixtures, 2-D and whole-volume, where each case was reproduced (2027-01-02). |
| A45 | Two windows on one dataset: a window that opened a good `persistence.json` writes its older copy over what the other window has saved since | A18 | review | Reproduced by the fifth A18 review at `1cb4a1404`: window 1 saves, window 2 opens, window 1 excludes a field, window 2 saves its line order, and the exclusion is gone from the file with no copy and no message until window 1 saves again. Built: `persistence/as_read.py`; each section and cell file counts as read at its value when read or last saved, unchanged is carried on, changed by both is copied as `<name>.replaced-<n>.json`. Pinned by `tests/test_two_windows_on_one_dataset.py` (one window alone in random sequences: no copy, no message). Data checked: 2027-01-02, two real shells on one folder (exclusion lost before, kept after); 2.30 MB document, save of one large section 95 ms before, 172 ms after, of a small one 105 and 118 ms, load 236 and 248 ms. |
| A46 | Batch Export's scatter per-cell CSV does not use the axes chosen for the export | C22 | done | Found by the C22 review at `090d57f8d`, and the same at `32a741229` and on `main`: `_run_scatter_axes` is set to `None` and read, and never assigned. With X = DAPI on the scatter page and X = GFP in the batch, the per-cell file held `dapi_mean_intensity` beside a GFP figure. Fixed: the run's `ScatterAxes` is handed to the per-cell writer (`run_scope`) and the attribute is gone; the bar per-cell file's overlay note now follows the export's display, not the Bar tab's. `tests/test_batch_export_scatter_cell_file_uses_the_run_s_axes.py` (8 failed before the fix). Data checked: the mini dataset's GFP (101 to 126 at 0 h) and mCherry (50.5 to 63) columns differ in every cell, and each floor and cutoff splits them; measured 2027-01-01. |
| A47 | Changing Channel while Batch Export runs puts the new channel's name on figures drawn from the old one | C22 | done | Found by the C22 recheck, the same at `32a741229` and `e3035b68b`: two groups exported on GFP through the real line panel, Channel changed to MCHERRY after the first figure. The second figure's title and axis say MCHERRY over GFP values; its CSV is right. Fixed: line, bar and response renderers take the run's `ExportColumn`, and the line title takes the run's control; the response title dropped or kept "(above threshold)" from the live column. `tests/test_batch_export_titles_name_the_run_s_channel.py` (6 failed before the fix) and the guard in `tests/test_batch_export_run_snapshot.py`, which now follows every call a job makes. Data checked: the same mini dataset, both groups on the same wells so their files must be identical; measured 2027-01-01. |
| A48 | The scatter per-cell file marks cells the figure drew as not drawn | A46 | done | Reproduced through the Scatter tab's Save cell data and Batch Export: floor off with values at and below zero, and a mean floor of 103.5 on X = GFP Total Intensity, marked cells the figure drew as below the floor. The axis marker now asks `fluor_floor_judges_column`, as `_cells.py` does. The ON cutoff marker (`plot_above_threshold`) goes through `on_cutoff_for_column`, the resolver every aggregate plot uses, and is unchanged. No third floor rule differs: the other sites compare the mean column with `active_fluor_gates`. `tests/test_scatter_per_cell_file_marks_the_floor_the_figure_applies.py` (4 of 6 failed before the fix). Data checked: the mini dataset with GFP shifted down by 103 (values at and below zero) and a total column at half the mean; measured 2027-01-01. |
| A49 | Changing Control or the display settings while Batch Export runs changes or blanks the later figures, and the run still ends with its tick | A47 | done | A run now holds the shared state (`_run_settings.py`), the Control row and the scatter's options from its start, and says `control not found`. `tests/test_batch_export_a_run_keeps_its_settings.py` changes them after the first figure of a two-group run in every mode and compares figure texts and file bytes with an undisturbed run: 11 of its first 12 cases failed with an AssertionError on `895078a1b` (side views passed: it already read nothing live). The guard follows names as well as calls, through every module of the package. The Response tab's X and series variables are held too. Which cells are counted is not held: verdicts are judged by the window's state whichever thread reads a well (`thread_scoped.live_state`), and the closing message and the manifest say when it changed mid-run. The same file runs on a real worker thread, changes the exclusion, chosen fields and gating mid-run in five modes and compares the window's verdicts with a fresh read, and traces every state field a run reads live against a written list. Data checked: the mini dataset, the nanowell and whole-volume fixtures the tests build, measured 2027-01-01. |
| A50 | Four smaller losses around a load: spot thresholds, Recent Datasets, a raise in the automatic-threshold pass, and the saved view's `tabs` | A40, A43 | open | Measured by the A40 review at `2c68e2b31`, the first two the same at `418477b10`. |
| A51 | Remote leftovers: `~user/` in the scratch directory, a race over a remembered answer, and three smaller untruths | A5, A22 | open | The first two were confirmed by earlier reviews; the other three were read, not run. |
| A52 | Import and close leftovers found while A28 and D3 were reviewed | A28, D3 | open | Found by reviews; the brief lists them. Reproduce each first. |
| A53 | The note that the cells counted changed during a batch export misses two cases | A49 | done | Measured at `c667b5b9d` by the A49 re-check: groups of 12 / 6 / 12 and 12 / 6 / 6 cells, and no note. `tests/test_batch_export_a_run_keeps_its_settings.py`: a change undone again, a hand exclusion made in place and one made after the last figure are each named. |
| A54 | A pipeline re-run drops the saved sample variables and spot thresholds from `pipeline_info.json` | A40 | done | Both are in `USER_SIDE_BLOCKS`; `tests/test_saved_sidecar_blocks_survive_a_rerun.py` runs the real writer and the remote fetch over every saved block, and fails with either entry removed. Data checked: 2027-01-02, a file holding all seven blocks through `write_pipeline_info`: `variables` and `smfish_thresholds` lost before, all kept after; Subset, Merge plates, Concatenate and Validate keep dataset 1's. |
| A55 | Two rare ways one window's save still replaces another's work, and two untested lines | A40 | review | Measured by the A40 review at `98b95b82d`; the same at `418477b10`. Built: the four items, pinned by `tests/test_two_windows_on_one_dataset.py`, `tests/test_an_infinite_heat_map_index_is_left_out.py` and `tests/test_saved_sidecar_blocks_survive_a_rerun.py`. Data checked: 2027-01-02, each of (1), (2) and (4) reproduced or failing before its change on real files in test folders. |
| A56 | Two Datasets tools drop a second dataset's saved blocks unsaid, and a kept spot threshold can mislead | A54 | open | Measured by the A54 builder and its review at `6559bee55`. |
| B1a | `getattr` with a default on declared fields: `pipeline`, `process_microscopy.py`, `services`, `analyze` | A1, A5 | in progress | PARTIAL. `getattr_with_default`: 2450 to 2291 app-wide, 159 converted (`process_microscopy.py` 4, `pipeline` 32, `services` 106, `analyze` 17); `hasattr_calls` 249, unchanged. Left in these packages: 170 on `self` in `analyze` (C9), 21 in the files other batches hold (`remote_transport` 8, `remote_fetch` 4, `remote_fetch_nanowells` 3, `remote_hold` 3, `remote_plate_grids` 2, `remote_upload` 1), and 169, by reason: 41 object may be `None`, 38 third-party object, 29 union, optional protocol or introspection, 17 platform attribute, 16 `args` built by a producer that can lack the flag, 15 computed name, 8 attribute set only later or by an optional section, 4 stand-in runner of `RunWindow`, 1 identity-rules digest (`Timepoint._loader`: declaring it would change the digest `IDENTITY_VERSION` pins). A classical-threshold plate run through `process_microscopy.py` in two settings gives identical CSVs and archives, and the same JSON apart from times and paths; the argument list from three Analyze form states is identical. |
| B1b | `getattr` with a default on declared fields: `review` outside `features` | A2 | in progress | PARTIAL. `getattr_with_default`: 2280 to 2078 app-wide, 202 converted (`review/core` 75, `review/data` 70, `review/domain` 42, `review/persistence` 15). 520 left in these packages: 88 are chains that start at the bare context, written for a caller that passes none or a partial one (commented); 16 read a runtime namespace a stand-in page may not carry; 1 is read by the flat-field preview's worker on a snapshot without the field (`dataset_dims.source_planes`); 11 name a field the class does not declare (feature slices); 130 are third-party objects and `_aw_` marks; 95 are on the window, application or a panel; 179 are on receivers whose class was not established. 38 more are in the files other batches hold (`load_controller.py`, `cell_gating.py`, `_doc.py`). A real window over the mini dataset draws the same figure data, warnings and dataset files (apart from the summary fingerprints' file times) at base and head. |
| B1c | `getattr` with a default on declared fields: `review/features` |  | in progress | PARTIAL. `getattr_with_default`: 3041 to 2452 app-wide, 1396 to 807 in `review/features` (589 converted). The 807 left, by reason: 612 untyped receiver, 55 computed name, 49 `ctx` may be `None`, 47 field not declared on the class, 31 `data` may be `None`, 9 feature slice (absent when its feature is disabled), 3 facade may be `None`, 1 not on `AppState`; they carry no per-site comment. A reviewer's sample of 30 untyped sites suggests about 490 of the 612 could be typed in a later round. Test stand-ins carry the fields the real classes declare, and `tests/_real_state.py` refuses a name a class does not declare. |
| B2 | `hasattr` checks that are always true | B1a, B1b, B1c | open |  |
| B3 | Handlers tagged `# was: pass` were never decided | A2 | open |  |
| B4 | `try`/`except` around code that cannot raise | B3 | open |  |
| C1 | The pipeline passes about forty settings as loose keyword arguments | A1 | open |  |
| C2 | `_compose_view` takes 44 parameters |  | open |  |
| C3 | Twenty-four functions sit at or above the complexity threshold | C1, C2 | open |  |
| C4 | `renderer.py` files that read `ctx` and Qt; the barplot import cycle |  | done | `barplot/renderer.py` is pure and the cycle is gone, the two Qt painters are `display_view.py` and `canvas_view.py`, and `test_a_renderer_imports_no_qt_and_no_controller` holds the rule. `renderer_ctx_references` 637 → 54 (327 + 12 of the drop is the rename); 27 of the 54 and the two listed controller imports are `cell_gating/renderer.py`. Those two imports are left to C17. Accepted at `d2eee2ced`: 351 files of a real window equal on both sides. `allwell.py` keeps its direct `redraw_bars` call: the fan-out would also redraw or mark every other scope. |
| C5 | `state.py` files that hold logic |  | open |  |
| C6 | `widgets/run_dashboard.py` is Analyze's run state machine |  | done | claude/quality-c-shell: widget moved to `analyze/run_dashboard.py`, per-well state to the Qt-free `analyze/domain/run_wells.py` (`Well`, `RunWells`, `Reanchor`, `Tone`); `tests/test_run_wells.py`, two new cases in `tests/test_run_dashboard.py`. Not done: sharing the identical `set_wells` of the Concatenate and Import Loose dashboards (`datasets/` belongs to batch c-tools), and three docstrings in `datasets/` and `analyze/progress.py` still name `widgets.run_dashboard`. |
| C7 | `ui/phone_shell.py` recognises widgets by class and by duck type |  | done | claude/quality-c-shell: the shell has no `hasattr` and no `isinstance` against an app widget (guard `widget_probes` in `tests/test_phone_mode_stays_in_views.py`); `ControlBand` declares `declare_sheet_form`; `set_flow_spacing`, `RailNav.rowWidget`; one `_form_host`. Not done: `_handles_own_drag` still walks the MRO for `mouseMoveEvent`, because replacing it needs `declare_drag_owner` in three `review/features` widgets outside this batch. |
| C8 | `allwell.py` reaches into the panes' private attributes |  | open | Partly done on claude/quality-c-shell. Made public: Toast.hold_opaque(); figure export goes through card.toolbar.save(); the popup-widener flag is aw_popup_widened; _sync_mode_bar is sync_mode_bar (tests/test_export_active_figure.py, tests/test_mode_bar_collapse.py). Not done: about 88 private reads remain in allwell.py, because they need public members (and the hand-off method and dataset-loaded signal) in review/runtime_app.py and analyze/tab.py, which another worker finishes later. _nb has test users. |
| C9 | The Analyze mixins share state through undeclared attributes | B1a | done | claude/quality-c9: run state is `analyze/domain/run_progress.RunProgress` (replaced per run by `_reset_run_phase`, carrying `zipper_done`), the run window's runner is `IdleRunner`, and the state one form mixin writes for another is `analyze/domain/form_shared.FormShared`; `tests/test_a_second_analyze_run_starts_fresh.py`. `getattr(self, …)` in `analyze/` 159 to 112, `progress.py` 37 to 2 (the Slurm indicator, which the run window lacks). Not done: the reads left are mostly widgets and attributes one mixin alone sets lazily; `_z_probe*`, `_detection_note`, `_on_run_checked` and `_starting_from_queue` stay declared class attributes of their owner. Accepted at `5951ca10a`; 573 further states compared with the base. One visible difference: after a run that ended during a scheduler wait, the next run's status line keeps "Running…" where it used to go blank. The reads of attributes the page always has are left to B2. |
| C10 | `PipelineRunner` resets its per-run state field by field |  | done | The thirty per-run attributes are the fields of `_RunState`, replaced by `start()` on the caller's thread; `RunEventQueue(on_error=…)` replaces the assignment to a private attribute. `tests/test_a_second_run_starts_from_a_fresh_state.py` dirties every field and checks each default on the next run, checks that a remote run holds its host, runner, batch note and check callback, and that an earlier run's late suspend answer is ignored; `tests/test_a_stop_in_the_scheduling_gap_is_kept.py` holds the order. |
| C11 | Progress events and cancellation are decided by strings |  | done | Cancellation is a type (`datasets/core/cancellation.py::CancelledText`; `tests/test_a_stop_is_a_type.py`), and `tests/test_stop_signals_are_declared_object.py` requires `Signal(object)` of every Datasets `failed` and `jobFinished` that can carry a stop (`ValidateWorker` and `SampleWorker` exempt by name). Progress events are frozen dataclasses (`services/progress_events.py`) drawn through `analyze/progress.py::_EVENT_HANDLERS`; they also read as `(kind, payload)` pairs, so `analyze/tab.py`, `agent_run.py` and `run_window.py` are unchanged. A figure copy returns `widgets.outcome.Outcome`, read by the plot card, the Image Table and `review/core/plot_card_actions.py` (`tests/test_a_failed_copy_is_typed.py`). `type_ignores` is 58, fallen 15 from the baseline 73; `analyze/progress.py` has none. No `startswith("Cancelled")` decides an outcome (`datasets/job_queue/row.py` uses a prefix only to avoid writing the word twice). Status strings read by their words that are outside this row, and the save to Saved Plots, are rows C23 and A21. |
| C12 | The three importers repeat one orchestration | A9 | open |  |
| C13 | The Datasets tool controllers and import views repeat one another |  | done | Queue request (all nine queue kinds, on `QueueingToolController`, which Sample Data does not derive from), worker-signal wiring, `jobFinished` emit, failed-run report, queued start and pending-inputs note are one body each on the two bases; the CZI and ND2 views share `set_running`, `set_progress`, the scan opening and the scan-failure report. `tests/test_datasets_controller_lifecycle.py`, `tests/test_zstack_shared_converter_helpers.py`; `identical_function_bodies` 9. `_on_finished`, `_on_succeeded`, `shutdown` stay per tool. Data checked: the row changes controller and view code only; "Datasets" is the pane's name and no data file's contents bear on it (measured: AST hashes of the method bodies), 2026-12-31. |
| C14 | `app = ctx.window  # transitional bridge` lines | A10 | open |  |
| C15 | `util/aw_safe.py` and `core/safe.py` are two copies; `util` imports `pipeline` |  | open |  |
| C16 | Function-local imports that avoid no cycle | C4, C9, C17 | done | `function_local_imports` 4,512 → 1453 by `scripts/audit_scorecard.py`. A script moved the rest to module top (a name a test replaces is read as `module.name`). Every first-party import left local says why, held by `tests/test_local_imports_say_why.py`. A fresh interpreter per module (1,552) loads none of the checked heavy packages it did not load at `500a26994`. Median import time, before → after: `allwell` 0.14 → 0.15 s, `allwell_report` 0.05 → 0.05 s, `allwell_agent` 0.10 → 0.21 s, `process_microscopy` 0.48 → 0.53 s. The agent worker's start-up now imports 136 modules where it imported 15, and takes about 0.21 s where it took 0.10 s Rejected once (remote set-up and the Claude Desktop extension no longer started), accepted by Opus at `de37e3fbe`. |
| C17 | `review/persistence` and `review/domain` import upward; a widget in `review/data` |  | done | Imports upward, counted by script at any nesting with late-import strings: 35 from `review/persistence` and 4 from `review/domain` before, 0 and 0 after, with no exception. Saving and loading that shows something is in `review/core`; `crop_tool.py` is `review/core/crop_view.py`; `RENDERER_IMPORT_EXCEPTIONS` is empty. `tests/test_layering.py` holds the three rules, with samples in `tests/test_guards_bite.py`. The `ctx`-taking functions of `review/domain` stay. A driver that saves and loads every persisted block on a dataset folder gave the same files, state, messages and gating figures on the base and on the head. |
| C18 | Widgets and callbacks are looked up by string | B1c | open |  |
| C19 | Agent tool parameters are declared three times |  | in progress | Partly done. Every tool default whose name is a field of the request the tool sends is read from that request's dataclass, except None and the empty list of a default_factory field, which has no class attribute to read (tests/test_agent_tool_defaults.py: a default must be the same parameter of a request the tool sends, read from the protocol, apart from int() of it, a settings model's constructor and an empty container; a request sent through a partial, a lambda, an alias, method= or a computed name is refused); the MCP surface dump is byte-identical to the one of the tracker's base commit; the detach keywords of the processes left to run are in agent/mcp_server/detach.py, and hand mutations of the helper, of all five call sites and of defaults each fail a test. Not done: the forwarding functions of allwell_agent.py stay, because METHODS_HERE string targets name feature-registry services only, and module-path strings would hide imports from PyInstaller. |
| C20 | Guards for an optional matplotlib; demo blocks in `widgets/` |  | done | claude/quality-c-shell: both `_HAVE_MPL` guards removed (definitions identical to before apart from indentation, checked by AST). Demo blocks declined: ARCHITECTURE.md §7 documents running a widget standalone with `python widgets/foo.py`. |
| C21 | `AggPoint` is read by position, with `0.0` for a missing field |  | open |  |
| C22 | `BatchExportPanel` is one class of 2,892 lines | C16 | done | The class is 1,176 lines (2,827 at the start, measured by `ast`) and `base_panel.py` 1,267 (3,144), held by `test_monolith_budgets.py`; `files_over_2000_lines` is 16. Line Graphs is `line_panel.py`; `_rows_compute`, `_saved_groups`, `_run`, `_group_editor`, `_axes_block`, `_output`, `_fold_change_row` and `_scopes` hold the rest. Every mode driven through the real panel writes the same files, messages, widgets and saved groups before and after. Hand mutations of the moved line export are caught by `test_batch_export_line_rows.py` and the persistence tests. |
| C23 | The tracking editor decides a refused save by `startswith("Not saved")` | C11 | done | `is_refusal` is gone: `EditorTools._report` marks the save chip for an `Outcome` that is not `ok`, at the four sites that refused or failed a save; a Redo that is written clears it, and a refused Redo leaves it as it was (`tests/test_tracking_editor_header.py`). The queue journals the jobs `JobQueue._repair_after_load` found stored as *running* (`interrupted_by_restart`; `tests/test_recipe_journal.py`). Also converted: the montage frame's note about missing tiles (`MontageSource.tiles_without_image`), the Cell Inspector's *no longer in the segmentation* (`cell_crop.NotInMaskText`), the omnibus left out under three groups (`Omnibus.too_few_groups`), and both readers of the scheduler's *allocation granted* line (`ALLOCATION_GRANTED`); `tests/test_outcomes_are_not_read_from_sentences.py`, `tests/test_cell_inspector_app.py`, `tests/test_stats_report_blocks.py`, `tests/test_agent_connection.py`. Still read from a sentence, none of them a save: `analyze/run_problems.py::_numeric_section` (`startswith` on the field label picks the form section; the messages come from six builders in `analyze/domain/fields.py`, each of which would have to return its section with its text); `review/features/nanowell/_array_key.py` (`'baseline: '` / `'baseline '` on an exclusion reason), `distribution_compute.py` (the same, and `'Fixed cohort'` in the figure's alerts), `identity_compute.py` (`'fewer than two'`), `qc_compute.py::_addresses_agree` and `full_montage_compute.py` (`'The anchor set by hand'`), the last three reading reasons the pipeline stored as text in `pipeline_info.json`; `array_compute.py` (the tone of lines the same function builds), `controller.py` (`_STATS_NOTES`), `rare_export_compute.py` (`'p capped'`, `'it needs '`, `'beta-binomial'`, the undefined-statistic reason); `review/domain/plate_map.py` (`named_by.startswith('the title above')`, a description the same module wrote); `review/domain/z_view.py` (`used.startswith('all ')`, the words of the recorded plane count); `datasets/job_queue/row.py` (a prefix only to avoid writing *Failed* or *Cancelled* twice); `review/features/agent/compare.py` (`endswith(NOT_ON)`, its own constant), `suggest_cutoff.py` (capitalisation only); `review/features/scatter/collect.py` (axis titles); `analyze/z_volume_rule.py` (`UNEVEN_KEPT_PLANES`, a reason from `util/acquisition_record.py`) and `analyze/domain/run_wells.py` (the note it wrote itself). Prefixes of codes, ids, column names, file names and paths are not listed. |
| C24 | Gaps the reviews left in new guards and tests | C11, C19, A5 | done | Each gap reproduced or checked, closed, and its test seen to fail under: annotated `Signal(str)`; `ok=False` on both macOS copies; `TypeError` dropped from `_on_remote_xfer`; a default from `protocol.StopJob.force`, from a module constant, and a `functools.partial` request; `and s.reanchoring is None` dropped; "Canceled.", "Interrupted.", "Stop requested.", "cancelled" as a message; `_refused` cleared on a refused Redo; the pipeline's too-few-tiles reason reworded; `*flags` dropped from an upload; a renamed module in an f-string lazy target; a test name defined twice. Item 7's docstring is true. Item 8's two worker tests pass with their later checks; the thresh-frac and field-image tests already passed. |
| C25 | Widgets that keep themselves alive: reference cycles and never-freed widgets | A14 | open | Found by the A14 review at `4148a1a1b`; sites and measurements in the brief. |
| C26 | Checks that forbid a call and see only one way of writing it | C16 | open | Found by the C16 review at `de37e3fbe`, each by putting the violation into a scratch copy; no violation is hidden today. |
| D1 | Definitions that nothing references |  | done | Built on `claude/quality-d`. 68 of the 75 names deleted with the helpers, constants and state only they used; the scorecard reads 75 → 7. Kept six that Qt or matplotlib calls (`createMimeDataFromSelection`, `mimeTypes`, `startDrag`, `hitButton`, `expandingDirections`, `create_artists`) and `ModeBar.setFillHeight`, which ARCHITECTURE says the mode bar uses and nothing calls (a forgotten caller, reported). `RUNTIME_APP_LINE_BUDGET` 829 → 776 with D2. |
| D2 | Definitions that only tests reference | D1 | done | Built on `claude/quality-d`. Of the 189: 71 functions deleted with the tests of those functions (tests of a live function through one of them now call the live one); 101 observation accessors kept; 17 kept for another reason: four MCP resources and forms read by registration or roster (`sent_picture`, `user_manual`, `user_manual_section`, `step_question`), two Qt virtuals (`contextMenuEvent`, `dragLeaveEvent`), five seams only a test can use to observe or set up (`forget_plate_metadata`, `wait_for_reads`, `set_budget`, `setDelay`, `has_glyph`), five that look like a missing caller (`place_from_pattern`, `removal_notes`, `reshaped_notice`, `_on_picker_live`, `_on_picker_committed`), and `all_domains` in `review/persistence/`, left for that batch. The `pipeline/flatfield.py` aliases only tests used are gone. The scorecard reads 189 → 119, the one new name being `flow_break`, whose only application caller was deleted under D1. |
| D3 | What D1 and D2 left without a user | D2, B1b | done | Built on `claude/quality-d3`: all six names and the second `CollapsibleSection.body` are gone, with the row recents only the Custom tile drew. Nothing reached any of them but tests (`git grep -nw` over the tree). The scorecard reads 7 → 6 definitions referenced nowhere and 119 → 115 referenced only by tests. `tests/test_nanowell_rare_responders_page.py` asserts the control band on the page's figure and failed with the band not drawn: `AssertionError: the control wells' grey band is not drawn on the page`. Rendered swatch rows, colour page, mode bar, flow row and section are byte-identical before and after. |
| H1 | History narration in application comments and docstrings | C16, C22, C18, C12, C13, B4, D2 | open |  |
| H2 | References to tracker rows, audit items and `CLAUDE.md` sections in code | H1 | open |  |
| H3 | History phrasing in `ARCHITECTURE.md` |  | open |  |
| H4 | `CLAUDE.md` states figures the repository no longer has |  | open |  |
| Z1 | Measure again and report before and after | A3, A4, A6, A7, A8, A9, A10, B2, B4, C3, C5, C6, C7, C8, C10, C11, C14, C15, C17, C19, C20, C21, H2, H3, H4 | open |  |

## Rounds of parallel work

Three workers build at once, each in its own git worktree, and one reviewer checks each batch. Three is the number the
container's test gate can serve: `scripts/test.sh` gives a run one slot per worker process and holds four slots, so a
fourth builder would only queue behind the others' test runs.

**What the workers share, and what makes each shared thing safe.**

| Shared thing | What goes wrong | What prevents it |
|---|---|---|
| Source files | Two workers edit one file; the second merge conflicts, or merges cleanly and disagrees | Each round gives a file to one worker only (the table below). A worker that finds it must edit a file outside its list stops and reports. |
| This tracker | Two workers edit the table | A worker edits only its own rows' State and Evidence cells, each row on its own line. |
| pytest temp directories, memory | One run deletes another's files; simultaneous lanes exhaust memory | `scripts/test.sh` gives every run its own base temp and queues runs through one gate. Workers start tests no other way (worker rules 5 and 13). |
| The harness files | A change to one makes every later row run the whole suite | No row changes them (worker rule 4). A row that needs a harness change is reported, and the change lands on `main` in a pull request of its own first (CLAUDE.md §6.4 #2). |
| Budget and allowlist numbers in `tests/test_monolith_budgets.py`, `tests/test_complexity_ratchet.py`, `tests/test_guardrails.py` | Two rows lower the same number | Each number belongs to the row that owns its file; a merge conflict on one is resolved by taking the lower figure and re-running that test. |
| The integration branch | A worker builds on a base that lacks a row it depends on | A dependent row is based on the branch head of the row it depends on, named in its brief, and merges that branch's later commits. |

**Rounds.** A round is a set of batches that share no file. When a batch reports, the coordinator starts its review
and, in the same turn, starts the next batch whose files are free; workers do not wait for a round to end (CLAUDE.md
§6.1 #8). The order below puts the critical path first in every round. Rows not yet in a round wait only because a row
they depend on, or a row in the same files, is still being built.

| Round | Batch (branch `claude/quality-<batch>`) | Rows, in order | Files it owns |
|---|---|---|---|
| 1 | `a-pipeline` | A7, A6, A1, A3, A4 | `process_microscopy.py`, `pipeline/zstack_volume.py`, `pipeline/stardist.py`, `pipeline/region_areas.py`, `pipeline/flatfield.py`, `pipeline/background.py`, the region-area gate's readers in `review/` |
| 1 | `a-review` | A10, A8, A2, A19, A23 | `review/core/load_controller.py`; for A10, the docstring line only of each function it finds |
| 1 | `a-remote` | A5, A9 | `services/remote_*.py`, `pipeline/ome_explode.py` |
| 2 | `a11` | A11 | The lines that build an rsync argument list in `services/remote_upload.py`, `remote_code_sync.py`, `remote_plate_grids.py`, `remote_transport.py`, `remote_fetch.py`, `remote_fetch_tracks.py`, `remote_fetch_nanowells.py`; it starts when `a-remote` has merged, and `b1a` leaves those lines alone |
| 2 | `a12` | A12 | `analyze/qc_controls.py`, `analyze/domain/run_options.py`; it starts when `a-pipeline` has merged |
| 2 | `a44` | A44 | `review/features/tracking/` editor files, `review/core/load_controller.py`, `review/features/saved_plots/controller.py` |
| 2 | `a45` | A45 | `review/persistence/keep_copy.py`, `review/persistence/_doc.py`, `review/core/dataset_state.py` |
| 2 | `a-tests` | A13, A14 | `tests/test_home_plate_colors.py`, `tests/test_upload_rail_counts_wells.py`, and for A14 the widget that owns `OverflowRow` once the cause is found |
| 2 | `a-datasets` | A15, A16 | `datasets/concatenate/concatenate_compute.py`, `datasets/subset/subset_compute.py` and the views that show their warnings, `pipeline/field_quality_record.py` for a function that merges or narrows a block; it starts when `a-pipeline` has merged |
| 2 | `a17` | A17 | `process_microscopy.py` (`_correct_image_group` and its callers), `pipeline/correction_shortfall.py`, `pipeline/field_quality_record.py`; it starts when `a-pipeline` has merged, and `b1a` leaves `_correct_image_group` alone |
| 2 | `a-curation` | A18, A20, A26 | `review/persistence/` (the six loaders, their savers and `_doc.py`), `review/core/load_controller.py`; it starts when `a-review` has merged, and `b1b` leaves those files alone until it has merged |
| 2 | `a-gating` | A24, A25 | `review/features/home/cell_gating/controller.py`, the quit path in `allwell.py`; it starts when `a-review` has merged |
| 2 | `a-gating-2` | A27, then A28 | `review/features/home/cell_gating/controller.py`, `review/data/curation.py`; for A28 `datasets/core/tool_controller.py` and the close path in `allwell.py`; it starts when `a-gating` has merged |
| 2 | `a29` | A29 | `services/remote_fetch_tracks.py`, `services/remote_config.py`, the Remotes dialogs; it starts when `a11` has merged |
| 2 | `a30` | A30 | `review/features/home/cell_gating/controller.py`, `review/data/curation.py`, the callers of `invalidate_stats_cache`; it starts when `a-gating-2` has merged |
| 2 | `a31` | A31 | `services/remote_process.py`; it starts when `b1a` has merged |
| 2 | `a-report` | A32, A33 | `allwell.py`, `review/persistence/cell_gating.py`, `review/core/load_controller.py`; it starts when `a-curation` and `a30` have merged |
| 2 | `a18` | A36, A18 | `review/core/load_controller.py`, `review/persistence/`; it starts from the head of `a-report` |
| 2 | `a-report-2` | A41, A40, A39, A35, A37, A38, A34, A43 | `allwell.py` (`_update_dataset_chip`), `review/core/load_controller.py`, `review/persistence/cell_gating.py`, `review/features/home/cell_gating/controller.py`, `review/features/image_browser/review_image/collect.py`, the Tracking editor; it starts when `a-report` has merged |
| 2 | `a21` | A21, C23 | `widgets/plot_card.py` (`_dispatch_saved_png`), `review/features/saved_plots/controller.py`, `review/features/tracking/editor_header_compute.py`, `editor_tools_view.py`; it starts when `c-tools` has merged |
| 2 | `a22` | A22 | `agent/protocol.py`, `analyze/agent_run.py`, the *Run on* lines of `analyze/tab.py`, `scripts/allwell_remote.py`, `scripts/ssh_command_line_probe.py`, the scheduler's "job closed" line; it starts when `a-remote` has merged |
| 2 | `c24` | C24, A42 | Test files only: `tests/test_stop_signals_are_declared_object.py`, `tests/test_a_failed_copy_is_typed.py`, `tests/test_agent_tool_defaults.py`, `tests/test_progress_events.py`, `tests/test_run_wells.py`; it starts when `c-tools` has merged |
| 2 | `c25` | C25 | `datasets/job_queue/row.py`, `widgets/saved_selections_list.py`, `analyze/run_footer.py`, `datasets/subset/controller.py`, `datasets/core/converter_dashboard.py`, then the `widgets/` classes the measurement names; `tests/test_a_dashboard_dies_with_its_last_reference.py`; it starts when `a-tests` has merged |
| 2 | `c8` | C8, from the partial work on `claude/quality-c-shell` | `allwell.py`, `review/runtime_app.py`, `analyze/tab.py`; it starts when the batches touching those two files have merged, as one worker, in the coordinating session's container (the user's instruction, 2026-12-30) |
| 2 | `b1a` | B1a | `pipeline/`, `process_microscopy.py`, `services/`, `analyze/` (calls on objects other than `self`) |
| 2 | `b1b` | B1b, then B3 for the same packages | `review/core`, `review/data`, `review/domain`, `review/persistence` |
| 2 | `b1c` | B1c | `review/features/` |
| 3 | `c9` | C9, then C10, C11 | `analyze/`, `services/pipeline_runner.py` |
| 3 | `c-pipeline` | C1, then C12, C15, C21 | `pipeline/`, `process_microscopy.py`, `util/`, `core/safe.py`, `review/data/data_loading.py`, `review/domain/fold_change.py` |
| 3 | `c-features` | C2, C4, C5, C14 | `review/features/nanowell`, `barplot`, `image_browser`, `saved_plots`, `stats`; the bridge lines across `review/` |
| 4 | `c-shell` | C8, C7, C6, C20, C19 | `allwell.py`, `ui/phone_shell.py`, `widgets/`, `analyze/run_dashboard.py`, `agent/`, `allwell_agent.py` |
| 4 | `c17` | C17, B2, B4, the rest of B3 | `review/persistence`, `review/domain/stats_compute.py`, `review/data/crop_tool.py`; then the `hasattr`, `try` and tagged handlers of every package |
| 4 | `c-datasets` | C18 | `datasets/`; the widget lookups of `review/features` |
| 5 | `c3-a`, `c3-b`, `c3-c` | C3, the functions dealt out by file so no two workers share one | The files of the functions each has |
| 6 | `c16-a`, `c16-b`, `c16-c` | C16 by package: `review/features`; the rest of `review`; every other package | Those packages |
| 7 | `c22` | C22 | `review/features/batch_export/` |
| 7 | `a46` | A46, A47, then A48, A49 | `review/features/batch_export/`, after C22 |
| 7 | `a-loads-2` | A43, A40, A41, A44, A45 | `review/persistence`, `review/core/load_controller.py`, `review/features/tracking`, `allwell.py` |
| 7 | `a53` | A53 | `review/features/batch_export/` |
| 7 | `a54` | A54 | `pipeline/sidecar.py`, `services/` |
| 7 | `a55` | A55 | `review/persistence/` |
| 7 | `a56` | A56 | `datasets/concatenate/`, `datasets/merge_plates/`, `review/features/tracking/` |
| 7 | `a50` | A50, A51, A52 | `review/core/load_controller.py`, `pipeline/auto_threshold_pass.py`, `services/remote_commands.py`, `datasets/import_loose/` |
| 7 | `c26` | C26 | `tests/_repo_scan.py` and the checks it names |
| 7 | `h3` | H3, H4 | `_Docs/Markdowns/ARCHITECTURE.md`, `CLAUDE.md` |
| 8 | `h1-a`, `h1-b`, `h1-c` | H1 then H2 by package: `review/features`; the rest of `review`; every other package | Comments and docstrings only, in those packages |
| 9 | `z1` | Z1 | None; it measures |

H1 and H2 come last because they edit comments in nearly every file: run earlier, they would conflict with every code
row. H3 and H4 touch two documents no code row owns and fill an otherwise idle worker in round 7.

**Reviews.** Every batch is reviewed by an agent that did not build it, running on Opus (the user's choice,
2026-12-30; builders run on Sonnet), briefed with this, filled in:

```
Review rows <ids> on branch <branch> at <commit>, in your own worktree of that commit. The rows claim: <each row's
"Done when" and its Evidence cell>.
Read: `git diff <merge base>..<commit>`, and the definitions that diff calls or changes. Not the rest of the feature;
if a finding needs more, name the file and say why before opening it. Read the tracker's "Rulings that bind the rows"
and "Rules for every worker", and hold the change to them.
Run: `python scripts/diff_mutants.py`, instead of breaking code by hand; then the test files the diff touches; then
`scripts/test.sh` with no arguments, which is what CI will run. Do not run the whole lane.
Report: every finding you can support, each with file:line, the input that goes wrong and what comes out, and whether
it blocks; every SURVIVED statement that needs a test; each behaviour the rows changed that no test would notice
breaking; what you did not check. List them all in this one pass, the non-blocking ones too.
Budget: 3M weighted tokens (about 30 minutes). If you reach it with work left, report what you have, say what is left
and what it would cost, and wait for an answer.
Work, run and read only inside your own worktree. Change no file.
```

The reviewer does not run `scripts/test.sh` with no arguments either; the coordinator does, once per batch at its
final commit, and a failure there goes into the fix brief.

**A sweep gets a lighter review.** For the rows rule 17 names, the reviewer reads the rewriting script, the list of
sites it left, and a sample of the edits (every edit in three files it picks, and thirty more sites picked across
the rest), and checks that no test was weakened to pass. Rows that change behaviour or structure (A rows, the other
C rows, D rows) keep the full review above.

A row whose review rejects it goes back to a worker with every finding in one fix brief. A row rejected twice gets its
next fix from the reviewer that found the defects, on Opus, and a fresh reviewer checks that round
(CLAUDE.md §6.2 #3). A row is `done` when a reviewer has accepted it and it is merged into the integration branch.

## Batches in flight

This table is the coordinator's, and it is the only place on the integration branch that says where a batch stands
before it merges: a builder sets its rows' State on its own branch, so the Rows table above reads `open` for a row
until its batch is merged. Rewritten whenever a batch changes step; the commit that merges a batch removes its line.

Written 2026-12-31 10:10 UTC. Merged so far: `c-shell` (C6, C7, C19, C20 and the built part of C8), accepted at
`9d69c40b4` after one rejection of C19; on that commit the whole selection gave 19,420 passed and 44 skipped, and
the UI tests 1,048 passed and 5 skipped.
`b1c` (B1c, partial: 589 of 1,396 sites converted, about 490 more typeable in a later round), accepted at `d7d82ef`
with follow-ups at `49e1a06`, where the whole selection, resumed, gave 15,992 passed and 37 skipped.
`c-tools` (C10, C11, C13), accepted at `b7d79e7c6` after one rejection of C11; merged with `c-shell` on a trial
branch, the whole selection gave 20,109 passed and 43 skipped. `a-pipeline` (A1, A3, A4, A6, A7), accepted at
`81d3cbaf5` after three rejections of A4; the whole selection passed at `4af3435` (19,488 passed) and, resumed at
`81d3cbaf5`, gave 20,572 passed and 42 skipped.
`a-tests` (A13, A14), accepted at `4148a1a1b` on its first review, where the whole selection gave 19,693 passed and
43 skipped.
`a-remote` (A5, A9), A5 accepted at `000c9c1d7` after three rejections, where the whole selection gave 12,705 passed
and 43 skipped; the review's six small findings are in A11's brief.
`a-datasets` (A15, A16), A15 accepted at `1ebcf6074` after three rejections, where the whole selection gave 21,886
passed, 48 skipped and 1 failed: an exemption in `tests/test_track_feature_removable.py` that the row's use of
`widgets/breaking_label.py` made stale, removed in the merge.
`a12` (A12), `a17` (A17) and `a-review` (A2, A8, A10, A19, A23), accepted at `1323e3e59` after one rejection, at
`bdfe1291d` after three and at `c7f05a2e2` after four, and tested merged together: the whole selection gave 22,904
passed, 48 skipped and 4 failed (one a time limit, one a word, two tests that the other batches had outdated), and at
`707ce36a4`, resumed, passed whole.
`a-gating` (A24, A25), accepted on its first review at `10c231bf8`: the whole selection passed at `4efc95930`.
`a21` (A21, C23), accepted at `d94e15326` after one rejection: at `17db7d986`, which holds `a-gating`, the resumed
selection passed.
`a-gating-2` (A27), accepted on its first review at `a3fa035e9`: the resumed selection at `9abf2eb07`
gave 16,144 passed and 2 failed (this file's format, and a new helper with the name of a test's own), both fixed at
`18585ad16`.
`a11` (A11), accepted on its second review: at `dd8d2d889`, which holds `a-gating-2`, the resumed selection passed
(19,297 passed, 37 skipped), and so did the remote lane (2,351 passed, 57 skipped).
`b1a` (B1a, partial: 159 calls converted) and `a-curation` (A20, A26), each accepted on its first review: at
`f5a2c9b05`, which holds both, the resumed selection gave 20,465 passed and 2 failed, the remote lane 2,350 passed and 1
failed, and the nanowell lane passed. The three were stand-ins of tests, replaced by the real classes at `43da8aaa9`.
`a30` (A30), `a29` (A29, A31) and `d` (D1, D2), accepted at `c6f71d3c5`, at `4dac4767e` after one rejection of A29, and
at `c25f9420e`, and tested merged together at `d5cfc2a18`: 22,600 passed in the resumed selection, 2,399 in the remote
lane, 293 in the nanowell lane, and the nanowell features lane passed; no test failed.
`b1b` (B1b, in part), accepted at `f12cc46a6` and tested at `49beccb0b`: 16,874 in the resumed selection, 12 in the remote
lane, 56 in the nanowell lane and 1,700 in the nanowell features lane, all passed.
`a-report` (A32, A33) and `c9` (C9), accepted at `adf2e7355` after one rejection of A33 and at `5951ca10a`, and tested
merged together at `9586baa4c`: 18,974 in the resumed selection, 210 in the remote lane, 57 in the nanowell lane and
1,778 in the nanowell features lane, all passed. `c4` (C4) followed:
16,633 passed in the fast lane, 12 in the remote, 56 in the nanowell and 1,607 in the nanowell features lane; the one
failure, a test that parsed a source file for itself, was corrected and passes.
`main` with pull requests 1455, 1457 and 1458, and with them `c17` (C17), `c24` (C24, A42), `a22` (A22, A28), `d3` (D3),
`a18` (A18, A36) and `a-report-2` (A34, A35, A37, A38, A39), were merged on `claude/quality-merge-main`. Every lane passed
whole at `aa596a121`, which holds all but the last batch: 29,130 in the fast lane, 2,405 in the remote, 551 in the nanowell
and 3,238 in the nanowell features lane. With the last batch the resumed fast selection gave 17,949 passed and 3 failed, each
an expectation that A34's new wording or file name had outdated, corrected at `a6495960e`.
`c16` (C16) was merged at `3d774806f`. At its first commit every lane ran whole: 7 failures, two of them the extension that
no longer started and five checks that read the old spelling. After the fixes the resumed fast selection passed
(16,439 tests).

| Batch | Branch and head | Rows accepted by review | Rows not yet accepted | Whole selection on the head |
|---|---|---|---|---|
| none | | | | |

## Extra sessions

**No new extra session is started.** The user ruled on 2026-12-30 that once the two sessions already running
(batches `c-shell` and `c-tools`) have finished, all further work stays in the coordinating session's own
container, to save quota, until the user says otherwise. Those two sessions finish what they were given and are
not handed a further batch. The rest of this section describes how they work.

The shared container has four test slots, which is why three builders fit in it. A batch that depends on no
unfinished row and owns files no other batch in flight touches can be built in a cloud session of its own, which has
its own container and its own test queue. Such a session checks out the integration branch, builds its batch on
`claude/quality-<batch>`, follows the same rules, runs `scripts/test.sh` with no arguments once after its last
commit, pushes, and messages the coordinating session. Its review runs in the coordinating session, on Opus.

| Batch | Rows | Files it owns | Session |
|---|---|---|---|
| `c-shell` | C8, C7, C6, C20, C19 | `allwell.py`, `ui/phone_shell.py`, `widgets/`, `analyze/run_dashboard.py`, `analyze/log_pane.py`, `analyze/run_window.py`, `agent/`, `allwell_agent.py` | started 2026-12-30 |
| `c-tools` | C13, C10, C11 | `datasets/`, `services/pipeline_runner.py`, the progress and cancellation code of `analyze/` | started 2026-12-30 |

These rows leave the batches of the rounds table that held them (`c-shell` in round 4; C13 from `c-datasets`; C10
and C11 from `c9`).

## What the coordinator does

These are the duties of the session that runs the workers. They are here so that a session picking the work up after
a restart, or a different assistant, runs it the same way.

1. **One integration branch, no pull request until the end.** Accepted batches are merged into
   `claude/practical-pasteur-2vdl78` and pushed; with no pull request open, a push starts no CI run. The pull request
   is opened once, after Z1, and from then on receives one push per verified round.
2. **Merge, then start the next batch in the same turn.** Fetch `origin/main` and read
   `git log origin/main -- <files the next batch owns>` before starting it, because another session may have changed
   them.
3. **Run the whole fast lane once, on the integration branch, before the pull request** (`ALLWELL_FULL_LANE=1
   scripts/test.sh`, with `ALLWELL_TEST_WORKERS` unset so it takes every free slot), and the gated lanes the change
   reaches. Never a whole lane per row.
4. **Keep the backup loop alive** for as long as a worker is building: every ten minutes it pushes each worktree's
   uncommitted work to `wip/<worktree>`, rebuilds each started row's hand-off branch, and pushes the last two days'
   test-run records to `wip/test-reports-practical-pasteur-2vdl78`, this session's own branch. Check that its newest pass is minutes old whenever status is reported.
5. **One check-in an hour** while anything is in flight, which runs `python scripts/fleet_status.py` and acts on its
   verdicts; and a restart armed five and a half hours ahead for as long as the work goes on.
6. **Status in one shape**: a line "Status at <time, Pacific>:", a table of the rows in progress or waiting and those
   finished since the last update (Row, Where it is, Next, Expected), a "Machine state" list (gate slots, free disk,
   the backup loop's last pass), and one line on what a rejection would add and what moved the estimate.
7. **Add to "What reviews have found"** after every review, and name the new kinds of finding in the next briefs.
8. **Delete a backup branch only on a condition that was checked**: a row's hand-off branch once
   `git merge-base --is-ancestor <row branch head> origin/main` succeeds, after copying its transcripts to the
   long-lived transcripts branch; a `wip/<worktree>` snapshot once its agent has finished and every file it changed
   has the same content on the row's branch or `main`.

## What reviews have found

Kinds of defect that reviewers of this tracker's rows have rejected work for. Each later brief names them.

1. **A sweep that stops at the sites the row named** (A5, first review, at `8844fdd`). The row listed the unquoted
   remote paths the audit had found; the builder converted those and one more of the same kind was left, reached
   through a helper whose caller must quote. Search for what the code does, not for the listed sites, and write the
   guard over the whole class of site, not a hand-written list of the ones already fixed.
2. **A check added on one path only** (A5). A refusal was added where a configuration file is read and nowhere it is
   written, so the dialog could save a value that then made the whole file unreadable. When a row adds a validation,
   find every writer and every reader of that value and say what each does.
3. **A test that cannot fail** (A5). A test asserted that nothing was created on this machine while no test in the
   file ran anything. Name the wrong implementation that would still pass each new test; if one comes to mind, the
   test is not finished.
4. **Verification run before the last commit** (A5). The gated lane was run before the final commits and not again.
   Every figure in a report belongs to a commit; run what the last commit can reach after it.
5. **Cost of testing** (round 1, measured). A whole fast-lane selection is 20 to 25 minutes and heavy runs go one at
   a time, so a builder that runs it after every fix spends most of its time queued. Run the touched test files,
   three at most a call, while building; run `scripts/test.sh` with no arguments once, after the last commit; finish a
   run that failed a few tests with `ALLWELL_RESUME=1`. `scripts/diff_mutants.py` over a whole row's diff does not
   finish: give it the paths of one commit, or break each new branch by hand and name the test that failed.

6. **The same defect one branch over** (A4, first review, at `44f60cf`). The row recorded a correction that was
   requested and not applied, at the sites the row named; a neighbouring branch of the same function (a channel
   whose step is disabled in the combined mode) drops the same request and was left silent. After fixing a site,
   read every other `return` of the function that hands back the input unchanged.
7. **Fixtures with one of everything** (A4). Totals over one well, state over one thread and one shape of field let
   four mutations survive. Use two wells with different counts, two threads that overlap, and the mismatched shape.
8. **A stored record that gains a meaning needs its schema bumped** (A4), or a file written before the change reads
   as "nothing to report".

9. **A fix that reports too much** (A4, second review, at `4af3435`). The fix for a silent shortfall recorded it
   under a key that could not tell two uses of one channel apart, so a run whose saved image and numbers were
   corrected was reported as not corrected. A false warning is the same defect as a missing one. When a fix adds
   a record or a warning, drive it with every caller that reaches the new branch, and find the input for which it
   would be untrue. The tests missed it because a helper hard-coded the one flag that mattered.

10. **The failure was injected where the code already looked** (A2, first review, at `276a8f0`). The tests made
    the registry's `load` raise; a real corrupt file never raises there, because each loader catches its own read
    error and returns empty. Six kinds of unreadable file were still reported as a clean load. Inject a failure
    as the world produces it (a truncated file, the wrong JSON type, bytes that are not UTF-8), not by patching
    the function under repair.
11. **State left over from the previous load** (A2, same review). A layer that fails to load must not leave the
    last dataset's value in force: load X, then Y, and assert Y carries nothing of X. A message saying a setting
    is "missing" is untrue when the old one is still filtering rows.
12. **A message another message replaces** (A2, same review). A status line set at the end of a load was
    overwritten by the progress text of the pass the load itself starts. For every new on-screen message, find
    what writes to the same place next.

13. **A value treated as the wrong kind** (A5, second review, at `dfefe34`). A path the pipeline had already
    expanded and recorded was sent through the rule for a value the user typed, so `$x` in a real folder name
    was expanded a second time and the probe read the wrong folder. When one helper is made to serve two
    callers, say for each caller where its value came from, and test each with a value the other would mishandle.
14. **The row's own "Done when" not met** (A5, same review). The brief asked for a guard over the script
    builders; the guard delivered covered four listing calls, and two builders could lose their quoting with
    every test green. Before reporting, read the row's "Done when" line again and name the test that meets it.

## Row briefs

Each brief says where the code is, what is wrong with it, what to change, and how to know the row is finished. Line
numbers are those of `52a4b1a`; find the code by the names given, not by the numbers.

### A1 — `**locals()` forwarding into the volume path

**Where.** `process_microscopy.py`, function `process_image_group`: near its top it returns
`process_volume_group(VolumeSteps(...), **locals())`. `pipeline/zstack_volume.py`, function `process_volume_group`:
about forty keyword-only parameters, ending in `**_not_used`.

**What is wrong.** The two functions agree only because their parameter names happen to match. If either side renames
a parameter, the value falls into `**_not_used`, the volume run silently uses that parameter's default, and nothing
fails. Some defaults already differ between the two signatures.

**Change.** Replace `**locals()` with an explicit keyword argument for every parameter `process_volume_group` reads,
and remove `**_not_used` from its signature, so that a mismatch is a `TypeError`. Do not introduce a settings object
here; that is C1.

**Test.** A test that inspects both signatures (`inspect.signature`) and asserts that every keyword-only parameter of
`process_volume_group` without a default is a parameter of `process_image_group`, and that `process_volume_group`
accepts no `**kwargs`. Confirm it fails before the change. Then run the files that cover the volume path:
`grep -ln process_volume_group tests/*.py`.

**Done when** no `**locals()` and no `**_not_used` remain in either file, and a parameter renamed on one side makes a
test fail.

### A2 — one `try` around six curation loads

**Where.** `review/core/load_controller.py`, function `_load_directory_held`: the block that calls
`app._persistence.load("cell_overrides")`, `apply_curation_to_cache`, `load("cell_sets")`,
`apply_saved_cells_gate_to_cache`, `load("field_exclusions")`, `apply_field_exclusions_to_cache` and
`load("triage_decisions")` inside one `try`, ending `except Exception: swallowed()  # was: pass (silent except)`. The
two blocks after it (quality-control parameters, crop) have the same shape.

**What is wrong.** `swallowed()` logs at DEBUG. If the first load raises, the other curation layers are never applied,
and every plot then draws numbers that ignore the user's exclusions, with nothing on screen.

**Change.** Give each load-and-apply pair its own guard, so that one failing layer does not skip the others, and make a
failure visible: log it at WARNING with the layer's name (`swallow("loading cell overrides", level=logging.WARNING)`
is the helper; read `core/safe.py` for its signature) and add the layer's name to the message the load already shows
on the status line when settings could not be restored. Find how `review/persistence/view_state.py::restore` reports
its `failed` list and report through the same path.

**Ruling.** Recommended: a status-line message naming the layers that failed to load, in the same wording family as
the existing "could not restore" message. List the exact string in your report.

**Test.** Through the real load path with a persistence layer whose first `load` raises: assert the later layers were
still applied and the message names the failed layer. Use an input where an exclusion changes a number, so that
"applied" and "not applied" differ.

**Done when** each layer fails alone and says so.

### A3 — `qc_region_area` written as zero when not computed

**Where.** `pipeline/region_areas.py::compute_region_areas` returns `0.0` for every label when the image is unusable or
its shape differs from the labels' (its docstring says "Returns all-zero (no gating)"). `process_microscopy.py` then
writes `rec["qc_region_area"] = float(region_by_id.get(int(nid), 0.0))`. Eight lines below, the focus column writes
`None` for the same situation.

**What is wrong.** Zero is a measurement. A region area of zero in the results file cannot be told from a real value,
and the Review side already treats "could not compute" as `NaN` for this column
(`review/features/tracking/_inspector_reads.py`).

**Ruling.** Recommended: write `NaN` when the area could not be computed, and make sure every reader of the column
(`grep -rn qc_region_area review pipeline`) treats `NaN` as "passes the maximum-region-area gate", exactly as zero did,
so that no cell is newly excluded. This changes the contents of a results file for the unusable-image case only.

**Change.** Return `NaN` in the two early returns, write `NaN` for a missing label, update the docstring, and check
each reader. `review/domain/qc_params.py` and `review/data/focus_gate.py` are the gate's side.

**Test.** `compute_region_areas` with a shape mismatch returns `NaN` for each label; a gate test with a `NaN` row and
a finite maximum keeps the row. Confirm both fail before the change.

**Done when** no path writes `0.0` for an area that was not computed, and the gate's behaviour for such rows is
unchanged.

### A4 — a missing flat-field leaves no trace

**Where.** `pipeline/flatfield.py`, the function whose docstring ends "…saved under the usual corrected filename with
nothing to tell it from a corrected one", which logs a warning and returns the image unchanged when `flatfield is
None`. The same shape is in `pipeline/background.py` where an empty-well background field of the wrong shape leaves the
frame "UNCHANGED".

**What is wrong.** The run asked for a correction, did not apply it, and the output looks corrected. The warning names
no channel and repeats for every frame.

**Ruling.** Recommended: record the shortfall in the run's own record. Find how the run reports partial results
(`pipeline/completeness.py`, the quality record written by `_process_groups_in_worker`, and `write_pipeline_info` in
`process_microscopy.py`) and add, per channel, that the flat-field (or the background field) was requested and not
applied, with the count of frames. Log the warning once per channel, naming the channel.

**Change.** Thread the channel token to the warning, deduplicate it per channel per process, and write the record.
Read `pipeline_info.json`'s readers (`review/domain/viewer_state.py::read_pipeline_info`) to be sure a new key is
ignored by old readers.

**Test.** A run of the correction step with a flat-field requested and none built: the record names the channel and
the frame count, and the warning appears once. A run with the field present records nothing.

**Done when** a results folder says which channels were not corrected.

### A5 — unquoted remote paths

**Where.** `services/remote_runner.py` (the script with `[ ! -e {remote_path} ]`, `du -sb {remote_path}`,
`find {remote_path}`), `services/remote_upload.py` (`ls -1 {remote_path}/*.zip`), `services/remote_fetch.py`
(`stat -c %s -- {remote_path}`), `services/remote_cache_gc.py` (`cd {staging_dir}/datasets`). The helper that quotes
correctly is `_remote_quote` in `services/remote_transport.py`; sixty-odd other sites use it. Also
`services/remote_config.py`, where `self.ssh_alias` is appended to the ssh argument list.

**What is wrong.** A staging path that contains a space breaks these scripts, and one that contains shell
metacharacters runs them on the remote host. The path comes from the user's own configuration file.

**Change.** Quote each interpolated path with `_remote_quote`, keeping a glob outside the quotes
(`{quoted}/*.zip`). Search the whole of `services/` for other f-strings that build a shell script and interpolate a
path: `grep -nE "f\".*\{(remote|staging|dest|src)[a-z_]*\}" services/*.py`, and check each. Reject an `ssh_alias` that
starts with `-` where the configuration is validated.

**Test.** For each script builder, call it with a path containing a space and a `;`, and assert the path appears in
the script only in its quoted form. Use the `offline_transport` fixture; no test may start `ssh` or `rsync`.

**Done when** no script in `services/` interpolates a path unquoted, and a guard test over the script builders fails
when one does.

### A6 — a diagnostic global shared by threads

**Where.** `pipeline/stardist.py`: the module global `_SEG_FOV_LABEL`, set by `set_fov_label` and read where the
`seg-input` diagnostic line is written. `process_microscopy.py::_process_groups_in_worker` runs field groups in a
`ThreadPoolExecutor` when `fov_threads > 1`.

**What is wrong.** With more than one thread, the label one thread set is overwritten by another before it is read, so
the line that exists to name the field behind a native crash can name the wrong field.

**Change.** Hold the label in a `threading.local()` (or pass it as an argument to the functions that read it, if that
is a small change). Keep `set_fov_label`'s signature.

**Test.** Two threads each set a different label, wait on a barrier, and read it back: each reads its own. Confirm it
fails before the change.

**Done when** the label is per thread.

### A7 — a wrong return annotation

**Where.** `process_microscopy.py::_process_groups_in_worker`: annotated `-> tuple[list[dict], list[str]]`, documented
"Returns (records, failed_names)", returns four values.

**Change.** Correct the annotation and the docstring to the four values returned, naming each. Check the one caller
unpacks four.

**Done when** the annotation, the docstring and the `return` agree. No new test is needed; say so in the report.

### A8 — `LoadProgress` entered by hand

**Where.** `review/core/load_controller.py::_load_directory_held`: `progress = LoadProgress(ctx, n).__enter__()`, and
`progress.__exit__(None, None, None)` about 220 lines below, with calls between them that can raise.

**What is wrong.** An exception between the two leaves the progress display and the plot hold open.

**Change.** Use `with LoadProgress(ctx, n) as progress:` around the span, or `try`/`finally` if re-indenting 220 lines
would exceed the function's complexity allowance. Prefer extracting the span into a helper that takes `progress`, which
also helps C3.

**Test.** Make one of the unguarded loads raise and assert the progress scope was closed (read `LoadProgress` in
`review/core/load_progress.py` for what closing does, and assert that).

**Done when** no path leaves the scope open.

### A9 — the OME importer's default experiment name

**Where.** `pipeline/ome_explode.py::explode_ome_tiff` has the parameter default `experiment="ome"`. Comments in
`pipeline/czi_explode.py` and `pipeline/nd2_explode.py` say a constant default makes plates indistinguishable.

**Change.** Reproduce first: read how the other two importers derive the experiment name when none is given and what
their comments say goes wrong with a constant. If the OME importer has the defect, derive the name the same way; if a
caller always passes one, say so and make the parameter required instead.

**Test.** Two different source files imported with no experiment name produce different experiment names.

**Done when** the three importers agree, or the row is `declined` with the reason measured.

### A10 — docstrings that are no longer docstrings

**Where.** Functions in `review/` whose first statement is `app = ctx.window  # transitional bridge (A3)` followed by
a string that was the docstring, for example `review/core/selection_controller.py::refresh_sidebar_map_now`. About
twenty functions.

**Change.** Find them with a short script: every function whose body's second statement is a bare string constant and
whose first is not. Move the string above the statement so that it is the docstring again. Change nothing else.

**Done when** the script finds none. Add that script as a test in `tests/test_guards_bite.py`'s style only if a guard
for it does not already exist; otherwise say which guard should have caught it.

### A11 — remote folders reach rsync unquoted

**Where.** Every rsync transfer names its remote side as `<alias>:<path>` with `-e ssh`, and nothing passes `-s`,
`--protect-args` or `--secluded-args`, so the remote shell parses the path. The sites the second review of A5 listed
at `dfefe34` (line numbers will have moved; find them again by searching for the argument lists handed to rsync, not
for these numbers): `services/remote_upload.py` 129 and 255; `remote_code_sync.py` 89; `remote_plate_grids.py` 85 and
130; `remote_transport.py` 657; `remote_fetch.py` 861, 1311, 1340, 1428 (`_pull_listed`), 1526, 1547 and 1730;
`remote_fetch_tracks.py` 87 and 141; `remote_fetch_nanowells.py` 163-181. rsync 3.2.4 and later escapes remote
arguments itself, so a space or `;` is safe there. Older versions do not, and `services/remote_transport.py`'s own
comments say macOS ships 2.6.9: there a staging or output folder with a space is split into two arguments and the
transfer fails or lands in the wrong folder, and `;` or `$(...)` in a folder name runs on the server. It covers the
first upload as well as every download. Row A5 fixed script text; these are argument lists.

**What is not established.** The reviewer reasoned from rsync's documented behaviour and did not run it. So the
first step is to reproduce: install or locate two rsync builds, one older than 3.2.4 and one at or after it (a
container image or a built binary; say which), and with a local stand-in for the remote side (`-e` pointed at a
script that runs the remote command in a local shell, never a real host) transfer to and from a folder named with a
space, with `;touch pwned`, and with `$(touch stray)`. Record what each version does. If the older version does not
split the path as described, the row is `declined` with the measurement.

**Change.** One function builds the remote argument for every site, and decides by the local rsync's version, which
`_rsync_version()` in `services/remote_transport.py` already reads once and caches. The fix must depend on the
version: quoting the path by hand on 3.2.4 and later escapes it twice, and `-s` stops `~` from expanding, which
configured folders rely on. Decide from the measurement which of these is right for the old versions (hand quoting
with a leading `~/` left outside the quotes, as `scratch_word` does for script text, or `-s` with the home folder
resolved first), and say why in the function's docstring. Convert every site; search for the concept (an argument of
the form `host:path` given to rsync, scp or sftp), because a site that never shared a helper is the one a sweep
misses. Globs that the remote side must expand stay outside the quoting, as in the listing scripts.

**Test.** (1) The builder, for each of: a plain path, a path with a space, `;`, `$(...)`, a quote, a leading `~/`, a
trailing glob; at a version below 3.2.4, at 3.2.4, and at `(0, 0)` (rsync missing or unparseable: say which rule
applies and why). Assert the exact argument. (2) A guard that fails when any rsync argument list in `services/`
names a remote path without going through the builder, with bite cases in `tests/test_guards_bite.py`, and a count
of the sites it sees that matches the count converted. (3) If two rsync builds can be had in the test container
without the network, one test per version that really transfers through the local stand-in into a folder with a
space and with `;touch pwned`, asserting the files arrived and no stray file was made; if they cannot, say so in the
Evidence, keep the measurement script out of the repository, and paste its output in the report. No test starts a
real `ssh`.

**Done when** every site goes through the one builder, the guard holds it, the behaviour on an old and a new rsync
is measured and written in the Evidence, and the README's remote section says what characters a staging folder may
hold if any are still refused.

**Follow-ups from the review that accepted A5 (at `000c9c1d7`), to be done in this row, which edits the same files.**
1. `tests/test_remote_listings_are_quoted.py:686-724`: a raw path in a mapping-style template passes with no finding:
   `"ls %(d)s" % {"d": path}`, `"{d}".format(**v)`, `"{h.field}".format(h=host)`, `dict(d=path)` then `{v['d']}`. Fail on
   each as a shape the check cannot follow, with a bite case per shape. No builder in `services/` uses them today.
2. `services/remote_csv.py::run_csv_name` checks only the last part of the prefix, so `a b;$(touch x)/d` comes back
   unquoted and can reach `_rsync_glob` (`remote_fetch_nanowells.py:327`). Refuse a prefix holding `/`, or quote it.
3. A finding names where the value came from, not the file that lost its quoting, for 40 of the 181 noticed calls:
   print the place where the value enters the script as well.
4. `services/remote_hold.py`: a non-numeric `sbatch` answer is left in the `job` file, so every later request for a
   granted node is refused until someone deletes it by hand. Remove the file on that refusal, and have the message give
   the file's full path (`paths.job`).
5. The roster reason for `step_launcher` names `wrap_srun_launch`; it is requoted by `shlex.join` in `_launch`. The
   `posixpath` branch at line 640 of the guard is dead behind the generic `join` branch at line 606.
6. `write_remote` on an entry written as an inline table under `[remote]` appends a second table and the file no longer
   parses. This was so before A5.

### A12 — hidden "Disable" boxes that still apply

**Where.** `analyze/qc_controls.py` (`radius_wanted`, about lines 71-74 and 141-146) hides the per-channel "Disable"
boxes of the background step when the background method is `empty_well`. `analyze/domain/run_options.py` (about lines
70-71) still passes `no_tophat_nir` / `no_tophat_fluor` from the boxes' state. So a box ticked under another method,
or restored from a saved job, still applies under `empty_well`, where the user cannot see it. In combined
`empty_well` mode that channel then gets neither background subtraction nor flat-field (row A4 records and warns
about it; it does not prevent it).

**Reproduce first**, by driving the real form through its builder, not by reading: tick a Disable box under a method
that shows it, switch background to `empty_well`, collect the run spec (`analyze.run_spec._collect_run_spec`) and
print the flags; then the same with a saved job that carries the flag. If the flag is not passed, the row is
`declined` with the output.

**Change.** This needs the user's ruling before it is built, because two readings are defensible: (a) a hidden box
does not apply (the flag is passed only when its control is shown), or (b) the boxes stay visible under `empty_well`
so the user can see and clear them. Ask, with what each computes, before writing code. Whichever is chosen, the
restore of a saved job follows the same rule, and the pre-flight strip says when a channel will be left uncorrected.

**Test.** Through the real form: the sequence above, asserting the exact flags in the run spec for each channel, for
a fresh form and for a restored job; and that the visible state of the boxes always matches what is passed.

**Done when** no run can carry a disable flag the form does not show.

### A13 — a test that needs an application object and does not ask for one

**Where.** `tests/test_home_plate_colors.py::test_the_legend_swatch_shows_what_the_plate_paints` builds a widget
without the `QApplication` fixture. When no earlier test in the same worker has made one, the worker aborts; the
rest of the file then fails from repeated worker crashes.

**Reproduce first**: `scripts/test.sh tests/test_home_plate_colors.py` alone, three times, on the integration branch.

**Change.** Give the test (and any other in the file that builds a widget) the fixture the suite uses for an
application object. Then search `tests/` for the same shape, a test that constructs a `QWidget` subclass and takes
no fixture that provides the application, and fix each; report the count. A guard is worth adding only if the shape
is decidable from the syntax tree without false positives; say which you chose and why.

**Done when** the file passes alone three times in a row, and the count of other such tests found is in the Evidence.

### A14 — a test that fails after two other files

**Where.** `scripts/test.sh tests/test_dashboard_legends.py tests/test_qc_triage.py
tests/test_upload_rail_counts_wells.py` fails `test_the_rail_reaches_n_of_n` with `Internal C++ object (OverflowRow)
already deleted`; the last file alone passes. It was seen once in a whole run by the c-shell builder.

**Reproduce first**, with exactly that command, five times, and record how often it fails. Then bisect which of the
first two files, and which test in it, leaves the state behind.

**Change.** Find what holds a Python wrapper to an `OverflowRow` whose C++ object has been deleted: a module-level
or class-level cache, a registry keyed by something that outlives the widget, or a `QLayoutItem` wrapper (CLAUDE.md
§7.10 #7). If the stale reference is in application code, it is an application defect a user can reach by rebuilding
that widget: fix it there, and say how a user gets to it. If it is only the test's, fix the test. Do not fix it by
reordering files, by `gc.collect()`, or by catching the `RuntimeError`.

**Test.** The three-file command passes ten times in a row; and, if the cause was in the application, a test that
builds the widget, deletes it, builds it again and uses the second one, seen failing before the fix.

**Done when** the cause is named in the Evidence with the reference that was stale.

### A15 — concatenate loses the uncorrected-frames record

**Where.** `datasets/concatenate/concatenate_compute.py::merge_info` starts from dataset 1's `pipeline_info.json`
and nothing under `datasets/concatenate/` mentions `field_quality`. Row A4 records, in
`field_quality.uncorrected`, the channels and field frames whose requested correction was not applied.

**Reproduce first**, by running `merge_info` on two small sidecars, in all three cases, and print the result's
`field_quality` and every warning the tool returns: (1) the block only in dataset 2: it is absent from the result;
(2) dataset 1 clean and dataset 2 with uncorrected frames: the result reads as clean; (3) only dataset 1: kept.
Merge plates already warns that field quality is replaced or lost: read how, and whether its warning is true.

**Change.** The result's block is the combination of both datasets' blocks: the totals of fields and wells added,
and each kind's per-channel frame counts added (`pipeline/field_quality_record.py::block_of` is generic over kinds;
put the combining function beside it, Qt-free). A dataset with no block at all (measured by an older version) is
not "clean": the result then says that the record covers only the other dataset, in the block itself and in the
tool's warnings. Timepoints renumbered by the concatenation must not double count a field. Check merge plates
against the same function and convert it if it answers the same question differently (rule 1 of "What reviews have
found": a sweep that stops at the named site).

**Test.** The three cases plus: both with blocks of different kinds; dataset 2 with no block; an in-place
concatenate; the tool driven through its real controller asserting the warning the user is shown. Fixtures with two
channels and different counts in each dataset, so that "keep dataset 1's" and "add them" differ.

**Done when** no concatenation of a dataset with uncorrected frames produces a result that reads as clean.

### A16 — subset keeps the source plate's field-quality totals

**Where.** `datasets/subset/subset_compute.py` copies the sidecar without the per-run blocks and does not narrow
`field_quality`, so a subset of three wells reports the field and well totals, and the uncorrected frame counts, of
the whole source plate.

**Reproduce first**, by running the real subset on a small dataset whose `field_quality` has per-field records for
six wells, keeping two, and printing the result's block. If the block is already narrowed, the row is `declined`
with the output.

**Change.** Narrow the block to the wells (and timepoints, if the subset cuts them) that are kept, re-totalling
through `block_of` from the per-field records. Where the per-field records needed are not in the sidecar, do not
keep the stale totals: say in the block that it describes the source plate, and name that in the tool's warnings.

**Test.** Through the real subset: totals and per-channel counts equal those of the kept wells exactly; a subset
that keeps none of the uncorrected wells has no shortfall; one that keeps only them has all of it; an in-place cut.

**Done when** a subset's field-quality block describes the subset, or says plainly that it does not.

### A17 — raw frames given to segmentation in combined `empty_well` mode

**Where.** `process_microscopy.py::_correct_image_group` returns `fluor_raws`. With flat-field and background both
`empty_well`, and nothing disabled, those frames come back raw; they go to the seeded watershed as `cytoplasm_raw`
and to Cellpose as the `cellpose_nuclei_channel` image. With flat-field `empty_well` and another background the same
frames are flat-fielded. The docstring calls them "(flat-fielded) raws", which is untrue in combined mode. Nothing
is recorded, although `SEGMENTATION_INPUT` in `pipeline/correction_shortfall.py` exists for exactly this.

**Reproduce first**: run the real function in both modes and compare the returned frames with the raw input and with
the flat-fielded reference; then run a seeded-watershed segmentation on a plate with uneven illumination in both
modes and report whether the masks differ, and by how much. The review confirmed the frame only.

**Ruling** (the user, 2026-12-31; ruling 3 above): flat-field those frames in combined mode too.

**Change.** In combined mode, the frames returned for segmentation are flat-fielded with the same field and the same
call the other mode uses (`apply_requested_flatfield` with `_flatfield_for`), the phase channel left untouched as
it is there. Three things must hold, and each gets a test:

1. The saved and measured image does not change. The combined correction `(raw − B) / (B / mean(B))` must go on
   being computed from the unmodified raw frame: do not feed it the flat-fielded frame, which would divide twice.
   Keep the two frames apart by name in the function.
2. Every consumer of the returned frames is named and decided, not only segmentation. The docstring says the overlay
   image also consumes them: find each reader of `fluor_raws` and `nir_raw` after the call (the seeded watershed's
   `cytoplasm_raw`, Cellpose's nuclei-channel image, the overlay writer, anything in the whole-volume and nanowell
   paths, the Playground's shared step) and say for each whether it now gets the flat-fielded frame, as it does in
   the other mode. The nuclear frame `nir_raw` follows the same rule as the fluorescence frames.
3. A field that is missing or the wrong shape leaves the frame uncorrected, and that is recorded under
   `segmentation_input` with row A4's sentence, not silently.

A well measured after the change must be distinguishable from one measured before it: its `.aw_settings/<well>.json`
(`pipeline/settings_record.py`) says which rule its segmentation frames were made by, and an absent field means an
earlier version. It is written only when the well is written whole. There is no folder-wide key in
`pipeline_info.json`: two reviews found one untrue after stopped runs and remote fetches, and nothing would read it.
The README says that re-running an older combined-mode plate with the seeded watershed or Cellpose
can give different outlines and therefore different per-cell values. The docstring is made true.

**Test.** Through the real `_correct_image_group`: the returned frames compared pixel for pixel with the flat-fielded
reference in combined mode and in flat-field-only mode (equal to each other); the corrected, saved image compared
with the same run before the change (identical); a missing field; the phase channel; two fields and two timepoints
with a different field per timepoint. A real seeded-watershed run on a plate with uneven illumination in both modes:
the masks are identical between the modes. The well's record: written for a well measured whole, absent for an older well and for an older well
that an incremental run adds rows to, and an older well is still reused.

**Done when** combined mode and flat-field-only mode segment on the same image, the saved image is unchanged, and
the measured mask difference from the reproduction is in the Evidence.

### A18 — a save after a failed load can destroy the file that failed

**Where.** `review/persistence/cell_overrides.py` and `cell_sets.py` (and check the other four layers:
`field_exclusions.py`, `triage_decisions.py`, `crop_region.py`, `qc_params.py`). Row A2 makes a load report an
unreadable file. The layer's state is then empty, and the next save of that layer writes that state over the file.

**Reproduce first**, for each of the six layers: write a file with real content, corrupt it the way a crash would
(truncate it mid-record), load the dataset through the real load path, make the one edit that persists that layer
(and separately: close the dataset, switch dataset), and diff the file on disk before and after. Record which
layers lose the file. Run the same on the commit before A2 to say whether A2 changed it.

**Change.** A layer whose file existed and could not be read is marked unreadable for that dataset, and a save of
that layer does not replace the file silently. As ruled (ruling 6): before the first save over an unreadable file, the file is
kept beside it under a name that says what it is (`cell_overrides.unreadable-<date>.json`), once, and the status
line says so. Never delete or rewrite the kept copy. A file that was merely absent is saved as today.

**Test.** Through the real load and save paths, per layer: the unreadable bytes still exist on disk, unchanged,
after an edit, after a close and after a dataset switch; a second failed load does not overwrite the first kept
copy; an absent file is written normally; the exact status line.

**Done when** no sequence of opening a dataset and editing it destroys a curation file the app could not read.

**One more case, from the fourth review of A2.** With `pipeline_info.json` unreadable, an edit of the gates, ON cutoffs
or fields of view is refused with a log line only: `persistence/cell_gating.py:40` ignores the result and answers "not
refused", while sample definitions and variables show a warning. Give all of them the same warning.

### A19 — a `persistence.json` that is not UTF-8

**Where.** `review/persistence/_doc.py::read` catches JSON errors and not `UnicodeDecodeError` (a `ValueError`),
and the `sample_variables` load in `review/core/load_controller.py` is not guarded as the curation layers are.

**Reproduce first**: write a `persistence.json` holding bytes that are not UTF-8 (and separately one with a UTF-8
byte-order mark, which must load), load the dataset through the real path and report what the user sees. If the load
completes and names the file, the row is `declined` with the output.

**Change.** An undecodable file is an unreadable file: reported by A2's line, and every block read from it treated
as unreadable (so A18's rule covers a later save). Search for the sibling: every other reader of a JSON sidecar in
`review/` that opens text without handling a decode error.

**Test.** Through the real load: the status line names what could not be read, the wells still open, nothing is
written; the byte-order-mark file loads with its content.

**Done when** no malformed sidecar aborts a dataset load.

### A20 — one bad record inside a readable curation file

**Where.** The six loaders drop a record or a value they cannot use and report nothing: a row with a bad well id, a
`"min_area": "large"` that becomes unset.

**Reproduce first**, per layer, with one bad record among good ones and with one value of the wrong type; record
what loads and what is said.

**Change.** Each loader counts what it dropped, and A2's line names the layer with the count
("cell overrides: 2 of 40 records unreadable"). The good records load. A later save must not silently finalise the
loss: A18's kept copy applies when anything was dropped. A threshold of the wrong type is reported as unreadable
and left unset; it is never coerced.

**Test.** Real files, per layer: the good records present, the exact count in the line, two layers at once, a file
with nothing dropped says nothing.

**Done when** a load that used less than the file holds says how much less.

**Two more cases, from the fourth review of A2.** A saved view whose `schema_version` cannot be migrated (999) is
dropped with a log line only (`view_state.py`, `load_from_data_dir`); and a block of the wrong type inside a readable
`pipeline_info.json` (`"cell_gating": 5`) is dropped without a notice.

### A21 — a failed save shown as a success

**Where.** `review/features/saved_plots/controller.py::save_figure_to_gallery` returns the text
`"Save failed: load a dataset first"` or `"Save failed: could not write image"`.
`widgets/plot_card.py::_dispatch_saved_png` treats only a raised exception as a failure, so the toast is shown in
the success colour. The Image Table's own save writes the same string to the status bar.

**Reproduce first**, through the real card: the hover save button and Share, "Save to Saved Plots", with no dataset
loaded and with a `saved_plots` folder that cannot be written; record the toast's text and tone. Then check in the
full app (one full-app test) whether a user can reach a plot page with no dataset loaded.

**Change.** The save returns a typed result, as the copy does since row C11 (`CopyResult` in
`widgets/fig_clipboard.py`: reuse or generalise it; do not add a third prefix check). Convert every consumer of the
save handler, found by searching for the handler's callers and for `"Save failed"`, not only the two named.

**Test.** Each consumer through its real control, failing and succeeding, asserting the toast's text and its tone;
a success whose message begins "Save failed" is not read as a failure.

**Done when** no saved-plot failure is drawn as a success, and no consumer decides by the message's text.

### A22 — messages untrue for a server left out of `remotes.toml`

**Where.** Row A5 leaves an entry out of the loaded servers when it is malformed or its alias reads as an ssh
option. Four places then speak as if it did not exist: the agent's `Unknown saved connection '<name>'. Available: …`
(`agent/protocol.py`) and `analyze/agent_run.py::_where` ("there is no such connection any more"); Analyze's
*Run on* (`analyze/tab.py`), which falls back to Local with no line when the chosen server becomes left out;
`allwell-remote` with no `--remote` and `scripts/ssh_command_line_probe.py`, which say none is configured when the
only entry is left out; and, with a scheduler, a refused launch logging
`job closed — the scheduler no longer lists it` although no job existed.

**Reproduce first**, each of the four with a `remotes.toml` holding one good and one left-out entry, in both
orders, and record the text.

**Change.** Each place asks `services.remote_config.left_out_remotes` and says that the server is in the file and
left out, with the reason, using A5's sentence. *Run on* keeps the chosen server and, as ruled (ruling 7), does not start the run: the form says
why, before Run is pressed as well as after. The "job closed" line is logged
only when a job was submitted.

**Test.** Each place driven through its real entry, asserting the exact text and that no ssh or rsync is started
(`offline_transport`).

**Done when** no message says a left-out server does not exist, and no run meant for a server starts on this computer.

### A23 — a cancelled gating pass that outlives its replacement aborts the application

**Where.** `review/features/home/cell_gating/controller.py:1181-1197`. Starting a gating pass cancels the previous
worker, waits 50 ms for it, and then overwrites its only lasting reference. A worker still inside one well at that
moment loses its last reference, and Qt aborts the process when its `run` returns.

**Reproduce first**, in a child process so that the abort does not take the test run with it: open a gated dataset with
one well slowed to 3 s, then open another gated dataset; and start two passes in a row on one dataset. Hold no
reference to the old worker in the test: the tests of row A2 do, and so cannot see this.

**Change.** A cancelled worker stays referenced until its thread has finished, and is then dropped, so no reference
is kept for longer than that. Search the other `QThread` owners in `review/`, `analyze/` and `datasets/` for the same
shape (cancel, short wait, overwrite) and list what was found with file and line; fix those that can be reached the
same way. The interface never waits longer than it does today.

**Test.** The two sequences above, in a child process: exit code 0, and the second pass's result is the one shown.

**Done when** no sequence of gating passes or dataset switches can destroy a running thread.

### A24 — a gating pass on the UI thread does not wait for the pass it cancels

**Where.** `review/features/home/cell_gating/controller.py::_recompute_now_on_this_thread`, used by the Saved Plots
export (`saved_plots/controller.py:1217`), the headless report, and an agent's change of the cell rules
(`agent/_cell_rules.py:115`). It cancels the running worker, waits 50 ms, and gates every well itself. A worker still
inside one well at that moment can finish that well afterwards and write it by the old gates.

**Reproduce first**, with one well slowed: start a pass, change a gate, call `cell_gating_recompute_now`, let the old
worker finish, and compare every well's `Included` and `Gate_Pass` with a fresh pass by the new gates. If the old worker
cannot write after its cancel, record that with the evidence and close the row as `declined`.

**Change.** The old worker's late result never reaches the cached frames. The interface must not wait longer than it
does today, so prefer making a cancelled worker unable to write over a longer wait; `GatingWorker` already checks for a
cancel between wells. Keep the asynchronous path as row A23 left it.

**Also here, two tests the A23 review found missing.** Three passes in a row, with two replacements started before the
first is let go: skipping the wait of a pass that was itself cancelled (`if self.after is not None and not
self._cancelled`) kills no test today. And `keep_until_finished` removed from the auto-threshold worker (~1539) kills no
test.

**Test.** The sequence above: after the old worker has finished, every well holds the new gates' values.

**Done when** no order of an asynchronous pass followed by a synchronous one leaves a well with the old gates.

### A25 — quitting during a gating pass aborts the process

**Where.** `review/features/home/cell_gating/controller.py` waits a bounded time for a cancelled worker when the window
closes, and `allwell.py` (~2580) then leaves through `sys.exit`. A worker still inside a well is destroyed while it runs.

**Reproduce first** through the application's own quit path, in a child process with one well slowed. If the real path
ends cleanly, record that and close the row as `declined`.

**Change.** Quitting ends with exit code 0 and no abort, and saves nothing less than it does today. Quitting must not
hang either: say in the Evidence how long it can wait at most. Look at what the other `QThread` owners do at exit
(`review/core/progress_jobs.py` ~255-284) and use one way for all of them.

**Test.** A child process that quits with a pass held inside a well: exit code 0, inside the stated limit; and an
ordinary quit takes no longer than before.

**Done when** no worker still running at quit can abort the process.

### A26 — the notice of a refused save is shown where it is not true

**Where.** `review/persistence/_doc.py` (~66, ~279) and `review/core/load_controller.py` (~695). A load first saves the
outgoing dataset's view, and that save raises the notice of row A19.

**Reproduce first**: open a dataset whose `persistence.json` is unreadable, repair the file, and without any edit open
(a) the same folder again and (b) another folder. Record the toast and the status line.

**Change.** Reopening the same folder shows no notice, because the reopening is what the notice asks for. Leaving for
another folder names the dataset it speaks of instead of "this dataset". An edit made before the reopen is still said
to be lost.

**Test.** Both sequences, with and without an edit, asserting the whole text. Also a document that holds a section as
`null` beside a repaired legacy file: `section in doc` in place of `doc.get(section) is not None` kills no test today.

**Done when** the notice is true, and names the right dataset, each time it is shown.

### A27 — a cancelled gating pass writes hand exclusions onto another dataset

**Where.** `GatingWorker` in `review/features/home/cell_gating/controller.py` (~342) ends by calling
`review/data/curation.py::apply_curation_to_cache` outside the lock of row A24. That function (~98-120) takes the
override map once, then looks each well's frame up through the live context, which by then may be another dataset's.

**Reproduce first**: exclude cells by hand in two wells of dataset X, hold its finishing pass inside the last step,
open dataset Y with the same well names, run `cell_gating_recompute_now`, let the old pass go, and read
`Curation_Pass` in Y. Then the same with `reset_scopes.clear_curation` during that step, which was found by reading.

**Change.** Each well's projection goes through `_write_unless_cancelled`, one well at a time, so the interface waits
for one well at most. Other callers of `apply_curation_to_cache` keep their behaviour. Correct ARCHITECTURE's sentence
that curation is "the same under any gates", which leaves out a change of dataset, and move its passage on quitting out
of the `load_controller.py` row to the text on `core/worker_bridge.py`.

**Also here, behaviours the A24 and A25 reviews could break without a test failing.** `_gate_well` committing without
the lock (cancel during its own write, for example through a frame whose `__setitem__` blocks after `Included`); an
already cancelled pass recording `applied_gating`; 5 s allowed per thread instead of in all; `exit_status[0]` always 0
in `allwell.main` (a non-zero code through the real `main`); `arm_exit_past_running_threads(1)` made 0;
`logging.shutdown()` removed. `test_an_ordinary_quit_waits_for_nothing` accepts a wait of 3 s: tighten it. A frame with
no rows keeps its dtypes (`if not df.empty` before the commit).

**Test.** The two sequences above, asserting every well's `Curation_Pass`, and one test per behaviour listed.

**Done when** a cancelled pass writes no column of any frame, and each listed change makes a test fail.

### A28 — closing the window while a Datasets tool runs

**Where.** `datasets/core/tool_controller.py::shutdown` asks its worker to stop, waits 2 s, and logs that a crash may
follow. The workers: `SampleWorker`, `WatchFolderWorker`, `ImageCheck`, `ImportLooseWorker`, `SubsetWorker`,
`MergePlatesWorker`, `ValidateWorker`, `PackedConverterWorker`, `ConcatenateWorker`, `UndoAppendWorker`. Several write
plate files. `_confirm_close_in_phone_layout` asks before closing in phone layout only.

**Reproduce first** through the application's own close, in a child process, for one worker that writes and one that
does not: the exit code, and what is left on disk.

**Change, as ruled (ruling 8).** Closing the window while a Datasets job runs asks first, on
the desk too, naming the job; if the user goes on, the job is asked to stop, and past the limit of row A25 the process
ends without an abort.

**Test.** For each worker that writes: what a stop part way leaves behind is either complete or marked as unfinished
by a file the tool already recognises, never a dataset that looks whole. Exit code 0 in each case.

**Done when** no Datasets job running at quit can abort the process or leave output that looks complete and is not.

### A29 — three remote defects confirmed by the A11 review

1. **Several sources in one rsync command.** `services/remote_fetch_tracks.py` (~86) pulls a tracked well's files as
   several `host:path` sources. rsync 2.6.9, which older macOS ships, accepts one, so every tracked remote run fetched
   from such a computer fails there. Pull them one at a time when `_rsync_version()` is below 3.0, and keep the single
   command otherwise. Look for the same shape in every other transfer.
2. **Delete in Manage Remotes.** `services/remote_config.py::delete_remote` returns False and changes nothing for an
   entry written as an inline table or with dotted keys. The user confirms, the entry stays, and nothing is said. Say
   it, in the way `write_remote` refuses such a save.
3. **`~user/…` as the staging or code folder.** rsync expands it and `_remote_quote` quotes it, so `mkdir` makes a
   folder literally named `~user` while the files go to that user's home. Refuse it where the setting is read, naming
   the two forms that work (`~/…` and an absolute path).

4. **The answer to a node request** (`services/remote_hold.py`, ~869). `Submitted batch job 4002`, which `sbatch` prints
   when a site's wrapper drops `--parsable`, still loses its record, because no line of it is only a number. Keep the
   record when the answer holds a whole number anywhere, and add to both messages how to end the job (`scancel
   <number>`).

**Test.** 1: the argument lists for both version ranges, through the real pull with the offline transport. 2: the dialog
driven through its Delete button on both forms of entry. 3: the refusal, through a saved remote and through the form.

**Done when** each of the four either works or is refused with a sentence that names the remedy. No test starts ssh or
rsync.

### A30 — a gating pass changes widgets from its worker thread

**Where.** `GatingWorker` in `review/features/home/cell_gating/controller.py` calls `invalidate_stats_cache` on its own
thread, in the loop's cancelled branch and after the curation step. That reaches `note_group_visibility_changed` ->
`refresh_fov_btn_state` -> `statistics_specs.refresh_all` -> `binder.refresh()`, and `refresh_z_line`. Six combo-box
calls (`clear`, `addItem`, `setCurrentIndex`) were also seen on the worker; their caller was not traced.

**What is wrong.** Qt allows widgets to be changed only from the interface thread. The possible results are a crash
with no Python traceback, or a control left half painted or stale. Neither has been observed.

**Reproduce first**: run one pass through the real application in a child process and record the thread of every call
to a `QWidget` setter. Trace the combo-box calls the same way.

**Change.** Separate the two halves of `invalidate_stats_cache`: dropping the cached figures, which any thread may do,
and refreshing the controls, which the interface thread does when the pass reports its end through a queued signal. A
cancelled pass whose signals are dropped needs no refresh of its own, because the pass that replaced it makes one. Look
at the other workers in `review/` (auto-threshold, the optimizer, the FOV jobs, QC's re-projection) for the same call.

**Also here.** `review/data/curation.py`'s `write()` writes to the frame it took: a version that fetches the frame again
passes every test, and marks wrong cells when the cached frame was replaced by one in another row order. Add the test
the review describes, comparing the excluded cells by key, and one sentence in the docstring that held frames are never
sorted or extended in place.

**Test.** One pass of each worker with every page built: no `QWidget` setter runs off the interface thread, and the
controls show the state the pass left.

**Done when** no worker thread in `review/` calls a widget, and the test fails if one of the calls is moved back.

### A31 — the last threshold pass of a batched remote nanowell run

**Where.** `services/remote_process.py::_auto_threshold_args_from_argv` builds the settings of the pass that runs on
this computer after the last batch. It leaves out `nanowell_format`, so the pass does not know that it reads a nanowell
run, and it skips what `nanowell_options_from_args` does (the nuclear token becomes the phase token, and the method is
pinned).

**What is wrong.** The pass opens every archive, warns that no threshold could be estimated, and writes a cutoff of 0
for the form's nuclear channel. The same run in one shot says why no cutoff is estimated and writes the phase channel.
Read, not run: when that nuclear channel is also one of the plate's fluorescence channels, a cutoff of 0 counts every
cell with a positive intensity as ON.

**Reproduce first**: the real function on a nanowell output with the arguments the form sends, against the single-shot
pass, and then the case read above, up to the ON count that Review shows.

**Change.** Build the settings with the pipeline's own parser (`run_options_from_argv`, with `no_auto_threshold` forced
to `False`) instead of by hand, so that no flag can be left out. Look for other settings built by hand from an argument
list.

**Also here.** No test runs `run_local_auto_threshold` on the settings a batched run gives it. The comment that says
"Read through `getattr`" at `services/remote_process.py` (~895) is corrected on batch `b1a`.

**Test.** `run_local_auto_threshold` on a small well-plate output and on a small nanowell output: the same
`thresh_frac_on` and the same log lines as the single-shot pass.

**Done when** the two passes agree on both kinds of run.

### A32 — the load report does not stay on the main window's status line

**Where.** `allwell.py::_update_dataset_chip` runs after every `review._load_path` and sets the shared status label to
`Loaded: <name>`, over whatever the load said (`review/core/load_controller.py`).

**What is wrong.** What A2, A20 and A26 report ("Loaded with 2 item(s) missing: …", "Changes to … were not saved") is on
the status line for no time at all; the toast shows it for 12 seconds. Their tests use a shell without this step.

**Change.** When the load has something to report, the line keeps it; when it has not, the line reads as it does today.
Read, not run: a load that starts a gating pass shows the report again when the pass ends. Check that.

**Also here.** A load that raises while it opens the wells has already reset the plot state, and nothing refreshes the
controls: the Statistics switches go on showing the closed dataset's choice beside "Could not finish loading". Call
`selection_controller.refresh_inclusion_controls` there, and take the words "when it succeeds" out of the sentence in
ARCHITECTURE that describes it.

**Test.** The real `AllWellApp`, in a full-app test: a load with a damaged curation file, a clean load, and a load that
fails, each asserted on the label's own text.

**Done when** the report is on the label after the load has returned, and a clean load reads as before.

### A33 — gates and cutoffs that cannot be used

**Where.** `review/persistence/cell_gating.py` (`_write_gating_block_to_slice`) and the check that reloads the gates
when the sidecar changes on disk (`_sidecar_moved_under_review`).

**What is wrong.** Two things. A gate or cutoff of the wrong type inside a readable `cell_gating` block is dropped or
turned into a number, and bad entries of `scatter_gates` and `fov_selection` vanish; the load report says nothing. And
when `pipeline_info.json` becomes unreadable during a session, the gates on screen are emptied while the message says
that Review shows the saved values.

**Change.** Count and name the unusable entries as A20 does for the six curation layers (`persistence/_doc.py::Dropped`),
and leave a value of the wrong type unset, never turned into a number. When the sidecar cannot be read, keep the gates
that are on screen and say that the file cannot be read.

**Also here.** A refused reset of the gating (`clear_from_pipeline_info`) says nothing.

**Test.** Real files through the real load: one bad among good for each kind of entry, and a sidecar truncated during a
session, asserted on the gates and on the sentence.

**Done when** no entry is lost without being named, and no message says something else than what happened.

### A34 — what a deleted cell took out of the tracks

**Where.** `review/data/track_store.py::removal_notes`, which nothing calls; the Tracking editor's delete.

**What is wrong.** Deleting a cell in the Tracking editor also takes it out of its track, and each cell that followed
it starts a track of its own. The sentences that say how many of each were written and are never shown.

**Change.** Show them where the editor already reports an edit, once per edit and only for what that edit did, not for
every earlier one. Decide `review/domain/z_view.py::reshaped_notice` in the same row: if a cell of a whole-volume
dataset can be reshaped in the Tracking editor now, say its sentence after the re-measure; if it cannot, delete it.

**Test.** Delete, through the real editor, a cell with two daughters, and assert the text on the status line; delete a
second cell and assert that the first is not reported again.

**Done when** neither function is without a caller.

### A35 — the main window names the wrong dataset

**Where.** `allwell.py::_update_dataset_chip`.

**What is wrong.** Three things, each seen in the real window. It reads `self._review._well_paths` and `_timepoints`,
which do not exist on `ReviewApp`, so the title and the line never show the counts of wells and timepoints they were
written to show. After a folder without results was opened, the title and the line name that folder while the dataset
before it stays loaded. After a load that failed, the title still names the dataset that was closed.

**Change.** Take the name and the counts from the dataset that Review holds (`ctx.state.dataset`), not from the folder
that was asked for.

**Test.** The real window: a load, a folder without results after it, a load that fails after it; the title's text each time.

**Done when** the title names what is loaded, with its counts, in all three.

### A36 — a dataset whose load failed is saved over when it is left

**Where.** `review/core/load_controller.py`: the branch for a load that raises, and what leaving a dataset saves.

**What is wrong.** The view is reset when a load fails, and opening another dataset then saves that reset view into the
`persistence.json` of the dataset that failed. Saved with one replicate per field, it opens the next time with one per
well, so `n`, the error bars and the p-values change without a word.

**Change.** Leaving a dataset saves its view only when that view was restored from it, or was set by the user since.

**Test.** Fail the load in each of its phases, open another dataset, and compare the first one's files byte for byte.

**Done when** they are equal in every phase.

### A37 — notes that the end of a gating pass wipes

**Where.** The end of a gating pass in `review/features/home/cell_gating/controller.py`, which posts the load report and
the refused-save notice again, and no other note of a load.

**What is wrong.** The notes about incomplete wells, an unfinished dataset and field labels that cannot be used are
replaced by "Cell gating applied."

**Change.** Whatever a load has said beyond its own `Loaded N well(s)` outlives a pass, the way the load report does.

**Test.** One dataset for each note, through a real pass; the text on the line. The A32 review found that no test holds
these four notes on the main window's line either: add it.

**Done when** no note of a load is lost to a pass.

### A38 — unusable gates in a Saved Plots record

**Where.** `restore_gating_block` and `_write_gating_block_to_slice` (`review/persistence/cell_gating.py`).

**Change.** Reproduce first. Then name what could not be used where the restore reports itself, in the words A33 uses.

**Done when** a record with one bad gate among good ones restores the good ones and names the bad one.

### A39 — the flat-field preview reads another plane

**Where.** `review/features/image_browser/review_image/collect.py`, the snapshot that the worker gets (about line 392):
it holds `pipeline_info` and `data_dir` only, and `review/data/dataset_dims.py::source_planes` therefore finds no
acquisition record on that thread.

**What is wrong.** For a stack that was cut to some planes, where only the acquisition record says which, with the
`empty_well` or `basic` flat-field. A run measured on plane index 4 gets its field from another plane, silently; on
plane index 8, or a range that holds a plane the files left out, the field is refused and the frame is drawn
uncorrected. The image on screen is the right plane. The headless report takes the full context, so the window and
the report can disagree.

**Change.** Give the snapshot the dataset's `acquisition_record`, and read it in `source_planes` without a default.

**Test.** `_estimate_flatfield` on such a file through the window's own path and through `flatfield_field_for`: equal
fields, for a plane, a range and a stride.

**Done when** the two paths agree for every Z setting.

### A40 — saved blocks of `pipeline_info.json`, and malformed rows

**Where.** `review/persistence/` writers of `pipeline_info.json` (sample definitions, gates, `fov_selection`, sample
variables), and `keep_copy.unread_sections`, which checks only a section's outer type.

**Wrong.** After a load that failed before these blocks were read, one edit writes a block that holds only the edit. The
saved groups, gates and field selection are gone, with no copy and no message. Separately, a malformed row inside a
section of the right type (a ratio, a saved selection) is dropped on loading, not named, and deleted from the file by the
next save. A damaged `pipeline_info.json` is safe today: nothing is written over it.

**Change.** Apply ruling 6 as A18 does, with the same helper and the same words: keep a copy before the first save over a
block that was not read or not read whole. Name the dropped rows in the load report, as A20 does for its layers.

**Done when** a test per block fails a load, makes an edit, and finds either the old values or a named copy on disk; and a
healthy dataset is saved byte for byte as before, with no copy.

### A41 — the next dataset's Z setting in the last one's saved cuts

**Where.** `review/core/load_controller.py`, `load_path` (about lines 205 to 219), which replaces `in_dir`,
`pipeline_info` and `smfish_channels` before the outgoing dataset's pending save; and `review/persistence/qc_params.py`,
`payload` (about line 83), which reads `pipeline_info` for the stamp.

**Wrong.** Set a focus cut in X, whose run used Z handling `max`, and open Y, whose run used `middle`, within the 500 ms
save delay: X's cut is stamped `middle`. When X is opened again the cut is deleted from its file, and the app reports a
change of Z setting that never happened. A folder with no CSVs leaves X open with that folder's `pipeline_info` for the
rest of the session, with the same effect on every later cut.

**Change.** Assign the three only after the outgoing dataset has been saved, and only once the new folder is known to hold
wells.

**Done when** a test switches within the delay between runs of different Z handling and finds the cut and its stamp whole
on reopening, and another opens a folder with no wells and then saves a cut.

### A42 — tests that cannot run without the Tracking feature

Run `ALLWELL_TEST_WORKERS=1 scripts/test.sh tests/test_track_feature_removable.py -m "" -k "present_build or feature_deleted_runs"`
(about 12 minutes, in the background). Both tests fail on `main` at `1abb6d21c`:

1. `test_the_present_build_joins_the_tracks_and_shows_the_track_of_a_cell` expects `["track", "track_interval_min",
   "track_model", "track_no_drift"]`; the form now has `track_no_division_filter` too. Add it, after reading where the
   form declares its Tracking options.
2. `test_a_tree_with_the_feature_deleted_runs_…` runs the surviving tests in a copy of the tree with Tracking deleted.
   Sixteen fail there: one in `test_agent_cell_images.py`, five in `test_scatter_cell_popup.py`, four in
   `test_agent_samples.py`, three in `test_every_properties_figure_declares_its_facets.py`, one in
   `test_inspector_tab_notes.py` and two in `test_agent_settings_cover_the_app.py`. For each, find out first whether the
   application is wrong without Tracking (then correct it: a build without the feature is a supported build) or only the
   test needs the feature (then skip that case with the reason the other files give, "the Tracking feature is not in this
   build"). Report which of the two each one was. Never skip one that shows a fault of the application.

### A43 — what A18's copies do not reach yet

Read row A18's code first (`review/persistence/keep_copy.py`): before the first save over work that could not be read, a
renamed copy is kept and the status line says so. Two places still lose work without one. Neither is likely.

1. **One bad row among good ones.** For field exclusions, triage decisions, QC thresholds and the crop region a dropped row
   is noted and copied. For ratios, saved selections, heat map layouts and Saved Plots, and for a wrong inner value in line
   order, Nanowells, Multivariate or the saved view, it is not. Have each loader report what it dropped, the way the four do.
   Row A40 does the same for `pipeline_info.json`: build it first and share the mechanism.
2. **`datasets/core/inclusion_carry.py`.** Concatenate into an existing dataset replaces a destination `persistence.json`
   it cannot read, with one line in the tool's log and no copy; a file that holds a JSON list is replaced without a word; and
   a good file saved with a byte-order mark counts as unreadable, though Review reads it. Read it as `utf-8-sig`, and keep the
   copy before replacing. `datasets/` must not import `review/`: move what both need to where both may import it, and say
   where in ARCHITECTURE.md. The run's summary names the copy.

**Done when** a test for each listed section and each of the three files fails without the change, with the old content
compared byte for byte in the copy, and a good dataset still gets no copy and no message.

### A44 — the editor's jump, and what a load leaves unsaid

Reproduce each item before changing anything; record the ones that do not happen as declined, with what was run.

1. **Measured.** Open a tracked dataset in the Tracking editor, go to a later frame and erase a cell. When the re-measure
   lands the editor shows the first frame. It should stay on the frame the person is looking at.
2. **Read.** Opening a folder without results replaces the loaded dataset's `pipeline_info` and `in_dir` before the load is
   refused, so the dataset still on screen has the other folder's record.
3. **Read.** When saving the dataset being left raises, the load stops without *Could not finish loading*.
4. **Read.** With several notes from one load, the status line keeps the last one only.
5. **Read.** If a second gating pass starts after the first has ended and before its signal is handled, the load's note is
   posted and then wiped by the second pass's *Cell gating applied.*
6. **Read.** While a deck export redraws saved plots, *Restored "X". Not read…* can appear though nobody restored anything.
7. **Read.** A whole-volume merge does not say that the kept cell was measured again, and mask edits written by the agent or
   by a round trip say nothing of what they removed.

**Done when** every item that was reproduced has a test that failed before the change.

**Declined.** Item 2: a folder with no wells does not take over the open dataset's record; `pipeline_info`, `in_dir` and
`data_dir` were unchanged after `load_path` of a plain folder and of an `in/` + `out/` folder, and
`test_a_folder_with_no_wells_leaves_the_open_dataset_as_it_was` holds it. What did happen there, the empty folder listed in
Recent datasets under the open dataset's name, is fixed. Item 3: with `persistence.save("view_state")` and `flush_all`
both made to raise, the next dataset loaded whole; the save's failure is logged only. Item 7's agent half: no agent code
writes mask edits (`apply_mask_ops` is called by the editor and by an applied return only).

### A45 — two windows on one dataset

Row A18 compares a section with what this session wrote only when the file, or the section, was not read at opening. A
`persistence.json` that was read properly is written from the copy in memory, so a section the other window saved since is
replaced by its older value. `keep_copy.may_replace_document` already has what is needed: treat each section as read at the
value it had when it was read. A section this session has not changed is carried on from the file, and one that both have
changed is copied first, as ruling 6 says. Mind the cost: this is every save of every dataset, and it reads the file back on
the UI thread (about 17 ms for 2.8 MB), so measure it, and look for two copies in a row where one will do.
`cell_overrides.json` and `cell_sets.json` have the same gap.

**Done when** two real shells can save alternately, each into sections of its own and into the same one, and nothing either
saved is missing from both the file and the copies, with no copy made where only one window is open.

### A46 — the scatter per-cell CSV and the export's own axes

`BatchExportPanel` sets `_run_scatter_axes` to `None` (`base_panel.py`, `_run_mixin.py`) and `scatter_panel.py` reads it to
choose the columns of the per-cell CSV, but nothing assigns it: `_run_batch` keeps the axes it read in a local variable. So
the file falls back to the scatter page. When that page has been built with other axes, the per-cell file holds the wrong
column beside the exported figure and looks complete. When it has not been built, no per-cell file is written, and the run
ends with its tick and "no cell scope — per-cell CSV not written".

Hand the snapshot the run was started with to the per-cell writer, as the line export does with its request, and remove
the attribute. Read the other modes' per-cell writers for the same fallback. This overlaps nothing else in the package
once C22 has merged.

**Done when** a test through the real panel, with the scatter page on one X and the batch on another, reads the batch's
column in the per-cell file, and a second writes the file with the scatter page never built. Both fail today.

### A47 — figure titles read the Channel menu during the run

A batch export hands its job the column it was started with, but the functions that draw a figure ask the live menus for
the channel and the metric when they write the title and the axis labels. Channel and Property are not locked while a run
goes on, so changing one relabels every figure still to come. Measured for the line export (`line_panel.py`,
`_render_group_figure`: `_selected_export_channel()` and `_selected_export_metric_key("_line_channel_cb")`). Bar
(`bar_panel.py`, five reads) and response (`response_panel.py`, one) have the same reads, found by reading and not run.

Pass the run's channel and metric into every renderer, from the request or snapshot the run was started with. Then extend
`tests/test_batch_export_run_snapshot.py` to the render functions, and close the two ways the guard can go blind: a job
that only calls a module function counts as checked, and one recognised job per file is enough even where a file has six.

**Done when** a test through each real panel changes Channel after the first figure of a two-group run and reads the
second figure's title, axis label and CSV header as the channel the run was started with; the guard names a live read put
into a renderer and into a job moved to a module function.

### A48 — the floor in the scatter per-cell file

`review/features/scatter/cell_scope_compute.py::_axis_marker` applies an axis's floor as `value > floor` whatever the floor
and the column are. The figure asks `fluor_floor_judges_column` first (`_cells.py`): a floor of 0 is off, and a floor set on
the mean says nothing about a total. So the file's `plot_x_above_floor` and `plot_y_above_floor` mark drawn cells as not
drawn. Both *Save cell data…* on the Scatter tab and Batch Export's cells mode write it.

Ask the same function in the marker. Look for a third place that applies a floor in its own way.

**Done when** the rows the file marks as drawn equal the figure CSV's cells, through the tab's button and through Batch
Export, with the floor at 0 over values at and below zero, and with a mean floor on a total column; an ordinary export is
byte for byte what it was.

### A49 — a batch export keeps every setting it started with

Row A47 gave figures the channel, the property and the line title's control of the run. What else a run reads from the live
controls after it has started, as measured: the Control menu (`base_panel.py::_fold_change_control_refs`, through
`_scopes.control_selections`), SEM/SD and per-FOV replicates (`ctx.state.plot`), and the scatter's X log, Y log, density and
layout. Changing Control to a well, another set or none leaves the control's wells out of the later groups, whose fold
changes come out empty; the CSV says `control_unresolved`, and neither the figure nor the status line says anything.

Take them once, when the run starts, into the request or snapshot the mode already has, and hand them down. Say on the
status line and in the run's closing message when a group's control could not be resolved, in the words the tabs use.
Then the guard in `tests/test_batch_export_run_snapshot.py`: make it follow bare references as well as calls (a method
handed on as a callback, a `partial`, a name bound to a method), read the package's other modules, and know `_fc_control`,
`_picks` by `getattr`, and `currentText()` on the panel's combos.

Two paths of A46 have no test: an aggregate Property other than the mean, and the overlay note of the bar histogram and
beeswarm. Add them here.

**Done when** a test per mode changes every one of those settings after the first figure of a two-group run and the second
group's figure text and files equal those of an undisturbed run.

### A50 — smaller losses around a load

1. **Spot thresholds.** A `smfish_thresholds` block in `pipeline_info.json` that holds a list (`[["cy5", 900]]`) becomes
   `{"cy3": 100.0}` at the next edit, with no copy and no message. Bring the block under the rule row A40 applies to the others.
2. **Recent Datasets.** Opening a folder with no wells records that folder under the name of the dataset that is still open.
   Record a folder only once it has loaded.
3. **Automatic thresholds.** `pipeline/auto_threshold_pass._apply_thresholds_to_pipeline_info` raises `ValueError` when the
   gating block is not a dict. Find out what its caller does with that, and make the run say it and go on.
4. **Saved view.** A value under `tabs` that is not a dict is dropped unsaid.
   Restoring a saved plot is the same for `err_kind` and `show_mode`; `selection_visibility: {"hidden_ids": 5}` raises, which
   ends the restore and is logged at DEBUG only.
5. **Spot thresholds.** `smfish_thresholds` is not in `SAVED_BLOCKS`, so the load report and the kept copy do not cover it.

**Done when** each has a test that fails without the change, through the real load or the real pass.

### A51 — remote leftovers

Confirmed: `remote_scratch_dir = "~user/…"` is not expanded (`scratch_word` in `services/remote_commands.py`); and
`_forget_answer` can remove the record another window has just written. Read only, so reproduce first: `agent/check/run.py`
takes the names to hide from `load_remotes()`, which leaves out servers whose entry is unusable, so their names are not
hidden; `_on_run_settled` resets the Slurm indicator when the job's state is UNKNOWN; and `save_groups` drops a refused
renaming of the saved settings without a word.

**Done when** each that reproduces has a test that fails without the change, and the others are recorded as declined with
what was run.

### A52 — import and close leftovers

A late stack split over `A01/` and `a1/` gives no warning; the advice "Remove z from the schema" leads nowhere in a folder
marked as unfinished; an original that cannot be deleted is not mentioned; a crash leaves
`__aw_tmp_.aw_import_loose_in_progress.*.tmp` behind; a message can read "(A01, A01)". From D3: `ColorPickerPopover` is
built only by its tests and a demo, so remove it or say who uses it; the height line of `ModeBar._aw_rescale` has no test.

**Done when** each that reproduces has a test that fails without the change, and the rest are recorded as declined.

### A53 — the cells-counted note

The closing message and the manifest of a batch export say when the cells counted changed during the run. They stay silent when
a saved set is excluded after one figure and undone after the next, and when cells are excluded by hand (`included_overrides`).
Compare after each figure on the worker and keep every name that ever differed; add the hand exclusions and the crop's scope.
The message and the manifest name the same changes. `bar.split_notice` is shared with the window: give a run its own.

**Done when** both cases are named in the message and the manifest, an undisturbed run says nothing, and each line the re-check
found untested has a test.

### A54 — a re-run keeps what the user saved

`pipeline/sidecar.py::USER_SIDE_BLOCKS` lists the blocks of `pipeline_info.json` that a new run of the pipeline carries over. It
lacks `variables` (the sample variables) and `smfish_thresholds`, so both are lost at a re-run with no message. Add them, and
derive or guard the list so that a block Review saves into this file cannot be missing from it again. Follow every path that
writes the file after a run: local, remote fetch, resume, and each Datasets tool, and say for each whether the blocks survive.

**Done when** a test runs the real writer over a file that holds every saved block and finds each one unchanged, for a local and a
remote run, and a guard fails for a saved block that is missing from the list.

### A55 — saves from two windows

(1) `review/persistence/_io.py::_update_json_now`: a block that another window writes between the check and the write is replaced
with no copy. The bytes being replaced are at hand there. (2) `review/persistence/sample_variables.py`: the queued write takes the
dataset's folder when it runs, so a write that outlives the 10 s wait at a dataset switch lands in the new dataset; take the
folder when it is queued. (3) `review/domain/heatmap_layout.py`: a cell's or a hidden index's `Infinity` has no test. (4) On a remote
run, a save Review makes between `read_prior_blocks` and `restore_prior_blocks` is overwritten by the fetched file.

**Done when** each has a test that fails without the change.

### A56 — what the saved blocks become in a tool or after a re-run

(1) Concatenate keeps the first dataset's `variables` and `smfish_thresholds` and drops the second's; `ds2_blocks_dropped` does not
name them. (2) Merge plates does the same with `variables`; `_UNMERGEABLE_BLOCKS` names only the spot thresholds. Say each in the
tool's log and result, as the other dropped blocks are said. Whether variables of two plates can be merged is the user's to
decide: ask before building that. (3) After an added timepoint, the rows of the new timepoint hold no spot count until *Apply
global threshold* is used again, but a cell redrawn there is counted (`review/features/tracking/_mask_projector.py`, the spot
overlay), so the timepoint's mean is that of the redrawn cells alone: one cell of four gave 2.0. Count a redrawn cell only in a
frame whose other cells hold counts. (4) Say on the smFISH page that rows a run wrote since hold no count.

**Done when** each has a test that fails without the change, (3) on a frame with no counts and on one with them.

### B1a, B1b, B1c — `getattr` with a default on objects whose fields are declared

**Where.** 3,041 three-argument `getattr` calls in application code. The ones this row removes read a field that the
object's class declares, for example `getattr(ctx.state.dataset, "pipeline_info", None) or {}` when
`review/core/dataset_state.py` declares `pipeline_info: dict = field(default_factory=dict)`; or
`getattr(getattr(ctx, "state", None), "plot", None)` when `ctx.state.plot` always exists; or
`getattr(args, "allow_low_disk", False)` for a flag `pipeline/cli_args.py` declares.

**What is wrong.** A misspelt field name returns the default instead of failing, and the reader cannot tell which
attributes are optional. The defaults exist so that tests can pass a partial `SimpleNamespace` in place of the real
object.

**Change, one package per commit.** The work is three rows so that three workers can do it at once without sharing a
file: B1a is `pipeline` and `process_microscopy.py` (the `args` namespace), then `services`, then `analyze` (only the
calls on objects other than `self`; C9 does `self`); B1b is `review/core`, `review/data`, `review/domain` and
`review/persistence`; B1c is `review/features`, one feature package per commit. A test file that more than one of the
three rows must change is changed by whichever row reaches it first, and the others merge that row's branch. For each
call:

1. Find the class of the object. If the field is declared on it (a dataclass field, an attribute assigned in
   `__init__`, an `argparse` flag), replace the call with plain attribute access, keeping any `or {}` only if the
   declared type allows `None`.
2. If the field is not declared but is always set before it is read, declare it on the class with its default and then
   use plain access.
3. Leave the call alone, and add nothing, when the object is a third-party one whose attributes vary by version
   (`nd2`, `czifile`, matplotlib artists carrying `_aw_*` marks), or when the attribute is truly optional by design.
4. Fix each test that breaks by giving it the real state object (rule 8 above).

Use this to list candidates: `grep -rnE "getattr\((ctx|st|state|args|self\._[a-z_]+)[a-z_.]*, *\"" --include=*.py
<package>`.

**Done when**, for each row, every remaining three-argument `getattr` in its packages is on a third-party object or
carries a comment saying why the attribute may be absent. With all three done, `getattr_with_default` in the
scorecard is under 900.

### B2 — `hasattr` checks that are always true

**Where.** 259 `hasattr` calls. Examples: `hasattr(review, "currentMode")` five times in `allwell.py` on a `ReviewApp`
the same file constructs; three in `review/core/load_controller.py` on methods `ReviewApp` always defines, one beside a
comment that says the check is always true.

**Change.** For each call, find whether the attribute can be absent. If not, remove the check and the dead branch.
Keep the lazily built tab bodies' checks (`hasattr(app, "_heatmap_canvas")` and the like): a tab body that has not
been built yet is a real absence, and `CLAUDE.md` §5 asks for that guard. Work one package per commit, as B1a to B1c do.

**Also, from the C9 review:** `getattr(self, …)` reads in `analyze/` whose attribute a real `AnalyzeTab` always has:
`_running` (`run_problems.py`), `_run_log`, `_raw_log_forced` and `_raw_log_cb` (`log_pane.py`), `_preflight_dismissed`,
`_preflight_suppressed`, `_preflight_z_painted` and `_preflight_banner` (`preflight.py`), `_last_seg_method`
(`seg_params.py`), `_local_tracking_problem` (`sample_strip.py`), `_form_defaults` (`section_summaries.py`), and most
widget reads in `job_edit.py`. Check each name against `WindowlessForm` as well: it shares several of these mixins
and has fewer attributes. Declare the state on its host, then read it plainly.

**Done when** every remaining `hasattr` guards a lazily built widget, a third-party object or an optional protocol
method, and `hasattr_calls` is under 130.

### B3 — handlers tagged `# was: pass`

**Where.** 135 `except Exception: swallowed()  # was: pass (silent except)` handlers
(`grep -rn "# was: pass" --include=*.py .`).

**What is wrong.** A rule against silent handlers was met by adding a DEBUG log line to each, without deciding what
each failure means. Many guard several statements.

**Change.** Decide each one, and record the decision in the code:

- The guarded code cannot raise: remove the `try`.
- It can raise one known exception (a deleted Qt object raises `RuntimeError`; a missing file raises `OSError`):
  narrow the `except` to it and pass `swallowed` a note saying what is tolerated.
- The failure loses something the user asked for (a setting not restored, a file not written): log at WARNING with a
  note, and if a status line or a returned list of failures exists on that path, report through it.
- The `try` guards several independent steps: split it, as in A2.

Remove the `# was: pass` tag from every one.

**Done when** `was_pass_tags` is 0 and every `swallowed()` call in the files touched has a note.

### B4 — `try`/`except` around code that cannot raise

**Where.** Starting points: `review/persistence/view_state.py::restore`, which wraps plain attribute assignments such
as `ctx.state.plot.use_sem = bool(...)` in `try`/`except` about twenty times; `widgets/mpl_toolbar.py`
(`try: self._nav.hide()`, `try: super().closeEvent(event)`); `widgets/saved_selections_list.py` (three blocks around
setters on a plate it has just built); `widgets/plot_card.py` (a `try` whose `except` assigns the value already
assigned); `review/core/channel_state_controller.py` (`currentText()`, `sender()`).

**Change.** Remove the `try` where the body cannot raise. In `restore`, replace the repeated
`if key in state: try: assign except: failed.append(label)` with one table of `(key, coercion, label)` and a loop that
catches only `(TypeError, ValueError)` from the coercion; keep the returned list of failed settings and its order.
This also takes `restore` far under the complexity threshold: remove its allowlist entry (rule 10).

**Test.** `restore` already has tests; add one where a value of the wrong type for one key is reported in the failed
list and the other keys are still applied.

**Done when** `broad_except_handlers` is under 700.

### C1 — one settings object for a pipeline run

**Where.** `process_microscopy.py`: `process_image_group` (42 parameters), `_correct_image_group` (22),
`process_well_zips` (20), `main`, which builds a `shared_kwargs` dict and adds keys beginning with an underscore
(`_nanowell`, `_track`, `_stardist_params`, `_fov_threads`) that `_process_groups_in_worker` pops and filters with
`k.startswith("_")`. `pipeline/zstack_volume.py::process_volume_group` (41). `pipeline/output_images.py::
write_processed_images` (24).

**Change.** Introduce a frozen dataclass in a new Qt-free module `pipeline/run_settings.py` that holds the settings
these functions pass along unchanged, built once in `main` from the parsed arguments. Pass it instead of the loose
keywords. The worker-only values become named fields, not underscore-prefixed dict keys. The dataclass must be
picklable, because it crosses a process boundary. Add `pipeline/run_settings.py` to the remote upload manifest
(`services/remote_manifest.py`; `tests/test_remote_manifest.py` fails until it is there). Do this in three commits:
introduce and use it in `main` and the worker; then `process_image_group` and the volume path; then the output
writers.

**Test.** The existing pipeline tests are the oracle. Before starting, run a small pipeline through the test that
covers `main` end to end and save its output files; after each commit the files must be byte-identical.

**Done when** no function in these files takes more than ten parameters for settings it only forwards, no
`shared_kwargs` key begins with an underscore, and `functions_over_10_parameters` has fallen by at least fifteen.

### C2 — `_compose_view`'s 44 parameters

**Two long parameter lists were added since the baseline** and belong to this row: `datasets/import_loose/apply.py::_settle`
(11) and `review/features/barplot/renderer.py::draw_bar_columns` (12).

**Where.** `review/features/nanowell/controller.py`: `_compose_view` (44 parameters, dispatches on a `view` string),
`_compose_statistics` (23); `review/features/nanowell/_rare_controller.py::compose` (22);
`review/features/nanowell/distribution_compute.py::distribution_model` (19).

**Change.** Group the parameters into frozen dataclasses by what they describe (the data, the display options, the
statistics options), built once by the caller from the feature's state. Replace the `view` string's `if` chain with a
dictionary from view name to a function taking those objects.

**Done when** none of the four takes more than eight parameters and `_compose_view` is under complexity 20.

### C3 — functions at or above complexity 40

**Where.** Run this from the repository root to list them at the current commit, since C1, C2, B4 and A8 will have
removed some:

```bash
python - <<'EOF'
import ast, sys
sys.path.insert(0, "scripts")
import audit_scorecard as a
for path in a.sources():
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and a.complexity(node) >= 40:
            print(a.complexity(node), path.relative_to(a.REPO_ROOT), node.lineno, node.name)
EOF
```

At `52a4b1a` there are 24: nine above 40
(`review/persistence/view_state.py::restore` 78, `review/features/heatmap/controller.py::_draw_heatmap` 73,
`review/features/image_browser/cell_browser/collect.py::collect_cells` 59, `review/core/centre_view.py::build_centre`
54, `review/core/channel_state_controller.py::update_channel_selector` 50,
`review/core/load_controller.py::_load_directory_held` 48,
`review/features/image_browser/image_table/view_state_io.py::apply_image_table` 47,
`review/features/batch_export/bar_panel.py::_run_batch` 42, `review/features/barplot/collect.py::
collect_bar_items_for_group` 41) and fifteen at exactly 40.

**What is wrong.** The project's ratchet fails a function above 40. Fifteen functions stop exactly there, which means
they were trimmed until the check passed and not split along a seam.

**Change, one function per commit.** Read the function, name the two to five separate jobs it does, and extract each
as a function with a name that says what it does and a signature that takes what it needs. A helper named `_part2` or
`_rest` is not a decomposition. Extract pure computation away from widget building. Keep behaviour identical; the
function's existing tests are the oracle, and where it has none through the real entry point, write one first.

**Done when** `functions_over_complexity_40` is 0, `functions_at_complexity_40` is 0, no function is above 30 among
those touched, and each allowlist entry in `tests/test_complexity_ratchet.py` for a function taken under the threshold
is removed.

### C4 — renderers that are not pure, and the barplot cycle

**Where.** `ARCHITECTURE.md` §3 says `renderer.py` is pure matplotlib. `review/features/barplot/renderer.py` refers to
`ctx` 232 times, imports `review.features.barplot.controller` at module top, and calls
`refresh_bar_layout_btn_state(ctx)`, which repaints Qt controls; `controller.py` imports the renderer back inside five
functions. `review/features/image_browser/review_image/renderer.py` (309 `ctx` references) and
`review/features/image_browser/playground/renderer.py` import `PySide6`. `allwell.py` imports `redraw_bars` directly.

**Change.** For barplot: split `redraw_bars` into an orchestration function that lives in `controller.py` (reads
`ctx`, collects, calls the renderer, refreshes controls) and drawing functions in `renderer.py` that take the data and
the axes and never see `ctx`. The controller then imports the renderer at module top and the renderer imports no
controller. For the two image renderers: move the Qt parts (`QImage`, `QPixmap`, status-label text) into the
feature's view or controller module, or, if the module is in truth a Qt painter, rename it to the suffix that says so
and update `ARCHITECTURE.md` §3's table. Replace `allwell.py`'s direct call with the fan-out
`review.core.plot_orchestrator.redraw_every_scope`.

**Done when** no `renderer.py` under `review/features/` imports `PySide6` or a controller, `renderer_ctx_references`
is under 100, and `tests/test_architecture_contracts.py` holds a check that fails when a renderer imports Qt.

### C5 — `state.py` files that hold logic

**Where.** `ARCHITECTURE.md` §3 says `state.py` is "dataclass only". `review/features/saved_plots/state.py` holds
`SavedPlotsStore` (twenty methods, including file deletion); `review/features/nanowell/state.py` (651 lines) holds
configuration validation (`apply_config`, complexity 40) beside a dataclass of 135 fields;
`review/features/image_browser/image_table/state.py` holds converters between specifications and state;
`review/features/stats/state.py` holds 148 lines of functions.

**Change.** Move the logic to a sibling module named for what it does (`store.py`, `config.py`, `spec_io.py`) and
leave the dataclass. Property accessors and `__post_init__` normalisation may stay. Update importers.

**Done when** `state_py_function_lines` is under 300 and the naming test
(`tests/test_architecture_contracts.py::test_feature_module_naming`) still passes.

### C6 — `widgets/run_dashboard.py`

**Where.** `widgets/run_dashboard.py` (912 lines). Only `analyze/log_pane.py` and `analyze/run_window.py` import it.
It encodes the run's lifecycle (upload, download, remote and local phases, nanowell re-anchoring, tracking) in a
`QWidget`, over about twelve parallel per-well dictionaries, with `set_well_reanchor(what: str)` dispatching on eight
strings.

**What is wrong.** `widgets/` is documented as holding no knowledge of the application, and the rule "narrowest scope
that holds all its users" puts a module with one pane's users in that pane.

**Change.** Move the per-well state and the functions that derive a well's fraction and colour from it into a Qt-free
module `analyze/domain/run_wells.py`, as one dataclass per well in place of the parallel dictionaries, and with an
`Enum` for the re-anchor states. Move the widget to `analyze/run_dashboard.py`. If `datasets/` dashboards share a
generic part (look at `datasets/concatenate/dashboard.py` and `datasets/import_loose/dashboard.py`, whose `set_wells`
are identical), leave that generic part in `widgets/` and make all three use it.

**Done when** `widgets/` holds no run lifecycle, the state machine is testable without Qt, and
`tests/test_a_module_lives_at_its_widest_use.py` passes with no new exemption.

### C7 — `ui/phone_shell.py` recognises widgets

**Where.** `ARCHITECTURE.md` and `CLAUDE.md` §3 say the phone shell "recognises no widget by class name, object name
or duck type" and reads `widgets.form_registry` declarations instead. `ui/phone_shell.py` has
`isinstance(w, ControlBand)`, `hasattr(band, "form")`, `hasattr(band, "setForm")`, `setCompact`, `setTouchMode`,
`setRailBeside`, reads the private `nav._rows` and `band._scope`, and walks a class's MRO for `mouseMoveEvent`. The
closure `_form_host` is defined twice with the same body.

**Change.** Express each of these through `widgets.form_registry`: the widget declares its kind where it is built, and
the shell dispatches on the declaration. Give `ControlBand` and the navigation widget public methods for what the
shell reads from their private attributes. Define `_form_host` once.

**Done when** `tests/test_phone_mode_stays_in_views.py` also fails on an `isinstance` or `hasattr` against a widget
class in `ui/phone_shell.py`, and passes.

### C8 — `allwell.py` and the panes' private attributes

**Where.** `allwell.py`: 43 `getattr(self._review|self._analyze, "_private", None)` calls and eight direct reads;
`_open_dataset_in_analyze` sets `_input_edit`, `_existing_output_cb`, `_force_wells_edit`, `_only_wells_edit`,
`_skip_wells_edit`, `_auto_detect_cb` and calls `_refresh_output`, each guarded against `None`;
`_wrap_review_load_path` replaces `review._load_path` at run time; `_update_dataset_chip` and `self._nb` are described
as back-compatibility aliases.

**Change.** Give `AnalyzeTab` one public method that receives a dataset hand-off (the folder and the well lists) and
fills its own form; give `ReviewApp` a public signal or callback for "a dataset was loaded" in place of the patched
method; call public methods from the shell. Remove the two aliases after `grep -rnw` shows no user.

**Done when** `allwell.py` reads no attribute beginning with an underscore on another object, and the hand-off has a
test through `AllWellApp`'s real method that asserts what reached the Analyze form.

### C9 — the Analyze mixins' shared state

**Where.** `analyze/tab.py::AnalyzeTab` (ten mixins) and `analyze/form.py::AnalyzeTabFormMixin` (fourteen bases). The
mixins assign 448 distinct `self._x` attributes between them and read about fifty in files that never assign them,
through `getattr(self, "_x", default)` (43 in `analyze/progress.py` alone). `analyze/run_window.py` is a second host,
which fakes `self._runner` with a `SimpleNamespace` and re-declares five counters.

**Change.** Declare the state the mixins share as typed objects owned by the host: a dataclass for run progress (the
counters and timestamps `progress.py`, `tab.py` and `run_window.py` all set), one for the form's cross-mixin state.
Each host constructs them in `__init__`; the mixins read `self._run_progress.well_done`, never
`getattr(self, "_well_done", 0)`. Give `run_window.py` a real, minimal runner-state object instead of the
`SimpleNamespace`. Do it one state object per commit.

**Done when** `analyze/` has no `getattr(self, …)` on an attribute a host always provides, and each mixin's docstring
lists the state objects it needs instead of a prose list of attribute names.

### C10 — `PipelineRunner`'s per-run state

**Where.** `services/pipeline_runner.py::PipelineRunner`: `__init__` declares about forty attributes, and `start()`
clears about twenty-five of them one by one. Comments there record two past bugs where a field was not cleared.

**Change.** Move the per-run fields into one dataclass, and have `start()` replace the instance with a fresh one on
the caller's thread, before the worker thread is created (that order is a real constraint: a Stop pressed before the
worker is scheduled must not be lost; keep a comment saying so). Leave configuration that outlives a run on the
runner. Replace `self.log_q._on_error = …` with a public way to register the callback.

**Done when** a field added to the per-run dataclass needs no reset line, and a test shows a second run starts with
every per-run field at its default.

### C11 — strings that decide control flow

**Where.** `analyze/progress.py::_apply_progress_event`: a chain of 22 `elif kind == "…"` branches over
`(kind, payload)` tuples produced by `services/pipeline_runner.py::ProgressTracker.parse`, with positional unpacking
and 14 `# type: ignore[misc]`. `message.startswith("Cancelled")` decides cancelled-versus-failed at eight sites in
`datasets/`. `widgets/plot_card.py` detects a failed copy with `status.startswith("Copy failed")`.

**Change.** Define the progress events as frozen dataclasses in `services/` (one per kind), have `parse` return them,
and dispatch in `progress.py` through a dictionary from event class to handler method. Carry cancellation as a value
(an `Enum` outcome or a dedicated exception class), not as a message prefix. Return a boolean from the copy.

**Done when** `type_ignores` has fallen by at least fourteen, no `startswith("Cancelled")` remains, and
`_apply_progress_event`'s nesting depth is under five.

### C12 — the three importers

**Where.** `pipeline/czi_explode.py::explode_czi` (353 lines, 24 parameters), `pipeline/nd2_explode.py::explode_nd2`
(263, 22), `pipeline/ome_explode.py::explode_ome_tiff` (327, 23). They repeat the inner helpers `_log`, `_abort` and
`_bump`, the resume block, the loop over wells, the pool-and-summary tail and the `WellMap` dataclass.
`_colliding_channels` is identical in `pipeline/czi_read.py` and `pipeline/nd2_read.py`.
`pipeline/explode_common.py` already holds shared leaf helpers.

**Change.** Move the repeated skeleton into `pipeline/explode_common.py` as functions that take the format-specific
parts as arguments (a reader, a function yielding planes for a well). Move `_colliding_channels` there. Keep each
format's own reading logic where it is.

**Test.** Before starting, convert each format's test input with the current code and keep the output; afterwards the
output must be byte-identical.

**Done when** each `explode_*` function is under 150 lines and complexity 25, and `identical_function_bodies` has
fallen.

### C13 — the Datasets controllers and import views

**Where.** `_on_failed` is identical in `datasets/import_loose/controller.py`, `merge_plates/controller.py`,
`subset/controller.py` and `concatenate/controller.py`; `_on_queue_requested` in six controllers differs by one
string; the six lines that wire a worker's signals repeat per tool; `try: self.jobFinished.emit(...) except
Exception: swallowed()` repeats twelve times. `datasets/czi_import/view.py` and `datasets/nd2_import/view.py` have
`set_running`, `set_progress`, `_on_scan_failed` and the opening of `_begin_scan` as near copies.
`datasets/core/tool_controller.py` is the shared base for controllers; `PackedConverterPage`
(`datasets/core/packed_page.py`) for those two views.

**Change.** Move what is the same into the two bases, with the differing value as a class attribute or an argument.
`shutdown` and `_on_succeeded` differ for real reasons (read `tool_controller.py`'s docstring); leave them.

**Done when** the controllers hold only what differs between tools.

### C14 — transitional bridge lines

**Where.** 61 lines `app = ctx.window  # transitional bridge (A3)` in `review/`, and eight double assignments of the
form `win._x = ctx.widgets.register("_x", …)`.

**Change.** In each function, replace each use of `app.<something>` with the `ctx` accessor that already exists for
it (`ctx.state.<domain>`, `ctx.widgets`, `ctx.runtime`; read `review/core/viewer_context.py` or the module that
defines `ViewerContext`), then delete the bridge line. Where no accessor exists, add the state to the typed object it
belongs on; do not add a new `app._x`. `tests/test_ctx_app_burndown.py` and `tests/test_guardrails.py` hold the
budgets; lower them.

**Done when** `transitional_bridge_lines` is 0.

### C15 — two copies of the swallow helpers; `util` importing `pipeline`

**Where.** `util/aw_safe.py` and `core/safe.py` each define `swallow`, `swallowed` and `_caller_location`. The stated
reason for two copies is that the pipeline may not import the GUI side, but `core/` already imports `util/`.
`util/settings_digest.py` imports `pipeline.classical_segment` inside three functions, although `util/` is the
bottom layer.

**Change.** Make `core/safe.py` re-export from `util/aw_safe.py`, keeping the logger name each side uses if tests or
log readers depend on it (check `grep -rn "review.swallowed" .`). For `settings_digest.py`, move the seed-method names
it needs to a module in `util/` that `pipeline/classical_segment.py` imports, so the arrow points down; check the
remote upload manifest still lists every module the pipeline imports.

**Done when** there is one implementation of the helpers and no module in `util/` imports `pipeline`.

### C16 — function-local imports

**Where.** 4,509 imports inside functions. In the area one reviewer measured (`review/` outside `features/`), 25 of 883
avoid a real import cycle; about 85 defer a heavy third-party import (TensorFlow, Torch, Cellpose, StarDist), which is
right; the rest are habit, including `import math` inside a function of a module that imports `math` at the top.

**Change, one package per commit.** Hoist an import to module top when doing so creates no cycle and it is not a
deliberately deferred heavy import. Check each package after hoisting by importing every module of it in a fresh
interpreter (`python -c "import <module>"` for each), then run its tests. Keep local: imports of TensorFlow, Torch,
Cellpose, StarDist, `nd2`, `czifile` and matplotlib backends; the feature registry's lazy imports
(`review/features/registry.py`); an import a test replaces through `monkeypatch` at its source module (move the patch
target instead when that is a small change). For each remaining real cycle, leave the import and add a one-line
comment naming the cycle.

**Done when** `function_local_imports` is under 1,500 and every remaining first-party local import has a comment
saying why.

**Measured on the merged tree, 2027-01-01:** 4,512 by the scorecard; of the 4,422 distinct statements 3,321 are
first-party, 644 name a heavy package (125 `PySide6.QtWidgets`, 73 `numpy`) and 457 something else. The largest:
`review/features/` about 2,100 (`image_browser` 434, `nanowell` 294, `tracking` 165, `home` 162, `registry.py` 135, which
stay), `review/core` 491, `review/data` 241, `review/domain` 117, `pipeline/` about 350.

**Three things a hoist can break without an import error**, to be tested for and not assumed:
1. *A module that must stay light.* What runs without Qt (`pipeline/`, `services/`, `util/`, `domain/`, `agent/` and the
   Qt-free parts of `review/`), the headless report's start and the application's own start each have tests. Compare
   `sys.modules` after importing each module, before and after: a hoist may add no PySide6, matplotlib, scipy or skimage to
   a module that did not load it.
2. *A name a test or the application replaces at its source.* `monkeypatch.setattr(module, "name", …)` does not reach a
   `from module import name` bound at import time. Find them from the tests before hoisting and bind the module instead
   (`from package import module`, `module.name`), or leave the import with its reason.
3. *A feature that can be removed.* An import of `review.features.<x>` outside `<x>` stays where it is.

### C17 — upward imports inside `review/`

**Where.** `review/persistence/` imports `review.core` 27 times, including controllers and views
(`cell_gating.py` imports `channel_state_controller`; `sample_definitions.py` imports `ui_helpers` and
`QMessageBox`), and `review.features` three times. `review/domain/stats_compute.py` imports
`review.core.channel_state_controller` at module top. 83 functions in `review/domain/` take `ctx`.
`review/data/crop_tool.py` is a Qt widget module in the data layer.

**Change.** A persistence module reads and writes a block; it should receive the values to write and return the
values it read, and the controller that calls it should apply them. Move each call into a controller or a view from
the persistence module to its caller. Move the pure function `stats_compute` needs out of the controller into
`review/domain/`. Move `crop_tool.py` to the feature or `review/core/` module that uses it. Leave the 83 `ctx`-taking
domain functions for a later tracker, and say so in the row's Evidence.

**Also, left by C4.** `review/features/home/cell_gating/renderer.py` imports two controllers, listed in
`RENDERER_IMPORT_EXCEPTIONS` (`tests/test_architecture_contracts.py`). Its five callers (four in the feature's
`controller.py`, one in `tab_view.py`) can work out each channel's ON cutoff and the QC rule's smallest area and hand
them in; four test files call the drawing function. Remove both rows of the list with it.

**Done when** `review/persistence/` imports no controller, view or feature, `review/domain/` imports nothing from
`review/core/`, and `tests/test_layering.py` holds both.

### C18 — widgets and callbacks looked up by string

**Where.** 554 `ctx.widgets.get_or_none("…")` calls; `review/features/nanowell/controller.py::_call(ctx, name)` invokes
view callbacks registered under string names (46 call sites). A misspelt name returns `None` and the code skips the
work.

**Change.** Start with the nanowell callbacks: replace the string-keyed callbacks with a small typed object the view
builds and hands to the controller (a dataclass of callables), so a missing callback is an `AttributeError` at the
call. Then, per feature, replace `get_or_none("name")` followed by an `if w is not None` guard with a typed handle
held on the feature's runtime object (`ctx.runtime.<feature>.<widget>`), keeping `get_or_none` only where the widget
belongs to a lazily built tab that may not exist yet.

**Done when** `widget_lookups_by_string` is under 250 and `_call` is gone.

### C19 — agent tool parameters

**Where.** For `field_image`, `smfish_image` and `volume_image` (and likely others), the parameters and their defaults
are written in the `agent/protocol.py` dataclass, again in the tool signature in `agent/mcp_server/tools/images.py`,
and again where the tool forwards them. `allwell_agent.py` has about 45 functions that only import lazily and forward,
although its `METHODS_HERE` table accepts string targets. The keyword arguments that detach a subprocess are repeated
in five `agent/` modules.

**Change.** Take each default from the protocol dataclass (a module constant both sides read is enough). Replace the
forwarding functions with string targets in `METHODS_HERE` where the table supports it. Move the detach arguments to
one helper. Check `tests/test_agent_mcp_server.py` and `scripts/agent_mcp_surface.py` for the published surface, which
must not change.

**Done when** a default is written once and the tool surface is byte-identical.

### C20 — optional-matplotlib guards and demo blocks

**Where.** `widgets/plot_card.py` and `widgets/mpl_toolbar.py` define classes inside `if _HAVE_MPL:` although the
application requires matplotlib. 25 files in `widgets/` end in an `if __name__ == "__main__":` demonstration block
(1,684 lines in total), with a `sys.path` change in `widgets/_support.py`.

**Ruling.** Recommended: remove the `_HAVE_MPL` guards. Keep a demonstration block only if `ARCHITECTURE.md` §7
documents running widgets standalone as a supported way to work; if it does, leave them and mark this half
`declined` with that reason; if it does not, remove them.

**Done when** no `_HAVE_MPL` remains and the demo blocks are removed or declined with the reason.

### C21 — `AggPoint` read by position

**Where.** `review/data/data_loading.py` declares `AggPoint` as a tuple of nine fields. `review/domain/fold_change.py`
reads `pt[4]` and `pt[9]` behind `len(pt) >= 5` and `len(pt) >= 10` and uses `0.0` when the field is absent; there are
44 reads by index and 12 length checks. In `fold_change.py`, the five parameters `threshold, val_col, use_sem,
per_fov_spread, fluor_gates` appear together in 17 signatures.

**Change.** Make `AggPoint` a `typing.NamedTuple` with every field named, including the tenth, with `None` (not `0.0`)
as the default of a field that may be absent; replace index reads with names and remove the length checks. Where a
missing value was read as `0.0`, decide from the caller whether zero is a count (keep it) or an unknown (propagate
`None` or `NaN`), and write the decision beside it. Group the five parameters into one frozen dataclass.

**Test.** The fold-change tests are the oracle. Add one where a point lacks its spread and assert the result is
undefined, not zero. Use inputs that are not the test author's own happy path: a `numpy.float32` spread, one
replicate, an empty control.

**Done when** no `pt[<number>]` read remains in `review/`.

### C22 — `BatchExportPanel`

**Where.** `review/features/batch_export/base_panel.py::BatchExportPanel`: 2,892 lines and 133 methods covering widget
building, saved-group persistence, run orchestration and the assembly of CSV rows. The base class is also the line
graph's implementation and names its subclasses' attributes (`_CHANNEL_COMBO_ATTRS`). `_run_batch` contains a closure
of about 160 lines.

**Change.** Extract, in this order and one per commit: the Qt-free assembly of rows into a `*_compute.py` module; the
saved-group persistence into its own module; the run orchestration (`review/features/batch_export/_run.py` exists
already; move the closure there as a function). Then separate the line-graph specifics into a subclass so the base
names no subclass attribute.

**Done when** the class is under 1,200 lines, `tests/test_monolith_budgets.py` holds the new figure, and
`files_over_2000_lines` has fallen.

### C23 — a refused track save decided by its message

**Where.** `review/features/tracking/editor_header_compute.py::is_refusal` is `startswith("Not saved")`, and
`editor_tools_view.py::_report` uses it to mark the save chip.

**Change.** The save returns a typed result (the one row A21 settles on). Convert `is_refusal`'s callers; search for
other status strings that decide an outcome by `startswith`, `in` or `==` in `review/`, `analyze/` and `datasets/`
and convert or list each. `datasets/job_queue/controller.py` (~136, `startswith("interrupted by an app restart")`)
picks jobs to journal: decide it by the job's stored state.

**Test.** The tracking editor driven through its real save control, refused and accepted, asserting the chip; a
message that merely begins "Not saved" is not a refusal.

**Done when** `grep` finds no outcome decided by a message prefix in those packages, or each remaining one is a row
in the Evidence with its reason.

### C24 — gaps left in new guards and tests

Each item is a mutation or an evasion a reviewer saw survive. Close each with a test seen failing under it.

1. `tests/test_stop_signals_are_declared_object.py` reads only `ast.Assign`: `failed: Signal = Signal(str)` passes.
   Accept `ast.AnnAssign`, with a bite case.
2. `widgets/fig_clipboard.py` (~560, ~580): changing `ok=True` to `False` on both macOS success returns kills no
   test. Add tests of `copy_figure_to_clipboard` with a stubbed pasteboard that succeeds, on the `darwin` branch.
3. `analyze/progress.py::_on_remote_xfer`: dropping `TypeError` from its `except` kills no test. Call it with a
   malformed payload.
4. `tests/test_agent_tool_defaults.py`: a default read from the wrong request (`protocol.StopJob.force` on
   `plan_subset.in_place`) or held in a module constant passes; require the expression to name
   `protocol.<a request the tool sends>.<this parameter>`, allowing the `int(protocol.…)` and settings-model
   constructor defaults. A wrapper built with `functools.partial`, a lambda, an alias, or `ask(method="…")` is not
   seen: follow those or fail on them. Correct C19's Evidence sentence to what the guard finds.
5. The run-wells logic (`RunWells.set_stage`): dropping `and s.reanchoring is None` from the `refetch` clear kills
   no test. Record a download that arrives while a well is re-anchored a second time.
6. The wording check for untyped stop messages does not match "Canceled", "Interrupted", "stop requested" or a
   message that is exactly `"cancelled"`.
7. `agent/detach.py`'s docstring: "A process the caller waits for is not detached" is not true of
   `agent/check/run.py` (~246), which waits and uses `child_kwargs()`. Make the sentence true.
8. Two full-app tests in `tests/test_agent_worker_app.py` fail on the integration branch, and did before batch
   `a-review`: `test_a_plot_drawn_by_the_worker_is_a_picture_and_what_it_shows`, and
   `test_the_saved_gates_are_applied_before_the_open_is_answered`, whose last assertion meets an extra `metrics` key in
   the nanowells reply. Both are out of date (the A30 review ran them on two commits): the first expects two draws to
   return the same file name, the second a reply without `metrics`. Both stop there, so their later checks hold nothing
   today (that a plate map leaves the dataset as it was, that nothing is written, that a choice does not travel to the
   next dataset). Correct the two assertions and see those later checks run. A third is out of date too:
   `tests/test_thresh_frac_quick_edit.py::test_channel_and_property_are_labelled_outside_their_boxes` looks for the
   labels in `scope_host`, which is an empty hidden widget now; they stand beside their boxes in the control sheet's
   rows.

9. `test_a_refused_redo_is_said_and_leaves_the_save_chip_as_it_was` (`tests/test_tracking_editor_header.py`) starts from
   a neutral chip, so clearing `_refused` on a refused Redo passes. Refuse an edit before that Redo.
10. `review/features/nanowell/identity_compute.py` (~723) shows a check as skipped only when the pipeline's reason
   contains "fewer than two" (`pipeline/nanowell_identity.py`, ~793). Rewording that reason turns the row into a warning
   and kills no test. Run the pipeline's own reason through `_tiles_check` in a test. The match itself stays, because
   existing datasets store the text.

11. `tests/test_rsync_remote_paths.py` counts a transfer as covered when `*flags, target = rsync_remote(...)` is unpacked,
   not when both are used: dropping `*flags` afterwards passes. Require both names in the argument list.

**Done when** each of the eleven has a test (or, for 7, a true sentence; for 8, a passing one for the right reason) and the Evidence names the mutation each
test was seen to fail under.

**Also, from the C4 build.** `tests/test_agent_field_image_app.py` fails on the base too: it compares two replies that
hold `picture_files`, whose names differ at each call; compare them without that key. And
`tests/test_lazy_targets_resolve.py` does not see a module name built with an f-string, which is how a renamed module
broke the agent's `field_image`: make it evaluate those too, or refuse them.

Also found in the review of the merge of `main` (`a4446964e`): `tests/test_guards_bite.py` defines
`test_feature_slice_guard_catches` and `test_feature_slice_guard_clears` twice (lines 1825 and 1834, and again 2662 and
2669), so the first pair never runs. Give the first pair names of their own, see both pairs run, and add a guard that fails
on a test name defined twice in one file.

### C25 — widgets that keep themselves alive

Row A14 fixed one reference cycle: a run dashboard stored its own bound method on its child plate, so a dropped
dashboard lived until Python's cyclic collector ran, and the collector could run inside an event of the dashboard's
own row, which then failed with `Internal C++ object (OverflowRow) already deleted`. The review of A14 built the 113
`QWidget` subclasses in `widgets/`, `ui/`, `datasets/` and `analyze/` that take no argument or one string, with the
collector switched off, and found more of two kinds. Neither is a known crash for a user today.

**Kind 1, a cycle the collector frees late (the A14 shape).** A widget assigns its own bound method, or a lambda
that closes over `self`, to an attribute of one of its children.

| Site | What it does | Established how |
|---|---|---|
| `datasets/job_queue/row.py:193-195` | `self._handle.mousePressEvent = self._handle_press`, and the move and release handlers | run: `JobRow` survives a drop until the collector frees it. Rows are removed with `setParent(None)` and `deleteLater()` (`datasets/job_queue/view.py:301-302`), so the window is until the deferred delete runs |
| `widgets/saved_selections_list.py:210-212, 266-267` | the same assignments on `_SelectionRow` | by reading only |
| `analyze/run_footer.py:157` | `self._run_problems_lbl.mousePressEvent = lambda _ev: self._go_to_run_problem()` | by reading only; the footer lives as long as the Analyze pane |
| `datasets/subset/controller.py:63` | `self.page._plate.setWellTooltipProvider(self._well_tooltip)`, the exact pattern A14 fixed, held by a controller | run: never freed, even by `gc.collect()` |

**Kind 2, never freed at all.** A signal connected to a lambda that closes over `self` keeps the widget alive for
good. Proven for `ConverterDashboard` (`datasets/core/converter_dashboard.py:158`: removing the lambda, or connecting
a bound method, lets it die by reference count) and for a minimal widget. About 40 more classes behave the same,
among them `Stepper`, `SpinBox`, `SearchInput`, `MultiSelect`, `PlotCard` and most Datasets pages; for those the
cause is inferred from their `connect(lambda: self…)` sites and not proven. Measured cost per instance:
`ConverterDashboard` about 0.06 MB after `deleteLater()` and 0.36 MB with 58 widgets after a plain drop;
`CziImportPage` about 0.10 MB and 1.18 MB with 181 widgets. The application builds each import page once and swaps a
job window's dashboard with `deleteLater()`, so no effect a user would see was found. Reopening a page was not driven.

Not covered by the measurement: 47 classes that need constructor arguments (of those, `RunWindow`, `DatasetsWindow`
and `DockedPanel` were built separately and are freed by reference count), and everything under `review/`, which has
about twenty `label.xEvent = …` assignments, mostly closures over `ctx`.

**Reproduce first.** Write the measurement as a scratch script before changing anything: with `gc.disable()`, build
each class, drop the last reference, and record whether a `weakref.ref` to it is dead at once, dead only after
`gc.collect()`, or still alive. Run it over the four sites of kind 1 and the classes of kind 2, and extend it to the
47 skipped classes and to `review/` where a class can be built without the full application. Put the three counts in
the row's Evidence. A site that the measurement does not reproduce is recorded as such and left alone.

**Change.**
1. Kind 1: break each cycle the way A14 did, a `weakref.WeakMethod` or an event filter on the child in place of an
   assigned handler, and make the call safe when the owner is gone (no reliance on a caller's blanket `except`; row
   A14's own `lambda wid: tooltip()(wid)` at `widgets/plate_progress.py:318` is changed to answer the bare well id
   itself when the dashboard is gone).
2. Kind 2: connect a bound method where the lambda only forwards, or a `functools.partial` over a `WeakMethod` where
   it carries an argument. Do the shared widgets first (`widgets/`), since every page builds them. Do not change
   what a control does; a control whose handler is rewired gets a test that presses it and asserts what reached the
   caller.
3. Decide from the measurement whether a guard is possible: a test over the measured classes that fails when one is
   not dead at once after its last reference is dropped, with a roster, each entry with its reason, for classes that
   cannot meet it yet. If the count left is large, the roster is a ratchet that only moves down.

**Test.** Extend `tests/test_a_dashboard_dies_with_its_last_reference.py` or add a file beside it: for each fixed
class, the collector off, the object is dead when its last reference is dropped, and its control still works while
it is alive. Close the two gaps the review found in the existing file: drop a dashboard after
`set_well_stage(...)` has been called (adding `self._plate._detail_cb = self._well_tooltip` there left all seven
tests green), and send a hover to a plate whose dashboard is gone and assert the tooltip is the bare well id.

**Done when.** The four kind-1 sites are dead at the drop; the measurement's kind-2 count is stated before and
after, with every class left carrying a reason; the guard or the reason there is none is in the Evidence; no
control's behaviour changed.

### C26 — checks that see only one way of writing a call

**Where.** Four checks fire on `from x import name` followed by `name(...)` and stay silent on `from package import x`
followed by `x.name(...)`, or on an import of the package: `tests/test_image_repo_bypass.py`, `tests/test_csv_gz.py`
(pipeline writes go only through the compressing helpers), `tests/test_layering.py` and
`tests/test_data_layer_no_feature_imports.py` (`from review import features`). A tokens check
(`tests/test_theme_ink_artists_are_tagged.py`) does not see `tokens_for` imported under another name, which hid three
untagged messages until C16 removed the other names. Three more were read and not tried:
`tests/test_remote_dialog_defects.py` (`probe_ssh_async`), `tests/test_beeswarm_point_spacing.py` (`draw_view`) and
`tests/test_export_menu_acts_on_its_own_card.py`.

**Change.** One helper in `tests/_repo_scan.py` that resolves what a call reaches to `module.name`, whatever the import
was called and wherever it stands, and these checks reading through it. `tests/test_no_unarchived_delete.py` holds a first
version (`_reached_through_a_module`); move it there. Then go through the other checks that name a function they forbid,
by program, and put each violation into a synthetic source in all three spellings.

**Done when** every check above fires on the three spellings, each with its cases in `tests/test_guards_bite.py`.

### D1 — definitions nothing references

**Where.** 75 functions, methods and classes whose name appears nowhere else in the repository, tests included. List
them at the current commit with a short script over `scripts/audit_scorecard.py`'s `Scan` (its `defined` and `used`
sets), or by `grep -rnw` per name. At `52a4b1a` they include fourteen methods of `review/runtime_app.py`
(`_sel_toggle_hidden`, `_view_state_reset`, `_plate_commit_deferred`, …), three functions of
`review/domain/fold_change.py` (`baseline_frac_from_points`, `control_pts_for_line`, `member_frac_stats_series`),
`review/domain/plate_layout.py::wells_in_fill_order`, `services/slurm_ids.py::job_of`, four of `pipeline/`
(`czi_read.has_plane`, `czi_read._find_all`, `threshold_optimize._normal_cdf`, `nanowell_identity.read_montages`) and
about sixteen accessors in `widgets/`.

**Change.** For each name, confirm with `grep -rnw <name> .` that the only hit is its definition. Do not delete: a Qt
virtual method override (`mimeTypes`, `startDrag`, `hitButton`, `expandingDirections`,
`createMimeDataFromSelection`, `contextMenuEvent`, `dragLeaveEvent` and any other name Qt calls); a method reached by
a string (`getattr(obj, name)`, a signal connection by name, an entry in a registry table); anything listed in a
module's `__all__` that documentation names as public. Delete the rest, and any helper that then becomes unused.
Lower `RUNTIME_APP_LINE_BUDGET` in `tests/test_guardrails.py` to the new line count.

**Done when** `definitions_referenced_nowhere` counts only Qt overrides and string-reached names, each of which the
row's Evidence lists.

### D2 — definitions only tests reference

**Where.** 189 names that application code never uses but tests do. Two kinds: observation accessors on views (about
sixty in `review/features/tracking/*_view.py`, such as `id_texts` and `outline_ink_at`, and about twenty-five in
`widgets/`), and functions that only their own tests call (`pipeline/io.py::write_csvs_per_well`,
`pipeline/stardist.py::set_tile_px`, five in `review/domain/fold_change.py`, `datasets/demo_data/demo_data_compute.py::
prepare_cho`, and others).

**Ruling.** Recommended: keep an accessor on a view when a test uses it to assert what the view shows (that is how a
test asserts at the boundary); delete a function whose only callers are tests of that same function, together with
those tests; and for an alias kept for compatibility (`pipeline/flatfield.py::_normalize_flatfield` and the like),
point the test at the real name and delete the alias.

**Change.** Classify each name, apply the ruling, and write the kept accessors' count in the Evidence.

**Done when** every remaining name is a view accessor used by a test that asserts on what it returns.

### D3 — what D1 and D2 left without a user

**Where and change.** Delete each, with the tests that hold only it and the sentences that describe it:

1. `per_well_selection` on `FeatureDescriptor` (`review/core/feature_registry.py`), set by seven descriptors in
   `review/features/registry.py` and read by nothing. The comment at the top of `review/core/selection_controller.py`,
   and the ARCHITECTURE passages that name the flag or `_PER_WELL_TAB_NAMES`, describe a rule the application does not
   have; the plate's rule is `_WELL_EDITING_TAB_NAMES`.
2. `flow_break` and `FLOW_BREAK` (`widgets/flow_layout.py`, and the branch in `widgets/control_band_form.py`).
3. `ModeBar.setFillHeight` (`widgets/mode_bar.py`), with the comment in `allwell.py` and the ARCHITECTURE sentence
   about a mode bar that fills the header.
4. `place_from_pattern` (`pipeline/tile_grid.py`). ARCHITECTURE names it as how data with no record is placed; that is
   `scan_cells` in `pipeline/nanowell_pattern_record.py` and then `place_from_record`.
5. The Custom tile of `ColorSwatchRow` (`allow_custom`, `_on_picker_live`, `_on_picker_committed`), which only the
   file's own demonstration switches on.
6. `scratch_user_set` (`analyze/domain/form_shared.py`), written in `advanced_section.py`, `job_edit.py` and `pinfo.py`
   and read only by two test files.

**Also.** `tests/test_nanowell_rare_*`: the page's own panel draws the grey control band (gid `rare-exceed-band`) and
no test asserts it; add the assertion.

**Done when** `git grep` finds none of these names, and the scorecard's two counts of unused definitions have not risen.

Also: `CollapsibleSection.body` is defined twice in `widgets/collapsible_section.py` (lines 193 and 239 at
`a4446964e`); the second hides the first.

### H1 — history narration in comments and docstrings

**Where.** About 1,170 lines in application code match the scorecard's history pattern (`previously`, `used to`, `no
longer`, `formerly`, `originally`, `an earlier version`, `was changed to`, `the reported bug`, `for the record`,
`# was:`); `grep -rnE` with that pattern lists them. The pattern is a way to find passages, not the definition of one:
read the whole comment or docstring around each hit, and look in the same files for passages that narrate an incident
without those words ("The seventh way the brackets go missing…").

**Change.** Apply ruling 1 above to every passage, one package per commit. Also shorten a docstring that is more than
three times as long as its function's body to what a caller needs: what it does, its arguments where not obvious, what
it returns, and any constraint kept under ruling 1. Remove a comment that describes code no longer under it (for
example the comment in `review/core/centre_view.py` about a button that no longer exists, the orphaned comments in
`process_microscopy.py` about a moved constant and a removed alias, and the comment in
`review/features/registry.py::_features` that an inserted block split in two). Change no code in this row.

**Test.** `scripts/test.sh` with no arguments: some tests read docstrings and comments, and must still pass. If a test
asserts that a comment contains particular words, read what the test is for before changing either.

**Done when** `history_phrase_lines` is under 150, each remaining hit states a present-tense constraint, and
`comment_and_docstring_percent` has fallen.

### H2 — tracker, audit and rule references in code

**Where.** About 610 lines in application code name a tracker row ("tracker X35a-R1", "design tracker P24"), an audit
item ("audit E21"), a numbered incident, a phase of a past migration ("Phase 15"), or a section of `CLAUDE.md`. The
trackers they name are deleted when their work finishes, so the reference points at nothing.

**Change.** Remove the reference and keep, in the present tense, whatever the sentence says about the code. Where the
reference was the whole comment, delete the comment. Do the same for the migration notes in module docstrings (for
example `review/features/scatter/state.py`, `util/well_token.py`) and for the bookkeeping comments beside the budgets
in `tests/test_guardrails.py` (the long trailing comment on `APP_FIRST_FUNC_SLACK`).

**Done when** `tracker_tag_lines` is under 30 and each remaining hit is a false positive of the pattern, listed in the
Evidence.

### H3 — history phrasing in `ARCHITECTURE.md`

**Where.** `_Docs/Markdowns/ARCHITECTURE.md` says of itself that it is "never a changelog", and has 223 lines matching
`previously`, `used to`, `no longer`, `was changed`, `formerly` or `originally`.

**Change.** Rewrite each passage to state what is true now, under ruling 1: keep a constraint, drop the story. Do not
add or remove a section, and do not change a version reference (`tests/test_doc_version_sync.py` holds those).

**Done when** fewer than twenty such lines remain and each describes present behaviour (for example "the pipeline no
longer running" as a state, not as history).

Also: ARCHITECTURE.md line 4292 (at `a4446964e`) says that `barplot/renderer.py` draws the text shown with no dataset; it
is `barplot/controller.py`. Six more references were stale before the merge of `main`, `scatter/controller.on_scatter_click`
among them: resolve every `module.name` reference by script and correct those that resolve to nothing.

### H4 — figures in `CLAUDE.md` the repository no longer has

**Where.** `CLAUDE.md` §3 says `tests/` holds "~490 test files"; there are 2,283. §5 says `_Docs/Markdowns/` holds
"three permanent documents"; it holds sixteen files, thirteen of them trackers, eleven of which
`tests/test_trackers_state_their_cost.py` lists as predating its rule. §4's contract table says `widgets/` "carry no
app coupling" and gives a guard that checks imports only.

**Change.** Correct the test-file figure. For the trackers: list which of the thirteen have every row closed (read
each one's State column) and report them to the coordinator for deletion; delete none yourself. After C6, reword the
`widgets/` row to say what the guard checks.

**Done when** the figures match the repository and the list of closed trackers is in the Evidence.

### Z1 — measure again

**Change.** On the integration branch with every other row `done`, `declined` or `deferred`: run
`python scripts/audit_scorecard.py --compare <baseline.json>`, where the baseline file holds the JSON below. Add a
"Result" column to the scorecard table above. Then judge the seven dimensions again by the audit's method: for each
area (`pipeline` with `util` and `domain`; `services`, `analyze`, `datasets`; `review/features`; the rest of
`review`; `widgets`, `ui`, `core`, `startup`, `agent` and the entry points) read at least eight of the largest files
and three ordinary ones, and score architecture, implementation, readability, conciseness, reusability, modularity and
over-engineering from 1 to 5 with one sentence each. Report both tables to the user, before and after, with every
metric that did not reach its row's target named. The whole fast lane (`ALLWELL_FULL_LANE=1 scripts/test.sh`) runs once
here, before the pull request.

```json
{"broad_except_handlers": 961, "comment_and_docstring_percent": 21.2, "definitions_referenced_nowhere": 75,
 "definitions_referenced_only_by_tests": 189, "files_over_2000_lines": 19, "function_local_imports": 4509,
 "functions_at_complexity_40": 15, "functions_over_100_lines": 235, "functions_over_10_parameters": 133,
 "functions_over_complexity_40": 9, "getattr_with_default": 3041, "hasattr_calls": 259,
 "history_phrase_lines": 1171, "identical_function_bodies": 12, "renderer_ctx_references": 637,
 "state_py_function_lines": 1139, "tracker_tag_lines": 610, "transitional_bridge_lines": 61, "type_ignores": 73,
 "was_pass_tags": 135, "widget_lookups_by_string": 554}
```

**Done when** the user has both tables. The pull request that closes the last row deletes this tracker and says so in
its body; `scripts/audit_scorecard.py` stays.
