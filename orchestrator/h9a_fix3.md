# H9a round 3 (review of 59c5f6b6c): three more surfaces still print the held count as a total (Q88: every surface)
Record: two timepoints keep [2,4,6] with z_planes 11 and 12; run block planes_total 3 (and the per-channel shape).
1. review/domain/z_view.py::_planes_used (pipeline_info_z_rows): 'Planes used: 3, 5, 7 of 3' -> '3, 5, 7'.
2. review/domain/z_view.py::tiles_note (cell_browser/controller.py:416 passes *source_planes(ctx)):
   'Tiles show the measured image (plane 5 of 3).' -> '(plane 5).'; a max subset 'max of 2 of 3 planes' -> drop the false total.
3. review/domain/z_view.py::nanowell_z_sentence: 'GFP measured on plane 5 of 3.' -> 'plane 5.'; 'max projection (planes 3, 5, 7 of 3)' -> '(planes 3, 5, 7)'.
Route all three through the same _planes_total rule. One test per surface over both UNKNOWN_TOTAL_RECORDS shapes, exact
strings, each failing on 59c5f6b6c; keep a known-total case printing its total. Fix ARCHITECTURE's quote of the triage
text so it shows both forms ('last plane (7)' and, with a range or stride, 'last plane measured (5)').
Note: N9 (separate branch) also edits z_view.py's nanowell chip; you touch nanowell_z_sentence only.
Run the same files as round 2 plus the cell browser and pipeline-info tests; ruff; push origin zstack/h9a; report.
