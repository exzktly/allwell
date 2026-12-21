# R32 round 2 (Opus REJECT of zstack/r32 3be441a3e)
Work on zstack/r32 in worktree /home/user/allwell/.claude/worktrees/r32. Commit; push with
`timeout 110 git push origin HEAD:zstack/r32`. Follow CLAUDE.md; ALLWELL_TEST_WORKERS=1; scripts/test.sh only.

F1. A saved-set Source that is gone after the load makes criteria_view._refresh_source_items fall back and call
apply_filters — an unasked Generate. load_controller order: cell_sets.load_from_data_dir -> hooks -> on_tab_change.
Reset the Source combo to Criteria with signals blocked on load; never generate on that fallback unless
state.generated. Test that exact sequence through the real load path.
F2. Add a test where a dataset load arrives mid page-compose; deleting loader.cancel() or the cb.gen bump must fail it
on an assertion (show the mutation).
F3 (user ruling Q185): a dataset load CLEARS the criteria rows (they described the old dataset). Remove the silent
retarget-to-first-property in cell_browser_sidebar_refresh (criteria_view.py ~412-423) for the load path; test that
"area >= 100" does not become "<first property> >= 100". Docs: ARCHITECTURE + README one sentence each.
Report: per finding, commit, tests run, mutations shown.
