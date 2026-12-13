# H9e round 2 (review REJECT of zstack/h9e 1bcadc9ea) — small
Merge origin/claude/kind-hypatia-zqnzam first (H11 changed dataset_dims / first-image depth wording; H9g/H9d/R14 landed).
1. review/domain/z_view.py label_token docstring (~470-472) is false now: describe the depth= parameter and the legacy-stack labels (Z:1/11, Z:6/11, Z:max when depth > 1).
2. pipeline/field_quality_record.focus_planes has no app caller left (only tests/test_zstack_record.py). Delete it and its tests, or write why it must stay (pipeline cannot import review/data); make ONE shared int-and-not-bool FOCUS_PLANE_KEY check (it is copied in _remeasure_reads.py:81-82 from focus_planes:166-167).
3. test_the_chip_of_a_best_focus_field_finds_its_record_by_either_spelling_of_the_well pins 'best-focus plane 8 of 5' — make the fixture consistent (planes_total ≥ 8 or index < 5).
4. Add a plane-view case on the cut file (ZView('plane', 3) -> 'Plane 9 of 11'; 'Plane 4 of 11' when numbers are dropped) for field_chip and the Image Table label, so the known-depth case separates numbering from no numbering; prove with numbers=None.
5. A18 item (4): cell_z_token should take the member's own page count (as Segmentation does), not dataset_depth, so channels with different depths (A3) number by their own cut. Do it if small; otherwise say why in the hand-back.
6. frame_load._said logs a refused-block reason once per process; make it once per dataset (key on data_dir + reason).
