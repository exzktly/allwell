# H13 + R19 + R21 round 2 (review of zstack/h13 6ebb7cb14: H13 and R19 accepted with small fixes, R21 REJECTED)

First merge origin/claude/kind-hypatia-zqnzam into zstack/h13 (it merged cleanly for the reviewer).

1. R21 (the reject): widgets/control_band_form.py `_HintFit` only ever grows a caption. It sets the minimum height to
   heightForWidth(width), and QLabel's heightForWidth is floored at the label's own minimum, so it never comes back
   down. Measured: Cell Browser count label at 317 px goes 15 -> 30 px with the Z note and stays 30 px after the text
   becomes "Showing 2 / 2 cells"; a 40-word text pins it at 75 px. Fix: measure without the floor — the wrapped
   text's height from its font metrics at the label's contents width plus margins/indent (or temporarily drop the
   minimum under a re-entry guard before asking) — and keep the label's original minimum as the lower bound. Add a
   re-entry guard; change the minimum only when the value differs. Test: long text, then short text -> height drops to
   one line; and a wider label (phone turned sideways) -> fewer lines. Must fail on the current HEAD.
2. R21 test: tests/test_cell_browser_z_note_fits_a_phone.py's five widths are one width — the minimal shell never goes
   below 729 px, so the label is 317 px in every case (939 too). Host the band so the label's width really varies,
   assert label.width() differs per case (or equals the expected value), and include the narrowing/shrinking path of
   item 1. Fix the docstring/commit claim "at the widths of a phone and the unfolded Duo".
3. widgets/ knows nothing about the app: describe `_HintFit` generically (no "Cell Browser" in its docstring).
4. Delete what is now fixed:
   - tests/test_zstack_bar_phone.py: both R19 strict-xfail blocks (~lines 112-116 and 122-126, the
     `if phone_page.name == "smFISH": request.applymarker(...)` blocks); drop the now-unused `request` fixture. These
     currently fail as XPASS(strict) on the merged tree.
   - tests/test_every_page_renders.py: the R21 KNOWN entries (phone-duo-upright / -sideways x Cell Browser and its
     Controls sheet, check "text") and `_CELL_BROWSER_Z_NOTE`; the R19 "text"/width entries and `_SMFISH_STATUS_LINE`.
     The four ("stacks", "phone-sideways", <smFISH page>, "under least") entries record a HEIGHT overflow (506 vs 432)
     that wrapping may not cure — do not guess: settle the KNOWN set by running, at the end, with ALLWELL_TEST_WORKERS=1:
       scripts/test.sh tests/test_every_page_renders.py -m "" -k stacks
     (this one slow run is allowed for this row; test_the_known_findings_are_all_still_found fails on a stale entry
     either way). Leave R20's entries/_SEGMENTATION_BAR_HEIGHT exactly as on integration (R20 is a separate branch).
5. Report the H13 tracker note: only the tracker's R10 spec still names tests/test_zstack_tracking.py (history; the
   orchestrator updates the H13 row).
