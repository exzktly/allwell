# H14 round 2 (review REJECT of zstack/h14 001b2d39f) — all small
Branch zstack/h14, continue from 001b2d39f; first merge origin/claude/kind-hypatia-zqnzam.
1. tests/test_home_run_parameters.py::test_the_receipt_reads_the_acquisition_record_beside_the_dataset
   (~222-235) passes on the base and fails here (assert None == {'label': 'Measured on', ...}): it wires
   the old disk read (data_dir + in/acquisition.json on a SimpleNamespace). Rewrite it around the new
   contract: build the dataset with DatasetState().begin_load(tmp_path) after writing the record, and
   assert the row. Say in the commit that it pinned the behaviour H14 removes.
2. tests/test_zstack_frame_reads_name_a_view.py does not cope with Tracking deleted: in the deleted copy
   test_every_feature_package_is_named_by_the_registry fails ('the registry names packages that are not
   on disk: ['tracking']') because registry.py's _lazy_build strings remain. Drop 'tracking' from the
   ghosts when tests._track_build.in_this_build() is false.
3. tests/test_track_feature_removable.py:734 _EXPECTED_SKIP lacks the reason the roster's importorskip
   entries skip with ("the Tracking feature is not in this build"), so the slow removal test's
   stray == [] would flag them (also test_zstack_focus_column.py:113, test_frame_load_decode_failure.py:36).
   Add it, with a comment that the roster's importorskip entries skip with it. Check the comment there that
   seems to reject skip-coping and make it agree with the roster.
4. The liveness excuse is per-file not per-build: a stale review/features/tracking/gone_file.py entry
   passes in the full build. Excuse Tracking entries only when the feature is absent, via
   tests/_track_build.keep(ALLOWED, tracking=lambda k: k.startswith("review/features/tracking/")) (or
   the module's equivalent). Prove: the stale tracking entry now fails in the full build with an
   AssertionError. If the same per-file hole in test_row_cache_writers.py:272 and
   test_nothing_is_reachable_by_gesture_alone.py:74 is a one-line change to the same helper, do it too.
5. review/data/dataset_dims.py:189 source_planes opens in/acquisition.json on the GUI thread from
   home/triage/collect.py:464 and cell_browser/controller.py:417. Make source_planes read
   planes_of_record(ctx.state.dataset.acquisition_record) (the loaded copy) and update the
   test_zstack_cut_planes.py stubs (~324/346/371) to set acquisition_record. If source_planes is also
   called somewhere without a ctx, say where and keep a data_dir path only there.
6. Add a test that z_note.measured_on_line reads the loaded copy (open blocked, as the Home test does).
7. tests/test_deferred_imports.py::test_deferred_feature_imports_do_not_exceed_budget fails on the
   integration branch (67 > 66), pre-existing. Ratchets only move down: find the deferred feature import
   added by the Z work (git log -S on the importing line) and remove it by importing the right thing at
   the right layer; do NOT raise the budget. Report which import and how.
Run touched files + guard family + test_deferred_imports + test_home_* by name, ALLWELL_TEST_WORKERS=1.
Do not run the 30-minute slow removal test; the reviewer's deleted copy is at
/tmp/claude-0/s/965629431244/scratchpad/h14rev/tree (rebuild it from your branch the same way to check
item 2: copytree with _COPY_SKIPS, derive_profile.py --apply, _cut_the_descriptor, then run the two
files there). Mutations on cp copies. Commit with trailer, push origin HEAD:zstack/h14, hand back sha.
