# N10 round 2 (Opus REJECT of zstack/n10 0518fd8db)

Work on branch zstack/n10 from 0518fd8db, in your own worktree. First merge origin/zstack/pr-next
(currently 25acbb5a9; merge is clean). Commit and push to origin zstack/n10 after each item.
Read the N10 row and `#### N10` in _Docs/Markdowns/Z_STACK_TRACKER.md, CLAUDE.md §7.8 and §7.11.
ALLWELL_TEST_WORKERS=1, one pytest process at a time, never a whole lane, run only via scripts/test.sh.

## User rulings (2026-12-14)
- Q147: ADD "Cell volume fold change" as a metric on volume datasets: key "volume_fc" in
  distribution_compute.METRICS, VOLUME_ONLY, BASELINE_METRICS and VOLUME_LABELS, following the Baseline
  exactly like brightness_fc / confluence_fc. Label: "Cell volume fold change". README sentence about
  Cell volume following the Baseline becomes true; keep it.
- Q148: when a dataset has no volume_um3 column, read volume_vox, labelled
  "Cell volume (mean per cell, voxels)" (unit from qc_params.SIZE_UNITS, do not hard-code). µm³ when
  volume_um3 exists. Test both.
- Q149: N10's nine strings approved as written.

## Findings to fix
1. §7.11 control tests. One test per control, each on a fixture where right and wrong differ, each
   proven by its mutation going red (AssertionError):
   - Fixed cohort: drop nanowell 1's volume at t2 → endpoint set changes (mutation: skip cohort for volume).
   - Subset: drive the editor's field list on a volume page (field_choices(volume=True) via the real view).
   - Plot picker: through observation_compute.nanowell_metric_specs on a volume dataset dir.
   - Well statistic: nanowell means with odd spread, mean != median; assert the well value is the mean.
   - Statistics view: controller._compose_statistics shows the volume label.
   - Pop-out composite: nw-composite-outlines drawn dashed.
   - Also Baseline for volume_fc (new).
2. Batch Export Nanowells panel (review/features/batch_export/nanowell_panel.py ~227,239,392,447,449):
   pass volume=dataset_is_volume(ctx) (review/data/dataset_dims.py) to the _metric_labels calls and
   _resolve_metric; change controller.resolve_metric default to volume=False. Add a Batch Export case.
3. Duplication: one vector look-only linestyle constant in ui/dash_mask.py beside the raster rule
   (e.g. LOOK_ONLY_LINESTYLE); use it in both N10 renderers and in review/features/smfish/tab_view.py
   (~:960, currently linestyles="dashed"; check smFISH tests still pass, and say if its pixels change).
   Delete cell_outline_compute.FOOTPRINT_DASHES. One is_volume predicate (keep distribution_compute's or
   move to a shared place the three callers may import under layering rules); delete the other two.
4. Rename collect.CELL_AREA_COLUMNS to a name matching its contents (it holds volume columns), all callers.
5. Update ARCHITECTURE.md and README for the above. No version literals.

## Done means
Row files + touched siblings' test files + the guard family (as a set) + ruff green. Report per item:
commits, tests, each mutation and the exact failing test. List every file changed outside the row's Files.
