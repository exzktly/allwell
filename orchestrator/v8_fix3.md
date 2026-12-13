# V8 round 3 (review: ACCEPT WITH SMALL FIXES of zstack/v8 8658d4d3e)
Work on zstack/v8 (fetch; commit on top; push). Do not edit the tracker.
1. review/domain/qc_params.py restamp_size_unit (~283, ~288, ~296-297): the panel rebuilds bounds from box text
   formatted with :g (6 significant digits; controls.fmt, size_class_view._fmt), so 1234567 comes back 1234570 and is
   taken as a committed edit. Add _text(v) = None if v is None else f"{v:g}" and compare via it at all three sites. For
   every bound neither committed nor cleared, keep current's exact value (no silent rounding of untouched bounds).
   Tests, driven through the real panel: stale px gate min=40 max=1234567 on a volume table, edit only min_solidity to
   0.5 -> bounds and unit unchanged (40, 1234567 exact, px), no "Cleared" status. Stale px rule
   ("small","","1234567"),("big","300","") rename only class 1's label -> rule unchanged, unit px, 1234567 exact.
   Break-it: revert the comparison -> each test fails.
2. tests/test_zstack_volume_columns.py ~307: add
   assert "debris gate" not in _status(px_rule, QCParams(enabled=True, min_area=150.0, max_area=900.0, size_unit="µm³"), "µm³")
   Break-it: remove `and rule.unit_text == unit` from gated (size_class_view.py ~192) -> it fails.
3. review/features/qc/size_class_view.py refresh (~233; status_text ~183-190): when the rule is stale, the status is
   f"{size_unit_reason(rule.unit_text)} They class no cell until a bound is typed in {unit} or cleared." and nothing
   of status_text's classification or Population sentences. Use the dataset's display unit (µm³ / voxels) for {unit}.
   Test the exact sentence for a px rule with population=1 on a volume table.
Run test_zstack_volume_columns, the QC / size-class / population files, test_focus_gate, the guard family, ruff;
ALLWELL_TEST_WORKERS=1. Ignore test_size_class_outlines' 2 known stub failures (fixed on integration).
