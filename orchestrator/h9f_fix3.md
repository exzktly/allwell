# H9f round 3 (review REJECT of d2d37c09a) — small
1. Home's _measured_on_row (review/features/home/collect.py ~:705) must pass all_page0 to measured_on_words, computed from ctx.state.dataset.well_paths through z_view._all_page0 as pipeline_info's tab_view does. Test: block {"handling":"max","planes_total":3,"page0_wells":["C01","C02"]} with wells C01,C02 reads 'Plane 1 (earlier version)' on BOTH Home and Pipeline info. Write in the docstring why the mixed case may differ (Home's R15 notice says it).
2. Pipeline info: pass execution (execution_options) too, so a block with no handling but z_handling in execution_options reads the same on both pages; test it.
3. Add a test through hc.run_parameters(ctx) with a data_dir holding an acquisition record with z_import: max_projection, asserting 'max projection at import (11 planes)' (the wiring of acquisition_record(ctx) into the receipt is untested today); prove by removing it.
4. Convert zbar_view.LOOSE_REASON to handling_phrase('max') and drop its exemption.
5. Add a test_z_rows case {"handling": None, "planes_total": 11} on Pipeline info's side reading 'Plane 1 (earlier version)'.
