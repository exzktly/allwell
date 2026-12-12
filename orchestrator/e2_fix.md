# E2 round 2 fixes (review REJECT of zstack/e2 69a5375cd)
Work on zstack/e2 (`git fetch origin claude/kind-hypatia-zqnzam && git merge --no-edit origin/claude/kind-hypatia-zqnzam` first). One commit.
1. Build the short form from chosen timepoints instead of the first three, so best focus is tested in the lane:
   t000, t014, t032 (sequence 01 t014 picks plane 3, ratio 1.29; sequence 02 t032 picks plane 2, ratio 1.17; both pick
   0 at t000). The reviewer's per-frame scorer is /tmp/claude-0/s/965629431244/scratchpad/e2_focus.py. Assert the chosen
   planes exactly per (field, timepoint), plus len(set(...)) > 1 and a field pair differing at one timepoint. Confirm the
   mutation 'best_focus_index returns 0' now fails a short-form test, and a 'once per well' best focus too if you can
   build it. Keep the short form's runtime about the same (report it).
2. Fix the plane numbers in ARCHITECTURE §10.9 and the module docstring: CHO frames have planes 0–4; across 184 frames
   the chosen planes are {0, 2, 3, 4} (plane 0 on 170, 4 on 8, 3 on 4, 2 on 2). Update for the new short form.
3. Delete E1's exemption in tests/test_the_fast_lane_stays_fast.py:~585 (`if gate != "public-data":` ... "join it later");
   the guard now holds for the public-data gate. Run that file.
4. Minor: `short.form("multipage").parent / "in" / "A01.zip"` -> `short.form("multipage") / "A01.zip"`.
Run the short form via scripts/test.sh --public-data (or naming the file), test_the_fast_lane_stays_fast, the guard
family, ruff; push origin zstack/e2; report commit, totals, mutation results.
