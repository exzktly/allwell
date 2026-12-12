# T4 round 2 fixes (review of a1b254d55)
USER RULING (tracker §8a Q89): the saturation fraction under a kept stack + Max projection is the saturated pixels of
the max projection itself (the union across planes), so it equals an import-projected plate's. Today pipeline/io.py
~297-303 reports the largest single plane's fraction (4/4096 vs 20/4096 when different planes saturate different
patches). Change it for max (and say in the code what mean / best-focus / one plane report — keep each as it is unless
the same argument applies: the fraction describes the image measured). Update ARCHITECTURE/README where the rule is
described.
1. Duplication: tests/_zstack_oracle.py:39-74 re-implements tests/fixtures/zstack_plate.py (GFP_PROFILE, DAPI/BF
   constants, disc painting, Gaussian defocus). Build the oracle's sources from zstack_plate's _disc_image/_dapi_stack/
   _gfp_stack/_bf_stack (make them public or import them; adding per-plane noise on top is fine).
2. The oracle's fixture must saturate different patches on different planes, so sat_frac is compared and non-zero;
   it must pass after the io.py change and fail before it.
3. The auto-threshold claim: seed the estimator (rng_seed=0, patched for the oracle) and compare cell_gating
   thresh_frac_on between kept-max and projected; assert the BF threshold in the phase test. Mutation
   pipeline/auto_threshold.py:334 'if False:' must then fail a test. If that cannot be made deterministic, remove the
   docstring/ARCHITECTURE claim and say why.
4. Give BF its own focal plane in the oracle source so 'phase follows the nuclear channel's best plane' fails.
5. Move the lane sentence to ARCHITECTURE §10.4.
Run the two new files, the _pipeline_plate importers, test_zstack_* files touching saturation/field quality, the guard
family, ruff; push origin zstack/t4; report commit, totals, each mutation's result.
