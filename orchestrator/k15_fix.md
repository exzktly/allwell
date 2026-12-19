# K15 round 2 (Opus REJECT of zstack/k15 a0056e91c)

Work on branch zstack/k15 from a0056e91c. First `git fetch origin zstack/pr-next && git merge --no-edit origin/zstack/pr-next`
(pr-next now holds K6, which also edits pipeline/tracking.py: _field_graph, _write_geff, write_export; keep both).
Follow /tmp/claude-0/s/965629431244/scratchpad/round_brief.md (rules, tests, report). The orchestrator amends the row's Files
line: this round may touch pipeline/tracking_launch.py, process_microscopy.py, services/pipeline_runner.py,
tests/test_every_well_marker_reaches_the_plate.py, review/features/tracking/collect.py, review/features/tracking/caption_compute.py
(row K7 is being reviewed and also edits collect.py; keep your change there small and local).

Fix every item:
1. The per-well log line breaks tests/test_every_well_marker_reaches_the_plate.py (fails on a0056e91c, passes on base) and
   matches services/remote_batch_ledger._RE_PARTIAL ("Well A01 — PARTIAL") so a failed remote batch would list the well as
   having lost FOV-groups. Reword so neither _RE_PARTIAL nor pipeline_runner._PARTIAL_MARKERS matches, e.g.
   "Well A01: field 1 not tracked (<reason>)." — emit it from tracking_launch.track_finished_well (or keep it in the step,
   but one place), give it a roster row in the marker test and a ProgressTracker pattern in services/pipeline_runner.py,
   and add a test that _RE_PARTIAL does not match it.
2. Memmap lifetime: `stacks` is a local of track_well inside `with field_scratch()`, so the maps outlive track_field and are
   still mapped at close(): on Windows rmtree fails and every streamed field becomes "failed: PermissionError"; on POSIX the
   unlinked inodes stay allocated until the next field's read (disk peaks at two fields). Move read+track into a helper so
   no memmap is a local of track_well; use scratch = FieldScratch() with try/except.../finally: scratch.close() on the same
   statement as the existing except clauses (the finally runs after the except clause has released `err`). Add a test that at
   close() /proc/self/maps holds nothing under the folder (skip where /proc is absent); prove it fails on a0056e91c's shape.
3. Duplication: (a) one helper for "one dtype, else float32" used by _stack_images and the streamed branch;
   (b) name TRACKASTRA_BYTES_PER_VOXEL = 8 once, LINK_BYTES_PER_VOXEL = 4 + TRACKASTRA_BYTES_PER_VOXEL, and field_memory_bytes
   uses the named constant.
4. The spec's run-summary requirement: do NOT add the field to process_microscopy's partial_wells (that makes the run
   non-zero and advises --incremental, which cannot help). Add tracking_launch.untracked_field_lines(output_dir) -> list[str]
   reading tracks/*_record.json, one line per field whose status is skipped or failed with its reason; process_microscopy
   logs a separate "Wells with fields not tracked:" block beside the PARTIAL block (process_microscopy is 2,871 of 3,005
   lines). Test it through the run's own summary code path, and rename/replace test_a_field_whose_tile_cannot_fit_is_named_in_the_summary
   so its name matches what it asserts.
5. The Tracking page for a well with some fields tracked and one skipped/failed: add untracked: tuple[tuple[str, str], ...] = ()
   to collect.WellStatus, filled by generalising _field_reason (do not write the reading twice); caption_compute.notice_text adds
   "<WELL> field <fov>: <reason>." for a usable well with entries. One test through the page's real builder/collect path.
6. Memory budget: the 12 B/voxel is a floor. Count what is deterministic: the resident _drift_masks (T,Y,X) bool stack and the
   per-frame footprint_union (Z,Y,X bool) against the limit before sizing the window. Say in the docstring that the figure is a
   floor, that cell_centroids' per-frame transient (~69 B per foreground voxel) and Trackastra's own passes are not counted,
   and cite M6's re-run (host 1.4 GB on the CHO volumes, interpreter and torch included). Test the window shrinks by the
   counted resident bytes.
7. FieldScratch.require asks 2x the field's disk even with drift correction off: ask only for what will be written.
8. Report the spec's Reproduce-first figure: field_memory_bytes(50,(2048,2048),2,depth=30) = 125,829,120,000 B.
9. Add a test of a field split at a gap (longest run shorter than the field) so a "total frames" reading fails.
10. Docstrings: an empty allwell_track_* folder can be left behind on a kill; the volume prefers /scratch on a node.

Report new strings verbatim (the user approves wording). Run, besides the row's files: tests/test_every_well_marker_reaches_the_plate.py,
tests/test_remote_batch_ledger*.py (whatever exists), tests/test_track_launch.py, the tracking review files you touch, the guard family, ruff.
