# D1 stage-1 round 2 (review: ACCEPT WITH SMALL FIXES of zstack/d1 304ae3b9c) — ARCHITECTURE.md only
Work on zstack/d1 (fetch; merge origin/claude/kind-hypatia-zqnzam into it first; commit on top; push). Check each
against the code it names before writing.
1. ~11624: "`ome_explode` follows the same rule for its own ragged check." is false. Write: "`ome_explode` leaves Z
   out of its ragged check whether planes are kept or projected: each position is read for its own depth
   (`_ragged_positions`), so positions of different depth convert to stacks of those depths." (pipeline/ome_explode.py:277)
2. Z chain (§6.7 "The Z chain, end to end"): drop the `pipeline/run_settings_log.py` clause (it logs segmentation
   settings only), or name the real Z log site if one exists before the run.
3. Z chain: "`services/run_detect.resolve_detection` (called by `start_run`) fills `z_handling = "max"` for a job that
   asks for detection over stacks and carries none."
4. Z chain: replace "the decode door" with `ImageRepository.array(…, z=…)` (`review/data/zip_members.open_imgref_as_array`).
5. ~25139: "The tracking step and the nanowell locator read their members through `load_2d_reduced` under the same
   spec (`pipeline/tracking._read_raw_plane`, `pipeline/nanowell_tiles.TileReads`); whole volume is not built."
6. Z chain: add that `--z_handling planes` is refused too ("Each plane separately is not available yet.", cli_args.py ~717).
7. Qualify the three "first page" sentences (~24914 `first_2d_plane` "One rule turns what a reader returned…",
   ~17189 auto-threshold sampler, ~24951 Review's decoder "a stack decodes to page 0, the plane the pipeline measures")
   to "with no Z handling", and say that under a handling the empty-well sampler and the Otsu input frame read through
   `load_2d_reduced`.
8. Rewrite the history words at ~11604 "now quotes its own numbers", ~12269 "…now, so the frames…", ~12290 "An RGB
   file is now refused", ~12308 "used to come back as one empty result" in present tense.
9. Module map: name the full path once for each of the nine modules with none (analyze/zstack_measure_dialog.py,
   pipeline/zstack_load.py, review/core/z_note.py, review/features/image_browser/playground/zbar_view.py,
   review/features/image_browser/review_image/worker.py, review/features/nanowell/z_bar_compute.py,
   review/features/nanowell/z_bar_view.py, review/features/smfish/zbar_view.py,
   review/features/tracking/z_note_compute.py) in the paragraph or table that describes it (not a new list); move the
   nanowell tree's `←` note to the end of its file list.
Also: `pipeline/auto_threshold.py:330-335`'s code comment has the same "first page" staleness — fix that comment too.
Update CLAUDE.md's ARCHITECTURE line count if it moves past a rounding step. Run test_doc_version_sync,
test_docs_fences_close, test_one_word_per_concept, test_architecture_contracts, test_focus_claims_stay_measured,
ALLWELL_TEST_WORKERS=1. Report per item.
