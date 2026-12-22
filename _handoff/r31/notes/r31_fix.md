# R31 round 2 (user rulings 2026-12-20). Worktree /home/user/allwell/.claude/worktrees/r31, branch zstack/r31 (head b0e01f962).
Push `timeout 110 git push origin HEAD:zstack/r31`. ALLWELL_TEST_WORKERS=1, scripts/test.sh only.
First: merge origin/zstack/stage3 (7f9ff1a0b: R17a's literal font sizes; 1a8bc830c: deferred imports). Then:
- Q197: one brightness window per strip (as built) replaces the brief's per-square rule; update the brief's wording in docs.
- Q198 (a): on the flat-field Stage, apply the flat field per plane exactly as side views do (review_image.collect.flatfield_for_strips
  / review.domain.side_views.flatfielded), on the loader thread; test with planes that differ and a field that varies; mutation.
- Q198 (b): a channel missing some planes says so on the count line, verbatim "<channel> has no image on planes 3, 7." (plane list by
  util.z_words.plane_list); test + mutation. Never black squares without a word.
- Q198 (c): keep the control hidden on a 2-D dataset (as built).
- Q199: tile wording approved as written (tooltips, control tooltip, count-line mode note, shared stretch lines).
- channel_stack duplicates the lookup half of load_frame_array: extract one shared helper used by both.
- tests/test_hardcoded_tokens.py must pass after the stage3 merge.
- Run scripts/test.sh --ui with a 25-minute timeout (timeout 1500); report the verdict. Run the strip header width check in the CI font
  (CLAUDE.md §2: FONTCONFIG_FILE without 56-prefer-inter.conf and 51-local.conf), or write the test to measure in whatever font it runs.
§6.2 checklist; guard family + test_deferred_imports + test_monolith_budgets + test_hardcoded_tokens + your files + ruff. Report commits, tests, mutations.
