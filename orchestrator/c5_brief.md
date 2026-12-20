# C5 — tracking end to end with real segmentation
Worktree: /home/user/allwell/.claude/worktrees/c5 (branch c5, from origin/zstack/pr-next). Push to zstack/c5. Read $S/e2e_common.md first (S=/tmp/claude-0/s/965629431244/scratchpad).

Gap: tracking is tested only with hand-built label stacks or with the linker step alone; no test runs segmentation then tracking then Review's reading of the tracks.

Build tests/test_track_end_to_end.py (fast lane):
- Render a plate of walking discs: 1 well, 2 fields, 5 timepoints, 3 discs per field moving a few pixels per frame in known directions, nucleus channel named as the run expects; classical segmentation (real).
- Run through process_microscopy.main / the run_main helper with --track (read pipeline/cli_args.py for the flag spelling and the tracking interpreter flag, e.g. --track_python). The linker: replace Trackastra with a nearest-centroid stand-in in the tracking subprocess (read tests/_track_well_fixture.py install_stubs and how existing tests stub the subprocess; prefer the same seam). It must not need Torch.
- Assert: tracks/<well>_record.json status "tracked"; the exact links (each disc one track of length 5, ids stable); the track table's values; and Review's tracking collect/loader (review/features/tracking/) returning those tracks for the well — values, not shapes.
- Parametrise over: 2-D; --z_handling max on 3-plane stacks (assert the linker received the projected 2-D frames); --z_handling volume --z_step_um 1 --pixel_size_um 0.5 with two discs that differ only in Z (same XY, different planes) — they must stay separate tracks, and each row carries z_index; the model recorded is "ctc".
- Mutations to show: swap two frames' order; make the volume path project before linking; drop z from the linker input.
