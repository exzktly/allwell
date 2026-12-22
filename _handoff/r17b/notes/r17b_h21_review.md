# R17b (round 4) and H21 — fresh review

Worktree `/home/user/allwell/.claude/worktrees/r17brev`, detached at `origin/zstack/h21` `c5f8dbfa4`, merged locally with
`origin/zstack/stage3` `9702c8492` as `de17962ee` (one conflict, in `_Docs/Markdowns/Z_STACK_TRACKER.md`: rows H20 and R18
taken from stage3, rows H21 and R17b kept from h21, row H22 added from stage3). Not pushed.

- **R17b: ACCEPT.** Round 4 fixes all 11 findings of the third review, each with a test that I watched fail on the fix's
  mutation. What remains is low and needs no new round.
- **H21: REJECT.** Moving the loop off the GUI thread is sound in its main mechanism, but it creates three defects
  the old serial loop could not have:
  - (1) Statistics computed on the worker are stored in the shared stats cache with no epoch check, so the window can
    show stale numbers.
  - (2) The Scatter export writes its group's hover metadata into the live Scatter page's dict, from the worker.
  - (3) Cancel and a dataset load wait for a whole group rather than one figure in every mode but Side views, and
    the README and tooltip say "before its next figure".
  - Neither the thread isolation nor the load-stops-the-run wiring has a test in the fast lane, so CI does not check them.


## R17b — ACCEPT

### The round-4 fixes, checked against the 11 findings of `r17brev3_report.md`

| # | Fix | Checked | Mutation, run on `de17962ee` |
|---|---|---|---|
| 1 | Film frame read through `bytesPerLine` (`_film_side_view.py:49-55`) | correct for every padding. The tests compare with `QImage.pixelColor` at sides 49–52 and with the film's own `_compose` frame at an odd window. | old tight-packing read restored: **4 failed**, `the XY panel is not the film's frame, pixel for pixel` |
| 2 | Axes marked `_aw_own_style`; `apply_export_style_prefs` skips them (`plot_style.py:1360-1364`) | My probe ran a side-views figure through `apply_export_style_prefs(DEFAULT_EXPORT_STYLE_PREFS)`: axes positions, ticks (text, size, rotation), limits and figure texts are byte-identical before and after, and no layout engine is set. | skip removed: **1 failed**, `a grid line over the image` |
| 3 | `SideInputs.publication`: `CPub` background, text and edge inks | correct | (asserted in the same test) |
| 4 | Segmentation page's saved range (`lut_by_channel[channel.lower()]`, the key every writer uses) and `review_image.tint_color`, for the whole run; first field's min–max when none is saved (the page's own fit rule, `renderer.py:1041`); `lut_lo`/`lut_hi` in the CSV (Q212) | correct | `_run_window = None` at start: **1 failed**, `(140.0, 1040.0) == (150.0, 900.0)` |
| 5 | `inflight` generation: a cleared job is superseded even when its key is asked for again; a request made after the clear waits behind it | correct | `superseded` without `inflight`: **1 failed**, `[False, False] == [True, False]`. Without `or self.inflight is not None` in `get`: **1 failed**, `assert (2 == 1)` |
| 6 | Burst test with `keep=2` | now bites | `if result is SUPERSEDED:`: **1 failed**, `['a', 'd'] == ['d']` |
| 7 | CSV written alone when every group is skipped (ruling #7) | correct | `_write_skipped_csv` made a no-op: **2 failed** (`FileNotFoundError` reading the CSV the test expects; a real failure on the artifact) |
| 8 | `Pixel size unknown: planes drawn ×N` head; the CSV note is the figure's own head line | correct | — |
| 9 | No crosshair or `x · y` readout over a maximum (ruling #9) | correct | crosshair forced on: **1 failed**, `[4, 0, 0] == [0, 0, 0]` |
| 10 | Page-tour stop waits for a settled draw, bounded at 30 s | correct | — |
| 11 | `clamp_centre` on press and on drag | correct | clamp removed from the drag: **1 failed**, `195.27 == 48` |

### Remaining R17b findings (all low; none needs a new round)

1. **The attribute is spelled twice.**
   - **Where:** `review/core/plot_style.py:1363` tests the literal `"_aw_own_style"`; `side_views_figure.OWN_STYLE_ATTR` (`:67`) defines it.
   - **The defect:** a rename of one silently re-enables the grid pass. The own-style test would catch it, so the exposure is small.
   - **Fix:** define the constant in `plot_style` (core, imported by both) and have `side_views_figure` import it.
2. **Duplication (user rule): `_weakly` is defined verbatim twice.**
   - **Where:** `playground/_side_views.py:171` (R17b, `03e747597`) and `review_image/_side_views_page.py:62`, which came from stage3's `77f5e3d65`, not from R17b.
   - **Why it does not hold R17b:** the second copy is not R17b's own, so I am not rejecting R17b for it.
   - **Fix:** one helper (e.g. `core/weak.py`) used by both.
3. **The CSV written alone can clash with a previous export.**
   - **Where:** `side_views_panel.py:_write_skipped_csv`.
   - **The defect:** it writes `side_views_fields.csv` straight into the output folder. That overwrites a previous complete export's CSV, while that export's `batch_export_manifest.json` still lists the file. This is what ruling #7 asked for. Recorded only, so the orchestrator can decide whether the alone-CSV needs a name of its own.
4. **Two snapshot fields are never read.**
   - **Where:** `side_views_panel.py:_take_snapshot` (H21's code in R17b's file).
   - **The defect:** it stores `planes` and `data_dir`, and nothing reads either. Its docstring says "the plane range are the start's". The uneven-plane refusal reads `source_planes` live, before the snapshot.
   - **Fix:** drop the two fields, or use them.
5. **The tour's settled test passes on any message.** `tests/_page_tour.py:side_views_settled` counts any message other than READING as settled, so a stop that shows `UNREADABLE` passes as drawn. That is acceptable for a layout tour; noted only.

Earlier findings still standing: #12 (kept by Q201) and #13, which is H21 (below).

**Duplication search.** I searched for: QImage→array (one site), the tick rule (one, `plane_ticks`), a percentile or min–max LUT fit (the batch fallback mirrors the page's two-line rule; acceptable), and weakref helpers (finding 2).

## H21 — REJECT

### Findings

1. **BLOCKING (inferred from code, not reproduced). Statistics computed by the export worker are stored in the window's stats cache with no epoch check, so the window can show stale numbers.**
   - **Where:** `review/domain/stats_compute.py:1010-1025`, and its siblings at `:1057/1076`, `:1131/1152` and `:1181/1191`. They write `ctx.state.stats_cache.cache[key] = result` unconditionally, and on H21 they now run on the worker for line, bar, scatter-aggregate and Response.
   - **Why it is stale:**
     - The cache's `epoch` exists precisely because "an edit that clears `cache` without moving `rows_version` (QC, crop, the other verdict layers) would otherwise be followed by the store of an answer read before it" (`core/stats_cache_state.py:47-50`).
     - The rep key (`:1011`) holds no verdict version.
     - `review/data/plate_scan.py:63-69` is the existing off-thread caller, and it checks `epoch` before storing.
   - **The input that shows it:** start a line export, then exclude a well in QC while a group is being computed. The worker stores the pre-exclusion statistic after `invalidate()` has run. The window's next redraw of that group reads it, and it stays wrong until the next invalidation.
   - **Why it is new:** the old loop ran on the GUI thread, so no edit could interleave with a computation.
   - **Proposed fix:** give the worker a private cache for the run. Make `StatsCacheState` `ThreadScoped` with `cache` scoped to `{}` around `_body`. This also keeps a run's results out of the window's cache. Alternatively, apply the `plate_scan` epoch guard at every store in `stats_compute`.
   - **Also check:** the same for `PopulationStore.put`.
   - **Test:** hold the worker inside `group_replicate_stats`, call `invalidate_stats_cache` on the GUI thread, release, and assert the window-side cache holds no entry computed before the invalidation.
2. **The Scatter export writes its group's hover metadata into the live Scatter page's dict, from the worker thread. Confirmed with a probe.**
   - **Where:** `review/features/batch_export/scatter_panel.py:631` scopes `metadata=_rt.metadata`, which is the same dict object the window holds. `review/features/scatter/gating.py:293-297` (`render_scatter_points`) mutates it in place: `md[label] = data["metadata"]`.
   - **The probe:** a `_FeatureRuntime` with `metadata={"Live group": ...}`, a worker thread doing exactly that under `thread_scoped.scoped(rt, metadata=rt.metadata)`. Afterwards the GUI thread sees `{'Live group': 'meta', 'Export group': 'export meta'}`.
   - **Effect:** the live page's hover lookup gains the export's group labels. A concurrent iteration on the GUI thread (hover, hit-test) can raise `dictionary changed size during iteration`.
   - **Why the docstrings are wrong:** `thread_scoped`'s docstring and `_run.py`'s ("the window never sees an export's group") claim otherwise. (The leak of entries itself predates H21; the cross-thread mutation is new.)
   - **Proposed fix:** scope `metadata=None` (or `{}`) and `gate_render=None`, so the drawers assign fresh objects into the override.
   - **Test:** extend `test_a_mode_leaves_the_windows_group_selection_alone_while_it_draws[scatter cells]` to assert `ctx.runtime.scatter.metadata` is unchanged, by identity and by content.
3. **Cancel, a dataset load and the window's close wait for a whole job, not one figure, in every mode but Side views. The README and the tooltip promise "before its next figure".**
   - **Where:** the only checkpoints are `_run.py` `_body` (between jobs) and `RunControl.tick` (Side views only).
   - **The worst case:** `nanowell_panel.py:473-514` draws metric × well figures inside one job. An array map of a 96-well group is 96 figures per metric before a cancel lands.
   - **Effect on a load or close:** `cancel_and_wait` (`_run.py:280-293`) joins on the GUI thread for up to `_JOIN_S = 300` s. A dataset load or close during such a group freezes the window with no word on screen. Only the 300 s timeout logs anything, and then the load proceeds with the worker still running.
   - **Proposed fix:** call `self._run_ctl.checkpoint()` in `base_panel._save_figure` after `figure_drawn()`. It is the one per-figure site every mode passes, so every mode gets a per-figure cancel point. Set the progress label to `CANCELLING` before the join in `stop_run`.
   - **Test:** hold the first figure of a two-metric Nanowells group, press Cancel, and assert one figure.
   - **Also:** the README (`Cancel export stops the run before its next figure`) and `controls.py` (`tooltip="Stop the export before its next figure…"`) are wrong until this is done.
4. **The thread isolation and the load→stop wiring have no test in the fast lane, so CI never checks them.**
   - **Isolation:** `tests/conftest.py:31` sets `ALLWELL_EXPORT_INLINE=1` for the whole suite. The only threaded tests are `test_batch_export_runs_off_the_gui_thread.py` (Side views, which uses no `thread_scoped` scope), one Nanowells test, and `test_batch_export_run_app.py` (all `slow`). I mutated `thread_scoped.supports` to return `False`, so every scope becomes the old in-place swap that the window sees. All **291** fast-lane batch-export tests passed (every `tests/test_batch_export_*.py` but `run_app`, plus `test_csv_batch_export_eval.py`).
   - **Load→stop:** removing `stop_runtime_callable(ctx.runtime, "batch_export", "stop_run")` from `load_controller.py:584` left the fast-lane files green (**29 passed**). The fast test calls `stop_run` itself and never goes through a load.
   - **Proposed fix:**
     - a Qt-free unit file for `thread_scoped`: two threads, a scoped read, a scoped write, nesting, `adopted`, and `_live` returning to 0;
     - a fast-lane threaded test per figure mode against a stub ctx (the run_app file's comparison, without the app);
     - a fast test that drives `load_controller._load_directory_held`'s stop (or asserts the call order with a spy).
   - **Also:** consider making inline opt-in per test (a fixture), not opt-out for the suite.
5. **`rc_context` is process-global** (low; already listed as owed).
   - **Where:** `service.save_export_figure` and `_destinations.capture → widgets.fig_clipboard.render_figure_svg` enter `matplotlib.rc_context` on the worker.
   - **The defect:** `rc_context` restores a full snapshot (`dict.update(rcParams, orig)`). A GUI-thread `rc_context` that interleaves (Save figure, `plot_orchestrator.py:191`; copy to clipboard, `fig_clipboard.py:63`) can restore the other's value. The SVG case leaves `svg.fonttype="none"` set after both exit, which is the audit X17 leak.
   - **Proposed fix:** a module lock shared by the three `rc_context` sites, or pass the font type through the savefig backend's own `metadata`/kwargs and drop `rc_context` on the worker.
6. **The QObject bridge can be destroyed on the wrong thread** (low).
   - **Where:** `_run.py:259`.
   - **The defect:** `ExportRun` and its parentless `_Bridge` form a reference cycle. Once `_finish_run` drops the panel's and runtime's references, the cycle is freed by whichever thread's GC runs next. That can be the worker, or a `background_read` thread, so PySide deletes the QObject off its owning thread. On the `cancel_and_wait` path the queued `finished` event can still be pending for it.
   - **Proposed fix:** in `_deliver`, `self._bridge.deleteLater()` (GUI thread), and drop `_Bridge._run` to break the cycle.
7. **A dead snapshot** (low; see R17b finding 4). `_take_snapshot` claims the plane range is the start's, but it never reads `snap.planes`.
8. **Per-read overhead on opted-in objects** (info).
   - **The claim:** the module docstring says "one integer compare per read of an opted-in attribute".
   - **What I measured:** the Python-level `__getattribute__` makes every attribute read of `SelectionState`, `ChannelState` and `ScatterState` a Python call: 75 ns against 7 ns, ×10, for any name, methods included.
   - **Effect:** harmless at today's call counts. Make the docstring say it, or opt in through properties for the scoped names only.
9. **A modal opened from the worker runs a nested event loop** (info).
   - **Where:** `_ask_to_go_on`, run through `ctl.gui`.
   - **Why it is safe today:** at that point the worker holds no `scoped` layers, so `adopted` adds nothing.
   - **The risk:** a later `ctl.gui` call that opens a dialog *inside* a group scope would show every GUI-thread handler in that nested loop the export's group. That is worth a sentence in `RunControl.gui`'s docstring.

### Sound, and checked

- `thread_scoped`:
  - each thread sees its own layers;
  - a write to a scoped name lands in the layer;
  - `_pop` removes by identity;
  - `adopted` shows the worker's layers to the GUI only for the call;
  - an abandoned call does not run;
  - the race where the GUI starts `_begin_run` just as cancel is set is cleaned up by the next checkpoint's discard.
- Every mode goes through `_run_batch_jobs`, and no `processEvents` is left in `batch_export/`.
- The refusal (`_run_is_refused` → `_another_run_is_active`) comes before any panel state is written in every mode's `_run_batch`.
- `ExportCancelled` is a `BaseException`. No job code catches `BaseException` without re-raising (`_cell_rows.py:152/182` re-raise), and `core.safe.swallow` catches `Exception` only.
- `same_dataset` and `begin_load` are the single path that sets `data_dir` (`dataset_state.py:189`), and the load stops the run before it. `RowCache` and `PopulationStore` are locked.
- Mutations on HEAD of the merge, each caught:

| Mutation | Result |
|---|---|
| checkpoint made a no-op | **2 failed** (`assert (6 == 2)`) |
| refusal removed | **1 failed**, `Preparing the export…`, plus a teardown error from the two concurrent runs |
| staging not discarded when every group is skipped | **1 failed**, `the CSV alone: no figure, no manifest, no staging` |

## Runs, all on the merged tree `de17962ee` (h21 `c5f8dbfa4` + stage3 `9702c8492`)

| Run | Result |
|---|---|
| Fast lane: `gate.sh --heavy scripts/test.sh` with no file arguments, `ALLWELL_TEST_WORKERS=1` (includes the guard family, the ratchets, the whole-tree `_repo_scan` guards and the UI tests) | **21,781 passed, 46 skipped, 0 failed** in 1 h 07 min |
| Every-page render: `-m "" -k "stacks-desk] or stacks-phone-upright] or tracked-volume-desk] or tracked-volume-phone-upright]"` | **16 passed** in 6 min 21 s |
| `tests/test_batch_export_run_app.py -m ""` | **10 passed** |
| `ruff check .` | clean |
| Mutations | in a scratch worktree of `de17962ee` (since removed), the touched files only, one worker; results in the tables above |

