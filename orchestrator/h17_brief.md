# H17 + H18 (tracker _Docs/Markdowns/Z_STACK_TRACKER.md rows H17, H18; both pre-existing on main)

Work ONLY in /home/user/allwell/.claude/worktrees/h17 (branch h17 from origin/zstack/pr-next c2cef9e30).
Push: timeout 110 git push origin h17:zstack/h17 . Rules: round_brief.md. ALLWELL_TEST_WORKERS=0 or 1.

H17. Under the real application style sheet (ui.theme.qss(), which the app always applies), Analyze's Progress
page at 390 x 520 shows a vertical scroll bar though the content should fit (see
tests/test_analyze_phone_view.py::test_progress_on_a_short_screen_fits_the_page_without_scrolling and its docstring:
a reported phone defect). The test passes only because it runs under a bare sheet.
 1. Reproduce: run that test's setup with qapp.setStyleSheet(theme.qss()) applied (a new test variant). Measure
    what the sheet adds (padding/margins/fonts on which widgets) and why the column then needs more than 520 px.
 2. Decide: real defect (the app scrolls where it should fit) -> fix the layout (ui/ theme rule or analyze/phone_view
    sizing), keeping the plate-shrink design; or the test's 390x520 is below what fits under the sheet by design ->
    report the numbers and DO NOT change the test (I will ask the user).
 3. The test(s) for this should run under the real sheet (restore the previous sheet afterwards — see the
    fixture tests/test_phone_layout.py got in c37c37208).
H18. tests/test_datasets_dashboard_outcomes.py::test_every_dashboard_paints_the_same_terminal_states[concatenate]
failed when run after other files (seen with test_datasets_dashboard_outcomes.py then test_analyze_phone_view.py).
Reproduce (alone, then in combinations / the UI lane order), find the leaked state, fix the cause (the leaking test's
fixture or the app's global state), not by loosening the test.
For each: say pre-existing or ours (check origin/main in a scratch worktree), prove with a mutation/revert, run the
touched files + guard family as a set + ruff. Any new user-visible wording: quote it as needing approval.
