# Three orphaned fixes: on zstack/pr-next already (in another form), or port them

Work on a new branch fix/orphans from origin/zstack/pr-next (6bae764fd or later), in your own worktree; push after each commit.
Each fix below is one commit on an old branch whose history no longer shares ancestry with main (the repo was rewritten),
so `git cherry-pick` will not apply cleanly; the code it touched has since moved (e.g. review/core/phone_panel_sheet.py is
gone; phone sheets now live in ui/phone_shell.py and the inspector). For EACH commit:
1. Read the commit (`git show <sha>`) and its test, and state the user-visible defect it fixed.
2. Decide on origin/zstack/pr-next whether that defect still exists, BY RUNNING: adapt the commit's own test (or write the
   equivalent) against today's code and run it. Read CLAUDE.md §7.3/§7.7: the test must assert the defect's value.
3. If it passes on pr-next: the defect is already fixed. Record how (which commit/module fixed it, via git log -S / -G) and
   do NOT add code; you may add the test if no existing test covers the behaviour (say which).
4. If it fails: port the fix to today's code, keep the test, prove it red without the fix, update ARCHITECTURE/README if the
   original did.

The commits:
- baf1f1150 (origin/claude/gracious-edison-uhy2wj) "Nanowells: the occupancy key's title stays inside a narrow figure"
  (review/features/nanowell/renderer.py, tests/test_nanowell_key_title_fits.py, tests/_lanes.py UI roster).
- 5ea8a1916 (same branch) "Phone: Subset's Edit… closes the Controls sheet in the real app".
- 3b101cbc9 (origin/claude/scatter-timepoints-own-row) "Scatter: start the Timepoints button on the line below the axis
  controls" (widgets/flow_layout.py BREAK_BEFORE, widgets/control_band.py new_line, scatter tab views).

Rules: CLAUDE.md; tests only via scripts/test.sh with ALLWELL_TEST_WORKERS=1, one pytest process at a time, never a whole
lane; UI-measuring tests in CI's font too if they measure text (CLAUDE.md §2 font notes); guard family as a set + ruff at the
end. Never `git checkout --` over uncommitted work. Commit trailer:
Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>
Claude-Session: https://claude.ai/code/session_012qFvb5fYpGtEmFmfb11pUm
Report per commit: defect, verdict (already fixed — by what / ported), the test and its red run, files changed, new strings.
