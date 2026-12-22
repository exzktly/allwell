# All-Well for an AI agent (MCP server): implementation tracker

This is a tracker in the sense of CLAUDE.md §6.1, and it is also the specification of the work. When every row is done,
a person can connect an AI agent (Claude Desktop, Claude Code) to All-Well on their own computer, and the agent can open
an analysed dataset, check it, draw plots, compare groups, look at fields and, with the person's approval, start runs.

The pull request that closes the last row deletes this file and says so in its body. Counts are derived from the rows;
no total is typed anywhere. File references drift: find the named function first.

## 1. Rows

States: `todo`, `doing`, `done` (with the evidence named), `declined` (with the reason). A row moves in the same commit
as its code. Section 4 specifies each row under the same id.

| Row | Item | Needs | State | Evidence / notes |
|---|---|---|---|---|
| AG0 | The wire contract, the `agent/` package and the `Agent` feature the rows build on | – | done | `tests/test_agent_protocol.py`: unknown, missing and mistyped params are refused by name, undefined numbers are null, the module imports with no installed package |
| AG1 | The worker: `allwell_agent.py`, open and describe a dataset | AG0 | todo | |
| AG2 | Validate a dataset, read its run errors, inspect a raw input | AG1 | todo | |
| AG3 | The MCP server, read-only: tools, allowed folders, worker supervision | AG0 | todo | |
| AG4 | Draw the six plots, answering with what was drawn | AG0 | todo | |
| AG5 | Compare groups with a named test | AG0 | todo | |
| AG6 | Show a field's image with its cell outlines | AG0 | todo | |
| AG7 | A dataset open in the app at the same time | AG1 | todo | |
| AG8 | The whole path end to end: a real client, the real server, the real worker | AG1, AG3, AG4 | todo | |
| AG9 | Agent evaluation: questions with known answers, traps included | AG8, AG2, AG5 | todo | |
| AG10 | Start, follow and stop a pipeline run, each start approved by the person | AG2, AG8 | todo | needs rulings R4, R5 |
| AG11 | Save groups and plots into the dataset | AG7, AG8 | todo | needs ruling R6 |
| AG12 | The frozen app's worker (`--run-agent-worker`) and an MCPB bundle for Claude Desktop | AG8 | todo | |
| AG13 | User manual: connecting an agent, what it can and cannot do, what leaves the computer | AG8 | todo | |

## 2. What the exploration measured

A throwaway prototype drove the real app on the synthetic mini dataset. These are why the rows ask what they ask.

- **A plot nobody saved can be drawn.** A made-up `SavedPlot` handed to the `saved_plots.render` service drew all six
  plot tabs; bar heights matched the fixture's closed form (207.5 and 227.5 for gfp at 48 h).
- **An unknown channel draws an empty figure and reports success.** So names are checked before anything is drawn.
- **`focus_timepoint` does not choose a bar plot's timepoint.** `tabs["Bar Plots"]["timepoint_selections"]` does. Asked
  for 48 h through the wrong key, the app drew 0 h. So every plot reads back what it drew and refuses a mismatch.
- **`compute_pairwise` answers `[]` both for a test it does not know and for too few replicates.** So the test is checked
  against `TESTS`, and a refusal states the replicates per group.
- **The replicate unit changes the conclusion:** p = 0.106 on wells against p = 0.0002 on fields, same data.
- **The pipeline exits 0 having measured nothing** when `--nuclear_token` is wrong. Only the completeness check says so.
- **Loading a dataset under `writes_suspended` leaves its own files unchanged** and adds an `.aw_parquet` cache.
- Start and load took about 16 s, a bar plot about 1.3 s; memory rose 26 MB over 30 redraws.
- **MCP SDK 2.x:** approvals use `Resolve(...)` with `Elicit` (`ctx.elicit()` raises on a 2026-07-28 connection); there
  is no Tasks support, so a long run is a start plus a status; a message reaches the model only through `ToolError`; a
  tool annotated `-> dict` gives no structured output. `mcp` needs `typing-extensions>=4.13`, TensorFlow 2.13 caps the
  app's below 4.6, hence two environments.

## 3. Decisions and rulings

| Id | Question | Standing answer |
|---|---|---|
| R1 | Where does it run? | The user's own computer, over stdio. No network listener. Accepted by the user with the go-ahead. |
| R2 | What may the first version change? | Nothing. Every tool is read-only until AG10 and AG11. Accepted with the go-ahead. |
| R3 | Which gates and cutoffs apply to an agent's plot or test? | The dataset's saved ones, as when it is opened in the app, and the answer states them. **Default taken by the assistant; the user has not ruled.** |
| R4 | May an agent overwrite existing results, even with approval? | Open. Ask before AG10. |
| R5 | May an agent start remote or Slurm runs? | Open. Ask before AG10. |
| R6 | May an agent edit the person's own groups, or only add its own beside them? | Open. Ask before AG11. |

## 4. Specification

### Shape

```
MCP client ── stdio ── agent/mcp_server (its own environment)
                          │ agent/protocol.py, one JSON object per line
                       allwell_agent.py (All-Well's environment): one headless ReviewApp
                          └─ ctx.features.query("agent.…") → review/features/agent/<question>.py
```

- `agent/protocol.py` is fixed by AG0. A row that needs to change it says so in its report, because both sides read it.
- Each question about the open dataset is one module in `review/features/agent/`, one `agent.*` service on the `Agent`
  descriptor in `features/registry.py`, with the signature `f(ctx, params) -> dict`.
- A service raises `Refused` for what the caller can fix. Anything else is a crash and stays one.
- **Every answer states what was done, read back from the app, not what was asked.** Where the two differ the answer is
  a refusal. This is the rule the whole feature stands on (CLAUDE.md §7).

### AG1. The worker

`allwell_agent.py` at the root, beside `allwell_report.py` and for the same reason: it constructs `ReviewApp`, and a
person's MCP configuration names it. It writes `hello`, then answers requests in order until end of input or `shutdown`.

- The protocol owns the real standard output. Before anything else is imported, duplicate it and point descriptor 1 at
  standard error, so a print from Python or from C++ cannot corrupt a reply.
- `ReviewApp` is built on the first request that needs it. `hello` must be quick and must not import Qt.
- `open_dataset` runs inside the write suspension over `allwell_report.suspended_roots` (share it, do not copy it). The
  suspension covers the whole time the dataset is open, across later requests, and is replaced on the next open.
  Pending saves are flushed inside it. A dataset that fails to open leaves none open and says so.
- `open_dataset` and `describe_dataset` answer with: path, name, wells, channels, per-channel metrics, timepoints in
  hours, fields per well, saved groups with their wells, sample variables with their values, the active gates and
  cutoffs, the replicate unit, whether the plate was recorded complete, and saved plots by id and title. Each list is
  exactly what the other methods accept. Implemented as the `agent.describe` service.
- A request before any dataset is open is refused with "No dataset is open. Call open_dataset first."
- A crash answers `failed` with the exception's type and message, writes the traceback to standard error, and the worker
  goes on. No modal dialog may block it: find how the headless report avoids them and hold it with a test.
- `METHODS` it does not yet implement are absent from `hello` and refused by name. The table from method to handler is
  one dict that later rows add a line to.

### AG2. Validate, errors, input

`validate_dataset` over `datasets.validate.validate_compute.build_report`; `run_errors` over `pipeline.error_records`
(standing records first, each with well, field, exception and the last lines of its traceback); `inspect_input` over
`services.run_detect.detect_layout`. None needs `ReviewApp` or an open dataset. The first carries a verdict of its own:
`complete` only when every expected field was measured, and "nothing was expected" is not complete. Long lists are cut
with the count of what was left out. `validate_compute` belongs to the Datasets pane, so an import from outside needs an
entry with a reason in `test_a_module_lives_at_its_widest_use.py`, or a better home; decide and say which.

### AG3. The MCP server

`agent/mcp_server/`, run as `python -m agent.mcp_server`, with `requirements-agent.txt` pinning `mcp`. It imports the
standard library, `mcp`, `pydantic` and `agent.protocol`, and nothing else of All-Well's; a test holds that.

- **Configuration** by flags: `--app-python`, one or more `--allow <folder>`, `--log-dir`. No allowed folder is an error
  at start, not an open door. Paths are resolved, symlinks included, before the check.
- **Tools**, one per read-only method in `METHODS`, offered only when the worker's `hello` lists it. Typed inputs and
  typed outputs, `read_only_hint`, and descriptions written for a model that has not seen the app. `draw_plot` and
  `field_image` return the picture and the stated values together.
- **Supervision.** One request at a time. A request that outlives its limit kills the worker and says so; the next
  request starts a new one, reopens the last dataset, and says that it did. A worker that dies mid-request is reported,
  never waited on. A `hello` with another protocol version is refused with both numbers. Closing the server ends the
  worker. Nothing is written to standard output but MCP.
- `Refused` becomes a `ToolError` carrying the message and what is available.
- **Resources:** the user manual. **Prompts:** checking a plate, and a dose-response figure.
- Tests use a fake worker script speaking `agent.protocol`, so they need no Qt. `mcp` cannot be installed beside the
  app's pins, so tests that need it `importorskip`; decide how CI runs them and say what is not covered until it does.

### AG4. The six plots

`review/features/agent/draw.py`, service `agent.draw_plot`, `f(ctx, DrawPlot) -> dict` with `png` (base64, at `dpi`) and
`drawn`. `drawn` holds the kind, channel, metric, timepoints, groups with their wells, replicate unit, spread, gates and
cutoffs in force, and the values: for bars and lines each group's value, spread and n at each timepoint; for the others
the equivalent numbers a reader would take from the figure, bounded in size with the count of what was cut.

- Reuse the saved-plot replay (`saved_plots.render`, `view_state.snapshot`) rather than a second way to draw. The record
  is never persisted, and it is gone from the store however the draw ends.
- Values come from the collectors the renderer uses, never from a second computation and never from pixels.
- Names are checked before drawing: channel, wells, timepoints, `variable`. Groups with the same name, a well in no
  loaded file and an empty group are refused. Params the kind does not use are refused by name, not ignored.
- After drawing, channel, timepoints, groups and replicate unit are read back from the state the renderer read. A
  mismatch is a refusal naming both.
- A figure with nothing on it is a refusal carrying the app's own empty-state sentence.
- One request leaves nothing behind for the next: the same request twice, with a different one between, answers the same.

### AG5. Compare groups

`review/features/agent/compare.py`, service `agent.compare_groups`, over `stats.controller`'s computation. Pairwise tests
first; the others in `TESTS` are refused by name until they are added. Answers p, adjusted p and whether an adjustment
was applied, the effect size, each group's replicate values and n, the unit, statistic, cutoff and gates. Fewer than two
replicates is a refusal stating n per group. With `field` as the unit the answer carries a sentence that fields of one
well are not independent samples.

### AG6. A field's image

`review/features/agent/field_image.py`, service `agent.field_image`: the channel's image at the display window the app
uses, with the outlines of the cells the run measured, included and excluded told apart, no larger than `max_px`. States
the source file, plane, window, cell counts and scale. A missing image is a refusal naming what was looked for.

### AG7. Open in the app at the same time

Reads are safe; say in `open_dataset`'s answer when the dataset is also open in a running app, and what that means.
AG11 depends on the same detection to refuse a write. Establish first whether the app leaves any trace of an open
dataset to detect; if not, add one that a crash cannot leave stale.

### AG8 to AG13

Specified in outline by the row table; each gets its section here before it is built.

## 5. How the rows are built

At most three Opus workers at once, each in its own git worktree on a branch named `agentsrv/<row>`. The orchestrating
session reviews each result, merges it into `claude/inspiring-allen-ahgitm`, updates the row in the merge, and starts the
next unblocked row. Rounds follow CLAUDE.md §6.2: the done-checklist below is applied before a worker reports.

1. Every new branch of the code has a test, and the worker has watched it fail with the branch mutated.
2. Fixtures are ones where right and wrong answers differ: values assigned against the group order, a timepoint that is
   not the default, two or more of whatever is looped over.
3. One test goes through the real entry point, not the seam just written.
4. The guard family passes as a set, then the branch's own fast-lane selection (`scripts/test.sh`, no arguments), and
   `ruff check .`.
5. New user-visible strings are listed in the report.
