# V10 round-2 review REJECT of zstack/v10 836ae5644 (verbatim Opus report). Fix findings 1,2,3,5; finding 4 and the new words await the user.

REJECT

V10 round 2 at 836ae5644 (`zstack/v10`), reviewed against integration commit 71fe72126, the merge-base with `origin/claude/kind-hypatia-zqnzam`. The round-1 commit is 1f25ae5ed. I worked detached in my own worktree; nothing was edited, committed or pushed.

The reason for the reject is fix-list item 7 (restore). It holds only in the order the tests use, not in the order the app restores. One smaller fix is also owed (finding 2).

## Findings

**1. Restore checks against a record it does not have yet (fix item 7 not met in the app's real call order).** Files: `analyze/z_stack_section.py` `_z_volume_restored` / `_z_volume_restore_note` (about lines 629–668) and `analyze/pinfo.py:357` against `:407`.
- `_apply_pipeline_info` restores the Z settings at `pinfo.py:357`, but sets the input path last (`:407`, "Paths last"). The input scan then runs on a thread (`analyze/domain/input.py` `_start_z_probe` / `_on_z_probe`).
- So every restore that also sets the input (loading a dataset's settings, Review's hand-off at `allwell.py:2121`, `job_edit.hydrate_options`) compares against `z_record = None` or the previous dataset's record.
- **Measured** with a temporary test, since deleted:
  - Setup: fresh tab, classical segmenter. Restored `{"input_dir": <plate whose record says 0.5 µm / 0.325 µm>, "z_handling": "volume", "z_volume_method": "3d", "z_step_um": 0.5, "pixel_size_um": 0.325}`, then waited for the scan.
  - The boxes hold `'0.5'` and `'0.325'`: the record's values, typed. The argv then carries `--z_step_um 0.5 --pixel_size_um 0.325`.
  - The restore label reads `This run asked for the 3-D watershed. Needs more than one plane. The plane-by-plane options are shown.` while the row shows `3d`. The reason is wrong: with no depth known, `plan_volume`'s pages are `None`, its reason is `"no Z step"`, and `three_d_blocked` maps that to `NEEDS_TWO_PLANES`. The note also stays on screen after the scan lands, contradicting the row.
- Both restore tests (`test_restore_does_not_put_the_records_scale_in_the_typed_boxes` and `test_restore_of_3d_on_a_dataset_without_a_scale_shows_linked_with_the_reason`) wait for the scan before restoring, so they never run the app's order (CLAUDE.md §7.7 #1).
- Fix: re-apply the typed-vs-recorded strip and recompute (or clear) the note when the scan for the restored input answers. Add a test that restores with `input_dir` before the scan lands.

**2. Duplicated logic (user rule).** `analyze/form_state.py:235 _positive_number` (new) re-implements `analyze/tracking_section.py:29 _positive_number`: parse a float, require it finite and above 0. One returns the value, the other a bool. Both are in `analyze/`, and no reason is given. Share one helper.

**3. README states a refusal that no longer exists.** `_Docs/Markdowns/README_WellViewer.md` around line 1373 still says the command line refuses whole volume for "a nanowell run and a tracked run (`Whole volume is not available yet.`)". This round changed both to their own sentences (`pipeline/cli_args.py` `Z_VOLUME_WITH_NANOWELL` / `Z_VOLUME_WITH_TRACKING`).

**4. Cellpose problems send the user to fill in boxes that will not unblock the run (a question for the user, not a defect on its own).**
- `_z_volume_problems` shows either the missing-scale sentence or `Z_VOLUME_NOT_BUILT`, never both. A Cellpose user is told `Whole volume needs the Z step and pixel size.`, types both, and only then learns `Whole volume is not available yet.`
- The README describes this sequence, so it is deliberate, but the user has not ruled on it. Stating `Z_VOLUME_NOT_BUILT` always would be the honest order.
- In the uneven case the Cellpose problem is the bare `The kept planes are not evenly spaced.`, with no "Whole volume" context.

**5. Minor.**
- `three_d_blocked` (`analyze/z_stack_controls.py:289`) picks between the uneven and too-few-planes sentences by `startswith("the kept planes are not evenly")`, which couples it to English text in `util/acquisition_record.effective_z_step`. A named reason constant would be safer.
- With no stated step and uneven kept planes, the reason is `Needs the Z step and pixel size.`, although typing a step would not help.
- `AnalyzeFormState.z_3d_blocked` makes the typed state import `analyze.form_controls` and `analyze.z_stack_controls` (lazily), which inverts state → controls.

**6. A model name in a pushed artifact.** The 836ae5644 trailer reads `Co-Authored-By: Claude Sonnet 5.5`. It differs from the session's attribution line (`Claude Opus 5.5`), which 1f25ae5ed used. No model identifier appears in the diff's content (code, docs, tests).

## Round-1 fix list, item by item
1. **Q101: done**, apart from the restore order in finding 1.
   - The *Pixel size (µm)* row sits beside *Z step (µm)*. Its placeholder shows the record's value, the same treatment as the Z step row. It is not written into the box, which is how I read "filled from the record".
   - `three_d_blocked` asks `plan_volume` / `stated_scale`; `z_step_known` and `z_step_recorded` are gone (grep finds none).
   - `--pixel_size_um` is emitted when typed, and the resolved method always.
   - All four required tests exist and pass.
2. **Channel count: done** with `quantified_channel_tokens`, the same call the run makes at `process_microscopy.py:2585`. The tests pin 2 (NIR nuclear in [NIR, GFP]) and 3 (seeded, cytoplasm RFP, [GFP]).
3. **Remote: done.** `this_computer=False` drops the `fit_workers` sentence (the wells-in-parallel or "Memory could not be read" line). The host-independent planes-held and output-size lines stay.
4. **Step clause: done.** `util.z_words.step_clause` now serves `dataset_paths.z_summary`, `z_probe_sentence`, Validate's Z finding and the folded summary. A new AST guard (`test_no_module_words_a_stated_step_but_the_shared_helper`) keeps `µm apart` out of every other module, but has no case in `tests/test_guards_bite.py`. "Z step not recorded" and "Z step not set" are kept apart (dataset record versus form).
5. **Rename: done.** `analyze/z_cost.py`; no `z_volume_preflight` reference is left outside the tracker.
6. **Tests that cannot fail: done.** The tooltip is asserted exactly; the flat-plate test is one assertion that no Z, smFISH-filter or pixel-size flag appears.
7. **Restore: not met** in the app's order (finding 1).
8. **README: done**, except the stale line in finding 3. It no longer says Cellpose works in 3-D, `VOLUME_TIP` matches it, and §6.13 is untouched.
9. **Break-its: both fail as claimed** (below).

## What I ran (all at 836ae5644, `ALLWELL_TEST_WORKERS=1`)
- `test_zstack_volume_card`, `test_zstack_card`, `test_zstack_card_phone`, `test_zstack_cli`, `test_zstack_shared_helpers`, `test_analyze_job_edit`, `test_analyze_presets`, `test_a_menu_button_draws_one_arrow`, `test_zstack_input_probe`: **399 passed**.
- Guard family, all twelve files as a set: **63 passed**. `ruff check .` clean.
- `test_zstack_card_phone.py` in the CI fonts (DejaVu Sans fontconfig and an empty matplotlibrc): 5 passed.
- **Not run:** `scripts/test.sh --ui` and `--remote`.

**Break-its**, each undone afterwards (`git checkout -- .`):
- **Card ignores the pixel size** (`three_d_blocked` returns `""` when the reason is no pixel size): 3 failures with AssertionError. `test_a_record_less_plate_with_only_a_z_step_typed_shows_and_emits_linked` (`assert not True` on `isEnabled`), `test_a_record_with_a_step_and_no_pixel_size_is_linked_until_a_pixel_size_is_typed` (`'3d' == 'linked'`), and the Cellpose problem test.
- **`len(fluor_tokens) + 1`**: both channel tests fail (`3 == 2`, `2 == 3`).
- **The spec's own** (emit `z_volume_method` instead of `z_volume_method_shown`): 5 failures, all `'3d' != 'linked'`.

## Checked and sound
- No silent `except`. The new `_dataset_record` uses `swallowed()` inside its `except`. No colour or pixel literal.
- The pipeline side gains no Qt or pane import. The remote single-flag list carries the four whole-volume flags.
- The cost line sizes with the run's own `fit_workers` → `volume_worker_cap` and `group_bytes` header read.
- The folded summary reads the typed step, else the record's.
- Interim refusal constants are shared by the CLI and the card.
- Every file is within the row's **Files** line (`analyze/`, `pipeline/cli_args.py`), except the item-4 conversions (`datasets/…`, `services/input_resolution_service.py`, `util/z_words.py`), which the fix list asked for.

## New user-visible words this round, for approval
- **Greyed reasons:** `Needs the Z step and pixel size.` / `Needs the Z step.` / `Needs the pixel size.` / `The kept planes are not evenly spaced.` / `Needs more than one plane.` These replace round 1's `Needs the Z step. Enter it in Z step (µm).`
- **Pixel size row:** label `Pixel size (µm)`, placeholder `from the acquisition record` (or the record's value).
  - Error: `Pixel size must be a number of micrometres greater than zero, or blank.`
  - Tooltip: `The width of one pixel of the stored images, in micrometres. Blank uses the one the acquisition record holds.`
- **Z step tooltip:** `The distance between adjacent planes of the stored images, in micrometres. Blank uses the one the acquisition record holds.`
- **Cellpose run problems:** `Whole volume needs the Z step and pixel size.` / `Whole volume needs the Z step.` / `Whole volume needs the pixel size.` / `Whole volume needs more than one plane.` / bare `The kept planes are not evenly spaced.`, then `Whole volume is not available yet.` once nothing is missing. These replace §6.13's `Whole volume needs the Z step. Enter it in Z step (µm).`
- **Restore note:** `This run asked for the 3-D watershed. <reason> The plane-by-plane options are shown.` With both options asked: `This run asked for the 3-D watershed and the 3-D smFISH filter. <reason> The plane-by-plane options are shown.`
- **VOLUME_TIP:** `Segments and measures each cell as one 3-D object. The classical segmenter and the seeded watershed can do it in 3-D; StarDist segments each plane and joins the pieces that overlap. A whole-volume run with a Cellpose method is not yet available.`
- **smFISH filter tooltip (changed):** `How the spot filter runs in a whole volume: over the volume with the Z step and pixel size, or on each plane alone.`
- **Cost lines:** `Whole volume holds N planes per image in memory.` / `Wells in parallel reduced from 8 to 3 to fit memory.` / `Each field group's output takes about X.` The last is approved under Q102. For a remote run the wells-in-parallel line (or `fit_workers`'s "Memory could not be read; the number of wells in parallel is unchanged." / "The size of a field group could not be read from its image headers; …") is left out.
- **Unchanged and already approved under Q102:** `Volume segmentation` (`3-D watershed` / `Each plane, linked`), `smFISH filter` (`3-D` / `Each plane`), the two interim refusals, `Z step must be a number of micrometres greater than zero, or blank.`

Relevant files are under /home/user/allwell/.claude/worktrees/agent-a21f6ad4ccfea7bee: `analyze/z_stack_section.py`, `analyze/z_stack_controls.py`, `analyze/form_state.py`, `analyze/pinfo.py`, `analyze/z_cost.py`, `tests/test_zstack_volume_card.py`, `_Docs/Markdowns/README_WellViewer.md`.
## User rulings (2026-12-13)
- Q106: with a Cellpose method the card always says 'Whole volume is not available yet.' and never asks for a Z step or pixel size (finding 4). The uneven-planes case under Cellpose gets the same sentence.
- Q107: round 2's new words approved as written.
