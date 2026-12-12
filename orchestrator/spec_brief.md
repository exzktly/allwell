# Brief for a Z-stack row-specification writer

You write implementation specifications for a group of rows in the Z-stack tracker of the All-Well repository
(/home/user/allwell, branch claude/kind-hypatia-zqnzam). Sonnet implementer agents will later work from
each specification alone, in parallel git worktrees, so a specification must carry everything a worker
needs that it cannot cheaply find: the exact files and functions, the current behaviour with line
references, the change, the tests, and how to prove the tests bite.

## Read first
1. /home/user/allwell/CLAUDE.md — especially §2 (running tests: ONLY through scripts/test.sh, never a bare pytest;
   the guard family list), §3 (layout rules), §4 (contracts), §5, §7.7 and §7.8 (tests that bite).
2. /home/user/allwell/_Docs/Markdowns/Z_STACK_TRACKER.md:
   §2 (design), §3 (findings; they are hypotheses read at an older commit — verify against the code),
   §4/§4a (measurements, public data), §5 (stages), §6 (design review: wording, placement, rules),
   §7 (the rows — your group's rows), §8/§8a (user decisions; they are binding), §10.0–§10.2
   (process, SHARED NAMES, and the exact format every specification must follow).
3. The code each of your rows touches. Read it; do not guess. Cite file:line as of the current HEAD.

## What to write
For every row in your group that is `open` (skip `deferred`, `declined`, `done`), one specification in the
§10.2 format, headed `#### <row id> — <short title>`. Follow §10.1's names exactly (modules, flags, JSON keys,
columns, test file names). Where a row's tracker text is wrong against the current code, say so in the spec's
"Reproduce first" and specify against the code as it is. Keep each spec self-contained but do not paste large
code blocks; name functions and lines. Name the "wrong implementation" each spec's tests must reject, and a
concrete "Break it" edit. List the exact files each row edits (the orchestrator uses this to decide which
rows can run in parallel), and say which rows must land before it.

## Rules
- Do NOT edit anything in the repository. Do NOT run test suites (a quick `python -c` or a tiny script in the
  scratchpad to check a fact is fine; never scripts/test.sh, never pytest).
- Write your output ONLY to the file path given in your task. Write it incrementally (append each finished
  spec), so work survives an interruption.
- End the file with two sections:
  `## Names this section needs that §10.1 does not rule` (each with a proposed name and why), and
  `## Contradictions with §7 or §8 found while reading the code` (row, what the tracker says, what the code shows).
- Plain, full prose (it is a document on disk, not chat). No model names anywhere.
- Your final reply to the orchestrator: the output path, the number of specs written, and the two end lists in brief.
