# H9e round 3 (review: ACCEPT WITH SMALL FIXES of zstack/h9e 8d0b84f33) — item 1 must land before merge

1. Performance regression on every 2-D dataset: image_table/image_compose.py ~1640, cell_z_token calls
   frame_load.member_depth(...) before any gate, so every burned-in label and every cell tooltip (controller.py ~685
   _cell_title via cell_identity_label) counts a member's pages; a zipped 2-D member is re-read and decompressed per call
   (measured ~20 ms per label on the GUI thread; 40 page_count calls for 40 labels on a {"handling": None},
   has_stacks=False dataset). The Scatter popup already gates (cell_viewer_view.py ~139: handling or page0_wells or
   dataset_has_stacks). Move that gate into ONE shared place (inside member_depth, or a frame_load helper both callers
   use) — do not copy it. Test: a 2-D dataset's label/tooltip calls no page_count (spy), and one that does NOT stub
   load_well_channel/match_image_ref/page_count all at once, so a member_depth that ignores the cache, channel or gate
   fails. Same line: `getattr(..., "image_cache", None) or {}` discards an empty-but-shared cache; use `is None`.
2. "The one reading of FOCUS_PLANE_KEY" (pipeline/field_quality_record.py ~158) is false: review/domain/z_view.py has its
   own FOCUS_PLANE_KEY literal (line ~26, "moves to field_quality_record when P3 lands" — P3 has landed) and reads it with
   int(index) at ~119, 241, 337, 353, 374, 499 (a bool True reads as plane 2); review/features/home/triage/collect.py ~415
   and pipeline/field_quality.py ~494 read it too. Route z_view's and triage's reads through recorded_focus_plane and
   import the constant from pipeline.field_quality_record (z_view already imports pipeline); pipeline/field_quality.py
   uses the constant. Add a test: a record whose focus-plane value is True is not read as a plane by z_view. If any site
   cannot use the helper, say why at the site and keep the docstring true.
3. Stale wording after the H11 merge (Q92: legacy depth = the deepest channel of the first well): frame_load.dataset_depth
   docstring (~705-706) and ARCHITECTURE.md ~24484 still say "the count of its first image"; ARCHITECTURE ~18688 still
   says "logged once" (now once per dataset).
