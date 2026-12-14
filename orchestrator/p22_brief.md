# P22 — why the classical engine's 3-D watershed splits and misses CHO nuclei

Tracker row P22 (read it, Q117, P21's row and its `#### P21` spec if present, V1c/V1d). Base: origin/zstack/pr-next. Branch: zstack/p22.

Measured (P21 review): with seeds 8 µm apart and 0.6 µm smoothing, the classical segmenter on the public CHO stacks is right in 2-D
(max projection: 9/10 and 4/4 real nuclei matched at IoU>0.5) but poor as a whole volume (sequence 01: 13 objects, 6/10 matched;
sequence 02: 11 objects, 4/4 matched). Tuning spacing and smoothing alone did not fix 3-D. The data: `python scripts/fetch_public_data.py cho`
(cached under ~/.cache/allwell-zstack-data); the scorer and constants are in tests/test_zstack_public_classical_seeding.py — reuse them.

Do, in this order, and REPORT THE CAUSE WITH NUMBERS BEFORE CHANGING BEHAVIOUR (the user asked to investigate first):
1. Script in /tmp/claude-0/s/965629431244/scratchpad/p22/: for each CHO sequence, run the 3-D path step by step and score each stage:
   the threshold on the volume vs per plane (how many voxels/objects), the distance transform with and without the Z spacing (1.0 µm vs
   0.202 µm XY, anisotropy ~5), the seeds found (count vs truth, per nucleus), the watershed result, and per-nucleus whether a miss is a
   split, a merge or a threshold loss. Compare against running the 2-D path on each plane and linking (V1b) on the same data.
2. Test hypotheses separately with numbers: (a) footprint/smoothing anisotropy in voxels, (b) Otsu over the whole volume vs per plane,
   (c) seeds across planes merging/splitting, (d) mask holes in Z from the 1.0 µm step. State which explains the 6/10.
3. If a fix is clear and keeps the 2-D path byte-identical (every 2-D test and the 2-D public counts unchanged), implement it, update
   MATCHED_3D in the public test to the new measured counts (assert matched counts, not object counts), and add a synthetic test that
   fails without the fix for the cause found. If no fix is clear, commit only the findings (a note in the tracker row's spec section is
   NOT yours to edit — put them in your report and in a docstring/comment where the code lives) and stop.
Follow /tmp/claude-0/s/965629431244/scratchpad/impl_brief.md for everything else. Public-data tests: `scripts/test.sh --public-data <file>`.
