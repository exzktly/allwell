# V3 round 2 (review: ACCEPT WITH SMALL FIXES of zstack/v3 c288d76c2)
Branch zstack/v3, continue from c288d76c2. Stage 2: do NOT merge the integration branch.
2-D output is proven byte-identical (reviewer's script /tmp/claude-0/s/965629431244/scratchpad/v3rev/run2d.py);
re-run it after your changes and confirm it still is.
1. VOLUME_PEAK_FACTOR (pipeline/zstack_volume.py:53-61) is no longer honestly bounded: RSS growth per group
   byte on the original random-noise fixture is 16.44 at 256² and 15.64 at 512² on c288d76c2 (13.97 /
   13.76 before V3), over the 16.0 constant. Re-measure at 1024² with random noise by the RSS method the
   comment describes (and at 512² for the trend); set the constant and its comment from the measured
   number, rounded up with the same margin the comment uses, and say the numbers in the commit. Keep the
   8x8-block fixture for test speed only if the test's bound is derived so it can still see a rise of this
   size; otherwise restore a noise fixture sized to stay under the fast-lane timeout. Also the seeded_3d
   factor (V1d, 26) is not on this branch — note only.
2. Break-it 3 (tests/test_zstack_volume_measure.py:105) dies on KeyError before asserting. Use partly
   overlapping footprints: d1=_disc(30,30,6) on planes (0,1), d2=_disc(30,36,6) on planes (2,3), assert
   [shape_area] == [d1.sum(), d2.sum()]. The projected-label mutation must fail with an AssertionError
   ([66.0, 109.0] == [109, 109] per the reviewer).
3. The Z step reaching centroid_z_um is untested in the caller's sequence: process_volume_group passing
   plan.scale.z_um instead of plan.z_step_um leaves 45 tests green. Add one run_main test with
   --z_step_every 2 --z_step_um 0.5 --pixel_size_um 0.65 asserting the volume_um3 and centroid_z_um values;
   that mutation must fail it.
4. Unevenly cut stack: plan_volume(_args(z_step_um=0.5), _record(step=None, kept=[0,1,4]), depth=3) gives
   scale.z_um=None but z_step_um=0.5, so centroid_z_um is written as page x 0.5 (a cell on page 2 =
   acquisition plane 4 reads 1.0 µm). Set VolumePlan.z_step_um to None when the kept planes are uneven, so
   centroid_z_index is written instead. Test with exactly that case.
5. Half-up through quantify_volume is untested: replacing measured_centre_plane with int(round(z)) leaves
   45 green. Add a focus case whose mean Z is 0.5 or 2.5 asserting the centre plane read; the mutation must
   fail it.
6. README: the sentence saying a pixel size gate "means what it means for a single plane" — leave it, but
   add a note in the V8 tracker row's evidence? No: the orchestrator handles the tracker. Just mention it
   in your hand-back if you touch README.
Run test_zstack_volume_measure, test_zstack_volume, the 2-D shape/region/border/focus files, guard family,
ALLWELL_TEST_WORKERS=1. Mutations on cp copies. Commit with trailer, push origin HEAD:zstack/v3, hand back
sha + measured numbers.
