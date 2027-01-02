# A17: third round, FIRST for the next free fix slot

Rejected a second time at e73608d47 (review-2-transcript.jsonl). Fixer: that Opus reviewer a052a0a7de3d15808 on a new
branch claude/quality-a17-r3 from e73608d47; then a FRESH Opus review. The image change itself is confirmed right.

Coordinator's decision: remove the folder-wide key qc_options.segmentation_frames_flatfielded and all that supports it
(claim_at_start, finish_flatfielded_claim, the .aw_flatfielded/ marks, wells_with_output if nothing else uses it, the
remote withdrawal, join_flatfielded_claim and its two calls). Nothing reads the key, two reviews found it untrue, and it
is most of the diff. Instead each well's existing `.aw_settings/<well>.json` (pipeline/settings_record.py) gains one
field saying which rule its segmentation frames were made by; absent means an earlier version. It is written only when
the well is written whole by this version, so an incremental run that adds rows to an older well leaves it absent.
settings_match must not change: an old well without the field is still reused. Frames that got no flat-field stay
listed under `uncorrected`. README and ARCHITECTURE say only this.
Keep: N1 names, N3, N4, N5, N6, N7. Merge origin/claude/practical-pasteur-2vdl78 (3872577da or later) first: the
Concatenate and Merge plates modules changed there.

## 2026-12-31 10:10 UTC: round 3 done at d33878aa6 (claude/quality-a17-r3); fresh review by a3ecbf39ab93e5305. On ACCEPT: whole selection, merge.

## 2026-12-31 10:20 UTC: ACCEPTED at bdfe1291d; whole selection queued (scratchpad/lane-a17.log), then merge.

## 2026-12-31 10:35 UTC: accepted; merged with the other two on claude/quality-merge-three (scratchpad/merge-three), whole selection running there (lane-merge-three.log); then fast-forward it into the integration branch.
## 2026-12-31 12:25 UTC: MERGED at 4dffeee94.
