# V6 round 3 (Opus REJECT of zstack/v6 d662a8a92)
Work on zstack/v6 from d662a8a92 (merge origin/zstack/pr-next first).
Must fix
1. The gap note (Q113) on the Cell Browser tile is untested on the path the app uses: removing "z_note" from cell_ready.emit
   (cell_browser/worker.py:257) or dropping payload.get("z_note") in controller.on_cell_ready (:236) leaves everything green. On the
   _gap_world fixture, drive CellImageLoader.load_page, hand each cell_ready payload to on_cell_ready, assert the built tile's toolTip()
   contains "This cell has no pixels on its centre plane; outline not drawn." Run both mutations.
Should fix
2. No test pins the crop box to the centre-plane slice: `sl_y, sl_x = footprint[cell - 1][1:]` (cell_crop.py:164) stays green because the
   SHAPED cell is widest on its centre plane. Add a cell whose off-centre planes reach beyond its centre-plane slice; mutation must fail.
3. Memory: _build_sites copies a centre-plane label crop for EVERY cell of every field a page touches (measured: 1,500 cells → 21 MiB/field,
   0.95 s; a metric-sorted 50-tile page spanning 50 fields ≈ 1 GiB). Keep (plane, box, centred, shape) for every cell; copy mask_crop only for
   the nucleus ids the page / popup asks for (the loader knows its descriptors). Test that a page asks crops only for its own cells
   (count copies), and measure the 1,500-cell case again (script: scratchpad/v6tools/mem.py); report the numbers.
4. renderer.py:814 (_why_undecodable) and :831 (_decode_frame) still show str(ZReadError) with the "(read: ZRead(...))" repr tail on the
   Segmentation status line. Use exc.sentence (getattr for MissingCodecError, which has none). tests/test_zstack_segmentation.py:1081-1087
   asserts the tail passes through — it asserts the bug (CLAUDE.md §6): change it to expect the sentence without the tail and say so in the
   commit message.
5. Test quality: assert the exact sentence in test_a_plane_the_run_did_not_measure_is_a_sentence_without_the_reads_repr (not a property);
   drop the dead `assert cache == {}` in the store-bound test; worker._CROP_PAD_PX = 18 duplicates cell_crop.CELL_PAD_PX = 18 — use one.
