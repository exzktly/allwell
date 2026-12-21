# K9 round 4 (Opus REJECT of zstack/k9 90f0866e2) — fresh implementer; read k9_brief.md, k9_fix.md, k9_rulings.md first
Work on zstack/k9 in .claude/worktrees/k9 (`git -C .claude/worktrees/k9 status` first; merge origin/zstack/pr-next).
1. BLOCKING: ReturnOffer._why in review/features/tracking/_return_controller.py builds the split sentence's two plane
   groups from the cell's delete ops and paint ops, which are the planes it leaves and gains, not the pieces it would
   end up in. Keep-and-gain case (cell keeps planes 1 to 3 and gains plane 5) prints "(planes 5)". Compute the cell's
   planes AFTER the edit (sent planes − deleted + painted), split into runs of consecutive ORIGINAL plane numbers, list
   the runs with the shared plane_list helper: "(planes 1 to 3 and 5)". Q182 wording otherwise unchanged:
   "cell 1 would be split in two (planes 1 to 3 and 5); edit it one plane at a time in Motile Tracker."
   Tests: the keep-and-gain case (fails today), the leave-2-gain-6-keep-3-4 case ("planes 3 to 4 and 6" per plane_list
   — check what plane_list prints for a pair), the pure move (existing). Mutate back to ops-based groups: must fail.
   NOTE: if the user rules that the sentence names the timepoint ("cell 1 at 00h30m would be split…"), the orchestrator
   will tell you; until then keep Q182's text.
2. The repeat loop in _whole_cells_only is untested (single pass stays green): build a case where dropping one cell makes
   another inapplicable (or explain precisely why it cannot happen and remove the loop), and test it.
3. Add a mixed-outcome test (some cells applied, one refused with its reason): the exact sentence.
4. When track ops exist and all fail after every mask cell was refused, the notice must still give the refusal reasons
   as well as the track problem. Test it.
ALLWELL_TEST_WORKERS=1; the two Motile files, the return tests, guard family, ruff. Push with
`timeout 110 git push origin HEAD:zstack/k9` (no force-push). Report each fix with its mutation.
