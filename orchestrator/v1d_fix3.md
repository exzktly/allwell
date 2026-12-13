# V1d round 3 (re-review: ACCEPT WITH SMALL FIXES of zstack/v1d 71db018ae)
Branch zstack/v1d, continue from 71db018ae. Stage 2: do NOT merge the integration branch.
1. test_main_logs_the_worker_reduction_sentence (process_microscopy main's worker sizing) runs only the
   classical engine. Add a seeded case (method key seeded_3d, StarDist stubbed as the seeded3d tests do).
   Prove it: in process_microscopy.py (~line 2765) change segmentation_method=args.segmentation_method to
   "classical_threshold" -> the new case must fail with an AssertionError (24 vs 26 factor / sentence).
2. pipeline/zstack_volume.py fit_volume_workers(..., segmentation_method: str = ""): make it a required
   keyword with no default, so dropping it is a TypeError at the call, not "No memory factor ... of ."
   Update every caller (grep).
3. pipeline/zstack_volume.py (~lines 72-78) comment on the seeded_3d factor 26 (and linked 16 for both
   StarDist engines): say it is PROVISIONAL, measured with StarDist replaced by Otsu threshold-and-label,
   excludes StarDist/TensorFlow's own memory (fixed per-worker model cost plus predict_instances'
   transient probability map + 32 ray distances, ~132 B per pixel of one plane), pending row M14.
Run touched files + guard family, ALLWELL_TEST_WORKERS=1. Mutations on cp copies. Commit with trailer,
push origin HEAD:zstack/v1d, hand back sha.
