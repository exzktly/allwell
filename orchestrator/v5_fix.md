# V5 review REJECT of zstack/v5 4a07b7fdd (verbatim Opus report). Fix every 'must fix' and 'should fix' item; for finding 4 remove 'As measured' from the Show list for a volume.

REJECT

Reviewed 4a07b7fdd (zstack/v5) against 71fe72126.

**Findings (must fix)**

1. **The plane view applies the edits differently from the volume, so the screen can show something the volume rules refuse.** This is your point (3), and I rule against it. The code is at `review/data/effective_mask.py:36-41` of the diff (`effective_frame`'s `original.ndim == 2 and plane is not None` branch). The renderer always takes this branch (`renderer.py` → `edit_frame_mask(..., plane=volume_plane)`). It treats the shown plane as a one-page volume, which drops the 3-D context that `split_check` and `has(label)` depend on. Two inputs show it, both run against this commit:
   - **The spec's own split case.** Cell 7 is a column on planes 0–2 and the op is `delete` with `plane_index=1`. The whole-volume form refuses it with "This would split cell 7 into two objects…". The slice of plane 1 applies it, and Segmentation draws plane 1 with the cell erased. So the screen shows an edit the volume refused.
   - **Growing a cell onto a new plane.** Cell 7 is on planes 0–1 and the op is `redraw` with `plane_index=2`. The volume form applies it. The slice of plane 2 refuses it with `the cell is not in this frame`, so the new plane never shows the cell. The docstring admits this case.

   The README's sentence "A cell you redraw or paint is checked as a whole volume" is therefore false for the view a user looks at. This is the API K7/K8 build on ("do not redefine it"), so it should be right now, even though no writer reaches a volume yet.
   - Fix: apply the edits to the whole stack, then take the page (`volume_mask.stack_of` already reads the stack, and the result can be cached per field and signature).

2. **Duplication: the middle-plane rule is written a second time.** `review/domain/z_view.py::volume_default_plane` writes `planes[len(planes) // 2]` again. The same rule is inline at `pipeline/io.py:335`. The row's §7 duplication audit asks for one `pipeline.zstack.middle_plane`, used by V5 and K8, and the report gives no reason for not sharing it.
   - A smaller instance of the same problem: page → acquisition index (`numbers[i] - 1`) is now written in three places, `volume_mask.shown_plane:55`, `z_view.py:356` (`is_measured_plane`) and `dataset_dims.py:271`. `volume_view.armed_note` does the same mapping a fourth way. §10.1 says the only conversion is `pipeline.zstack.plane_index` / `plane_number`.

3. **The delete-notice test cannot tell a page index from an acquisition index.** I changed `cell_plane_span` to `here = [i for i ... ]` (stored page instead of acquisition plane) and all 27 tests still pass. The reason is that `_World` is only full-range when the delete is driven. Spec item 6 requires the acquisition numbers. Needed: a strided `kept=(0,2,4)` delete case, whose right answer ("1 to 5") differs from the page-based one ("1 to 3").

4. **"As measured" is still offered for a volume, and choosing it does nothing visible.** `z_frame` turns it back into the middle plane through `open_on_plane`. That is a control that exists but does not work (CLAUDE.md §7.6). It also contradicts the README line "the Z bar has no *As measured* image to return to". Either remove the entry for a volume, or the orchestrator records it as owed to a named row.

**Should fix (small)**
- **Stale docstrings.**
  - `z_view.chip_text` (line ~508) and the `field_chip` docstring (~661) still say "Raises NotImplementedError for a whole-volume run". `chip_text` now answers a plane or a projection of a volume; only *As measured* still raises.
  - ARCHITECTURE says the split check covers "`redraw` or `paint`". The code also checks `add` and a plane-addressed `delete`, and the spec's own case is that delete.
- **README says "Arming Edit says which plane…".** The note is wired to Delete mode (`set_review_image_include_mode`), not to Edit.
- **The plane in `mask_signature` is redundant for the renderer.** The cache key already holds `zf.read`, which differs per plane. With the Break-it applied (plane dropped from `mask_signature`), the page test still drew the right outlines on every plane. So the Break-it fails the unit test but would not show stale outlines in the app. The plane in the signature is harmless; the spec's reason for it does not hold.
- **Files outside the Files line:** `volume_mask.py`, `volume_view.py`, `controller.py`, `preview/controls.py`, `registry.py`, `effective_mask_source.py`. Each is justified (budget, Stage rule, passing the plane through the source). The spec named `panel_view.py` for the notices, but they were wired in `renderer.py` / `controller.py` instead. Acceptable.

**Rulings on the five points**
1. **Show default only on Segmentation: accepted.** Playground, smFISH, Nanowell and Image Table catch the `NotImplementedError` and show the refusal (`playground/controller.py:577`, `smfish/tab_view.py:788`, `nanowell/image_compute.py:390`, …), and V10 keeps Whole volume out of the form.
   - Caveat, inferred and not measured: `open_on_plane` writes the shared `image_view.z_view`. After Segmentation, the other pages therefore get a Plane view of a volume, which `resolve` does not refuse. Those pages would then draw dashed page-0 outlines from `load_mask_array` with no plane over plane k.
   - The orchestrator should record this with the "page 0 with no plane" gap. That gap pre-dates V5; it belongs to V6 and the others listed in V10's Depends.
2. **Plane stored as an acquisition index: accepted.** §10.15 (tracker line ~12032) explicitly overrides the spec's "stored page index".
3. **2-D slice edited as a one-page volume: rejected** (finding 1).
4. **Twelve unruled names:** the implementer rules say report rather than invent. They were reported, so this is for the orchestrator to add to §10.15. Not a defect in itself.
5. **Format 2 only when an op has `plane_index`: accepted.** This is exactly spec Change 4. Moving the existing "newer" test from 2 to 3 is forced and correct: `supported` is now 2. `_write` derives the version from the ops on every rewrite, so undoing the last plane op writes 1 again.

**Known gaps the worker listed**
- *As measured* still offered: finding 4.
- Projection footprints exclude user edits: acceptable, because it is stated. A 2-D frame with no plane plus plane ops returns a `problem`, which `_say` shows. It is not silent.
- `reshaped_notice` unwired: allowed by spec item 7, which leaves it to K.
- `load_mask_array` with no plane reads page 0: pre-existing and owed to V6 and the others.

**Checked and found sound**
- `ALLWELL_TEST_WORKERS=1 scripts/test.sh`: 494 passed. This covered the row file (27), `test_tracking_mask_edits_file`, `test_zstack_bar_per_dataset`, `test_track_feature_removable`, `test_zstack_segmentation`, `test_one_image_reader`, `test_zstack_shared_helpers`, and the whole guard family. `ruff check .` is clean.
- **Break-it 1** (plane dropped from `mask_signature`) fails `test_the_signature_changes_with_the_plane` with an `AssertionError` comparing the tuple forms.
- **Break-it 2** (`_write` always writes 2) fails `test_format_2_is_written_only_when_an_op_has_a_plane` with "a 2-D dataset's file stays readable by an older build / assert 2 == 1".
- My mutation of the slice filter in `effective_frame` (re-addressing other planes' ops to this one) fails `test_the_effective_frame_of_a_plane_applies_the_edits_made_on_it`.
- **Never a guessed plane:** a pixel op with no plane on a 3-D frame is refused (`REASON_NO_PLANE`), as is one on a plane the stack does not hold. A 2-D frame with no plane plus plane ops is refused with a stated problem.
- **Older-build compatibility holds:** an old build refuses a version-2 file through `EditsFormatTooNew`.
- **Other checks:**
  - `split_check` uses full 26-connectivity, and the diagonal test covers it.
  - Label reads go through the `ImageRepository` door with `measured_read`.
  - Footprints come from `pipeline.zstack_cells.footprint_outlines`; no footprint code is duplicated.
  - No silent `except`, no `swallow`/`swallowed` swap, no hardcoded colours.
  - The real-page tests drive Segmentation's real builder, the real click handler and Delete mode.
