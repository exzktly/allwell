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
