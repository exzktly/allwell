# H19: fast-lane workers grow to 4-8 GB each (tracker row H19)

Work ONLY in /home/user/allwell/.claude/worktrees/h19 (branch h19 from origin/zstack/pr-next c2cef9e30).
Push: timeout 110 git push origin h19:zstack/h19 . Rules: round_brief.md. Read CLAUDE.md §2 rules 1-5 (the
widget reaper, scratch dirs) and ARCHITECTURE.md §10.4 first.

Evidence: /tmp/allwell-test-reports/fast-*.mem (a memory sample every 30 s per worker; never delete these) show a
worker peaking 4.0-8.1 GB in every full run since 2026-12-14; the kernel OOM-killed one at 8.1 GB on a 16 GB container.
CLAUDE.md says workers reaching 4-5 GB were already a cause of restarts.

Task:
1. Measure where a worker's memory goes. Cheap method: run file groups in one process with ALLWELL_TEST_WORKERS=0
   and record RSS after each FILE (a small conftest-free plugin passed with -p, or a pytest_runtest_logfinish hook in
   a scratch plugin file outside the repo, writing resource.getrusage/psutil RSS per file to a scratch log). Run the
   fast lane's files in a few large chunks (never the whole lane in one go; at most ~1/4 of the files per process,
   one process at a time), and list the files with the largest RSS growth that is NOT given back.
2. For the top offenders, find what is retained (module-level caches of images/arrays/figures, lru_caches holding
   ndarrays, matplotlib figures never closed, QPixmap caches, the volume/projection caches added by the Z-stack work —
   e.g. PROJECTION_CACHE_KEY, frame/footprint caches, the tracking film). Prefer fixing the app's unbounded cache if it
   is unbounded in the app too (a user would hit it); otherwise clear it in a fixture of the test file that fills it
   (an autouse cache clear like the one test_zstack_cell_crop.py has). Do not raise any budget; do not lower workers in
   scripts/test.sh as "the fix".
3. Prove: per-file RSS before/after for each fix, and the chunk's peak before/after. Run the touched files + guard family
   as a set + ruff. Say which offenders came from this branch's Z-stack work and which predate it (check origin/main).
Report: table of top offenders (file, MB retained, cause), fixes, numbers before/after.
