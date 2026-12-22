# h21 hand-off

Branch `wip/h21-handoff` is `zstack/h21` at `43b207b96` plus this folder, so that the row can be picked up by a new session
or a different assistant if this one stops. **Delete `_handoff/` before any pull request.** The row's own work goes on
`zstack/h21`; this branch is rebuilt from it whenever the coordinator refreshes the hand-off.

## Where h21 stands

Built at c5f8dbfa4 on top of R17b's round 4: every Batch Export mode runs on a worker thread, with Cancel (keeps nothing), refusal of a second start, a start-of-run snapshot, cancellation on a dataset change; 11 mutations killed; lane 21,758 passed at ae224b7c9. Under a fresh Opus review together with R17b.

The tracker row in `_Docs/Markdowns/Z_STACK_TRACKER.md` (on `zstack/stage3`) has the spec, the user's rulings and the
evidence so far.

## Contents

- `notes/`: briefs, fix briefs, review reports and rulings written for this row.
- `logs/`: small logs, probes and mutation scripts of its build and review rounds (named `<folder>__<file>`).
- `transcripts/`: gzipped JSONL transcripts of every agent that worked on this row (`gunzip -c <file>`), each with a
  `.meta.json` naming its task, screened for tokens and personal addresses before saving.

| Transcript | Task |
|---|---|
| `agent-a796ea5121013e043.jsonl.gz` | H21 fresh Opus review (last round) |
| `agent-aa2d8b0c2d4348648.jsonl.gz` | R17b+H21 combined Opus review |
| `agent-abcd78d0c987d3172.jsonl.gz` | H21 Batch Export worker thread |
