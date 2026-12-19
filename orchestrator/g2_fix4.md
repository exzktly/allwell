# G2 round 5 (Opus REJECT of zstack/g2b a94c67564; head bd447e43a)

Work on zstack/g2b from its current head, in your own worktree (local branch, push with
`git push origin <local>:zstack/g2b` after every commit). Rules: scratchpad/round_brief.md.
Reviewer probe (re-run it): /tmp/claude-0/-home-user-allwell/d14424ed-93a8-5454-9af6-eff5ec299f1a/scratchpad/rv4probe.py
(args: planes W H mem|time pixel_size), byte oracle byte4.py beside it.

1. DEFECT. A square seam tile is undercounted 1.24-1.58x at some pixel sizes. `_blend`
   (pipeline/nanowell_seams.py ~125-130) asks fused_crop for side = max(nw, nh) * pixel_size_um;
   fused_crop makes n = ceil(side / px), which is S+1 when the division lands just above S
   (1536 at 0.2 / 0.1 / 0.4 um; 450 at 0.7 um; 2304 at 0.24 ...). The crop is then (S+1)^2 and
   the slice to the tile is copied (4*Z*h*w bytes), which `_seam_blend_bytes`
   (pipeline/nanowell_run.py ~2204) counts only when h != w. Measured: 1536^2 x60 at 0.2 um
   1,092 MiB against 878 stated; 450^2 x120 at 0.7 um 193 against 122.
   Fix: ONE helper that returns the blend's real square side exactly as fused_crop computes n,
   called by both `_blend` and `_seam_blend_bytes` (the "square of the longer side" rule is
   written twice today, and this defect is the two drifting apart). Count the copy whenever the
   real square differs from the tile's own h x w (which then covers both cases). Add measured
   cases at a pixel size that rounds up (a square at 0.7 and at 0.2) to
   test_the_seam_blend_figure_covers_what_a_blend_holds_when_measured; watch them fail before
   the fix.
2. The constant's margin holds only from about 512^2 up (256^2 x3: 14 MiB measured vs 10 stated;
   300^2 x60: 37 vs 33). Either add a fixed ~8 MiB to the figure, or state in the code comment
   and ARCHITECTURE that it holds from about 512^2 up. Prefer the fixed term if it keeps the
   measured test's `peak > stated/2` bound on every case.
3. ARCHITECTURE says the rectangle copy is held "while the square is still held"; non-square
   tiles are overstated 1.3-1.5x (working set mostly freed before the copy). Say the figure is an
   upper bound for non-square tiles; keep the copy term (removing it fails 600x450x60).
4. Tests: add a measured case (3 planes, 1024x512) to the measured test, so the square-vs-h*w
   rule rests on a measurement (it would state 87 MiB under square = h*w against 129 measured).
   Fix the stale docstring of test_a_seam_tile_of_a_stack_costs_its_covering_stacks_in_the_tile_threads
   ("and one float64 plane").
5. Do NOT change the card sentences or the drift sentences (waiting on the user).

Mutations to run and report: square = h*w; copy never counted; helper bypassed in _blend only.
Run the row files (test_tile_register, test_zstack_nanowell_card, test_nanowell_seams,
test_zstack_nanowell_threads, test_nanowell_parallel, test_zstack_nanowell_volume) and the guard
family as a set; ruff. ALLWELL_TEST_WORKERS=1, one pytest at a time, no lane.
