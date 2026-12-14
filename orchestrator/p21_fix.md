# P21 round 2 (Opus REJECT of zstack/p21 9726003a9)

The P21 code is mostly sound, but the commit silently REVERTED merged work: pipeline/tracking.py, pipeline/track_tables.py,
review/features/tracking/_remeasure_reads.py, remeasure_compute.py, tests/test_zstack_tracking_review.py (deleted),
tests/test_zstack_tracking_volume.py, test_track_feature_removable.py, test_track_step.py, test_track_tables.py,
test_tracking_zstack.py, tests/fixtures/tracked_dataset.py, the tracker's K2/K10 rows and K5 text, and ARCHITECTURE.md's
K10/tracking paragraphs are byte-identical to their pre-K2/K10 versions (a worktree built from an older base, files copied over).

1. Rebuild: `git fetch origin zstack/pr-next zstack/p21 && git checkout -B zstack/p21 origin/zstack/pr-next`, then bring over ONLY
   P21's own changes: pipeline/classical_segment.py, pipeline/zstack_volume.py (run_classical_seeding), process_microscopy.py's
   plumbing, the segment_volume linked path, pipeline_info's classical_seeding block, tests/test_classical_seeding_follows_pixel_size.py,
   tests/test_zstack_public_classical_seeding.py (+ its PUBLIC_DATA_FILES roster entry), the adapted test_zstack_classical3d.py /
   test_zstack_volume.py hunks, and P21's own ARCHITECTURE.md / README_WellViewer.md text. Do it hunk by hunk
   (`git diff 78a5df914 origin/zstack/p21 -- <file>` and apply only the P21 hunks); never copy whole files. Do not edit the tracker.
   Then verify nothing else moved: `git diff origin/zstack/pr-next --stat` must list only P21's files, and
   `git diff origin/zstack/pr-next -- pipeline/tracking.py pipeline/track_tables.py review/features/tracking tests/test_zstack_tracking_review.py tests/test_zstack_tracking_volume.py _Docs/Markdowns/Z_STACK_TRACKER.md` must be empty. Push with --force-with-lease (zstack/p21 is your own working branch; its old head was rejected).
2. HIGH: an incremental run mixes 5 px rows with micrometre rows. Probe: classical run on a plate with no acquisition record (27 rows),
   then write in/acquisition.json with pixel 0.202 and re-run with --incremental: exit 0, still 27 rows, sidecar says basis
   micrometres. settings_key_for(vars(args)) digests argv only; the record's pixel size and the seeding rule are not in the key.
   Put the effective seeding (basis and µm values, or the classical_seeding record) into the settings digest for classical runs
   (util/settings_digest.py), so the incremental refusal (P12's rule) fires. New digests must not alias the legacy keys
   (legacy_settings_digests) for a classical run whose basis changed. Test the probe's sequence: the second run is refused with
   the existing refusal sentence (or recomputes, whichever P12's rule does) — never 27 rows under a micrometre sidecar. Remove the
   ARCHITECTURE sentence that documented the hole.
3. The per-axis µm smoothing in 3-D is not pinned: replacing it with SMOOTHING_SIGMA_UM / scale.x_um (isotropic, XY pixels) is green
   because the fixture is 3 identical planes. Build a fixture whose Z structure makes per-axis and isotropic smoothing differ and
   assert the value. Also `sigma_ruled_out` uses gaussian_filter(p, 0), a no-op: fix or drop that assertion.
4. Pin the CHO public test on matched nuclei (IoU > 0.5 against the truth labels), not object counts only. Reviewer's script:
   /tmp/claude-0/s/965629431244/scratchpad/p21/match.py. Measured: 2-D max projection 9/10 and 4/4 matched; 3-D 6/10 and 4/4 (13 and
   11 objects). Assert the 2-D matched counts exactly. For 3-D, the user ruled "investigate 3-D first" (a separate row will look
   into it): assert the measured 3-D matched counts as they are now (so a change is noticed), with a comment that 3-D quality is
   under investigation; do not loosen to a bound fitted to the result.
5. One _px(um) helper for max(1, round(SEED_SPACING_UM / um)) and SMOOTHING_SIGMA_UM / um, used by classical_seeding, _reach and both paths.
6. The classical_seeding record of a 3-D run states the Z reach in planes and the Z sigma too (it states XY only now).
Mutations: for each new test, break the code and report the AssertionError.
