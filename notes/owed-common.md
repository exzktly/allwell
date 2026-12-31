## Rules for this row (read all of them)

- **Work, run and read only inside your own worktree** (given in your brief). Never cd to /home/user/allwell or another
  worktree. Scratch files go only in /tmp/claude-0/s/691479924232/scratchpad/owed/<row>/ — never at the scratchpad's top
  level, where another agent's files live.
- Read first: `CLAUDE.md` in your worktree (§2, §6.2, §7.4, §7.6 to §7.8), ARCHITECTURE.md §6c, and the tracker
  `_Docs/Markdowns/AGENT_OWED_REQUESTS_TRACKER.md`: section 1 (the seven layers every request touches), section 5 (the
  user's rulings, which bind you), and your row's section in 3. The tracker is the specification; do what it says, and
  where the tree disagrees with it, measure and say so.
- Tests only through `scripts/test.sh` (never bare pytest). The one exception is the agent environment, needed for any
  change under `agent/` or to the snapshot:
  `PYTHONPATH=. ~/.allwell-agent-env/bin/python -m pytest --noconftest -p no:cacheprovider -q tests/test_agent_mcp_server.py`
  run from your worktree. Regenerate the snapshot with
  `PYTHONPATH=. ~/.allwell-agent-env/bin/python scripts/agent_mcp_surface.py snapshot tests/fixtures/agent_mcp_surface.json`
  (check the script's `--help` for the exact form) and say so in your report.
- Never set ALLWELL_TEST_WORKERS or ALLWELL_TEST_GATE. Never delete anything under /tmp/pytest-of-*. Never run the whole
  lane (`ALLWELL_FULL_LANE=1`) or `scripts/preflight.sh`: run your branch's own selection, `scripts/test.sh` with no file
  arguments, once, after your last commit.
- No test may spawn ssh, rsync, scp or sftp: use the `offline_transport` fixture. No test may open a modal dialog.
- Do not touch `version.py`, `ci.yml`, `tests/_lanes.py` or `scripts/test.sh`. Docs describe what is true now, with no
  version literals and no "new in".
- Commit in coherent commits (message in full prose, ending with the two attribution lines below), and push only your
  own branch: `git push -u origin <your branch>`. Do not open a pull request. Update your own row's line of the tracker
  table (state and evidence) in the same commit as the code that finishes it; edit no other row's line.
- Attribution lines, last in every commit message:
  Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>
  Claude-Session: https://claude.ai/code/session_012qFvb5trWLgR8TXnxCWvqE

## What earlier reviews found (do not repeat these)

On the agent-coverage tracker every row but one was rejected at least once. The findings, by kind:

- A request tuple or sentence that left out a method the page actually uses, or a "no request does this" sentence that a
  search of `agent/protocol.py` and `allwell_agent.py::METHODS_HERE` would have refuted. Search before you write one.
- A check that a wrong answer naming a real method could still pass. Ask "what wrong implementation passes this test?"
  (CLAUDE.md §7.8) before keeping any test.
- `scripts/diff_mutants.py` reporting survivors in code whose only test needs `mcp`: for changes under
  `agent/mcp_server/`, re-run the mutants in the agent environment.
- A button and its new request that silently diverged: the request must call the same code path the button calls.
  Extract a Qt-free function if the logic sits in a Qt handler, and make the button call it too.

## Done-checklist, before you report (CLAUDE.md §6.2 #1)

1. Every new branch of code has a test that fails when it is broken. Run `python scripts/diff_mutants.py` on the
   committed row and paste its last line; each SURVIVED line either gets a test or a sentence why losing it changes
   nothing. Name by hand the single edit that would break your feature, make it, and say which test failed and with
   what message (an AssertionError naming the site, not an ImportError).
2. Fixtures where right and wrong answers differ (§7.8 #2): two or more of whatever the code loops over, nothing
   selected, a stale selection, an undo sent back after another change.
3. One test goes through the worker's real dispatch (§7.8 #3); one shows the window's control and the new request give
   the same saved state; if the request saves, one shows its "before" restores the state exactly.
4. No volume-sized or every-well work on the UI thread.
5. The guard family as a set: `scripts/test.sh tests/test_optional_returns_declared.py tests/test_no_unbound_names.py
   tests/test_no_silent_except.py tests/test_safe_helpers_used_right.py tests/test_architecture_contracts.py
   tests/test_layering.py tests/test_guardrails.py tests/test_complexity_ratchet.py tests/test_monolith_budgets.py
   tests/test_stale_app_attrs.py tests/test_doc_version_sync.py tests/test_ctx_app_burndown.py`, then `ruff check .`,
   then the files you touched, the agent-environment file if you touched `agent/`, then `scripts/test.sh` with no file
   arguments.
6. The owed entries your row covers have moved out of the owed rosters into normal answers naming the new requests, and
   `tests/test_agent_settings_cover_the_app.py` passes.
7. List every new user-visible string (tool descriptions, approval-form text, MCP-window text) in your report.
8. Report: commits (hashes), each test run's last line and its commit, the mutations and outcomes, the strings, anything
   you could not do and why. Keep it under 60 lines.
