# K9 round 5 (Opus REJECT of zstack/k9 d10ecaa79). Work on zstack/k9; push `timeout 110 git push origin HEAD:zstack/k9`.
CLAUDE.md rules; ALLWELL_TEST_WORKERS=1; scripts/test.sh only, no whole lane.
1. Split sentence names the timepoint (Q184) AND is count-free (Q186, user 2026-12-20), verbatim shape:
   "cell {label} at {timepoint} would be split apart ({plane list}); edit it one plane at a time in Motile Tracker"
   (review/features/tracking/_return_controller.py ~:326). Update expected strings (tests/test_zstack_tracking_motile_apply.py
   :85 :153 :162 :180 :199) and ARCHITECTURE.md ~:19985.
2. Delete _pieces' own runs() grouping and the " and " join (~:351-361, :325); render the after-edit ORIGINAL plane set with
   one call to the shared helper (util/z_words.plane_list or pipeline.zstack.plane_words, as the uneven-planes refusal does):
   expected "(planes 1 to 3, 5)", "(planes 2 to 3, 5)", "(planes 2, 4)". Single-run detection by one comparison, no second
   grouping helper.
3. Add a test for a three-piece result (cell on positions 0-2, erase 1, paint 4 -> "planes 1, 3, 5", "split apart").
4. Test the exception-path "Also not applied" (~:261): apply_track_ops raises after every cell was refused.
5. Keep the FIRST refused reason per cell (~:306, setdefault); test it.
6. Note in your report that the repeat-loop test uses a stand-in previewer (for the tracker row).
Report per item: commit, tests, mutation shown.
