# E3 round 2 (review: ACCEPT WITH SMALL FIXES of zstack/e3 0c751988b)
1. tests/test_zstack_public_ome.py ~179-181: the function-level @pytest.mark.timeout(900) overrides the [full] param's
   timeout(7200) (get_closest_marker reads the function's own marks first; both print (900,)). Drop the function decorator;
   give each param its own marks: pytest.param(SHORT, marks=pytest.mark.timeout(900), id="short"), and full with
   timeout(7200) + slow. Show a collection-time check (or a tiny test) that [full] now resolves to 7200.
2. test_the_record_states_the_z_import_and_step (~197) only checks dataset_z. Also assert, for every timepoint in
   record["timepoints"]: z_step_acquired_um is None and z_step_reason is None, with a comment that this follows I5's rule
   ("set only when z_step_um is None", by I10b's uneven pick). NOTE: row I15 will make a stepless source carry the reason
   "the source states no Z step" whether or not planes were cut; if I15 has merged into origin/claude/kind-hypatia-zqnzam
   when you do this (check git log), assert that reason instead.
3. Duplication: _workdir (~49) copies tests/test_zstack_public_cho.py ~56 _workdir; both repeat the mkdtemp that
   tests/_public_data.py extract(dest=None) does (~63-65). Add one scratch_dir(prefix) to tests/_public_data.py and use it at
   all three sites.
