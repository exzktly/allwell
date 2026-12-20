# K8 round 3 (Opus REJECT of zstack/k8 17d696813)

Work on zstack/k8 from 17d696813 in your own worktree; first merge origin/zstack/pr-next (ce43fcc23 or later:
it changed tests/test_track_feature_removable.py's roster and skip rules, resolve by keeping both). Local
branch, push `git push origin <local>:zstack/k8` after every commit. Rules: scratchpad/round_brief.md.

1. BLOCKING. tests/test_track_feature_removable.py::test_a_test_that_stays_names_the_feature_only_where_the_roster_says_how_it_copes
   fails: tests/test_zstack_tracking_edit.py, tests/test_zstack_tracking_phone.py and tests/test_zstack_tracking_film.py
   import review.features.tracking at module scope with no importorskip. Add
   `pytest.importorskip("review.features.tracking", reason="the Tracking feature is not in this build")` (that
   exact reason) to each and give each a TESTS_THAT_NAME_THE_FEATURE row with its reason. Then run the whole
   file `scripts/test.sh tests/test_track_feature_removable.py -m ""` (about 7 min; it builds a copy of the tree
   without Tracking and runs every surviving test) and make it pass.
2. The faint ink #6F86A0 fails colour-blind distinctness: CIEDE2000 4.7 against track_division under
   deuteranopia (floor MIN_APART = 18 in tests/test_tracking_link_inks_are_colour_blind_safe.py), 12.4 against
   no_parent_no_daughter, 16.3 against linked; and it has no halo, so on mid-grey crops its contrast is ~1.05.
   Choose the off-plane mark by measurement: it must be >= MIN_APART from every link ink under every vision
   the existing test simulates, and readable on the crop (give it the same ink_dark halo the link inks use, or a
   dashed/dotted thin line in a passing ink — dash patterns already mean "projection footprint", so do not reuse
   that one). Add it to the colour-blind test's checks (so a later change cannot regress it), and fix the theme
   comment that calls it "quieter than every link ink". Report the measured CIEDE2000 table.
3. The faint-mark test does not check where the mark is: rolling the faint labels by 9 px still passes.
   Compare the faint pixels with the outline of footprint_labels(stack, nid) cropped at the frame's centre.
4. Shared defect (z_bar_view.add_phone_show): the item is hidden and then registered, and PhoneShell adapts a
   declared widget only on its first Show, so when a page is built after the switch to phone layout the Show
   item never gets its phone form (reviewer's experiment:
   /tmp/claude-0/-home-user-allwell/d14424ed-93a8-5454-9af6-eff5ec299f1a/scratchpad/exp/test_zz_exp_phone_show.py).
   Fix it in add_phone_show (e.g. apply(phone_layout.is_on()) once the item is in place), and replace the
   phone test's hand call to custom_apply with a real PhoneShell built before the page, no hand call. This also
   fixes Segmentation; run its phone tests too.
5. Replace the positional `faint` + `dashed` pair with one outline-style value (solid / dashed / faint) on
   Loaded and _paint; update the test spy.
6. Mutation 3b fails through a ValueError at `(op,) = _saved(ds)`; assert `len(_saved(ds)) == 1` with
   editor.message_text() as the message.
7. The projector shortfall note blames array shapes. Make the note say what is true — counting smFISH spots in a
   whole volume's edited cells is not done — reusing wording already in the code or ARCHITECTURE where it
   exists; list any new sentence verbatim in your report. Assert the note the page shows, not only
   plan.shortfalls.
8. Record in your report (for the tracker row) that occupancy is read from the edited stack's voxels, not the
   store's z range, and that the editor draws no faint mark.

Mutations: re-run round 1's set and one per item above. Tests: the tracking and zstack tracking files
(non-slow, a few at a time), the -m "" film/edit/phone/fits-a-phone files a file or two at a time, the
Segmentation phone tests, the link-ink colour-blind test, test_track_feature_removable.py whole, the guard
family as a set, test_guards_bite, ruff. ALLWELL_TEST_WORKERS=1, one pytest at a time, never a whole lane.
