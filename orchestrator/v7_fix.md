# V7 round 2 (review: ACCEPT WITH SMALL FIXES of zstack/v7 785f862b0, base zstack/v3 4593a44bc)
Work on zstack/v7 (fetch; commit on top; push). Sentences below are named by the orchestrator (use them verbatim).
1. (§7) Never "No cells" for cells with no Z position.
   - Dataset level: in distances_compute.dataset_distances, 3-D is unavailable when the kept planes are unevenly
     spaced — reuse pipeline.zstack_volume.kept_spacing (do not re-implement); the control is disabled with
     "3-D distances need one Z step, and the planes kept are not evenly spaced." Also correct the docstring at
     distances_compute.py:11-14 (the z block's step is not always the one centroid_z_um was written with).
   - Well level: when calibration is set and a well's table lacks centroid_z_um (a well an earlier version
     measured at page 0, z_view.mixed_wells), _compute_frame_payload returns the named message
     "This well has no Z positions; set Distances to 2-D to analyse it." instead of "No cells at the selected
     timepoint."; the Summary marks such wells (not blank).
   - Tests: an uneven-cut volume dataset (control disabled with that reason, page computes 2-D); a mixed dataset
     with one page-0 well (that well shows the message, the others compute in 3-D).
2. (§7) summary_matrix_to_csv_rows adds `distances` (3d/2d) and `position_unit` (µm/px) columns on a volume
   dataset only; test asserts them; a 2-D dataset's CSV stays byte-identical (test pins it).
3. Restore what test_positions_in_the_well_frame_are_one_frame guarded: positions(df)[2] is False for
   well_x_um/well_y_um and True for shape_centroid_*; prove it fails when positions() always returns per_field True.
4. Pixel size: when the z block's pixel_size_um differs from the record's X (util.acquisition_record.scales_differ),
   use the block's value for both axes (the user entered it; the run's volumes used it); otherwise the record's
   per-axis X and Y. Test with an entered pixel size contradicting the record.
5. Read dataset_distances once per recompute, not per well; a test that switching dataset re-reads the store (it
   fails if SpatialStore.reload stops clearing _distances).
6. Both calibration values missing: one combined sentence "3-D distances need the Z step and the pixel size,
   which are not recorded." instead of the two joined.
Run test_zstack_spatial3d.py, the test_spatial_* files, the guard family, ruff; ALLWELL_TEST_WORKERS=1. Report Break-it
for 1, 3, 5.
