# R18 follow-ups L6–L11 (the 3-D view window, merged in #1421)

Work in /home/user/allwell/.claude/worktrees/r18fub only. It is on branch claude/r18-followups-b, made from origin/main, which includes R18. Read CLAUDE.md §2 and §7, ARCHITECTURE.md's 3-D view section, and review/features/view_3d/. The findings and their context are in /tmp/claude-0/s/965629431244/scratchpad/r18rev6_report.md, lines 54–59.

Tests run only through `bash /tmp/claude-0/s/965629431244/scratchpad/gate.sh scripts/test.sh <files>`, with ALLWELL_TEST_WORKERS=1. A full-app file adds `-m ""`. The GL lane is `scripts/test.sh --gl`; the r18 notes describe the Xvfb setup. Never interrupt a lane. Delete each finished run's bt-* folder.

Decisions, already made:
- **L6.** A channel change keeps the angle the user turned to, as a Z-stretch change already does. Only opening a field, or a different field, resets the view.
- **L7.** The face-budget order centres on the cell that is focused when the picture is shown, not the one that was focused when the read started. Re-order at show time, or re-prepare when the focus changed during the read; pick the cheaper, and keep it off the UI thread if it is volume-sized.
- **L8.** The window follows a Stage change made after it opens, the same way it follows a channel change: re-read, and update its raw/flat lines. That matches the inspector card, which follows the page live (Q208).
- **L9.** When both the pixel size and the Z spacing are unknown, the scale line says both are unknown. Use the wording style of the existing lines.
- **L10.** The track viewer's 3-D button re-reads `view_3d.can_open` on a desk/phone switch, not only when the open button next updates.
- **L11.** Add `tests/test_view_3d_app.py`, a slow-lane full-app test. It builds the real app on a stacks dataset, presses Segmentation's 3-D view button, sees the window open (or say why, where there is no GL), focuses a cell elsewhere and sees the window select it, then closes. Mark it to skip cleanly without GL/vispy, as the other view_3d tests do. Make sure it runs in the slow lane on GitHub.

Done-checklist:
1. Each fix has a test that fails when the fix is mutated. Show the mutation and the failure.
2. The fixtures are ones where the right and wrong answers differ: two channels, a focus that changes mid-read, a Stage change.
3. No volume-sized work runs on the UI thread.
4. Run, as a set:
   - the guard family (test_optional_returns_declared, test_no_unbound_names, test_no_silent_except, test_safe_helpers_used_right, test_architecture_contracts, test_layering, test_guardrails, test_complexity_ratchet, test_monolith_budgets, test_stale_app_attrs, test_doc_version_sync, test_ctx_app_burndown, test_pixel_constants_only_move_down, test_deferred_imports);
   - the view_3d tests;
   - the GL lane;
   - the new app test, with -m "";
   - ruff check .
5. Run the branch's own fast lane once, with no file arguments, and let it finish.
6. Update ARCHITECTURE.md and the README for the behaviour changes.
7. List any new user-visible strings in your report.

Commit with the trailer:
Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>
Claude-Session: https://claude.ai/code/session_012qFvb5fYpGtEmFmfb11pUm
Push to origin claude/r18-followups-b. Do not open a PR. Report: the commits, per-item evidence, the mutations, the totals.

## Your scope (second worker)
Do **L10 and L11 only**. Another worker is doing L6–L9 in review/features/view_3d/ on a separate branch, so do not change the window's channel, Stage, ordering or scale-line code.

Your L11 app test asserts only behaviour that already exists on main:
- the window opens, or says why it cannot;
- it selects the focused cell;
- it closes.

Do not assert the L6 or L8 behaviour; that gets added once both branches merge. Run the guard family, the touched files, the new app test with -m "" and ruff. You do not need the whole fast lane: your change is the track viewer plus one test file.
