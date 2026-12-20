# D1 stage-2 docs pass (_Docs/Markdowns/ARCHITECTURE.md)

Work ONLY in /home/user/allwell/.claude/worktrees/d1 (branch d1 from origin/zstack/pr-next d5f20af95).
Push: timeout 110 git push origin d1:zstack/d1 . Rules: round_brief.md.

Read the row's specification in _Docs/Markdowns/Z_STACK_TRACKER.md (#### D1 —) and its row in §5 (the stage-1 pass's
review findings are listed there; keep them fixed). Then make _Docs/Markdowns/ARCHITECTURE.md describe the Z-stack work AS IT NOW IS on this
branch, covering every stage-2 row marked done in the tracker (V*, K*, N*, G*, E7, P21-P23, R2x, H*, C0-C4, the
classical foreground/seed options, robust-mesh default background, Cellpose native 3-D vs stitched, tracking in 3-D,
the GEFF archive, the volume nanowell run, the tracked-volume page tour). Method: list the done stage-2 rows, and for
each one find what the doc already says (git log -p on the doc since the stage-1 pass shows what workers already
wrote), and fill gaps and fix contradictions. Verify every claim against the code (open the module, run a 10-line
probe where a behaviour is stated); never describe a branch the app does not take (CLAUDE.md §7.7 #5).
Prose rules: CLAUDE.md §6 — describe what is true now, no history words ("new", "now", "was", "previously", "in vX"),
no version literals; full prose; edit the section that covers the area. Stage-2 user-visible strings the user has not
yet approved (tracker §8a rows marked (pending), and K15/K7/G2/K8 wording) are quoted as they are in the code, not reworded.
Also: the module tree and every new module's entry, the data flow of a whole-volume run, and §10.4's page-tour paragraph agree with tests/_page_datasets.py.
Then run: scripts/test.sh (on a docs-only change it runs the docs lane automatically; check its stderr says so) plus
tests/test_doc_version_sync.py; ruff only if code changed. ALLWELL_TEST_WORKERS=1.
Report: the rows covered, each gap/contradiction fixed (section, one line each), any statement you could not verify
(left out, listed).
