# A12: fix round 1, queued third (after A2/A19 and A17)

Rejected at df18ef3da by the Opus review (review-1-transcript.jsonl). Fixer: Sonnet builder a5a06e1790a353876, resumed on
claude/quality-a12. What a run does is right (672 of 672 specs and argvs identical to the base); only sentences are wrong.

1. analyze/domain/run_options.py:72-73: under the seeded watershed the strip says cells will be outlined from the
   segmentation image; cell outlines come from the cytoplasm image, and the box affects only the image the nuclei are
   found on. Same claim in BLANK_DISABLE_NOTE (analyze/qc_controls.py), README, ARCHITECTURE and the test that pins it.
2. analyze/domain/run_options.py:67-71: "Disable is ticked.  and any channel added from the input..." when no named
   channel is left (Label-free, only channel is Phase, add-at-run-time on, other-channels box ticked).
3. run_options.py:66: under LABELFREE_METHODS with run-time detection, keep `outline` empty: the phase image is never
   corrected whatever is ticked. The note must not claim "every channel" of a Phase channel.
4. Pin with tests that die: the note's wording and when it shows (survived: shown whenever anything reads blank wells;
   names the wrong box); _preflight_prior_z / _preflight_focus_cut cleared for an emptied folder; a stale cytoplasm token
   named under StarDist nuclei.

## 2026-12-31: fix round done at 1323e3e59; re-review by a86cd22abd072f42b in progress. On ACCEPT: whole selection, merge.

## 2026-12-31 10:35 UTC: accepted; merged with the other two on claude/quality-merge-three (scratchpad/merge-three), whole selection running there (lane-merge-three.log); then fast-forward it into the integration branch.
## 2026-12-31 12:25 UTC: MERGED at 4dffeee94.
