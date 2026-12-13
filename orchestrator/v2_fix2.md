# V2 round 2 (review: ACCEPT WITH SMALL FIXES of zstack/v2 a88d31aa9)
Branch zstack/v2, continue from a88d31aa9. Stage 2: do NOT merge the integration branch.
1. Sigma axes are untested: reversing the tuple in pipeline/smfish_filter.py:60 filter_volume
   (sigma_z on X) leaves everything green. Add a value assertion on an anisotropic scale: for a unit
   impulse, filter_volume(imp, VolumeScale(1.3, .65, .65)) == -gaussian_laplace(imp, sigma=(1.37*0.5,
   1.37, 1.37)) (np.allclose). Prove the reversal fails it with an AssertionError.
2+3. The 3-D filter's output is discarded by process_volume_group (correct_volume's 5th output unpacked
   as _), and nothing consumes it until V9. Orchestrator ruling: do not compute it in a real volume run
   until V9 — process_volume_group does not run the smFISH filter at all (no wasted float32 LoG per group,
   so VOLUME_PEAK_FACTOR needs no re-measure); correct_volume keeps the capability (its unit tests stay).
   The z block keeps recording the chosen setting (smfish_filter_z, smfish_sigma) because it is the
   user's setting and a reuse key, but ARCHITECTURE.md's "Correct" bullet and correct_volume's docstring
   say in one sentence that a volume run does not yet filter or count smFISH spots (row V9 adds both),
   and the record's documentation in ARCHITECTURE says the key states the setting, not a filter that ran.
   Add a test that process_volume_group with an smFISH channel does not call filter_volume or
   apply_smfish_log (spy), with a comment naming V9 as the row that flips it.
4. Move the volume -> mean blank conversion out of the shared reader (pipeline/io.py ~316
   load_2d_reduced) into pipeline/empty_well.py::_load_image_source (covers blanks and BaSiC plate
   samples); load_2d_reduced raises on "volume" again, as it did before V2. Keep the existing blank tests
   passing; add one that load_2d_reduced(..., z_spec volume) raises. Fix the docstring that says a caller
   "gets the mean": a phase channel takes its own best-focus plane. Write blank_reduction only when a
   blank or plate sample was actually read (or rename the key to say it is the rule) — say which.
Run row files (test_zstack_smfish_filter, test_zstack_volume, test_zstack_record,
test_reuse_is_keyed_on_the_settings, empty_well tests) + guard family, ALLWELL_TEST_WORKERS=1.
Mutations on cp copies. Commit with trailer, push origin HEAD:zstack/v2, hand back sha + per-item.
