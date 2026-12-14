# P22 round 2 — the classical segmenter thresholds with Li instead of Otsu, in 2-D and 3-D (user decisions Q120, Q121)

Work on zstack/p22 from c2f0ab16d (the findings commit): `git fetch origin zstack/p22 zstack/pr-next && git checkout -B zstack/p22 origin/zstack/p22 && git merge --no-edit origin/zstack/pr-next`.
Follow impl_brief.md. Before committing, `git diff origin/zstack/pr-next --stat` lists only P22's files.

Research (Opus, measured with the app's seeds and watershed; scripts and numbers in scratchpad/p22r/, read common.py, run_cho.py, sweep.py, extra.py):
- CHO's misses come from where Otsu puts the threshold (39.7 / 44.5; any value 12..20 gives 10/10 and 4/4), not mainly from depth fade.
- Minimum cross-entropy (Li; CellProfiler's default global threshold; skimage.filters.threshold_li) on the same smoothed volume: CHO 10/10
  and 4/4, unchanged under data ×0.01, ×100, +20 and +100 offsets; synthetic depth fade none/×2/×4/×8/×16: 42, 41, 42, 42, 36 of 42; holds
  with an empty top plane. Cost: masks grow where signal is dim and diffuse (synthetic foreground IoU vs pre-blur truth 0.94 -> 0.76; on
  tubhiswt TP0 it takes in the embryo's autofluorescence). Time 0.79 s vs 0.18 s on (11,1024,1024) float32.

Decisions: Q120 — the classical engine thresholds with Li (CellProfiler's default) instead of Otsu. Q121 — in BOTH paths: the whole-volume
3-D watershed AND the 2-D path (each image, and 'Each plane, linked'), so every classical run's masks change.

Do:
1. In pipeline/classical_segment.py replace Otsu with skimage.filters.threshold_li in `_foreground` (2-D and 3-D, one shared call — no
   second copy). Search for every other place the classical engine (or its seeded-watershed sibling, the nuclear seeds of the seeded
   watershed, nanowell's classical path, Review's live re-segmentation or Playground preview, the remote worker) computes the same
   foreground with Otsu, by concept not just name (`threshold_otsu`, `filters.threshold`, "otsu"); convert those that ARE the classical
   engine's foreground; list the Otsu uses you leave alone (e.g. Review's automatic ON thresholds per channel, the best-focus score,
   nanowell detection) with a one-line reason each in your report. If threshold_li's initial guess or tolerance matters for determinism,
   pin it and say why.
2. Settings key and record: a run made before the change was measured with Otsu, so an incremental run must not mix the two. Record the
   method in pipeline_info.json beside classical_seeding (e.g. `classical_seeding.threshold: "li"` or a sibling key — reuse the P21 record
   and key machinery in util/settings_digest.py / pipeline/settings_record.py, do not invent a second mechanism), make it part of the
   settings key, and make the refusal sentence name it in plain words via difference_phrase (e.g. "the classical segmenter's threshold
   method"). A record with no threshold entry means Otsu. Test the refusal sentence exactly, and that the client's key (run_options_from_argv)
   agrees with the host's.
3. Re-measure and update every pinned number honestly: tests/test_zstack_public_classical_seeding.py (MATCHED_2D, MATCHED_3D, the per-plane
   IoU test P22 added — rewrite it so it still says what it measures, e.g. Li's deep-plane IoU, or remove it if it only described Otsu's
   defect), tests/test_zstack_public_volume.py if it pins counts (E7 imports MATCHED_3D — it should follow automatically), and every 2-D or
   3-D classical test whose expected rows, counts or masks move. For each changed expectation, say in the report old -> new and why it moved.
   Never loosen a tolerance to absorb a change you have not explained.
4. Add a synthetic test that fails with Otsu and passes with Li: a stack with a depth fade and nuclei of varied brightness (scratchpad/p22r/
   synth.py has a generator whose numbers you can use) asserting matched nuclei; and one that a camera offset (+100) leaves the mask
   unchanged. Break it: put Otsu back and show both fail with the AssertionError.
5. Docs: ARCHITECTURE (the classical segmenter's paragraph), README (the classical engine's description: it thresholds by minimum
   cross-entropy, as CellProfiler does by default; masks may include dim diffuse signal), and the docstring of segment_classical_3d (replace
   P22's 'Known limit' paragraph with what is true now, keeping the measured numbers).
Run: the classical, zstack classical3d, seeding, volume and public files (`scripts/test.sh --public-data tests/test_zstack_public_classical_seeding.py
tests/test_zstack_public_volume.py`), every test file that runs the classical method (grep for 'classical'), the guard family as a set, ruff.
ALLWELL_TEST_WORKERS=1; never a whole lane. Report per item with counts.
