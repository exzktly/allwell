# D3 preparation: no code, test or doc outside the tracker refers to Z_STACK_TRACKER.md or its row ids

Work ONLY in /home/user/allwell/.claude/worktrees/d3refs (branch d3refs from origin/zstack/pr-next 44b04b222).
Push: timeout 110 git push origin d3refs:zstack/d3refs . Rules: round_brief.md. Do not edit the tracker itself.

The tracker _Docs/Markdowns/Z_STACK_TRACKER.md will be deleted (row D3). Before that, every reference to it must stand on
its own. Find them: `git grep -n "Z_STACK_TRACKER\|Z-stack tracker\|the tracker's\|tracker row\|tracker M[0-9]"` and the
tracker's own row ids where they are cited as such in comments/docstrings/test reasons (e.g. "tracker M6", "row R19",
"(K11)", "Q135", "§4: M2, M6, M8, M10", "§10.0"). Known ones (from reviews):
- pipeline/zstack_measure.py docstring ("Z_STACK_TRACKER.md §4"); services/zstack_measure.py docstring ("§4: M2, M6,
  M8, M10", "the tracker's rows"); ARCHITECTURE.md:18759 if it still names the tracker; services/zstack_measure.py:4,
  pipeline/zstack_measure.py:3.
- tests/test_every_page_renders.py: docstring "169 tests" (it is 197: 49 cases × 4 + 1); :52 `_SMFISH_SIDEWAYS_HEIGHT`
  reason "Row R19"; :62 R14; :71 J12 (check whether R14/J12 are this tracker's; other trackers' ids are out of scope).
- tests/test_zstack_public_tracking.py docstring and :112: K11, K4, Q135, M6.
- pipeline/tracking.py:530 says host memory for 4-D input "has not been measured: tracker M6…", contradicting the same
  file's :1878-1881 (1.4 GB measured on the CHO volumes, GPU 0.7 GB). Make both say the measured fact, once.
Rewrite each as the fact it pointed at (what was measured, decided, or why), in full prose, no history words; keep the
`m2`/`m6`/`m8`/`m10` measurement-case names of pipeline/zstack_measure.py where those are real case ids. Do not change
behaviour. Other trackers' ids (NANOWELL_TRACKER, INFERENCE_SUBSYSTEMS_TRACKER, etc.) are out of scope; list any you saw.
Run: ruff check . ; the guard family as a set; the touched test files (ALLWELL_TEST_WORKERS=1, one pytest at a time;
never bare scripts/test.sh); `ALLWELL_TEST_WORKERS=1 scripts/test.sh $(grep -l "ARCHITECTURE.md" tests/test_*.py)` if
ARCHITECTURE changed. Report: every reference found (file:line), how it was rewritten, and `git grep` showing none remain.
