# I14 round 2 (review REJECT of zstack/i14 f1c127a2e)
1. BLOCKER: commit f1c127a2e duplicated ARCHITECTURE.md: +19,246 lines (30,177 -> 49,422); base lines 10943..end
   (incl. "## Change history") were appended a second time (two "## Change history" headings, at ~30174 and ~49410).
   Redo the doc change as ONLY the intended paragraph edit (~10942): take integration's ARCHITECTURE.md and re-apply your
   one paragraph. Check `grep -c '^## Change history' _Docs/Markdowns/ARCHITECTURE.md` is 1 and the line count grew only
   by your paragraph. Check README_WellViewer.md the same way.
2. A single coordinate is taken as one position: ome_import_compute.py ~558-559 uses len(single_cycle(stage_positions))
   == 1, but single_cycle returns input unchanged when it holds < 2 points and _stage_positions keeps only planes that
   carry coordinates (also vendor_positions). A 96-frame file with PositionX/Y on plane 0 only auto-applies 1 well x 96
   timepoints. Require len(stage_positions) >= n_frames (every frame has a coordinate) and all name one place before the
   coordinate branch fires. Test: one coordinate on 96 frames -> no suggestion (the old "records 1 stage position(s)" note).
3. The page text is false on the coordinate path: describe() (~485) always says "…and no stage positions". Give the two
   triggers their own reason ("all of its N stage coordinates name one place" vs "it records no stage coordinates and
   declares a time lapse"); assert both sentences; update the README sentence that quotes it.
4. In the ambiguous case (single image, n_frames > 1, no coordinates, no declaration) add one clause to the existing
   "records no stage coordinates …" note (view.py ~1055): "if this is one position over time, set Frame order to
   Timepoints within position" (use the control's real label). Test the note's text.
5. Guard so item 1 cannot recur unnoticed: a fast test that _Docs/Markdowns/ARCHITECTURE.md and README_WellViewer.md
   contain no repeated "## " (level-2) heading — first check the files on integration have none (if a level-2 heading
   legitimately repeats, restrict to the "## Change history" heading and say why). Add a bite case in
   tests/test_guards_bite.py. Put it in tests/test_doc_version_sync.py's neighbourhood or a new small test file in the
   docs lane (read how change_scope.py's docs lane picks files that read the documents, and make sure it is picked).
