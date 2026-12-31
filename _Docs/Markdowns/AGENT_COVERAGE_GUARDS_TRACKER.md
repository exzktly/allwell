# Guards that keep the agent side in step with the app: tracker

This is a tracker in the sense of CLAUDE.md §6.1, and it is also the specification of the work. It is written to be
handed to an assistant session that has not seen the conversation that produced it, so it states what exists, what is
missing, the code each row touches and how each row is proved.

The question it answers: *when a feature of the app is added or changed, what makes sure the code an AI agent reaches
the app through (the MCP server, the worker, the `agent.*` services) is updated too?* Most of that is already guarded.
Five gaps are not, and each is a row below.

The pull request that closes the last row deletes this file and says so in its body. Counts are derived from the rows;
no total is typed anywhere. Every number below was measured on commit `52a4b1a` on 2026-12-30; the tree moves, so
measure again before relying on one, and find each named function by its name, not by a line number.

Read before starting: all of `CLAUDE.md` (§2 on running tests only through `scripts/test.sh`, §6 on commits, pushes and
pull requests, §6.2's done-checklist, §7.5 to §7.8 on proving a guard), and `_Docs/Markdowns/ARCHITECTURE.md` §6c
("The agent side") together with the section "Every setting, for an agent".

## Scope

- Smallest: about 2 h for H1 and G1: the CI gate that decides whether the agent job runs stops missing files, and the
  rosters name the requests they rely on as data that a test checks.
- Full: about 10 to 14 h for every row: also a roster of every command button (G2), every hand-built input outside the
  plot pages (G3), and a committed snapshot of what a client is sent (G4).
- Choice: Full. The user asked for a tracker "with enough context for a sonnet agent to implement all", and on
  2026-12-30 accepted the defaults of section 6 and asked for the work to start with parallel workers.

Estimate: 10 to 14 h of wall time. G2 and G3 are most of it, because each is a classification of over a hundred sites
that has to be read site by site. Each row runs the branch's own fast-lane selection once (`scripts/test.sh` with no
file arguments); the whole fast lane runs once, in G5.

Critical path: G1 -> G2 -> G3 -> G5

H1 -> G4 -> G5 is one step shorter. G1, G2 and G3 edit the same two files (`tests/test_agent_settings_cover_the_app.py`
and `tests/_agent_settings_roster.py`), so they run one after another and parallel workers would not shorten the path.
H1 and G4 can be done beside them by a second worker.

## How the work is run

Settled on 2026-12-30, from CLAUDE.md §6 to §6.4. A new session taking this over keeps the same arrangement.

- **Rounds.** Round 1: H1, G1 and G4, one worker each, at once (they share no file: H1 is on its own branch from
  `origin/main`, G1 edits the two roster files, G4 the surface script, its fixture and `tests/test_agent_mcp_server.py`).
  Round 2: G2, started on G1's committed head without waiting for G1's review, with G1's later fixes merged in
  (CLAUDE.md §6.2: a dependent row is based on the unfinished row's branch head). Round 3: G3 on G2's head, started
  once G2 has committed the shape of its roster, since both rows write `tests/_agent_settings_roster.py`.
  G5 last, by the coordinating session. A round is started in the same turn as the previous one is merged, and no
  worker is left idle while a verification run goes on (§6.1 #8).
- **Branches.** Each row has its own branch and worktree under `.claude/worktrees/<row>`. The worker commits and pushes
  only its row's branch, and edits only its own row's line of this table. The coordinating session merges G rows into
  `claude/quirky-sagan-ycl6ec`; H1 goes to `main` through its own pull request. No pull request for the G rows opens
  before G5 (§6: open it last; §6.3 #1).
- **Workers.** Sonnet builds each row. Each review is a fresh Opus agent briefed by §6.2 #2's template (H1's first
  review was Sonnet; the rest are Opus); a row that bounces twice gets its next fix round from Opus (§6.2 #3). Every brief carries §6.2 #1's
  done-checklist and the line "work, run and read only inside your own worktree".
- **Tests.** Each worker runs its own selection (`scripts/test.sh` with no file arguments) and the guard family, never
  the whole lane; the container-wide gate of `scripts/test.sh` queues them. The whole fast lane runs once, in G5.
- **Backups.** While a worker is running, a loop pushes every ten minutes: worktree snapshots to `wip/<dir>`, agent
  transcripts and briefs to `wip/agent-coverage-transcripts`, a hand-off branch per open row (`wip/<row>-handoff`, the
  row branch plus `_handoff/<row>/`), and test records to `wip/agent-coverage-test-reports` (this work's own, so another session's records on `wip/test-reports` are not overwritten). Hand-off branches are deleted once the
  row's work is on `main`, after their transcripts are copied to a long-lived branch.
- **Check-ins.** One an hour while anything is in flight (`python scripts/fleet_status.py`), and a restart armed five
  and a half hours ahead for a usage limit.

## 1. Rows

States: `open`, `doing`, `done` (with the evidence named), `declined` (with the reason). A row moves in the same commit
as its code. Section 4 specifies each row under the same id.

| Row | Item | Depends | State | Evidence / notes |
|---|---|---|---|---|
| H1 | The path gate of CI's `agent` job is held against the tree, and its holes are closed. Own pull request, first | | done | Merged to `main` as PR #1453 (`f94abbb`), CI green on `366efa7`. `tests/test_the_agent_job_runs_for_agent_code.py` failed on the old gate naming 19 unmatched paths; hand mutations (each dropped alternative, an unneeded one, the transitive walk, the single-grep check) each failed with an AssertionError naming the site; two reviews, the second (Opus) accepted. Hand-off `wip/h1-handoff` |
| G1 | `PAGES` and `NO_REQUEST` name the requests they rely on as data, checked against `agent.protocol.METHODS` | | done | Round 1. `test_the_requests_a_roster_names_are_requests_and_are_those_its_sentences_name` and the `roster_request` cases of `test_guards_bite.py`; a renamed request and a dropped one each failed it, on a page and on a module. The check runs both ways, in any case and with a hyphen or underscore; Nanowells names all ten of its methods. Out-of-date sentences corrected (QC Triage, 3-D view, Watch folder, Nanowells QC, Remote storage, Image Table's Cell page). Branch `claude/quirky-sagan-ycl6ec-g1`, worktree `.claude/worktrees/g1`, hand-off `wip/g1-handoff` |
| G2 | Every command button made from a control spec is done by a named request, or says why none does | G1 | done | Round 2. `every_command_spec` finds 173 specs in 50 modules; 144 are in `COMMANDS` and 29 are owed to AC1 (section 5). `test_every_command_button_is_done_by_a_request_or_says_why_none_does`, `test_each_command_entry_says_why_in_words_its_requests_back` and the `command_button` cases of `test_guards_bite.py`; a removed entry, an entry for a button that does not exist, a misspelt request, an empty reason and an empty owed line each failed with an `AssertionError` naming the site; so did putting the `"*"` wildcard back, silencing `unknown_requests`, and a misspelt request in an owed line. Branch `claude/quirky-sagan-ycl6ec-g2`, worktree `.claude/worktrees/g2`, hand-off `wip/g2-handoff` |
| G3 | Every input a pane builds by hand, on any page, has a stated answer for an agent | G2 | done | 135 sites (27 on the plot pages before, 108 added in 60 modules). `WITHOUT_A_SPEC` is in `tests/_agent_inputs_roster.py`, not `_agent_settings_roster.py`, which G2 was editing at the same time. Mutations on HEAD, each an `AssertionError` naming the site: a new entry deleted, a site listed that does not exist, an adopted id that no spec has, an offered name that no request has, a request taken from an entry whose sentence names it. Bite cases for the scan and for the check of an answer. Round 3 (fix by the reviewer): an offered setting id is held to the pages its request reads. A dict `settings` takes the spec modules that the reader named in `SETTINGS_READ` imports or names (plus a page it reaches by a built name, held to its package); a `CellRules` in `cells` takes the quality filters'; `RunSettings.other` the Analyze form's; a typed `settings` (conversion) and `cell_images`' list of addresses take none. `stale_settings_rows` holds the roster to the protocol both ways, and `unused_exceptions` now names an exception module whose removal leaves every adopted id backed; the inspector exception is trimmed to Response Curves and Scatter Plot. Bite cases: cell_images, plan_conversion and save_cell_rules offering a heat map setting, image_grid and draw_plot offering a tracking one, each refused. Mutations: CellRules read as the heat map's page, image_grid given the tracking reader, a dropped row, a `besides` module of another package, and the four-module inspector exception each failed with the site named. Branch `claude/quirky-sagan-ycl6ec-g3`, worktree `.claude/worktrees/g3`, hand-off `wip/g3-handoff` |
| G4 | A committed snapshot of the tools, arguments and prompts a client is sent, compared in the agent job | H1 | done | `snapshot` in `scripts/agent_mcp_surface.py`, `tests/fixtures/agent_mcp_surface.json` (224,402 bytes; over 300 kB as first built, 340,165, so each `$defs` model is written once in a top-level list and schemas name them), `tests/test_agent_mcp_server.py::test_what_a_client_is_sent_is_the_committed_snapshot`. In the agent environment: an added argument (`describe_dataset(extra: int = 0)`) fails with `== tools: describe_dataset differs`; a field added to `Group` fails with `== $defs: Group differs`; two changed descriptions (that docstring, `draw_plot`'s `kind`) stay green. Whole file 263 passed. Branch `claude/quirky-sagan-ycl6ec-g4` |
| G5 | Reconcile, documents, the whole lanes once, the pull request, this file deleted | G3, G4 | open | |

## 2. What is already guarded

Do not rebuild any of this. Each row extends one of these.

| A change like this | Fails until someone decides, in |
|---|---|
| A new control that holds a value (`ControlSpec`) anywhere in the app | `tests/test_agent_settings_cover_the_app.py::test_every_control_that_holds_a_value_is_offered_exempt_or_owed`. The control must be offered by a page's specs, owed to a tracker row (`OWED`), or listed with a reason in `tests/_agent_settings_roster.py::NO_REQUEST` |
| A new page in the feature registry | `::test_every_page_of_the_app_has_an_answer`, against the `PAGES` dictionary of that file |
| An input widget built without a spec, anywhere but `tests/`, `scripts/`, `widgets/` and `ui/controls/` | `::test_every_input_built_without_a_spec_says_what_an_agent_has_of_it`, against `tests/_agent_inputs_roster.py::WITHOUT_A_SPEC` |
| A new hand-built `QComboBox`, `QLineEdit`, `QCheckBox`, `QRadioButton`, `QSpinBox` or `QDoubleSpinBox` (or a subclass) in `review/`, `analyze/` or `datasets/` | `tests/test_hand_built_inputs_only_move_down.py`, a per-file budget that only moves down. It pushes a new input toward a `ControlSpec`, which the first row of this table then sees |
| A new setting of the Analyze form | `tests/test_agent_run_every_setting.py` |
| A new tool or option of the Datasets pane | `tests/test_agent_dataset_tools.py`, held against `datasets/tab.py::_FEATURES` |
| A method of `agent/protocol.py::METHODS` with no MCP tool, or a tool whose arguments, defaults or hints differ from the method's dataclass | `tests/test_agent_mcp_server.py::test_one_tool_per_method_with_the_protocols_own_params` |
| A param the server knows and the worker does not | refused at start by `agent/mcp_server/supervisor.py::_read_hello` |

The scan those tests share is `tests/_agent_settings_scan.py`: `specs_made` finds every `ControlSpec` a module makes,
directly or through a helper function, and `inputs_built` finds every input widget a module constructs.

## 3. The gaps, as measured

1. **The rosters name requests in prose.** `PAGES["Image Table"]` is the string "offered by image_grid and
   image_movie". Nothing checks that `image_grid` is a method. Of the 28 entries of `PAGES`, 16 name at least one
   method in their text, 6 say "offered" (the six plots, which a test does hold to `KINDS_WITH_SETTINGS`), and 6 name
   none ("offered by the nanowell requests", "offered by the tracking requests", and four pages that are containers or
   are only read). `NO_REQUEST`'s reasons name methods the same way.
2. **Command buttons are not looked at.** `tests/_agent_settings_scan.py::_NO_VALUE` is `("ACTION", "PAGE_ROW")`, and
   `every_valued_spec` drops specs of those kinds. There are 173 such specs in 50 modules (147 `ACTION`, 1 `PAGE_ROW`,
   25 made through a helper). The largest holders: `analyze.dialog_controls` 32, `review.features.home` 21,
   `review.features.nanowell` 20, `ui.mcp_window.controls` 12, `analyze.form_controls` 8.
3. **Hand-built inputs are scanned only on the plot pages.** `_PLOT_PAGES` limits `inputs_built` to `review.core.` and
   seven feature packages. Outside them (and outside `tests/`, `scripts/`, `widgets/` and `ui/controls/`) there are 108
   `(function, class)` sites in 60 modules: `review.features.image_browser` 25, `review.features.home` 16,
   `review.features.nanowell` 9, `analyze.remote_dialog` 6, and the rest in ones to fours. The budget ratchet of
   section 2 stops six kinds from growing in the three panes, but it does not see sliders, steppers, text edits,
   segmented controls, colour buttons, range sliders, checkable buttons or anything under `ui/` or at the root, and it
   asks nobody whether an agent has the same setting.
4. **Nothing shows a change of what a client is sent.** `scripts/agent_mcp_surface.py` can dump and compare the tools,
   their argument schemas, the prompts and the resources, but no test runs it against a stored copy. A behaviour change
   that alters a schema is visible only to a reviewer who thinks to run it.
5. **The `agent` job's gate is a hand-written list of paths, and it has holes.** `.github/workflows/ci.yml`, job
   `agent`, step "Does this change touch the agent server?" runs the job on a pull request only when a changed path
   matches one regular expression. These files import `agent` and match no alternative of it:
   `allwell_check.py`, `analyze/run_window.py`, `datasets/job_window.py`, `ui/approval_window.py`, `ui/job_window.py`,
   `ui/mcp_window/controller.py`, `ui/mcp_window/controls.py`, `ui/mcp_window/state.py`, `scripts/connect_claude.py`,
   `review/features/nanowell/rare_reach_compute.py`, and every `_agent_*.py` that lies two packages deep, because the
   alternative `review/features/[a-z_]+/_agent_` allows one: `review/features/home/pipeline_info/_agent_run_record.py`,
   `review/features/home/triage/_agent_decide.py`, `review/features/home/triage/_agent_triage.py`,
   `review/features/image_browser/playground/_agent_page.py`,
   `review/features/image_browser/playground/_agent_try.py`. A pull request that changes only one of those does not run
   `tests/test_agent_mcp_server.py` (which the fast lane skips, having no `mcp` package) or the real-worker tests.

Out of scope, on purpose: a gesture on a figure, a value kept by a painted widget that is no input class, and a plain
menu action. The source does not say that these are settings, so no scan can find them;
`review/features/agent/_settings_extra.py` lists the ones found by reading the pages, and that stays a manual list.
Stale wording of a tool description is also out of scope: G4 makes a schema change visible, and whether the words
around it are still true stays a matter for review.

## 4. The rows, specified

### Rules for every row

- **No row adds a request, a tool or a param.** These rows add guards and rosters. Where a row finds something an
  agent arguably should be able to do and cannot, it goes into the roster as *owed*, under the id `AC1` (a key of the
  existing `OWED` dictionary, or of the new roster's owed part), with one line saying what is missing. Section 5 lists
  what was found, for the user to decide. Do not invent a reason to make a site exempt: "owed" is an honest answer and
  "a person's own choice" for something an agent plainly lacks is not.
- **A reason is a sentence about that site**, written after reading the function that builds it. Reasons copied down a
  list without reading are the failure this whole body of work exists to prevent (CLAUDE.md §7.5 #10).
- **Each new guard gets a case in `tests/test_guards_bite.py`**, in the form that file uses: a synthetic source holding
  the violation, which the guard must catch, and a clean one, which it must clear. Read two existing cases there
  (`HAND_BUILT_VIOLATIONS` is the nearest in kind) before writing one.
- **Each new guard is proved on HEAD by mutation** (CLAUDE.md §7.7 #2): remove one roster entry, watch the test fail
  with an `AssertionError` that names the site, restore it; add an entry for something that does not exist, watch the
  "listed and gone" assertion fail, restore it. Say in the row's evidence which mutations were run. Then run
  `python scripts/diff_mutants.py` on the committed row and deal with every `SURVIVED` line.
- **Tests run only through `scripts/test.sh`**, never a bare `pytest`. For a row: the files the row touches, then the
  guard family as a set (CLAUDE.md §2 lists it), then `ruff check .`, then `scripts/test.sh` with no file arguments.
- **`tests/test_agent_mcp_server.py` needs the agent's own environment**, which this container may not have (`import
  mcp` fails in the suite's environment). Make it once, outside the repository:
  `python -m venv ~/.allwell-agent-env && ~/.allwell-agent-env/bin/pip install -r requirements-agent.txt pytest`,
  and run that file as CI does: `~/.allwell-agent-env/bin/python -m pytest --noconftest -p no:cacheprovider -q
  tests/test_agent_mcp_server.py`. This one command is the exception to "only through `scripts/test.sh`", because the
  suite's `conftest.py` cannot load there; it is how `ci.yml` runs the file. If the environment cannot be made (the
  network refuses the packages), say so in the row and leave G4 at `doing` with what remains.
- **Leave `version.py` alone**, write documents as a description of what is true now with no version literal, and
  update the row in the same commit as its code.

### H1. The CI gate of the agent job

*Where.* `.github/workflows/ci.yml`, job `agent`, the `grep -qE '^(...)'` line. A new test file,
`tests/test_the_agent_job_runs_for_agent_code.py`.

*What.* A fast-lane test that reads the regular expression out of `ci.yml` (find the step by its name, take the quoted
pattern of its `grep -qE`) and asserts that every one of these paths matches it:

- every file under `agent/`, and `allwell_agent.py`, `allwell_check.py`, `all_well_launcher.py`,
  `requirements-agent.txt`;
- every Python file outside `tests/` whose module imports `agent` or anything under it (`import agent`, `from agent
  import …`, `from agent.x import …`), found with `tests/_repo_scan.parse_source` over `python_sources()`, never with
  `ast.parse(path.read_text())`;
- every module that `allwell_agent.py::METHODS_HERE` or the feature registry names as an `agent.*` service's home. If
  that set cannot be derived without importing Qt, the import rule above is enough; say which was done;
- every test file and helper the job's two `run:` steps name, and everything under `tests/` whose name contains
  `agent` or `mcp`.

Then widen the pattern until the test passes. Prefer alternatives that follow a rule (`review/features/.*/_agent_`,
`ui/mcp_window/`, `ui/(approval|job)_window\.py`) over a list of single files, and keep `tests/fixtures/agent_` in it
for G4. The test's failure message names each unmatched path.

*Why its own pull request.* `ci.yml` is harness (CLAUDE.md §6.4 rule 2). Do H1 on a branch of its own from
`origin/main`, run `python scripts/change_scope.py --harness-gate` there, open its pull request, and record the
pull request's number in this row from the work branch. The other rows do not wait for it to merge, except G4.

*Proof.* The test fails on `origin/main`'s `ci.yml` naming the files of section 3 item 5 (run it against the old
pattern before editing, and paste the count). A bite case: a synthetic pattern without `ui/mcp_window/` must fail.

*Done when.* The test is green, the bite case is in, and CI's `agent` job ran on the pull request itself (it does,
since `ci.yml` changed).

### G1. Rosters name their requests as data

*Where.* `tests/test_agent_settings_cover_the_app.py` (`PAGES`), `tests/_agent_settings_roster.py` (`NO_REQUEST`).

*What.* Give every entry the requests it relies on as a tuple beside its sentence, and check each against
`agent.protocol.METHODS` (importable on the standard library alone).

- `PAGES` becomes `{page: (requests, why)}`. The six plots keep `"offered"` as their sentence and take
  `("draw_plot",)`. For "Nanowells" and "Tracking", read `allwell_agent.py::METHODS_HERE` and the page's `_agent_*.py`
  modules and name the actual methods, in place of "the nanowell requests". A page that truly has none (a container
  such as "Home", or "QC Triage", "Review CSV") takes `()` and its sentence must then say why none is needed. Check
  "QC Triage" and "Review CSV" against `METHODS` before keeping their current sentences: `review/features/home/triage/`
  holds `_agent_triage.py` and `_agent_decide.py`, so the sentence "a person's judgement of images" may be out of date.
  If it is, correct it and say so in the commit.
- `NO_REQUEST` becomes `{module: (why, ids, requests)}`, with `requests` the methods its sentence names, or `()`.
  Words in the present sentences that look like methods and are not: `bg_map_pair` and `keep_node` (run settings),
  `tile_shows` (an argument), `test_agent_suggest_cutoff` (a test file). Leave those as words.
- New assertions: every named request is in `METHODS`; every method name that appears as a whole word in a sentence is
  in that entry's tuple (so the prose and the data cannot part); an entry with `()` has a sentence.
- Every reader of the two rosters is updated: search for `PAGES`, `NO_REQUEST` and `_agent_settings_roster` across
  `tests/`.

*Proof.* Mutations on HEAD: rename one request in a tuple to a name that is no method; delete a tuple's entry while its
sentence still names the method. Each must fail with a message that names the page or module. A bite case for each.

### G2. Command buttons

*Where.* `tests/_agent_settings_scan.py`, `tests/_agent_settings_roster.py`,
`tests/test_agent_settings_cover_the_app.py`.

*What.* A second roster on the pattern of the first, for specs that hold no value.

- In the scan, add `every_command_spec()` beside `every_valued_spec()`: `{module: id patterns}` of the specs whose
  kind is in `_NO_VALUE`, including those made through a helper (`_makers` already records whether a helper's spec
  holds a value). Do not change what `every_valued_spec` returns.
- In the roster, add `COMMANDS: {module: {id: (requests, why)}}`. `requests` names the methods that do what the button
  does, and `why` is a sentence either way. A button no request does and none should do takes `()` and its reason
  (opens a file dialog, opens a help page, moves the view, resets a form a request never fills). A button an agent
  arguably lacks goes under `OWED_COMMANDS["AC1"]` with one line saying what is missing.
- Tests: every command spec the scan finds is in `COMMANDS` or `OWED_COMMANDS`; nothing listed is gone from the app;
  every named request is in `METHODS`; every reason is non-empty; and a floor on the scan's count, as the valued test
  has (`> 400` there), so a scan that silently reads nothing fails. Use a floor a little under the measured count.
- Where a whole module's buttons share one honest reason (the 12 of `ui.mcp_window.controls`: what a person lets an
  agent do is not an agent's to press), a pattern `"*"` for that module is acceptable. Keep it to modules where every
  button really has that reason, and say so in the entry.
- Optional features: follow how `_agent_settings_roster.py` already drops the entries of a feature that is not in the
  build (`_drop_absent`, the loop at the foot of the file).

*How to classify a button.* Open the module, find the spec, find the callback its page binds to that id, and read what
it does. Then look for the request: `allwell_agent.py::METHODS_HERE` lists every method with the function or service
that answers it, and ARCHITECTURE.md §6c describes each group.

*Proof.* The mutations of the rules above, a bite case with a synthetic module holding a new `ACTION` spec (caught)
and one whose spec is listed (cleared), and the measured count in the row's evidence.

### G3. Hand-built inputs on every page

*Where.* `tests/test_agent_settings_cover_the_app.py` (`WITHOUT_A_SPEC`, `_PLOT_PAGES`, `_inputs`,
`test_an_input_a_plot_page_builds_without_a_spec_is_known`).

*What.* Widen the scan from the plot pages to every module that builds part of the app's window, and give every site
found a stated answer.

- Replace the prefix list with an exclusion: every module of `python_sources()` except those under `tests.`,
  `scripts.`, `widgets.` (the input classes themselves) and `ui.controls` (the builder). Measured, that adds 108 sites
  in 60 modules to the 27 already listed. Count again before starting.
- `WITHOUT_A_SPEC` moves to `tests/_agent_settings_roster.py`, since it grows about fivefold, and each entry keeps the
  present form `{module: {(function, class): why}}`. The vocabulary of the existing reasons stays: "adopted: <spec id>"
  where a spec holds the value, "offered as <argument>" where a request takes it, "owed to AC1" where an agent lacks
  it, and otherwise a sentence saying why it is no setting an agent needs (a filter of a list on screen, the log, a
  dialog's own field, a row a person adds).
- Where a reason says "adopted: X" or "offered as X", X is checked: an adopted id must be a spec id the scan finds
  somewhere, and an offered argument must be a field of some dataclass in `METHODS` or a known setting id. Put the
  checkable part in data (a third element, as in G1) so the sentence is not parsed.
- Rename the test to say what it now covers, and update every mention of the old name (CLAUDE.md, ARCHITECTURE.md,
  `tests/test_guards_bite.py`, `tests/_lanes.py` if it is rostered there). Run
  `scripts/rename_sweep_check.sh` for the moved roster.
- This row is the long one. Work package by package in the order of section 3 item 3, commit each package's entries
  as a commit of its own, and keep the test's "found but not listed" list shrinking to empty.

*Proof.* Mutations: delete one new entry (fails naming the site); list a site that does not exist (fails as gone); a
bite case with a synthetic module that builds a `QSlider` in a function (caught) and one that only type-checks against
it (cleared). The existing parametrised `test_the_scan_sees_an_input_however_it_is_named` must still pass unchanged.

### G4. A snapshot of what a client is sent

*Where.* `scripts/agent_mcp_surface.py`, a new file `tests/fixtures/agent_mcp_surface.json`,
`tests/test_agent_mcp_server.py`.

*What.* The structure of the tool surface, committed, so that a change to it is a diff in the pull request that makes
it.

- Add a command `snapshot <out.json>` to the script: `collect()`, then `without_text()` (which already strips every
  description, title and `INSTRUCTIONS`), then drop `resource_contents` and `install_resource_contents` (the manual is
  over a megabyte and is the user manual's text, which changes with every documentation edit), and drop the text of
  each prompt's messages while keeping its name and arguments. Written with `as_text`, so two snapshots of one tree are
  the same bytes.
- Commit the snapshot. Measure its size and say it in the row; if it is over about 300 kB, also replace each tool's
  `$defs` with the names of the models and keep each model once at the top level, and say that was done.
- A test in `tests/test_agent_mcp_server.py` (it runs in the agent's environment, where `mcp` is) builds the same
  structure in memory and compares it with the file using the script's own `differences()`. Its failure message is
  the differences followed by the one command that rewrites the file, and the sentence: "if this change is meant,
  rewrite the snapshot and say in the pull request what an agent now sees differently".
- The snapshot's path must match the `agent` job's gate, which is why this row depends on H1.

*What it does not do.* It does not check wording, and it is not a budget: `TOOL_SURFACE_BUDGET` stays as it is.

*Proof.* In the agent's environment: add an argument to one tool's model and watch the test fail naming that tool;
change only a description and watch it stay green; restore both. Paste both outcomes into the row.

### G5. Close

1. Reconcile: read section 3's five gaps against the tree, not against the rows, and say for each what now fails when
   it is reintroduced.
2. Documents. ARCHITECTURE.md §6c and "Every setting, for an agent": describe the rosters and what each holds, as what
   is true now. CLAUDE.md §1 or §4: one line in the contracts table for the agent-coverage guards if the table is the
   right home; do not add a section. `README_WellViewer.md` is not touched (nothing a user sees changes); say so in the
   pull request.
3. Section 5 of this file is copied into the pull request's body before the file is deleted, so the owed list
   survives.
4. The whole fast lane once (`ALLWELL_FULL_LANE=1 scripts/test.sh`), the agent environment's two files, and
   `scripts/preflight.sh`. Report each against the commit it ran on.
5. Open the pull request (CLAUDE.md §6: last, after the checks), subscribe to its activity, delete this file in the
   same pull request and say so.

## 5. Found and owed (filled in as the rows go)

Everything a row classified as *owed to AC1*: something a person can do in the window that no request does, and that
is not plainly the person's alone. One line each, with the module and the id or site. The user decides which become
requests; none is built under this tracker.

- `analyze.nanowell_controls` `analyze_nanowell_preview`: no request counts the cells of a nanowell tile before a run, as Test detection does.
- `analyze.tracking_controls` `analyze_track_local_setup`: no request sets up tracking on this computer, which the window downloads and tests.
- `analyze.tracking_env_controls` `loctrack_test`: no request downloads and tests the tracking environment on this computer.
- `analyze.dialog_controls` `manage_add`: no request saves a new connection to a server.
- `analyze.dialog_controls` `manage_edit`: no request changes a saved connection.
- `analyze.dialog_controls` `manage_delete`: no request removes a saved connection.
- `analyze.dialog_controls` `manage_bootstrap`: no request installs All-Well on a saved connection's server.
- `analyze.dialog_controls` `remote_form_ok`: no request saves the connection the form holds.
- `analyze.dialog_controls` `remote_form_fetch`: no request reads the compute profiles of a server's JupyterHub configuration.
- `ui.dataset_tools` `*`: no request copies another dataset's analysis into this one, or resets its view or its analysis, as the Dataset tools list does (its Reveal folder and Storage open the person's own windows).
- `ui.local_storage_view` `clear`: no request clears the files All-Well keeps on this computer.
- `review.core.recipe_view` `copy`: no request copies another dataset's groups, gates, ratios, export groups and saved plots into this one.
- `review.core.reset_scopes_view` `reset`: no request discards a dataset's saved analysis by scope.
- `review.features.export.controls` `save_preset`: no request saves the appearance settings as a preset.
- `review.features.home.cell_gating.controls` `auto_threshold`: no request computes every channel's ON cutoff by Otsu on an analysed dataset and keeps it.
- `review.features.home.variables.controls` `value_up`: no request sets the order of a sample variable's values.
- `review.features.home.variables.controls` `value_down`: no request sets the order of a sample variable's values.
- `review.features.home.variables.controls` `value_remove`: no request drops a value from a sample variable; save_groups can only take it off its wells.
- `review.features.preview._frame_scope_controls` `*_plate`: no request deletes or crops cells across the wells a scope names; only a drag on the image does.
- `review.features.preview._frame_scope_controls` `*_reset`: no request deletes or crops cells across the frames a scope names; only a drag on the image does.
- `review.features.qc.controls` `qc_focus_curve`: no request draws the plate's distribution of focus scores.
- `review.features.saved_cells.controls` `view_gate`: no request lists the cells of a gate drawn on a nanowell's value; one on two cell values is two ranges of cell_images' where, with the bounds list_settings gives.
- `review.features.saved_plots.controls` `clear_all`: no request removes a plot the person saved; remove_saved_plot removes only those an agent saved.
- `review.features.nanowell._section_controls` `go_to_popout`: no request draws the Identity view's Blink zoomed onto a nanowell, which Go to nanowell shows.
- `review.features.nanowell._section_controls` `go_to_strip`: no request draws the Identity view's Blink zoomed onto a nanowell, which Go to nanowell shows.
- `review.features.nanowell._section_controls` `*identity_check`: no request runs the identity check or draws its figures.
- `review.features.nanowell._subset_controls` `subset_save`: no request saves a subset on the Nanowells page.
- `review.features.nanowell._subset_controls` `subset_rename`: no request renames a saved subset.
- `review.features.nanowell._subset_controls` `subset_delete`: no request deletes a saved subset.

From G1 (rosters):

- `review.features.saved_cells.controls` `exclude`: no request picks the set every plot excludes.
- `review.features.saved_cells.controls` `rename`: no request renames a saved set.

From G3 (hand-built inputs):

- `review.features.image_browser.cell_browser.criteria_view` (build_cell_browser_sidebar, _SourceCombo): no request shows the cells inside a drawn scatter gate that the dataset does not count with; a gate it counts with can go in where.
- `review.features.image_browser.cell_browser.sort_view` (add_sort_row, QComboBox and SegmentedControl): no request sorts by more than one key.
- `review.features.image_browser.image_table.builder_view` (combo, QComboBox): no request says from which timepoint or rule one channel's nanowell fold change is taken, the page's Fold change relative to.
- `review.features.image_browser.playground.nanowell_view` (build_nanowell_section, QLineEdit): no request finds the nanowell array in a well archive or a frame and says the run settings it implies, as the Playground's array section does.
- `review.features.image_browser.review_image._side_views_page` (build, unlabelled): no request draws the Segmentation page's side views cut through the crosshair; batch_export draws the maximum over the field.
- `review.features.home.cell_gating.saved_cells_view` (__init__, QLineEdit): no request renames a saved set of cells; save_cell_list changes which cells are on it.
- `review.features.home.cell_gating.saved_cells_view` (__init__, QComboBox): no request picks the saved set whose cells every plot leaves out.
- `review.features.home.tab_view` (_build_notes, _HomeNotes): no request reads or writes the notes of a dataset's Home page.
- `review.features.nanowell.window_view` (build_window_strip, QComboBox): no request takes the range's any-timepoint rule; nanowell_view's gallery holds every timepoint to it.
- `review.features.nanowell.window_view` (build_window_strip, QCheckBox): no request keeps the range to one panel; nanowell_view's gallery covers every panel.
- `analyze.remote_dialog` (__init__, QLineEdit): no request saves or changes a connection: its alias, SSH target, key, launcher, paths and extra arguments.
- `analyze.remote_dialog` (__init__, QComboBox): no request sets a connection's compute location or profile.
- `analyze.remote_dialog` (__init__, SpinBox): no request sets these limits of a connection.
- `analyze.remote_dialog` (__init__, QCheckBox): no request sets a connection's whole-node or CPU-only choice.
- `review.features.tracking.editor_toolbar_view` (__init__, setCheckable): no request corrects tracks by hand.
- `analyze.nanowell_preview` (__init__, QComboBox): no request runs Test detection, which locates every nanowell of one well at one timepoint and its address before a run, with the overlap and some segmented crops.

## 6. Rulings

Settled with the user, or defaults this tracker sets where the user was not asked. A default is marked as one; if it
turns out wrong for a case, stop and report instead of choosing differently in silence.

1. All five gaps are closed (the user: "implement all"). The defaults below were accepted by the user on 2026-12-30.
2. Default: no row adds a request. What is missing is listed in section 5.
3. Default: H1 is a pull request of its own and the rest are one pull request.
4. Default: the snapshot of G4 leaves out all wording, so a description can be edited without touching it.
