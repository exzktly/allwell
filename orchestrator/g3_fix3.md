# G3 round 3 (re-review: ACCEPT WITH SMALL FIXES of zstack/g3 329332bfd)
Branch zstack/g3, continue from 329332bfd (do not merge the integration branch again in this round).
1. review/features/nanowell/state.py:470-471 reset_data zeroes tile_depth_held BEFORE release_tiles(),
   which writes the old store's source.depth back, so a new 2-D dataset reads as a 3-plane stack until
   its own tile store exists (has_z, offered(), plan(), chip_of_view() all wrong; _nw_refresh_controls
   runs before redraw). Fix: self.release_tiles(); self.tile_depth_held = 0. Unit test: a fake tile_store
   whose source.depth is 3, reset_data(), assert tile_depth_held == 0 and zbc.tile_depth(st) is not 3.
   The old order must fail it.
2. _montage_panel_held (controller.py ~887) scans all of st.crops / window_crops / popout_crops, which
   hold other wells' crops, so the "Panels from the run's montage ..." clause appears on a figure with no
   montage panel. Pass the crops the figure actually shows: Extremes
   {site: st.crops[site] for site in model.sites() if site in st.crops}; the window _page_crops(st,
   sites, columns); the pop-out its own shown crops. Test: a montage crop held for a site the figure does
   not show -> clause absent; one shown -> present. Scanning the whole stores must fail it.
Run test_zstack_nanowell_callers, _reads, _bar, test_nanowell_crop_view, test_image_table_frames_export +
guard family by name, ALLWELL_TEST_WORKERS=1. Mutations on cp copies. Commit with trailer, push
origin HEAD:zstack/g3, hand back sha.
