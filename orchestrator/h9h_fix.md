# H9h round 2 fixes (review REJECT of zstack/h9h 9cc5bb54d, base 0d98f4008)

Work on branch zstack/h9h (fetch origin/zstack/h9h, check out at 9cc5bb54d). One new commit on top.
No behaviour change is allowed anywhere: OME, CZI and ND2 pages must build, scan and convert exactly as before.

1. OME's `_plane_fields` (datasets/ome_import/view.py ~857) is AST-identical to datasets/core/packed_page.py::_plane_fields
   and is named in A27 (§10.18). Give it a form OME can call without taking the whole mixin (a free function
   `plane_fields(state, picker)` in datasets/core, or a small Z-rows mixin both use) and delete OME's copy.
2. OME's third copies of new shared helpers — replace each with the shared one:
   - ome_import_compute.py ~217 `ConversionPlan.timepoint_phrase` body == packed_form.timepoint_phrase.
   - ome_import_compute.py ~795 `resolved_params` body == params_for_depth(params, source.z_depths()[1]).
   - ome_import/apply.py ~100 `_well_progress` closure == packed_form.per_well_progress.
   - OME view `_spec_widget`, `_sub_heading`, `params`, `show_open_in_analyze` are AST-identical to the mixin's: share
     them (the Z-rows mixin or free functions); `_put` may take the 'ome.' prefix as a parameter.
   Keep, with a one-line reason comment at each site: OME's `parse_count` (accepts "0" as (0, True)), and OME's
   `_build_params`, `_build_status_section`, `_set_verdict`, `_can_convert`, `set_well_fraction`, `source_path`,
   `set_destination_path` (genuinely different).
3. CZI and ND2 still carry Z-extended copies: `set_params` (19 of ~25 lines identical; the four Z lines also in OME
   view ~721) and `raw_fields` (identical except CZI's `use_folder=`). Share the common part; CZI adds its folder
   lines on top.
4. The new test lets a broken `_plane_fields` through (mutation: `"z_plane_indices": ()` and `"z_planes_ticked": True`
   left 224 tests green). Add: on each page (czi, nd2, ome), untick one plane of three and assert
   `z_plane_indices == (0, 2)` and `z_planes_ticked is True`; untick all and assert "Tick at least one Z-plane"
   appears in problems(). Run that mutation and confirm the new tests fail with AssertionError; report the message.
5. Keep the test file name tests/test_zstack_shared_converter_helpers.py; fix the docstring at
   datasets/core/packed_page.py:16 to name it.
6. Pixel ratchet move (_FIELD_W/_ORIGIN_W into packed_page.py, total 4 -> 2) is accepted as is.

Run: the new test file, test_ome_import*, test_czi*/test_nd2* page and compute files, test_zstack_converter_form,
test_zstack_converter_readouts, test_zstack_czi_convert, test_zstack_nd2_convert, test_converter_roles_travel_the_queue,
test_packed_converter_controls_are_specs, the pixel guard, test_a_module_lives_at_its_widest_use,
test_first_party_imports_resolve and the guard family, with ALLWELL_TEST_WORKERS=1 scripts/test.sh. ruff check .
Then push origin zstack/h9h and report the commit, test totals and the mutation result.
