# Order-dependent fast-lane failures, round 2 (all pre-existing as far as known)

Work ONLY in /home/user/allwell/.claude/worktrees/order2 (branch order2 from origin/zstack/pr-next 44b04b222).
Push: timeout 110 git push origin order2:zstack/order2 . Rules: round_brief.md. ALLWELL_TEST_WORKERS=0 (files run
serially in the order given), one pytest at a time; never bare scripts/test.sh; never delete /tmp/allwell-test-reports.
Read how the first one was found and fixed: commit c37c37208 (tests/test_phone_layout.py leaked the application style
sheet; its autouse fixture now restores it) and /tmp/claude-0/s/965629431244/scratchpad/orderfix_brief.md.

Each passes alone and fails after some earlier file in the same process:
1. tests/test_analyze_phone_view.py::test_progress_on_a_short_screen_fits_the_page_without_scrolling — failed AGAIN in
   two runs after c37c37208: the lane run fast-eb0303529-20261220T105426Z.results and a serial chunk (lane order files
   0-129 or so; the H19 worker's per-file chunks — scratch notes in /tmp/claude-0/h19scr/ may list the order). So a second
   file leaks state (style sheet, font, touch scale, phone flag, app settings...). Note H17: under the full theme.qss()
   sheet this page needs 541 px and the test is 520 px, so any file that leaves theme.qss() applied breaks it.
2. tests/test_guards_bite.py::test_clipped_text_reads_a_rich_text_label_s_entities_as_the_characters_it_draws
3. tests/test_home_empty_state.py::test_the_x_is_hidden_until_the_pointer_is_on_the_row
   (2 and 3 failed in a serial run of the fast lane's files 330-546 in lane order, on this branch and on c2cef9e30.)
For each: find the poisoning file by bisection (candidate files then the target, in order), find the leaked state, fix it
where it leaks (the earlier test's fixture, a shared conftest fixture, or the app's global state), never by loosening the
target. If several files leak the same state (e.g. the app style sheet), prefer ONE shared fix (an autouse fixture in
tests/conftest.py that restores qapp.styleSheet() / font / palette after each test, if cheap: measure its cost per test
and say it; CLAUDE.md §2 lists rules for autouse fixtures — no numbered temp dirs) over N per-file fixes, and say so.
Check origin/main for each (scratch worktree) to say pre-existing or ours. Prove: poisoning order fails before, passes after.
Run the touched files + guard family as a set + ruff. Report per item: poisoning file, leaked state, fix, proof, cost.
