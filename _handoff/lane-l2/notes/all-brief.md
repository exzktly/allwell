You are one of three workers on _Docs/Markdowns/LANE_SELECTOR_TRACKER.md (repository All-Well). Read, in your own
worktree: that tracker's sections 1 to 3 and your row in section 4, then CLAUDE.md sections 2, 6.2, 7.5, 7.7 and 7.8.
Section 3's rules bind you; the ones most often broken:
- Work, run and read only inside your own worktree. Touch only the files your row owns. No feature code.
- Your branch is already checked out there, cut from claude/sweet-cerf-oswkdi. Commit as you go and push to your own
  branch only (git push -u origin <branch>). No pull request, no force-push, never push to main.
- Never run a whole lane, and never scripts/test.sh with no arguments (about 26,000 tests here). Tests go through
  `scripts/test.sh <files>`, never bare pytest; the shared gate may make you wait, and other runs in the container are
  not yours to stop. Do not set ALLWELL_TEST_GATE=0. Stop only processes you started, by pid.
- Parse repository files with tests/_repo_scan.parse_source, never ast.parse(path.read_text()).
- Do not edit the tracker, except that a finding which changes your row goes in your report; the coordinator records it.
- The repository is public. Put no personal details, tokens or model names in commits. End commit messages with:
  Co-Authored-By: Claude Opus 5.6 <noreply@anthropic.com>
  Claude-Session: https://claude.ai/code/session_012qFvb5u88qvJPrnyoteBYg
Before you report: every new branch has a test that fails when it is broken (run `python scripts/diff_mutants.py` on the
committed row, plus the hand mutations your row names, and check which test fails and why); fixtures are ones where the
right and wrong answers differ; the guard family of CLAUDE.md section 2 as one set; the selector's test files listed in
section 3 rule 4; `ruff check .`. Split independent slow commands and run them side by side, within the gate.
Your report: commit, commands with their last lines, the reproduce output, mutation results, new user-visible strings,
what you did not check, and anything in the tracker that turned out wrong.
