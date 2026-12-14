# K5 round 2 (Opus REJECT of zstack/k5 553c492b1)

Work on branch zstack/k5 from 553c492b1 in your own worktree. First merge origin/zstack/pr-next (resolve any
conflicts by editing markers; K4 and V1 landed there). Commit and push to origin zstack/k5 after each item.
Read the K5 row (it lists the findings verbatim) and `#### K5` in _Docs/Markdowns/Z_STACK_TRACKER.md, CLAUDE.md §7.7, §7.8.
ALLWELL_TEST_WORKERS=1, one pytest process at a time, never a whole lane, only via scripts/test.sh.

## User ruling Q150 (2026-12-14) — item 4
ONE shared function for "micrometres per original plane index", used by the cell table (quantify_volume's
z_index_um / VolumePlan), the 3-D segmentation scale (stated_scale / effective_spacing anisotropy) and the
track tables. Rule: the acquisition record's step ALWAYS wins (z_step_acquired_um, per original plane index,
so an uneven cut still gets µm in both tables). A typed --z_step_um is used ONLY when the record states no Z step.
When a typed step is given but the record has one, the run uses the record's and keeps the existing sentence,
extended: "Z step {entered} µm entered; the acquisition record says {recorded} µm, which is used." (new words:
list it in your report for approval). Update the Analyze Z step field's tooltip/notes and README/ARCHITECTURE to
say the field applies only when the record has no Z step. Tests: typed≠recorded gives identical Z µm in the cell
and track tables; uneven cut (planes 3,5,8 kept) gives µm Z in both; no record step + typed step uses typed.
Mutation proof for each.

## Other findings (see row): 1 re-run of a stage-1 tracked well (shape_vox), 2 distances_3d_reason sentences
from one Qt-free module shared with distances_compute.dataset_distances, 3 single Z-step sentence, 5 test the
uncut-record fallback and share it with filter_record_to_planes, 6 z_index 0-based vs Z bar 1-based (column
meaning + README), 7 _stated_pixel_sizes requires finite values. Each with a test proven red by its mutation.

## Done means
Row files, touched siblings' tests, remote/zstack volume tests, guard family as a set, ruff green. Report per
item: commits, tests, mutation → failing test, files changed outside the row's Files, new strings verbatim.
