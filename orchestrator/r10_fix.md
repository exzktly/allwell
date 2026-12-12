# R10 round 2 fixes (review REJECT of zstack/r10 aeba0e7df)

Merge the integration branch first: `git merge --no-edit origin/claude/kind-hypatia-zqnzam` (now at d77a0cebc or later).

1. Re-measure, phase nuclear channel (BLOCKING). `review/features/tracking/_remeasure_reads.py:145` hardcodes
   `phase=False` for the nuclear member. Pass `phase=is_phase_token(settings.nuclear_token, settings.phase_token)`,
   matching `process_microscopy.py:824` / `pipeline/tracking.py:1667`. Label-free runs (`cellpose_labelfree` sets
   nuclear_token = phase_token, `pipeline/cli_args.py:973`) hit this. Add a parametrised case with
   phase_token == nuclear_token under max/mean, asserting the re-measured frame equals what GroupLoader.load reads
   (the phase member's own best-focus plane), not the projection.

2. Z note plane total on a Subset-cut dataset (BLOCKING). `_film_load.py:43` calls `chip_text` without
   `source_total` / `numbers`. Pass `source_total=source_planes(ctx)[1]` and `numbers` from the kept list, exactly as
   R7's `tiles_note(z, *source_planes(ctx))` does. Test: record z_planes=11, kept [2,4,6,8,10], 5-page block ->
   'plane 7 of 11' and 'max of 5 of 11 planes'.

3. Frame chip widens the editor past a 1440 px screen (BLOCKING). Orchestrator ruling: the editor's frame chip
   keeps its 2-D text unchanged; the Z note goes into that chip's tooltip and into the inspector's frame summary
   (one line). Add a test that the editor's minimum width is unchanged by a Z note, measured from the row's own parts
   (compare the header's minimumSizeHint with and without a Z dataset; never a fixed pixel number).

4. Film page note untested (BLOCKING). Add a test through the real viewer (`viewer_view.py::_update_note`) that a
   stack dataset's page note contains the Z sentence exactly once, and a 2-D dataset's note is unchanged.
   Disabling `lines.append(z_note)` must fail it.

5. `with_kept` untested. Add tests where the page index differs from the acquisition index (record kept
   [2,4,6,8,10], members not recording their own plane indices): a `plane` run at acquisition index 6 reads page 2;
   a `max` run over [4,8] reads pages 1-3; a best-focus run recorded at index 8 reads page 3. Replacing the
   `with_kept` line with `pass` must fail them.

6. Pin the explicit `z_view=TRACKING_Z_VIEW` with a spy on `load_frame_array`'s `z_view` keyword (film and editor).

7. Move `measured_z_note` out of the private `_film_load` into a non-underscore Qt-free module in the feature
   (e.g. `review/features/tracking/z_note_compute.py`; check `test_feature_module_naming` accepts the name), and
   import it from there in editor_view and viewer_view.

8. Volume or malformed block: return "" on both exceptions (like `review/core/z_bar_view.py::update_chip` and
   `smfish/tab_view.py:802`), and log once; never "As measured" over frames that cannot be drawn. Test it.

9. A stack dataset from before Z handling (handling None): pass `depth` so it reads 'As measured · plane 1 of N'
   like the other viewers. Test it.

10. Whole-volume re-measure refusal: add a test of the refusal, and say it once (drop the repeated clause).

11. Note in your report that `scripts/lane_needed.py remote --base <integration>` reaches 74 files through
    `pipeline/zstack.py` (`from_block`); run `ALLWELL_TEST_WORKERS=1 scripts/test.sh --remote` once at the end and
    report its count.

Keep each fix minimal. One commit for the round, full-prose message with the trailer. Push:
`git push origin zstack/r10`. Report per §impl_brief step 5.
