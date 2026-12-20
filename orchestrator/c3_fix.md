# C3 round 2: fix the three layout defects the new tracked-volume page tour found

Work ONLY in /home/user/allwell/.claude/worktrees/c3r2 (branch c3r2 from origin/zstack/c3 9bab5bd11).
Push: timeout 110 git push origin c3r2:zstack/c3 . Rules: round_brief.md and c_common.md.
Do NOT xfail, add to KNOWN/DESIGN_PENDING, or loosen any layout check. Fix the app.

Defects (from tests/test_every_page_renders.py on the tracked-volume cases; quote is the test's own text):
1. desk, Tracking/Traces (+ ▸ plane 2, ▸ Display): [band rows] ControlBand needs 120 px at 916 px wide, one row is 64.
   Measured cause: the Property combo sizes to its longest item (AdjustToContentsOnFirstShow); volume items
   "smFISH Count (voxels)" / "smFISH Spots (3-D)" make it 178 px vs 128 px in 2-D. Fix the way the app already
   handles long combo entries (the Analyze segmentation method picker elides with … and keeps >=16 chars shown;
   find that helper and reuse it, or extract it into a shared helper if it is private — duplication rule).
   Prefer the fix at the shared band/property-combo factory so every Property combo behaves the same; check
   the other pages that use it still pass (their every-page cases on the tracked and other datasets, one file run).
2. desk, Tracking/Traces: [scroll] inspector Detail _Slot content 369 px in a 350 px viewport, no horizontal bar.
   Trace which child of the film (the Z bar? its readout "4 / 5"?) sets the 369 px minimum; make it give way
   (ceiling not fixed width, wrap, or the Z bar's phone/narrow form) so it fits 350 px.
3. phone-upright and phone-duo-folded, Home/Cell Gating: [scroll] QScrollArea content 543 px in 414 px
   (706 in 675). Passes on the 2-D tracked dataset, so a volume-only column/label is too wide (likely the
   voxel-count column header or its cutoff box / tooltip-bearing caption). Find the widget, fix it at phone size.

Prove each fix: the failing every-page case now passes, AND a cheap fast-lane test pins the defect where
practical (e.g. a Property combo with the volume items fits the band at 916 px; the film's Detail fits 350 px;
Cell Gating with a volume dataset fits 414 px) — watch it fail without the fix.
Run: scripts/test.sh tests/test_every_page_renders.py -m "" -k "tracked-volume-desk or tracked-volume-phone-upright or tracked-volume-phone-duo-folded"
then the full seven tracked-volume cases plus "tracked-desk or tracked-phone-upright" for regressions,
then the guard family as a set and ruff. ALLWELL_TEST_WORKERS=1. Any new user-visible wording: none expected;
if any, quote it as needing approval. Report per defect: cause, fix, proof, mutation.
