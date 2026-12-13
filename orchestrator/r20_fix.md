# R20 round 2 (review: ACCEPT WITH SMALL FIXES of zstack/r20 839be23d3)
1. tests/test_zstack_bar_phone.py (~176): the row-sharing check `slider.top() < back_button.bottom()` passes on the OLD
   widget (Qt squeezes the second row up to y=54 < 60). Check the grid row instead
   (sc._grid.getItemPosition(sc._grid.indexOf(sc.slider))[0] == 0) or that the slider's vertical centre lies in the
   chevron's span; confirm it fails ALONE with the old widgets/step_scrubber.py.
2. Stale prose: review/core/z_bar_view.py ~30 (module docstring) and ~495 (_apply_phone) still say the slider moves to a
   full-width row of its own on a phone; it now does so only when the bar is narrower than one row needs.
3. _one_row_fits reads readout.minimumWidth() (changed by set_position(..., widest=)) and the chevrons' size hint (touch
   scaling), neither of which triggers a resize: re-run the one-row check at the end of set_position and set_stacked
   (cheap; only re-arrange when the answer changes). Test: a scrubber just past the threshold whose plane count grows to
   1000 re-arranges.
4. Optional: the R19 KNOWN reason text in tests/test_every_page_renders.py quotes "506 px of height" for the sideways
   phone; it is now 453. Leave the entries themselves (H13 handles R19's).
