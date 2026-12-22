# r31 hand-off

Branch `wip/r31-handoff` is `zstack/r31` at `a142c32de` plus this folder, so that the row can be picked up by a new session
or a different assistant if this one stops. **Delete `_handoff/` before any pull request.** The row's own work goes on
`zstack/r31`; this branch is rebuilt from it whenever the coordinator refreshes the hand-off.

## Where r31 stands

Fix round 5 in progress (pushed up to a142c32de): the four review findings of round 4 (the Q209 flat field broke non-volume side views; a silent blank tile on a gappy range; the untested memory bound; a duplicated helper). Overnight ruling Q211 (non-volume side views divide by the field the run used) is to be confirmed with the user. A fresh Opus review follows.

The tracker row in `_Docs/Markdowns/Z_STACK_TRACKER.md` (on `zstack/stage3`) has the spec, the user's rulings and the
evidence so far.

## Contents

- `notes/`: briefs, fix briefs, review reports and rulings written for this row.
- `logs/`: small logs, probes and mutation scripts of its build and review rounds (named `<folder>__<file>`).
- `transcripts/`: gzipped JSONL transcripts of every agent that worked on this row (`gunzip -c <file>`), each with a
  `.meta.json` naming its task, screened for tokens and personal addresses before saving.

| Transcript | Task |
|---|---|
| `agent-a22578628065b398a.jsonl.gz` | R31 fresh Opus review |
| `agent-a7f41ac4d011959f5.jsonl.gz` | R31 fresh Opus review (round 5) |
| `agent-ab5444a66d415677a.jsonl.gz` | R31 fresh Opus re-review |
| `agent-ac8d495bd0060d18a.jsonl.gz` | R31 exhaustive Opus review |
| `agent-ad5526c051e839a96.jsonl.gz` | Spec stage-3 rows R17b/R30/R31 |
| `agent-ae82a76773b66d418.jsonl.gz` | Build R31 planes strip tiles |
