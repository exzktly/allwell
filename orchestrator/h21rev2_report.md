ACCEPT

# H21 second review: Batch Export runs off the GUI thread

Reviewed tree: `f56cc6de2`. That is H21 `43b207b96` with `origin/zstack/stage3` `8b481889b` merged in. The merge commit is local to `/home/user/allwell/.claude/worktrees/h21rev2` and has not been pushed.

## Merge

- There was one conflict, in `_Docs/Markdowns/Z_STACK_TRACKER.md`, rows H20 and H21. I took stage3's rows (H20 is now done, and H22 is new) and kept H21's row from the H21 branch.
- Everything else merged automatically: ARCHITECTURE.md, README_WellViewer.md, `side_views_figure.py`, `_side_views_page.py`, `tests/conftest.py` and `tests/test_guards_bite.py`.
- The merged tree passed every test (lane below), so I found nothing to reconcile by hand.

## Runs, all at `f56cc6de2`

- **Fast lane:** `scripts/test.sh` with no file arguments, `ALLWELL_TEST_WORKERS=1`, through `gate.sh --heavy`. Result: **22,042 passed, 46 skipped, 0 failed** in 1:08:26. It ran without interruption. Record: `/tmp/allwell-test-reports/fast-f56cc6de2-20261221T201239Z.results`.
- **Full-app file:** `tests/test_batch_export_run_app.py -m ""` through `gate.sh --heavy`. Result: **10 passed**.
- **`ruff check .`:** all checks passed.
- **The fixer's two failures from its first lane (at `e5b3ac6a7`):** I re-ran `test_plot_export_parity.py`, `test_tracking_effective_data.py`, `test_tracking_film.py` and `test_tracking_launcher_window.py`. All **63 passed**.
  - **`test_the_runner_branches_a_notice_away_from_the_error_path`** — cause established. At `e5b3ac6a7` the scope wrapper had taken the name `ExportRun._body` and the job loop had moved to `_steps`. The test parses `_body` for `is_skip`, so it failed. `43b207b96` put the loop back in `_body` and renamed the wrapper `_scoped_body` (`_run.py:353-366`).
  - **`test_a_merged_cell_keeps_its_row…`**, and the errors in `test_tracking_film` / `test_tracking_launcher_window` in the same run — cause not established. H21 touches no tracking code, and all of these pass on the merged tree. The many setup errors across unrelated tracking files in that one run look environmental (a temp-directory or contention problem in that run), but I did not reproduce them.
- **The fixer's own lane at `43b207b96`:** when I last read its record, it had reached 20,518 of 21,829 tests with 0 failures.

## The seven findings of the previous review, each checked by running it

I made each mutation in a throwaway worktree of `f56cc6de2`. Each was run against six files: `test_batch_export_modes_run_off_the_gui_thread.py`, `test_batch_export_runs_off_the_gui_thread.py`, `test_thread_scoped.py`, `test_rc_context_is_locked.py`, `test_batch_export_nanowell_mode.py` and `test_batch_export_axes_and_cells.py`. Unmutated, those six give 88 passed.

1. **Statistics stores — fixed.** `StatsCacheState.cache` and `populations` are thread-scoped. `_run_mixin._run_stores` gives the run `cache={}` and a `RunPopulationStore` that reads the window's store but stores only into its own. The prefetch pool threads adopt the worker's layers (`stats_compute.py:765-776`). `PopulationStore.put` (`__setitem__`) on the run store lands in the run store only.
   - `_run_stores` returning `nullcontext`: **6 failed**.
   - Populations left shared: **5 failed**.
   - `cache=store.cache`: **6 failed**, including `test_an_invalidation_in_the_window_mid_group…`.
   - Pool threads not adopting the layers: **1 failed** (scatter aggregate, "the export left its state on the window").
2. **Scatter hover metadata — fixed.** The scatter figure is drawn under `scoped(_rt, …, gate_render=None, metadata=None)` (`scatter_panel.py:632`). Removing `metadata=None`: **2 failed** (`test_a_scatter_export_keeps_its_hover_data_to_itself` and the parametrised mode test).
   - I also checked whether any collector the export reaches writes other `ctx.runtime.*` fields. The scatter cell pools are written only on the `max_points` path, which Batch Export never takes. The bar export calls `render_bar_items` with `ctx=None`, so the live page's `xs` is never written. Nanowells' `draw_view` takes no ctx. Nothing else writes runtime state from the export.
3. **Cancel lands per figure — fixed.** There is a checkpoint after every `_save_figure` (`base_panel.py:2577-2581`), one at Side views' per-field tick, and a `between` callback in `write_cell_rows`. A load or close paints *Cancelling* before it waits.
   - No checkpoint after a figure: the Nanowells cancel test fails.
   - No *Cancelling* label: the load test fails.
   - The `between` wiring is not pinned by any test (low finding L1).
4. **Fast-lane tests of the threading — added, and they bite.**
   - `thread_scoped.supports` returning False: **12 failed**.
   - `stop_run` removed from `load_controller`: **1 failed** (`test_a_dataset_load_stops_the_running_export…`).
   - I added a reviewer-only probe, not committed: all five modes of the modes file run on their worker under `watching_widgets()`. **5 passed**, with no widget call off the GUI thread. That includes Response Curves, which the fast lane does not check this way (L2).
5. **`rc_context` under one lock — fixed.** `widgets/rc_lock.py` uses an RLock. The save, clipboard and Properties sites go through it, and a guard and its bite cases are in place. Removing the lock: `test_two_threads_saving_at_once…` fails. I also checked for a deadlock: `on_saved` and the gallery capture run outside the lock, so no `ctl.gui` call is ever made while the lock is held.
6. **ExportRun / `_Bridge` cycle — fixed.** `_deliver` clears `bridge._run`, then calls `deleteLater`, and drops a signal that arrives later. Removing `deleteLater`: the bridge test fails.
7. **Snapshot fields nobody read — fixed.** The Side views snapshot holds only `is_volume`, `um_px` and `um_plane`, and each is read in `_figure_of`.

The R17b leftovers are done: `OWN_STYLE_ATTR` is defined once, in `plot_style.py:35`, and there is one shared `side_views_load.weakly`.

Also checked and found sound:
- The re-entrancy of `_call_gui` against a load that is joining the worker: the worker polls for cancel every 0.05 s, so it cannot deadlock.
- `ExportCancelled` is a `BaseException`, and the only `except BaseException` blocks on the export's path re-raise (`_cell_rows`, `barplot/_pooled`, `scatter/_pooled`).
- Every route into a dataset load goes through `_load_directory_held`, which is the only `begin_load` caller, and so through `stop_run`.
- No silent `except`.
- `review/domain/stats_compute.py` importing `review.core.thread_scoped` breaks no guard. The module already imports `review.core`.

## Nothing blocks merging

## Low findings, which can be follow-ups

- **L1 — the `between` wiring has no test.** `base_panel.py:1791-1792` passes `between=ctl.checkpoint`. If it is changed to `between=None`, all 88 tests still pass. `test_a_cancel_between_wells…` calls `write_cell_rows` directly, so the panel's wiring is unpinned. A per-cell file of many wells would then run to its end after Cancel, and still keep nothing, so no output is wrong. The test needed is a panel-level one, holding a run inside `write_cell_rows`. It is more than a one-line change, so I wrote no diff.
- **L2 — some coverage exists only in the slow file, which CI does not run.**
  - Response Curves (and line, bar and scatter) are checked for widget calls off the thread only in `test_batch_export_run_app.py`. My probe shows they are clean today. Adding `watching_widgets()` to `test_each_mode_draws_on_its_worker…` would put this in the fast lane.
  - The `teardown_review_pane` → `stop_run` call is likewise pinned only by the slow file. Removing it leaves the six fast files green (88 passed). `test_closing_the_window_mid_export…` in `run_app` passed in my run, but I did not mutate against it.
- **L3 — group editing is not locked while a run is going.** Inferred from the code; I did not run it. Add group, Clear all, per-group clearing (`_grp_clear` does `grp.members.clear()` in place) and plate clicks into the active group all stay live during a run. The jobs are the panel's own `BarGroup` objects (`_groups_for_export` returns `list(self._groups)`). Before H21 such an edit could land only between jobs. Now it can land in the middle of a job, so one group's figure and its CSV could be drawn from different member lists, and nothing says so. It needs the user to edit the very group being drawn, mid-run. The fix is to deep-copy the groups at the start of `_run_batch_jobs`, or to lock group editing while `OutputState.running`.
- **L4 — one run can mix data from before and after an edit.** The run's private cache is never invalidated during the run. If the window makes a QC or crop edit mid-run, later groups in the same run can reuse answers from before the edit while other groups read new rows. The window's stores stay clean, which was the defect. The run itself is not internally consistent across such an edit, and only a mid-export edit can cause this.
- **L5 — README wording.** It says the progress line "names each figure as it is drawn". In group modes the line names the job (the group), not each figure. A Nanowells job that draws several metrics moves once per group.
- **L6 — small cleanups and costs.**
  - `_run_mixin.py:32` imports `DestinationSpool` only for a comment (`noqa: F401`).
  - `base_panel.py` re-exports `_scroll_into_view` / `_summarise_notes` with `noqa`.
  - `ThreadScoped.__getattribute__` is a Python-level hook on every attribute read of `SelectionState`, `ChannelState`, `ScatterState` and `StatsCacheState`, even when nothing is scoped. The docstring's "one integer compare" understates the cost. It is not measured as a problem.
- **L7 — the 300 s join limit.** `cancel_and_wait` waits up to `_JOIN_S` = 300 s on the GUI thread if a single figure hangs. It then logs and returns with the worker still alive, and the `same_dataset` checkpoint is the fallback. This is acceptable, but a load blocked for up to 5 minutes shows only *Cancelling*.

## Duplication

None found. The old `_run_batch_jobs` body moved into `_run.py` and `_run_mixin.py` and was deleted from `base_panel.py`. `_summarise_notes` and `_scroll_into_view` moved rather than being copied.
