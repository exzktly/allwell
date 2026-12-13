# R23 round 4 (re-review: ACCEPT WITH SMALL FIXES of zstack/r23 b21b5967b; item 1 required)

Merge origin/claude/kind-hypatia-zqnzam into zstack/r23 first. ALLWELL_TEST_WORKERS=1, scripts/test.sh only, no whole
lane, no git checkout/reset in mutation proofs.

1. REQUIRED. A build in flight across a dataset load/rescan caches the old dataset's field under the new dataset's key.
   ReviewImageState.clear_caches (state.py ~157) empties flatfield_field_cache but not flatfield_building, and
   collect._flatfield_key has nothing identifying the dataset; the worker also reads ctx.state.dataset.pipeline_info and
   data_dir while running (reference_array, source_planes), so a build spanning a switch mixes old refs with the new z
   block. Fix: a generation counter on ReviewImageState; clear_caches bumps it and clears flatfield_building;
   flatfield_field_async records the generation at start, and _landed/_failed discard the result (no cache write, no
   status, no on_ready) when it changed. Read the z block and data_dir on the GUI thread and pass them to the worker.
   Test: start the async build with a blocked stub, clear_caches(), swap the preview to a member with different pixels,
   redraw, release the old build, assert the new dataset's field (a fresh estimate) is what is cached and drawn. Prove it
   fails without the fix (expected: "the previous dataset's field was cached under the new dataset's key").
2. Nothing tests that the renderer repaints when the build lands (replacing its on_ready with `lambda: None` stays green).
   Add a test that captures the on_ready the renderer passes, calls it, and asserts a refresh ran and the raw frame was
   not cached as the flat-field frame while pending. Prove it with that mutation.
3. _flatfield_say("") clears the status line whenever ri.flatfield_status is set, which can wipe another feature's
   message written since. Clear it only when the text currently shown is the preview's own (or fix the docstring if that
   cannot be read); a test for the "another message since" case.
4. "Member's own planes, else the dataset's kept planes" now exists in frame_load.reference_array (~670) and
   zip_members._page_finder (~357), with different length checks. Make one shared helper both call, pick the correct
   length rule (state it in the docstring) and test the disagreeing case.

Run the R23 set (test_zstack_reference_frames, test_review_image_flatfield, test_review_image_state, test_playground,
test_playground_bridge_disconnect, test_worker_bridge, test_flatfield_core, test_zstack_frame_reads_name_a_view,
test_zstack_playground, test_feature_removal) and the guard family; ruff. Commit, push zstack/r23, hand back with the
commit id, the mutations' failure messages and counts.
