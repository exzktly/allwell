# R11 round 2 fixes (review REJECT of zstack/r11 c2ee65fbe)

First merge origin/claude/kind-hypatia-zqnzam (3701b0264). P13 landed there: recorded plane indices are now the
ACQUISITION's; the decode door maps them to file pages only when the read carries
ZRead(..., acquisition=True, kept=<z_plane_indices_kept>) (see review/data/zip_members._page_finder and
frame_load.read_for_field). Then:

1. Every `measured` read in image_compute.tile_read (phase on the located plane, fluorescence, max/mean plane_indices)
   must set acquisition=True and kept=the dataset's z_plane_indices_kept (NanowellData.acquisition holds it),
   except page 0 and page0_wells. Test on a Subset-cut fixture where page index and acquisition index give
   different pixel values (wrong code must read a different value).
2. Tests that bite (reviewer mutated collect.py z_block={} and TileStore(source) without data= and all 10 passed):
   - one test through the real load_nanowell_data with a `z` block in pipeline_info.json, asserting z_block and the
     sentence;
   - the page's Full-resolution layer (controller TileStore(source, data=st.data)) and Image Table MONTAGE frame
     (table_frame_compute TileStore(source, data=data)) on stack tiles whose located plane is NOT 0, asserting the
     pixels. Consider making TileStore's missing-data default explicit rather than silent page 0.
3. nanowell_z_sentence: build the measured clause from R13's measured_on_sentence / pipeline_info_z_rows (pass
   data.acquisition) so it agrees word for word with Pipeline info and the plot line (subset "planes 3, 5, 7, 9 of
   11", best focus with count, "whole volume (3-D)", "plane 6 of 11" on a cut dataset); use LOCATED_ON_WORDS, not a
   copy.
4. page0_wells: the sentence must cover them (take the well, or add "; N wells on plane 1 (earlier version)" as
   tiles_note does), and a block with handling None and page0_wells must not return "" (match tiles_note).
5. A volume handling's NotImplementedError and a malformed block's ValueError from resolve must not escape
   _owner_tile / TileStore.load: catch them and show a stated refusal sentence (as R1's other surfaces do).
6. Check, and fix with a test if real: on a cut dataset where every kept plane was used, _planes_used returns
   "all 7 of 11" and measured_on_sentence's startswith("all") branch prints "(11 planes)" though 7 were measured.
   It should read "(7 of 11 planes)" or similar consistent with Pipeline info.

ALLWELL_TEST_WORKERS=1, touched tests + guard family + test_zstack_plot_note.py + test_zstack_pipeline_info.py.
Commit on zstack/r11, push it (git push origin zstack/r11), hand back.
