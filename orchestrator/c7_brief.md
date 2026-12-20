# C7 — Review loads a pipeline-produced regular whole-volume dataset
Worktree: /home/user/allwell/.claude/worktrees/c7 (branch c7, from origin/zstack/pr-next). Push to zstack/c7. Read $S/e2e_common.md first (S=/tmp/claude-0/s/965629431244/scratchpad).

Gap: Review's whole-volume handling is tested only on hand-built fixtures; nothing feeds it what the pipeline wrote.

Build tests/test_zstack_volume_review_load.py (fast lane; no ReviewApp — use the loader/readers directly):
- Reuse tests/test_zstack_volume.py's _plate / _run_real (move to a tests/_zstack_volume_plate.py helper if needed) with --z_volume_method linked and 3d, and the acquisition record _record(step=0.5, pixel=0.65, planes=5).
- Load the output through Review's dataset loader and domain/viewer_state.read_pipeline_info.
- Assert: the z block's volume_method equals what was asked and fallbacks is empty; the volume columns' values (3d gives [603, 363] voxels on that plate — confirm by running; linked must differ, assert both exact); review effective_mask.read_label_frame per plane returns labels whose ids match the CSV's nucleus_id for that plane; the volume columns are offered in the Property lists' source (the function the lists read), and absent in a 2-D run of the same plate.
- Also a no-Z-step run with 3d asked: fallbacks records {"asked":"3d","used":"linked","reason":"no Z step"} and Review's Pipeline info line shows the approved sentence ("The 3-D watershed needs the Z step, so each plane was segmented and the planes linked into 3-D cells.") — assert the text Review builds.
- Mutations: read label frames by file position instead of original plane; drop fallbacks from pipeline_info; swap linked/3d labels.
