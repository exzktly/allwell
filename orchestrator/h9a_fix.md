# H9a round 2 fixes (review REJECT of zstack/h9a 8f3678991)

Work on branch zstack/h9a (fetch, check out origin/zstack/h9a). First `git merge --no-edit origin/claude/kind-hypatia-zqnzam`.
One fix commit on top.

1. USER RULING (tracker §8a Q88): when original plane numbers are known but the original total is not (source_planes
   returns (kept, None): timepoints that agree on kept planes but state different z_planes, or one cut timepoint with
   z_planes None and z_planes_by_channel set — what filter_record_to_planes writes for channels of different depths),
   every surface DROPS the total instead of falling back to the held count. Today they print a false total:
     chip_text (plane view)  'Plane 7 of 3 · measured on max projection'  -> 'Plane 7 · measured on max projection'
     chip_text, plane run    'Plane 7 of 3 · not measured (measured on plane 5)' -> 'Plane 7 · not measured (measured on plane 5)'
     tuning_text             same rule
     label_token (Image Table) 'Z:7/3' -> 'Z:7'
     ZBar readout (review/core/z_bar_view.py:~375, shown_total = self._total or count) '7 / 3' -> '7'
     Home triage _focus_edge_detail (home/triage/collect.py:~426) 'Best focus on the last plane (7 of 3).'
        -> 'Best focus on the last plane measured (7).' (keep the existing range/stride advice wording rules)
   Add one test per surface on such a record (both input shapes), asserting the exact string, and make sure each test
   fails on the current HEAD. Correct the test docstring (tests/test_zstack_shared_helpers.py ~139-149) and the
   ARCHITECTURE sentence so they describe what is now true.
2. datasets/subset/raw_compute.py:200 `held = list(z["kept"] or range(z["z_planes"]))` -> use `held_planes(...)`.
3. review/data/dataset_dims.py:174-180 source_planes docstring: say what it returns on the divergence.
4. Test the stated empty-kept-list change at its site: datasets/validate/validate_compute.py::_expected_depth with
   kept [] gives the depth; add an empty-list record to CASES so test_every_reader_agrees_with_dataset_z covers it.
5. Guard offenders_in: attribute each hit to its real enclosing function (walk functions, not module-then-dedupe), and
   track names bound to dataset_z(...) per function scope, so z[KEY] on another dict in another function is not flagged.
   Keep a guard bite case in tests/test_guards_bite.py.

Run: tests/test_zstack_shared_helpers.py, all tests/test_zstack_*.py, test_acquisition_record, test_subset_compute,
test_subset_raw, test_validate*, test_merge_plates_compute, test_concatenate_compute, the home triage tests, the image
table label tests, test_guards_bite and the guard family with ALLWELL_TEST_WORKERS=1 scripts/test.sh; ruff. Push
origin zstack/h9a; report commit, totals, which new tests failed on the old HEAD.
