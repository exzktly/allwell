# I14 round 3 (re-review: ACCEPT WITH SMALL FIXES of zstack/i14 71f9e8781)

Merge origin/claude/kind-hypatia-zqnzam into zstack/i14 first. ALLWELL_TEST_WORKERS=1, scripts/test.sh only, no whole lane.

1. Partial coverage survives a mutation. Changing `len(layout.stage_positions) >= layout.n_frames` to
   `len(layout.stage_positions) > 1` leaves all 10 tests in tests/test_ome_single_position_timelapse.py green. Add a test
   with stage coordinates on 2 frames (and one on n-1 frames) of a 96-frame single-image file, all at one place, asserting
   `suggest_layout(...) is None`. Prove it: apply that mutation (copy-and-restore, no git checkout/reset) and watch it fail
   with an AssertionError.
2. ARCHITECTURE.md, about line 10984: the suggest_layout paragraph says "wraps that for the page, which offers it" twice.
   Keep one.
3. The FOVs control's real label is "FOVs/well" (analyze/datasets ome_import controls.py:60). Use "FOVs/well" in the new
   view.py clause and in the README sentence (and in the existing note on that page if it says "FOVs per well" — keep
   every reference to that control to its label).
4. pipeline/ome_explode.py:207: the comment says `experiment_types` is "" when absent; it is a list, [] when absent. Fix it.

Do NOT touch the unclosed fence at ARCHITECTURE.md ~27206; the orchestrator fixes it separately on the integration branch.
Run tests/test_ome_*.py, tests/test_docs_repeat_no_section_heading.py, tests/test_guards_bite.py and the guard family; ruff.
Commit, push to zstack/i14, hand back with the commit id, the mutation's failure message and the test counts.
