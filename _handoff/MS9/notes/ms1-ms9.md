You are implementing rows MS1 and then MS9 of _Docs/Markdowns/MCP_SERVER_STRUCTURE_TRACKER.md, in the worktree
/home/user/allwell/.claude/worktrees/ms1-ms9, on branch claude/ms9-surface, whose base is 8139ebf. CLAUDE.md is already
in your context. Read the tracker's sections 1 and 3, its section 4 for MS1 and for MS9, and section 5; then the code
the rows name. Do not read ARCHITECTURE.md whole: grep for the part you need (§6c, around "### The MCP server").
Your rows own: tests/test_monolith_budgets.py (MS1); the new scripts/agent_mcp_surface.py, a new section at the end of
tests/test_agent_mcp_server.py, and ARCHITECTURE.md §6c's paragraph on running the server's tests (MS9).
Follow section 3's worker rules 1 to 7. Estimates: MS1 0.3 h, MS9 1.5 h.
Do: section 4's MS1, commit it; then section 4's MS9, commit it. Check: section 5, all of it. The agent environment
is already built at ~/.allwell-agent-venv (do not rebuild it). Push your branch after each commit:
`git push -u origin claude/ms9-surface`.
Report: the commits; for MS9 what `size` prints at the base 8139ebf, compared with the figures in section 4 (explain any
difference); proof that `dump` twice is byte-identical; the hand-made breaks of the script and the test that failed for
each, with its message; the tests run and their results; anything section 4 says that you found not to be true of the
tree, with what you measured.
Do not edit the tracker. Do not open a pull request. Work, run and read only inside your own worktree.
