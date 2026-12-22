# r30 hand-off

Branch `wip/r30-handoff` is `zstack/r30` at `f047730e2` plus this folder, so that the row can be picked up by a new session
or a different assistant if this one stops. **Delete `_handoff/` before any pull request.** The row's own work goes on
`zstack/r30`; this branch is rebuilt from it whenever the coordinator refreshes the hand-off.

## Where r30 stands

Round 5 fixes at f047730e2 (all 11 findings of the round-4 review fixed). Under a fresh Opus review (notes/r30rev6_report.md). Q213: this is the last allowed round; a rejection defers the row.

The tracker row in `_Docs/Markdowns/Z_STACK_TRACKER.md` (on `zstack/stage3`) has the spec, the user's rulings and the
evidence so far.

## Contents

- `notes/`: briefs, fix briefs, review reports and rulings written for this row.
- `logs/`: small logs, probes and mutation scripts of its build and review rounds (named `<folder>__<file>`).
- `transcripts/`: gzipped JSONL transcripts of every agent that worked on this row (`gunzip -c <file>`), each with a
  `.meta.json` naming its task, screened for tokens and personal addresses before saving.

| Transcript | Task |
|---|---|
| `agent-a4a40705d691138e4.jsonl.gz` | Build R30 cell inspector |
| `agent-a5f8f5282c8bb9dcf.jsonl.gz` | R30 fresh Opus review |
| `agent-a704bb034fa279930.jsonl.gz` | R30 fresh Opus re-review |
| `agent-a97c8a5b0799fa62f.jsonl.gz` | Fix inspector fix regression (Sonnet) |
| `agent-abc0df4a322659d50.jsonl.gz` | R30 exhaustive Opus review |
| `agent-ac0b5633fc463fe4c.jsonl.gz` | Review inspector pending-landing fix (Opus) |
| `agent-acbeaa9c2c986f2e6.jsonl.gz` | R30 fresh Opus review round 6 |
| `agent-ad5526c051e839a96.jsonl.gz` | Spec stage-3 rows R17b/R30/R31 |
| `agent-ae7efa6d88b34c951.jsonl.gz` | R30 fresh Opus review |
