# E7 round 2 (Opus REJECT of zstack/e7 eee9cb10d) — WAITS on the user's segmenter ruling (Q115)
1. Rebuild on current zstack/pr-next carrying ONLY: tests/test_zstack_public_volume.py, the PUBLIC_DATA_FILES line (tests/_lanes.py),
   the ARCHITECTURE §10.9 bullet. eee9cb10d reverted K1, Q114's strip, tracker rows Q111/Q112 and two tests (stale worktree committed whole).
2. The classical cases measure nothing (three volume-path mutations at once left them green). Depends on Q115.
3. CHO voxel size is citable: Cell Tracking Challenge 3-D datasets page lists Fluo-N3DH-CHO "Voxel size (microns): 0.202 x 0.202 x 1.0";
   01/t000.tif XResolution 1622178304/32768 = 49,505 px/cm (RESUNIT cm) = 0.2020 µm. Drop ASSUMED, cite both.
4. Cellpose case: pass --z_step_um 1.0 --pixel_size_um 0.202. t004 substitution OK (01_GT/SEG has no t000-t002).
Diagnosis (reviewer, established): the 2-D classical path over-segments the same planes (max projection 188 vs 10 truth; E6 recorded ~195
vs ~9). Cause: peak_local_max(min_distance=5 px) (pipeline/classical_segment.py:57, PEAK_MIN_DISTANCE_PX :18), no smoothing, no min size;
CHO nuclei ~130 px across at 0.202 µm. Gaussian σ=3 + min_distance=40 on max gives exactly 10/5. Scripts: scratchpad/e7/.

## Update (2026-12-14): Q115 is answered and P21 has merged (zstack/pr-next 9c39b0f19)
The classical segmenter now seeds 8 µm apart with 0.6 µm smoothing (P21). `tests/test_zstack_public_classical_seeding.py`
already pins the public CHO classical counts (MATCHED_2D, MATCHED_3D: projection 9/10 and 4/4, volume 6/10 and 4/4) with
`pipeline/classical_segment.py` and the matched-nuclei scorer it uses. So for item 2: do NOT write a second classical scorer
or a second copy of those counts. Either reuse that test's scorer and constants for E7's classical cases (import them), or
drop E7's classical cases and say in the file's docstring that P21's test covers them. Choose the one that leaves no duplicated
logic, and say which in the report. 3-D classical quality is row P22's (open) — do not tune the segmenter here.
Items 1, 3, 4 stand. Base: origin/zstack/pr-next. Before committing, `git diff origin/zstack/pr-next --stat` must list only
E7's files (impl_brief: "Never copy whole files across bases").
