# Audit: are these validated end to end? (user request, 2026-12-20)

User's words: "Has single cell tracking, and 3d cells by slice and by whole cell, both and regular and nanowell contexts
all been validated using end to end tests? If not, make sure to do this."

Read-only audit in /home/user/allwell at origin/zstack/pr-next (8ef4399f5). Do not edit files. Use a detached scratch
worktree if you run anything: git worktree add --detach /home/user/allwell/.claude/worktrees/e2eaudit origin/zstack/pr-next .

Matrix (each cell = one end-to-end path a user can take):
                         | regular plate (2-D)   | regular plate (Z stack) | nanowell plate (2-D) | nanowell (Z stack)
 A single-cell tracking  |  2-D tracking          | tracking on a projection / plane | ?  | ?
 B 3-D cells, by slice   |  —                     | Whole volume, "Each plane, linked" (z_volume_method linked) | — | linked
 C 3-D cells, whole cell |  —                     | Whole volume, 3-D watershed / Cellpose 3-D (method 3d)       | — | 3d
 D tracking of 3-D cells |  —                     | Whole volume + tracking (3-D tracks)                           | — | ?
For each cell decide: (1) is the path supported, or refused by design (find the refusal, e.g. --track with nanowell;
an e2e test of a refusal counts: the run refuses with its message); (2) which test(s) validate it END TO END, meaning:
the real pipeline entry (process_microscopy main / CLI / the Analyze run spec through the runner) on a real or synthetic
plate on disk, real segmentation (classical is fine; Cellpose/StarDist/Trackastra may be skipped without weights — say
where), the real outputs written (CSV, masks, pipeline_info z block, tracking files), AND those outputs read back the
way Review reads them (a loaded app or Review's loaders/collect functions) with assertions on values, not just existence.
Unit tests of one stage, or tests that hand-build outputs (fixtures like tests/fixtures/tracked_dataset.py) do not count
as e2e for the pipeline half — say so. (5) Which lane runs each test (fast, nanowell-e2e, nanowell-features, remote,
public-data, slow) and whether it skips in CI (missing Trackastra/torch/weights) — a test that always skips everywhere
validates nothing; say where it actually runs.
Candidate files: tests/test_zstack_*volume*, test_zstack_classical3d, test_zstack_seeded3d, test_zstack_cellpose3d,
test_zstack_tracking_*, test_tracking_zstack, test_track_step, test_zstack_public_*, test_zstack_nanowell_volume_run,
test_zstack_nanowell_volume_app, test_nanowell_run*, test_tracking_editor_app, test_zstack_tracking_app, tests/_lanes.py.

Output: the filled matrix (per cell: supported/refused, the e2e test(s) with file::test, lane, skips-where, and what
they assert), then a numbered GAP list: each missing or weak cell with a concrete proposal for the test to build
(fixture to use, entry point, assertions, lane, runtime estimate). Be precise; no guessing — open the files.
