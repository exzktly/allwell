# V1c round 2 (review REJECT of zstack/v1c 2d8a6197c)

Work on zstack/v1c from 2d8a6197c; merge origin/zstack/v1b first if it has moved. One commit, push zstack/v1c.
ALLWELL_TEST_WORKERS=1; touched files + guard family; ruff. No git checkout/reset in mutation scripts.

1. DEFECT: flat-topped distance peaks become one seed per voxel (peak_local_max with min_distance=1). A disk of
   radius 10 px on all 11 planes gives 11 cells (one per plane); a 9×20×30 box gives 264 cells (2-D gives 3). This
   is the normal real case when a nucleus is taller than the stack. Fix: seeds = connected components of
   `(d == maximum_filter(d, footprint=peak_footprint(scale), mode="nearest")) & mask`, labelled with a 3×3×3
   structure, one marker per flat top (reviewer's sketch: /tmp/claude-0/s/965629431244/scratchpad/fix.py; it
   gives cylinder 1, box 1, two spheres 2, 64-ball field 62 objects, same time). Tests: a cylinder through every
   plane is exactly 1 cell; a box is exactly 1 cell; noise added to the cylinder still 1. Prove: the old
   peak_local_max call fails them.
2. A test that the segmenter USES the anisotropic footprint: a fixture that splits with the ellipsoidal footprint and
   not with an isotropic one (or the reverse). Mutation: replace the footprint with an isotropic one of the same XY
   radius in segment_classical_3d → must fail.
3. exclude_border: removed by fix 1's rewrite; keep border seeds (a nucleus cut by plane 0 gets a seed) and write
   the reason in the docstring. No test required.
4. peak_key: a `3d` plan whose engine has no key must RAISE (ValueError naming the engine), never fall back to
   "linked"'s factor. Test it. (V1d will add its own measured "seeded_3d" key.) Name peak_key in the commit message
   as a new helper (the orchestrator records it in §10.15).
5. Duplication: one shared `_watershed_from_seeds(distance, markers_or_coords, mask)` (no peaks → _label(mask);
   else watershed(-distance, markers, mask) as int32) used by the 2-D and 3-D segmenters. 2-D output must stay
   byte-identical: pin it with a test on a fixed 2-D image comparing to labels computed by the base's code (copy
   the base function into the test as the oracle, or record its output as literal arrays).
6. Re-measure after fix 1: the 11×2048² group time/peak and the noise cases (128², 256², 1024² at VolumeScale(0.5,
   0.65,0.65)); update the docstring and ARCHITECTURE figures; re-check that factor 24 still holds.
7. Commit message lists pipeline/parallelism.py as edited (volume_worker_cap peak_key=).
