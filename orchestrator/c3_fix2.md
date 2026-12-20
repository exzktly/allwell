# C3 round 3 (Opus REJECT of zstack/c3 babb6f032)

Work in /home/user/allwell/.claude/worktrees/c3r2 (branch c3r2, at babb6f032). Push: timeout 110 git push origin c3r2:zstack/c3 .
Rules: round_brief.md, c_common.md. ALLWELL_TEST_WORKERS=1, one pytest at a time (another heavy run shares the container).

1. BLOCKING. tests/_page_tour.py: _z_bar_keys() maps "Tracking/Traces" to the film's Z_BAR_KEY whenever tracking is
   built, so on the `stacks` and `cho` datasets the tour reaches Tracking/Traces (empty state, no film) and
   _plane_two's assertion (~:164) kills the case: `stacks-phone-upright` -> 4 errors, "AssertionError: Tracking/Traces:
   the Z bar is not on the page, so there is no plane to step to". Fix so the film's key applies only on tracked-volume
   (build the key per dataset, or skip Tracking/ pages when kind != "tracked-volume"). Re-run every-page with -k
   "stacks-desk or stacks-phone-upright" and one cho case if the archive is cached (else say so), plus the three
   tracked-volume cases that failed before.
2. Regression: tests/test_zstack_bar_phone.py::test_after_a_plane_is_pressed_the_page_asks_for_no_more_width_than_the_phone_has[Segmentation]
   fails on the branch ("Segmentation: the page's content asks for 513 px of the phone's 432 (QLabel)"), passes on pr-next;
   reverting only widgets/labeled_combo.py makes it pass. The fixture window is 533 px wide (held by the ControlBand's
   minimum) and the image QLabel now gets a 513 px minimum against 398 on base. Find out why the combo change moves the
   image label's minimum: if it is a real effect at phone width (a user's 432 px page), fix the app; if it is the fixture
   window being wider than the phone, make the fixture hold the window at phone width (do not loosen the check).
   Say which, with numbers. Then run the whole file and `scripts/test.sh --ui` with ALLWELL_TEST_WORKERS=1 if time
   allows (it is ~1,000 tests); at least the UI-lane files that use compact combos.
3. §7.8 gap: tests/test_zstack_volume_fits_the_page.py::test_a_volume_dataset_s_cutoff_table_fits_a_phone_viewport
   still passes if _arrange hides every cutoff edit in the stacked form. Assert, per channel, that each edit (or n/a
   cell) is visible and on its caption's row (same geometry().top() within a few px, to the right of the caption).
   Prove with that mutation.
4. Small: threshold_table_view.py:67-75 — hide() old caption copies before deleteLater(); and when going back to the
   desk form keep each cell's own hidden state (as widgets/form_grid.py:142 FormGrid._arrange does) instead of show()ing
   every cell. Cover the first with a test (visible label count right after a switch, without processing DeferredDelete).
Then the guard family as a set, ruff. Report per item with evidence and mutations.
