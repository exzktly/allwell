# E7 round 3 (Opus REJECT of zstack/e7 6f0d1694c) — WAITS for P22 round 2 (Li threshold) to merge into zstack/pr-next

Rebase onto pr-next after P22 merges (git fetch origin zstack/e7 zstack/pr-next; git checkout -B zstack/e7 origin/zstack/e7;
git merge --no-edit origin/zstack/pr-next). Only E7's three files may differ from pr-next.

1. BLOCKING: "classical linked" and "classical 3d, no Z step (falls back)" (tests/test_zstack_public_volume.py ~58-59) pass no
   --pixel_size_um, so each plane is seeded at 5 px and the table records SEG 0.0 (1,562..2,272 objects). Pass --pixel_size_um 0.202 to
   both (the fallback still records reason "no Z step"). Delete/rewrite the stale comment at ~194-195 ("the classical segmenter splits every
   CHO nucleus into many objects, so its SEG is 0.0").
2. BLOCKING: those two cases catch no defect in the linked path (the reviewer replaced link_planes(planes) in
   pipeline/zstack_volume.py::segment_volume with per-plane labels offset by 100000*z: still green). Pin the linked run's matched nuclei at
   t000 with P21's `_matched` (E7's own measurement, a new constant in this file, e.g. MATCHED_LINKED) — re-measure it AFTER P22's Li change
   (with Otsu it was f0=5, f1=4); and assert the fallback run's labels equal the linked run's. Show the unlinking mutation fails it.
3. Minor: zeroing the LAST plane of the 3-D labels passes the cited case (first/middle/reversed fail). Add an assertion that would catch a
   dropped last plane (e.g. every plane of the run's labels holds objects where the truth's plane does, or matched per plane).
4. Re-measure the cited case's margin after P22 (it was one nucleus: the linked path served for 3-D gave 5 vs 6).
Lane selection not following imports between lane test files is row P24 (not yours).
