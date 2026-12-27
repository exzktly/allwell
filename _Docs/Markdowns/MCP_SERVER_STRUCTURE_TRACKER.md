# The MCP server's structure: remediation tracker

This is a tracker in the sense of CLAUDE.md §6.1. It covers the structure of All-Well's MCP server
(`agent/mcp_server/`) and of the `agent/` package around it, not its behaviour: every row except MS10 and MS11 must
leave what an agent's client receives byte for byte unchanged. `AGENT_SERVER_TRACKER.md` is the tracker of the
features themselves; its one row still open (AG20, the end-to-end workflow test) touches no file these rows move, but a
row that starts while AG20 is still `doing` reads `git log origin/main -- agent/` first.

The pull request that closes the last row deletes this file and says so in its body. Counts are derived from the rows;
no total is typed anywhere. Line numbers are as measured on 2026-12-27 at `9d71a26` and will drift: find the named
function first.

## Scope

- Smallest: about 5 h. Rows MS1, MS2, MS3, MS5 and MS6: line budgets on the two large modules, the argument models
  and the question texts out of `server.py`, the package's docstring and ARCHITECTURE's tree made complete, and the
  one Qt window out of `agent/`. What an agent sees does not change.
- Full: about 18 to 25 h. Every row: also `server.py`'s tools split into modules (MS4), the layering between `agent/`
  and the panes decided and guarded (MS7, MS8), and the tool surface an agent's client loads made smaller and held
  there by a ratchet, then checked with the agent evaluation (MS9, MS10, MS11).
- Choice: not yet made — the user's.

Estimate: 5 h for the smallest version, 18 to 25 h for the full one. Most of the spread is MS8 and MS10, whose size
depends on rulings R1 and R2.

Critical path: MS1 -> MS2 -> MS4 -> MS10 -> MS11.

MS1 -> MS3 -> MS4 -> MS10 -> MS11 is as long. MS9 (a measurement and a ruling) can run beside MS2 to MS4, so the
ruling is in before MS10 starts.

## 1. Rows

States: `open`, `doing`, `done` (with the evidence named), `declined` (with the reason). A row moves in the same
commit as its code.

| Row | Item | Depends | State | Evidence / notes |
|---|---|---|---|---|
| MS1 | Line budgets for `agent/mcp_server/server.py` (3,991 lines) and `agent/protocol.py` (1,967) in `tests/test_monolith_budgets.py`, at their current size | – | open | Neither file has a budget, while every other module of that size does. Lands first so that MS2 to MS4 lower it rather than race it |
| MS2 | The ~40 pydantic argument models (`server.py` lines 114–690: `Group`, `CellRules`, `RunSettings`, `ConversionSettings`, the approvals, `Answer`…) into `agent/mcp_server/schemas.py` | MS1 | open | Oracle: the `tools/list` JSON and `INSTRUCTIONS` dumped before and after are byte-identical. `tests/test_agent_mcp_server.py` imports these names from `server`; it imports them from `schemas` afterwards, with no re-export left behind |
| MS3 | The approval and question texts (`server.py` lines 807–1505: `_Line`, `approval_question`, `run_question`, `change_question`, `recipe_question`, `watch_question`, `_JobsTold`, `_QuestionsAsked`…) into `agent/mcp_server/questions.py`, with no `mcp` import | MS1 | open | The texts are then tested in the app's own environment, in the fast lane, and not only in CI's `agent` job. Oracle: every question built from the plans `tests/test_agent_mcp_server.py` uses is identical before and after. `why_not_approved` and `must_be_approved` take an `ElicitationResult`, so they stay with the server |
| MS4 | `build_tools` (one closure of ~900 lines, `server.py` 1651–2567) and the nine `_add_*` helpers that each take four to six closures (`ask`, `said`, `within`, `picture`, …) replaced by one object holding those as methods, and the tools grouped into modules (reading, plots, saving, jobs, hosts, images, recipes and watches) | MS2, MS3 | open | Oracle as in MS2, over all 90 tools. `build_tools(None, None)` in the tests keeps working or is replaced in the same commit. Then MS1's budget for `server.py` drops to what is left. Every tool module needs its own budget line or falls under one shared rule |
| MS5 | `agent/mcp_server/__init__.py`'s module table names 5 of the package's 10 modules (`approval_windows`, `installed`, `installing`, `picture_view` and `plain_question` are missing), and ARCHITECTURE's `agent/` tree leaves out several modules (`briefings`, `connecting`, `from_the_app`, `lab_notes`, `preferences`, `settings`, `job_window`…). Make both complete, and add a test that every module of `agent/mcp_server/` is in the table | MS4 | open | After MS4, so the table is written once, for the final set of modules |
| MS6 | `agent/job_window.py`, the only Qt module in `agent/` (PySide6, `ui`, `widgets`), moved to `ui/job_window.py` | – | open | Its importers are two panes (`analyze/run_window.py`, `datasets/job_window.py`) and the entry point `allwell_agent.py`, so `ui/` is where CLAUDE.md §3's rule 1 puts it. It imports `analyze.run_window` and `datasets.job_window` in turn, a cycle the move does not remove: that is MS8's |
| MS7 | Map the dependencies between `agent/` and the panes, and put ruling R1 to the user | – | open | Measured 2026-12-27: `agent/` imports `analyze`, `datasets` and `review` from `job_process`, `steps`, `watches`, `recipe_runs`, `samples`, `app_jobs`, `check/sections` and `job_window` (mostly inside functions), while the panes import `agent.protocol` (35 sites), `agent.open_windows` (12), `agent.settings` (11), `agent.job_process` (17), `agent.plans`, `agent.jobs` and others. Shared code that imports a pane goes against CLAUDE.md §3's rule 3, and no guard covers `agent/` today |
| MS8 | Carry out ruling R1, and add the guard to `tests/test_architecture_contracts.py` | MS6, MS7 | open | With option (a) of R1: 1 to 2 h. With option (b): 3 to 5 h |
| MS9 | Measure the tool surface with a real tokenizer, and put ruling R2 to the user | – | open | Measured 2026-12-27 by building the tools in an environment with `mcp==2.4.0`: 90 tools (60 read-only); 258,973 characters of `tools/list`, about 65,000 tokens at four characters a token (not yet measured with a tokenizer); of those, 48,598 characters of tool descriptions, 78,130 of argument descriptions, and 106,499 of `$defs` of which 32,889 are unique — `CellRules` is repeated in 9 tools (1,968 characters each), `RunSettings` in 4 (5,013), `ConversionSettings` in 4 (4,667). `INSTRUCTIONS` is 4,091 characters more. The largest tools are `plan_watch` (12,587), `batch_export` (10,486), `plan_run` (8,746) |
| MS10 | Make the tool surface smaller as R2 decides, with a ratchet on its size in `tests/test_agent_mcp_server.py` | MS4, MS9 | open | After MS4, so the change is made in the split modules. The ratchet needs `mcp`, so it runs in CI's `agent` job, not the fast lane |
| MS11 | Re-run `scripts/agent_evaluation.py` and `scripts/agent_workflow_trial.py` after MS10, and compare with their last recorded results | MS10 | open | Costs the user's API credit: the evaluation cost 2.66 USD when it last ran (AGENT_SERVER_TRACKER AG9). Ruling R3. An evaluation that does worse than before stops MS10 from merging |

## 2. Rulings the user makes before the build starts

- **R1. What `agent/` is, in the layering.** (a) It is the seam between the worker and the panes, and imports them on
  purpose: write that into ARCHITECTURE §3, and add a guard that allows exactly the current imports of a pane from
  `agent/`, each with its reason, so that no new one arrives unnoticed. (b) Split it: a bottom half the panes may
  import (`protocol`, `plans`, `jobs`, `settings`, `links`, `unfinished`, `open_windows`), which imports no pane, and a
  top half (`job_process`, `steps`, `watches`, `recipe_runs`, `app_jobs`, `samples`, `check/`) that dispatches to the
  panes and that no pane imports. Recommended: (a), unless the user wants the split for its own sake; (b) moves many
  files for no change a person can see. Choice: not yet made.
- **R2. How the tool surface gets smaller.** Any of: (a) shorten the argument descriptions and repeated `$defs`, with
  no tool removed; (b) merge related tools, for example the five `plan_*` dataset changes into one tool with a `kind`
  argument; (c) move the longer guidance out of the descriptions into resources or prompts that the model reads when
  it needs them; (d) none of these: leave the surface as it is and only measure it. Each of (a) to (c) changes what
  the model reads, which is why MS11 exists. Recommended: (a) first, then (b) for the `plan_*` family if MS11 shows
  no loss. Choice: not yet made.
- **R3. Whether MS11 may spend API credit**, and how much. Choice: not yet made.

## 3. How the rows are built and checked

- **The refactoring rows (MS2 to MS4) are checked against an oracle, not by the suite staying green.** Before the
  first move, dump the `tools/list` JSON (names, descriptions, input schemas, annotations, `_meta`), `INSTRUCTIONS`,
  and every approval question built from the tests' plans; after each move the dump is byte-identical. The suite
  staying green is necessary and not enough: a description that loses a sentence passes every test.
- **`tests/test_agent_mcp_server.py` needs `mcp`, so it skips in the app's own test environment.** Run it in an
  environment built from `requirements-agent.txt`:
  `python3.11 -m venv <env> && <env>/bin/pip install -r requirements-agent.txt`, then
  `<env>/bin/python -m pytest --noconftest -p no:cacheprovider tests/test_agent_mcp_server.py` (ARCHITECTURE §6c).
  `tests/test_agent_mcp_real_worker.py` is in the slow lane: `scripts/test.sh tests/test_agent_mcp_real_worker.py -m ""`.
- **Every row also runs** the guard family as a set, `ruff check .`, and its fast-lane selection
  (`scripts/test.sh` with no file arguments).
- **Docs.** MS2 to MS6 and MS8 update ARCHITECTURE's `agent/` tree and §6c in the same commit. MS10 updates
  README_WellViewer.md only if a tool an agent uses changes its name or arguments.
