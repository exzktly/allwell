# K15 round 3 (Opus REJECT of zstack/k15 ffe3cdb8f — small)

Work on zstack/k15 from ffe3cdb8f. Follow /tmp/claude-0/s/965629431244/scratchpad/round_brief.md.
1. caption_compute.notice_lead counts wells as len({well ...}); `m = len(cover.fields_left_out)` (fields) passes every test.
   Add a case where one well has two untracked fields: the lead reads "1 of 2 selected wells has ..." not "2 of 2 ... have".
2. Orchestrator decision: DROP the "wells this run processed" filter in process_microscopy's untracked_field_lines call, so an
   --incremental run's summary also lists fields an earlier run left untracked (they are still untracked in the dataset the user
   holds). Write that reason at the call site. Test: a record for a well outside to_process with a skipped field IS listed.
3. Move the resident-bytes check before drift estimation in track_field: resident_bytes depends only on shape, so a field whose
   masks alone exceed the limit is skipped before _drift_masks/estimate_drift/correct_stacks/cell_centroids run. The budget still
   goes into plan_tiles later. Make test_the_window_is_sized_after_the_masks_drift_correction_holds (or a new test) assert the skip
   happens before estimate_drift is called (spy it); watch it fail on ffe3cdb8f's order.
4. Wording (proposals; the user approves later — report them verbatim):
   - summary header -> "Wells with fields not tracked (their measurements are complete; each field's reason is in brackets):"
   - skip reason -> "too large to track: the masks drift correction needs come to <size> alone, and the limit here is <size> (ALLWELL_TRACK_MAX_STACK_GB); turn drift correction off to track it"
     (only say "turn drift correction off" if that is in fact what lets it through — check the code path; if not, drop that clause)
   - grid reason: when the field cannot be cut at all (1 x 1), say "even uncut it needs <size> to be linked and the limit here is <size> (...)" instead of "the smallest tiles it can be cut into (1 × 1 grid)".
5. Optional dedupe: tracking_launch._first_line and collect._first_line — make collect call the tracking_launch one.
Run the row's files (test_zstack_tracking_volume, test_track_untracked_fields, test_tracking_states, test_tracking_page -m "",
test_every_well_marker_reaches_the_plate, test_track_launch), the guard family, ruff. Report each mutation now failing.
