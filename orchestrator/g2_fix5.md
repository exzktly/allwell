# G2 round 6 (Opus narrow REJECT of zstack/g2b 2f3049640)

Work on zstack/g2b from 2f3049640, own worktree, local branch, push `git push origin <local>:zstack/g2b`
after every commit. Rules: scratchpad/round_brief.md. Reviewer probe:
/tmp/claude-0/-home-user-allwell/d14424ed-93a8-5454-9af6-eff5ec299f1a/scratchpad/rv5probe.py
(args: repo planes W H mem px [warm [x]]).

1. The caller wiring is untested. Replacing `pixel_size_um=prep.located.pixel_size_um` in
   `_tile_threads_why` (pipeline/nanowell_run.py ~2339) with 1.0 leaves every test green. Add one case
   that drives `_tile_threads_why` with a seam tile whose side rounds up at the located pixel size
   (450^2 at 0.7 um), so that 0.7 and 1.0 give different figures; assert the value. Watch it fail
   under that mutation.
2. SEAM_BLEND_FIXED_BYTES (5 MiB) is pinned by no test (set to 0, every test passes) and its stated
   reason is the cold `scipy.ndimage` import, which a real run never pays at the stack blend:
   `_prepare_timepoint` -> `_with_seam_tiles` -> `seam_tiles` already runs `_blend`/`fused_crop` on the
   2-D geometry image first, and locating imports ndimage before that. Warm, the per-pixel figure
   alone covers every small tile (256^2x3 8.4 MiB warm vs 10.1 stated by bytes/px alone; 300^2x60 30.9
   vs 33.5). Decision: REMOVE the fixed term. Make the measured test measure warm (one blend first in
   the process, or import scipy.ndimage first) so it measures what a run pays, and say so in its
   docstring. Restate in the code comment and ARCHITECTURE: the per-pixel figure covers the stack
   blend from <smallest size you measured warm> up; the earlier small-tile shortfall was the cold
   import. Make the code comment and ARCHITECTURE state the same bound, and the test's smallest
   case match it. Remove the false sentence "a tile smaller than that costs less than the figure says"
   unless you measure it true warm.
3. Do NOT change the drift or card sentences (waiting on the user).

Mutations to run and report: pixel size fixed at 1.0 in `_tile_threads_why`; constant per pixel -20.
Run test_tile_register, test_zstack_nanowell_card, test_nanowell_seams, test_zstack_nanowell_threads,
test_nanowell_parallel, test_zstack_nanowell_volume and the guard family as a set; ruff.
ALLWELL_TEST_WORKERS=1, one pytest at a time, no lane, never pip install.
