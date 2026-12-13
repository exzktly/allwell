# V10 round 2 (review REJECT of zstack/v10 1f25ae5ed)

Work on branch zstack/v10 from 1f25ae5ed. First `git merge --no-edit origin/claude/kind-hypatia-zqnzam` (the
integration branch now at 71fe72126 or later: it fixes tests/test_auto_threshold_pass.py and splits CI's fast lane).
Decisions from the user (tracker §8a Q101, Q102):

1. **The card states what will run (Q101).** Add a *Pixel size (µm)* row beside *Z step (µm)*, filled from the
   record when it holds one, typed otherwise (blank = unknown). The 3-D options (*3-D watershed*, smFISH *3-D*) are
   enabled only when the run would really use them: ask the run's own rule — call `pipeline.zstack_volume`'s
   `plan_volume` / `stated_scale` (or the narrowest public function that decides the fallback, including the
   no-pixel-size and no-single-spacing cases from `effective_spacing`) on the record plus the form's args. Delete
   `z_step_known`'s restatement of that rule. Greyed reason names what is missing, e.g. "Needs the Z step and pixel
   size." / "Needs the pixel size." / "The kept planes are not evenly spaced." (new words; list them in your report
   for approval). The emitted argv carries `--pixel_size_um` when typed, and always the resolved method.
   Test: a record-less plate with only a Z step typed shows and emits `linked`; with both typed, `3d`; a record with
   a step and no pixel size, `linked` until a pixel size is typed; a cut dataset with uneven kept planes, `linked`.
2. **Channel count.** Size the group with `util.channel_roles.quantified_channel_tokens` on the form's nuclear
   token, fluor tokens and (seeded watershed) cytoplasm token. Add a test that pins the count for the two cases
   the review gave (NIR nuclear in [NIR, GFP] → 2; seeded with cytoplasm RFP and [GFP] → 3).
3. **Remote host.** When *Run on* is a remote host, the worker and memory lines use this computer's figures, which
   are not the host's: drop those two lines for a remote run (keep the output-size line), or state that they are this
   computer's — choose dropping unless the spec says otherwise.
4. **Share the step clause.** The folded summary's " · X µm apart" / " · Z step not set" is a fourth copy. Use one
   shared helper (extend `datasets/core/dataset_paths.z_summary`'s clause or `planes_phrase`, whichever §10.18 names)
   and convert the other three copies (`datasets/core/dataset_paths.py:729`, `services/input_resolution_service.py:336`,
   `datasets/validate/validate_compute.py:1521`) to it, keeping each surface's wording where they differ only if the
   spec rules it; otherwise one wording.
5. **Module name (orchestrator ruling):** the cost module is `analyze/z_cost.py`, as §10.18 and the row text say, so
   N2 and N7 extend it. Rename `analyze/z_volume_preflight.py`.
6. **Tests that cannot fail.** `tests/test_zstack_volume_card.py:63`: drop the always-true `or` clause and assert the
   tooltip exactly; remove the filler asserts at the end of `test_a_flat_plates_argv_is_unchanged`.
7. **Restore note.** The sidecar records resolved values (`resolve_volume_plan` rewrites `z_volume_method` and
   fills `z_step_um` from the record). Restore must not put the record's step into the typed box (keep typed vs
   recorded distinct), and the note, if it can still fire, states the disabled reason (point 1's sentence), not
   "Enter Z step (µm) to use them".
8. **README:** do not say Cellpose works in 3-D; say a whole-volume run with a Cellpose method is not yet available
   (V1). Leave §6.13's tooltip text but make the card's tooltip match the README (report the change).
9. Break-its: for 1, make the card ignore the pixel size → the record-less-with-step test fails; for 2, use
   `len(fluor_tokens) + 1` → the channel-count test fails.
Report as before, with every new word listed for approval.
