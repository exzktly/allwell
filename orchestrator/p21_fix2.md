# P21 round 3 (Opus REJECT of zstack/p21 9109712cf)

Work on zstack/p21 from 9109712cf. First merge origin/zstack/pr-next (resolve by editing markers; then check
`git diff origin/zstack/pr-next --stat` lists only P21's files). Do all five.

1. HIGH, remote: the client computes settings keys from argv alone (pipeline/cli_args.py:1037 settings_key_from_argv, via
   services/remote_finished_wells.settings_key_either_way), so it never carries classical_seeding while the host records it.
   Reviewer reproduced with real recorded output (classical run with an acquisition record at 0.202, client calls with the
   identical argv): refuse_remote_mixed_incremental(argv + --incremental) refuses "What differs ..." when nothing differs; same
   with recovered=True (the app's automatic recovery after a stopped remote run, services/pipeline_runner.py:2590); finished_here
   returns [] for a finished well (whole plate re-uploaded); and the silent mix: a well measured with no record (5 px), then a
   record added, still gives finished_here == ['C01'], so its 5 px rows stay beside new µm rows. services/remote_batch_resume.
   _settings_stamps has the same blind spot. Fix: the client-side key applies the same derivation from the local input_dir (its
   acquisition.json is local): one function (reuse run_classical_seeding / the _payload path) used by settings_key_from_argv,
   settings_key_either_way and _settings_stamps — not a second copy of the rule. Tests for each of the four reproduced cases
   (refusal when nothing differs -> no refusal; recovery -> no refusal; finished_here finds the finished well; the 5 px-then-record
   case -> not reported finished / refused). Check whether a volume run's pixel size taken from the record (resolve_volume_plan)
   had the same argv-only gap before P21 and say so; fix it through the same function if it is the same mechanism.
2. The refusal names the pixel size truthfully (user ruling Q118): util/settings_digest.py settings_difference reports
   "--pixel_size_um" for the seeding; make it read "the pixel size (the classical segmenter's seed spacing follows it)" in the
   "What differs:" list. A volume run whose --pixel_size_um flag itself differs keeps naming the flag. Update the tests' exact
   sentences.
3. Do not recommend --force_wells as the remedy under --incremental anywhere P21 wrote it (a forced well's new rows are dropped
   by the incremental merge today — a separate row, P23, fixes that). The refusal sentence's remedy is the existing one P12 wrote
   (re-run without --incremental / Redo it); check what it says and leave it if it does not name --force_wells with --incremental.
4. README_WellViewer.md ~line 8613: restore K10's sentence "Tracking is not offered on a whole-volume run, so there is no cell
   to re-measure there." (deleted by the earlier copied-file revert).
5. Small docs: tests/test_zstack_public_classical_seeding.py's module docstring still says the volume "is bounded and not
   pinned" (it is pinned on matched counts now, with the P22 comment); the PUBLIC_DATA_FILES reason in tests/_lanes.py should
   mention the matched counts. Optional: add a row for the derived seeding key to tests/test_reuse_is_keyed_completely.py with
   its reason; optional: test_zstack_volume.py:264 pins the exact voxel count from segment_classical instead of rel=0.2.
Mutations: for each new test, break the code and report the AssertionError.
