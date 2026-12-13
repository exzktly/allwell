# H13 + R19 + R21 round 3 (re-review REJECT of zstack/h13 79d822271 — R21 still broken; cause found)

Merge origin/claude/kind-hypatia-zqnzam into zstack/h13 first. ALLWELL_TEST_WORKERS=1, scripts/test.sh only, no whole
lane, no git checkout/reset in mutation proofs. The reviewer's diagnosis script is
/tmp/claude-0/s/965629431244/scratchpad/h13r2_diag.py (runs the real app on the `stacks` dataset at phone-duo-sideways).

Cause, measured by the reviewer: ControlBand.setForm(True) (widgets/control_band.py ~580) does
`w = self._scope.takeAt(0).widget()` and drops the taken QWidgetItem without destroying it. Qt invalidates the size cache
only of the first layout item registered for a widget; the orphaned item stays registered, so the caption's item in the
sheet's captions layout never has its height-for-width cache invalidated (li.heightForWidth(433) stays 26 while the label
needs 78). The rows are then drawn over the note's 2nd and 3rd lines — the note is NOT readable, whatever the KNOWN
reason says.

1. widgets/control_band.py setForm(True): destroy each item taken from the scope flow layout
   (`taken = self._scope.takeAt(0); w = taken.widget(); shiboken6.delete(taken)`, `import shiboken6`). The stacked-actions
   path (~line 548, `self._scope.takeAt(i)` with the result dropped) leaks the same way: do the same there. Comment why
   (the leaked item stays the widget's registered layout item, so the next layout's item is never invalidated).
2. Delete `_HintFit._remeasure_above` (removing it leaves every test green; fix 1 makes it unnecessary) and correct the
   docstring sentence about the layouts above.
3. tests/test_cell_browser_z_note_fits_a_phone.py: after `_update_count`, assert the first visible sibling below the
   caption has `y >= label.y() + label.height()`, and `sec.height() >= sec.minimumSizeHint().height()`. These fail at all
   5 widths on the current code and pass with fix 1 — prove it by mutation (undo fix 1, report the AssertionError).
4. Remove the `_CELL_BROWSER_Z_NOTE_SHEET` KNOWN entry; settle it in ONE run:
   `ALLWELL_TEST_WORKERS=1 scripts/test.sh tests/test_every_page_renders.py -m "" -k stacks` (narrow the cases to the
   stacks dataset the way you did in round 2 if needed, and revert that narrowing before committing).
5. `_SMFISH_STATUS_LINE` (reason for the four kept ("stacks", "phone-sideways", smFISH…, "under least") entries) says the
   label is a one-line label that does not wrap, false since R19. Measure what holds the sideways page up (it needs 506 px
   of 432) and rewrite the reason to say what is true. If fix 1 also clears those four, remove them instead.
6. A test for giving the band back: setForm(True), set the long note, setForm(False); assert the label's minimum height
   is back to its original value and the filter is released. Prove it by dropping `f.release(), i.setMinimumHeight(m)`
   from the undo.
7. ARCHITECTURE.md: at about line 1007 ("…is a caption at the top of Data"), say captions wrap and follow their wrapped
   height (_HintFit), and the rule from fix 1 (an item taken out of a layout is destroyed). At about line 28373 update the
   KNOWN sentence naming the R19/R21 findings to match what 4 and 5 settle.

Run the band tests (tests/test_control_band*.py, test_cell_browser_z_note_fits_a_phone, test_stats_pickers_hide_with_their_captions,
test_band_notes_span_the_band, test_zstack_bar_phone, test_smfish_status_line_fits_a_phone, test_phone_fit,
test_phone_sheet_rebuilds_spec_controls) and the guard family; ruff. Commit, push zstack/h13, hand back with the commit
id, the mutations' failure messages, the render run's result and counts.
