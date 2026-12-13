# V8 round 2 (review: ACCEPT WITH SMALL FIXES of zstack/v8 6a2461329, base zstack/v3 4593a44bc)
Work on zstack/v8 (fetch; commit on top; push). Orchestrator ruling on departure (2): a bound set in pixels on a volume
dataset stays EDITABLE, shown with the reason sentence (tooltip + status line) and judging nothing until the user types a
value (stamped with the table's unit) or clears it.
1. Un-grey the stale min/max area boxes (review/features/qc/controls.py:263 `disabled=lambda s: s.bound_reason(name)`) and
   the size-class boxes (size_class_view.py:562 `box.setEnabled(not stale)`); show the reason in the tooltip and the
   status line instead. Rewrite test_a_pixel_bound_on_a_volume_dataset_is_disabled_with_its_reason to assert: enabled,
   reason shown, judges nothing, typing a value or clearing it stamps the table's unit. Update README "its box is greyed".
2. qc_params.with_size_unit: re-stamp a rule only when a BOUND changed, never on a label-only edit (repro: rule
   ("a",1,2),("b",3,4) px, rename "a" → "T cells", with_size_unit(cur,"µm³") must keep unit px). When a stamp changes the
   unit, clear every untouched bound still in the old unit (and say so in the status line) — one unit per gate/rule, never
   a mixed pair (repro: stale px min=40, max=5000, clear min → must not give (None, 5000, "µm³")). Stamp on commit of a size
   box so retyping the same value counts. Test: editing solidity leaves a stale size bound stale (kills "always re-stamp").
3. review/core/population_band.py:57: range_text(rule.unit_text); remove range_text's unit="px" default so a missed
   caller fails loudly; fix every caller.
4. A stale rule (other unit) with a Population chosen: population_rule()/_chosen treat it like an incomplete rule (not
   applied), and the footer says why ("set in pixels"); test the plot footer.
5. review/features/nanowell/size_class_compute.well_counts: return None when rule.unit_text != size_unit(column) (it
   reaches a visible reason already); fix the docstring at ~96 (says AREA_COLS). Report the line to add to tracker row N10:
   nanowell.collect.CELL_AREA_COLUMNS must become SIZE_COLS there.
6. size_class_view.status_text: call clipped_by_gate only when the gate bounds apply in the dataset's unit and the rule's
   unit matches; use or remove the unused unit parameter; unit-neutral wording for "area ranges" (166-167) and the
   mixed-pixel-size sentence (196-198) when the unit is not px.
7. Duplication: collapse size_classes.volume_diameter_text into diameter_text with one formatter taking the diameter
   function.
8. ARCHITECTURE.md:14952: `qc.controller.dataset_size_unit` → `review.domain.qc_params.dataset_size_unit`; describe the
   editable stale-bound behaviour.
9. Tests that kill: population_input_columns reverted to AREA_COLS (population_gate.py:78) and qc_input_columns reverted to
   AREA_COLS (qc/controller.py:44) — e.g. a narrowed volume read gated and classified end to end.
Run test_zstack_volume_columns.py, the QC/size-class/population/nanowell size-class files, --ui for the QC files, the
guard family, ruff; ALLWELL_TEST_WORKERS=1. Break-it for 1, 2, 4, 5, 9.
