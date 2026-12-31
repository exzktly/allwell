# Owed agent requests: tracker

This file tracks the work of giving an AI agent the abilities that the agent-coverage guards (PR #1454) recorded as
*owed*: things a person can do in the All-Well window that no agent request does, and that are not plainly the person's
alone. It is live state, not a write-up. It is written so that a Sonnet worker who has not seen the conversation that
produced it can build any row from it, together with CLAUDE.md and ARCHITECTURE.md §6c. It is deleted by the pull request
that closes its last row (CLAUDE.md §6.1).

The owed list lives in the code. Each owed item is an entry in one of three places, and it is the guard tests that keep
those entries honest:

- `OWED_COMMANDS["AC1"]` in `tests/_agent_settings_roster.py`: command buttons, 29 entries;
- `OWED["AC1"]` in the same file: saved-cells `exclude` and `rename`;
- `owed=` answers in `tests/_agent_inputs_roster.py`: hand-built inputs, 16 sites.

Together they are 45 lines. Many of them name the same missing ability from different widgets, so this tracker groups
them into 22 abilities (rows R1 to R22 below). A row is done when the abilities it names exist as requests and every owed
entry it covers has moved out of the owed roster into a normal answer (`COMMANDS`, `NO_REQUEST`, or an `offered` / `by`
answer) that names the new requests. The guards then hold the new requests the same way they hold the old ones.

## Scope

Smallest: about 11 h to 15 h. The eight rows that are low-risk, need no ruling on safety, and change only what is saved inside the open
dataset: R9 (nanowell subsets), R12 (sample-variable values), R13 (saved cell sets), R15 (Otsu auto-threshold), R17
(multi-key cell sort), R18 (dataset notes), R19 (clear the person's saved plots, behind approval) and R20 (QC focus-score
plot). About 11 h to 15 h of wall time with four builders in parallel and the measured rate of one or two review rounds
per row.

Full: about 30 h to 40 h. All 22 rows, including the ones that reach beyond the open dataset (remote connections, local tracking setup,
local storage, copying or resetting another dataset's analysis) and the ones that need new drawing code (the Identity
view, side views through the crosshair). About 30 h to 40 h of wall time with four builders, because R1 to R4 and R10
each carry a safety ruling and R5, R6 and R21 each need a renderer that works without the window.

Choice: Full, chosen by the user on 2026-12-30, less the rows the rulings decline (R11, R14, R19; section 5).

Estimate: Smallest 11 to 15 h; Full 30 to 40 h. Both assume four Sonnet builders at once, a fresh Opus review per row,
and that about half of all rows need one fix round (the rate measured on the agent-coverage tracker, where every row
but one needed at least one).

Critical path: H0 → R1 → R2 → R3, the connection rows, which share one form and one safety ruling.

The fourth connection row hangs off the second beside the third, and the close follows every chosen row. Because each
dependent row starts on the committed head of the row before it ("How the work is run", item 2), a chain costs its
build time, not its review time. Smallest has no chain longer than the groundwork, one row and the close, so with four
builders its eight rows run in two waves.

## Rows

**Paused by the user on 2026-12-30 at 6:12 PM PST.** No agent is running. Where each started row stands, and where to
pick it up (each row's uncommitted edits are snapshotted on `wip/<row>`, and its notes and transcripts on
`wip/<row>-handoff`):

- H0: shape committed and pushed as `f1f8ba0` on `claude/owed-h0` (`agent/undo.py`'s `restore_asked`, used by five
  savers, and `tests/_agent_request_case.py`). Its checks and review had not finished.
- R5: the Blink view committed and pushed as `668dc34` on `claude/owed-r5`; docs, mutants and its test selection were
  next.
- R1, R12, R17: built on H0's shape, with edits not yet committed; snapshotted on `wip/r1`, `wip/r12`, `wip/r17`.

To resume: check out each row's branch, apply its `wip/<row>` snapshot if it is newer, and start a builder on it with
the shared brief, then follow "How the work is run".


| Row | Item | Depends | State | Evidence / notes |
|---|---|---|---|---|
| H0 | Shared groundwork: a request template test and one helper for "undo from the answer", so every saving row below reuses them | | open | |
| R1 | List and read saved remote connections, with no secret in the answer | H0 | open | Ruling S1 first |
| R2 | Save a new connection, or change one: alias, SSH target, key path, launcher, paths, extra arguments, compute location, profile, limits, whole-node, CPU-only | R1 | open | Ruling S1 first |
| R3 | Delete a saved connection | R2 | open | Ruling S1 first |
| R4 | Install All-Well on a connection's server (bootstrap), and read a server's JupyterHub compute profiles | R2 | open | Ruling S2 first |
| R5 | Draw the Identity view's Blink for one nanowell (Go to nanowell) | H0 | open | New renderer |
| R6 | Run the nanowell identity check and return its figures | R5 | open | |
| R7 | Run nanowell Test detection on one well and timepoint before a run | H0 | open | |
| R8 | Nanowell range rules: the any-timepoint rule and keep-to-one-panel, as fields of `nanowell_view` | H0 | open | |
| R9 | Nanowell subsets: save, rename, delete | H0 | open | Smallest |
| R10 | Set up local tracking on this computer, and download and test its environment | H0 | open | Ruling S2 first |
| R11 | Delete or crop cells across the wells, fields and frames a scope names | H0 | declined | Ruling S3 (no): an agent may not delete or crop cells across a scope. C1 rewrites its owed entries as the person's own, citing the ruling |
| R12 | Sample variables: set the order of a variable's values, remove a value | H0 | open | Smallest |
| R13 | Saved cell sets: rename a set, pick the set every plot excludes | H0 | open | Smallest |
| R14 | Copy another dataset's analysis into this one; reset this dataset's view or saved analysis by scope | H0 | declined | Ruling S3 (no): an agent may not copy another dataset's analysis over this one or reset it. C1 rewrites its owed entries as the person's own, citing the ruling |
| R15 | Auto-threshold: compute every channel's ON cutoff by Otsu and keep it | H0 | open | Smallest |
| R16 | Save the appearance settings as a preset | H0 | open | |
| R17 | Sort cells by more than one key in `cell_images` and `read_cells` | | open | Smallest |
| R18 | Read and write a dataset's Home notes | H0 | open | Smallest |
| R19 | Clear the person's saved plots (all, or named), behind the person's approval | H0 | declined | Ruling S4 (no): an agent removes only the plots it saved. C1 rewrites the owed entry as the person's own, citing the ruling |
| R20 | Draw the plate's distribution of focus scores (QC) | | open | Smallest |
| R21 | Draw the Segmentation page's side views through a point; find the nanowell array in an archive or frame; take one channel's nanowell fold-change baseline; list the cells of a gate drawn on a nanowell value | H0 | open | Four small items, one row because each is a field or a variant of an existing request |
| R22 | Clear the files All-Well keeps on this computer, and correct tracks by hand | H0 | open | Ruling S5 (c): both are built; clearing storage asks the person's approval |
| C1 | Close: reconcile against the owed rosters, documents, the whole fast lane once, the pull request, this file deleted | every row chosen | open | |

## How the work is run

Per CLAUDE.md §6.5, the user's standing preferences for parallel work, item by item:

1. **Who does what.** Builders are Sonnet, one per row, each in `.claude/worktrees/<row>` on branch `claude/owed-<row>`.
   Every review is a fresh Opus agent briefed with CLAUDE.md §6.2 #2's template, never a Sonnet one and never the
   builder reviewing itself. The first fix round goes back to the builder; a row that has bounced twice gets its next fix
   from Opus, best the reviewer that found the defects, then a fresh Opus review. The coordinator builds nothing: it
   writes briefs, merges, keeps this file and reports.
2. **How many at once.** Every row that is unblocked and shares no file with a running row, at most four builders (the
   test gate's slots) plus their reviewers, under ten agents in all. A row that depends on an unfinished row starts on
   that row's committed head, not after its review or merge (CLAUDE.md §6.2, last paragraph). In this tracker:
   - H0 is small, and every other row starts as soon as H0's first commit has the helper's and the template's shape;
     H0's review and fixes are merged into the rows afterwards.
   - R2 starts on R1's committed head, and R3 and R4 on R2's. R6 starts on R5's.
   - Rows that write the same file: the second starts once the first has committed that file's new shape. R1 to R4
     share the connection store and `analyze/dialog_controls.py`; R5 and R6 share the Identity code; R12, R13, R15 and
     R18 touch Home; R13 and R19 touch saved items; R17 and R21 both extend `cell_images` / `read_cells`. Every row
     writes `agent/protocol.py`, `allwell_agent.py`, `agent/mcp_server/schemas.py`, the snapshot fixture and the two
     roster files: those are append-only edits in different places, merged by the coordinator, and the snapshot is
     regenerated once per merge rather than hand-merged.
3. **Never idle.** When a round reports, it is merged and the next round starts in the same turn (CLAUDE.md §6.1 #8).
4. **Every brief carries:**
   - the done-checklist of CLAUDE.md §6.2 #1, including `scripts/diff_mutants.py` on the committed row;
   - the line *work, run and read only inside your own worktree*;
   - the rule that tests run only through `scripts/test.sh`;
   - section 1 of this file (the seven layers);
   - what the reviews of the agent-coverage tracker found, because the same kinds of mistake will recur here: request
     tuples that left out methods the page uses; "no request" sentences that a search for a method would have refuted;
     a check that a wrong answer naming a real method could still pass; and `diff_mutants.py` reporting survivors in
     code whose only test needs the agent environment, so that the agent environment must be used for any change to
     `agent/mcp_server/`;
   - and, as reviews of this tracker report, what they found.
   The shared part of the briefs lives in one file that each brief points to, not pasted into each.
5. **Before the first builder**, in the same turn: the usage-limit restart (5.5 h ahead), the ten-minute backup loop to
   `wip/` branches with this work's test records on `wip/owed-test-reports`, and the hourly check-in. Each row names its
   hand-off branch `wip/<row>-handoff` in its notes once it starts.
6. **Status and ETAs** in CLAUDE.md §6.3 #9's shape, every time in Pacific time, re-estimated out loud when the finish
   moves by more than half again.
7. **Pushes and pull requests.** Row branches push freely; no pull request is open while the rows are built. No row
   edits `ci.yml`, `tests/_lanes.py` or `scripts/test.sh`; if one must, that edit goes to `main` first in its own pull
   request (CLAUDE.md §6.4 #2). Each builder runs its own branch's selection (`scripts/test.sh` with no file arguments)
   and, for any change under `agent/`, `tests/test_agent_mcp_server.py` in the agent environment. The whole fast lane
   runs once, on the integration branch, in C1. The main pull request opens last, after it.
8. **The session's title is left alone.**

Agents keep scratch files in `/tmp/claude-0/s/<session>/scratchpad/<row>/`, never at the scratchpad's top level. On the
last tracker two agents overwrote each other's probe scripts there.

The rulings of section 2 are asked together, before any builder starts (CLAUDE.md §6.2 #4). Rows that need no ruling
can start while the user considers the rest.

## 1. What a new request touches

Every request in this tracker goes through the same seven layers. `save_cell_list` is the worked example to copy,
because it saves inside the open dataset, can be undone from its answer, and reports when it changes results.

1. **The protocol.** A parameters dataclass in `agent/protocol.py` (see `SaveCellList`, line ~910), registered in
   `METHODS`, and added to whichever groups apply: `CHANGES_SOMETHING` (line ~1716) if it changes anything,
   `ABOUT_THE_OPEN_DATASET` (line ~1821) if it acts on the open dataset. A request that saves returns a "before" the
   agent can send back to undo it (`SaveCellList`'s undo dataclass just above it is the pattern).
2. **The worker.** An entry in `allwell_agent.py::METHODS_HERE` (`"save_cell_list": "agent.save_cell_list"`, line ~593)
   and, if it saves, a mention in the module docstring's list of requests that save their own blocks (line ~24).
3. **The implementation.** A function in `review/features/agent/<name>.py` (`cell_lists.py:73`), or in the feature's
   own `_agent_*.py` where the feature already has one. It must call the same code path the window's button calls, not a
   copy of it: find the button's callback and reuse what it calls. If the button's logic lives inside a Qt handler,
   extract a Qt-free function first and make the button call it too, so both paths are one path.
4. **The MCP tool.** A tool in `agent/mcp_server/tools/<area>.py` (`images.py:277` registers `save_cell_list` with
   `tool(save_cell_list, CHANGES_SAVED)`), its schema in `agent/mcp_server/schemas.py`, and the right annotations:
   read-only, or destructive when it can replace or remove what is saved. The policy for which tools ask the person's
   approval is written in ARCHITECTURE.md §6c (the paragraph beginning "Every tool that reads a dataset is read-only")
   and in `agent/mcp_server/server.py`'s INSTRUCTIONS. Follow it, and change those words when a row changes the policy.
5. **The surface snapshot.** Regenerate `tests/fixtures/agent_mcp_surface.json` with
   `scripts/agent_mcp_surface.py snapshot` in the agent environment (`~/.allwell-agent-env`, built from
   `requirements-agent.txt`), and say so in the pull request.
6. **The rosters.** Move every owed entry the row covers out of the owed roster into a normal answer that names the new
   request. A command button goes from `OWED_COMMANDS` to `COMMANDS` with `(requests, why)`; a hand-built input's
   `owed=` becomes `offered=` / `by=`. The sentence must name exactly the requests in its tuple (the two-way
   `misnamed_requests` check). When the row is finished the owed roster has lost those lines and nothing else.
7. **Tests.**
   - A test through the real caller, the worker's dispatch, not only the function (CLAUDE.md §7.8 #3);
     `tests/test_agent_cell_lists.py` is the pattern.
   - A test that the window's button and the request produce the same saved state on the same input, with a fixture
     where right and wrong answers differ (CLAUDE.md §7.8 #2).
   - If it saves: a test that sending back the answer's "before" restores the saved state exactly.
   - `tests/test_agent_mcp_server.py` in the agent environment (it holds one tool per method with the protocol's own
     params, and the snapshot).

Documents: ARCHITECTURE.md §6c (the lists of tools by kind, and any policy sentence that changes) and the user manual's
MCP section (`README_WellViewer.md`, "The MCP window" and what an agent can do), because what an agent can do is
user-visible.

## 2. Rulings needed before a builder starts

These are the user's decisions (CLAUDE.md §6.2 #4, §7.11 #2). Each row that needs one says so in its notes, and does not
start until it is answered here.

- **S1. May an agent change remote connections?** A connection holds an SSH target, a key path and a launcher command:
  an agent that can save one can point a later run at a server of its choosing. Options: (a) not at all, and R1 to R3
  are declined, with the owed entries rewritten as "the person's own" and a reason; (b) list and read only (R1), the rest
  declined; (c) all of it, each save and delete behind the person's approval in a form, the way `start_run` asks; (d) all
  of it without approval. Recommended: (c).
- **S2. May an agent install software?** R4's bootstrap installs All-Well on a remote server; R10 downloads and tests a
  tracking environment on this computer. Options: behind approval, or declined. Recommended: behind approval, marked
  destructive and as reaching beyond this computer, the way `request_node` is.
- **S3. May an agent discard or overwrite analysis?** R11 deletes or crops cells across a scope; R14 copies another
  dataset's analysis over this one or resets it. Both can be undone only from a saved "before", and the copy can be
  large. Options: behind approval with an undo answer; behind approval with no undo; declined. Recommended: behind
  approval, with an undo answer where the saved state is small enough to return (decide per request in the build, and say
  which).
- **S4. May an agent remove the person's own saved plots?** Today `remove_saved_plot` removes only those an agent saved,
  on purpose. R19 would remove the person's. Options: behind approval, or declined (the owed line becomes "the person's
  own" with this reason). Recommended: behind approval.
- **S5. Are R22's two items wanted at all?** Clearing local storage deletes caches outside any dataset; correcting
  tracks by hand is an interactive, gesture-driven editor that a request can only approximate (set a cell's parent, split
  or join tracks). Options: build, or decline each with a reason written in the roster. Recommended: decline local
  storage, and build track correction only as `set_track_parent` / `split_track` / `join_tracks` if the user wants it.

## 3. The rows, specified

Each row lists the owed entries it covers, by roster and key, so that the builder can find them and the close can check
them off. Module paths are relative to the repository root. The callback named is where to start reading; confirm it
against the tree, which moves (CLAUDE.md §6.1, last paragraph).

### H0. Shared groundwork

- A helper for "undo from the answer", used by every saving row below: given a saved block before and after, it returns
  the "before" in the shape `SaveCellList`'s undo uses, and applies one sent back. Factor it out of `cell_lists.py` and
  the other savers rather than writing a new one, and only if three or more savers share the shape; otherwise write down
  that each row keeps its own and why.
- A test template, `tests/_agent_request_case.py`, that builds a headless worker on a small dataset and drives one
  request through the dispatch. Reuse whatever `tests/test_agent_cell_lists.py` and its siblings already share; this row
  only makes it importable.
- No owed entries move in H0.

### R1 to R4. Remote connections

Owed entries: `OWED_COMMANDS["AC1"]["analyze.dialog_controls"]` for `manage_add`, `manage_edit`, `manage_delete`,
`manage_bootstrap`, `remote_form_ok` and `remote_form_fetch`; and in `_agent_inputs_roster.py`, the four
`analyze.remote_dialog` `__init__` sites (QLineEdit, QComboBox, SpinBox, QCheckBox).

- Start at `analyze/remote_dialog.py` and `analyze/dialog_controls.py`; the connection store is what the Remotes dialog
  reads and writes (find it from `remote_form_ok`'s callback).
- R1: `list_connections` returns each connection's fields **without** any secret: no key contents and no passwords. A key
  path is returned as a path. It is read-only.
- R2: `save_connection` takes every field the form has, validates as the form does (reuse its validation), and returns
  the "before". It follows ruling S1.
- R3: `delete_connection`, which follows ruling S1.
- R4: `bootstrap_connection` and `jupyterhub_profiles`, which follow ruling S2. Bootstrap is long-running: model it as a
  job, the way `start_run` is, with `stop_job` able to stop it.
- Tests must use the `offline_transport` fixture. No test may spawn `ssh`, `rsync`, `scp` or `sftp` (CLAUDE.md §2, rule
  3).

### R5, R6. Nanowell Identity view and identity check

Owed entries: `OWED_COMMANDS["AC1"]["review.features.nanowell._section_controls"]` for `go_to_popout`, `go_to_strip` and
`*identity_check`.

- Start at `go_to_site_in_blink` (`review/features/nanowell/controller.py`, ~line 2272) and the identity-check
  callback in the same module.
- R5: a `view` value for `nanowell_view` that draws Identity ▸ Blink zoomed on one nanowell, or a new request if the view
  cannot be a value of `nanowell_view` (say why in the row). The drawing must come from the renderer the page uses, run
  headless. No widget may be grabbed.
- R6: `nanowell_identity_check`, returning the check's verdicts and its figures.

### R7. Test detection before a run

Owed entries: `OWED_COMMANDS["AC1"]["analyze.nanowell_controls"]["analyze_nanowell_preview"]` and the
`analyze.nanowell_preview` `__init__` QComboBox in `_agent_inputs_roster.py`.

- Test detection (`pipeline/nanowell_preview.py`, lines 1 to 6) locates every nanowell of one well at one timepoint, and
  its address, before a plate is run, and shows the overlap and some segmented crops. Expose it as
  `test_nanowell_detection(input, well, timepoint, settings)` on an input folder that is not yet a dataset.
- The roster line for `analyze_nanowell_preview` says it "counts the cells", which is wrong; it is replaced when it moves.
- Check first whether the existing `test_nanowells` request already does this. If it does, the row is a roster
  correction, not a new request.

### R8. Nanowell range rules

Owed entries: the two `review.features.nanowell.window_view` `build_window_strip` sites (QComboBox, QCheckBox) in
`_agent_inputs_roster.py`. Add the any-timepoint rule and keep-to-one-panel as fields of `nanowell_view` (and of the
gallery it draws), read by the same code the window strip uses.

### R9. Nanowell subsets

Owed entries: `OWED_COMMANDS["AC1"]["review.features.nanowell._subset_controls"]` for `subset_save`, `subset_rename` and
`subset_delete`. Use one request with an action, or three requests; whichever matches how `NanowellRules.saved` is
stored. It returns the "before". The four nanowell requests that take `NanowellRules` can already read a saved subset by
name, so check that a saved one is then usable by them.

### R10. Local tracking setup

Owed entries: `OWED_COMMANDS["AC1"]` for `analyze.tracking_controls.analyze_track_local_setup` and
`analyze.tracking_env_controls.loctrack_test`. It follows ruling S2, and is a job like R4.

### R11. Delete or crop across a scope

Owed entries: `OWED_COMMANDS["AC1"]["review.features.preview._frame_scope_controls"]` for `*_plate` and `*_reset`. The
scope picks the wells, fields and timepoints a Delete or Crop acts on. `edit_image` already edits one image; extend it
with a scope, or add `edit_cells_in_scope`. It follows ruling S3.

### R12. Sample-variable values

Owed entries: `OWED_COMMANDS["AC1"]["review.features.home.variables.controls"]` for `value_up`, `value_down` and
`value_remove`. The roster says `save_groups` can only take a value off its wells, so add the value order (and removal)
to `save_groups`' variable fields, or add `set_variable_values`. It returns the "before".

### R13. Saved cell sets

Owed entries: `OWED["AC1"]["review.features.saved_cells.controls"]` for `exclude` and `rename`, plus the two
`review.features.home.cell_gating.saved_cells_view` `__init__` sites in `_agent_inputs_roster.py`. Add `rename` and an
`excluded` choice to `save_cell_list` or a sibling request. Picking the excluded set changes every plot's numbers, so
report `changes_results` the way `save_cell_list` does (`review/features/agent/cell_lists.py`, ~line 105). The refusal
to take away a list that is in force (`cell_lists.py`, ~line 84) needs re-reading once excluding is an agent's choice
too; say in the row what it becomes.

### R14. Copy or reset analysis

Owed entries: `OWED_COMMANDS["AC1"]` for `ui.dataset_tools.*`, `review.core.recipe_view.copy` and
`review.core.reset_scopes_view.reset`. Covers copying another dataset's groups, gates, ratios, export groups and saved
plots, and resetting the view or saved analysis by scope. It follows ruling S3. The other dataset must be under an
`--allow` folder.

### R15. Otsu auto-threshold

Owed entries: `OWED_COMMANDS["AC1"]["review.features.home.cell_gating.controls"]["auto_threshold"]`. `suggest_cutoff`
already scans one channel and saves nothing. Add `auto_thresholds` (every channel, by Otsu, kept through the same path
as the button), or a `method="otsu", keep=True` form of `suggest_cutoff` followed by `save_cell_rules`. Whichever is
chosen, the button and the request must produce identical cutoffs on a fixture where Otsu and the existing scan disagree.

### R16. Appearance preset

Owed entries: `OWED_COMMANDS["AC1"]["review.features.export.controls"]["save_preset"]`. A request to save the current
appearance settings as a named preset, through the export page's own preset store.

### R17. Multi-key cell sort

Owed entries: the `review.features.image_browser.cell_browser.sort_view` `add_sort_row` sites in
`_agent_inputs_roster.py`. `CellImages.sort_by` and `read_cells`' sort field are a single key today
(`agent/protocol.py`, ~line 864); the Cell Browser reads a list of `(field, direction)` (`read_sort_keys`,
`review/features/image_browser/cell_browser/controller.py`, ~line 147). Accept a list while keeping the single-key form
working, since it is in the snapshot and in clients' saved prompts.

### R18. Dataset notes

Owed entries: the `review.features.home.tab_view` `_build_notes` site in `_agent_inputs_roster.py`. Add `read_notes` and
`save_notes`, the latter returning the "before". Notes are the person's words: decide in the build whether an agent may
replace them or only append, and write the reason in the row.

### R19. Clear the person's saved plots

Owed entries: `OWED_COMMANDS["AC1"]["review.features.saved_plots.controls"]["clear_all"]`. It follows ruling S4. If it
is approved, extend `remove_saved_plot` to the person's plots behind approval, rather than adding a second remover.

### R20. QC focus-score distribution

Owed entries: `OWED_COMMANDS["AC1"]["review.features.qc.controls"]["qc_focus_curve"]`. A read-only request, or a `kind`
of `draw_plot`, that draws the plate's focus-score distribution with the QC page's renderer.

### R21. Four small fields

Owed entries, each in `_agent_inputs_roster.py` unless noted:

- `review.features.image_browser.review_image._side_views_page` `build`: side views through a point. `batch_export`
  draws the maximum over the field; add a crosshair point to the request that draws the segmentation view.
- `review.features.image_browser.playground.nanowell_view` `build_nanowell_section`: find the array in an archive or
  frame and return the run settings it implies.
- `review.features.image_browser.image_table.builder_view` `combo`: one channel's nanowell fold-change baseline, as a
  field of `image_grid`.
- `review.features.image_browser.cell_browser.criteria_view` `_SourceCombo`, and
  `OWED_COMMANDS["AC1"]["review.features.saved_cells.controls"]["view_gate"]`: list the cells of a gate drawn on a
  nanowell value (`nw::` columns), which no `where` can name today.

Split R21 into four rows if any one of them turns out to need more than a field.

### R22. Local storage and track correction

Owed entries: `OWED_COMMANDS["AC1"]["ui.local_storage_view"]["clear"]`, and the
`review.features.tracking.editor_toolbar_view` `__init__` site in `_agent_inputs_roster.py`. It follows ruling S5. A
declined item is rewritten in its roster as the person's own, with the reason, which counts as done.

### C1. Close

1. Declined rows: rewrite the owed entries of R11, R14 and R19 as the person's own (`COMMANDS` with `()` and a reason
   that cites ruling S3 or S4), so the owed rosters list only what is still owed.
2. Reconcile: for every row chosen, check against the tree that its owed entries are gone from the owed rosters and that
   the new requests are named in the normal answers. List any owed line still present and why.
3. Documents: ARCHITECTURE.md §6c and the user manual's agent section describe the new requests as true now.
4. The whole fast lane once (`ALLWELL_FULL_LANE=1 scripts/test.sh`), `tests/test_agent_mcp_server.py` in the agent
   environment, and `scripts/preflight.sh`, each reported against its commit.
5. Open the pull request last; delete this file in it and say so.

## 4. Found along the way

Things found while building that belong to no row go here, one line each, before the close decides what happens to them.

## 5. Rulings

The answers to section 2, with the date, are recorded here as they arrive.

- **Scope, 2026-12-30:** Full.
- **S1, 2026-12-30: yes.** Recorded as option (c), the recommended one: an agent may list, save, change and delete
  remote connections, and each save and delete asks the person's approval in a form, the way `start_run` does. Listing is
  read-only and returns no secret. (The user answered "yes" without naming an option; if they meant (d), without
  approval, this line and rows R2 and R3 change.)
- **S2, 2026-12-30: yes.** Installing All-Well on a server (R4) and downloading and testing the tracking environment (R10)
  are allowed behind the person's approval, marked destructive and as reaching beyond this computer, the way
  `request_node` is.
- **S3, 2026-12-30: no.** An agent may not delete or crop cells across a scope (R11), nor copy another dataset's analysis
  over this one or reset it (R14). Both rows are declined.
- **S4, 2026-12-30: no.** An agent removes only the plots it saved; `remove_saved_plot` stays as it is. R19 is declined.
- **S5, 2026-12-30: (c), build both.** Clearing local storage (`ui.local_storage_view` `clear`, the areas of
  `core.local_storage`) is a request behind the person's approval, marked destructive; it takes the areas to clear and
  skips what is in use, as the window does. Track correction is built as requests that name cells by track and frame
  (`link_cells`, `cut_link`, `merge_cells`, `erase_cell` or similar, matching the editor's Link, Cut, Merge and Erase),
  through the editor's own code, each returning a "before" that undoes it. Track edits save without asking the
  person's approval (confirmed by the user on 2026-12-30), like the other undoable changes inside the open dataset. Split R22 into two rows if either proves
  larger than half a row.
