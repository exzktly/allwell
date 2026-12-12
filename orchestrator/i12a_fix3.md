# I12a round 3 (review REJECT of zstack/i12a 1fce022a3 on the no-duplication rule; all round-2 items fixed)

1. Kept-depth rule twice: make `util/acquisition_record._kept_depth` public (`kept_depth`) and call it from
   `datasets/core/dataset_paths.dataset_depth` (dataset_paths.py:716-717). Delete the copy.
2. Depth-difference sentence twice (`concatenate_compute.py:570` z_warnings and `util/acquisition_record.py:586`
   z_record_differences): one function both call (in util/acquisition_record.py).
3. First-image depth probe twice and DISAGREEING: `dataset_paths._first_member_depth` re-implements
   `pipeline/zstack_record.first_member_depth` but takes archive order instead of sorted names. Delete the copy;
   call `first_member_depth` (extend it for a loose folder if Concatenate needs that). Test with the reviewer's probe
   /tmp/claude-0/s/965629431244/scratchpad/i12a_r2_probe.py shape (GFP 11 planes written first, BF 1 plane sorting
   first): Concatenate's depth equals the run's `first_member_depth`.
4. `z_warnings.step()` (concatenate_compute.py:555-561) copies `scale_warning.size()` (:523-530): one helper
   returning dataset 1's last and dataset 2's first timepoint record entries, used by both.
5. Pin Merge Plates' extent nulling: a test running `build_plate_merge_plan` with range_index [0,10] and [0,8]
   asserting `merged_info["z"]["range_index"] is None` (the reviewer's mutation back to the old rule passed all 86
   tests). Update the Merge Plates paragraph of ARCHITECTURE.md (~line 23127) and README_WellViewer.md (~11950) to
   say differing extent fields are nulled.
One commit, push origin zstack/i12a, report with the per-file counts and a mutation for items 3 and 5.
