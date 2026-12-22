# r17b hand-off

Branch `wip/r17b-handoff` is `zstack/r17b` at `5d4171315` plus this folder, so that the row can be picked up by a new session
or a different assistant if this one stops. **Delete `_handoff/` before any pull request.** The row's own work goes on
`zstack/r17b`; this branch is rebuilt from it whenever the coordinator refreshes the hand-off.

## Where r17b stands

Round 4 done at 5d4171315 (11 findings of the round-3 review fixed, mutations killed, lane 21,750 passed with only the since-fixed double-click test failing). Under a fresh Opus review together with H21 (report: notes/r17b_h21_review.md when it lands). Overnight ruling Q212 (Batch Export uses the Segmentation page's display range and tint) is to be confirmed with the user.

The tracker row in `_Docs/Markdowns/Z_STACK_TRACKER.md` (on `zstack/stage3`) has the spec, the user's rulings and the
evidence so far.

## Contents

- `notes/`: briefs, fix briefs, review reports and rulings written for this row.
- `logs/`: small logs, probes and mutation scripts of its build and review rounds (named `<folder>__<file>`).
- `transcripts/`: gzipped JSONL transcripts of every agent that worked on this row (`gunzip -c <file>`), each with a
  `.meta.json` naming its task, screened for tokens and personal addresses before saving.

| Transcript | Task |
|---|---|
| `agent-a12315620458895a2.jsonl.gz` | R17b fresh Opus review |
| `agent-a5a0f85ef33ffa51e.jsonl.gz` | R17b exhaustive Opus review |
| `agent-aa2d8b0c2d4348648.jsonl.gz` | R17b+H21 combined Opus review |
| `agent-ad5526c051e839a96.jsonl.gz` | Spec stage-3 rows R17b/R30/R31 |
| `agent-af553af7b0323349a.jsonl.gz` | Build R17b side views |
