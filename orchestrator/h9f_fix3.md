# H9f round 3 (review REJECT of d2d37c09a) — small
1. Home's _measured_on_row (review/features/home/collect.py ~:705) must pass all_page0 to measured_on_words, computed from ctx.state.dataset.well_paths through z_view._all_page0 as pipeline_info's tab_view does. Test: block {"handling":"max","planes_total":3,"page0_wells":["C01","C02"]} with wells C01,C02 reads 'Plane 1 (earlier version)' on BOTH Home and Pipeline info. Write in the docstring why the mixed case may differ (Home's R15 notice says it).
2. Pipeline info: pass execution (execution_options) too, so a block with no handling but z_handling in execution_options reads the same on both pages; test it.
3. Add a test through hc.run_parameters(ctx) with a data_dir holding an acquisition record with z_import: max_projection, asserting 'max projection at import (11 planes)' (the wiring of acquisition_record(ctx) into the receipt is untested today); prove by removing it.
4. Convert zbar_view.LOOSE_REASON to handling_phrase('max') and drop its exemption.
5. Add a test_z_rows case {"handling": None, "planes_total": 11} on Pipeline info's side reading 'Plane 1 (earlier version)'.
User rulings to apply in this same round (tracker §8a):
6. Q95 (A15): one plane-list rule via util.z_words.plane_list: consecutive runs as 'to', gaps as commas ('planes 3 to 5, 7, 9'); a list longer than 6 items is cut with '… (11 planes)'. Convert pipeline.zstack.numbers_text, datasets/subset/apply_raw.zstack_planes, review/domain/z_view._subset_text (no en-dash), explode_common.kept_planes_note, analyze planes_readout (_READOUT_LIST_MAX), review/data/zip_members._held_page — all to plane_list; update tests; extend the word guard to flag a hand-joined plane list if decidable.
7. Q96 (A14): the plane-1 (earlier version) count is wells with results everywhere: tiles_note and nanowell_z_sentence count like mixed_clause. One counting helper beside page0_clause.
8. Q97 (A24): PLANES_DIFFER and planes_differ_note become one sentence (the refusal = the note + what to do).
9. Q98 (A16): Validate _plane_count -> '11 Z-planes' (planes_phrase); depth_difference -> 'dataset 2 has 9 Z-planes.' (update the tests that pin it); analyze z_stack_section._UNOFFERED -> 'Whole volume (3-D)' via HANDLING_WORDS.
Update README_WellViewer.md wherever it quotes any of these.
