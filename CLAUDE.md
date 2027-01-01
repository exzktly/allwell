# CLAUDE.md — working notes for AI assistants

All-Well is a PySide6 desktop app for fluorescence-microscopy quantification: an
**Analyze** pane that runs a segmentation/quantification pipeline over a plate of
raw images, and a **Review** pane that explores the CSVs it produced. Both live
in one window; a dataset folder is the unit of work that flows between them.

**`_Docs/Markdowns/ARCHITECTURE.md` is the canonical map of this codebase**
(~31,300 lines, kept current). Read the section that covers what you're touching
before you change it — this file is the short operational layer on top, not a
replacement. `_Docs/Markdowns/README_WellViewer.md` is the user-facing manual.

## 0. Reply style

Chat replies follow the output style configured in `.claude/settings.json`
(`"outputStyle": "Concise"`) — lead with the result, skip preamble and closing
recaps, and keep the answer as short as it can be without losing anything.

**Never sacrifice precision for brevity.** Keep every technical specific: file
paths, line numbers, symbol names, exact numbers, error text, the failing case.
Brevity cuts *connective tissue*, not *content*. If a fact is load-bearing, say
it — long. Bad news, caveats, and "this could be wrong" always survive the
compression; a hedge dropped to save four tokens is a lie by omission.

**Applies to chat only — never plan docs, never anything written to disk or
GitHub.** Full normal prose, unabbreviated, for: the plan-mode plan file,
`_Docs/Markdowns/*`, code comments and docstrings, commit messages, PR titles
and bodies, review comments. Those are read by humans (or future you) who
lack this file's context, sometimes years later — do not compress them.

---

## 1. Commands

```bash
scripts/preflight.sh                           # lint + fast lane + tree check, before pushing
python allwell.py [--data_dir <folder>]        # run the app from source
ALLWELL_PROFILE=thin python allwell.py         # run a feature subset (profiles/*.toml)
python process_microscopy.py --input_dir … --output_dir …   # pipeline only, no GUI deps

ruff check .                                   # lint — CI pins ruff==0.15.8, config in pyproject.toml
scripts/test.sh                                # THE test command — CI runs this same script
scripts/test.sh --nanowell                     # the nanowell end-to-end lane (gated)
scripts/test.sh --nanowell-features            # the other nanowell tests (gated)
scripts/test.sh --remote                       # the remote / HPC tests (gated)
scripts/test.sh --public-data                  # the tests on the public datasets — the Z-stack work's and the sample datasets' (gated;
                                               # downloads ~612 MB into ~/.cache/allwell-zstack-data once)
scripts/test.sh --gl                           # the 3-D view on real OpenGL (Mesa llvmpipe under Xvfb): needs
                                               # tests/requirements-gl.txt and Xvfb; skips without them, except
                                               # under ALLWELL_GL_REQUIRED=1, which CI sets
python scripts/fetch_public_data.py [cho|tubhiswt|bbbc050|bbbc050-gt|hela|gowt1|all] [--check]   # fetch and verify those datasets (--check: download nothing)
ALLWELL_AGENT_PYTHON=<agent env>/bin/python scripts/test.sh tests/test_agent_workflow.py   # an agent's whole session,
                                               # CZI files to PDF (about 2.5 min; skips without that Python, §6c)
python scripts/lane_needed.py <gate>           # nanowell-e2e | nanowell-features | remote | public-data: which of its test files
                                               # this branch reaches, and why (exit 0 = run, 3 = nothing reached,
                                               # anything else = could not decide: callers run it whole)
python scripts/lane_plan.py                    # the same for every gate at once, from one stored plan
python scripts/change_scope.py                 # version-only / docs-only / code: what the fast lane runs
python scripts/lane_status.py [--lane fast]    # how the newest run is doing: RUNNING / HUNG / KILLED BY RESTART /
                                               # DIED / DONE, failures named (every run is recorded as it goes)
python scripts/diff_mutants.py [paths …]       # break each statement this branch adds, one at a time, and name the ones
                                               # no fast-lane test notices (exit 1: some survived). Before a row is reported
scripts/backup_loop.sh [--once|--status]        # push unfinished agent work to wip/ branches every ten minutes (§6); the
                                               # session-start hook starts it, so --status is all a check-in needs
python scripts/fleet_status.py                 # the whole status table (§6.3 item 9): worktrees, each lane's newest
                                               # run, the test gate, disk, the backup loop. A check-in is this one command
python scripts/lane_status.py --watch --lane fast [--lane remote …]   # follow runs until they end — under the
                                               # Monitor tool, in a cloud session, so the session stays active
ALLWELL_RESUME=1 scripts/test.sh [--lane]      # finish a run that did not: only what no run at this commit settled
ALLWELL_FULL_LANE=1 scripts/test.sh            # the whole fast lane, whatever the change
scripts/test.sh --ui                           # only the GUI layout / appearance tests
scripts/test.sh --no-ui                        # the fast lane as CI runs it (UI tests left out)
scripts/test.sh tests/test_app_smoke.py -m ""  # full-app tests: one or two files at a time

scripts/build_executable.sh --clean            # macOS .app (always pass --clean)
ALLWELL_PROFILE=<name> scripts/build_executable.sh   # feature-subset binary
```

On Claude Code on the web, `.claude/hooks/session-start.sh` has already installed
the test deps and the Qt system libraries (`libegl1` and friends — Qt needs
GL/EGL even under the offscreen QPA), into a Python 3.11 (or 3.12) venv at
`~/.allwell-test-venv` that it puts first on the session's PATH, so `ruff check .`
and `scripts/test.sh` work from the first turn. If they do not — `No module named
pytest` — the hook failed: read its error in `/tmp/claude-code.log`
(`SessionStart`), since a failing hook does not stop the session. It does **not** install TF/StarDist/Torch/Cellpose; the
`slow` segmentation tests still need those by hand. See ARCHITECTURE.md §10.6.

Test deps: `pip install -r tests/requirements-dev.txt` — pinned to the app's
runtime stack (numpy 1.24, pandas 2.2, PySide6 6.7.3) and deliberately without
TF/Torch/StarDist, so the `importorskip` tests for those **skip** in CI. Keep
the pins: as lower bounds, CI resolved numpy 2.x / pandas 3.x against an app
that ships numpy 1.24. pytest config lives in `pyproject.toml`, not
`tests/pytest.ini` — a config under `tests/` loads for `pytest tests/` but not
for a bare `python -m pytest`.

## 2. Running tests — read this before typing `pytest`

The suite has three lanes and **running the wrong one hangs the run and OOM-kills
the container**:

- **Fast lane** (~11,850 tests locally, ~11,230 in CI): `scripts/test.sh`.
  Pure-logic, guardrail, and per-feature tests. CI invokes this same script, so
  local and CI runs cannot drift in flags or config — don't hand-roll a `pytest`
  command.
- **Gated lanes** — five rosters in `tests/_lanes.py`, each its own lane, each
  run only when the change can reach it:
  - **Nanowell end-to-end** (~490 tests, `--nanowell`): the files that render
    synthetic tiles and run the real detection (`NANOWELL_E2E_FILES`, each with
    its cost; ~1,900 s of work). Distributed by test (`--dist load`), because
    one file is ~270 s. A new test that renders tiles and detects joins it, and
    one whose detections are only the setup for what it checks imports
    `located_once` from `tests/_located_once.py`, which reuses a detection of
    the same input.
  - **Nanowell features** (~2,780 tests, `--nanowell-features`): every other
    nanowell test — form, page, playground search, Review's nanowell data. About
    1,770 s of work.
  - **Remote / HPC** (~800 tests, `--remote`): ssh, rsync, the remote runner,
    batches, Slurm, bootstrap, the Remotes dialogs (~100 s).
  - **Public data** (`--public-data`, roster `PUBLIC_DATA_FILES`): the Z-stack
    work's tests and the sample datasets' on six public archives (CHO and tubhiswt for the Z-stack work: shape checks and the best-focus score on CHO; CHO, the 2-D HeLa and GOWT1 time-lapses, and BBBC050's mouse embryos with its ground truth for the in-app samples). They are fetched by
    `scripts/fetch_public_data.py` into `$ALLWELL_PUBLIC_DATA_DIR` (default
    `~/.cache/allwell-zstack-data`), checked against a recorded size and SHA-256,
    and never committed. A fetch the network refuses **skips** the test with the
    reason; `ALLWELL_PUBLIC_DATA_REQUIRED=1`, which CI sets, makes it a failure.
    ARCHITECTURE.md §10.9.

  - **GL** (~7 tests, `--gl`, roster `GL_FILES`): the 3-D view window on a real
    OpenGL context, Mesa's llvmpipe on an Xvfb display per child pytest. Its
    triggers in `tests/_lanes.py::GATES["gl"]` name the `view_3d` package and
    `_side_views_page.py` outright, because the registry reaches them by string
    and the import graph cannot see that
    (`tests/test_gl_lane_triggers_cover_the_3d_view.py` holds it).

  Each lane has its own gate, and on a branch it runs **only the test files the
  change can reach** — `scripts/test.sh --nanowell` / `--nanowell-features` /
  `--remote` ask `scripts/lane_needed.py nanowell-e2e|nanowell-features|remote`
  and hand pytest the files as one list (`-p tests._lane_files --lane-files=…`;
  named as arguments, pytest re-collects `tests/` once per file, which pushed
  CI's fast lane past its cap), or skip the lane when nothing is reached. A file is
  reached when it changed, when it names a changed file by path
  (`process_microscopy.py`, which the stand-in cluster runs;
  `requirements-remote.txt`), or when a changed definition reaches it through
  the names each importer actually takes (`from m import f`, `m.f`), test
  helpers such as `tests/_fake_remote.py` included. The **whole lane** runs when
  the change touches what every test in it receives: a harness file
  (`scripts/test.sh`, `tests/requirements-dev.txt`), the lane's own job in
  `ci.yml`, what that workflow sets for every job or its `plan` job (another
  lane's job, a job that runs no lane and a comment reach nothing), the lane's own
  triggers in `tests/_lanes.py`, `pyproject.toml`'s `[tool.pytest]`, a hook or
  autouse fixture changed in `tests/conftest.py`, or a diff it cannot compute.
  **An application module those autouse fixtures use runs the lanes whole only
  for the names they call**, which `tests/_lanes.py::AUTOUSE_SEAMS` lists:
  `ui/theme.py`'s `touch_unit`, `set_touch_unit`, `refresh_legacy_palette` and
  the `Colors` class (not a colour token), `core/phone_layout.py`'s `is_on` and
  `_state`. Any other change to those modules, style sheets and tokens
  included, selects per file like a change anywhere, and so does everything
  under a name a fixture only replaces with a stand-in
  (`core.app_settings.app_settings`, `services.run_journal.index_path`,
  `widgets.menu_exec.exec_menu`). A class the teardown finds by name on a
  live thread (`_RUN_THREAD_OWNERS`) has `Class.attribute` rows: a change to
  `Fetcher.cancel`, `_UploadHeartbeat.stop` or either class's `__init__` (which
  most of `Fetcher`'s methods reach) runs the remote lane whole, and every other
  lane selects per file; a diff to such a module that cannot be narrowed to
  names selects per file in every lane. An autouse fixture that starts to use the
  application in a new way needs a row there
  (`tests/test_autouse_seams_are_declared.py` fails until it has one), and a
  module with no row still runs every lane whole. `lane_needed.py` and
  `change_scope.py` start no lane: no lane runs them. `ALLWELL_FULL_LANE=1`
  runs a lane whole, and so does naming its files; CI runs every lane whole on
  a pull request labelled `full-ci` (re-run all jobs after adding the label), on
  a `workflow_dispatch` of `ci.yml`, and on a push to `main` unless
  `scripts/merge_scope.py` finds that the merged branch held the tip of `main`
  and the push run before it succeeded, when it selects on the merge's own diff.
  A whole run catches what the script cannot follow
  (a module named by a computed string, a data file read at run time, one test
  disturbed by another it shared a worker with). `scripts/preflight.sh` and CI
  ask the same question. One plan (`scripts/lane_plan.py`) answers every gate and
  is stored for the tree it was computed on, so only the first question about a
  change is slow; `ALLWELL_LANE_PLAN=0` computes without it. CI asks once, in the
  `plan` job: a gated job nothing reaches is skipped, and a plan
  job that fails or says nothing runs every lane whole. **If you skip preflight, run the lanes yourself before
  pushing** — `scripts/test.sh --remote` selects on its own. Replayed over 61
  merges, selection cut the gated lanes' worker time per merge from 5,518 s to
  2,328 s.
  A new nanowell or remote test joins its roster. Naming files (`scripts/test.sh tests/test_nanowell_run.py`) runs
  them whichever lane they belong to.
- **Scoped by the change.** `scripts/change_scope.py` classifies the branch
  against `origin/main`, and `scripts/test.sh`, `scripts/preflight.sh` and CI
  all follow it. **Version-only** (only the `__version__` line of `version.py`
  moved, which only a deliberate hand-set version does now): no tests, no lint.
  **Docs-only** (that, plus `_Docs/Markdowns/*.md`, `CLAUDE.md`,
  `tests/FAST_LANE.md`): no lint, and the fast lane becomes the **docs lane**,
  the ~25 test files that read those documents, computed on each run.
  Anything else is **code**, and the fast lane runs the test files the change
  can reach (`scripts/lane_needed.py fast`, the same rule as the gated lanes)
  plus every file no import graph can narrow, which runs on any change: the
  whole-tree guards built on `tests/_repo_scan`, tests that walk the repository
  or import by a computed name, and — when a document changed — the docs lane.
  Replayed over 61 merges that is about 41% less test time, after ~40 s of
  selecting; a harness change, the pytest configuration, a changed autouse
  conftest fixture or an application name one calls runs the whole lane, and so
  does anything it cannot decide.
  When only displayed wording changed in a file (a label, a tooltip, an error's
  text), just the reached tests that import that file or hold the text run, and
  the UI tests if a visible text got longer.
  `scripts/test.sh` says on stderr which it ran; `ALLWELL_FULL_LANE=1` runs the
  whole lane, and naming files or choosing another lane is never narrowed. CI
  runs the whole lane wherever it runs every lane whole (above), which
  catches what selection cannot follow.
- **UI tests** (~620 tests, inside the fast lane): GUI layout and appearance —
  widget geometry, fit, colours, theme, dashboards, phone layout, and the bare
  widgets in `widgets/` (`tests/_lanes.py::UI_LANE_FILES`, each with its
  reason). **They run locally and never in CI**: `scripts/test.sh` includes
  them, CI's fast-lane job passes `--no-ui`. So the local run before a push is
  their only gate — run the fast lane (or `scripts/test.sh --ui`) whenever you
  touch the UI. A test that drives a control and asserts what reached a spec,
  argv, state or file is *behaviour* and must not join the roster, or CI stops
  running it.
- **Every page, every screen, with data** (`tests/test_every_page_renders.py`, about 87
  minutes at its default of three cases at a time, slow lane. The file is one module, so it runs on one xdist worker
  whatever the worker count; its parallelism is `PARALLEL_CASES`. On GitHub it is not dealt to a round-robin shard
  (a shard's batch cap is 30 minutes): `slow-lane.yml` gives it nine runners of its own, one per dataset and `cho`'s
  seven cases in three, each selecting its cases with `-k` on the ids (`scripts/test_slow.sh --only
  tests/test_every_page_renders.py`), sized from a measurement: runs 47494156249 and 47477362440 ran the every-page batch (18 cases, three at a time) on
  GitHub's two-vCPU runner in 986 s and 993 s, against ~1,140 s locally on four CPUs (about 0.87x), and the caps are
  about three times the resulting per-runner estimates; `tests/test_the_slow_lane_splits_the_page_tour.py` holds that they
  cover every case once and that each runner selects at least one. The one test that reads every case together
  (`design_pending`) runs only in a whole local run (`scripts/test.sh tests/test_every_page_renders.py -m ""`);
  `DESIGN_PENDING` is empty today, so that loses nothing yet, but once an entry is added that local command is where it
  is checked. The first five datasets' 35 cases are documented at
  about 7,500 s of work, which is ~42 minutes three at a time and ~62 two at a time (not re-measured); the sixth's
  (`cho`, the public CHO stacks, skipped where the archive is not cached) were measured at 2,142 s for its seven cases
  run three at a time; `tracked-volume` (the `tracked` dataset as a whole-volume run, five planes) adds 558 s for its seven cases three at a
  time, 116 s to 270 s a case alone (desk 116, phone upright 270, sideways 189, Duo upright 224, Duo sideways 204, folded 197, tablet 192). 42 + 36 + 9 is the 87; run two at a time, expect about 110): seven datasets × desk / phone upright / phone sideways /
  iPhone Duo unfolded upright / unfolded sideways / folded / a 16:9 tablet sideways (1280×720), each
  case in a subprocess, on a patched screen of the real size (Qt's offscreen 800×800
  is no screen a person has), every page's ⚙ Controls sheet opened on a phone. It
  cannot see what appears only once a control is pressed — §7.10 — except the `stacks`, `cho` and `tracked-volume` datasets' Z bar (on `tracked-volume`, the Tracking film's), which the tour steps
  to plane 2 with the `.` key (`"<page> ▸ plane 2"`). Run it with `scripts/test.sh
  tests/test_every_page_renders.py -m ""` whenever a page's layout or a plot's
  fit changes; `ALLWELL_PAGE_SHOTS=<dir>` saves a PNG per page. ARCHITECTURE.md
  §10.4 has the mechanism.
- **Full-app tests** (~440 tests): anything using the `viewer_app`
  / `loaded_app` / `loaded_app_shape` / `image_table_app` fixtures, auto-marked
  `slow` by `conftest.py`. Each builds a real `ReviewApp` (~1,800 QObjects)
  whose Qt↔Python reference web is **never reclaimed in-process** — RSS climbs
  ~40 MB per test, monotonically. It cannot be forced, either: deleting the
  app's widgets from a teardown fixture segfaults the interpreter after the
  tests have passed, which is why the fast lane's widget reaper exempts
  anything marked `slow`.

Five things keep the fast lane fast, all of them in the harness rather than in
any test, and all of them easy to undo without a single test going red.
`tests/test_the_fast_lane_stays_fast.py` is what notices; ARCHITECTURE.md §10.4
rules 7–11 explain each.

1. **A test does not keep the widgets it builds.** An autouse fixture deletes
   the top-level widgets it leaves behind. Without it the process carried
   93,446 live widgets by the end of the `test_a*.py` files alone, and each
   `QApplication.setStyleSheet` walked all of them — 70 s for one call.
2. **The source tree is parsed once and shared.** Go through
   `tests/_repo_scan.parse_source`, never `ast.parse(path.read_text())`.
   Parsing the tree is 2.8 s and sixty-odd guards want all of it. The trees are
   shared, so read them and never mutate one.
3. **No test spawns `ssh` / `rsync` / `scp` / `sftp`.** Use the
   `offline_transport` fixture. The remote layer's seams nest, so patching
   `Fetcher._rsync` still lets three other paths through to the real binary.
4. **No autouse fixture makes a numbered temp directory.** `tmp_path` and
   `tmp_path_factory.mktemp` list the whole session temp dir to pick a number,
   so one per test makes setup quadratic in the test count — it reached 316 s
   of a 10.5-minute lane and pushed CI past its 15-minute cap on every branch.
   Take a per-test dir from `conftest._scratch_dir(_autouse_scratch_root, …)`.
5. **The lane runs in parallel, one file per worker.** `scripts/test.sh` passes
   `-n auto --dist loadfile` (pytest-xdist, pinned in `requirements-dev.txt`).
   So a test may share no path with another test running at the same moment —
   each gets its own `ALLWELL_SCRATCH_DIR` — and a test that leaves a thread
   running is joined before its widgets are deleted, because a crash a serial
   run survives by luck stops a worker here. `ALLWELL_TEST_WORKERS=0
   ALLWELL_TEST_WORKERS_WHY=profile` runs serially, which is what a `--durations`
   profile needs: a parallel run splits
   the timings across workers.

**A run says what it will cost.** Before pytest starts, `scripts/test.sh` prints an estimate from the lane's recorded
runs, with a second line past 45 minutes (`scripts/run_estimate.py`). On a branch that changes the harness together
with feature code it also warns that every lane runs whole, and `scripts/preflight.sh` fails there unless
`ALLWELL_HARNESS_WITH_FEATURE=1`: land a harness change on `main` first, in its own pull request. CI fails such
a pull request too (§6.4 rule 2).

**How long it actually takes**, so a run that is merely slow is not mistaken for
one that is wedged:

| | Measured |
|---|---|
| Fast lane, whole, local, 4 CPUs | 24 min 49 s (26,872 tests; a few small runs went on beside it) |
| Nanowell lane, local, 4 CPUs | 10 min 09 s (553 tests) |
| Nanowell features lane, local, 4 CPUs | 12 min 04 s (3,211 tests) |
| Remote lane, local, 4 CPUs | 2 min 15 s (2,302 tests) |
| GL lane, local | about 93 s (7 passed, 2 skipped; each test a child pytest on its own Xvfb display; measured holding two gate slots, the container not otherwise idle) |
| Nanowell lane, CI | 10 min 37 s to 14 min 04 s for the same ~400 tests, plus ~1 min of setup. Its job cap is 20 min (`ci.yml`); the fast lane's is 25, and so is the nanowell pages and data job's (run whole it measured 9 min 24 s on one runner and was 80% done at 15 min on another); the other jobs' 15 |
| Fast lane, 2 workers (what CI's runner gets) | ~4.1 min |
| Fast lane, local, under contention from other work in the same container | roughly 2–3× that |
| Fast lane, CI jobs end to end | the lane is split across two jobs by test file (`ALLWELL_SHARD`, `tests/_lanes.py::shard_of`), each about half the lane, plus ~2 min for checkout and installing the test stack, and installing Qt's system libraries has taken anywhere from under 1 min to 10. Each job's cap is 25 min (`ci.yml`; part 1 has taken 14 to 16, and over 20 on a slow runner): whole, the lane took 12–13 min on a runner, which left too little room when that install was slow |
| One slow-lane file of ~15 full-app tests | ~3.5 min, i.e. ~14 s per app construction |

Treat a lane that has crept well past that as a harness regression, not as a
suite that has honestly grown. It read as contention once before — the same
~3.5 min figure sat in this table while the lane actually took 10 min 47 s, and
two thirds of that was three costs no test's own logic accounted for. Run
`scripts/test.sh --durations=40` and read where it went; a cost that lands in
`setup`, or the same number appearing against several unrelated tests, is the
shape of a harness problem.

It happened a second time, and was misread twice over. The CI fast-lane step
was 8 min 15 s at #927 and 11 min 54 s at #933; locally, on one machine, that is
454 s against 613 s, all of it in setup (167 s -> 316 s) — #933 added a third
per-test numbered temp directory. A local run of 13 min 56 s was put down to
"overlap with another run", and the CI job then being cancelled at its cap
was put down to runner noise — on the grounds that the PR's own new tests cost
0.1 s, which measures the diff and says nothing about the lane. `--durations=0`
summed by phase answered it in one read: setup 316 s, test bodies 259 s. A cost
that grows with how many tests ran *before* a test — here, pytest's numbered
temp directories, rule 4 above — is invisible in any single test's timing and
only shows in that sum. When CI is cancelled at its cap, sum the phases before
theorising, and compare against the base branch on the same machine rather
than against a different runner's log.

Re-count rather than trusting these when it matters: `ALLWELL_TEST_WORKERS=0
scripts/test.sh [--no-ui|--nanowell|--nanowell-features|--remote] --collect-only -q
| tail -1` prints a lane's split in about ten seconds, with exactly the marker the
lane runs.

### Finding where a lane's time goes

A sweep of every lane found a quarter of its worker time (6,046 s → 4,492 s)
in nine places, and none of them was a redundant test: 13 of 14,531 test
functions had identical bodies, and the ones in different files tested separate
copies of the app code (the CZI and ND2 importers), so deleting them would have
dropped coverage. **Duplicated tests are not where the time is.** It was in
these, and each is a pattern to look for first:

1. **Sum `--durations=0` by file and by phase, then profile the top test on its
   own.** `ALLWELL_FULL_LANE=1 scripts/test.sh [--lane] --durations=0` and a
   ten-line script summing the `Ns setup|call|teardown` lines. Then run the
   worst test under `cProfile`, because a test's time is not its subject's time:
   in a nanowell end-to-end test, 57 s of 80 were the *fixture* painting
   synthetic cells by testing every pixel of every tile, and 14 s were the
   pipeline. Test helpers get no profiling, no review for cost and no budget,
   and one called a thousand times decides the lane.
   `tests/test_nanowell_test_helpers_stay_cheap.py` holds that pair now.
2. **A round number repeated across unrelated tests is the harness.** Seventeen
   teardowns at 2.00 s, and one at 16.0 s, were the widget reaper's thread join
   (rule 5's bound, paid once per leftover thread and also on a `threading.Timer`
   that fires on its own clock). Group setup and teardown durations by value
   before reading them one at a time.
3. **Slow in the lane and fast alone means the cost scales with the worker,
   not the test.** `test_cellpose_load_oom.py` took 24 s in the lane and 1.6 s
   on its own: each failed load runs `gc.collect()`, and in a worker that has
   already built a thousand files' objects that is ~1 s a call. Compare the
   in-lane figure with a solo run before deciding a test is simply slow.
4. **A cost a test repeats in a loop of its own** — rebuilding a page per
   parameter (24 builds where 8 do: `test_nanowell_array_band_layout.py`),
   running the same subprocess twice for two assertions, redrawing a plot on
   every `setCurrentIndex` of a sweep that only reads a size hint, waiting a
   control case's full 10 s when 2 s settles it.
5. **A slow test can be an app bug — but find the user's path to it before
   naming the bug.** `test_analyze_preflight.py::test_typing_a_path_starts_at_most_one_scan`
   took 32 s because each value it set the input field to was planned with an
   unbounded walk, and setting `/` listed 566,000 folders. Speeding the test up
   by setting a shorter path would have hidden that. But it was first reported
   as "the window freezes on every keystroke", and the field is read-only: no
   user types into it, the test only sets it a character at a time. The defect
   a user reaches is the same walk run once, when Browse or a restored job sets
   a home folder or a drive's root — fixed by bounding the planner's walk
   (`pipeline.input_layout.PLANNER_MAX_FOLDERS`), which took the test to 2.9 s
   with nothing in it changed. A debounce on typing, written for the misread
   version, would have fixed nothing a user can do. Before changing a slow test,
   ask whether the code under test is misbehaving, and then which real caller
   gets there (§7.1 #3).
6. **Extra CPU spent inside one test does not show in its wall time.** Every
   xdist worker started a BLAS thread per CPU, so one nanowell detection used
   4 s of CPU where 2 s do the work, and finished no sooner. `--durations` cannot
   show that; `times` around the run can. `scripts/test.sh` sets
   `OPENBLAS_NUM_THREADS=1` for this reason.
7. **Compare two versions side by side, not one after the other**: two worktrees,
   both runs started together with two workers each, and CPU time read as well as
   wall time. Runs an hour apart showed a change saving 12 s that saves 10 % of the
   CPU, and what looked like a slow font search in a profile was 25 ms of a
   30-second file.
8. **The documented figures drift, and nobody notices growth.** The nanowell
   end-to-end lane was documented at ~1,075 s of work and measured 3,619 s. Every
   test added since had looked cheap in its own PR. Re-measure a lane rather than
   quoting this file, and update the timing table above when a number moves.

Making a test faster must not make it weaker. Each of those changes kept its
assertions and was checked by breaking the thing it guards (§7.7 #2), and an
optimisation of a helper is proven against the old implementation as an oracle,
byte for byte, not by the suite staying green — a painter that clips one
pixel short passes every pipeline test while moving the numbers they assert.

Rules: never run a bare `pytest tests/` or `-m slow` across everything here. Run
full-app tests a file or two per process (budget ≲15–20 app constructions per
invocation). Prefer writing new behaviour so it's testable **without** the full
app — that's why the `collect.py` / `*_compute.py` / renderer split exists. Do
not try to "fix" the leak with `gc.collect()` in a fixture; it doesn't work.

**A subset is run through `scripts/test.sh` too — `scripts/test.sh <files>`, never
`python -m pytest <files>`.** The `-m "not slow"` that keeps full-app tests out lives
in `scripts/test.sh`, not in `pyproject.toml`'s `addopts`, so a bare `python -m
pytest` deselects nothing. A file list does not make it safe: a glob such as
`tests/test_*nanowell*.py` pulls in a full-app file (`test_nanowell_page_app.py`)
beside the fast ones, and the run then builds real apps and outlives its timeout —
that happened, and was caught only because it never finished. The only exception is
deliberately running a full-app file, which is `scripts/test.sh <that file> -m ""`.

**Local runs draw text in the fonts CI draws it in.** The web container maps `sans-serif` to Inter
(`/etc/fonts/conf.d/56-prefer-inter.conf`) and sets `MATPLOTLIBRC=/etc/matplotlib`, whose matplotlibrc draws in Inter;
CI's runner and a user's machine have neither, and draw in DejaVu Sans, which is wider and taller. A layout test that
measured text therefore passed here and failed in CI, again and again. So `scripts/test.sh`, where that rule exists,
points `FONTCONFIG_FILE` at a copy of the container's fontconfig without the Inter rule (and without `51-local.conf`)
and `MATPLOTLIBRC` at an empty matplotlibrc, under `${TMPDIR:-/tmp}/allwell-ci-fonts-<key>` (keyed on the site's `conf.d` listing and built in a directory of its own, then renamed into place, so runs starting together never read a half-built copy), and says so on stderr.
A run that passes `-m` (the full-app and slow-lane files) keeps Inter, because the slow-lane workflow installs and
prefers Inter and the phone snapshot baseline was recorded in it. `ALLWELL_SITE_FONTS=1` keeps the container's Inter
for any run; a `FONTCONFIG_FILE` or a `MATPLOTLIBRC` of your own is kept.
This is one more reason never to run pytest except through `scripts/test.sh`. Still, write a test that measures text
so it measures in whatever font it runs in (narrow a widget until the text no longer fits, size a window from its
parts) rather than at a fixed width.

CI also tolerates a PySide6 teardown SIGSEGV by gating on the JUnit report
instead of the exit code — a 139 after a green run is expected, a missing report
is a real failure.

**Local runs are the gate; CI is the receipt.** A CI run costs real money, and
`ci.yml` fires `on: pull_request` (plus pushes to `main` and a dispatch by hand). Read that literally,
because it decides the whole cadence:

- Pushing to a session branch with **no PR open yet** starts nothing. It is free.
- Pushing to a branch whose **PR is already open** starts a run — every time.

So **commit and push as you go, and open the PR last.** Commits stay one per
coherent change and go to the branch as soon as they are made; nothing is held
back, and nothing is billed. Opening the PR at the end of the task is what
triggers the one CI run that matters. §6 has the sequence.

Once the PR is open the arithmetic inverts, so from that point batch by **round**
rather than by commit: finish a round of work (a review comment, a follow-up fix,
a second body of work stacking onto the branch), verify it locally, then push it
as one push. Five commits in a round is fine; five pushes is five billed runs,
most of them cancelled mid-flight by the next one — and a cancelled run still
costs.

That puts the verification burden on this machine, which is where it belongs
anyway. Before the push that opens the PR — and before each later round's push —
run what the change touches:

- **The guard family, always.** `test_optional_returns_declared`,
  `test_no_unbound_names`, `test_no_silent_except`, `test_safe_helpers_used_right`,
  `test_architecture_contracts`, `test_layering`, `test_guardrails`,
  `test_complexity_ratchet`, `test_monolith_budgets`, `test_stale_app_attrs`,
  `test_doc_version_sync`, `test_ctx_app_burndown`. Thirty seconds for the lot,
  and they are the checks most likely to fail on something a feature test would
  never look at. Run them as a **set** — picking the four that feel relevant is
  how an unannotated `-> X | None` reached CI.
- **The test files covering what you changed**, plus the ones that import it.
- **`ruff check .`**, which is a second of it.
- **The full `scripts/test.sh` fast lane** when the change is broad, when it
  touches the harness itself (`conftest.py`, `scripts/test.sh`, the pytest
  config, `requirements-dev.txt`), or when you cannot enumerate what it could
  break. ~4 minutes on a quiet container; cheaper than a billed CI round trip
  and far cheaper than a red PR.

Then open the PR and read that one CI run. **Do not wait on CI before the PR
exists** — there is nothing to wait for, because no run has been started.

Report what you ran, honestly and specifically. "The guard family and the four
files this touches, green; the full lane not run" is the shape. Never let a
failure you already know about go unmentioned because the summary reads better
without it.

**A run is evidence only for the tree it ran against.** A lane backgrounded
while the work continues is measuring a tree that no longer exists by the time
it prints its total, and four commits later that total is a number about
nothing — I quoted one into a PR body before catching it. Guards in particular
read the source from disk *during* the run, so a lane straddling an edit is not
even internally consistent. Either hold off starting the lane until the last
commit is in, or re-run what the later commits can reach (next paragraph); and
when reporting, say which commit the number belongs to.

**Every run is recorded; never re-run what a record already settled.** `scripts/test.sh` records each run as it
goes (`tests/_results_log.py`): a line per test the moment it lands, a memory sample every 30 s, in
`${TMPDIR:-/tmp}/allwell-test-reports/<lane>-<commit>-<time>.results` / `.collected` / `.mem`, never overwritten,
kept through a killed run and a restarted container. Nothing has to be remembered to get this — no `-v`, no memory
loop, no saved report — which is the point: those were rules here, and they were broken exactly when they mattered,
at the moment of starting a run. Two commands read the record:

- **`python scripts/lane_status.py [--lane <name>]`** — the newest run: its commit, how far it got, its failures
  by name, how long since its last result, whether its pid is alive, the container's uptime, its last memory
  sample, what every run at that commit settled between them, and one verdict: `RUNNING`, `HUNG`, `KILLED BY
  RESTART`, `DIED`, `DONE (passed)` or `DONE (failed)`.
- **`ALLWELL_RESUME=1 scripts/test.sh [--lane]`** — runs only what no run of that lane at this commit settled (a
  failure, or a test no run reached), plus, when the last run was at an earlier commit, the files the changes since
  can reach (`lane_needed.py --base`). `scripts/lane_status.py --lane <name> --unsettled` lists them. A run with
  uncommitted changes settles nothing, so commit before a run you mean to resume from.

So a run that failed a few tests, ran out of time near the end, or was killed by a restart is finished with
`ALLWELL_RESUME=1`, never started over. Report the pieces against one commit, as `lane_status.py` prints them:
"17,240 settled across two runs at `39111c5`, the first killed by a container restart at 43%". The whole lane runs
again only when the fixes touch the harness (`conftest.py`, `scripts/test.sh`, the pytest configuration,
`requirements-dev.txt`) — which resume does on its own, since `lane_needed.py` answers ALL for them.

**Never interrupt a lane you started, failures or not.** A full lane goes to its end even when failures appear early,
so its record holds every failure of that commit at once. An agent that kills its own lane at the first red to start
fixing leaves the rest of the tests unrun and the run unsettled, and the next run starts from a moving tree. Investigate
a failure alongside the lane (that file alone, through `scripts/test.sh`), and finish an interrupted lane with
`ALLWELL_RESUME=1`, never by starting it over. Only a hang (`lane_status.py` says `HUNG`) is stopped, by pid.

**A run that hits its time limit gets a longer limit only once something else
is ruled out.** A run that stops at the limit having reported nearly every test
has usually not run slowly: a worker that stopped answering at the end
(`OSError: cannot send (already closed?)` in `pytest_sessionfinish`) or one
test that never returned looks the same from outside. Find which tests never
reported, and what their worker was doing, first. Only when nothing explains
the time — no hung test, no crashed worker, no other job contending for the
container (§2's timing table) — raise the limit for that run.

### Waiting on a long run

Slow-lane runs take minutes to hours, so they go in the background — and the
background is where two mistakes cost real time here.

**Don't poll for completion.** A backgrounded run already notifies on exit; a
separate waiter buys nothing and can outlive what it watched.

**But check in on every worker, because the exit notice only covers a clean
exit.** A run that hangs never exits, so it never notifies. A run whose worker
crashes can sit at "99%" with the rest of the lane done. A subagent can stall,
and a notification can be lost when the session's worker restarts (§6). One
fast lane here sat at 99% for 17 minutes, against its usual four, after an
xdist worker died (`gw1 node down: Not properly terminated`). Nothing reported
it until someone asked for a status. So whenever you start a background run or
a subagent:

0. **In a cloud session, stay active for as long as the run goes.** A cloud
   session's container is reclaimed after a period of inactivity, and a
   background run dies with it — nothing inside the container can stop that.
   Three runs in one afternoon were killed that way, each a few minutes after
   the session's turn ended, with 7–12 GB of memory free; `lane_status.py`
   read each as `KILLED BY RESTART`. So in the turn that starts a long run,
   start the Monitor tool on `python scripts/lane_status.py --watch --every 25
   --lane <name> [--lane …]` (one `--lane` per lane the run goes through, timeout at
   its 30-minute maximum, re-armed when it expires; `--every 25` because each
   progress line is a turn that re-reads the session's whole context). Its lines are activity,
   it names each failure as it lands, and it exits on the verdict that needs
   action. Every run prints this reminder on stderr as it starts when
   `CLAUDE_CODE_REMOTE` is set. A run killed anyway is finished with
   `ALLWELL_RESUME=1`, never started over.
1. **Arm a `send_later` check-in in the same turn**, 60 minutes ahead, as the
   backstop for a watch that stops or a notification that is lost. Sixty minutes
   is the cadence for everything: one check-in an hour while an agent, a lane or
   a CI run is in flight, whatever their number, and none otherwise. Check-ins
   every 30–35 minutes, each re-reading the coordinator's whole context, were
   among the largest costs of the session §6.4 describes. The message says to run
   `python scripts/fleet_status.py` and names what was in flight, so it still
   makes sense after a compaction. This is pre-authorized (§6).
2. **At the check-in, run `scripts/fleet_status.py` and act on its verdicts —
   never on a reading of the log.** A log's last line says how far a run had
   got when it last wrote, not whether it is still going: one run here was
   reported as "41%, healthy" twenty minutes after a container restart had
   killed it. The verdict compares the record's age with the clock, the pid
   with the container's boot time, and is the whole answer
   (`scripts/lane_status.py --lane <name>` adds one run's memory and every
   failure's name):
   - `RUNNING`: re-arm for 60 minutes without a message.
   - `DONE (passed)` / `DONE (failed)`: report it, failures by name.
   - `HUNG`: stop it by the pid it prints (`kill -INT`, so pytest writes its
     JUnit report naming what each worker was running) and say so. A crashed or
     hung worker is a finding to report, not noise to re-run past: reproduce the
     hang alone before explaining it (*Measure before attributing a cause*,
     below).
   - `KILLED BY RESTART` or `DIED`: read its memory line first. A run whose
     workers had reached most of the container is a cause, not a victim — two
     restarts in one afternoon, both during a three-worker fast lane whose
     workers had reached 4–5 GB each on a 16 GB container, were that — so lower
     `ALLWELL_TEST_WORKERS` (with `ALLWELL_TEST_WORKERS_WHY`) before going on. Then finish it with
     `ALLWELL_RESUME=1 scripts/test.sh`.
   - For a subagent: read its output file's tail, or use `TaskGet`.
3. **Re-arm until the work is done, then delete the trigger.** When the run
   ends, `delete_trigger` any check-in still pending for it.

**Never match processes by command-line string.** `pgrep -f PATTERN` /
`pkill -f PATTERN` match *any* process whose argv contains PATTERN — including
the shell running the command and any ancestor shell whose argv embeds it. So
`until ! pgrep -f "test_foo"; do sleep 20; done` never exits (it matches itself),
and `pkill -f "test_foo"` kills the run you just launched. The `[t]est_foo`
bracket trick drops the immediate shell but not ancestors, so it is not a fix.
Wait on a PID (`until ! kill -0 "$PID" 2>/dev/null`) or on an artifact the job
writes, bound the loop, and kill by PID.

**Never delete another run's temp directory, and give each run its own.** pytest
keeps every run's scratch files in a numbered directory under
`/tmp/pytest-of-<user>/pytest-<N>`, and every run in the container — yours, a
subagent's, a reviewer's — draws from the same numbering. When the disk filled during
one session, a worker cleared `pytest-15*` and `pytest-16*` on the belief that they
were all its own. Two belonged to other runs that were still going, one of them a
reviewer's 25-minute every-page run, which went on writing into deleted files: its
result was worthless and nothing in it said so. Three rules follow:

- **Each run has its own base temp, and `scripts/test.sh` gives it one:**
  `${TMPDIR:-/tmp}/aw-bt/<lane>-<pid>`, named on stderr; at each start it removes
  finished runs' directories beyond the newest three and never a live run's
  (ARCHITECTURE.md §10.4). So go through `scripts/test.sh`, never a bare `python -m
  pytest`, which draws from the shared pool again. A `--basetemp` you pass wins:
  never pass two runs the same one, because pytest empties it when a run starts.
- **Never delete anything under `/tmp/pytest-of-*`**, whatever the numbers look like.
  When the disk is full (§ *Disk space* of the environment notes), delete only
  directories under your own scratch directory, build artifacts you made, or stale
  worktrees you created — and check with `/proc/*/cwd` and `/proc/*/fd` that no live
  process holds a directory before removing it.
- **A run whose temp directory vanished is not evidence.** If a run fails on a
  missing temp file, or overlapped someone else's cleanup, re-run it before reporting
  its result in either direction.

**Test runs share a gate, so side-by-side runs cannot run the container out of memory.**
Agents and a coordinator once ran lanes at the same time and the kernel killed
workers of runs that had done nothing wrong, more than once in one night.
`scripts/test.sh` takes slots before it starts pytest: four container-wide, one per
xdist worker, and only with 4 GB plus 1.5 GB per slot free. What a run takes follows
its size (`scripts/run_estimate.py --size`):

- **Heavy**, any lane, whole or narrowed to what the change reaches (past three files), or
  over 5,000 tests: one heavy run at a time. It waits its turn, then takes every free
  slot (two at least) and runs a worker for each.
- **Light**, up to three test files: one slot, one worker. When every slot is taken
  and a heavy run is going, it takes a fifth, spare slot instead of waiting.
- **Ordinary**, anything else: one slot per worker, the CPU count by default.

So leave `ALLWELL_TEST_WORKERS` unset. A lane ignores a count set by hand and says so,
because one started with two workers took 40 to 55 minutes where four took 20 to 25;
`ALLWELL_TEST_WORKERS_WHY="<reason>"` beside it keeps the count, for a `--durations`
profile or a container short of memory. The every-page tour takes two. The script says on stderr why a run is waiting and what it will get. A
run that another run starts passes through (`ALLWELL_TEST_GATE_HELD`).
So never start pytest except through `scripts/test.sh`, and never set
`ALLWELL_TEST_GATE=0` in a shared container. ARCHITECTURE.md §10.4 has the
mechanism; `tests/test_test_runs_share_a_gate.py` holds it.

**These rules are enforced where a program can see them broken**, because sessions that had
read them broke them anyway, mostly after their context had been summarised.
`.claude/hooks/check-command.py` runs before every shell command and every agent start,
subagents' included, and stops: pytest run directly, `timeout` around `scripts/test.sh`, a
whole lane in the foreground, test files taken from a variable or a command that may be
empty, the gate switched off, an agent testing in the main checkout, `pkill -f` and
`pgrep -f`, deleting other runs' temp directories, a bare `git stash`, and an agent
started without a worktree or while the backup loop is down. Its message says what to do
instead; do that, never a way around it. A list of test files goes through
`scripts/test.sh --files-from <file>`, which stops when the list is empty or names a file
that does not exist. A rule that is broken again and can be seen by a program gets a
check there, with its case in `tests/test_commands_are_checked_before_they_run.py`, not
another paragraph here.

**Keep scratch output out of the repo.** `SLOW_REPORT_DIR` and friends put JUnit
XML wherever you point them; a `git add -A` then sweeps it into the commit, and
adding a `.gitignore` rule afterwards cannot undo that. Read `git status` before
staging.

**Measure before attributing a cause.** A run killed by a timeout with no output
looks the same whether it was slow, starved, or blocked forever on a modal
dialog under the offscreen QPA (`ask_name_dialog` and friends — pytest's
signal-based `--timeout` cannot interrupt Qt's C++ exec loop). Re-run it alone
before explaining it.

## 3. Layout

**The root holds entry points, repo config, and packages — nothing else.** Every
other module lives in a package, where the directory says what it is.
`tests/test_root_holds_only_entry_points.py` enforces it: each root `.py` is in a
roster with a written reason, and a loose module there fails the suite. Adding
one breaks nothing at runtime, which is exactly why it is a test.

**Four rules decide where a module goes** (ARCHITECTURE §3 states them in full,
each with its guard):

1. **Narrowest scope that holds all its users.** One pane uses it → that pane's.
   Two → a root package. `test_a_module_lives_at_its_widest_use.py`.
2. **The same name means the same thing at every level; the path says the
   scope.** `review/core/` is the pane's infra, root `core/` is the app's;
   `review/domain/` is Review's subject matter, root `domain/` is what more than
   one pane must agree about.
3. **The arrow runs one way.** Panes import shared code; shared code never
   imports a pane, and `domain/` sits below the GUI layers too.
   `test_architecture_contracts.py::test_core_does_not_import_a_pane`,
   `::test_domain_imports_nothing_above_it`.
4. **Qt is a boundary.** `widgets/` = Qt, no app knowledge. `ui/` = app-level UI.
   `core/` = app infra, Qt allowed. `domain/`/`util/`/`pipeline/`/`services/` =
   Qt-free. `domain/` vs `util/` is subject, not purity: everything in `util/` is
   rsynced to a remote worker, so it holds strings and paths while `domain/`
   holds plates and wells.

```
── entry points (the commands a person runs or names) ──
allwell.py              app entry + title-bar shell (Review / Analyze / Datasets)
process_microscopy.py   pipeline orchestrator + CLI (Qt-free, self-sufficient)
allwell_report.py       headless report: draw a dataset's saved plots, no window
allwell_agent.py        headless worker for an AI agent: JSON lines on stdin / stdout
all_well_launcher.py    the module PyInstaller boots (+ --run-pipeline / --run-zipper
                        / --run-bootstrap / --run-report dispatch)

── repo config ──
version.py              SINGLE source of truth for the app version
pyproject.toml          ruff + pytest + coverage config

── packages ──
pipeline/               Qt-free analysis modules (background, stardist, cellpose,
                        flatfield, shape_features, auto_threshold, io) — re-exported by pm
util/                   Qt-free general helpers (well_token, aw_safe)
services/               Analyze-side services (pipeline/remote runners, config) — Qt-free
analyze/                Analyze pane — AnalyzeTab (tab.py) + the mixins it is
                        assembled from (form, preflight, progress, suspend,
                        run_spec, …) + the Remotes dialogs
  domain/               the pane's Qt-free half (fields, input, job_edit)
datasets/               Datasets pane — DatasetsTab (tab.py) + one package per tool
  core/                 what more than one tool needs (dataset_paths, dataset_fields,
                        log_panel, tool_controller) — the pane's answer to review/core/
  <tool>/               concatenate, subset, merge_plates, validate, ome_import,
                        import_loose, job_queue — each with its own Qt-free
                        <tool>_compute.py beside its view
review/                 Review pane — the bulk of the app
  core/                 Review's own cross-cutting infra (state, event bus, controllers,
                        shell views). Not to be confused with the root `core/` below:
                        this one is the pane's, that one is the application's
  data/                 IO + decode (data_loading, image_identity, zipfile_cache, …)
  domain/               Qt-free models + pure math (stats_compute, fold_change, …)
  features/<name>/      one package per tab — controller/renderer/collect/state/tab_view
  persistence/          JSON read/write, one module per on-disk block
core/                   cross-cutting APP infrastructure every pane shares and no pane
                        owns — safe.py (swallow/swallowed), app_settings.py, profile.py
                        (ALLWELL_PROFILE), debug_flags.py, worker_bridge.py, panes.py.
                        Nothing here may import a pane; the arrow runs one way and a
                        test says so
domain/                 Qt-free models + pure logic more than ONE pane needs —
                        image_identity, text_columns, tp_match, selections_format
                        + plot_groups (the on-disk sample_definitions block) and
                        well_palette (the 96 rank colours baked into it, which
                        ui/theme.py re-exports). The bottom of the stack: may not
                        import a pane, the GUI layers, or core/. Distinguished
                        from core/ by subject — core/ is plumbing that owns no
                        subject, this is All-Well's own nouns
widgets/                reusable Qt widgets, zero app coupling — incl. separator.py
ui/                     app-level UI every pane shares and none owns —
                        theme.py (design tokens + QSS, never hardcode colours),
                        help_topics.py (page → manual heading)
startup/                what runs before the app exists — boot_diag.py (boot log
                        + faulthandler), mpl_bootstrap.py (bundled fonts only),
                        app_fonts.py (register the bundled Qt faces)
assets/                 runtime resources — fonts/, icons/
profiles/*.toml         build profiles (feature subsets)
tests/                  ~490 test files, incl. the guardrails

── repo metadata, like version.py: read by pip, the remote bootstrap and the
   PyInstaller spec, none of them from Python ──
requirements.txt        the GUI superset
requirements-remote.txt the headless subset the remote worker is sent, by that
                        exact string — see services/remote_manifest.py
_Docs/                  everything that is not source — Markdowns/ (the three live
                        docs: ARCHITECTURE.md, README_WellViewer.md,
                        GOD_OBJECT_REPOSITORY_ROADMAP.md), _Installation/ (spec +
                        build scripts), design/, teaching/ (teaching material and the
                        scripts that reproduce its numbers), visual_audit/
```

Where new code goes: pipeline work → `process_microscopy.py` / `pipeline/`; a new
Review tab → a new `review/features/<name>/` package registered in
`features/registry.py`; behaviour for an existing feature → that feature's
`controller.py`; Analyze-form behaviour → the `analyze/` module that owns that
part of the form; cross-cutting behaviour → `review/core/`; a reusable widget
with no All-Well knowledge → `widgets/`; something every pane shares and none owns
→ `ui/`; something that has to happen before the app exists → `startup/`.

**A widget with a different form in phone layout declares it where it is built**
(`widgets.form_registry.declare(self, "<kind>")` in its constructor; a plot
canvas is built with `widgets.canvas.make_canvas`), and `ui/phone_shell.py`
reads the declaration — it recognises no widget by class name, object name or
duck type, which `tests/test_phone_mode_stays_in_views.py` holds at zero. Code
that only needs a different size or arrangement never reads `phone_layout`
itself outside `ui/`, `core/` and a `*_phone.py` / `phone_view.py` beside the
view; a separate `phone_view.py` is for a phone whose *interaction* differs, and
its docstring says why.

**Never at the root.** The only reason to add a root module is that it is a
command *a person is meant to type*, and then it goes in
`tests/test_root_holds_only_entry_points.py::ROOT_MODULES` with the reason
written down. The root was five loose library modules deep before this rule
existed — including the 1,800-line design-token module, which the hierarchy
pointed at `ui/theme/` for, where a 48-line remnant sat instead.

"Something gets spawned" is **not** the test. A helper the app runs behind the
user's back is an implementation detail of whatever spawns it: nobody types it,
nobody needs to find it, and it belongs in the package whose work it does —
which is how the loose-TIF grouper sat at the root for a long time and is now
`pipeline/well_plate_zipper.py`. Being spawned *by path* only means the module
must put the repository root on `sys.path` itself, since Python seeds
`sys.path[0]` with the script's own directory; that is four lines, and without
them the subprocess dies on `ModuleNotFoundError` somewhere no test looks.

A new top-level package must be added to `PACKAGE_ROOTS` in
`tests/_repo_scan.py` in the same commit that creates it. Every AST guard
takes its file list from there, so a package the roster omits is invisible to
all of them at once — and because the omission removes checks rather than
adding failures, it reports as a *greener* suite.
`tests/test_scan_surface_is_complete.py` is what notices.

**A new tab is not one edit, and the missing edits do not fail loudly.** A tab
builds itself, and then a dozen pieces of *shared* chrome have to find it —
redraw fan-outs, the plate's replicate-mode behaviour, the card roster the
Screen/Publication toggle walks, the band's slot, the restore router. Most of
those found a tab by iterating a list somebody wrote when there were fewer
tabs, so the failure is always the same and always quiet: the control is built,
it is wired, it writes its state, and the tab it should have reached is not in
the list. Nothing raises. Response Curves shipped missing from **eight** of
them, which is where the guard and the checklist came from:
ARCHITECTURE.md's *Adding a Plotting leaf* table says what to join and what
each omission costs, and `tests/test_a_plot_leaf_is_wired_everywhere.py`
enforces the half that is decidable, stated against the feature registry so the
next leaf is covered by having been declared.

Two habits behind it, both worth applying beyond plot tabs:

- **When shared chrome needs to know about a tab, derive the list from the
  registry** (`features.sub_leaves("Plotting")`) rather than writing one. Where
  it truly cannot be derived, write the roster once and guard it *against the
  thing it is a list of* — a guard that holds one roster against another has
  moved the problem up a level, not solved it.
- **Repaints go through the one fan-out**
  (`plot_orchestrator.redraw_every_scope`), never through a fresh list of tab
  titles. A named tab is a roster of one, and it is always written at a moment
  when it happens to be complete.

An exemption is a row with a written reason, never an absence: a tab left out
on purpose and a tab nobody remembered look identical in code six months later.

File-name suffixes carry meaning (`controller.py` = orchestration, `renderer.py`
= pure matplotlib, `collect.py` = pure data collection, `tab_view.py` / `*_view.py`
= Qt builders, `state.py` = dataclass only, `worker.py` = QThread). The full table
plus its documented exceptions is ARCHITECTURE.md §3; `test_architecture_contracts.py::test_feature_module_naming`
enforces it.

## 4. Architectural contracts — these are tested, not advisory

| Rule | Guard |
|---|---|
| The pipeline imports **no** `review` / `widgets` / Qt, at any nesting | `test_architecture_contracts.py::test_pipeline_is_self_sufficient` |
| Every repo-root module the pipeline imports is in the remote upload manifest | `test_remote_manifest.py`, `test_remote_runner.py` |
| `services/` stay Qt-free; `widgets/` carry no app coupling | `test_architecture_contracts.py` |
| Nothing imports `ReviewApp` (controllers take `app` / `ctx` as an arg) | `test_architecture_contracts.py` |
| `domain/` and `data/` never import `features/` | `test_layering.py` |
| A module inside a pane is imported by nothing outside that pane — or carries a written reason | `test_a_module_lives_at_its_widest_use.py` |
| `core/` never imports a pane; `domain/` imports nothing above it | `test_architecture_contracts.py::test_core_does_not_import_a_pane`, `::test_domain_imports_nothing_above_it` |
| Every first-party `from X import name` names something X defines | `test_first_party_imports_resolve.py` |
| `core.profile` and `startup.app_fonts` resolve the repository root (both fail silently otherwise) | `test_profile_repo_root.py`, `test_app_fonts_dir.py` |
| Core never imports a feature at module scope — `features/registry.py` is the sole importer | `test_architecture_contracts.py`, `test_guardrails.py` |
| No `ctx.app`; features reach the shell only via frozen `ViewerContext` accessors | `test_ctx_app_burndown.py` (`CTX_APP_BUDGET = 0`) |
| No silent `except Exception: pass` anywhere | `test_no_silent_except.py` |
| A test never names an `app._attr` that exists nowhere in the app | `test_stale_app_attrs.py` |
| No modal dialog reached from a test (it blocks forever offscreen, and pytest's signal timeout can't interrupt Qt's C++ exec loop) | autouse `_no_modal_dialogs` in `tests/conftest.py` |
| The docs state no version literal — `version.py` is the only one | `test_doc_version_sync.py` |
| File line budgets + per-function cyclomatic complexity (threshold 40) | `test_monolith_budgets.py`, `test_complexity_ratchet.py` |
| `runtime_app.py` line/attr budgets, no new loose `self._*` | `test_guardrails.py` |
| Any feature is one-line removable (and deletable from disk) | `test_feature_removal.py`, `test_feature_profile.py` |
| A new control, button, hand-built input or page says what an agent has of it, and a change to what an MCP client is sent is a diff (ARCHITECTURE.md, *Every setting, for an agent*) | `test_agent_settings_cover_the_app.py`, `test_agent_mcp_server.py` (agent job), `test_the_agent_job_runs_for_agent_code.py` |

**All ratchets only move down.** If a budget test fails, extract a cohesive
module — do not raise the number. If you decompose an allowlisted complex
function, remove its stale allowlist entry (the test fails until you do).

## 5. Conventions and gotchas

- **Never swallow exceptions silently.** Use `core.safe.swallow()` /
  `swallowed()` on the GUI side, `util.aw_safe` equivalents on the pipeline /
  `services` side. Two near-identical helpers exist because the pipeline may not
  import `review`.
- **A menu button draws one arrow.** Mark it `setProperty("hasMenu", True)` and
  leave "▾" out of its text, or build it with `make_action_menu_button` /
  `make_popover_button`, which put the caret in the label and switch Qt's
  indicator off. Never both, never neither — §7.12.
- **Never hardcode colours or pixel sizes.** `ui.theme.Colors.*`, `ui.theme.get_color`,
  or QSS object names.
- **Never block the UI thread.** Heavy work goes to a worker (`features/smfish/worker.py`,
  `services/pipeline_runner.py` are the patterns). Cross-thread callbacks must go
  through a queued Qt signal — a worker thread has no event loop, so
  `QTimer.singleShot(0, …)` from one silently drops the call.
- **State lives on typed objects**, not loose attributes: `app._app_state.<domain>`
  or `ctx.state.<domain>`. Add cross-cutting state to `core/<domain>_state.py`,
  feature-local state to `features/<name>/state.py`. Register widgets via
  `ctx.widgets.register(...)` rather than assigning new `app._*` attributes.
- **Tab bodies build lazily.** Guard with `hasattr(app, "_heatmap_canvas")`;
  never assume a figure exists.
- **Plate selections are well-ID strings** (`set[str]`), app-wide state — a
  tab-local handler that clobbers `_selected_wells` leaks across tabs.
- **End a redraw with** `core.plot_style.apply_export_style_to_current(ctx, fig, canvas)`
  or the Properties sidebar's toggles get lost.
- **`_Docs/Markdowns/` is small on purpose** — three permanent documents:
  `ARCHITECTURE.md` (the structural map), `README_WellViewer.md` (the user manual),
  and `GOD_OBJECT_REPOSITORY_ROADMAP.md` (the teardown plan, which is a live
  tracking document because its ratchet numbers are asserted by
  `tests/test_guardrails.py`). One-off plans, status write-ups and post-hoc
  summaries belong in git history / PRs, not new markdown files. The one
  sanctioned exception is a **remediation tracker** for a body of work too large
  to hold in one session's head — see §6.1. A tracker is live state, not a
  write-up, and it is deleted by the PR that closes its last row.

## 6. Session defaults — docs and PRs

These are defaults, not optional extras. Do them without being asked; only skip
one if the user says so.

**Update the docs with every change.** A session that changes behaviour or
structure updates, in the same commit series:

- **`_Docs/Markdowns/ARCHITECTURE.md`** — whenever you add, move, remove, or
  rewire anything structural: a module, a feature package, a contract, a
  convention, a data flow, a guardrail. Edit the section that already covers the
  area; add a section only for genuinely new ground.
- **`_Docs/Markdowns/README_WellViewer.md`** — whenever user-visible behaviour
  changes: a new tab or control, a changed workflow, new install/run steps, new
  CLI flags, changed outputs.

If a change touches neither, say so in the PR body rather than silently skipping.

**ARCHITECTURE.md is a running description, never a changelog.** It states what
is true *now*. Do not write "new in vX.Y.Z", `(v8.7.2)` markers, "was changed
to", "previously did X", or any other note of *when* something arrived — that
history lives in `git log`, `git blame`, and the PRs. When behaviour changes,
**rewrite the prose to describe the new behaviour** instead of appending a note
beside the old one. `tests/test_doc_version_sync.py::test_no_introduced_in_version_markers`
fails on any version reference outside the two sanctioned current-release sites.

**Open a PR by default — at the end, not at the start.** Commit and push to the
session branch as the work goes (`git push -u origin <branch>`); that costs
nothing while no PR is open, and it means the work survives this container. Then,
once the task is actually done: run the checks §2 lists, push the last of it, and
open the pull request — don't wait to be asked. That is the one CI run, and the
one result to read. Follow the repo's PR template if one exists.

Opening the PR early, then pushing to it a dozen times, is the specific thing
this ordering exists to prevent: each push bills a run, and each new push cancels
the previous mid-flight, so most of what is paid for is never even reported.

Then keep the PR green: read that run, fix what your diff broke, and resolve
merge conflicts against the default branch yourself — batching each round of
follow-up into a single push, per §2. Resolve conflicts by editing the conflict
markers —
`git checkout --ours/--theirs <file>` takes the *whole* file from one side, so on
a doc that conflicts only on the version line it silently discards your prose
edits elsewhere in it. If you do use it, re-apply and verify what it dropped.

**Keep the PR summary current.** The body describes the branch as it stands
now, not what you set out to do. Every push that adds, drops, or changes scope
means editing the description in the same breath — new commits, a reverted
approach, a follow-up fix, a fresh test, a `minor` label. Treat a stale summary
as a broken build: a reviewer who reads it and finds different code in the diff
has lost the ability to trust any of it. Same voice rule as the docs — normal
prose, written for someone who has not read this conversation. Rewrite the
affected section rather than appending "EDIT:" notes; the body is a description,
not a log.

**Arm the usage-limit restart first, because it cannot be armed afterwards.** Once the session reaches its
quota it can make no further calls, so a restart scheduled "when the limit hits" is never scheduled. Instead,
the first thing a session does on long work is arm a `send_later` restart for five and a half hours after the session
starts, so it lands after the next quota block has begun rather than before it (a quota block is five hours,
and a restart set for exactly five fired while the limit was still in force), and keep one armed for as long
as the work goes on: when it fires while the session is still working, re-arm the next one five and a half
hours ahead, and when the work ends, delete it. Its message says
what was in flight (rows, agents, branches, the tracker), so a session woken after a limit carries on from
the tracker rather than from memory. It needs no permission, under the same standing grant as the check-ins
below. A time the user gives for a particular restart replaces it for that restart.

**Unfinished agent work goes to GitHub every ten minutes.** A worker or reviewer that is stopped by a usage limit, a container reclaim or a restart loses whatever it had not committed and pushed, and its transcript lives only in the container. So whenever subagents are working on a branch of their own, the orchestrating session runs a background loop that, every ten minutes, (1) snapshots each agent worktree's uncommitted changes as a commit on top of the agent's HEAD and force-pushes it to `wip/<agent-dir>` — built from a temporary copy of the index (`GIT_INDEX_FILE`, `git add -A`, `write-tree`, `commit-tree`), so the agent's own index, worktree and branch are never touched, and skipping any tree holding `.env`, credential or secret files — and (2) pushes the agents' gzipped transcripts and the orchestrator's briefs and state notes to a transcripts branch, refusing any file that holds a token or the user's email. (3) rebuilds a **hand-off branch for every open tracker row**, `wip/<row>-handoff`: the row's own branch at its current head plus one commit adding `_handoff/<row>/`, which holds a `README.md` saying where the row stands, what comes next and which user rulings bind it; `transcripts/` with the gzipped transcript and `.meta.json` of every agent that worked on the row (builders, reviewers, fixers, the spec writer); `notes/` with its briefs, fix briefs, review reports and rulings; and `logs/` with the small logs, probes and mutation scripts of its rounds. Each tracker row names its hand-off branch, so a new session, or a different assistant, picks the row up from GitHub alone. The folder is deleted before the row's pull request opens. A row the user pauses (moved to a later pull request) keeps its hand-off branch, and its tracker row says so.

(4) pushes the test-run records of the last two days, those of runs still in progress included, so a run cut off loses at most the results since the last pass (`.results`, `.collected` and `.mem` under `${TMPDIR:-/tmp}/allwell-test-reports`, §2), one gzipped file per record, as a single commit force-pushed to `wip/test-reports-<session branch>` (the main checkout's branch without its `claude/` prefix, so each session has a branch of its own and sessions running at the same time never overwrite one another's records), so a container restart or a cleared `/tmp` does not take with it what `ALLWELL_RESUME=1` resumes from. After such a restart, copy back any record the container lacks before resuming a lane: `git fetch origin wip/test-reports-<session branch>`, then for each file in `FETCH_HEAD` that is missing locally, `git cat-file blob FETCH_HEAD:<name>.gz | gunzip -c` into the reports directory, never over a record that exists.

The loop is `scripts/backup_loop.sh`. `.claude/hooks/session-start.sh` starts it detached in every cloud session, so it is already running when the first agent starts and comes back by itself after a container restart; it does nothing while no agent worktree exists. `scripts/backup_loop.sh --status` says whether it is running and when its last pass ended. **Do not maintain the loop's lists by hand.** The worktrees it snapshots are found by globbing `.claude/worktrees/*`, and it saves every agent's transcript whatever its task is named. A hand-edited worktree list was once broken by an append to the wrong line; the loop then died, and for ten hours nothing was saved while it was believed to be running. So check that the loop is alive, and that its newest `wip/` push is minutes old, whenever you report status. A finished row is still pushed by the agent itself to its own branch; the loop is for what is not finished yet. Nothing that took more than a few minutes of wall time may exist only in a container.

**When the backup branches are deleted.** Each kind has a condition that can be checked, and nothing is deleted on a belief.
- `wip/<row>-handoff`: once the row's work is on `main`, meaning its pull request has merged and `git merge-base --is-ancestor <row branch head> origin/main` succeeds. First copy its `_handoff/<row>/transcripts/` to the long-lived `zstack/agent-transcripts` branch, so no transcript is lost. A paused row's hand-off branch (for example `wip/r18-3d-view`) follows the same rule when its own pull request merges.
- `wip/<agent-dir>` snapshots: once that agent has finished and what the snapshot holds is captured elsewhere. That means every file the snapshot changed against its parent has the same content on a branch that contains that parent (the row's branch or `main`), or the row was abandoned and the tracker says so. A snapshot of a worktree that is still in use is never deleted.
- Who deletes them: the session that merges the pull request, in the same step that deletes the tracker. A check-in sweeps anything left over, applying the same checks.

**Scheduling your own check-ins is pre-authorized.** `send_later` (and the
equivalent self-wakeup tools) needs no permission — standing grant, never ask.
Cancelling one you no longer need (`delete_trigger`) is part of the same grant.
Both are allowlisted in `.claude/settings.json`, under every spelling of the
MCP server name the session may use, so the harness shouldn't prompt either.
Use it freely to re-check a running CI job, a queued workflow, or an open PR,
and re-arm it as often as the work needs. A silent re-arm is the correct move
when nothing has changed: don't narrate a wake-up that found the job still
running. Delete the trigger once the work it watched is finished — a merged PR
does not need an hourly wake-up.

Project settings only apply once the harness trusts them; a remote session that
still prompts is loading none of the file. The fix there is the same allowlist in
the user-level `~/.claude/settings.json`, which needs no trust step.

**What a PR subscription tells you, and what it never will.** After opening a PR,
`subscribe_pr_activity` delivers GitHub events into the session that subscribed.
Some kinds of trouble arrive as events and some never do, and the ones that never
arrive are exactly the ones that leave a PR broken while the session believes
it is watching it.

- **Usually arrive within seconds — but not reliably:** a check run finishing
  (red or green), a review or review comment, and the PR being merged or closed.
  CI here runs as GitHub Actions jobs, which are check runs. On PR #1302 the
  first run's three failed jobs were delivered within ten seconds of failing;
  the second run's three failed jobs, 25 minutes later, were **never
  delivered**. Between the two, the session's worker had been restarted
  (`get_session` showed `worker_epoch` 3), and events that fire while a worker
  is being replaced can be lost outright: `ReadNotifications` afterwards
  reported nothing queued. So treat a CI event as a fast path that usually
  works, never as the only way you find out how a run ended.
- **Never arrive as their own event: merge conflicts.** GitHub sends no webhook
  when a PR *becomes* unmergeable because something else landed on `main`. It
  works out mergeability lazily, only when someone asks, and the harness's
  mergeability notices are best-effort. On this repository that is the common
  case, not an edge one: several sessions merge PRs into `main` on the same day,
  and the version-bump bot pushes to `main` after every merge, so a PR that was
  clean when it opened can conflict an hour later with nothing announcing it.
- **Also silent:** CI reported through the commit-status API rather than as
  check runs, pushes to the branch by someone else, a lost delivery, and any PR
  this session is not subscribed to. A PR's events go to **one session at a
  time**: if another session already holds the subscription, this one is told
  so and receives nothing, and a session that never subscribed gets nothing at
  all. Subscribe in the same turn the PR is opened, and read the subscription
  result rather than assuming it worked.

So the subscription is a fast path for CI and reviews, and nothing more:
**knowing how a run ended, and whether the PR still merges, is your own job,
and the check-in is how you do it.**

- **While a PR's CI is in flight, the hourly check-in covers it** (§2,
  *Waiting on a long run*): every push to an open PR arms one 60 minutes ahead
  unless one is already armed. CI ends in about 20 minutes, so that one check-in
  finds it finished. Read the check runs yourself then (`gh api
  repos/{owner}/{repo}/commits/{sha}/check-runs`, or `pull_request_read` with
  `method: "get_check_runs"`), whether or not an event arrived.
- **When a session resumes or is compacted**, first call `ReadNotifications`,
  then re-call `subscribe_pr_activity` for each open PR — it is idempotent, and
  it reports when another session holds the PR — then read each PR's check runs
  and merge state directly. Anything that fired during the restart may be gone.
  `.claude/hooks/resume-check.sh` prints these steps into the session's context
  on every `resume` and `compact` (ARCHITECTURE.md §10.6), as `[resume-check]`
  lines; when they appear, do them before anything else.
- **Once CI has finished and nothing else is in flight, arm nothing.** A
  conflict that `main` creates later is then found at the next PR event, the next
  resume, or when the user asks: read the merge state at each of those, and again
  before telling the user a PR is ready to merge.

At each check-in, and at the start of handling *any* PR event, read the PR's
check runs and merge state before anything else:

1. `pull_request_read` (`method: "get"`) and read `mergeable_state`. `dirty` is a
   conflict. `unknown` (or a `mergeable` of `null`) means GitHub has not worked it
   out yet — the read itself starts that, so read again a minute later rather
   than treating it as clean. `unstable` means mergeable but some check is not
   green, which is a CI question, not a conflict. `clean` is clean.
2. Confirm it locally, because the API's answer can lag a push to `main`:
   `git fetch origin main` and then `git merge-tree --write-tree HEAD origin/main`,
   which prints conflicted paths and exits non-zero on a conflict without
   touching the working tree.
3. On a conflict, merge `origin/main` into the branch and resolve it per the
   paragraph on conflict markers above, run what the resolution touched, and
   push it as one round.

A check-in that finds nothing new re-arms without a message while something is
still in flight, and is the last one when nothing is. When CI fails on a runner problem rather than on the code (an
outage before any test ran — Ubuntu's own mirrors being unreachable is the one
seen here, and `scripts/install_qt_system_libs.sh` now routes around that one), note it once on the PR and re-run the failed
jobs once; GitHub refuses a re-run while any job in the same run is still in
progress, so re-run when the last job has finished. Before calling it a runner
problem, check another open PR's checks from the same window: if it failed the
same step the same way, the outage is not yours. When it persists past the one
re-run, stop re-running, which only bills more runs that fail the same way, and
tell the user what is blocked and on what.

**Pull requests do not bump the version; `main` does, after each merge.**
`.github/workflows/version-bump.yml` runs on every push to `main`, bumps
`version.py` by one increment (`scripts/bump_version.py`) and commits it back as
`github-actions[bot]`. The increment comes from the merged PR's labels: patch by
default (fixes, docs, tooling, small features), `minor` for a new tab or a
workflow change users must relearn, `major` only when a human applies it —
never yours to choose. So leave `version.py` out of the diff, and label the PR
`minor` when it warrants one.

The reason is cost. When every PR carried its own bump, any two PRs open at once
edited the same line: the second to merge either conflicted or landed with no
increment of its own (seven of the 34 PRs merged between 2026-10-28 and
2026-10-31), and each repair re-ran the whole of CI for a one-line change. After
the merge there is nothing for two branches to disagree about. A push that moved
`version.py` itself — a deliberate hand-set version — is left as set and not
bumped again. The bot's commit is pushed with the workflow's own token, which
starts no further workflow, so it neither loops nor re-runs CI.

The version is **one line** — `version.py::__version__`, which the title-bar pill
and the PyInstaller spec read. The docs state no version at all; they write
`<version>` and point at `version.py`, and
`tests/test_doc_version_sync.py` fails on any version literal outside a short
allowlist of third-party pins. That is deliberate: with more than one branch
open at a time — the normal state here — a version repeated in four files
collides in four files on every rebase, and resolving those conflicts is itself
a way to lose unrelated prose from the same file.

ARCHITECTURE.md still must not say *when* something landed, either — no
`(vX.Y.Z)` markers, no "new in". Same test.

**Another session may be in your files.** Twice in one session a PR landed on
`main` touching the same widget being edited here. Git merged both cleanly and
CI then went red on *semantics*, not conflicts: the other change made an
uploaded well hold a full dial, and a test written here asserted the previous
empty one. Fetch `main` and read `git log origin/main -- <the files you are
about to touch>` when you start **and** again before you push. A clean automatic
merge is not evidence that two changes agree.

**Never `checkout -B` a branch whose PR is still open.** Restarting the branch
from `main` is the right move only once its PR has *merged*. Doing it with the
PR still open silently drops the commit under review; it survived only because
it had already been pushed. Check the PR's state first, and while it is still
open, stack onto the branch and update the PR description instead.

**A stacked PR needs its retargeting condition stated when it is opened.**
Basing a PR on the branch below it keeps each diff to its own section, which is
worth having — and it only lands correctly if every PR above the one that
merges is then **retargeted to `main`**. GitHub retargets automatically *only
when the base branch is deleted*; a base branch that merges and survives leaves
the PR above it pointing at a branch `main` no longer tracks. Three PRs merged
that way here in one minute, and two of them — an entire feature each — landed
on intermediate branches rather than on `main`. Nothing was lost, because
everything was pushed, but recovering it took a fourth PR and a hand-resolved
conflict against work that had reached `main` in the meantime.

So when opening a stacked PR, write the condition into its own body: *this
targets X rather than `main`; once X merges, retarget this to `main` before
merging it.* Then check the base before merging, not after. The cheaper
alternative is worth weighing each time — basing on `main` and accepting that
the diff includes the branch below.

Two things that make the failure quiet, both worth checking directly. The merge
event says "merged" either way, so the notification is no evidence the work
arrived; verify with `git cat-file -e origin/main:<a file the PR added>` rather
than trusting the event. A stacked PR that merges into an intermediate branch
also gets no version bump, because the bump workflow runs on pushes to `main`
only; it gets one when the intermediate branch reaches `main`.

**A failing test may be asserting the bug.** Two tests broke in one session
because the behaviour they pinned *was* the defect being reported — a dial that
reverted to "computed" the moment a download finished, and a dial shaded
identically to a plain well. Before adjusting a tolerance or an expected value,
read what the test was *for*: if it encodes the reported symptom, rewrite it
around the report and say so in the commit. Loosening it would have left the
next regression unguarded.

## 6.1 A plan is a document on disk, or it does not exist

This one has cost more than any bug in this file. A 177-finding review was
worked across eight pull requests, and at the end I reported the tail complete.
A reconciliation pass against the tree found 42 items still owed — a quarter of
the review — including three rated High. Nothing had gone wrong in the code.
What went wrong is that the state of the work lived in conversation, and
conversation is compacted, summarised and eventually lost, while my confidence
that the work was finished survived all three.

The failure mode is specific and it recurs: **progress reported from memory is
progress reported from the parts of the work that were memorable.** The items
that get fixed are vivid; the items skipped because a file looked untouched, or
because a theme was reached at the end of a long session, leave no trace at all.
There is nothing to notice their absence with, so the summary reads complete and
is believed.

So, for any body of work with more than a handful of items — an audit, a review,
a migration, a sweep:

1. **Write the tracker before writing any code.** One row per item, with a state
   and a place. It goes in `_Docs/Markdowns/` (§5's sanctioned exception) so it
   survives a compaction, a new session and a different assistant. A plan that
   exists only in a reply is not a plan.
2. **Update the row in the same commit as the fix.** Not at the end of the
   session, not in a batch, not "once CI is green". A tracker updated in
   arrears is a summary, and summaries are what failed here.
3. **The tracker's counts are derived from its own rows, never typed.** If the
   header says 12 done, twelve rows say `done`. A hand-maintained total drifts
   from the rows within a day and is then the most confidently wrong line in the
   file.
4. **A row goes to `done` only with evidence** — the test that pins it, watched
   failing without the fix (§7.7 #2). "Implemented" is not `done`; `done` means
   the defect can no longer recur.
5. **Report completion from the tracker, not from recollection.** When asked
   whether the work is finished, read the file and answer from it. If the answer
   is "I believe so", the honest answer is "I have not checked" — say that
   instead, then go and check.
6. **Reconcile before claiming the whole body is closed.** Re-read every original
   item against the tree, not against the tracker and not against the report's
   line numbers, which will all have moved. The reconciliation is cheap and it
   is the only thing that catches an item that was never started.
7. **Delete the tracker in the PR that closes its last row**, and say in the body
   that it is gone. A tracker left behind at zero outstanding becomes a stale
   document claiming work is owed.
   **A tracker states its cost before the work starts**: a `## Scope` section with `Smallest:` and `Full:` versions,
   each with a wall-time estimate, and the user's `Choice:`; an `Estimate:` line; a `Depends` column; and a
   `Critical path:` line naming the longest chain of rows (`tests/test_trackers_state_their_cost.py`).
   **A row about data says what is in it first** (§6.4 #4): a row whose Item or What mentions a dataset, sample, archive
   or fixture carries a `Data checked:` note, saying what was measured and the date, before it leaves `open`. The same
   test holds it.
8. **Once the user has asked for parallel workers on a tracker, keep them on
   it.** When a round of workers reports, merge it, and in the same turn start
   the next round on the rows that are now unblocked and do not share files —
   do not let the workers sit idle while a verification run of the last round
   goes on. The run checks what was merged; the next round builds on top of it,
   and a failure the run then finds is fixed on the branch the next round
   merges into. Hold a round back only when the rows left all depend on what
   the run is checking, or when the container cannot take another test run
   (§2: workers share its CPUs, so each runs its own selection, the gate
   queues the heavy ones, and none runs the whole lane). Say which rows each
   worker has, and why the rest wait. This is the exception §7.2's "default to
   inline" makes room for: the user chose the spend, so idling the workers
   saves nothing they asked to save, and costs them the time.

An item that turns out not to be a defect is `declined` with the reason written
at the site *and* in the row — never silently dropped, because a dropped row is
indistinguishable from a forgotten one, which is exactly the confusion this
section exists to prevent.

**Each finding is a hypothesis about the tree as it stood when it was written,
and the tree has moved since.** Rows are worked over days while the branch keeps
changing, including by the fixes to earlier rows. One row here read "this module
has one importer and four functions with no user"; measured against the tree it
had two importers, and blanking each public function in turn took twenty-four
tests down between them. Two of its six claims were true and were fixed. So
reproduce a finding before fixing it — the same rule §7.3 #3 applies to
"did I break this?" — and when a row is part right, record what was measured
alongside what was fixed. Writing "declined, the module has two importers" is
worth more than a closed row, because the next reader can tell a finding that was
answered from one that was waved away.

## 6.2 Worker rounds that converge

On the Z-stack tracker, rows took four to six implement-and-review rounds each: K9 six, R17a and R32 four or more.
Almost none of the findings were defects an earlier review had missed. Most were created by the previous round's own
fix (the code that announced a removed criterion overwrote itself when two were removed; the fix that outlined cells
on other planes scanned the whole label volume on the UI thread; the rewrite of a plane check broke on a strided
volume), or by a ruling that arrived after the build had started. Each round is a build of several minutes and a
review of several more, run one after the other, so a row that bounces five times costs an hour and a half of wall
time for work that one careful round could have done. Four habits make a row converge in one or two rounds:

1. **A worker applies a done-checklist before it reports, not the reviewer after.** Write it into every
   implementation and fix brief:
   - every new branch of the code has a test that fails when the branch is broken: the worker runs
     `python scripts/diff_mutants.py` on the committed row and pastes its last line, and each `SURVIVED` line has either
     got a test or a sentence saying why losing that statement changes nothing. It deletes statements, negates
     conditions and empties returns; a wrong constant or a swapped argument is still broken by hand;
   - the fixtures are ones where right and wrong answers differ (§7.8 #2) — for this codebase that means an uneven Z
     cut, a strided volume, two or more of whatever the code loops over, nothing selected, a missing pixel size, a
     group mode with a stale selection — never only the even, single, happy-path input;
   - no volume-sized or every-well work runs on the UI thread;
   - the guard family runs as a set, with the touched files and `ruff check .`;
   - any new user-visible string is listed in the report, so the reviewer reads it (this user has pre-approved wording, so
     no row waits on an approval; another user may not have).
   Without the checklist a fix brief that says "fix findings 1 to 5" is read literally: the worker fixes exactly those
   five and never asks what its new code can break, and the second-order defect becomes the next round's finding.
2. **The first review is exhaustive.** Ask the reviewer to list every finding it can, including the inputs it did not
   try and the behaviours with no test that would fail if they broke — not to stop at the blocking ones. A review
   that reports one blocking finding per pass turns one hour of reading into four rounds of building.
   A review reads the diff and the files the diff calls, not the whole feature, and works within a budget. Reviews
   took 33% of the tokens of the session §6.4 describes, 286 of them, and single reviews reached 10–14M weighted
   tokens (input 1, cache write 1.25, cache read 0.1, output 5). Brief every first review with this, filled in:

   ```
   Review <row> on <branch> at <commit>. It claims: <the row's What and Evidence, two or three sentences>.
   Read: `git diff <merge base>..<commit>`, and the definitions that diff calls or changes. Not the rest of the
   feature; if a finding needs more, name the file and say why before opening it.
   Run: `python scripts/diff_mutants.py`, instead of breaking code by hand, then the test files the diff touches.
   Do not run the whole lane.
   Report: every finding you can support, each with file:line, the input that goes wrong and what comes out, blocking
   or not; every SURVIVED statement that needs a test; what you did not check.
   Budget: 3M weighted tokens (about 30 minutes). If you reach it with work left, report what you have, say what is
   left and what it would cost, and wait for an answer.
   Work, run and read only inside your own worktree.
   ```
3. **A row that has bounced twice gets its next fix round from Opus, not Sonnet** — and the reviewer who found the
   defects, which already holds the code in context, is the cheapest Opus to give it to. A fresh reviewer then checks
   that round.
4. **Ask the user's rulings before the build starts.** Read the spec for every decision the user must make (a wording,
   a behaviour where two readings are defensible, a scope question) and ask them together before the worker starts.
   A ruling that arrives mid-build is a round spent building the wrong thing.

Do not hold rows that depend on an unfinished row when the caps leave workers idle. Base the dependent row on the
unfinished row's branch head and merge its later changes in; R17b, R30 and R31 sat waiting for R17a's acceptance with
three worker slots empty before that was corrected.

## 6.3 Running a night of parallel work without hurting the user

One night on the Z-stack tracker went wrong in ways no test could catch, because each mistake was the coordinator's
and not the code's. The work moved, but the user paid for it in CI money, in time and in having to step in. Each habit
below answers one of those mistakes.

1. **An open pull request receives one push per verified round, and nothing in between.** PR #1419 was opened as soon
   as stage 2 had something in it, against §6's "open it last", and then took tracker notes and CLAUDE.md edits one
   commit at a time: 30 billed CI runs in a day, most of them documentation-only. The session's Stop hook, which asks
   for unpushed commits to be pushed, was read as a reason to push to the PR. It is not: push interim work to a branch
   with no PR (`<branch>-wip`), set the local branch's upstream to it (`git branch --set-upstream-to=origin/<branch>-wip`)
   so the hook is satisfied there, and push to the PR's branch only when a round is done and verified.
2. **A decision you have announced is made; do not ask it again.** Having told the user interim work would go to a
   backup branch, the coordinator then asked whether to close the PR instead. Asking again what was already settled
   reads as not having listened, and spends the user's turn on nothing.
3. **Before starting parallel workers, list what they share and make each shared thing safe first.** Three agents and
   a coordinator shared one container: pytest's numbered temp directories, memory, and one another's checkouts. The
   failures came in that order: a worker cleared temp directories it believed were its own and wrecked a reviewer's run;
   simultaneous lanes ran the container out of memory and the kernel killed workers of runs that had done nothing
   wrong; one agent ran tests from the coordinator's checkout instead of its own worktree. Each rule was written after
   its damage. `scripts/test.sh` now enforces the first two (per-run `--basetemp`, the container-wide gate — §2); the
   third is a line in every brief: *work, run and read only inside your own worktree.*
4. **A safeguard enforced in code beats one written in a brief.** The gate first lived in a wrapper script the agents
   were told to use; an agent whose worktree predated it ran ungated within the hour. Put the safeguard where every
   path goes through it — the test runner — and merge it to every branch the workers build on.
5. **Never rewrite a script while processes are running it.** Bash reads a script as it executes, so a process waiting
   in a loop of the old file resumes at its old byte offset in the new one. The gate script was rewritten in place
   while runs were waiting in it, and one had to be killed with the user's permission. Write the new version beside the
   old one and `mv` it over, which replaces the file while running shells keep the old one open.
6. **A gate must be measured against the work it holds back, not only against the failure it prevents.** The first
   gate gave every heavy run the whole container, and four runs then queued behind one 25-minute page tour with 14 GB
   free. Weigh each run by what it uses (§2), and after adding any throttle, look at the queue it creates.
7. **Every worker runs what CI will run before reporting.** Implementers and reviewers both ran hand-picked sets — one
   round passed 1,748 chosen tests and failed six whole-tree `_repo_scan` guards that CI runs on every change. Before an
   implementer reports and before a reviewer accepts, run the branch's own fast-lane selection: `scripts/test.sh` with
   no file arguments, which includes every whole-tree guard. Rows were bouncing three and four times; this is one of the
   reasons.
8. **Estimate from the measured rate, including the failure rate.** ETAs given that night assumed rows would pass their
   next review, while the record showed nearly every review rejecting. Take round durations and the bounce rate from the
   agents' recorded run times and the state log, give a range, and say what moved it since the last estimate.
9. **A status update has one shape.** When the user asks for status, or a scheduled status check-in fires, answer in
   this form and no other. Give every time in the user's time zone (Pacific for this user). Open with a single line,
   "Status at <time>:". Then a table with one row per tracker row that is in progress or waiting, plus the finished
   rows since the last update, with the columns **Row** (its id and a few words naming it), **Where it is** (the step
   and any commit, measured, never remembered), **Next** (the step after it, with its usual duration) and **Expected**
   (a time or time range). Paused rows get one line naming their hand-off branch. Under the table, a **Machine
   state** list: the test-gate slots, the disk free, and the backup loop's last pass. `python scripts/fleet_status.py`
   prints that form with every cell a file on disk can answer; add the tracker rows' names and what only the agents'
   reports say. End with one line on what a
   rejection would add, and say what moved the ETA since the last update. Read every cell from the worktrees, the
   reports and the record at the moment of writing.

## 6.4 Build what was asked for, at the cost it is worth

The request was "a quick way to download test or demo movies for a diagnostic run". It took more than twelve hours of
wall time and a large share of the user's quota. The code that came out was correct, and almost none of the cost was
in writing it. Every cost below was a choice made by the coordinating session, and each one is a rule now.

1. **Offer the smallest version that does the job before planning a large one.** The user asked for a tracker
   written "with the help of a UI expert and an expert software architect". The experts were briefed with no budget,
   so they designed everything a full feature could hold, and all of it was then built: a resumable downloader with
   cross-process locks, an offline renderer, an answer-key checker, three samples, licence research, presets measured
   on real data, a page with nine card states, three entry points and an Analyze strip, in eleven rows. A one-page
   version (one card per sample, download, open in Analyze) would have met the request in an hour or two. Before a
   design is turned into rows, put the smallest workable version and the full design side by side, each with a
   wall-time estimate, and let the user choose. An expert's design is a menu, not an order. When the user asks for an
   expert's help, they are asking for a better plan, not for a bigger one.
2. **Changes to the harness or CI go in their own small pull request, first.** The downloader row edited `ci.yml`,
   `slow-lane.yml` and `tests/_lanes.py` (cache keys and a lane trigger). `scripts/lane_needed.py` answers ALL for a
   harness file, so from then on every row branched from it ran the whole fast lane, about 23,000 tests, on every
   round, and test selection saved nothing for the rest of the night. Land that kind of edit on `main` by itself
   before the feature branches start, so the feature's rows are selected normally. `scripts/preflight.sh` and CI's ruff
   job both fail a branch that mixes the two (`scripts/change_scope.py --harness-gate`); where they must land together,
   set `ALLWELL_HARNESS_WITH_FEATURE=1` for preflight and give the pull request the `harness-with-feature` label for CI.
3. **Count what a test round costs before choosing who runs it.** With `ALLWELL_TEST_WORKERS=1`, which keeps several
   workers from running the container out of memory, a whole fast lane took 60 to 100 minutes. Several hit an agent's
   90-minute shell limit and needed `ALLWELL_RESUME=1`. With four rows each taking a build round and a fix round, that
   was most of the night spent on waiting, not on work. A row's worker runs its own selection (`scripts/test.sh` with
   no file arguments, which selects when nothing in the harness changed), and the whole lane runs once, on the
   integration branch, before the pull request. If the arithmetic says a row will spend more time testing than
   building, say so in the plan.
   **On a shared container, run one heavy lane at a time with several workers, not several lanes with one each.**
   The same fast lane takes about four minutes with four workers on a quiet container (§2's timing table) and took
   60 to 100 minutes tonight, each with one worker beside two or three other lanes. Several lanes at once do not
   finish sooner than the same lanes one after another, and each one waits longer for its result. `scripts/test.sh`
   queues them now (§2).
4. **Find out whether the data is fit before building around it.** The worm-embryo sample was downloaded, converted,
   given a preset and wired to the page by three rows before a measurement showed it has no nuclei to count. The best
   settings found the polar body. The replacement then took a research row and a build row of its own. For anything
   whose value depends on its contents (a sample dataset, a fixture, a benchmark), run the ten-minute check of what it
   contains first: download it, segment one frame, compare with the truth.
5. **Rows that only run in a chain are a schedule, not parallel work.** D7 and D8 waited on D6, D10 on D8, and D11
   arrived late. Six agents in flight did not shorten a critical path that ran through nearly every row. Order the
   rows by what blocks what, build stand-ins (fake archives, stand-in presets) so the dependent rows start at once,
   and say how long the critical path is before claiming parallel workers will speed it up.
6. **Re-estimate out loud when the estimate moves.** The first plan had no wall-time figure at all, and the user
   learned the cost from the clock. Give a figure with the plan. When the expected finish moves by more than half
   again, stop and tell the user what moved it, and offer to cut scope, instead of folding the delay into the next
   status table.
7. **A first review that rejects every row means the build briefs are missing something.** Every row (D1/D2, D3/D4,
   D6, D7, D8) was rejected once. The findings were real: a half-made sample that could never be prepared again, a
   detection box that overrode the preset, tests that a mutation left green. §6.2's done-checklist was in every brief,
   and the builders reported mutations they had run, but they never mutated the branches the reviewer later found
   untested. After the second row rejected for the same kind of finding (tests a mutation leaves green), the brief for
   the next row should have named that kind of finding explicitly, together with the reviewer's mutations to repeat.
   Make the rest of the briefs say what the earlier reviews found.

## 6.5 Parallel work: the user's standing preferences

§6 to §6.4 explain *why* parallel work is run the way it is. This section is the short list of *what to do*, so that a
session starting parallel work on a tracker does not have to infer it from those histories. Each item says where its
reasoning lives. Where an item is a default the user has not yet ruled on, it says so; ask once, before the first
round, and record the answer here.

1. **Who does what.**
   - **Builders are Sonnet.** One worker per row, each in its own worktree under `.claude/worktrees/<row>` on its own
     branch (§6.3 #3).
   - **Every review is a fresh Opus agent**, briefed with §6.2 #2's template, never a Sonnet one and never the builder
     reviewing itself.
   - **A first fix round goes back to the builder**, which still holds the code in context.
   - **A row that has bounced twice** gets its next fix round from Opus, best the reviewer that found the defects, and
     then a fresh Opus review (§6.2 #3).
   - **The coordinating session builds nothing itself.** It writes briefs, merges, keeps the tracker and reports.
2. **How many at once.** Run every row that is unblocked and shares no file with another running row. Default, not yet
   ruled on by the user: at most four builders at once, which is the test gate's slot count (§2), plus their reviewers,
   and under ten agents in all. A row that depends on an unfinished row starts on that row's committed head instead of
   waiting for its review or merge (§6.2, last paragraph); when two rows write the same file, the second starts once the
   first has committed the file's new shape.
3. **Never idle.** When a round reports, merge it and start the next round in the same turn (§6.1 #8).
4. **Every brief carries** §6.2 #1's done-checklist, the line *work, run and read only inside your own worktree*, the
   rule that tests go only through `scripts/test.sh`, and what earlier reviews of the same tracker found (§6.4 #7). Keep
   the shared part of the briefs in one file that every brief points to, rather than pasting it into each.
5. **Before the first worker starts**, in the same turn:
   - arm the usage-limit restart (§6);
   - start the ten-minute backup loop (§6), which pushes to `wip/` branches;
   - arm the hourly check-in (§2, *Waiting on a long run*);
   - write the tracker's *How the work is run* section: rounds, branches, models, backups.
6. **Status and ETAs** use §6.3 #9's shape, every time in **Pacific time**. Re-estimate out loud when the finish moves
   by more than half again (§6.4 #6).
7. **Pushes and pull requests** follow §6 and §6.3 #1: row branches push freely while no pull request is open; a
   harness change (CI, `tests/_lanes.py`, `scripts/test.sh`) is its own pull request first (§6.4 #2); the tracker's
   main pull request opens last, after the whole lane.
8. **Leave the session's title alone.** Never rename it, whatever the work becomes.

## 7. Diagnosing a wrong number

A plot that draws the wrong value — or quietly draws nothing — is almost never a
plotting bug. Work the chain from the data outward, in this order, before
proposing a cause:

1. **Read the run's own failure records first.** The pipeline persists a full
   traceback per failed FOV-group to `<output_dir>/errors/<well>_<fov>_pid<N>.txt`
   and shouts PARTIAL warnings in the run log. When wells or fields are missing
   from the results, that directory usually names the reason outright — exception
   type, well, field, timepoint. Check it before reading any application code.
2. **Verify which input the code actually reads.** For the in/out layout the
   pipeline segments from `in/<well>.zip`, never the sibling `in/<well>/` folder
   (`process_microscopy.process_well_zip_task` → `find_image_groups_in_zip`).
   Reasoning about files the run never opened wastes a whole cycle.
3. **Separate "not computed" from "computed as zero".** Most silent-wrong-number
   bugs here are that conflation: a spread with one replicate, a mask that could
   not be resolved, a scan that came up empty. Zero is a measurement; undefined
   is not. If the code stores `0.0` for something it never computed, that is the
   bug, whatever else is also true.
4. **Say what is established and what is inferred.** A mechanism found by reading
   code is a hypothesis until the data confirms it. State which is which in every
   reply — a plausible cause presented as a conclusion sends the user off to
   re-run a plate for nothing.

**The design rule these keep pointing at: degraded output must never be
indistinguishable from good output.** A partial run that writes a complete-looking
CSV, a cell that renders a different image than the one requested, a bar with no
whisker because nothing was computable — each was a silent substitution, and in
each case the software knew and did not say. When you add a path that can produce
less than it was asked for, make the shortfall visible in the artifact itself
(a marker, a count, a named placeholder), not only in a log line.

## 7.1 When a fix doesn't take

A fix that ships, passes its tests, and changes nothing the user can see is a
different failure from a wrong diagnosis, and it has its own habits behind it.
The staging rewrite took three attempts — the first fixed a neighbouring case,
the second added a fast path that could never be reached, and only the third
found the cause — and the same four mistakes produced all three.

1. **Run the code path; do not read it.** Every one of those attempts came from
   reading a function and reasoning about what it would decide. Not one ran the
   decision against a realistic input and printed the answer. A ten-line script
   that builds a fixture, calls the planner, and prints what it chose would have
   ended it at the first attempt. Reading tells you what the code can do; only
   running tells you what it does.
2. **Read your own instrumentation.** The counter that named the bug — a log
   line reporting how many members of each archive survived the filter — was
   added by the *first* attempt and went unread through the second. When a
   change adds a count, a ratio, or a per-item tick, that output is evidence:
   look at it on a realistic input before claiming the change works.
3. **Verify which branch the app takes, not which branch exists.** A fast path
   guarded by `if fluor_tokens is None` is worthless if the caller always passes
   a list — and the caller here is a GUI that hardcodes it. Trace inward from
   the real entry point (`analyze.run_spec._collect_run_spec` for an Analyze run)
   rather than outward from the function under repair. Describing an unreachable
   branch as the app's behaviour is worse than saying nothing.
4. **Fixtures must carry the mess of real data.** Well over a hundred remote
   tests passed at every step because every archive in them was built by the
   test, holding nothing but well-formed TIFs. Real archives carry `.DS_Store`,
   directory entries, AppleDouble sidecars, and files whose names parse to
   nothing. A corpus of clean inputs validates the happy path and tells you
   nothing else, and it will encode whatever assumption the bug is made of.

The bug class underneath it: **a domain predicate applied outside its domain.**
"Is this the requested channel?" was asked of every zip member, including the
ones that are not images at all. Everything unclassifiable answers "no", so the
whole set looks filtered. When a predicate partitions a collection, first decide
which items it is entitled to judge. Expect siblings — the same misapplication
sat in the zero-match guard and the incremental up-to-date check, so fixing one
in isolation would have traded a slow run for a silently wrong one.

## 7.2 The report usually contains the answer

A bug report from someone who has watched the software do the thing is primary
evidence. It outranks anything you infer by reading code, and it is the cheapest
evidence you will ever get — reading costs tokens the user pays for; asking costs
one turn.

The Image Table LUT bug took four rounds and three wrong diagnoses. The first
message said: *"showing 10 columns and four rows, changing the lut only updated
the first 24."* In a 10-wide grid, 24 is not a whole number of rows or columns,
which excludes every per-row, per-column and per-channel mechanism outright and
leaves a row-major prefix — the answer. That arithmetic took ten seconds and was
done on the fourth round.

1. **Do arithmetic on the reported numbers before opening a file.** A count, a
   grid shape, a ratio, a duration: factor it, divide it by the dimensions you
   were given, ask what it is a multiple of. Most reported numbers are structural
   and rule out whole families of cause for free. A mechanism that cannot produce
   the reported number is refuted before you read a line of it.
2. **Treat the reporter's word choice as load-bearing.** "Redraw" is not "draw";
   "updated" is not "rendered"; "sometimes" is not "always". When your diagnosis
   requires reading their word as a looser synonym, your diagnosis is probably
   wrong. Say which word you are relying on, so they can correct it early rather
   than after you have shipped.
3. **Ask about the artifact, not about the code.** They can see the screen; you
   cannot. Which axis holds what, what is actually inside the cells that misbehave,
   whether the affected region is contiguous or scattered, what the status line
   says — four questions like that closed this bug in one turn after three rounds
   of investigation had not. Ask them *first*, in parallel with the work that does
   not depend on the answers, not after the cheap explanations are exhausted.
4. **Never argue with an observation.** When the user says the cells were there,
   they were there. Re-deriving from code why they might not have been is not
   evidence, and making someone re-assert what they already told you is the most
   expensive thing you can do with their turn.
5. **Reproduce the reported number before changing anything.** The fix that
   finally worked began with a script that built the described grid and printed
   which cells changed: `24 / 40`, in the bottom-right block, matching the report
   exactly. Until your harness reproduces their number, you are fixing a bug you
   have not found.

**Subagents are billed to the user, and they start from zero.** A subagent
re-reads a codebase the parent already has in context, so dispatching one for
work in files you have already opened is pure waste with someone else's money.
Default to inline. Reach for an agent when the work genuinely spans files you have
not read, or when two independent lines of investigation can run at once — not as
a reflex, and not to feel thorough.

Two ways that went wrong here, both worth naming:

- **Never state a subagent's uncommitted working tree as fact.** I told the user
  two helpers "already exist" in the codebase; they had been written minutes
  earlier by an agent and were not on HEAD. Check `git show HEAD:<file>` before
  reporting that something is already there.
- **Overcorrection costs as much as the original mistake.** After being burned by
  CI failures I instructed agents to run every test file matching a grep, which
  pulled in **slow-lane full-app files** at minutes apiece. §2 asks for the guard
  family, the files covering the change, and the fast lane when the change is
  broad — a grep-wide sweep that drags in `loaded_app` tests is not a thorough
  version of that, it is the wrong lane.

**The habit underneath all of this:** when a user reports a symptom, the first
move is to restate their observation as constraints — this number, this shape,
this word — and check each candidate mechanism against those constraints before
investigating any of them. Investigation that has not been narrowed by the report
is just reading, and reading is what produced all three wrong answers.

## 7.3 Verifying the fix, and verifying the verification

§7.1 says run the code rather than read it. This is the next layer: the thing
you run to prove the fix can itself be wrong, and a check that cannot fail is
worse than no check because it is reported as evidence.

1. **A comparison that printed PASS on two empty files is not a pass.** An A/B
   script rendered the Review rail picker on this branch and on a worktree of
   `origin/main`, diffed the JSON, and printed `IDENTICAL`. Both runs had died on
   a `sizePolicy` repr before writing a byte, so the diff compared nothing to
   nothing. Check the exit status and that the artifact is non-empty *before*
   reading the verdict — a harness that fails open will happily confirm anything.
2. **Prove a new regression test fails against the pre-fix code.** Copy it into
   a `git worktree` of `origin/main` and run it there. The dial-colour test came
   back failing for `accent2` and `accent`, passing for `warn` and `success`,
   which did double duty: it proved the test bites, and it named exactly which
   state tokens the bug touched. A regression test written after the fix and
   never seen red is a hypothesis, not a guard.
3. **"Did I break this?" is a question with an experiment.** Two Batch Export
   bugs surfaced while checking a refactor and looked exactly like its
   regressions. A probe run inside a worktree of `origin/main` reproduced both,
   so they predated it by a long way. Reproduce on the base branch before
   calling something yours *or* pre-existing; the diff of the one function
   involved (`_apply_drag` was byte-identical) is corroboration, not proof.
4. **Check the platform API's semantics instead of recalling them.** The
   white-well bug was `QColor.lighter()`, which does not merely raise HSV value —
   once value saturates it *drops saturation*, lightening toward white. Two lines
   in a REPL settle that. I had reasoned confidently from the wrong memory in the
   same session I then measured it.
5. **A shared painter or helper has a blast radius: enumerate the hosts and
   measure one.** Fixing the dial's tone meant touching `_sphere_gradient`, which
   every lit well in the app goes through — fine, but it belongs in the PR body,
   not discovered later. The same change picked `role="rail"` for a panel plate;
   `"rail"` is the one role exempt from the size caps, and measuring both
   branches showed the plate reserving 389px against the old grid's 212, taking
   164px from the group list beneath it.
6. **Do not contradict the doc you wrote in the same commit.** That `role="rail"`
   choice sat a few hundred lines from a new ARCHITECTURE.md row explaining that
   the rail exemption exists *because* the rail picker is Review's primary
   interaction surface. When a change adds a rule, re-read the rule against the
   rest of the change. This one recurred: a module move updated a path inside a
   paragraph and left "It lives in `domain/`" four lines below it, because a
   string substitution feels like it cannot have semantic consequences.
   `scripts/rename_sweep_check.sh` runs the query that finds it (§7.5 #6).
7. **Search the history before building a remembered feature.** A report that
   Batch Export's Quick Setup "used to take an N for serial rows" turned out to
   be Sample Definitions' *Quick Replicates* (`Group along` / `Replicates per
   group` / `Order`, backed by `home.groups.controller.make_replicate_pairs`).
   `git log -S` across the plausible strings found no such control in Batch
   Export at any point. One question beat implementing the wrong thing.

**On self-review.** A fresh agent pointed at the pushed diff — told what the
change claims to do and asked to be adversarial — found six real defects in one
pass, including the `role="rail"` contradiction above and a stale-dial bug that
shipped invisible because no test looked at the plate after a run ended. Worth
doing by default on a diff that touches shared code, and worth reading its
"cleared" section too: it also proved the parts I was unsure of (a threading
question I had flagged to myself turned out not to be a race, because the wells
are partitioned disjointly).

**One refinement to §7.2.** That section says do arithmetic on the reported
numbers, and it is right — but a reported number can be incidental. "Stuck at
`Transferring… 92%`" pointed straight at the label, and 92 was then a dead end:
rsync's last progress line need not be 100%, so guaranteeing a terminal 100%
would have frozen the display at a rounder number. The number located the bug;
the *structure* around it (six writers, both clears inside end-of-run handling)
was the bug. Use the number to narrow, then ask what owns the thing.

## 7.4 What the code computed is not what the screen shows

§7.1 says run the code rather than read it. This is the gap in that: you can run
the code, read the value it returns, and still be looking at something the user
never saw.

1. **Assert the outbound call, not the computed value.** A well downloading on
   the run plate was reported as a pie that "filled to blue". `_well_color`
   returns green for a transfer in flight, and I checked it — twice — and twice
   told the user something that was not on their screen. The defect was that
   `set_well_transfer` pushed the *fraction* to the plate and never the colour,
   so the correct green was recomputed and discarded on every tick. Nothing
   inside the widget was wrong; the call to the outside was missing. For
   anything that renders, sends or writes, put the assertion at the boundary —
   spy on `setWellColor`, on the emitted line, on the argv — not on the
   derivation behind it. A test that reads the internal value passes happily
   while the screen stays wrong, which is exactly what the existing dial tests
   did: they asserted fractions, never the tones or colours drawn with them.
2. **A text heuristic reads paths, not just prose.** `classify_log_line` painted
   a benign note red because the *directory it named* is called `errors/`. The
   same function's docstring already recorded the mirror-image version — a clean
   run's summary reads "wells failed : 0", so a substring test for "failed"
   reddened it — and that lesson had been written down without being
   generalised. When a heuristic scans a whole line, enumerate what else lives
   in that line: paths, well ids, filenames, hostnames, a user's own text. Then
   let a line that states its own severity say so, and keep the guessing for the
   lines that declare nothing.
3. **A transform applied to both sides can erase the difference between them.**
   The progress dial draws two tones in the same pixels. `_lighten` blends
   toward white, which preserves the hue — the whole reason it exists — but it
   also compresses two tones *toward each other*, so the sphere's highlight
   quietly removed the distinction the dial is for. §7.3 says check what an API
   does; the extension is to check what it does to a **pair** of things that
   must stay distinguishable. Wherever one function is applied to both halves of
   a contrast, the contrast is an output of that function too.
4. **Prove the guard fails for the reason you claim.** §7.3 says run a new
   regression test against a worktree of `origin/main`. Mine failed there — with
   an `AttributeError` on a constant the fix introduces, having measured nothing
   at all. That is a false proof of exactly the kind §7.3 opens by warning
   about. Re-run against the old code's *own* values, and read the failure
   message to check it says what you expected it to say.

## 7.5 Sweeping, and the guards that hold a sweep

§7 through §7.4 are about one defect. This is the other job: changing the same
thing in a hundred places and writing the test that holds it. The test failing
quietly is the worse half, because it gets reported as proof.

Everything here came from one branch, all of it found by reviewers after the work
had been called verified — and four of the mistakes were rules already in this
file, broken in the session's second half on the Nth repeat of an operation.
§7.4 #4 was not forgotten: every guard *was* run against `origin/main`, but
somewhere around the sixth one "1 failed" started being accepted as proof
without reading the failure type. A rule you have to remember decays exactly
when you need it, and the decayed version looks identical from the outside.
Three of these are commands now. Run them instead of recalling them.

1. **Prove a guard with `scripts/prove_guard.sh <test_file>`, not by eye.** It
   builds a worktree of the base ref, carries across any `tests/` support module
   the guard imports, and fails unless the result was an `AssertionError` naming
   sites — reporting how many. Two of eight hand-made proofs were an
   `ImportError` and a `NameError` raised while formatting the guard's own
   failure message; both look like "it failed on main" in a terminal and both
   measured nothing. It also reports *passed on the base*, which means the rule
   already held and the test is a hypothesis rather than a guard.

   **Read the site count it prints against your own.** The proof measures the
   *guard*, not only the code: a sweep that converted three sites, proved by a
   guard that names two, has found a blind guard rather than an over-eager
   sweep. That is exactly how the CSV-dialog guard was caught reading only the
   string literals *inside* each call and walking past the one site that held
   its filter in a module constant — the site that had actually shipped. Any
   mismatch between the two numbers is a finding.

   **It cannot prove a guard over code that is new on this branch.** The base
   worktree has no such module, so it reports `NOT PROVEN (ImportError)` and has
   measured nothing — twice in one session I reached for it anyway. Before
   running it, ask whether the symbol the guard names exists on the base ref;
   when it does not, the mutation goes on HEAD instead, per §7.7 #2.

   **That proof expires, so it cannot be a CI check.** Once the fix merges, the
   rule holds on the base and the script correctly reports "passed on the base"
   for ever after — a CI step doing this would go red the day it merged. The
   durable half is `tests/test_guards_bite.py`: every guard is handed a
   synthetic file containing the violation it exists to prevent and must fire,
   then a clean one and must not. Add a case there when you add a guard, and add
   one for each evasion you find; the shapes already in it are the ones that
   really slipped past — the conditional `setFrameShape`, the aliased `QFrame`,
   the pixel literal wrapped in a `max()`, the `[0-9]` spelling of `\d`, the
   roster with a stray string in it.
2. **A hardened guard that passes on the first run has probably not been
   hardened.** A helper added to make the pixel guard see wrapped literals left
   the suite green, and green was read as success; the replacement string had
   not matched, so the helper was dead code and the guard still measured what it
   always had. Make it red on the case it used to miss, *then* fix the sites,
   *then* watch it go green.
3. **The scan surface is half the rule.** Three AST guards landed in one branch
   with three different ideas of which files to read, each blind exactly where
   another could see: the divider guard could not see `analyze/form_chrome.py`,
   which builds dividers, and the well-token guard could not see `pipeline/` or
   `process_microscopy.py` — the call sites `util/well_token.py`'s own docstring
   names as the reason the rule exists. Roots come from `tests/_repo_scan.py`;
   a guard that needs its own says why in the file.
4. **Report the count the guard produces, not the count your grep produced.**
   "Three copies of the plot-card roster" became five once the guard could see
   every module, and two of the missed ones carried the same six-of-eight
   staleness the commit claimed to be fixing. A headline number that came from
   your own search describes your search, not the codebase.
5. **Convert every sibling that answers the same question, including the ones
   spelled differently.** Five "is this directory a well?" predicates in
   `services/remote_runner.py` were converted and the six
   `glob("[A-H][0-9]*.zip")` calls beside them — several in the same function —
   were not. A glob is a predicate. The two then disagreed in both directions,
   so FOLDER-mode staging zipped `a1/` into `a1.zip` and could not find it
   again: source folder deleted, plate uploaded one well short, and the error
   blamed the filename schema. **Half-swept is worse than unswept**, because one
   function now holds two definitions of the same word and neither looks wrong.

   **Find the remaining siblings by searching for the concept, not for the
   symbol you just deleted.** Deleting a private helper and converting its
   callers leaves nothing to grep for, so the sweep reports itself complete: the
   CSV Save-As sweep converted the seven sites that called
   `export/service._ask_save_csv` and stopped, and grepping for the *string*
   `"CSV files ("` then found two more dialogs in two other features that had
   never gone near that helper. Search for what the code does — the API call,
   the literal, the shape — because the sites that most need converting are the
   ones that never shared a name with the thing being replaced.
6. **After a move, run `scripts/rename_sweep_check.sh <old> <new> [<old-dir>]`.**
   A path substitution leaves the bare basename in directory trees and layer
   diagrams, and leaves the sentence that now contradicts itself — §7.3 #6,
   broken again by exactly the mechanism it describes. The script runs both
   queries: the basename alone, and the old directory name within a few lines of
   the new symbol.

   **A rename with no symbol in it needs the same sweep and has no script.**
   When a function starts cycling over *lines* of wells rather than over wells,
   its name, its module and its call sites can all be untouched while every
   sentence describing it is now false. ARCHITECTURE went on saying `fill`
   "cycles values over the wells in the order given" for the rest of the
   session, in two separate rows, and only the final documentation pass caught
   it. After changing what a function *means*, grep the docs for the old
   concept word rather than for anything you edited.
7. **Measure the thing you are about to name.** An unnamed divider was reported
   as "3 px of near-white, three times the intended weight" and that went into
   ARCHITECTURE. It is a **1 px** line inside a frame that reserves 3 px for it —
   widget geometry described as ink — and several converted sites already pinned
   a height, so for those only the colour was ever wrong. Keep the method beside
   the number, especially before promoting it into the canonical map.
8. **Your own differential is the weakest evidence you can offer.** For the
   `fold_change` extraction the harness was mine, the fixtures were mine, the
   result was zero differences, and that was reported as equivalence. A reviewer
   with different fixtures found a real divergence: a shared helper had added an
   `isinstance` check the original site never had, which turns a `numpy.float32`
   spread into "no error bar" — §7's computed-as-zero-versus-not-computed, in
   the most numerically sensitive module in the app. Say what the fixtures were
   when you report it, and for numeric code get them from somewhere other than
   your own imagination. **No command fixes this one.**
9. **Measure member identity before planning a consolidation.** "These six
   controllers look alike" became a plan to share seven methods. Hashing each
   method's normalised AST across the six showed `_on_queue_requested` had six
   distinct bodies, `shutdown` six, `_on_finished` five, and one `_on_succeeded`
   a different signature — and `shutdown` was the one a naive base would have
   regressed silently, because the tool whose worker blocks in a subprocess read
   needs a different stop call. Estimating a consolidation by eye is the
   reading-not-running mistake wearing a planning hat. **No command for this one
   either.**
10. **Allowlist the site, not the file**, and pair every allowlist with a
    liveness test that fails when an entry stops describing a real violation. A
    colour allowlist justified by one file's icon-painter palette exempted every
    literal in that whole file.

    **Needing an exemption is first a claim about where the code lives.** A
    helper that reports which wells a variable grouping adds has to name the
    pooling function every tab is forbidden to reach for, because comparing the
    two poolings is its entire job — so it belongs in the module that owns the
    seam, next to the substitution, rather than in the controller that prints
    its sentence. Moving it made the exemption defensible and one line long.
    Before widening a guard, ask whether the guard is telling you the code is
    in the wrong place; when the answer really is "this site is entitled",
    exempt it by function name and write the reason twice — at the site and in
    the roster — because a bare name in an exemption list is indistinguishable
    from one somebody added to make a failure go away.
11. **Ruff's F821 is enforced, but it does not see everything.** Stripping an
    `app = ctx.window` bridge left `app` undefined in three functions and lint
    passed, because F821 was in the ignore list; it no longer is, and
    `tests/test_guards_bite.py` keeps it that way. Annotations still slip past
    it — every module carries `from __future__ import annotations`, so an
    annotation is a string that is never compiled — and so does anything only
    `symtable` can see. `tests/test_no_unbound_names.py` covers those. After
    deleting a binding, still AST-scan the touched files for names loaded but
    never bound in scope.

## 7.6 A control that exists is not a control that works

§7.4 #1 says put the assertion at the boundary. This is what happens when you
write that rule down, apply it to the values a figure draws, and never once
apply it to the widget the user has to touch to get there.

The per-sample control editor shipped unopenable. `_open_editor` wrapped its one
call in `with swallowed():` — `swallowed` is the call for *inside* an `except`
block, the context manager is `swallow` — so the `with` raised before its body.
Both routes into the feature go through that closure, so selecting
`Per-sample control…` left the plot in per-member mode with nothing to configure
it, and the `Edit…` link did nothing at all. It survived a lane of ~4,950 tests,
three adversarial review rounds, and a reviewer whose half of the diff contained
the line.

1. **Test that the button does something, not that the button is there.** Two
   tests came within one line: they built a `QComboBox`, called
   `_repopulate_control_combo`, and asserted the per-sample entry was present.
   Neither ever selected it, so `currentIndexChanged` never fired and the
   callback was never reached. Eighteen test files import that module and not one
   drives a widget a user drives. Asserting a control is *offered* is not
   asserting it *works*, and the gap between those two is where every callback
   bug in a Qt app lives.
2. **Testability bias picks the wrong seam, silently.** `open_pairing_editor(ctx,
   scope)` is one line to call; reaching it through the combo needs a built
   popover, a real widget registry and a stub bus — about forty lines of fixture.
   Every editor test took the cheap route, so every editor test entered one step
   past the bug. When the convenient seam is *underneath* the thing that is
   actually wired up, convenience is choosing what you cannot see. Pay the
   fixture cost once, in a file that drives the real control, and let the rest
   stay cheap.
3. **Guards get written for the last war.** Four AST guards landed on that branch
   — unbound names, tuple unpacking, Events-total isolation, the menu seam — and
   every one of them guards a class that had already bitten. The guard that would
   have caught this took two seconds to run and twenty minutes to write, and
   nothing prompted it because nothing had gone wrong that way *yet*. After
   fixing a defect, ask what *else* is decidable from the syntax tree in the same
   file, not only what just broke.
4. **Two helpers with near-identical names and opposite call shapes will get
   swapped.** `swallow` / `swallowed` here; `util/aw_safe` carries the same pair
   for the pipeline side. Nothing catches it — ruff does not type-check, and the
   failure is a runtime `AttributeError: __enter__` (a `TypeError` on 3.11) on a
   line that reads as correct code. `tests/test_safe_helpers_used_right.py` is
   the guard; it also caught a second live site nobody had reported, where
   `swallowed()` sat outside any handler and logged a suppressed failure, with
   `exc_info` and no exception in flight, every time a channel simply had no gate
   to draw.
5. **A reviewer reading for contracts will not find a typo in a wrapper.** Three
   rounds found twenty-two real defects between them — wrong denominators,
   half-swept predicates, labels that lied, layering, dead code — because that is
   what they were pointed at. None of them was a two-token substitution inside a
   suppression wrapper, because such a line is *plausible*: it parses, it reads
   right, and it is not where a reader hunting wrong numbers slows down. More
   reviewers would not have found this one. The remedy is mechanical (a guard) or
   behavioural (a test that presses the button), never another pair of eyes.

## 7.7 A branch that exists is not a branch the app takes

§7.6 is about a control that is offered and does nothing. This is its sibling
one layer down: a *decision* that is written, tested, documented and dead — and
then, once revived, one that reuses work it had no right to reuse. Both shipped
in the same branch, both survived a full local suite, and a reviewer found them
in one pass.

The re-attach feature had a module docstring, a section of ARCHITECTURE, a
measurement justifying it, and fifteen green tests. It could not fire.
`PipelineRunner` opened the journal before `RemoteRunner` read it, and opening
reset the field being read. Fixing that made a worse defect live: the address
was keyed on the pipeline arguments alone, so a plate re-exported with corrected
images — no setting touched, Force not ticked — re-attached to the previous
run's directory, was found complete by the pre-flight check, never ran the
pipeline, and had the old numbers fetched back and reported as success.

Neither is an exotic mistake. Each has a mechanical cause and a mechanical
answer.

1. **Test the caller's sequence, not the unit's API.** Both ends were correct in
   isolation; the *order* was the defect, and an order is invisible to a unit
   test of either end. The test that should have caught it recorded an address
   and read it straight back inside one run — a sequence the app never performs.
   Whenever two modules touch one piece of state, write down the order the app
   runs them in and drive a test through it. If you cannot name which function
   writes and which reads, you do not yet know whether the feature works.
   `tests/test_run_journal_reattach.py::test_the_stored_address_survives_the_app_s_real_call_order`
   is the shape.
2. **Kill the feature and check a test notices.** The one question that separates
   a tested feature from a decorated one: *what edit would make this fail?* Make
   that edit in a `git worktree` of HEAD, run the suite, and require a real
   `AssertionError`. `scripts/prove_guard.sh` does this for guards against the
   base branch; for a feature the base branch is useless, because the feature is
   new there — mutate HEAD instead. Reverting one line of the fix made three
   tests fail with the reasons in their own messages. Before that fix, all
   fifteen passed against code where the feature was unreachable.
3. **A reuse decision must be keyed on everything that invalidates the reuse.**
   "We already did this, use the old result" is the highest-stakes predicate in
   any pipeline: too narrow a key returns stale numbers and reports success —
   §7's cardinal sin, arrived at by omission rather than by a bug. Enumerate what
   makes the old result wrong *before* choosing the key, and write the reason
   beside each key. `tests/test_reuse_is_keyed_completely.py` holds the half that
   is decidable: every declared key, mutated alone, must decline. The other half
   — that nothing outside the keys can invalidate the result — no test can
   decide, which is exactly why the roster there carries a written justification
   per key. That file caught a live gap in the fix that introduced it, within a
   minute of being written.
4. **A measurement of one cause does not license a feature that fires on all of
   them.** I measured that the upload cache key churns when staging rewrites the
   archives, and then built a feature triggered by the key churning *at all* —
   and the same key also churns when the user replaces the images. When a signal
   triggers an action, enumerate every reason that signal can appear and say
   what the action does in each. One measured cause is one row of that table.
5. **Writing confident documentation is not evidence.** The ARCHITECTURE prose,
   the module docstring and the PR body all asserted the behaviour, and writing
   them raised my confidence rather than testing it. Prose describing a branch
   is worth exactly what the branch is worth; §7.1 #3 already says an unreachable
   branch described as the app's behaviour is worse than saying nothing, and
   documenting it well is how that gets worse still.

**The check that costs nothing and would have caught all of it:** before
reporting a behaviour-changing feature as done, state out loud the single edit
that would break it, then make that edit and watch a test fail. If no edit
comes to mind, or the suite stays green, the feature is not tested — however
many tests are passing.

## 7.8 My tests agree with me, which is why they pass

Every section from §7.3 onward is a variation on "the thing you ran to prove the
fix can itself be wrong", and I have gone on making the same mistake anyway —
about ten times in one session, on the code I had just written each time. Not
ten different mistakes. **One mistake with two faces**, and the reason it keeps
winning is that in both faces the test is *green*, so nothing asks a second
question.

**Face one: the stub is mine, so it cannot disagree with me.** A
`SimpleNamespace` ctx has exactly the attributes my code happens to read,
because I added them when my code raised. It can therefore never catch the two
things that matter most — that the *real* object has no such attribute, and
that the real caller never runs this code at all.

- The Response tab raised `TypeError` on **every real app construction from the
  moment the package existed**: `build_plot_save_menu`'s required `cells_cb` was
  never passed. About 130 of its own tests were green, because every one drove a
  control through my stub and **not one called `build_response_tab`**.
- `draw_response` called `apply_ax_style(ax)` against a three-argument function.
  Invisible because my own fixture stubbed that helper.
- A Recent Datasets test wrote `monkeypatch.setattr(..., raising=False)`, which
  **created** the `_qsettings` attribute the shipped app does not have.

**Face two: the assertion is weaker than the claim.** I assert a property that
the broken implementation also satisfies, so the test passes both ways.

- "The two colours differ" — true of the palette strategy I was replacing *and*
  the one replacing it. Four mutations, including deleting the whole decoration
  call, left the file green.
- "`focus_timepoint` still reads 24.0" — on a fixture whose seed *was* 24.0, so
  a tab that wrote the field wrote the same number back.
- "The readout says `ringed`" — passed with `setWellRings` deleted.
- "The module mentions the clause somewhere" — passed with three of four
  surfaces silent.
- `ResponseData(placed=3)` built by hand — deleting the line that fills `placed`
  left the lane green.

### The check, at the moment of writing the test

Both faces die to one question, asked before the test is kept:

> **Name the wrong implementation that still passes this.**

If one comes to mind, the test is not finished. "The colours differ" → name it:
*the palette strategy I just replaced*. "The control is offered" → *a combo
connected to nothing*. Naming it takes seconds and is the whole of the fix.

Three rules follow, and they are mechanical rather than a matter of remembering:

1. **Assert the value, never a property of it.** Not "they differ" but "it is
   `palette["C1"]`". Not "a sentence was drawn" but the sentence. A property is
   satisfied by a set of implementations and only one of them is right.
2. **Build the fixture so the right and wrong answers differ.** This is the one
   I keep skipping. The batch collector inks members from the same
   `WELL_COLORS` in member order, so with values assigned *in* member order the
   decorated and undecorated figures are byte-identical — no assertion of any
   strength could tell them apart. I had to assign the values *against* the
   member order before the test could measure anything. Ask: *what does the
   broken version produce here?* If the answer is "the same bytes", change the
   fixture, not the assertion.

   Two shapes of this keep recurring, and both feel like careful test-writing
   at the time. **The fixture is more varied than reality**, so the collision
   the defect is made of cannot occur in it: a test written to reject ids
   minted from a fixed placeholder named its two variables `Dose` and
   `Cell line`, which mint two *different* slot ids — while the editor creates
   every variable in the application with the placeholder `Variable`. The test
   passed against the exact code it was written to fail. Before building an
   input, go and read what the caller actually passes; a realistic-looking
   value is not the same thing as the real one, and where the real one is
   uniform, variety in the fixture hides the bug. And **the fixture's ordering
   makes two answers agree**: a fallback that says "when two members disagree,
   use the parsed number" was tested with the labels in the order where "keep
   whichever arrived first" produces that same number. Deleting the collision
   check left it green. When a rule picks between candidates, order the
   candidates so that every wrong rule picks something else.
3. **One test per feature goes through the real constructor.** Not the seam I
   just wrote — the entry point the app calls: `build_<feature>_tab`, the
   registry hook, the real widget. Everything else may stay cheap and stubbed.
   §7.6 #2 said this about controls; it is just as true of builders, and the
   builder is worse, because `centre_view` **catches** a failing builder, logs
   it, and drops the title from the pending map — so the tab renders as an empty
   page and `test_drain_builds_all_centre_tabs` goes on passing.
   `test_app_smoke.py::test_no_tab_builder_raised_while_draining` reads that log
   instead and costs two seconds. It covers **centre pages**; Home's definition
   editors build through a different path with a swallow of their own, and are
   covered by `test_home_page.py::test_every_definition_tab_is_built_after_a_load`,
   because `built[name] = True` is stamped only on success. Two guards, two
   mechanisms, neither covering the other's half.

   That last sentence is only accurate because writing this section caught me
   getting it wrong. I first wrote "covers every tab", then widened the guard's
   pattern to make that true, then — applying rule 2 above — broke a Home
   sub-tab to see the widened guard catch it. **It did not.** The section's own
   check, run against the section's own claim, one paragraph after writing it.
   Which is the honest measure of how strong this habit is: knowing the rule is
   not the same as applying it, and the only thing that reliably applies it is
   building the case where right and wrong differ and *looking*.

### What actually catches it, and what does not

**Mutation catches it. Review and the lane do not.** Three times in one session
a mutation either made a *failing* test pass or left everything green, and each
time that was the only signal. A reviewer reading for contracts does not slow
down at a plausible-looking assertion, and the fast lane cannot see a builder it
never calls. So when §7.7 #2 says make the edit and watch a test fail: watch
*which* test fails and *why*. A mutation that changes nothing has told you the
test measures nothing — that is a finding, not a nuisance to work around.

**And the lane you did not run is where this lives.** The fast lane never builds
an app, so every defect above was invisible to the check that gates every push.
The slow lane found the Response builder within one dispatch. Before calling a
feature done, ask which lane would notice if it were completely broken — and if
the answer is "none of the ones I ran", that is the work, not a formality.

## 7.9 Debugging entry points

- Widget you can't find: `grep -rn '_line_fig\b' review/ widgets/` — every
  Review widget is stored as `_<noun>`. Rail pages → `core/centre_view.py`;
  title bar → `allwell.py`.
- Tab body doesn't appear: its lazy builder raised. Check the log drawer or run
  from a terminal.
- Native crash with no traceback: `startup.boot_diag.arm_faulthandler()` runs at import
  and writes the C stack to the **boot log**, so it survives a crash that left
  nothing in the terminal. `allwell-boot.log` in the app's one local folder,
  `%LOCALAPPDATA%\allwell` on Windows and `~/.allwell` on macOS and Linux
  (`util/state_dir.gui_state_dir`; the temp dir only when that is not
  writable), beside the `bootstrap-*.log` files, each of
  which records the boot log's path and whether it existed (`app boot log:`).
  The log drawer names the path at its top; have the user read it from there
  rather than naming a folder from memory. The log is truncated per launch with
  the last three crashes kept beside it as `.1` / `.2` / `.3`. **The reporter on
  macOS has repeatedly found no boot log in `~/.cache/allwell` (where it lived
  before it moved), only bootstrap logs, and the cause is not established**
  (`REREAD_TRACKER.md` G3) — do not send them to a folder from memory; ask for the drawer's path line and the
  `app boot log:` line of their newest bootstrap log, which say where the file
  went or that it was never created. Ask for that file before theorising: the cause is usually a widget
  touched mid-event-dispatch or after C++ deletion, and no amount of reading
  narrows that down the way one stack does.
- Review can't see channels: check `pipeline_info.json` (`fluor_tokens`, `schema`,
  `available_timepoints`) — the viewer reads it in `domain/viewer_state.read_pipeline_info`.
- More: ARCHITECTURE.md §12 (debugging recipes) and §17 (build/environment).

## 7.10 A page that fits until you press something

A report that a phone layout is "completely broken" was one panel; the sweep it
prompted found six more defects of the same kind, in six features, and every one had
passed the every-page render test. Not because the test was wrong — because it
measures the page as it opens, and every one of them appeared later: an editor
behind an **Edit…** toggle, a run dashboard shown once a folder is chosen, a caption
that grows a line when a well is excluded, a Controls sheet the tour opened on one
page of thirty.

1. **Ask what the render test never shows.** A panel hidden until used, the
   Controls sheet's form, a popover, a menu, a dialog: none is on screen when a page
   is measured. A new one of these gets a test of its own at phone size through its
   page's real builder (`tests/test_nanowell_subset_fits_a_phone.py`), and a new
   kind of surface gets a stop in `tests/_page_tour.py` — which is how every page's
   Controls sheet is measured now (`"<page> ▸ Controls"`).
2. **A fit applied once is not a fit.** `phone_fit` ran when a Datasets page was
   shown; the dashboard that appeared inside it afterwards changed neither the page's
   visibility nor its width, so nothing fitted it. Anything that adapts a layout on
   show must also adapt to content that changes after the show — watch the content's
   layout request, not only the container's show and resize.
3. **Fixed widths do not survive phone layout.** Touch scaling multiplies a fixed
   width (90 → 153 px) and a fixed width cannot give way, so two fields beside a
   label held Cell Gating 26 px wider than the phone — failing on `main`
   in every phone case. Prefer a ceiling (`setMaximumWidth`) for a field's width at
   the desk; it measures the same there and yields on a phone.
4. **"Wider than its viewport, with a scroll bar" is still a defect on a phone.** The
   generic scroll check only flags overflow with no bar, and a sheet of controls
   that must be dragged sideways passed it on ten pages. Say what "broken" means for
   the surface — a form read down a phone may never scroll sideways — and check that.
5. **The fake screen is Python's only.** `FakeScreen` patches `QScreen` for Python;
   Qt's C++ still places menus and combo lists on the offscreen 800 × 800 screen, so
   every menu near the right edge "ran off" a 432 px phone — a whole class of
   false findings, caught only because the numbers ended at exactly 800. Give Qt a
   real screen (`QT_QPA_PLATFORM="offscreen:configfile=…"`, ARCHITECTURE.md §10.4)
   before measuring anything Qt positions itself.
6. **A crawl that presses every control is cheap and finds what review does not.**
   Stub what blocks (`QDialog.exec` to `show()`, the static `QMessageBox` /
   `QFileDialog` / `QInputDialog` calls, `widgets.menu_exec.exec_menu` to
   `popup`), press every button and toggle, open every menu and trigger its actions,
   open every combo, and measure each window and in-page change against the screen.
   Two traps from running one: `findChildren(QWidget)` on a window wraps each
   combo's popup container, a top-level the test reaper then deletes a second time
   (collect by type instead); and a crawl's own bug — skipping every checkable
   button, which is exactly how panels open — reads as "nothing found".
7. **Never wrap a `QLayoutItem` you do not own.** `itemAt(i)` hands Python a wrapper
   for an object that is no QObject, so the binding is never told Qt freed it; Qt
   reuses the address for the next item and the stale wrapper comes back as
   "Internal C++ object already deleted", far from the code that made it. Walk
   nested layouts with `findChildren(QLayout)` and ask membership with `indexOf`
   (`tests/test_phone_fit.py` holds it for `ui/phone_fit`). It is the allocator's
   choice whether an address is reused, so no test reproduces it on demand — which is
   why the rule is a guard.
8. **A pre-existing failure is found by running the base, not by reading it.** The
   Cell Gating failure looked like this branch's until the same test ran in a
   worktree of `origin/main` and failed identically; and a desk-only label that failed
   once in three runs here, in a form the branch never touched, is reported as
   intermittent rather than fixed or blamed.


## 7.11 A new path through a page inherits the page's controls

The Rare responders test was added to the Nanowells Statistics view, beside five
tests that all honoured the page's **Moving average**. It ignored it, for two
days and three PRs, and the reasoning behind that can be traced exactly —
because there was none.

- The user's spec (an engine for rare responders) said "FC = Nt / N0" and
  stratify by starting count. It said nothing about the page's existing
  controls. The integration request was one line: *"integrate this tool into
  the statistical tests for the nanowell tab"*.
- The exclusion first appears **already decided**, inside a file write
  (`_rare_controller.py`'s docstring and `NOT_APPLIED`). No message before it
  weighs it. The docstring's one *because* — "the tests stratify nanowells by
  their starting count" — justifies ignoring the **Metric**; the moving average
  and the Fixed cohort were added to the same sentence with no reason of their
  own.
- The user was **told, not asked**: "Compare, the moving average and Fixed
  cohort don't apply, and the figure says so." The list of "choices you may
  want to change" was written before the wiring and did not include it.
- The next day the user reversed the Metric half (`4804db1`: test the page's
  Metric, no fixed strata). That removed the only stated premise — the
  starting-count strata — and the moving-average exclusion **survived its
  premise** untouched.
- A review then found the figure tagged "Moving average" over unaveraged
  values (row S1), took the exclusion as intended design, and removed the tag.
  The figure became honest; the defect became permanent and better documented.

Each step was locally reasonable, and that is the pattern to recognise.

1. **When a new path joins a page, every control on that page is a
   requirement until shown otherwise.** A spec written for an engine is silent
   on the host page's controls because its author was thinking about the
   engine, not because the controls should be ignored. Enumerate the controls
   the sibling paths honour (here: `distribution_model`'s `moving`,
   `baseline_moving`, `moving_centred`, `cohort`) and decide each one. The
   default is *honour it the way the siblings do*, through the same calls.
2. **"Does not apply" is a decision, and it is the user's.** Saying it in
   Details, in the PR body, or in a chat summary is notification, not consent.
   An exclusion of a user-visible control goes into the question list *before*
   the code is written, with what each answer would compute. Burying it in a
   sentence that also lists justified exclusions lends it their justification.
3. **Write the reason for each exclusion separately, or do not exclude.** One
   "because" covering three items covers one of them. If you cannot write the
   specific reason a control cannot apply — the mathematical reason, not
   "the engine takes raw counts" — the control applies.
4. **When a premise is reversed, re-derive everything that rested on it.**
   `4804db1` removed the strata and made the test read the Metric; every
   consequence of "the values must be raw starting-count fold changes" was then
   open again. Search the code and docs for the dependent decisions (here:
   `NOT_APPLIED`, the docstring sentence) in the same change.
5. **A label that contradicts the behaviour is a fork, not a label bug.** When a
   figure claims something it did not do, ask which side is wrong before
   fixing either. Fixing the label is right only if the behaviour is what the
   user wants; S1 should have been raised as "the tag is wrong, *or* the test
   is" with the question put to the user. A review row whose fix column is
   written before that question is asked has already chosen.
6. **Integration tests should cover the controls, not only the path.** The
   original page test drove the new test with every control at its default, so
   nothing could tell a test that honours the moving average from one that
   ignores it. For each control the sibling paths honour, one test sets it and
   asserts the new path's output changed the way the siblings' would
   (`tests/test_nanowell_rare_moving_average.py` is the shape).


## 7.12 Two arrows on a menu button, the fix that keeps being made once

The Nanowells page's *Excluded (n)* drew two downward arrows, one large and one
small. It was at least the fourth button fixed for exactly this —
the queued-output button on Analyze (`analyze/run_spec.py`), the phone layout's
page buttons (`ui/theme.py`'s `PhonePageButton` rule), the split Browse button
(`widgets/path_field.py`) — and each fix was a correct repair of one button that
left the next one to be found by the user.

**The mechanism.** Qt paints a menu indicator on any `QToolButton` or
`QPushButton` that has a menu, unless a style sheet switches it off. Writing
`"… ▾"` into such a button's text adds a second arrow beside it. Whether the
indicator is drawn is decided in five places — the class, the popup mode, the
theme's `QToolButton[hasMenu="true"]` rule (which draws a chevron, so it is an
indicator too), a `::menu-indicator` rule in the button's own sheet or an
ancestor's, and the application sheet — so reading the code at the one site
being written never tells you the answer. Here the caret was added in
`fill_excluded`, a different function from the one that made the button a menu
button, which is why it looked like a label and nothing more.

**The rule.** One arrow, from exactly one of two sources:

- `button.setProperty("hasMenu", True)` and **no "▾" in the text** — the
  theme's shared chevron is the arrow. This is what every Nanowells band menu
  uses.
- `make_action_menu_button` / `make_popover_button` — they append the caret to
  the label and hide the native indicator. Use them for a new menu button
  rather than hand-building one.

A "▾" in the text is right only on a button with **no menu** (a disclosure
toggle such as *Details ▾*, which Qt gives no indicator).

**The check, and why it is pixels.** `tests/_layout_checks.py::draws_menu_indicator`
renders the button, switches its indicator off, renders it again and compares;
`draws_two_carets` is that plus a "▾" in the text. It is measured rather than
inferred because inference over the five places above is the very thing that
failed four times. It runs in two places:

- `double_carets` in the every-page render test, over every visible button on
  every page and screen.
- `tests/test_a_menu_button_draws_one_arrow.py`, in the fast lane and in CI,
  over the shared factories and over buttons that are hidden until used —
  *Excluded (n)* is shown only once a well is excluded, so no page tour ever
  saw it (§7.10 #1). A new menu button that appears only after a control is
  pressed gets a case there.

**The general lesson.** When the same visual defect is fixed a third time, the
fix is no longer the button — it is a check that measures the defect itself,
across every instance, in the form the user sees it. Fixing the reported site
and writing the convention down beside it is what the three earlier fixes did,
and the convention was correct each time. What was missing was anything that
fails when the next site breaks it.

