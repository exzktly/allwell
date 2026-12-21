# R18 hand-off: the 3-D volume window ("3-D View")

R18 was paused on 2026-12-21 at the user's request, to ship as its own pull request later. This branch,
`wip/r18-3d-view`, holds R18's code exactly as it stood on `zstack/r18` at `c3b20d28a`, plus this folder.
**Delete `_handoff/` before opening the pull request.**

## Where R18 stands

- Built, then reviewed and fixed over four rounds. Round 4 (`ac54833e5`..`c3b20d28a`) fixed the seven findings of the
  round-3 review, each fix shown failing under a mutation (M41–M50), and settled the CI-like fast lane at `c3b20d28a`
  across two runs with only the intermittent double-click test failing (that test is now fixed on `zstack/stage3`,
  `cc549b0bb`).
- A fresh Opus review of round 4 (`agent-ae4b2e7e0b0eb3ab0`) was stopped before a verdict, while writing a probe for a
  possible race when the window's channel changes. Its partial notes are in `review-logs/` (`probe_channel_jump.md`
  belongs to the round-3 review). **The next step is a fresh, exhaustive review of this branch merged with the
  current stage 3 / main.**
- The branch is based on `zstack/stage3` at `d9e9e4048`; merge the current base in first.
- `notes/claude_md_gl_lines.md` holds the CLAUDE.md lines about the `--gl` test lane, to apply in R18's pull request.
- User rulings that bind R18 (see `_Docs/Markdowns/Z_STACK_TRACKER.md` §8a): Q163 (plan the OpenGL viewer),
  Q171 (ships in every build, no opt-in profile), Q172 (another field's cell: stay and say so; the Cell Browser rings
  the window's cell; an uneven Z cut is refused; Z stretch ×1/×2/×4/×8 from true scale), Q173 (the GL lane runs in
  CI when a change reaches it; Windows checks join the Mac checklist, which the user runs before it is on by default).

## Contents

- `notes/`: the build brief, the fix brief, the measurement (vispy size, software-GL frame times, PyInstaller fixes),
  the UX expert's 3-D options report, and the CLAUDE.md lines.
- `review-logs/`: the small logs and scripts of the round-3 and round-5 reviews (mutations, probes).
- `transcripts/`: gzipped JSONL transcripts of every agent that worked on R18 (`gunzip -c <file>`); each has a
  `.meta.json` with its task. Checked for tokens and personal addresses before saving.

| Transcript | Task |
|---|---|
| `agent-a09cdb842d558eb86.jsonl.gz` | R18 build measurement (vispy) |
| `agent-a426e039190315062.jsonl.gz` | UX/UI design review of Z plan |
| `agent-a7c386d7ee6cf2f3a.jsonl.gz` | Build R18 3-D volume window |
| `agent-aa70592850b602586.jsonl.gz` | R18 exhaustive Opus review |
| `agent-aae81f9ae23ef4c60.jsonl.gz` | Write R18 build brief |
| `agent-acb10bd0b2cd3f47c.jsonl.gz` | R18 fresh Opus review |
| `agent-acf727572f80bc6d8.jsonl.gz` | R18 fix round 2 |
| `agent-adcbe4b16173bcf62.jsonl.gz` | UX expert: 3-D cell view options |
| `agent-ae4b2e7e0b0eb3ab0.jsonl.gz` | R18 fresh Opus review |
