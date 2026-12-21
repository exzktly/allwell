# R32 round 3 (Opus REJECT of zstack/r32 1cf7401fb). Work on zstack/r32 (worktree .claude/worktrees/r32);
push `timeout 110 git push origin HEAD:zstack/r32`. CLAUDE.md rules; ALLWELL_TEST_WORKERS=1; scripts/test.sh only.
1. Test the Source reset on load (criteria_view.py:262): Source = "gates" (Scatter gates, which never falls back), fire the
   on_dataset_loaded hooks, cell_browser_sidebar_refresh -> currentData()=="criteria". Show the mutation (reset line -> pass) fails it.
2. Test the fallback's re-collect branch (criteria_view.py:243-245): choose a saved set, Generate, delete the set
   (cell_sets remove + _refresh) -> exactly one re-collect and Source == criteria. Show `if False:` fails it.
3. User ruling Q187: a criteria row whose column no longer exists (ratio deleted/renamed in Ratios editor, a well selection
   lacking the column, any path) is REMOVED and the page says, verbatim:
   "Criterion on <column label> removed: that column no longer exists."
   (<column label> = the label the row displayed, e.g. "ratio:R"). Never retarget to index 0. Fix in
   cell_browser_sidebar_refresh (criteria_view.py:441-458). Tests: ratio deleted via set_ratio_metrics(ctx, []) then
   _activate_cell_browser -> row gone, sentence shown, read_criteria has no such criterion; mutation back to retarget fails.
   Where the sentence shows: the same status/notice line the Cell Browser already uses for messages (find it; report which).
4. Reword docstrings criteria_view.py:43-44 and :213-215 (re-collects only when a gallery was generated).
5. Docs: ARCHITECTURE + README sentence for item 3.
Report per item: commit, tests, mutation shown.
