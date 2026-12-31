## Rules for this row (read all of them)

- **Work, run and read only inside your own worktree** (given above). Never cd to /home/user/allwell or another worktree.
- Read first: `CLAUDE.md` in your worktree (all of §2, §6.2, §7.5 to §7.8), and the tracker
  `_Docs/Markdowns/AGENT_COVERAGE_GUARDS_TRACKER.md` — sections 2, 3, "Rules for every row" in 4, your row's section in
  4, and 6. (H1's worktree is based on main and has no tracker: read it at
  /home/user/allwell/_Docs/Markdowns/AGENT_COVERAGE_GUARDS_TRACKER.md — that one file only, read-only.) The tracker is
  the specification; do what it says.
- Tests only through `scripts/test.sh` (never bare pytest), except the one agent-environment command the tracker names.
  Never set ALLWELL_TEST_WORKERS or ALLWELL_TEST_GATE. Never delete anything under /tmp/pytest-of-*.
- Never run `scripts/preflight.sh`'s whole lane or `ALLWELL_FULL_LANE=1`. Run your branch's own selection:
  `scripts/test.sh` with no file arguments, once, after your last commit.
- Do not touch `version.py`. Docs describe what is true now, no version literals, no "new in".
- Commit in coherent commits (message in full prose, ending with the two attribution lines below), and push only your
  own branch: `git push -u origin <your branch>`. Do not open a pull request. Update your own row's line of the
  tracker table (state and evidence) in the same commit as the code that finishes it; edit no other row's line.
  (H1: no tracker on your branch; put the evidence in your report instead.)
- Commit message attribution lines, last in every message:
  Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>
  Claude-Session: https://claude.ai/code/session_012qFvb5trWLgR8TXnxCWvqE

## Done-checklist, before you report (CLAUDE.md §6.2 #1)

1. Every new branch of code has a test that fails when it is broken. Run `python scripts/diff_mutants.py` on the
   committed row and paste its last line; each SURVIVED line either gets a test or a sentence why losing it changes
   nothing. Also run by hand the mutations your row's section of the tracker names, and say for each which test failed
   and with what message (it must be an AssertionError naming the site, not an ImportError or NameError).
2. Fixtures where right and wrong answers differ (§7.8 #2): a guard is tested with a violation it must catch and a clean
   case it must clear, in `tests/test_guards_bite.py`.
3. The guard family as a set: `scripts/test.sh tests/test_optional_returns_declared.py tests/test_no_unbound_names.py
   tests/test_no_silent_except.py tests/test_safe_helpers_used_right.py tests/test_architecture_contracts.py
   tests/test_layering.py tests/test_guardrails.py tests/test_complexity_ratchet.py tests/test_monolith_budgets.py
   tests/test_stale_app_attrs.py tests/test_doc_version_sync.py tests/test_ctx_app_burndown.py`, then `ruff check .`,
   then the files you touched, then `scripts/test.sh` with no file arguments.
4. Reasons written in rosters are sentences about that site, written after reading its code. Anything an agent lacks
   goes under owed `AC1`, never under an invented reason; list each owed item in your report.
5. Report: commits (hashes), what each test run printed as its last line and on which commit, the mutations and their
   outcomes, every owed item, anything you could not do and why. Keep it under 60 lines.
