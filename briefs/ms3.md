You are implementing row MS3 of _Docs/Markdowns/MCP_SERVER_STRUCTURE_TRACKER.md, in the worktree
/home/user/allwell/.claude/worktrees/ms3, on branch claude/ms3-questions, whose base is 8139ebf. CLAUDE.md is already in your context
(if not, read the worktree's CLAUDE.md sections 0-2 and 6.2). Read the tracker's sections 1 and 3, its section 4 for
MS3, and section 5; then the code the row names. Do not read ARCHITECTURE.md (this row edits no document).
Your row owns: server.py's lines ~807-1505 (cut only), the new agent/mcp_server/questions.py, the import lines in tests/test_agent_mcp_server.py, and the new tests/test_agent_mcp_questions.py (tests moved out of test_agent_mcp_server.py that need no mcp).
Follow section 3's worker rules 1 to 7. Estimate: 1.5 h.
IMPORTANT, a change from section 5: this row started before MS9's scripts/agent_mcp_surface.py exists, so you cannot run
the surface dump/compare oracle. Instead: (1) hold every moved class, function and assignment to the original by
ast.dump (node at 8139ebf in server.py == node in the new module), with a short script in ${TMPDIR:-/tmp}/ms3/, and
paste its summary (how many definitions compared, all equal); (2) dump, at the base and at your head, the JSON of every
tool built by build_tools(None, None) (name, description, parameters, annotations), plus INSTRUCTIONS, with a short
script run as PYTHONPATH=. ~/.allwell-agent-venv/bin/python, and show the two dumps are byte-identical. The coordinator
runs MS9's compare before merging.
Do: section 4's MS3. Check: section 5 (the agent environment is built at ~/.allwell-agent-venv; do not rebuild it). Also run python scripts/diff_mutants.py --base 8139ebf agent/mcp_server/questions.py once the moved tests are in the fast lane, and report its last line (a pure move: say the AST check covers it if mutants survive only because no fast-lane test reached them).
Another worker (MS2/MS3) is moving a different range of server.py at the same time; do not touch their range.
Push your branch after each commit: git push -u origin claude/ms3-questions (retry network errors up to 4 times with backoff).
End every commit message with these two lines:
Co-Authored-By: Claude Sonnet <noreply@anthropic.com>
Claude-Session: https://claude.ai/code/session_012qFvb35dpYt2V1WM8PGK2F
Report: the commit; the AST comparison summary; the surface-dump comparison; what stayed in server.py and why; the
tests run and their results; anything section 4 says that you found not to be true of the tree, with what you measured.
Do not edit the tracker. Do not open a pull request. Work, run and read only inside your own worktree (cd into it for
every command; use absolute paths under it).
