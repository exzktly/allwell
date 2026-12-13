# V10 round-3 review REJECT of zstack/v10 6e13b9684 (verbatim Opus report). Fix findings 1-4.

REJECT

I reviewed V10 round 3 at 6e13b9684 (`zstack/v10`), detached in my own worktree, against round 2 (836ae5644) and the original base (71fe72126). I edited nothing, committed nothing and pushed nothing. My probe file and every break-it edit are reverted, and `git status` is clean.

All five round-2 items that were owed are done (details at the end). The reject is for one new defect in V10's own code that a user can reach. I also found a restore problem and two small duplications.

## Findings

**1. The whole-volume cost line raises, or gives the wrong count, on a dataset a converter cut (blocking).** This is `analyze/z_cost.py:48-50`, unchanged since round 2. It builds `ZSpec.from_args(...)` and calls `len(spec.planes(depth))` without applying the record's kept planes (`.with_kept(...)`). It also has no `ValueError` guard. The run's own rule, `pipeline.zstack_volume._measured_pages`, does both.
- **Measured: it raises.**
  - Setup: a record with `z_plane_indices_kept=[0,2,4,6,8]` (planes 1, 3, 5, 7, 9), depth 5, classical segmenter, *Whole volume*.
  - Typing 3 in the Planes low box raises `ValueError: Plane 9 is not in this stack (5 planes).` inside `_sync_z_stack` → `_z_cost_lines`.
  - Then typing 7 in the high box raises `Plane 7 is not in this stack (5 planes).`
  - The exception comes out of the binder's `refresh()` in a Qt slot, so the refresh functions after it do not run.
- **Measured: the count is wrong when nothing raises.** For range `2:4` on that dataset, z_cost counts `len(ZSpec.planes(5))` = 3. The run's `with_kept(...).pages(5)` gives `[1, 2]`, which is 2 planes. So "Whole volume holds 3 planes" is wrong, and the output size is wrong with it.
- **Measured: a second way in.** If the low box goes above the high box while typing (range 1–3, user sets low to 4), the slot raises `ValueError: A Z range runs from its first plane to a later one, not 3:2.`
- **This is the worker's dropped "one kept plane" test.** Two planes kept (`[2,6]`, depth 2) with the low box set to 7 raises `Plane 7 is not in this stack (2 planes).` It is a real defect in V10's own module, not unrelated. A user reaches it by narrowing Planes on any converter-cut stack under Whole volume.
- **It is also duplication** (user rule): z_cost re-derives the measured pages instead of calling `_measured_pages` or `measured_planes` (`pipeline/zstack_volume.py:226`, `:279`).
- **Fix:** take the pages from the run's own function (with the kept planes, returning None on `ValueError`) and report no cost line when it gives None. Restore the dropped test, plus one for a cut dataset's range.

**2. A restore that is still waiting resets the method rows the user changed meanwhile.** `_z_reapply_restore` (`analyze/z_stack_section.py:206-218`) only checks that the two scale boxes are unchanged. It then calls `_z_volume_restored(d)`, which rewrites `z_volume_method` and `smfish_filter_z` from the saved settings.
- **Measured (P1):** restore with `input_dir` set, then set the method row to `linked` before the scan answers. After the scan it reads `3d`. The window is 400 ms of settle time plus the scan.
- **Measured (P2), the worse case:**
  - Open a pipeline_info whose `input_dir` does not exist here. The input folder is then not usable, so no scan runs, `_z_probe` stays None, and `_z_restore_awaits_scan(True)` keeps `_z_restored` indefinitely.
  - The user changes the method to `linked` and *Measure on* to Max, then picks a different folder.
  - When that folder's scan answers, the method silently goes back to `3d`. The restore is re-applied against a folder the restore never named.
- **Fix:** compare the whole of the Z settings, not just the two boxes (`_z_settings_now()` taken at restore time), or write back only the two boxes. Also drop `_z_restored` when the input changes to a folder other than the one the restore set.
- The real call orders I asked for all behave correctly otherwise:
  - Restore with `input_dir` before the scan answers.
  - The same input that is already scanned: the restore is dropped and the comparison is right.
  - Review's hand-off order (`allwell.py:2121`: a recorded path from another machine, then `setText(dataset_path)`): the boxes stay blank against the scanned record and no note is shown.
  - A box edited before the scan answers is left alone.

**3. Duplication (user rule), minor.**
- `analyze/domain/fields.py:151 positive_number` and the older `analyze/pinfo.py:30 _positive_or_none` both answer "a number above zero". They differ only in returning the raw value and in accepting `inf`. `_positive_or_none` could be `value if positive_number(value) is not None else None`; that also stops a restored `focus_min=inf`. It is not new code, but the row added a second helper beside it without a reason.
- `z_volume_rule.whole_number`, `range_text` and `stride_of` were moved out of `z_stack_controls`, not copied; grep finds no other copies. `three_d_blocked` asks `plan_volume`, `stated_scale` and `kept_spacing` rather than restating them. The early `kept_spacing` check re-asks a pipeline function and is not a copy.

**4. The "no note before the scan" guard is untested.** `_z_volume_restore_note:570` returns no note while `_z_depth()` is None. Removing that guard leaves all 42 tests in `test_zstack_volume_card.py` green.

## Break-its (each reverted)
| Edit | Result |
|---|---|
| Spec's: emit `z_volume_method` instead of `_shown` (`:412`) | 5 failed, AssertionError `'3d'` vs `'linked'` |
| Remove the `_z_reapply_restore()` call on scan | 3 restore-with-input tests failed (`('0.5','0.325') == ('','')`, note `''`) |
| `_z_restore_awaits_scan` always drops the restore | the same 3 failed |
| Remove the touched-box check | `test_a_box_touched_…` failed (`'' == '0.8'`) |
| Remove the no-scan note guard | 0 failed (finding 4) |

## Checked and sound
**The five owed round-2 items:**
- **Finding 1 (restore order):** done, with the gap in finding 2.
- **Finding 2 (shared helper):** done. The tracking section and the typed state share `positive_number`.
- **Finding 3 (README):** done. The refusal sentences match `pipeline/cli_args.py:717-722`.
- **Finding 5 (minor items):** done.
  - The `UNEVEN_KEPT_PLANES` constant replaces the English-text check.
  - Uneven kept planes are now named before a missing step.
  - `form_state` no longer imports a control module, and a test holds that.
- **Finding 6:** the trailer is now Opus.

**Rulings and docs:**
- **Q106:** Cellpose always gives exactly `Whole volume is not available yet.`, including on uneven kept planes; tested.
- **Q107:** the approved words are unchanged.
- ARCHITECTURE.md describes the new module and the restore flow.
- The "µm apart" guard has bite cases in `test_guards_bite.py`.

**Test runs (`ALLWELL_TEST_WORKERS=1`):**
- The Z-stack files, job_edit, presets, guards_bite and the 12-file guard family: **1539 passed**.
- `ruff check .`: clean.
- `test_zstack_card_phone.py` under CI fonts (`fc-match` gives DejaVu Sans) with the empty matplotlibrc: **5 passed**.
- Not run: `--ui`, `--remote` and the tracking-feature test files (`test_track_*`). I tested `tracking_section`'s use of the new helper only through `positive_number`'s unit test and the guard family.
