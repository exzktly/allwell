# K9 round 2 (Opus REJECT of zstack/k9 40009d9d0)
Work on zstack/k9 in .claude/worktrees/k9: first merge origin/zstack/pr-next. Fix all:
1. HIGH: a volume cell's plane ops are all-or-nothing (user Q178). Today a cell moved in Z with a gap gives
   "paint plane 6, delete 2, delete 3, delete 4"; the paint is refused (split), the deletes apply, the cell is erased,
   and the notice says "1 cell redrawn. 1 could not be applied." Preview the ops per cell (the same rule
   controller.preview_mask_ops/apply_mask_ops use); if any op of a cell is refused, drop every op of that cell; the
   notice names the cell and the reason (Q177), e.g. "1 could not be applied: cell 1 would be split in two (planes 2 to 4
   and 6); edit it one plane at a time." Reuse report.not_applicable's reasons (apply() drops them today). Fix
   _applied_words/_whole_cells so the sentence never contradicts itself. Test through ReturnOffer.apply with the real
   controller.apply_mask_ops on K11's fixture: the gap case leaves the cell untouched (voxels unchanged) and the notice
   says why; mutate to apply-what-fits and watch it fail. 2-D unchanged.
2. HIGH: tests/test_zstack_tracking_motile.py fails tests/test_zstack_tests_are_placed.py (autouse _room_for_the_stacks
   imports pipeline.nanowell_parallel). Stop importing the nanowell module there (preferred) or put the file in the right
   roster with the reason. Then run test_track_feature_removable.py -m "" -k a_tree_with_the_feature_deleted once (~6-9
   min) — it must pass.
3. Q176 (user): when no scale is sent, the send confirmation says exactly
   "Sent in voxels: the acquisition record states no pixel size or Z step." Test it.
4. Docs: ARCHITECTURE K9 paragraph — "scale is null when the record does not state both"; the split/refusal sentence must
   describe the fixed behaviour; README example uses the shared wording "planes 3, 5, 8" (Q175).
5. Low: pin nothing new for funtracks unless trivial; say in the report.
New user-visible strings beyond those above: list for approval. ALLWELL_TEST_WORKERS=1; touched files, guard family,
ruff. Push with `timeout 110 git push origin HEAD:zstack/k9` (no force-push). Report each fix with its mutation.
