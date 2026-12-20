# D1 round 2 (Opus ACCEPT WITH SMALL FIXES of zstack/d1 5ebea44bf)

Work in /home/user/allwell/.claude/worktrees/d1 (branch d1; pr-next a66ef5078 merged in). Push: timeout 110 git push origin d1:zstack/d1 .
Never run bare scripts/test.sh. Test with: ALLWELL_TEST_WORKERS=1 scripts/test.sh $(grep -l "ARCHITECTURE.md" tests/test_*.py) tests/test_doc_version_sync.py
Line numbers are the reviewer's (at c6da9f6c4); find by text.

1. ARCHITECTURE ~29298 §10.4 every-page timing: write "about 87 minutes at its default of three cases at a time: ~42 for
   `mini`, `nanowell`, `images`, `stacks` and `tracked` (35 cases), ~36 for `cho`, ~9 for `tracked-volume` (558 s);
   197 tests (49 cases × 4 tests + 1)". (`tracked` was inside the ~42 figure.)
2. CLAUDE.md ~485 "its ~78 minutes plus margin" -> ~87, agreeing with §2 line ~167.
3. ARCHITECTURE ~30075 micrometre columns: "carries `z_index` … and no micrometre column: `step_um` (links) and `path_um`,
   `net_um`, `mean_step_um` (tracks) are never written to a file; `pipeline.track_tables` derives them on read from the
   record's `um_per_px` and `um_per_plane_index`, so `expected` is the only place the fixture states the distances."
   (Check pipeline/track_tables.py:175-200.)
4. Remove Z-stack tracker-row references (the tracker is deleted at D3): 14495 "M8 recorded none"; 25748/25750/25755/25762
   "M2 found…", "M2 (an NVIDIA L4) measured…", "M2's 18.7 GB", "M8's crops"; 19386 "V5's API"; 18104 "(… what the
   segmenter used before P22)". Name the measurement case instead (e.g. "the `m2` case of `pipeline/zstack_measure.py`"),
   name the API by its module/function, and drop or rephrase the P22 clause without history words. Then grep the Z
   sections for any other bare Z-tracker ids (M\d, V\d, K\d, N\d, G\d, P2\d, R2\d, H\d, C\d, D\d, Q\d+ that are this
   tracker's — other trackers' ids such as the nanowell tracker's are out of scope; say which you left and why).
5. History words the pass introduced (~29376): "no longer widens" -> "does not widen"; "were fixed and hold no entry" ->
   "The Cell Browser's Z note and Segmentation on a sideways phone fit and hold no entry."
6. ~18143: derive_run_settings is "(`resolve_volume_plan`, then `run_classical_seeding`, then `resolve_background_radius`)"
   (check pipeline/zstack_volume.py:605-617); rephrase "the client's key lacked … and so differed" in present tense
   ("Over the flags as typed the client's key would lack … and differ").
7. ~10167: "(`planes`, *each plane separately*, or any other value)".
8. Optional: ~29920 "about 87 minutes" is wall time at three at a time, not "of work"; the review_image tree line (~2600)
   lists volume_view.py; ~1238 reword so the chip's page maps to an acquisition plane via frame_load.acquisition_plane,
   then the label stack is read at that plane (image_compose.py:192-193).
Report each item done with the new text's line.
