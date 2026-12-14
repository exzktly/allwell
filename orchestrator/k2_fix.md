# K2 round 2 (Opus REJECT of zstack/k2 fb8df5e57)

Work on zstack/k2 from fb8df5e57 (merge origin/zstack/pr-next first).

1. Duplication (must fix): pipeline/tracking.py:1624-1630 `_drift_masks` computes (labels > 0).any(axis=1) on (T,Z,Y,X), the per-frame
   form of pipeline.zstack_cells.footprint_union (zstack_cells.py:62). Build the masks from footprint_union (per frame, or give it an
   axis argument used by both). Keep the masks test and its mutations failing.
2. Per the user's ruling Q114 (no tracking record was ever written in an older format): delete track_tables.record_drift_axes and its
   test (test_track_tables.py:1493-1499). Keep DRIFT_AXES and the "drift_axes" parameter key every record writes (the builder's exact-keys
   check requires it). K7 will read record["parameters"]["drift_axes"] directly.
3. Z in acquisition coordinates: tracking.py:973 stores z as the label-stack position; V4's ruled helper
   zstack_cells.acquisition_position(frame, ids, z_plane_indices) gives the voxel mean of acquisition indices, which is what the per-cell
   CSV's centroid_z_index pins (test_on_an_uneven_cut_the_z_index_is_the_mean_of_the_voxels_acquisition_planes). Use it in
   _volume_centroids with track_field's stacks.z_plane_indices (call it with the frame's full id list), so a track's z and the CSV's
   centroid_z_index agree for the same cell. Add a test on an uneven cut (e.g. kept planes [1, 2, 5]: a cell evenly on stack planes 0-2
   reads 8/3, not interp 2.0) and run the mutation back to the stack position. Note in your report that K5's spec should then not apply
   np.interp to z (the orchestrator updates the tracker).
4. Nit: the field_is_current docstring (track_tables.py ~1415) lists the recorded values that are deliberately not reuse keys; add
   drift_axes with its reason (a constant every run writes).
