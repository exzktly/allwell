# Test suite reduction tracker

A remediation tracker (CLAUDE.md §5, §6.1) for reducing the size of the test
suite without reducing what it catches. It is live state, not a write-up: every
row changes in the same commit as the work it describes, and the file is deleted
by the pull request that closes its last row.

## The rule every removal follows

A test is removed or merged only with evidence that the defect it exists to
catch is still caught:

1. Name the defect the test exists to catch (its docstring usually says).
2. Make that defect in a `git worktree` of HEAD — a one-line mutation of the
   application code the test guards.
3. Show that the remaining suite still fails on it, with an `AssertionError`
   whose message names the problem, in a test that survives.

The mutation and the surviving test that caught it go in the row. A row whose
mutation no surviving test catches is `declined`: the test stays, or it is
merged into a test that then catches the mutation. "It looks redundant" is not
evidence, and unchanged coverage is necessary but not sufficient.

Steps that only move shared code (fixtures, helpers) change no assertion; their
evidence is the lane passing with the same collected test count.

## Baseline measurements

Measured on `e01b173` (the tip of `main` when the work started), in a container
with 4 CPUs. Each measurement names its method.

### Size

Method: `ast` and line classification over every `*.py` under `tests/`
(script kept in the session scratchpad, not committed). A line is classified as
blank, comment, docstring (the first-statement string of a module, class or
function), data (a list/dict/tuple/set literal spanning four or more lines, or a
string literal spanning three or more), import, or code — code split by the
top-level definition that holds it (a `test*` function or `Test*` class, a
`@pytest.fixture`, any other helper, or other module-level code). "Test defs"
counts `def test_*` functions, before parametrisation.

| | Files | Lines | Test defs |
|---|---:|---:|---:|
| All of `tests/` | 1,700 | 370,922 | 16,229 |
| Fast-lane rosters (not in a gated roster or the UI roster) | 1,275 | 267,716 | 12,142 |
| of which use a full-app fixture somewhere (slow-marked tests) | 177 | 37,766 | — |
| UI lane | 78 | 16,254 | 639 |
| Nanowell features | 147 | 35,922 | 1,790 |
| Nanowell end-to-end | 29 | 8,281 | 334 |
| Remote | 123 | 31,688 | 1,324 |
| Support modules (`tests/_*.py`, `conftest.py`, `tests/visual/`, …) | 48 | 11,061 | 0 |

Where the lines go, over all of `tests/`:

| Kind | Lines | Share |
|---|---:|---:|
| Code inside test functions / classes | 154,009 | 41.5% |
| Blank | 70,561 | 19.0% |
| Docstrings | 53,354 | 14.4% |
| Code inside helper functions / classes | 39,556 | 10.7% |
| Comments | 16,556 | 4.5% |
| Data literals | 15,457 | 4.2% |
| Imports | 11,192 | 3.0% |
| Code inside fixtures | 7,335 | 2.0% |
| Other module-level code | 2,902 | 0.8% |

The 50 largest files are listed in *Appendix A*.

### Duplication

Method: every function and method of four or more lines, docstrings stripped
and its own name erased, hashed by `ast.dump`. "Exact" keeps every name and
literal; "shape" replaces every constant with one placeholder, so two tests that
differ only in their literals share a shape. "Recoverable" is the lines of every
copy beyond the first. A second method hashes every window of five consecutive
statements in any block, to find repeated sequences inside otherwise different
functions (build a page, press a control, settle).

| What | Groups | Lines beyond the first copy |
|---|---:|---:|
| Helpers and fixtures with identical bodies, in two or more files | 85 | 953 |
| Helpers and fixtures identical up to literals, two or more files | 95 | 1,069 |
| Tests with identical bodies | 11 | 109 |
| Tests identical up to literals (parametrisation candidates) | 107 | 1,103 |
| Five-statement windows repeated anywhere | 1,125 | ~6,771 (overlapping, an upper bound) |
| Eight-statement windows repeated anywhere | 233 | ~1,368 |

Of the 11 identical test pairs, 7 are CZI/ND2 twins that test two separate
copies of application code; the other 4 pairs are within one file or test two
different entry points. This matches CLAUDE.md §2: identical tests are not
where the size is.

Boilerplate the harness already provides (method: `grep` over `tests/test_*.py`):

- 194 files set `os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")`, which
  `tests/conftest.py` sets at import, before any test module is collected.
- 132 files define their own `qapp` fixture returning
  `QApplication.instance() or QApplication([])`; pytest-qt (pinned in
  `tests/requirements-dev.txt`) provides a session-scoped `qapp` fixture.
- 2,686 `SimpleNamespace(` calls in 450 files — mostly hand-built `ctx` stubs.
  Only the identical ones are counted as recoverable above; the rest differ in
  the attributes each test needs.

### Per-site re-checks of whole-tree guards

Method: 109 test files read the whole tree (`python_sources`, `parsed_sources`,
`tests/_design_scan`). Per-site versions of their rules were searched for by
the rule's own vocabulary (`styleSheet() == ""`, sentence case, "▾" in a
button's text, `swallow`/`swallowed`). Matches: 4, 6, 5 and 9 files
respectively, most of them the guard itself, its bite test, or a test whose
subject is a different property of the same widget. This category is small;
each candidate is listed as a row below before anything is removed.

### Stale tests and dead patches

- `monkeypatch.setattr(..., raising=False)`: 181 sites in 87 files. Each target
  was resolved by importing it. 21 name an attribute that does not exist; 16 of
  those are legitimate (`sys.frozen`, `sys._MEIPASS`, Windows-only constants,
  a shadowed builtin `open`). Five are dead patches of seams that moved — each
  sits beside a second `setattr` patching the real seam, so the dead line does
  nothing: `tests/test_batch_export_axes_and_cells.py:467`,
  `tests/test_no_view_holds_the_plate.py:59` and `:260` (`_cell_rows.get_rows`),
  `tests/test_distribution_draws_a_stated_sample.py:91`
  (`data_loading.plot_replicate_sets`), and
  `tests/test_nanowell_count_takes_cellpose_thresholds.py:91` (to be checked).
- Skips: 95 `skip`/`skipif` sites, no `xfail`. Which of them skip in every lane
  run here is read from the baseline JUnit reports (below).

### Run time

Method: each lane run whole (`ALLWELL_FULL_LANE=1`), one at a time, with `--junitxml`; wall time from the shell.
"Before" is a worktree of `e01b173`, "after" a worktree of the branch with every test change in it. The fast lane
was run on the base a second time, straight after the branch's lanes, because the first base run overlapped the
measurement scripts; that second run is the fair comparison.

| Lane | Before: passed / skipped / failed | Before | After: passed / skipped / failed | After |
|---|---|---:|---|---:|
| Fast lane (`scripts/test.sh`, UI lane included) | 15,271 / 32 / 0 | 472 s first run, 379 s quiet re-run | 15,271 / 32 / 0 | 388 s |
| Nanowell end-to-end (`--nanowell`) | 420 / 3 / 0 | 648 s | 420 / 3 / 0 | 626 s |
| Nanowell features (`--nanowell-features`) | 2,343 / 7 / 0 | 562 s | 2,343 / 7 / 0 | 532 s |
| Remote (`--remote`) | 1,866 / 33 / 0 | 142 s | 1,866 / 33 / 0 | 134 s |
| Every page renders (`tests/test_every_page_renders.py -m ""`) | 73 / 0 / 0 | 960 s | 73 / 0 / 0 | 906 s |

Two more fast-lane pairs were run back to back, branch then base: 334 s against 309 s, then 310 s against
310 s with `--durations=0` (1,085 s of worker time against 1,091 s; the per-file differences are which file on a
worker pays its one-off parse). Each of those branch runs had one failure. The first was R1's liveness half
depending on worker order, since fixed. The second, `test_phone_windows.py::test_leaving_phone_layout_gives_the_window_its_desk_form_back`,
predates this branch: run as eight concurrent copies it fails 4 of 8 on `e01b173` and 6 of 8 on the branch, always
that test, and alone it passes on both — a timing flake under load, not fixed here.

Each figure is one run on a shared four-CPU container. The fast lane's 9 s (2%) difference is inside what two runs
of the same tree differ by here; the others moved by 4–6% in the other direction, which the changes cannot
explain either, so neither direction is claimed as an effect.

The slow lane's full-app files are
not in this baseline (about 440 tests, a file or two per process); they are
measured per file, before and after, for each file a step touches.

What the baseline skips, read from its JUnit reports:

- 37 tests across the remote, nanowell and fast lanes skip with "needs bash and
  rsync" / "no rsync on this machine": this container has no `rsync`. They run
  in CI, so evidence for any remote-side row comes from a CI run, not from here.
- 17 fast-lane skips are
  `test_every_band_spec_shows_its_state_in_the_phone_sheet.py`'s "no band
  control of this page is a spec the sheet builds again" (parametrised over
  pages; a premise skip, by design), 4 are `test_datasets_log_panel.py`'s
  "progress bar, not a dashboard", 6 are optional packages (torch, stardist,
  pptx), 1 is the root-ignores-permissions skip in `test_dir_scan.py`.
- **1 skips for ever:** `tests/test_theme_selectors.py::test_every_style_hook_resolves`
  calls `pytest.importorskip("theme")`. The module is `ui/theme.py` now, so the
  guard has measured nothing since the move. Pointed at `ui.theme` it fails
  with 86 style hooks (`#Name` selectors) that resolve to no rule. This is a
  dead guard, not a size question; it is row R1 below and needs a decision.

### Coverage

Method: each lane run whole with `ALLWELL_COVERAGE=1`, `--cov-branch` and its
own `COVERAGE_FILE`, in the same worktree; `coverage json -i` per lane and for
the union of the four. Branch coverage is off in `pyproject.toml`, so the runs
used a copy of it with `branch = true` (the fast lane's first attempt mixed
line-only and branch data and could not combine). The per-module baseline —
covered/total lines and branches, per lane and for the union, 1,084 modules —
is `baseline-per-module.csv` in the session scratchpad; it is regenerated from
`e01b173` by the same commands if the scratchpad is lost, and the final
comparison is made module by module against it.

| Lane | Modules | Lines covered | Branches covered |
|---|---:|---:|---:|
| Fast | 1,084 | 127,106 / 161,610 (78.6%) | 30,851 / 47,966 (64.3%) |
| Nanowell end-to-end | 1,019 | 41,943 / 156,062 (26.9%) | 3,751 / 46,758 (8.0%) |
| Nanowell features | 1,071 | 83,356 / 160,258 (52.0%) | 15,678 / 47,528 (33.0%) |
| Remote | 1,019 | 47,749 / 156,062 (30.6%) | 5,211 / 46,758 (11.1%) |
| Union of the four | 1,084 | 142,617 / 161,610 (88.2%) | 37,508 / 47,966 (78.2%) |

The slow lane (full-app files) and the every-page render test are not in
these figures. Under coverage the fast lane had three failures, all in
`tests/test_the_lanes_combine.py`, which runs `coverage combine` in a
subprocess: the branch-on config reached it through `COVERAGE_RCFILE`. All
three pass in the plain baseline run.

**After**, measured the same way on the branch (every row through 2b and 4, before R1 and R2 — R1 adds a guard and
R2 one test of app code, neither of which can lower a module's coverage):

| Lane | Lines covered, before → after | Branches covered, before → after |
|---|---|---|
| Fast | 127,106 → 127,119 | 30,851 → 30,862 |
| Nanowell end-to-end | 41,943 → 41,943 | 3,751 → 3,751 |
| Nanowell features | 83,356 → 83,357 | 15,678 → 15,679 |
| Remote | 47,749 → 47,749 | 5,211 → 5,210 |
| Union of the four | 142,617 → 142,624 | 37,508 → 37,513 |

Module by module, three are lower after, each by lines no test asserts and each traced:

- `services/remote_fetch.py`, one branch (1321 → exit of `_sidecar_loop`'s `while`): the polling thread leaves its
  loop by its condition or by its `return`, whichever the stop event's timing makes it; a timing branch.
- `review/features/stats/group_card_view.py`, lines 64–65 (`changeEvent` on a font or style change): run alone, the
  ten test files that mention the card leave both lines uncovered on the base and on the branch alike (92.1% each).
  They were reached in the base's lane by some other file restyling the application while a card was alive on the
  same worker.
- `review/persistence/view_state.py`, lines 615–617 (the `except` after `_sync_widgets_to_state`): reached in the
  base's lane by `test_saved_plots_restore_navigation.py` — unchanged by this branch — whose `SimpleNamespace` ctx
  has no `.widgets`, which raises into that `except` only when an earlier file on the same worker has registered a
  fold-change scope. Run alone that file covers the module identically on both trees (28.3%).

The other side of the same effect raised coverage in the modules that went up. Which files share a worker changed
because 271 files changed size; no line lost was asserted by any test.


## Plan

Proposed, and awaiting the go-ahead. The estimates are lines removed net of
anything added (a shared helper, a parametrisation table), made from the
duplication measurements above; each step's real figure replaces its estimate
in its rows.

| Step | What | Estimated net lines | How it is proven |
|---|---|---:|---|
| 1a | Delete the `os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")` lines `tests/conftest.py` already runs before collection (194 files), and the `import os` each leaves unused | ~350 | Lane passes, same collected count; ruff F401 |
| 1b | Delete the 132 file-local `qapp` fixtures that duplicate pytest-qt's session `qapp` (same object: one `QApplication` per process; pytest-qt only adds an application name, which no app or test code reads) | ~650 | Same |
| 1c | Move the 85 groups of identical helpers/fixtures (the five-file `_mk_ctx`, the seven-file Analyze `tab`, the remote `plate`/`host`/`_fresh_registry`, `_point_at`, `_close_figures`, `_settle`, …) into `tests/` support modules | ~650 | Same |
| 2a | Parametrise the 107 groups of tests identical up to literals, outside `test_guards_bite.py` | ~450 | Same count of test *ids* (parametrised); each case keeps its reason as an id |
| 2b | CZI and ND2 importers: one parametrised test over both copies of the app code where their tests match after renaming (≈ half of 2,828 lines), keeping both copies covered | ~700–1,000 | Mutation in each copy, caught by the merged test's case for it |
| 3 | Per-site re-checks of whole-tree guards (`test_job_queue_view.py:165`, `test_variables_tab.py:1684`, `test_remote_dialogs_follow_the_design_language.py:96`, …) | ~30 | Mutation per row (the rule's §) |
| 4 | Dead patches of moved seams (four `raising=False` lines) | ~4 | Lane passes; the real seam's patch is beside each |
| 5 | Docstrings that repeat another file's explanation (16 verbatim repeats; paraphrases found by reading) | ~100–300 | No assertion changes |

**Total: roughly 3,000–3,500 lines, about 1% of the suite.** That is the
honest ceiling of removing repetition: what makes the suite large is 16,229
distinct test functions, 70,561 blank lines and 53,354 lines of docstring,
not copies. Reducing it substantially would mean removing tests that each
check something different, which the rule above allows only when a mutation
shows another test catches the same defect — a per-test mutation sweep, far
costlier than these steps and best piloted on one large file first.

Decisions needed before cutting:

- **R1.** `test_theme_selectors.py::test_every_style_hook_resolves` skips for
  ever (`importorskip("theme")`) and would fail on 86 hooks if pointed at
  `ui.theme`. Fixing the import makes the suite red until those 86 are styled,
  rolled into `UNSTYLED_NAMES` with reasons, or deleted; that is application
  work outside this task.

## Rows

Lines are net lines removed from `tests/` (`git diff --numstat`, deletions
minus insertions, over the row's commit). Tests are test ids removed or merged
(a parametrised case counts as one id). Mutations are the mutations made and
caught for the row; steps that change no assertion carry none and are proven by
every lane collecting the same test ids as before (`ids-base` against
`ids-head`, `scripts/test.sh [lane] --collect-only -q`, whole lanes).

| # | Step | Item | Files | Lines | Tests | Mutations | State | Evidence |
|---|---|---|---:|---:|---:|---:|---|---|
| R1 | — | `test_theme_selectors.py::test_every_style_hook_resolves` skipped on every run (`importorskip("theme")` after `theme` moved to `ui/theme.py`). Decided: revive it with a roster. It imports `ui.theme`, and first imports every module that registers rules with `register_pane_sheet` (found by scanning the tree), because a pane adds its rules only when imported and the app imports them all; without that, the result depended on what earlier files on the same worker had loaded, and a full lane failed the liveness half while a solo run passed. With every pane's rules in, 57 hooks are unresolved (29 of the first count of 86 were the guard's own incomplete sheet); they are `UNRESOLVED_WHEN_REVIVED`, and `test_the_unresolved_roster_only_shrinks` fails on a row that no longer describes one. The roster is most of this row's added lines | 1 | -99 | 0 | 1 | done | Mutation: `setObjectName("BandTabSources")` → `("ZzNoRuleProbe")` in `review/core/band_fixed_actions.py` fails both — the new hook by name (`AssertionError` listing `#ZzNoRuleProbe`) and the stale row (`#BandTabSources`); after the fix, the guard passes alone and run after files that import the three panes in one process (22 passed), and the same mutation still fails both halves |
| 1a | 1 | `os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")` / `("MPLBACKEND", "Agg")` in test files: `tests/conftest.py` sets both at import, before any test module is collected. Removed with the `import os` each left unused and any comment that only explained the line. The five test files with a `__main__` block keep theirs | 194 | 446 | 0 | 0 | done | Every lane collects the same ids (15,301 / 421 / 2,348 / 1,897); ruff clean |
| 1b | 1 | File-local `qapp` fixtures returning `QApplication.instance() or QApplication([])` (126 files): pytest-qt's session `qapp` returns the same object, since a process holds one `QApplication`; its one addition, an application name, is read by no app or test code. Five test files imported `qapp` from another test file and now take pytest-qt's. Removed with the imports left unused. The two `qapp` fixtures that install the theme's style sheet stay | 131 | 811 | 0 | 0 | done | Every lane collects the same ids — after the first attempt failed to: its id check had hidden four collection errors (the cross-file imports), which is why the check now fails on a collection error. The 131 changed files run green: 1,940 passed, 4 skipped |
| 1c | 1 | Helpers and fixtures with the same body in two or more files, moved to one support module each and imported: the Analyze `tab` (11 files; the four `*_controls_are_specs` copies passed `parent=None`, the constructor's default, and imported before patching, which runs before construction either way) → `tests/_analyze_tab.py`; the remote `host` (7; four copies imported `RemoteHost` inside the fixture), `plate` with `WELLS` (5), the autouse `_fresh_registry` (3) and `_pipeline_runner` (2) → `tests/_remote_run_fixtures.py`; the Properties sidebar's `_mk_ctx` (5) and `_stub_app` (2) → `tests/_properties_access.py`; the size-class `shell` (2; dropped a `pytest.importorskip("PySide6")` the module it imports from cannot run without) → `tests/_minimal_shell.py`; the per-theme `sheet` (3) → `tests/_theme_sheets.py`. Every other copy was identical once its docstring was set aside. Groups saving under about eight lines were left where they are | 38 | 349 | 0 | 0 | done | Every lane collects the same ids; the 32 changed test files pass (584 passed); `--setup-plan` shows the imported autouse `_fresh_registry` set up and torn down around each test of the modules that import it |
| 2a-1 | 2 | Tests identical but for their literals, made one parametrised test each with every case's reason kept as a comment and its old name as the id: `test_bootstrap_lib_key.py` (`_load_existing_key`, 4 cases), `test_remote_runner.py` (the four rsync version probes), `test_remote_config.py` (3 refused configs, 2 bandwidth rewrites), `test_ssh_key_setup.py` (2 ssh-keygen outcomes), `test_frame_load_fov_fallback.py` (4 match tiers), `test_cell_browser_sort.py` (3 single-key sorts), `test_time_rescale_axis.py` (3 factors), `test_schema_and_gating_domains.py` (3 inferred schemas). Every assertion is the original's, on the original's values | 8 | 129 | 0 | 0 | done | Every lane collects the same number of tests from every file; the 8 files pass |
| R2 | — | `test_smfish_threshold_channel_preselect.py` (7 tests, a reported bug: the threshold box showed the 1500 default on reopen) tested `_resolve_preferred_channel_idx`, a copy of the preselect logic written in the test file, and never called the app. Decided: replace it. Deleted, and `test_smfish_controls_are_specs.py::test_reopening_lands_on_the_channel_whose_threshold_was_applied` drives the real `smfish_sync_from_app` through the real page, with the sidecar listing a second channel ahead of the applied one and the applied one in mixed case | 2 | 74 | 7 | 2 | done | Before: deleting `preferred_idx = i` in `smfish_sync_from_app` left every fast-lane file that mentions smFISH green (111 files, 1,338 tests). After, the new test fails on it (`AssertionError: reopened on 'gfp', not the channel the threshold was applied to`), and on matching case-sensitively (`.strip().lower()` → `.strip()`) |
| 3 | 3 | Per-site re-checks of whole-tree guards. The three found (`test_job_queue_view.py:165`, `test_variables_tab.py:1684`, `test_remote_dialogs_follow_the_design_language.py:96`) are each one assertion inside a test whose subject is something else, so removing them saves about four lines; the second pins a reported bug, and `test_no_style_sheet_outside_the_theme.py` counts call sites per file against a roster, so a file holding roster entries can gain a sheet set through a site the roster already excuses | 0 | 0 | 0 | 0 | declined | Measured, not worth the mutation runs: four lines at most, and the runtime checks see sheets the static guard does not attribute |
| 4 | 4 | Dead patches of moved seams: `monkeypatch.setattr(cr, "get_rows", …, raising=False)` in `test_batch_export_axes_and_cells.py` and twice in `test_no_view_holds_the_plate.py`, and `setattr(dl, "plot_replicate_sets", …, raising=False)` in `test_distribution_draws_a_stated_sample.py`. Neither module has the attribute, so each line created a name nothing reads: `_cell_rows` imports `get_rows` from `review.data.data_loading` at call time, and `plot_replicate_sets` is read from `review.domain.plot_members`, which the line beside each one patches | 3 | 4 | 0 | 0 | done | The three files pass (63 tests); importing each module shows the attribute absent, and a grep shows no code reads it there |
| 2b | 2 | The CZI and ND2 converters' twin tests: ten page tests, the page's `controller` fixture and `_settle` / `_all_scans_delivered` / `_set_source` / `_browse` (identical once the converter's name is replaced) → `tests/_packed_import_page.py`; six compute tests → `tests/_packed_import_compute.py`. Each converter's file imports them and defines an `importer` or `compute` fixture, so every case still runs against each copy of the app code under its old test id. Re-measured before cutting: 218 lines of the 2,828 are identical after renaming, not the half the plan assumed, which is why this row's figure is far below the plan's estimate | 6 | 149 | 0 | 4 | done | Same ids in all four files; 166 tests pass. Mutations, one per copy, each caught by the shared case in that copy's file: `kind="czi_import"` → `"czi_importx"` in `datasets/czi_import/controller.py` fails `test_czi_import_page.py::test_queueing_sends_this_tool_s_own_kind`; the same in `datasets/nd2_import/controller.py` fails the ND2 file's; adding `"workers"` to `_MAPPING_FIELDS` in each compute module fails that file's `test_the_worker_count_is_not_part_of_the_mapping` (and `test_every_declared_mapping_field_alone_declines_the_resume[workers]`) |
| 5 | 5 | Docstrings repeating another file's explanation. Re-measured: of 18 paragraphs over 120 characters repeated verbatim across files, 13 were in the CZI/ND2 twins and went with row 2b, two in helpers row 1c moved; the rest (four, about ten lines) are one-line explanations beside a helper each file keeps | 0 | 0 | 0 | 0 | declined | Measured, about ten lines; replacing each with a pointer saves nothing a reader keeps |

## Counts

Derived from the rows above by summing their columns, never typed by hand.

- Rows: 10 (2 declined, 8 done)
- Files touched (summed per row; a file touched by two rows counts twice): 383
- Net lines removed: 1,863
- Test ids removed or merged: 7
- Mutations checked: 7

## Phase 3: the mutation sample

Thirty mutations in the application modules whose tests this branch changed, each run against the same test files
before (a worktree of `e01b173`) and after (the branch with rows 1a–2b and 4): the test files whose text matches the
module's name or the mutated function's, chosen once on the base tree, run through `scripts/test.sh` (slow-marked
tests left out, as the lane does). "Failing" counts failed and errored tests. Before and after fail the **same
tests** on every mutation: the only difference in any set of failing ids is a parametrised test's new id standing,
one for one, for the test it replaced. 25 of 30 are caught both before and after; the 5 that survive
survived before as well — gaps in the suite as it was, listed here and not acted on.

| # | Module | Mutation | Test files | Failing before | Failing after | Verdict |
|---|---|---|---:|---:|---:|---|
| M01 | `services/remote_transport.py` | `return _rsync_version() >= (3, 1)` → `return _rsync_version() >= (2, 0)` | 1 | 2 | 2 | caught by both |
| M02 | `services/remote_transport.py` | `return _rsync_version() >= (3, 0)` → `return _rsync_version() >= (2, 0)` | 1 | 2 | 2 | caught by both |
| M03 | `services/remote_bootstrap.py` | `return host.ssh_key_path if host is not None else ""` → `return ""` | 2 | 2 | 2 | caught by both |
| M04 | `services/ssh_key_setup.py` | `return result.returncode != 0` → `return result.returncode == 0` | 2 | 2 | 2 | caught by both |
| M05 | `services/remote_config.py` | `new_line = f"measured_bandwidth_mbps = {mbps:.2f}"` → `new_line = f"measured_bandwidth_mbps = {mbps + 1:.2f}"` | 2 | 4 | 4 | caught by both |
| M06 | `services/remote_config.py` | `if not isinstance(alias, str) or not alias.strip():` → `if not isinstance(alias, str):` | 40 | 0 | 0 | survives both |
| M07 | `services/remote_config.py` | `drive = match.group(1).lower()` → `drive = match.group(1)` | 2 | 1 | 1 | caught by both |
| M08 | `review/data/frame_load.py` | `return exact, "exact"` → `return exact, "normalized"` | 3 | 1 | 1 | caught by both |
| M09 | `review/data/frame_load.py` | `if not str(fov or "").strip() and len({cf for cf, _, _ in hits}) > 1:` → `if not str(fov or "").strip() and len({cf for cf, _, _ in hits}) > 5:` | 3 | 3 | 3 | caught by both |
| M10 | `review/domain/time_rescale.py` | `return factor_on or offset_on` → `return offset_on` | 14 | 25 | 25 | caught by both |
| M11 | `review/features/image_browser/cell_browser/collect.py` | `present.sort(key=lambda i: vals[i], reverse=not sk.ascending)` → `present.sort(key=lambda i: vals[i], reverse=sk.ascending)` | 8 | 5 | 5 | caught by both |
| M12 | `review/features/image_browser/cell_browser/collect.py` | `present.sort(key=lambda i: _natural_key(vals[i]), reverse=not sk.as…` → `present.sort(key=lambda i: _natural_key(vals[i]), reverse=sk.ascend…` | 8 | 0 | 0 | survives both |
| M13 | `datasets/czi_import/controller.py` | `kind="czi_import",` → `kind="czi_importx",` | 34 | 1 | 1 | caught by both |
| M14 | `datasets/nd2_import/controller.py` | `kind="nd2_import",` → `kind="nd2_importx",` | 20 | 1 | 1 | caught by both |
| M15 | `datasets/czi_import/czi_import_compute.py` | `_MAPPING_FIELDS = ("well_source",` → `_MAPPING_FIELDS = ("workers", "well_source",` | 34 | 3 | 3 | caught by both |
| M16 | `datasets/nd2_import/nd2_import_compute.py` | `_MAPPING_FIELDS = ("well_source",` → `_MAPPING_FIELDS = ("workers", "well_source",` | 20 | 3 | 3 | caught by both |
| M17 | `datasets/core/convert_marker.py` | `if (root / "out" / "pipeline_info.json").exists():` → `if False:` | 42 | 3 | 3 | caught by both |
| M18 | `datasets/nd2_import/nd2_import_compute.py` | `return src.parent / strip_nd2_suffix(src.name)` → `return src.parent / src.name` | 20 | 2 | 2 | caught by both |
| M19 | `datasets/czi_import/czi_import_compute.py` | `return Path(name).stem or name` → `return name` | 34 | 0 | 0 | survives both |
| M20 | `services/remote_hold.py` | `return list(_NODES.values())` → `return []` | 33 | 50 | 50 | caught by both |
| M21 | `review/domain/size_classes.py` | `return f if math.isfinite(f) and f > 0 else None` → `return f if math.isfinite(f) and f >= 0 else None` | 8 | 0 | 0 | survives both |
| M22 | `util/schema_infer.py` | `if fov_i is None and tp_i is not None:` → `if fov_i is None and tp_i is None:` | 4 | 4 | 4 | caught by both |
| M23 | `review/features/export/_pref_controls.py` | `self.sidebar._autoscale_axes()` → `pass` | 8 | 5 | 5 | caught by both |
| M24 | `ui/buttons.py` | `sel = "QPushButton[variant=\"{k}\"], QToolButton[variant=\"{k}\"]"` → `sel = "QPushButton[variantx=\"{k}\"], QToolButton[variantx=\"{k}\"]"` | 122 | 8 | 8 | caught by both |
| M25 | `review/data/data_loading.py` | `rep_sets = list(plot_replicate_sets(ctx))` → `rep_sets = list(plot_replicate_sets(ctx))[:1]` | 16 | 20 | 20 | caught by both |
| M26 | `review/domain/time_rescale.py` | `offset_on = not math.isclose(rs.offset, DEFAULT_OFFSET,` → `offset_on = False and not math.isclose(rs.offset, DEFAULT_OFFSET,` | 14 | 5 | 5 | caught by both |
| M27 | `services/remote_config.py` | `raise ValueError("'ssh_alias' is required and must be a non-empty s…` → `return RemoteHost(name=name, ssh_alias="")` | 40 | 1 | 1 | caught by both |
| M28 | `review/features/image_browser/cell_browser/collect.py` | `present.sort(key=lambda i: parse_rc(str(vals[i])), reverse=not sk.a…` → `present.sort(key=lambda i: parse_rc(str(vals[i])), reverse=sk.ascen…` | 8 | 1 | 1 | caught by both |
| M29 | `services/remote_hold.py` | `return node` → `return None` | 33 | 80 | 80 | caught by both |
| M30 | `util/schema_infer.py` | `if len(set(col)) < 2:` → `if len(set(col)) < 1:` | 4 | 0 | 0 | survives both |

## Appendix A: the 50 largest test files

| Lines | Test defs | Lane | File |
|---:|---:|---|---|
| 6,637 | 292 | fast | `tests/test_guards_bite.py` |
| 3,491 | 134 | fast | `tests/test_remote_runner.py` |
| 2,479 | 96 | UI | `tests/test_phone_layout.py` |
| 2,241 | 93 | fast | `tests/test_response_tab.py` |
| 1,791 | 104 | fast | `tests/test_variables_tab.py` |
| 1,766 | 30 | fast | `tests/test_reuse_is_keyed_completely.py` |
| 1,764 | 60 | fast | `tests/test_saved_plots_pptx_export.py` |
| 1,646 | 63 | fast | `tests/test_ome_import_page.py` |
| 1,527 | 72 | fast | `tests/test_colour_and_split_by_variable.py` |
| 1,454 | 77 | nanowell features | `tests/test_nanowell_rare_responders.py` |
| 1,440 | 76 | fast | `tests/test_response_collect.py` |
| 1,297 | 53 | nanowell features | `tests/test_nanowell_identity_view.py` |
| 1,248 | 0 | support | `tests/conftest.py` |
| 1,127 | 46 | fast | `tests/test_czi_import_page.py` |
| 1,122 | 34 | fast | `tests/test_batch_export_destinations.py` |
| 1,084 | 42 | remote | `tests/test_batch_driver.py` |
| 1,010 | 40 | fast | `tests/test_nd2_import_page.py` |
| 1,009 | 60 | fast | `tests/test_ome_import_compute.py` |
| 1,005 | 52 | fast | `tests/test_ome_explode.py` |
| 988 | 28 | fast | `tests/test_csv_batch_export_eval.py` |
| 955 | 56 | fast | `tests/test_playground_frame_source.py` |
| 954 | 51 | fast | `tests/test_czi_set.py` |
| 930 | 59 | remote | `tests/test_remote_storage_liveness.py` |
| 921 | 11 | UI | `tests/test_phone_layout_app.py` |
| 904 | 0 | support | `tests/_standin_remote.py` |
| 902 | 33 | fast | `tests/test_playground.py` |
| 898 | 0 | support | `tests/_spec_pages.py` |
| 888 | 56 | fast | `tests/test_focus_gate.py` |
| 883 | 65 | fast | `tests/test_sample_variables.py` |
| 875 | 37 | fast | `tests/test_home_empty_state.py` |
| 874 | 32 | fast | `tests/test_home_page.py` |
| 873 | 37 | fast | `tests/test_analyze_background_map.py` |
| 870 | 2 | fast | `tests/test_ctx_app_burndown.py` |
| 868 | 41 | nanowell features | `tests/test_nanowell_composite_render.py` |
| 857 | 34 | fast | `tests/test_validate_compute.py` |
| 856 | 28 | fast | `tests/test_image_table_frames_export.py` |
| 847 | 36 | fast | `tests/test_batch_export_axes_and_cells.py` |
| 841 | 38 | nanowell e2e | `tests/test_nanowell_run.py` |
| 838 | 33 | fast | `tests/test_state_lifecycle.py` |
| 835 | 51 | fast | `tests/test_concatenate_compute.py` |
| 830 | 37 | fast | `tests/test_scatter_density_gating.py` |
| 825 | 32 | nanowell e2e | `tests/test_nanowell_cli.py` |
| 820 | 30 | remote | `tests/test_a_batched_restart_reuses_the_remote.py` |
| 816 | 0 | support | `tests/visual/render_views.py` |
| 805 | 39 | fast | `tests/test_concatenate_in_place.py` |
| 803 | 28 | remote | `tests/test_remote_dialog_defects.py` |
| 801 | 43 | nanowell features | `tests/test_nanowell_final_pass.py` |
| 799 | 18 | fast | `tests/test_cell_export_round_trip.py` |
| 773 | 37 | fast | `tests/test_barplot_collect.py` |
| 764 | 49 | fast | `tests/test_group_names_from_variables.py` |
