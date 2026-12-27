You are implementing row MS6 of _Docs/Markdowns/MCP_SERVER_STRUCTURE_TRACKER.md, in the worktree
/home/user/allwell/.claude/worktrees/ms6, on branch claude/ms6-job-window, whose base is 8139ebf. CLAUDE.md is already
in your context. Read the tracker's sections 1 and 3, its section 4 for MS6, and section 5; then the code the row
names. Do not read ARCHITECTURE.md whole: grep for the lines that name agent/job_window.py.
Your row owns: agent/job_window.py (deleted), the new ui/job_window.py, allwell_agent.py's main and the show /
_window_of functions moved into it, analyze/run_window.py and datasets/job_window.py (imports and docstrings),
agent/run_windows.py's docstring, tests/test_agent_run_window.py, the two roster entries in
tests/test_a_module_lives_at_its_widest_use.py, any PyInstaller spec or _Docs/_Installation file naming
agent.job_window, and the ARCHITECTURE.md lines that name agent/job_window.py.
Follow section 3's worker rules 1 to 7. Estimate: 1.5 h.
Do: section 4's MS6. Check: section 5, all of it; this row does not touch what an MCP client receives, so there is no
surface oracle, but run the agent environment's command anyway (~/.allwell-agent-venv is built; do not rebuild it), and
run `scripts/test.sh --ui` because the window is UI. Mutation: `python scripts/diff_mutants.py --base 8139ebf`.
Push your branch after each commit: `git push -u origin claude/ms6-job-window`.
Report: the commit; the diff_mutants last line and what each SURVIVED line means; rename_sweep_check's output; the tests
run and their results; anything section 4 says that you found not to be true of the tree, with what you measured.
Do not edit the tracker. Do not open a pull request. Work, run and read only inside your own worktree.
