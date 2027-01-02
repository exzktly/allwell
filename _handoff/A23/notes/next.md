# A19 (and new row A23): fifth round, FIRST for the next free fix slot

A2 ACCEPTED, A19 REJECTED at 9d57c1843 (claude/quality-a-review-r4): review-4-transcript.jsonl. Fixer: that Opus reviewer
a1480963e8dc698a4 on a new branch claude/quality-a-review-r5 from 9d57c1843; re-review by ac90569b377937922.

A19: _doc.py:210-215 refuses every save once persistence.json, unreadable at the load, reads again (repaired, or a
momentary read failure). Only a log line says so while the screen promised a new file. Say it once on the status line and
in a toast at the first refused save, as registry._on_write_failed does; test the on-screen text; README says so.
Also: a legacy file repaired after persistence.json exists is absorbed when its section is absent, or still named; tests
for the four surviving breaks (OSError in unread_sections and pipeline_info_is_unreadable, byte-order mark in a legacy
file, RecursionError in qc_params._absorb_legacy_sidecar); shorten the 526-character toast.
A23: keep a cancelled gating worker referenced until its thread has finished (cell_gating/controller.py:1181-1197).

## 2026-12-31 10:10 UTC: round 5 done at c7f05a2e2 (claude/quality-a-review-r5); re-review by ac90569b377937922. On ACCEPT: whole selection, merge the batch.

## 2026-12-31 10:35 UTC: accepted; merged with the other two on claude/quality-merge-three (scratchpad/merge-three), whole selection running there (lane-merge-three.log); then fast-forward it into the integration branch.
## 2026-12-31 12:25 UTC: MERGED at 4dffeee94.
