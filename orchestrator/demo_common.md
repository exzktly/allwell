## Common rules (every Sample datasets worker)
- Read CLAUDE.md first, then the tracker `_Docs/Markdowns/DEMO_DATA_TRACKER.md` (rulings S1–S6, your rows, and design
  sections A and B, which are the spec). Work, run and read ONLY inside your own worktree. Commit on your branch; push it
  (`git push -u origin <your branch>`); no PR.
- Tests only through `scripts/test.sh`, with `ALLWELL_TEST_WORKERS=1` (other workers share the container). Never `pytest`
  bare, never `pgrep -f`/`pkill -f`, never delete under /tmp/pytest-of-*, never interrupt a lane you started.
- Update your tracker rows to `done` (with evidence) in the same commit as the work; ARCHITECTURE.md for structure,
  README_WellViewer.md for anything a user sees.
- Done-checklist before you report:
  1. every new branch of the code has a test, shown failing when that branch is mutated (list each mutation and the test
     that caught it);
  2. fixtures where right and wrong answers differ (CLAUDE.md §7.8) — two or more of what the code loops over, a missing
     value, a cancelled/failed case — never only the happy path;
  3. nothing slow (network, hashing, rendering, conversion) on the UI thread; no network in any fast-lane test (fake it);
  4. the guard family as a set + your files + `ruff check .`, then `scripts/test.sh` with no file arguments (the branch's
     own fast-lane selection, which includes the whole-tree guards) — report its counts and the commit it ran at;
  5. list every new user-visible string in your report (wording is pre-approved, S6).
- Report: commits, tests and counts, mutations, strings, anything left undone and why. Under 400 words.
