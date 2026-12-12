# I12a round 2 fixes (review REJECT of zstack/i12a 2290a736e)

Merge the integration branch first: `git merge --no-edit origin/claude/kind-hypatia-zqnzam`.

1. BLOCKING. The merged `z` block's `page0_wells` must be the union of both datasets' (tracker §7 I12a row,
   §10.16 "I8 -> I12a/I12b"). I12b already does this in `merge_plates_compute._merge_z_block`. Do NOT write a
   second copy: move the shared merge of two `z` blocks (union of page0_wells, nulling extent fields that differ)
   into one helper both tools call (e.g. in `datasets/core/dataset_paths.py` beside `z_summary`, or in
   `pipeline/zstack_record.py` if the pipeline side needs it), keeping Merge Plates' behaviour byte-identical
   (its tests must stay green unchanged). Test: z={"handling":"max","page0_wells":["A01"]} joined with
   {"handling":"max","page0_wells":["B02"]} -> ["A01","B02"].
2. BLOCKING. `z_summary` (`datasets/core/dataset_paths.py:708`) returns "" for any depth <= 1, from the record or
   the images (S4 converters write z_planes: 1 for every 2-D plate). This also fixes Merge Plates' line. Test with a
   record {"0h": {"z_planes": 1, "z_step_um": None}} -> "" on both pages.
3. The image-side one-plane guard is untested: give the flat raw fixture real one-plane TIFFs (the builder's
   `real_images=True`, or write them), and test that a real single-page raw dataset gives no Z line and no depth
   warning.
4. `datasets/concatenate/view.py:553`: while the gap field holds unreadable text, keep showing the pair preview's
   `z_lines` (they do not depend on the gap). Test it.
5. A `z` block on one side only: treat the missing side as unknown, so the merged block nulls its extent fields
   (planes_total, plane_indices, range_index, step_every, z_step_um) rather than claiming dataset 1's for dataset
   2's timepoints; page0_wells keeps dataset 1's. Use the same shared helper as item 1 (check Merge Plates' rule for
   the same case and make both agree; if they cannot, stop and report). Test it.
6. README_WellViewer.md:11397 says depth is held to the same 1 %; depth is compared exactly. Fix the sentence.
7. `planes_phrase` duplicates `util/acquisition_record._planes_phrase`: call one (make the acquisition_record one
   public if needed) rather than keep two.
One commit, push origin zstack/i12a, report per the implementer brief's step 5.
