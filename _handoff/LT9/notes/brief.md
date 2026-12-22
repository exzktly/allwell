# Brief for every implementing worker

You implement rows of `_Docs/Markdowns/LOCAL_TRACKING_TRACKER.md`. That file is the full specification. Read sections 1-5 completely, then your rows in section 6, then `CLAUDE.md` sections 2, 4, 5 and 7.6-7.8.

- Work, run and read only inside your own git worktree (your starting directory). First run `git log --oneline -1` and check that the tracker exists and the base named in your task is an ancestor of HEAD; if not, `git reset --hard <base>`.
- Commit there, one commit per row, tracker row updated in the same commit (state `done`, with the test names and the mutations you saw red). Do not push, open a pull request, or edit rows that are not yours. A backup loop saves your worktree.
- Commit messages: normal prose, then a blank line and the two lines
  `Co-Authored-By: Claude Opus 5.6 <noreply@anthropic.com>`
  `Claude-Session: https://claude.ai/code/session_012qFvb3cFa1xV7rENq2E3ij`
  No model names anywhere else in anything committed.
- Tests: only `ALLWELL_TEST_WORKERS=1 scripts/test.sh <files>`. The container is shared: do NOT run `scripts/test.sh` without file names, the coordinator runs that after merging (this replaces that one line of the tracker's section 4). Never set ALLWELL_TEST_GATE. Kill only processes you started, by pid. Never delete anything under /tmp/pytest-of-* or anyone else's temp folder.
- Before reporting: your new tests, every existing test file that covers or imports what you changed (grep for users), and the guard family as one set: tests/test_optional_returns_declared.py test_no_unbound_names test_no_silent_except test_safe_helpers_used_right test_architecture_contracts test_layering test_guardrails test_complexity_ratchet test_monolith_budgets test_stale_app_attrs test_doc_version_sync test_ctx_app_burndown, plus the guards named in the tracker's section 4, and `ruff check .`.
- Do every named mutation for real: make the edit, see the named test fail with an AssertionError for the stated reason, undo it. If a mutation stays green, the test is not finished.
- Ask what your new code can break besides the listed tests: two or more of whatever it loops over, nothing at all, a missing file, a path with a space. Every new branch has a test.
- Copy user-visible sentences exactly from section 5. If the specification is wrong or contradicts the code, measure it, do the smallest thing that keeps the settled decisions, and say so in your report and in the row.
- Do not spawn other agents.

Report: commits, files changed, each test with its mutation result, commands run with their totals, deviations from the specification, and anything you are unsure of.

Lessons from earlier rows: rows LT4 and LT5 are done. `util/foreign_python.py` has a temporary entry in `USED_ONLY_BY_THE_FEATURE_BUT_STAYS` (`tests/test_track_feature_removable.py`) that the row which first imports it from `pipeline/` (LT8) must remove. A new file in the remote manifest also goes into the literal roster in `tests/test_remote_runner.py`. Update the parts of ARCHITECTURE.md your row makes false, briefly; LT18 does the rest.
Speed: use `ALLWELL_TEST_WORKERS=2` (this replaces the 1 above) while at most two workers are active, and choose test files by who imports or drives what you changed, not by every grep match: an earlier worker's final set of 156 files took 22 minutes. The coordinator runs the wider selection after each merge.

More lessons: use `ALLWELL_TEST_WORKERS=1` again while a second worker and the coordinator's lanes are running (this replaces the 2 above); test runs share four slots and a run waits for one, which is normal. `tests/test_tracking_film_side_views_fit_a_phone.py` [duo] fails on origin/main as well: ignore it. Also run `tests/test_subprocess_text_decoding.py` if you start a process. Work only inside your own worktree.
