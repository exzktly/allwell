# V9 round 4 (Opus REJECT of zstack/v9 e8bc5585e): finish the cutoff table

Work on branch zstack/v9 from e8bc5585e (pull origin first). The round-3 table refactor is right; two copies it missed and five gaps.

Must fix
1. review/features/saved_plots/collect.py:323-332 prints ThreshCountOn[...] and ThreshSpots3DOn[...] as two copied blocks beside the
   ThreshFracOn block (:318-322). Walk CUTOFF_BANKS (bank.values_attr, bank.label) once. And :109-110's build_gating_block call names
   thresh_count_on=/thresh_spots3d_on=, repeating review/persistence/cell_gating.py:52-64: share ONE builder used by both (or at least the
   same **{bank.values_attr: ... for bank in COUNT_CUTOFF_BANKS} spread).
2. review/features/scatter/_messages.py:66-68 hand-writes `== "smfish_spots3d"`: use count_bank_for_metric(count_metric_of_column(col)).label
   for the knob; put the quantity word ("spots"/"voxels") on the bank (a table field), not in a third roster.
3. _Docs/Markdowns/ARCHITECTURE.md:6884-6890 claims every site walks the table and a new cutoff is one row plus two registrations. After 1-2,
   state truthfully what a further cutoff still needs (CellGatingState field; build_gating_block keyword, gating_state.py:206-208 and :246;
   _COUNT_CELL_TEXT row, cell_gating/controller.py:1907; tab_view.py:137-140 registration) — or remove those steps by deriving them, and say so.

Should fix
4. Untested count-bank paths (mutations green): restore clear, recalc reload, apply-persisted load, and the dataset-load reset
   (load_controller._reset_gating_state, also green for spots3d at load_controller.py:339). Parametrize the new file's restore / recalc /
   apply tests over (COUNT_BANK, SPOTS3D_BANK) and add one test of the load reset for both banks. Run each mutation; report the AssertionError.
5. "skip spots3d outside a volume dataset" is written twice (cell_gating/controller.py:1898-1900 and :1960-1962). Make it one rule:
   bank.metric_key in VOLUME_ONLY_METRICS (metric_registry.py:236) or a bank attribute.
6. Cell Gating's voxel box (controller.py:1909) in a volume dataset still says "spot count": in a volume dataset use the Q109-approved
   tooltip text (ON_VOXELS_TIP) — see the user ruling below; 2-D datasets unchanged.
7. M10c fails with KeyError (saved["thresh_count_on"]): use .get() like the spots3d line so it fails with an AssertionError.

## User ruling (2026-12-14, Q111)
Item 6: reuse the Q109 text exactly (ON_VOXELS_TIP) for Cell Gating's voxel box in a whole-volume dataset; 2-D datasets keep today's tooltip.
Add a test asserting the exact tooltip in both cases.
