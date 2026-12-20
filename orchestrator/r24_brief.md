# R24 — the Image Table outlines the right plane of a whole-volume run, with its edits

Worktree /home/user/allwell/.claude/worktrees/r24 (local branch r24, from origin/zstack/c2, which carries C2's strict xfail that pins this defect). Push: timeout 110 git push origin r24:zstack/r24.
Read the R24 row in _Docs/Markdowns/Z_STACK_TRACKER.md, the "App defect" section of /tmp/claude-0/s/965629431244/scratchpad/c2_r1_report.txt (reproduction), /tmp/claude-0/s/965629431244/scratchpad/round_brief.md, CLAUDE.md.

Defect: review/features/image_browser/image_table/image_compose.py _load_mask_array (~154-184) calls frame_load.load_mask_array(ctx, cache, well, tp, fov) with no plane= (reads page 0) and edit_frame_mask(...) with no plane_indices, so plane-scoped edits are dropped and the Plane chip is ignored for the outlines.

Fix at the cause, reusing how Segmentation reads a volume's labels for a chosen plane or projection (find its path: volume_view.edit_mask / volume_mask.edited_stack / footprint helpers) — one shared reader, no copy. Under a plane chip: that plane of the edited stack. Under a projection chip (max/mean) on a volume: each cell's footprint, as Segmentation and the film do (check what Segmentation draws on a volume projection and match it). 2-D datasets unchanged (byte-identical label image).
Tests: flip C2's strict xfail into a passing test (remove the xfail marker); add a fast (no full app) test at the compose level that a cell on planes 2-4 is present at plane:2 and absent at plane:0, and a plane edit appears at its plane only; and a 2-D control. Mutation: drop plane= → the tests fail.
Also check the Image Table's other volume paths (the image itself under the chip is presumably right; verify the mask and the image come from the same plane) and the Generate line's claim.
Run: tests/test_tracking_editor_app.py -m "" alone; the image_table test files (find them: tests/test_image_table*.py, test_zstack_*image_table*) and image_compose importers; guard family; ruff. ALLWELL_TEST_WORKERS=1, one pytest at a time. No new wording. Never edit version.py or the tracker.
Report evidence and final hash.
