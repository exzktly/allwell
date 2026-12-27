# The MCP server's structure: remediation tracker

This is a tracker in the sense of CLAUDE.md §6.1, and it is also the specification each worker builds from. It covers
the structure of All-Well's MCP server (`agent/mcp_server/`) and of the `agent/` package around it. Every row except the
MS10 family and MS11 is a refactor: what an agent's client receives must stay byte for byte the same, and section 5
says how that is checked. `AGENT_SERVER_TRACKER.md` is the tracker of the agent features themselves; its one row still
open (AG20, the end-to-end workflow test) touches no file these rows move, but every worker reads
`git log origin/main -- agent/ tests/test_agent_mcp_server.py` before starting, in case it has moved.

The pull request that closes the last row deletes this file and says so in its body. Counts are derived from the rows;
no total is typed anywhere. Line numbers are as measured on 2026-12-27 at `9d71a26` and will drift: find the named
function or class first, and treat the numbers as a guide to where it was.

## Scope

- Smallest: about 5 h. Rows MS1, MS2, MS3, MS5, MS6 and MS9: line budgets on the two large modules, the argument
  models and the question texts out of `server.py`, the package's docstring and ARCHITECTURE's tree made complete, the
  one Qt window out of `agent/`, and the script that measures what a client receives. What an agent sees does not change.
- Full: about 25 h of worker time, 10 to 14 h of wall time with three or four Sonnet workers. Every row: also
  `server.py`'s tools split into modules (MS4a to MS4e), the layering between `agent/` and the panes written down and
  guarded (MS7, MS8), and the tool surface made smaller without removing a tool and held there by a ratchet (MS10a to
  MS10f), then checked with the agent evaluation (MS11).
- Choice: Full, by the user on 2026-12-27, with ruling R1 = (a) and ruling R2 = (a). Ruling R3 (API credit for MS11) is
  not yet made; MS11 waits for it and nothing else does.

Estimate: about 25 h of worker time; 10 to 14 h of wall time if each row converges in one or two review rounds
(§6.2). Each extra round on a row of the critical path adds about 1 h.

Critical path: MS1 -> MS2 -> MS4a -> MS3b -> MS4d -> MS10d -> MS10f -> MS11.

MS1 -> MS2 -> MS4a -> MS4b -> MS10b -> MS10f -> MS11 is as long, and so is the same chain through MS3 or through any
of MS4c, MS4d and MS4e. Section 3 gives the order the workers take the rows in.

## 1. Rows

States: `open`, `doing`, `done` (with the evidence named), `declined` (with the reason). A row moves in the same
commit as its code. Section 4 specifies each row under the same id; a worker reads its row's section before anything
else. **Owns** is the set of files a row may edit; a row that finds it must edit another file stops and asks the
coordinator, because another worker may own it.

| Row | Item | Depends | State | Evidence / notes |
|---|---|---|---|---|
| MS1 | Line budgets for `agent/mcp_server/server.py` and `agent/protocol.py` | – | done | `7fdbec5`: `MCP_SERVER_BUDGET = 3991`, `AGENT_PROTOCOL_BUDGET = 1967`; each lowered by one fails naming the file and the budget. Owns `tests/test_monolith_budgets.py`. Neither file has a budget; every other module of their size does |
| MS9 | `scripts/agent_mcp_surface.py`: dump, compare and measure everything an agent's client receives | – | done | `dd04998` + fix round 1 `d6add49` (review found `compare` treating `false` and `0` as equal, the dump sorting a tool's arguments, and four more; all fixed). 28 hand breaks of the script each fail a named test; two dumps under different hash seeds are the same bytes; `size` reproduces section 4. The dump keeps the order a client receives keys in rather than sorting them, and also holds server info, capabilities, resources and their contents. Owns that script and a new section at the end of `tests/test_agent_mcp_server.py`. It is the oracle of every refactor row and the measure of MS10 |
| MS2 | The pydantic argument models and the argument type aliases move to `agent/mcp_server/schemas.py` | MS1, MS9 | done | `e3d6aa9`: 94 definitions (44 classes, 1 function, 49 assignments) moved to `schemas.py`, each equal by `ast.dump` to `8139ebf`; MS9's `compare` against `8139ebf`: nothing differs. The aliases ran on past `ForAnchors` to `JobId` and moved too; `WHAT_IS_OFFERED` stayed (a message, not a model). The import rule failed with `schemas.py imports mcp` on a deliberate break. Owns `server.py`'s lines 114–806 (cut only), the new `schemas.py`, the imports in `tests/test_agent_mcp_server.py`, and `tests/test_agent_server_config.py`'s import rule |
| MS3 | The approval and question texts move to `agent/mcp_server/questions.py`, which imports no `mcp` | MS1, MS9 | done | `46dc0c6`: 32 definitions moved to `questions.py`, each equal by `ast.dump`; MS9's `compare`: nothing differs. Only part could move: `_form` raises `ToolError` and every `*_question` calls it, so those stayed (row MS3b). One test moved to `tests/test_agent_mcp_questions.py`. Owns `server.py`'s lines 807–1505 (cut only), the new `questions.py`, and the imports in `tests/test_agent_mcp_server.py` |
| MS3b | The question texts that stayed in `server.py` because `_form` raises `ToolError` move to `questions.py`: `_form` raises an error of `questions.py`'s own, which the kit turns into `ToolError` for every tool | MS3, MS4a | done | `1015e7d`, `8b02058`, fix round `baabb7b`; merged as `2b7c3e2`. `_form` raises `questions.FormTooLong`, and `tools/kit.py`'s `_Tool` turns it back into the same `ToolError` text; `_form`, twelve `*_question` functions and `_QuestionsAsked` to `questions.py`; `by_window_too`, `_about`, `_JobsTold`, `LONGEST_WAIT_S` to `tools/kit.py`. Review: a client sees exactly what it saw before for a too-long form, a plain crash and a `ToolError` on sync, async, structured and resolver paths in both modes. Breaks caught: plain `Tool` (4 tests), the `FormTooLong` filter removed (the fix round's `test_a_crash_tells_the_client_no_more_than_the_tools_name`, 4 cases), `by_window_too` never asking (7), `export_report` reading a copy of `WINDOWS` (new test). No `_add_*` function uses a `server.py` name. MS9's `compare`: nothing differs. `server.py` 1,827 -> 1,480 on the integration branch; agent environment 329 passed. Widened 2026-12-27 after MS4a's report: MS4d's and MS4e's tools also use `by_window_too`, `_about`, `_JobsTold` and `_QuestionsAsked`, which stayed in `server.py`, and a tool module may not import `server`; MS3b moves those too (to `tools/kit.py`, or `questions.py` where Qt-free text), so that nothing a tool calls is left in `server.py`. Found by MS3's worker, 2026-12-27: `_form` is one of the five `ToolError` sites and every `*_question` calls it, so `approval_question`, `run_question`, `change_question`, `node_question`, `storage_question`, `counts_question`, `sample_question`, `replace_question`, `recipe_question`, `step_question`, `watch_question`, `changed_question`, `_QuestionsAsked`, `by_window_too` and `_JobsTold` stayed. Not a pure move: the oracle still holds the surface, and a test must show a form that is too long still reaches the client as the same tool error. Owns `questions.py`, the conversion in `tools/kit.py`, and the tests of those texts that can then join `tests/test_agent_mcp_questions.py` |
| MS4a | One object replaces the closures `build_tools` hands around; the reading tools move to `tools/reading.py` | MS2, MS3 | done | `bc53e3a`, `19598e8` (the `.mcpb` bundle now carries `tools/`), `5496add`; merged as `5ab6356`. MS9's `compare` against the integration branch before it: nothing differs. Review accepted with no defect: hand breaks of `Strict`, `kit.WINDOWS`, `SENT`, the wait constants and the import rule are each caught by a named test; the built bundle holds `tools/` and imports. `server.py` 3,421 -> 2,723 lines. Owns `server.py`'s `build_tools`, the helpers at lines 1507–1650, the new `agent/mcp_server/tools/` package (its `__init__.py`, `kit.py`, `reading.py`), and the scan of `tests/test_agent_server_config.py` |
| MS4b | The plot, statistics, nanowell and tracking tools move to `tools/plots.py` | MS4a | done | `bceedf4`, `d4e866d`; merged as `ec9a3b6` by re-applying the cut (MS4b and MS4c cut from the same `build_tools` body, so the textual merge interleaved them): twelve tools to `tools/plots.py` (405 lines), each equal by `ast.dump` to the one removed; MS9's `compare` against the branch before: nothing differs; `server.py` 2,210 -> 1,827. Agent environment 318 passed on the merge. Owns the new `tools/plots.py` and the matching tools in `server.py` |
| MS4c | The image and cell tools move to `tools/images.py` | MS4a | done | `e031a72`, `7b6e04d`: 20 tools to `tools/images.py` (533 lines), `_add_any_image` and `_add_what_needs_a_look` deleted, `TRY_WAIT_S` and `GOING` moved with `try_segmentation`; `server.py` 2,723 -> 2,210. MS9's `compare` on the merged integration branch against `7dd0b4c`: nothing differs. Binding `kit.job` at add time, or deleting `the_kit.job =`, fails two try_segmentation tests. The test that held `build_tools`'s dict order to `METHODS` now compares sets; the order a client receives is still asserted (`client.list_tools()`). Correction from MS4a's review: only `try_segmentation` reads `GOING`, so `GOING` and `TRY_WAIT_S` move to `tools/images.py`. Its tests must fail when `kit.job` is not set (`server.py` ~1304; it survived deletion at MS4a). `try_segmentation` calls the job reader that `_add_what_starts_work` (MS4d) makes: read `kit.job` when the tool is called, and move `TRY_WAIT_S` and `GOING` with it (`job_status` also reads `GOING`: import it from `tools/images.py` or keep it in `kit.py`; update the tests reading `server.TRY_WAIT_S` / `server.GOING`). Owns the new `tools/images.py`, the matching tools in `server.py`, `_add_any_image` and `_add_what_needs_a_look` |
| MS4d | The tools that plan and start work move to `tools/work.py` | MS3b, MS4a | done | `24d78f1`; merged as `b7c7e00` by re-applying it (built before MS4b and MS4e). Split in two to stay under 800 lines: `tools/work.py` (616) and `tools/recipes.py` (265); the six `_add_*` bodies equal by `ast.dump` apart from renaming two dicts both called `shown`. Deleting `kit.job = job` fails two try_segmentation tests; `recipes` binding a copy of `kit.job` fails the new `test_the_queue_tools_read_the_job_reader_when_they_are_called`. MS9's `compare`: nothing differs. Every tool is now in `tools/`: `server.py` 1,115 -> 275. Agent environment 330 passed on the merge. Owns the new `tools/work.py`, `_add_what_starts_work`, `_add_sample_data`, `_add_the_queue_recipes_and_watches`, `_add_host_storage`, `_add_kept_nodes`, `_add_connection_tests` |
| MS4e | The tools that change what is saved move to `tools/saved.py` | MS3b, MS4a | done | `f94f747`; merged as `669cc4c`. Twelve tools of `_add_plate_map_and_what_is_saved` to `tools/saved.py` (389 lines), equal by `ast.dump` except `ask_before_replacing` reading `kit_module.WINDOWS`; binding a copy of `WINDOWS` fails MS3b's report-window test. MS3b's crash test now patches `saved.counts_question`. MS9's `compare`: nothing differs. `server.py` 1,480 -> 1,115; agent environment 329 passed on the merge. Before or with the move, add the test MS4a's review found missing: `export_report(replace=True)` from a client without forms asks in a window (`ask_before_replacing`'s `kit.WINDOWS` half survived deletion). Owns the new `tools/saved.py` and `_add_plate_map_and_what_is_saved` |
| MS5 | Every module named: the package docstring, ARCHITECTURE's `agent/` tree, and a test that holds the docstring to the files | MS3b, MS4b, MS4c, MS4d, MS4e, MS6 | done | `ec4d604`; merged as `c225b23`. The package docstring's table names all 13 modules and subpackages, held by `test_the_package_names_every_module` (removing `supervisor` fails it naming the module; a name with no module fails it too) and a `test_guards_bite.py` case. The own-form test reads `server.py`, `tools/` and `questions.py` (a nested `extra_question` in `tools/saved.py` fails it). `test_the_install_is_asked_in_a_window_where_the_client_has_no_form` fails with `kit.WINDOWS = windows` deleted. ARCHITECTURE's `agent/` tree lists every module, and twelve sentences the moves made false are rewritten. MS9's `compare`: nothing differs. Left open: no test holds `tools/__init__.py`'s table to what each module registers (a script checked it once). From MS3b's review: ARCHITECTURE's `server.by_window_too` (~line 28666) is now `tools/kit.py`'s; `tools/__init__.py`'s `kit` row should name `by_window_too` and `_JobsTold`; the own-form test (`test_the_servers_only_form_of_its_own_is_the_installs`) reads only `server`, so widen it to `tools/` and `questions.py`. Also owns four ARCHITECTURE lines MS4a made false (review, 2026-12-27): the two saying only `server.py` imports `mcp`/`pydantic`, "`server.py` writes out each tool's arguments", and "`server.py` withholds `inspect_input`'s answer" (now `tools/reading.py`); and a test that the install server asks in a window (`build_install_server`'s `kit.WINDOWS = windows` survived deletion; predates MS4a by reading). Owns `agent/mcp_server/__init__.py`, ARCHITECTURE's tree under `agent/` (lines ~1829–1856 of ARCHITECTURE.md), the budget lines in `tests/test_monolith_budgets.py`, and a new test in `tests/test_agent_server_config.py` |
| MS6 | `agent/job_window.py`, the one Qt module in `agent/`, moves to `ui/job_window.py` | – | done | `b7f9a21`, `81de9fb`, `ec75dfc`: `ui/job_window.py` holds the window classes, `show` and `_window_of` live in `allwell_agent.py`; a new test drives `show` for a run and a conversion. Hand mutations of `allwell_agent.py` against the run-window tests: 11 of 13 killed, the two survivors a `TYPE_CHECKING` guard and `raise_()` (no effect offscreen). `diff_mutants` timed out under contention and measured nothing. Owns `agent/job_window.py`, the new `ui/job_window.py`, `allwell_agent.py`'s `main`, the importers and the tests that name the file |
| MS7 | Map the imports between `agent/` and the panes, and put ruling R1 to the user | – | done | The map is section 4's MS8 roster, measured 2026-12-27 at `9d71a26`; ruling R1 = (a), given by the user on 2026-12-27. A decision row: its evidence is the ruling recorded here, and MS8 holds it |
| MS8 | ARCHITECTURE §3 says what `agent/` is; a guard allows exactly the current imports of a pane from `agent/`, each with its reason | MS6, MS7 | done | `cfdbc0d` + fix round `ecbefe9`: `AGENT_PANE_IMPORTS`, 19 pairs; an undeclared import and a stale entry each fail with the file named; a submodule of a listed package and a mixed `import os, analyze.tab` each have a bite case. The guard sees direct `import` statements only, which ARCHITECTURE §3 says. Owns a new test in `tests/test_architecture_contracts.py`, a case in `tests/test_guards_bite.py`, and the paragraph on `agent/` in ARCHITECTURE §3 |
| MS10a | The shared argument models and the server's instructions read shorter, with nothing a model needs lost | MS2, MS9 | done | `5893fde`: `tools/list` 258,973 -> 256,304 (argument descriptions 78,130 -> 75,499); `compare --descriptions-only` against the base: nothing differs; plain `compare` names INSTRUCTIONS and the 27 tools that carry the edited models. Agent environment 318 passed. It showed the 180,000 target out of reach under R2 = (a): ruling R4. Owns `schemas.py` and `INSTRUCTIONS` in `server.py`. Measured 2026-12-27: `CellRules` is copied into 9 tools at 1,968 characters each, `RunSettings` into 4 at 5,013, `ConversionSettings` into 4 at 4,667 |
| MS10b | The reading and plot tools' descriptions read shorter | MS4a, MS4b, MS9 | done | `8c8c08a`, plus one sentence on waiting for a plate to load kept in `open_dataset` at the merge: `tools/list` 255,323 -> 253,627; `compare --descriptions-only`: nothing differs; plain `compare` names the 17 reading and plot tools edited. Mostly "Needs an open dataset", "as open_dataset lists it", repeats of INSTRUCTIONS and of the `Group` model. Owns `tools/reading.py` and `tools/plots.py` |
| MS10c | The image tools' descriptions read shorter | MS4c, MS9 | done | `1d858cc`: `tools/list` 256,304 -> 255,323 (tool descriptions 48,598 -> 48,138, argument descriptions 75,499 -> 74,968); `compare --descriptions-only`: nothing differs; plain `compare` names the 19 image tools it edited. Mostly "Needs an open dataset" and "as open_dataset lists it", which INSTRUCTIONS says, and wordier phrasing; safety and approval rules kept. Owns `tools/images.py` |
| MS10d | The work tools' descriptions read shorter | MS4d, MS9 | done | `c3c92a4` (both `tools/work.py` and `tools/recipes.py`), plus `job_status`'s "Use 45 to follow a job" kept at the merge: `tools/list` 252,736 -> 251,592 on the integration branch; `compare --descriptions-only`: nothing differs; plain `compare` names the 19 work and recipe tools edited. Mostly "plan_id is what start_X takes" and "the job goes on if this connection ends", which INSTRUCTIONS and the start tools' own `plan_id` arguments say. Owns `tools/work.py`. Holds the three largest tools: `plan_watch` (12,587 characters), `plan_run` (8,746), `start_run` (8,316) |
| MS10e | The saving tools' descriptions read shorter | MS4e, MS9 | done | `b41151c`, plus "by the names an earlier answer gave" kept on `read_plate_map`'s `rename` at the merge: `tools/list` 253,627 -> 252,736 on the integration branch; `compare --descriptions-only`: nothing differs; plain `compare` names the 10 saving tools edited. Noticed for a later change, not made: `CellRules.gates_to_draw` says "for this request alone" also where `save_cell_rules` saves it. Owns `tools/saved.py`. Holds `batch_export` (10,486) and `save_groups` (6,660) |
| MS10f | A ratchet on the size of the tool surface, at what MS10a to MS10e leave | MS10a, MS10b, MS10c, MS10d, MS10e | done | `b4edaff`: `TOOL_SURFACE_BUDGET = 251_592` (258,973 before MS10a), measured through `agent_mcp_surface.measure`; one character lower it fails with "tools/list is 251,592 characters, over its budget of 251,591". ARCHITECTURE §6c's paragraph "The size of what a client is sent". Owns the ratchet test in `tests/test_agent_mcp_server.py` and ARCHITECTURE §6c's paragraph on it |
| MS11 | The agent evaluation and the workflow trial run again, compared with their last results | MS10f | open | Waits for ruling R3: it spends the user's API credit (the evaluation cost 2.66 USD when it last ran, AGENT_SERVER_TRACKER AG9). Run by the coordinator, not a worker |

## 2. Rulings

- **R1. What `agent/` is, in the layering.** Choice: **(a)**, by the user on 2026-12-27. `agent/` is the seam between
  the headless worker and the panes, and imports them on purpose; ARCHITECTURE §3 says so, and a guard allows exactly
  the imports of a pane from `agent/` that exist today, each with its reason, so that no new one arrives unnoticed
  (MS8). The rejected option (b) split `agent/` into a half the panes import and a half that imports the panes.
- **R2. How the tool surface gets smaller.** Choice: **(a)**, by the user on 2026-12-27: shorten the descriptions of
  the tools, of their arguments and of the shared models, with no tool removed, merged or renamed, and no argument
  removed or renamed. The rejected options were merging related tools, moving guidance into resources, and leaving the
  surface as it is.
- **R3. Whether MS11 may spend API credit, and how much.** Choice: not yet made. Ask the user once MS10f is merged,
  with the cost of the last runs.
- **R4. MS10's target, once MS10a showed text edits cut about 1%.** Choice: **text only, honest target**, by the user on
  2026-12-27: keep R2 = (a); MS10b to MS10e cut repeated and empty text; MS10f ratchets at what is reached (section 4,
  MS10a to MS10e). Rejected: reusing shared models instead of copying them and merging the `plan_*` tools (R2 (b)), and
  stopping after MS10a.

## 3. Order, workers and branches

The coordinator keeps the integration branch, `claude/trusting-knuth-1m8ax7` (no pull request is open on it, so
pushing to it bills nothing). For each row the coordinator makes the worktree itself, from the integration branch's
head at that moment, and records that commit as the row's **base**:

```
git worktree add .claude/worktrees/ms<row> -b claude/ms<row>-<word> <integration head>
```

It does not leave this to the Agent tool's own worktree option, whose starting commit is not the integration head. Each
worker is a Sonnet subagent told the worktree's path and the base commit. The coordinator merges a finished, checked row
into the integration branch, runs the checks section 5 gives for a merge, moves the row in this tracker in the same
merge commit, and starts the rows it unblocks in the same turn (§6.1 item 8).

**Pushing.** This session may push only to the integration branch until the user allows more. Until then the row
branches stay local (the worktrees share one repository, so the coordinator merges them without a push), and the
backup loop of CLAUDE.md §6 (the `wip/<agent-dir>` snapshots and the `wip/<row>-handoff` branches) cannot run, which
means a container reclaim loses unmerged work. With the user's permission to push `claude/ms*` and `wip/*`, workers
push their row branch at each commit and the loop runs as §6 describes. Ask before wave 1 starts.

| Wave | Rows, one worker each | Starts when | Why these together |
|---|---|---|---|
| 1 | MS1 and MS9 (one worker, MS1 first: it takes minutes), MS6 | now | No shared files |
| 2 | MS2, MS3, MS8 | MS1, MS9 and MS6 are merged | MS2 and MS3 cut different line ranges of `server.py` and both edit the import block of `tests/test_agent_mcp_server.py`; the coordinator merges MS2 first and resolves that block by hand. Measured 2026-12-27: the code MS3 moves names none of MS2's models, so neither waits for the other. MS8 touches neither |
| 3 | MS4a, MS10a | MS2 and MS3 are merged | MS10a owns `schemas.py` and the `INSTRUCTIONS` string, which MS4a does not touch |
| 4 | MS4b, MS4c, MS4d, MS4e | MS4a is merged | Each moves a different set of tools out of `server.py` into a module of its own. The one shared region is `build_tools`'s list of calls; the coordinator resolves it when merging |
| 5 | MS10b, MS10c, MS10d, MS10e, MS5 | each row's MS4 row is merged; MS5 when all four and MS6 are | Each owns one tool module; MS5 owns only docs, docstrings and budgets |
| 6 | MS10f, then MS11 | MS10a to MS10e are merged; MS11 also needs ruling R3 | |

**Started early, by the user's choice on 2026-12-27:** MS2 and MS3 began beside wave 1, from base `8139ebf`, before
MS9's script existed. Their workers check with the `ast.dump` comparison and the agent environment's tests; the
coordinator runs MS9's `compare` on each before merging it, and merges neither until MS9 is merged.

Run at most four workers at once (§2's test gate takes four slots). Waves overlap: start a row as soon as what it
depends on is merged, without waiting for the rest of its wave. CLAUDE.md §6's hourly check-in and usage-limit restart
apply as written; the backup loop applies once pushing is allowed (above).

**Rules every worker follows, which keep parallel rows from colliding:**

1. **Edit only the files your row owns** (section 1's Owns, section 4's text). Another file: stop and ask.
2. **Do not edit this tracker.** Report the evidence; the coordinator moves the row in the merge commit. Every row
   editing adjacent lines of one table would conflict at every merge.
3. **ARCHITECTURE.md: only the part your row names.** MS9 and MS10f: §6c; MS8: §3; MS6: the lines that name
   `agent/job_window.py`. MS2, MS3 and MS4a to MS4e edit no document: the module descriptions those rows change are
   MS5's, written once for the final set of modules.
4. **Do not merge the integration branch into your row branch,** and do not rebase it. If your row needs something
   merged since your base, stop and ask; the coordinator decides whether to restart the row from a newer base.
5. **Work, run and read only inside your own worktree.** Scratch files go in `${TMPDIR:-/tmp}/ms<row>/`, never in the
   worktree, so that nothing stray is committed; read `git status` before every commit.
6. **One test run of yours at a time,** each through `scripts/test.sh` (which queues behind the container's gate), with
   `ALLWELL_TEST_WORKERS` unset. Never the whole lane: that is the coordinator's, once, at the end.
7. **Budget.** Stop and report what is done and what is left when the row has taken twice its estimate (section 4) or
   3M weighted tokens, whichever comes first.

**What the coordinator checks at each merge.** For every row: the worker's report against section 5's list; the merge
resolved by editing conflict markers, never by taking a whole file from one side; `scripts/test.sh` (the selection) and
the agent environment's command on the merged integration branch. For a refactor row also `compare` between the
integration branch before and after the merge, which must exit 0. For an MS10 row, `compare --descriptions-only`, which
must exit 0 while plain `compare` shows only that row's files' tools and models.

**Reviews, by what the row's own checks cannot see.** A pure move (MS2, MS3, MS4b to MS4e) is checked by the
coordinator: the oracle again, the AST comparison, and a `git diff --stat` that shows code leaving `server.py` and
arriving in the new module with nothing else changed. A fresh reviewer for those rows costs more than it finds. Rows
that write new code or new text get a first review by a fresh agent, briefed as CLAUDE.md §6.2 item 2 says: MS4a (the
kit, the globals, the scan), MS5 (the docstring test), MS6, MS8 (the guard), MS9 (the script), every MS10 row (every
removed sentence, against rule 3 of the MS10 section) and MS10f. A row rejected twice gets its next fix round from
Opus (§6.2 item 3).

Once every row but MS11 is done, the coordinator runs the whole fast lane (`ALLWELL_FULL_LANE=1 scripts/test.sh`), CI's
agent job's commands (section 5) and `tests/test_agent_mcp_real_worker.py` on the integration branch, then opens the
pull request, labelled neither `minor` nor `major`.

**Estimates per row**, for the budget in rule 7 and for the status table: MS1 0.3 h, MS9 1.5 h, MS6 1.5 h, MS2 1 h,
MS3 1.5 h, MS8 2 h, MS4a 2.5 h, MS4b 1.5 h, MS4c 1.5 h, MS4d 2 h, MS4e 1 h, MS5 1 h, MS10a 2 h, MS10b 1.5 h, MS10c 1 h,
MS10d 2 h, MS10e 1.5 h, MS10f 0.5 h, MS11 1.5 h (the coordinator's).

## 4. Specification of each row

### MS1 — line budgets

Add `MCP_SERVER_BUDGET` for `agent/mcp_server/server.py` (3,991 lines at `9d71a26`) and `AGENT_PROTOCOL_BUDGET` for
`agent/protocol.py` (1,967), each with a test in the shape of the file's other budget tests (`test_remote_fetch_line_budget`
is a good model: a constant with a comment saying what the module owns, a test that counts lines and names in its
message what to extract). Set each to the file's line count on the branch the row starts from. The comment above
`MCP_SERVER_BUDGET` says the MS2 to MS4 rows are expected to lower it, and that MS5 does.

### MS9 — the surface script

`scripts/agent_mcp_surface.py`, run as `PYTHONPATH=. <agent env>/bin/python scripts/agent_mcp_surface.py <command>`.
Its name starts with `scripts/agent_` so that CI's agent job runs on a change to it (the job's gate in `ci.yml` matches
that prefix). It must not need a worker: `build_tools(None, None)` works today, and `tests/test_agent_mcp_server.py`
calls it that way.

- `dump <out.json>` writes one canonical JSON file (sorted keys, two-space indent, UTF-8, a newline at the end) holding,
  in the order a client receives them (`build_server` offers `[tools[m] for m in METHODS if …]`: the order of
  `agent.protocol.METHODS`, not the order `build_tools` registers them in, which is therefore free to change), as a list
  under `tools`: for every tool, its `name`, `title`, `description`, `parameters` (the input schema), `output_schema` if it has one,
  `annotations` and `meta`; `INSTRUCTIONS`; the install server's tools and `INSTALL_INSTRUCTIONS`
  (`build_install_server(None, "", (), None)`); and the server's resources and prompts as `build_server` registers them,
  given `Hello(app_version="0", methods=tuple(METHODS))`. Read how `build_server` filters by `hello.methods` and
  include every tool. Two dumps of the same tree must be byte-identical: check by running it twice.
- `compare <a.json> <b.json>` prints each tool (and each other top-level key) that differs, with a unified diff of
  that entry, and exits 1 when anything differs, 0 when nothing does. With `--descriptions-only`, every `description`
  and `title` string (of tools, arguments, models and fields) and `INSTRUCTIONS` are blanked in both dumps before they
  are compared, so it exits 0 exactly when nothing but text changed: the oracle of every MS10 row.
- `size [--json]` prints: the number of tools and of read-only tools; the characters of the whole `tools/list` (each
  tool as `{"name", "description", "inputSchema"}` serialised with `json.dumps` and default separators, summed); of
  tool descriptions; of argument descriptions (every `description` inside the input schemas); of `$defs`, in total and
  counting each model once; of `INSTRUCTIONS`; and the ten largest tools. On 2026-12-27 at `9d71a26` that printed 90
  tools, 60 read-only, 258,973 characters of `tools/list`, 48,598 of tool descriptions, 78,130 of argument
  descriptions, 106,387 of `$defs` (32,889 counting each model once) and 4,091 of `INSTRUCTIONS`. The worker states
  in its report what its version prints at the row's base, and explains any difference from these figures.

Tests, at the end of `tests/test_agent_mcp_server.py` (which needs `mcp`, so it runs in CI's agent job): `dump` twice
gives identical bytes; `compare` exits 0 on two dumps of the same tree and 1 with the tool's name in its output when
one description is changed by a character; `compare --descriptions-only` exits 0 for that change and 1 when an
argument's default changes; `size --json` gives the counts above computed from a dump, not from a
second code path. Add the script's usage to ARCHITECTURE §6c, beside the paragraph that says how to run
`tests/test_agent_mcp_server.py`.

### MS2 — argument models to `schemas.py`

Cut, without changing a character of any definition: every pydantic model from `Group` (line ~114) to `TryAnswer`
(~682), with `rules()` (~171) and `SettingValue`; and the argument type aliases from `Folder` (~689) to `ForAnchors`
(~763), with `MULTIVARIATE_VIEWS` and `SPATIAL_VIEWS`. The `ToolAnnotations` constants (`STARTS_WRITING` to
`READ_ONLY`, ~794–804) stay in `server.py`; MS4a moves them. `server.py` imports what it uses from `schemas`, by name.

- `tests/test_agent_mcp_server.py` imports these names from `server` today (line ~37 and `server.<Name>` throughout:
  `PlateMapProposal`, `RenameGroup`, `PlateMapVariable`, `PlateMapValue`, `SavedDefinitions`, `ArrayPlace`,
  `SavedNanowellSettings`, `SettingValue`, `RunSettings`, `ConversionSettings`, `CellAddress`, and others). Change them
  to import from `schemas`. Leave no re-export of them in `server.py` for the tests' sake.
- `tests/test_agent_server_config.py::test_the_server_imports_only_what_its_environment_has` lets only `server.py`
  import `mcp` and `pydantic`. Allow `pydantic` in `schemas.py` too, and nothing else new.
- `agent/mcp_server/__init__.py`'s docstring says "Only `server` imports `mcp`"; it stays true (`schemas.py` imports
  `pydantic`, not `mcp`). If anything in the cut needs `mcp` (check `Answer` and the `Annotated[CallToolResult, …]`
  uses), say so in the report instead of moving it.
- Oracle: section 5, the surface dump. Also hold each moved definition to the original by its AST: for every class and
  assignment moved, `ast.dump` of the node at the base equals `ast.dump` of the node in `schemas.py`.

### MS3 — question texts to `questions.py`

Cut, without changing a character of any definition, the functions and classes from `explain` (~807) to `watch_question`
(~1398), together with `_JobsTold` and `_QuestionsAsked` (~1421–1505), into `agent/mcp_server/questions.py`, which must
import no `mcp` and no `pydantic`. What needs `mcp` stays in `server.py`: at least `can_ask` and `_about` (they take a
`Context` or `Elicit`), `by_window_too`, and `why_not_approved` (an `ElicitationResult`). Measured 2026-12-27, the range
also raises `ToolError` at five places: a function that raises it stays in `server.py`, because rewriting it to raise
something else is not a move. Read each function's signature and body and decide; list in the report what stayed and
why. `WINDOWS` (line ~822) stays in `server.py` for MS4a.

- `tests/test_agent_mcp_server.py` uses `server.run_lines`, `sample_question`, `recipe_question`, `counts_question`,
  `approval_question`, `watch_question`, `storage_question`, `step_question`, `replace_question`, `node_question`,
  `install_question`, `changed_question`, `_runs`, `_quoting`, `_ON_THE_FORM`, `_QuestionsAsked`, `change_question` and
  `run_question`. Import the moved ones from `questions`.
- Because `questions.py` needs no `mcp`, the tests of those texts can now run in the app's own environment, in the fast
  lane. Move the tests that touch only `questions` (no `Client`, no `ToolError`, no `build_tools`) to a new
  `tests/test_agent_mcp_questions.py` that imports nothing from `mcp`, and check it collects and passes under
  `scripts/test.sh tests/test_agent_mcp_questions.py`. A test that needs `mcp` stays where it is.
- Oracle: section 5, the surface dump, and the AST comparison of every moved definition as in MS2.

### MS4a — one object instead of closures; the reading tools

Today `build_tools(worker, allowed)` (~1651–2567) defines `ask`, `within`, `within_the_allowed`, `picture` and the
`tool` decorator as closures, registers some 37 tools inline, and hands the closures to nine `_add_*` functions, each of
which takes four to six of them. Replace that with:

- `agent/mcp_server/tools/kit.py`: a class (call it `Kit`) built from `worker` and `allowed`, holding `tools`, the
  `_Loads` instance, and the methods `ask`, `within`, `within_the_allowed`, `picture` and `tool` with today's behaviour
  exactly, including the strict-arguments subclass (`Strict`, `additionalProperties: False`). Move with it the
  `ToolAnnotations` constants (`STARTS_WRITING` to `READ_ONLY`), `said`, `with_its_pictures`, `_kind_of`, `SENT`,
  `MOST_SENT`, `_is_within`, `_Opening`, `_Loads`, `_hold_to`, `must_be_able_to_ask` and `must_be_approved`.
- `tools/reading.py`: a function `add(kit)` registering these tools from `build_tools`'s body, unchanged:
  `open_dataset`, `describe_dataset`, `plate_briefing`, `explain_value`, `show_pictures`, `lab_notes`, `save_lab_note`,
  `validate_dataset`, `run_errors`, `inspect_input`.
- `build_tools` stays in `server.py`, with the same signature and the same return value, and becomes: make a `Kit`, call
  `reading.add(kit)`, then the remaining tools as they are today (still inline, or still `_add_*(kit.tool, kit.ask, …)`),
  return `kit.tools`. `_add_what_starts_work` returns `job`, which `_add_kept_nodes` and
  `_add_the_queue_recipes_and_watches` take: put it on the kit too. The order of registration is free, because the
  client receives the tools in `METHODS` order (MS9).
- **Two module globals change at run time, and a moved reader must still see the change.** `WINDOWS` (~822) is set by
  `build_server` and `build_install_server` (`global WINDOWS`) and read by `by_window_too`, `must_be_able_to_ask` and a
  tool in `_add_plate_map_and_what_is_saved`; `SENT` (~1531) is a dict filled as pictures are sent. A module that does
  `from agent.mcp_server.server import WINDOWS` binds the `None` it held at import, and every approval that should open
  a window on the person's screen is then refused, with every surface check still green. Put both on the `Kit`
  instance (or keep them in one module and read them only as `module.WINDOWS`), and write in `kit.py` why. The tests
  that drive approvals through windows (`_with_windows` in `tests/test_agent_mcp_server.py`, about line 2503) build the
  real server; check by hand that setting `WINDOWS` in the old place only (a deliberate break) makes them fail, and say
  which failed. MS4b to MS4e read the kit's, never a copy.
- Every tool module imports `mcp` and `pydantic`. Change `tests/test_agent_server_config.py`'s scan to read
  `agent/mcp_server/` recursively (it uses `SERVER.glob("*.py")` today, which would not see `tools/`: a blind guard,
  CLAUDE.md §7.5 #3), allow `mcp` and `pydantic` in `server.py`, `schemas.py` and `tools/*.py`, and check by adding a
  stray `import numpy` to `tools/reading.py` that the guard then fails, before removing it.
- Add one budget test in `tests/test_monolith_budgets.py`: every module under `agent/mcp_server/tools/` stays under
  800 lines.
- Write in `tools/__init__.py`'s docstring which module holds which tools, and how a tool module is written (a function
  `add(kit)`, tools registered with `@kit.tool` or `kit.tool(fn, ANNOTATION)`), so that MS4b to MS4e follow one pattern.
- Oracle: section 5, the surface dump, byte-identical.

### MS4b to MS4e — the other tools into modules

Each row moves its tools out of `server.py` into its module, following the pattern MS4a wrote in `tools/__init__.py`,
and changes nothing else about them. Where a tool comes from an `_add_*` function, that function is deleted and its
tools become the module's `add(kit)`. The order `build_tools` calls the modules in is free (MS9:
the client receives the tools in `METHODS` order); the plot and image tools are interleaved in `build_tools`'s body
today, and need not stay so. Oracle: section 5, byte-identical.

- **MS4b, `tools/plots.py`** (from `build_tools`'s body): `draw_plot`, `draw_multivariate`, `draw_spatial`,
  `list_settings`, `compare_groups`, `suggest_cutoff`, `draw_nanowells`, `draw_tracks`, `list_tracks`, `test_nanowells`,
  `nanowell_view`, `nanowell_test_design`.
- **MS4c, `tools/images.py`**: from `build_tools`'s body `field_image`, `smfish_image`, `volume_image`, `image_grid`,
  `image_movie`, `cell_images`, `read_cells`, `cell_lists`, `save_cell_list`, `try_segmentation`, `nanowell_image`,
  `track_images`; all of `_add_any_image` (`list_files`, `edit_image`, `save_image`) and of `_add_what_needs_a_look`
  (`qc_triage`, `run_record`, `nanowell_fiducials`, `nanowell_problems`, `nanowell_anchor_view`).
- **MS4d, `tools/work.py`**: all of `_add_what_starts_work`, `_add_sample_data`, `_add_the_queue_recipes_and_watches`,
  `_add_host_storage`, `_add_kept_nodes` and `_add_connection_tests`. This is about 750 lines; if it passes 800, split
  it in two (`tools/work.py` and `tools/recipes.py`, the latter with the queue, recipes and watches) and say so.
- **MS4e, `tools/saved.py`**: all of `_add_plate_map_and_what_is_saved`.

Before starting, check with `grep -n "async def \|def " agent/mcp_server/server.py` that the tools named here are the
ones in that place on the row's base; MS4a may have moved lines. A tool that is in neither list goes to the module whose
tools it is most like, and the report names it.

### MS5 — every module named

- `agent/mcp_server/__init__.py`'s table lists every module and subpackage of `agent/mcp_server/` with one line each.
  Today it lists `__main__`, `supervisor`, `paths`, `manual` and `server`, and leaves out `approval_windows`,
  `installed`, `installing`, `picture_view` and `plain_question`; after MS2 to MS4 it must also name `schemas`,
  `questions` and `tools`.
- A test in `tests/test_agent_server_config.py` reads that docstring and the files in `agent/mcp_server/` and fails,
  naming the file, when a module is missing from the table or the table names one that does not exist. Prove it by
  deleting one line of the table and watching it fail with that module's name.
- ARCHITECTURE's tree under `agent/` (around line 1829) names every module of `agent/` and of `agent/mcp_server/`.
  Measured 2026-12-27, it leaves out at least `briefings`, `connecting`, `from_the_app`, `lab_notes`, `preferences`,
  `settings` and `job_window`; compare it with `ls agent agent/mcp_server agent/mcp_server/tools` on the row's base.
  Describe what each module is, as the tree's other lines do; do not write when anything arrived.
- Lower `MCP_SERVER_BUDGET` in `tests/test_monolith_budgets.py` to `server.py`'s line count after MS4e, with a line of
  the comment saying what moved out.

### MS6 — the Qt window out of `agent/`

`agent/job_window.py` holds the class `JobWindow` (imported by `analyze/run_window.py` and `datasets/job_window.py`)
and the functions `_window_of` and `show`, which import `analyze.run_window`, `datasets.job_window` and
`ui.approval_window` and are called only by `allwell_agent.py::main` (`--show-run`).

- Move `JobWindow`, with the module-level names it uses, to `ui/job_window.py`. Two panes use it, so `ui/` is where
  CLAUDE.md §3's rule 1 puts it.
- Move `_window_of` and `show` into `allwell_agent.py`, the entry point that calls them, so that `ui/` does not import
  a pane. Keep their imports inside the functions, as they are.
- Update the importers (`analyze/run_window.py`, `datasets/job_window.py`), every docstring and comment that names
  `agent/job_window.py` (`grep -rn "job_window" --include=*.py .` and in `_Docs/`), the two roster entries in
  `tests/test_a_module_lives_at_its_widest_use.py` (lines ~78–81), and `tests/test_agent_run_window.py`. Check
  `_Docs/_Installation/` and the PyInstaller spec for a hidden import of `agent.job_window`, and update any you find.
- Run `scripts/rename_sweep_check.sh agent/job_window.py ui/job_window.py agent` (CLAUDE.md §7.5 #6).
- Tests: `tests/test_agent_run_window.py`, `tests/test_a_module_lives_at_its_widest_use.py`,
  `tests/test_architecture_contracts.py`, and the row's fast-lane selection. The window is UI, so also run
  `scripts/test.sh --ui`.

### MS8 — `agent/`'s place in the layering, guarded

- ARCHITECTURE §3: one paragraph saying that `agent/` is the seam between the headless worker and the panes; that
  most of it imports no pane and is what the panes import (`protocol`, `plans`, `jobs`, `settings`, `links`,
  `unfinished`, `open_windows`); that the modules which start or check work import the pane code that does it, each
  listed in the guard with its reason; that `agent/mcp_server/` imports nothing of All-Well's but `agent.protocol`
  (held by `tests/test_agent_server_config.py`); and that `agent/` holds no Qt.
- A test in `tests/test_architecture_contracts.py`, say `test_agent_imports_a_pane_only_where_declared`. It reads every
  module under `agent/` through `tests._repo_scan.parse_source`, collects every import (at module level and inside
  functions) whose first name is `analyze`, `datasets`, `review`, `ui`, `widgets` or `PySide6`, and compares the set of
  `(file, imported module)` pairs with a roster `{(file, module): reason}`. It fails naming each pair not in the roster,
  and each roster entry that no longer matches an import (a liveness check, CLAUDE.md §7.5 #10). `core/` is app
  infrastructure, not a pane, and is not checked.
- The roster, as measured on 2026-12-27 at `9d71a26` and with `agent/job_window.py` gone (MS6). Write a reason for each
  entry; the reasons below are the coordinator's reading and the worker checks each against the code:
  - `agent/app_jobs.py` → `analyze.agent_run_settings` (turns an agent's request into the run settings Analyze uses)
  - `agent/check/sections.py` → `review.data.dataset_layout`, `review.features.registry` (the check reads a dataset as
    Review lays it out)
  - `agent/job_process.py` → `analyze.agent_connection`, `analyze.agent_node`, `analyze.agent_run`,
    `analyze.agent_storage`, `datasets.agent_change`, `datasets.agent_conversion`, `datasets.agent_sample` (a job
    process runs the pane code that does the job's kind of work)
  - `agent/recipe_runs.py` → `datasets.agent_change`
  - `agent/samples.py` → `datasets.agent_sample`
  - `agent/settings.py` → `ui.controls`, `ui.controls.spec` (the control specs, which import no Qt, are the one
    description of every setting an agent may set)
  - `agent/steps.py` → `analyze.agent_run`, `datasets.agent_change`, `datasets.agent_conversion`
  - `agent/watches.py` → `analyze.agent_run`, `datasets.core.agent_conversion`, `datasets.watch_folder.watch_folder_compute`

  Re-measure on the row's base before writing the roster, and report any difference.
- A case in `tests/test_guards_bite.py`: a synthetic `agent/` module importing `review.something` inside a function
  must make the guard fire; a clean one must not.
- Prove it on HEAD (the guard is new, so `scripts/prove_guard.sh` against the base cannot, CLAUDE.md §7.5 #1): add an
  undeclared `from analyze import tab` inside a function in `agent/plans.py` and watch the test fail naming it; delete
  one roster entry's import and watch the liveness check fail naming the entry.

### MS10a to MS10e — a shorter tool surface (ruling R2 = (a))

What may change: the text of descriptions, of tools, of arguments, of the fields of the shared models, and of
`INSTRUCTIONS`. What may not: any tool's name, any argument's or field's name, type, default or allowed values, any
annotation, the order of tools, or what any tool does. A model must still be able to call every tool correctly from what
is left. The rules for cutting:

1. Say a thing once. A fact in `INSTRUCTIONS` is not repeated in a tool's description, and a fact in a shared model's
   field is not repeated in each tool that takes the model; a tool's description may point at the other ("see
   open_dataset").
2. A shared model is copied whole into every tool that uses it (`$defs`), so its field descriptions cost their length
   times the number of tools: `CellRules` 9 times, `Group` 11, `Gate` 9, `NanowellCondition` 5, `NanowellRules` 5,
   `RunSettings` 4, `ConversionSettings` 4. Keep each such field to one short sentence, and put what needs more in the
   one tool that most needs it.
3. Keep, always: units (hours, micrometres, pixels), what a value left out means, what a refusal means and what to do
   about it, safety and approval rules (what writes, what asks the person first), the "null is not zero" rule, and
   anything `tests/test_agent_mcp_server.py` or `scripts/agent_evaluation.py`'s questions check for. Before cutting a
   sentence, `grep` the tests and the evaluation's questions (`scripts/agent_questions.py`) for its words.
4. Do not shorten by making a description vaguer or more abbreviated. CLAUDE.md §0's compression rule is for chat; a
   tool description is read by a model that has no other context, and is written in full sentences.
5. Each row lists, in its report, every sentence it removed or merged, grouped by tool, and the `size` figures before
   and after. The reviewer reads that list against rule 3.

Target (ruling R4, 2026-12-27): there is no fixed figure. The earlier aim, under 180,000 characters, needed about 79,000
cut, 62% of all description text (126,700 characters); the rest of `tools/list` is names, types and schema structure that
R2 = (a) leaves alone, and the biggest single cost is shared models copied into each tool ($defs 106,387, of which 32,889
unique), which text edits barely touch. MS10a cut 2,669. The user chose text only with an honest target: MS10b to MS10e
cut what is repeated or says nothing a name and type do not (expected 8 to 15% of the surface in all), and MS10f ratchets
`TOOL_SURFACE_BUDGET` at whatever is reached. A row that
cannot cut more without breaking rule 3 says so and stops there; a smaller surface that loses a needed fact is
worse than a larger one. Each row's oracle is `compare --descriptions-only` against its base, which must exit 0, while plain `compare` shows
only tools and models in the row's own files.

- **MS10a**: the models and aliases in `schemas.py`, and `INSTRUCTIONS`. Largest share, because of rule 2.
- **MS10b**: `tools/reading.py` and `tools/plots.py`.
- **MS10c**: `tools/images.py`.
- **MS10d**: `tools/work.py` (and `tools/recipes.py` if MS4d split it).
- **MS10e**: `tools/saved.py`.

### MS10f — the ratchet

A test in `tests/test_agent_mcp_server.py` that computes `size`'s `tools/list` characters through the MS9 script's own
function and fails when it exceeds `TOOL_SURFACE_BUDGET`, set to the figure after MS10a to MS10e are merged. The
comment above the constant says why the figure matters (every character is sent to the model at the start of every
session), that it only moves down, and that a new tool pays for its own description by shortening others or by
lowering nothing and raising the budget only with the user's agreement. Prove it by adding a sentence to one tool and
watching it fail with the figure. ARCHITECTURE §6c gets one paragraph on the budget.

### MS11 — the evaluation again (waits for ruling R3)

The coordinator runs `scripts/agent_evaluation.py` and `scripts/agent_workflow_trial.py` against the integration
branch and compares with their last recorded results (AGENT_SERVER_TRACKER.md AG9 and AG20). A question answered worse
than before is traced to the sentence MS10 removed and that sentence is put back before the pull request opens. The
row's evidence is the two runs' results and their cost.

## 5. How every row is checked, and how every worker reports

**The agent environment.** `tests/test_agent_mcp_server.py` and the MS9 script need `mcp`, which the suite's
environment does not have. The coordinator makes one environment before wave 1 and every worker uses it, read-only:

```
python3.11 -m venv ~/.allwell-agent-venv && ~/.allwell-agent-venv/bin/pip install -r requirements-agent.txt pytest
```

CI's agent job runs the command below, and so does every worker before reporting, from its own worktree. It does not go
through `scripts/test.sh`, so give it a base temp of its own, or it draws from the pool every run shares (CLAUDE.md §2):

```
~/.allwell-agent-venv/bin/python -m pytest --noconftest -p no:cacheprovider -q \
    --basetemp="${TMPDIR:-/tmp}/aw-bt/agent-ms<row>" tests/test_agent_mcp_server.py tests/test_agent_mcpb.py
```

That file holds the server's behaviour (134 tests at `9d71a26`, the approval windows among them); the oracle below
holds only what a client is sent. A refactor row needs both.

**The oracle of a refactor row (MS2, MS3, MS4a to MS4e).** Before the first edit, at the row's base:
`PYTHONPATH=. ~/.allwell-agent-venv/bin/python scripts/agent_mcp_surface.py dump ${TMPDIR:-/tmp}/ms<row>/before.json`;
after the last commit, the same to `after.json`; then `compare` must exit 0. Paste the `compare` line into the report.
The suite staying green is not enough: a description that lost a sentence passes every test. MS2 and MS3 also hold
every moved definition to the original by `ast.dump` (their sections say how). MS1, MS6 and MS8 do not touch what a
client receives; MS9 makes the oracle.

**Every row, before reporting** (CLAUDE.md §6.2 item 1 and §6.3 item 7):

- The guard family as a set (CLAUDE.md §2 lists it), `ruff check .`, and the row's fast-lane selection:
  `scripts/test.sh` with no file arguments.
- The agent environment's command above.
- **Mutation, where it can see.** `scripts/diff_mutants.py` runs only fast-lane tests, and the tests of
  `agent/mcp_server/` need `mcp`, so for that code it reports every mutant as surviving and measures nothing. So:
  - For code outside `agent/mcp_server/` (MS6's `ui/job_window.py` and `allwell_agent.py`, and `questions.py` once
    MS3 has moved its tests into the fast lane): `python scripts/diff_mutants.py --base <the row's base>`. Without
    `--base` it measures against `origin/main` and mutates every earlier row's code too. Paste its last line; each
    `SURVIVED` line has a test or a sentence saying why its loss changes nothing.
  - For new code under `agent/mcp_server/` and in `scripts/agent_mcp_surface.py` (MS4a's kit, MS9, MS10f): break it by
    hand, one break at a time, and run the agent environment's command. At the least: MS4a, the strict-arguments
    subclass removed, and `WINDOWS` set only in the old place; MS9, `compare` that ignores one key, and `dump` that
    drops a tool's `meta`; MS10f, the budget raised by the change it should catch. Report each break and the test that
    failed, with its message.
  - A pure move needs none of this: the oracle and the AST comparison cover it. Say so in the report.
- Each guard or test the row adds is seen failing on a deliberate break, and the failure message is read
  (CLAUDE.md §7.4 #4): the message must name what broke, not an `ImportError` or `NameError` of the test's own.
- Commit on the row's branch (and push it, once pushing is allowed: section 3); report the commit.

**A worker's brief** is this, with the row filled in:

```
You are implementing row <row> of _Docs/Markdowns/MCP_SERVER_STRUCTURE_TRACKER.md, in the worktree <path>, on branch
<branch>, whose base is <base commit>. CLAUDE.md is already in your context. Read the tracker's sections 1 and 3, its
section 4 for <row>, and section 5; then the code the row names. Do not read ARCHITECTURE.md whole: grep for the part
you need. Your row owns: <Owns>. Follow section 3's worker rules 1 to 7.
Do: section 4's <row>. Check: section 5, all of it. Report: the commit; the compare line (or, for an MS10 row, the
size figures before and after, the compare --descriptions-only line, and every sentence removed or merged, by tool);
the mutation results; the tests run and their results; every user-visible or model-visible string you changed;
anything section 4 says that you found not to be true of the tree, with what you measured.
Do not edit the tracker. Do not open a pull request. Work, run and read only inside your own worktree.
```

**A first review**, for the rows section 3 names, follows CLAUDE.md §6.2 item 2's brief, with "It claims" taken from the
row's section 4 and "Read" being the diff from the row's base.
