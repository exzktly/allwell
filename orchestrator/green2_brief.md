# Fast-lane green round 2 (zstack/pr-next at d737d4316; lane ran at dceea2dfa)

Work ONLY in /home/user/allwell/.claude/worktrees/green2 (branch green2, from origin/zstack/pr-next).
Push with: timeout 110 git push origin green2:zstack/green2 . Commit as you go. Follow round_brief.md rules
(ALLWELL_TEST_WORKERS=1, one pytest at a time, scripts/test.sh only, never a whole lane, no pip installs,
ratchets only move down, never loosen a guard or an assertion to make it pass).

The full fast lane at dceea2dfa ended 7 failed, 17,014 passed, then hung at 99% (stopped by SIGINT).
For EACH item: run it alone (scripts/test.sh <file>), then in a worktree of origin/main
(git worktree add --detach <scratch> origin/main) to decide pre-existing vs ours. Fix ours.
For pre-existing ones, fix them too if the fix is small and clearly right; otherwise report with evidence.

1. tests/test_the_fast_lane_stays_fast.py::test_a_nanowell_test_file_joins_a_nanowell_roster
   tests/test_nanowell_array_short_canvas.py (N16) is in no roster in tests/_lanes.py. Add it to the right
   roster with its reason/cost, as the neighbouring entries do (it builds a renderer; decide which lane).
2. tests/test_segmenter_call_sites_pass_their_options.py::test_every_place_the_pipeline_builds_the_count_s_segmenter_passes_its_options
   pipeline/nanowell_measure.py ~line 1057 builds the segmenter without **settings.segmenter_options().
   Pass the options (do not exempt it unless there is a written, true reason; if exempting, ask in report).
   Add or extend a test proving the options reach that call (mutation: remove them -> fails).
3. tests/test_zstack_tracking_phone.py::test_the_controls_sheet_offers_show_for_the_film_and_choosing_max_draws_footprints[upright|sideways]
   Likely broken by commit dceea2dfa (form_registry.register(..., adapt_on_register=True) / PhoneShell._on_declared).
   Find the cause, fix the code (not the test) unless the test asserts something no longer true by design.
4. tests/test_zstack_bar_phone.py::test_on_a_phone_the_chevrons_are_a_thumb_and_the_slider_has_its_own_full_width_row (error)
5. tests/test_analyze_phone_view.py::test_progress_on_a_short_screen_fits_the_page_without_scrolling
6. tests/test_a_review_load_says_who_asked.py::test_a_deferred_load_names_who_asked_when_it_was_asked (error)
7. The HANG: unsettled files after SIGINT were test_a_review_load_says_who_asked, test_analyze_phone_view,
   test_automation_tabs_draw_no_base_line, test_band_notes_span_the_band, test_extracted_module_names,
   test_segmenter_call_sites_pass_their_options, test_the_fast_lane_stays_fast, test_well_color_consistency,
   test_zstack_bar_phone, test_zstack_tracking_phone. Run each alone with a timeout (timeout 900); find which
   never returns and why (modal dialog, thread join, event loop). Fix the cause.

After all: run every file above plus the guard family as a set (CLAUDE.md §2) and ruff check . ; all green.
Report per item: cause, pre-existing or ours (with the base-run evidence), fix commit, test result, and the
mutation that proves each new/changed test bites.
