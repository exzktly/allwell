# V9 round 6 (Opus review of zstack/v9 c548ac661: ACCEPT WITH SMALL FIXES)

Work on zstack/v9 from c548ac661. First merge origin/zstack/pr-next. Do items 1-4; 5-6 if cheap; 7 is note-only.

1. No test ties each threshold box to its header. review/features/home/cell_gating/controller.py:1896-1898 places boxes with
   `enumerate(present, start=2)` while gate_table_headers (gating_compute.py:213-215) builds the headers in a separate loop;
   `enumerate(reversed(present), start=2)` and `start=3` both stay green. Preferred: make gate_table_headers return the banks it
   placed (with their columns) and have the grid use that list, so the two cannot drift. Add a test that builds the real table
   (plane_gating / volume_gating fixtures) and for each column checks the header text at row 0 against which bank's edit map
   holds the widget below it (volume: col 2 "ThreshCountOn, voxel count" over thresh_count_edits, col 3 "ThreshSpots3DOn, 3-D
   spot count" over thresh_spots3d_edits; 2-D: col 2 spot count, no col 3). Prove both mutations fail it.
2. controller.py:1121-1123 `_on_threshold_edit_finished` maps kind -> handler by hand ({"frac","count","spots3d"}); a fourth
   bank raises KeyError. Derive it from the bank (ctx.features.call(cutoff_bank(kind).changed_service, ctx), as
   channel_state_controller.py:1413 does) so it is not on the "what a further cutoff needs" list; if it cannot be derived, add
   it to both lists (ARCHITECTURE.md ~6894-6906 and the CutoffBank docstring gating_state.py:141-150). Test an edit to each
   bank's box reaches its service.
3. controller.py:1918-1921: the volume box tooltip is the fixed ON_VOXELS_TIP; take it from the bank
   (_QUICK_EDIT_COUNT_TIPS[bank.kind][1] or the bank's own entry) so a future volume bank is not labelled ThreshCountOn.
4. gating_compute.py:221-224: in a volume dataset the "count" header tooltip still says "an smFISH Count ... carrying no spots"
   under a header reading "voxel count". Use the voxel wording the user approved for this cutoff (Q109/Q111 text, ON_VOXELS_TIP)
   in a volume dataset; 2-D unchanged. No new words.
5. (if cheap) review/data/metric_labels.py:71 decides "smfish_count counts voxels in a volume" a second time; ask
   bank_counts_voxels(count_bank_for_metric(key), volume) instead.
6. (if cheap) a test that the keys of _COUNT_CELL_TEXT, _COUNT_HEADER_TIPS and _QUICK_EDIT_COUNT_TIPS equal
   {b.kind for b in COUNT_CUTOFF_BANKS}.
7. Note only, do not change: split_metric_col (metric_labels.py:137) and Stats/Scatter channel entries still say
   "MCHERRY (spots)" for a voxel count in a volume dataset (the string is a parse key).
