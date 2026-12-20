# C11 — a typed pixel size reaches the tracking step
Worktree: /home/user/allwell/.claude/worktrees/c11 (branch c11, from origin/zstack/c5 631d3d149, which holds the C5 end-to-end test). Push to zstack/c11. Read /tmp/claude-0/s/965629431244/scratchpad/e2e_common.md first.

Defect (found by C5): `--pixel_size_um` reaches the run's own measurements but not the tracking step. pipeline.tracking.well_scales reads the pixel size only from <in>/acquisition.json, so a plate with the size typed and no record is tracked with um_per_px null (no µm speeds/distances). The typed Z step already reaches it (tracking_launch._step_argv passes --z_step_um).
Rule (the user's ruling Q150 for the Z step, applied to the pixel size the same way): the acquisition record wins; a typed value is used only when the record states none. Match exactly how the Z step is handled in the step and in the record's semantics — read tracking_launch._step_argv, pipeline/tracking.py well_scales and the step's argparse, and mirror it; extract a shared helper if the two would otherwise duplicate the rule.
1. Add the step flag, pass it from the launcher (local and remote paths — check services/ for the remote launcher of the tracking step and its manifest), use it in well_scales under the rule above, record it as the Z step is recorded.
2. Remove the strict xfail from tests/test_track_end_to_end.py::test_a_typed_pixel_size_reaches_the_tracking_record so it passes; add a case where the record and a typed value disagree (record wins).
3. Fix the stale ARCHITECTURE.md sentence near line 19052 that says the step has "no Z-step flag" and "reads the record alone" for scales; README if it describes tracking scales.
4. Mutations: drop the flag from the launcher's argv; make typed win over the record.
Run: tests/test_track_end_to_end.py, tests/test_track_launch.py, tests/test_track_step.py, any remote tracking launcher tests you touch, the guard family as a set, ruff. ALLWELL_TEST_WORKERS=1 always.
