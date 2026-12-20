# C0 round 2 (Opus REJECT of zstack/c0 7f4230e2a)

Work in /home/user/allwell/.claude/worktrees/c0r2 (local branch c0r2, from origin/zstack/c0). Push after every commit: git push origin c0r2:zstack/c0.
Read /tmp/claude-0/s/965629431244/scratchpad/round_brief.md for the standing rules. The full review is /tmp/claude-0/s/965629431244/scratchpad/c0_review1.txt.

1. The guard does not read the workflow's -k. Build each page runner's -k expression in ONE place (preferred: the full expression, including `and not design_pending`, is the matrix value; the run step passes it as is), and make tests/test_the_slow_lane_splits_the_page_tour.py evaluate exactly that string. Prove it: deleting `and not design_pending` from the workflow must fail the guard with an AssertionError naming the runner.
2. Add an assertion that every page runner selects at least one case (a `ghost-` runner must fail). For the build without Tracking (tests/_track_build.in_this_build() False), the tracked runner selects nothing: make the guard and the runner handle that honestly (e.g. the guard skips the tracked runner's at-least-one check only in that build, with the reason), and say how the runner behaves on GitHub in that build.
   Make pytest -k matching case-insensitive in the guard too (pytest ignores case), or state why not.
3. Replace "sized at twice the four-CPU time … which has not been measured" in the workflow comment, CLAUDE.md and ARCHITECTURE with the measurement: runs 47494156249 and 47477362440 ran the every-page batch (18 cases, 3 at a time) on GitHub's 2-vCPU runner in 986 s and 993 s, against ~1,140 s locally on 4 CPUs (about 0.87x). Keep caps generous but say what they rest on; tighten only if you state the margin.
4. ARCHITECTURE §10 rule 5 (~"To run the whole slow lane, use scripts/test_slow.sh") and ~"scripts/test_slow.sh runs the same lane locally" are now false: rewrite them. Make scripts/test_slow.sh print one line when it leaves the file out, naming the command that runs it: scripts/test.sh tests/test_every_page_renders.py -m "".
5. Re-count the workflow comment's "~14 of the ~80 files" (measured 185 files after the exclusion, ~31 per shard) and write the real figures.
6. One sentence in the docs: DESIGN_PENDING is empty today, so deselecting test_the_design_pending_findings_still_fire on GitHub loses nothing yet; if an entry is added, that test must run somewhere (name the local command).

Run: the guard, test_the_lanes_combine, test_doc_version_sync, test_root_holds_only_entry_points, ruff. ALLWELL_TEST_WORKERS=1, one pytest process at a time. Never run the every-page test. Report each item with evidence (mutation results).
