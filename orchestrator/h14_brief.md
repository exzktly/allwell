# H14 — repair two guards red on the integration branch (stage 1)

Base: origin/claude/kind-hypatia-zqnzam (latest). Branch zstack/h14. One commit, push. ALLWELL_TEST_WORKERS=1;
touched files + guard family; ruff. Mutations on copies restored by cp; never git checkout/reset in scripts.

1. tests/test_home_collect.py::test_the_page_opens_no_files fails: "Home must not read the dataset". Path:
   hc.run_parameters (review/features/home/collect.py:~689) → acquisition_record(ctx) (:~222) →
   review.domain.acquisition_time.read_acquisition_record → util/acquisition_record.read_record_file → open.
   Introduced by H9f (merge f21baff4f; commit d2d37c09a, the one Measured-on line, Q93).
   ORCHESTRATOR RULING: keep the test's premise (Home opens no files). Read the acquisition record once at dataset
   load, into the dataset's loaded state (find where pipeline_info.json is read at load — review/domain/viewer_state
   / the load path — and put the record beside it on the same typed state object; no new loose app._ attribute), and
   have Home's Measured-on row read it from there. Every other reader of acquisition_record(ctx) in Review that runs
   on a page build should use the loaded copy too; list them. Prove: restore the file read in Home → the test fails
   with its AssertionError.
2. tests/test_track_feature_removable.py::test_a_test_that_stays_names_the_feature_only_where_the_roster_says_how_it_copes
   fails, offenders tests/test_zstack_frame_reads_name_a_view.py (T3 merge 9bd11a51e: its allowance roster names
   review/features/tracking/_smfish_overlay.py::Overlay.count) and tests/test_zstack_shared_helpers.py (H9e merge
   14c8f8c4c: imports review.features.tracking.z_note_compute.measured_z_note and
   review.features.tracking._remeasure_reads._recorded_focus_plane). Make each cope with the tracking feature's
   absence the way the roster's existing entries do (read tests/test_track_feature_removable.py's
   TESTS_THAT_NAME_THE_FEATURE and copy an existing pattern), and add both to the roster with how. Check the
   removal test itself (test_feature_removal / the tracking removal test) passes with the feature deleted, if the
   guard offers a way to run that.
Report: commit, each item's test and mutation, test counts.
