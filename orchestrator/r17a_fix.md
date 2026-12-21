# R17a round 2 (Opus REJECT of zstack/r17a 79a91e2d8) + user rulings Q179-Q181
Work on zstack/r17a in .claude/worktrees/r17a: first merge origin/zstack/pr-next. Fix all:
1. A stack that won't decode re-reads forever (_side_views_page.py:250-269: landed sets side_loading=None, redraw starts
   another read; probe read it 191-257 times in 3 s). Remember the failed key; never re-read it until the field/key
   changes. Missing states are stated on the figure AND the status line, exact approved wording (Q180):
   reading: "Reading the stack…"; won't decode: "This field's stack could not be read."; shape mismatch:
   "The stack does not match the image shown."
   An unevenly cut volume shows no strips and says (Q180, shared plane_list wording):
   "Side views need evenly spaced planes; this dataset keeps planes 3, 5, 8." (use util.acquisition_record.effective_z_step
   for the evenness rule, as K9 does; do not duplicate).
2. While side views are shown, Delete cell and Crop cells (panel_view.py:170, :200) and their scope controls are disabled
   with tooltip "Not available while side views are shown." (Q179); re-enabled when side views close. Test by pressing.
3. Strips follow the Stage (Q179): read the same stage as the XY image (the corrected stack from the out zip where the
   run wrote one, else raw), so strip and XY rows agree at the plane line. Test that the strip row at the plane line equals
   the XY row on the corrected stage.
4. Duplication: delete side_views.boundaries() (dead; a 5th copy of the outline rule); cell_centre(): use the app's
   centroid/centre-plane rule (pipeline/zstack_cells / cell_centre_plane) or drop the unused plane; _normalised: extract
   the LUT-to-uint8 line from renderer.py:1049 into one shared helper both call.
5. Spacing text prints the approved "true: 2.0 µm per plane" (one decimal), tests and README too.
6. Brightest-value mode status line (Q181): only "Side views show the brightest value over x 900–1,500, y 400–1,000.",
   with INCLUSIVE ranges counted from 1 (columns 0-47 -> "x 1–48"); no click sentence.
7. No recorded Z step (Q181): planes stretched to a readable height by the same 96 px rule, and the corner says
   "Z spacing unknown: planes drawn ×N" (replaces "one plane per pixel row").
8. Tests: a second field — moving fields while a read is in flight must not draw the stale field (mutate the full-key
   compare at _data:242 and watch it fail); the phone note checked through the phone shell's Controls sheet, not
   form_registry.custom_apply directly; a second included cell in a strip if the fixture can carry it (say if not).
9. Note: landed re-assembles field_stack/label_stack on the UI thread; move the assembly to the worker so only drawing is
   on the UI thread. Look at the intermittent FileNotFoundError (an off-thread read outliving its test): join or cancel
   the read on teardown.
ALLWELL_TEST_WORKERS=1; touched files, the 18 files the review ran (see its list: test_zstack_mask_planes,
_segmentation_projection_edits, _volume_review_load, _image_table_mask, _cell_tiles, _cut_planes, _decode_door,
_unmeasured, _shared_helpers, _tracking_edit, _cell_crop, _bar_per_dataset, test_playground_radius_follows_the_default,
test_playground_controls_are_specs), guard family, ruff; one every-page case: scripts/test.sh tests/test_every_page_renders.py
-m "" -k "stacks and (desk or phone_upright)". Push with `timeout 110 git push origin HEAD:zstack/r17a`.
Report each fix with its mutation, and list any new string not given above for approval.

## User ruling (2026-12-20, Q183) — round 3
Where the strips cannot match the Stage: apply what can be applied (flat field per plane on the flat-field Stage);
otherwise draw the raw planes and say so on the figure and in the status line, verbatim:
"Strips show the raw planes: this run kept no corrected stack."
Cases: projected (max/mean/best_focus), one-plane and strided-volume runs, and any Stage with no corrected stack.
Also fix the review's minor points: mutations that fail only by waitUntil timeout must fail on an assertion;
the phone test checks the note is inside the Controls sheet; a strip test with a second included cell.
