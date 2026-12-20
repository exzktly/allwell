# Order-dependent failure: test_analyze_phone_view.py::test_progress_on_a_short_screen_fits_the_page_without_scrolling

Work ONLY in /home/user/allwell/.claude/worktrees/orderfix (branch orderfix from origin/zstack/pr-next b22da08cc).
Push: timeout 110 git push origin orderfix:zstack/orderfix . Rules: round_brief.md. ALLWELL_TEST_WORKERS=1 or 0.

Facts: it passes alone (3/3, ~1 s) and with its own file (19 passed). It FAILED in every full local fast lane
since 2026-12-14 (results files /tmp/allwell-test-reports/fast-{15ff9ad63,7affc1b64,417cd68b5,dceea2dfa,b22da08cc}-*.results;
read them, never delete them). Failure: "AssertionError: the Progress page shows a scroll bar though it fits"
(tests/test_analyze_phone_view.py:185). It is in tests/_lanes.py UI_LANE_FILES, so CI never runs it.
The lane runs -n auto --dist loadfile: a worker runs whole files in turn, so a file run EARLIER in the same worker
leaves state (application stylesheet, font, a global setting, a cached size, phone-layout flag, QSettings,
app_settings, a module-level cache) that changes the Progress page's layout.

Task:
1. Find the poisoning file. The .results files list tests in finish order with no worker id; the .collected file
   and the JUnit XML (/tmp/allwell-test-reports/fast-last.xml may hold the last run) can help. Practical method:
   bisect by running `ALLWELL_TEST_WORKERS=0 scripts/test.sh <candidate files...> tests/test_analyze_phone_view.py
   -p no:randomly` in that order (files run in the order given with workers=0), halving the candidate list each time.
   Start from the UI_LANE_FILES and files that touch QApplication stylesheet / fonts / phone layout / app settings.
2. Find the leaked state and decide: is it the earlier test failing to restore something (fix that test or the
   shared fixture) or the app keeping global state it should not (fix the app)? Fix the cause, not this test.
   Do not add a sleep, a retry, or loosen the assertion.
3. Check whether it reproduces on origin/main too (git worktree add --detach <scratch> origin/main; same command)
   and say so.
4. Prove: the poisoning order now passes; revert the fix and it fails again.
Then run the touched files + guard family as a set + ruff. Report: the poisoning file, the leaked state,
pre-existing or ours, the fix, the proof.
