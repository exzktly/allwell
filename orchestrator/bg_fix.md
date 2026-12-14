# bgmesh round 2 (Opus REJECT of zstack/bgmesh 28d6b856c)

Work on zstack/bgmesh from 28d6b856c. Follow impl_brief.md (ALLWELL_TEST_WORKERS=1, scripts/test.sh only,
guard family as a set, ruff, commit + push zstack/bgmesh after each item). Every fix gets a test watched
failing without it (mutation), and the report lists each mutation and the test that failed.

## Blocking
F1. Radius placeholder is not refreshed when Z handling or Pixel size changes (analyze/qc_section.py:118,
    analyze/form.py:168 connect only the background combo and the input field). Connect every input
    `_refresh_radius_hint` reads (state.z_handling, state.pixel_size_typed — find the real signals) so the
    box always shows the radius the run will use. Test: plate record 0.202 µm; set input -> "60 µm (297 px)";
    choose Whole volume and type Pixel size 0.5 -> "60 µm (120 px)"; back to One plane -> "60 µm (297 px)".
    Assert the hint equals what the run spec sends/resolves, not only the string.
F2. scripts/allwell_remote.py `_args_to_opts` (lines ~212-238) drops `background`, so it parses robust_mesh
    and sends sliding_disk. Carry `background` (and both radii) through. Add this site to
    tests/test_background_default_is_one_value.py's roster AND a behaviour test: no flag -> sends
    robust_mesh; explicit sliding_disk -> sends sliding_disk.
F3. analyze/qc_controls.py:120-129 BACKGROUND tooltip: mark Robust local mesh "(the default)" like the
    flat-field tooltip; fix the Rolling disk line fragment "(as on the command line)" (remove it). In
    pipeline/cli_args.py `--background` help, drop "recommended for structured/uneven background" from
    sliding_disk (contradicts the default) — describe it neutrally.
F4. Incremental refusal for a scaled radius names --tophat_radius_* the user never typed. Add a derived
    phrase like SEEDING_DIFFERENCE_PHRASE in util/settings_digest.py: "the background radius (it follows the
    pixel size)" used when the radius was scaled (not typed); and when --pixel_size_um itself is listed,
    drop the derived radius keys as settings_difference already does for the seeding key. Update the test
    that pins the old wording. Wording follows the existing seeding phrase's style; list it in the report.

## Minor (do them)
M-a. Cover the None guard in review/features/tracking/remeasure_compute.py:139 with a test that fails when
     it is removed.
M-b. Playground radius (review/.../playground/state.py:40, 50 px): follow the same default rule as a run
     (60 µm scaled when the dataset records a pixel size, 100 px otherwise) so the preview matches a
     default run. (Overnight decision under Q130 "follow the default"; flagged for the user at 9am.)
M-c. README: one sentence that a command-line run with --background robust_mesh and no radius now scales
     the radius when a pixel size is recorded (it used 100 px before), so such a run's settings key changes.
M-d. Loading a run's pipeline_info whose background_radius.source says it was scaled leaves the radius box
     blank (so it re-scales), not "typed". Home's receipt shows "297 px (60 µm, from the pixel size)" for a
     scaled radius. Test both.
M-e. DEFAULT_MESH_RADIUS_UM comment and README: state the measurement honestly — 60 µm restored CHO
     matches (2-D 9 vs 7, 3-D 6 vs 5) but CHO 3-D gives 15 objects vs 13 at 120 µm/raw, and 120 µm was
     equal or better on every measured row; 60 µm was the user's ruling (Q129). Numbers from
     scratchpad/bgm/meas.out.
Run log: add one line stating the settled radius and whether it was typed, scaled (with µm and pixel size)
     or the 100 px fallback.

Report: per item, commit, test, mutation result; every user-visible string added or changed, verbatim.
