# bgmesh round 4 (Opus REJECT of zstack/bgmesh ed2774348). Reviewer scratch: scratchpad/rv/ (diff_cli2.py, all.txt).
Work on zstack/bgmesh from ed2774348; rules impl_brief.md. FIRST merge origin/zstack/pr-next (it now carries P22:
classical foreground/seed registries in pipeline/classical_segment.py and util/settings_digest.py) — resolve
conflicts by editing markers, keep both sides' behaviour, commit, push.

C1. Overnight decision (flag for the user at 9am): --pixel_size_um is accepted for any run (it is a fact about
    the images). Remove the robust_mesh gate in pipeline/cli_args.py::_refuse_volume_flags for it (keep the
    volume gate for --z_volume_method and --z_step_um, and fix that message so it no longer names
    --pixel_size_um). Help, verbatim: "The XY pixel size in micrometres. Absent: the acquisition record's. It
    sets the scale of a whole-volume run (--z_handling volume), robust_mesh's default background radius, and
    the classical segmenter's seed spacing." Tests: accepted with sliding_disk too; classical seeding follows
    it (basis micrometres); the existing volume-flag test re-pinned with the reason in the commit.
C2. Overnight decision (flag at 9am): a lone --pos_control_well or --neg_control_well is refused by BOTH CLIs.
    Move it, and the --min_nucleus_area_px check, into one shared validator in pipeline/cli_args.py called by
    process_microscopy.main and scripts/allwell_remote.py; one copy of each sentence. Tests: local and remote
    refuse with the same words (assert the actual local refusal, not a copy of the string); the form never sends
    a lone well (assert through the real spec builder). Fix the function name/test name claims if they change.
C3. services/pipeline_service.py imports pipeline.background (numpy, scipy) -> test_incremental_keys_shared::
    test_remote_runner_stays_imaging_stack_free fails. Move the background method constants (and the default
    radius constants) to a numpy-free module (util/ if that is where shared strings live; check
    test_a_module_lives_at_its_widest_use and layering), import from there in pipeline_service and
    util/settings_digest (drop the util->pipeline lazy import). Run that test; mutation: re-add the import ->
    it fails.
Non-blocking, do: give the SimpleNamespace ctx stubs in test_playground_dock_fits.py and
test_zstack_playground_bar.py a real DatasetState and restore the direct ctx.state.dataset read (remove the
getattr). Make the robust_mesh-exemption mutation fail with a readable AssertionError.
Then run the reviewer's wider set (57 files, list in rv/all.txt) with ALLWELL_TEST_WORKERS=1, the full-app
playground files with -m "", the guard family as a set, ruff. Report per item, mutations, strings verbatim.
