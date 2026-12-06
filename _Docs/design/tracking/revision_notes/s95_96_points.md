# Gaps-report points for §9.5–9.6 and C11: what became of each

"Closed (X)" names the row of the replacement text
(`/tmp/claude-0/s/210843207846/scratchpad/rev/s95_96.md`) or the numbered
correction in
`/tmp/claude-0/s/210843207846/scratchpad/rev/s95_96_sec5.md` that closes it.

## Contradictions between sections

1. §5.6 "refused by the spec" has no seam — closed (E1: a run problem from form state, roster entry in `analyze/run_problems.py`; correction 9 rewrites §5.6; decision 11).
2. D5's WARNING contradicts D2/D7 records with no links file — closed (D5: warns only when a field is in `TRACKED_STATUSES` and the links file is absent; decision 15).
3. D1's stub writes three files, D5 fetches four, F1's call site unassigned — closed (D1 stub writes four; F1 names the caller and the call shape; correction 21 on B8 step 5).
4. C5's `frame_interval_min` is not in `acquisition.json` — closed (C5: the typed value is the tracking record's `provenance["frame_interval_min"]`; correction 7).

## D1

5. How options reach `process_well_zip_task` and their type — closed (D1: `_track` in the shared keyword template, a plain dict from `tracking_options_from_args`).
6. `-m pipeline.tracking` needs the code folder on `sys.path` — closed (D1: `cwd=CODE_DIR` and `PYTHONPATH`, with a test).
7. Flag order and `--tracks_dir` value — closed (D1: the argument list in full, `output_dir / "tracks"`).
8. Call site when a well has no CSV; well-label spelling — closed (D1: not called when `records` is empty; the label as received, the spelling `<well_label>_out.zip` uses).
9. D1 and D8 must land together — closed (D1 and D8 both say so; decision 20).

## D2

10. `_remote_quote` would single-quote `"$AW_TRACK_PY"` — closed (D2: `AW_TRACK_PY_ARG` exempted beside `AW_PREFIX_ARG`, with a test).
11. How the guard learns tracking is on; three call sites; every selector kind — closed (D2: `track=` keyword threaded through five functions from `RemoteRunner.track_requested`; appended for every selector kind).
12. Skipped/failed records need fields the launcher does not have — closed (D2: `write_not_tracked_record` and the `not_tracked` key; correction 20 on C1).
13. "One WARNING per run" has no per-run state — closed (D2: once per worker process plus the guard's once-per-run note; Choices made 4).
14. `CELLPOSE_REQUIRED_IMPORTS` is a dict — declined (row A3's, in §9.2, outside these rows; not touched).

## D3

15. Suspend polling interval, terminate versus kill, grace — closed (D3: 1 s poll, `terminate`, 10 s, `kill`).
16. Shape of `exclusive_file_lock` — closed (D3: context-manager class, `path`, `give_up`, `poll_s`, `held`).
17. What "returns as existing suspend exits do" returns — closed (D3: `records, failed`, with no settings record, seal or done line).
18. `release_cellpose_gpu_cache` sits oddly with "imports nothing heavy" — closed (§9.5 preamble and D1 test 6: imported lazily inside the function; the launcher's module imports are listed and tested).

## D4

19. `("stage", …)` carries no well — closed (D4: run-level `("stage", "track")`, per-well `("well_track", …)` and `("well_stage", (well, "track"))`; correction 1).
20. The test asserts the wrong seam — closed (D4 tests 1–4 assert parser output, rail keys, counts and dial).
21. How the dashboard learns tracking is on; the denominator — closed (D4: `reset(..., tracking=)` from `spec.opts`; the existing fallback total).
22. `_STAGE_PHASES` listed with no mapping — closed (D4: deliberately not added, with the reason).
23. Whether tracking joins `_COMPUTED_STAGES` — closed (D4: no; Choices made 2).

## D5

24. Incremental remote runs cannot re-track a well whole — closed (D6 and decision 11: never incremental; app-made incremental resume becomes a whole-well run).
25. Module name, return contract, transit dirs — closed (D5: `services/remote_fetch_tracks.py`, `int | None`, no transit dirs and why).
26. Delete list and its timing — closed (D5: four exact paths, after the fetch, withheld when the listing failed).

## D6

27. No implementation spec — closed (D6: four situations, one rule each, and `_tracked_remote_resume_by_well`).
28. Test lane and file name — closed (D6: `tests/test_track_resume.py`, fast lane; correction 17).

## D7

29. "Last lines" has no bound — closed (D7: last 20 lines, 300 characters each, joined by ` | `).
30. D3/D7 precedence — closed (already clear; D3 (e) and D7's first sentence restate it).

## D8

31. Whether `--track*` joins the run-address skip sets — closed (D8: four flags hashed, `--track_python` skipped; decision 12; tested both ways).

## E1

32. Form-state fields, `SPECS`, presets, copy from a run, `RunSpec` persistence — closed (E1: state fields, `analyze/tracking_controls.py`, restore via `_apply_tracking_settings`, presets, `_OPTS` in `tests/test_analyze_job_edit.py`).
33. Helper names (`row_check` and friends) — closed (E1 names them).
34. Prefill from timepoint tokens has no source — closed (E1: nothing prefilled; decision 14; correction 9).
35. `--track_interval_min 30` with no fixture — closed (E1 test types 30 into the field).
36. Whether a blank interval omits the flag — closed (E1: it does; decision 14).
37. Option values come only from §5.6 — closed (E1 table; D1 parser choices).
38. Disabled reasons; nanowell mode source — closed (E1: `disabled=` callables on `remote_name` and `nanowell_on`).

## E2

39. Force is a choice, not a tick — closed (E2 wording: "Redo it"; corrections 3 and 16).
40. No pre-run summary; who calls `finished_here` — closed (E2: `PipelineRunner._finished_here`, a run-log line before staging; Choices made 7).

## F1

41. `write_export` signature and caller — closed (F1; correction 21).
42. `geff.write` unverifiable — closed (F1: run against geff 1.3.1, zarr 2.18.3, networkx 3.4.2; recipe recorded).
43. `write_nx` recollection — closed (F1: `geff.write` is the function in 1.3.1; there is no `write_nx`).
44. Corrected or raw positions; metadata; zarr into the archive — closed (F1: corrected; `extra["allwell"]` via `model_copy(...).write`; temporary directory then `atomic_zip`; Choices made 9).
45. `ctc_rows` input and line format — closed (F1: one field's link rows with derived columns; `"<id> <start> <end> <parent>\n"`).

## C3 / C4

46. `label=None` handling and the return value — closed (C3: all cached wells; returns the unreadable wells).
47. How the projector finds `out_dir`; file-stem spelling — closed (§9.6 preamble: `ctx.state.dataset.data_dir`, canonicalised stems).
48. Once-per-load notification dedupe — closed (C3: `take_unreported`, tied to the memo entry).
49. Use `resolve_identity_column` — closed (C3 names it and the text helpers).
50. Memo bound vague — closed (C3: `MEMO_MAX_ROWS = 2_000_000`, eviction rule; Choices made 12).
51. `load_dataset` and `_register_cache_projectors` exist — closed (C3 uses both; registration made conditional on the feature).

## C5

52. Argument types, `source` values, units of `hours` — closed (C5 signature and `Interval`).
53. `started_at` handling; `uneven` for that source — closed (C5: the shared `recorded_hours`; `uneven` computed for both dict sources).
54. Reuse or lift the Nanowells helpers — closed (C5: lifted to `review/domain/acquisition_time.py`; correction 11).

## H4

55. `read_record` looks in the wrong folder — closed (H4: `read_acquisition_record(data_dir)` tries both candidates).
56. Which timepoint's pixel size; non-square tolerance — closed (H4: all must agree to 0.1%, square to 0.1%; Choices made 11).
57. Column list, units and labels — closed (H4 table).
58. Uneven interval, partial knowledge, `Units` types — closed (H4: `Units` dataclass, notes, four label cases).
59. Test file names and lane — closed (every row names its file and lane; correction 19).

## C6

60. `carry_track_files` return type and extra parameters — closed (C6: `list[str]`, no `keep_timepoint` or `plate`).
61. Whether the edits file names a well — closed (C6: it does not (L1); copied as it is).
62. Subset's rule from `plan.filt`; channels — closed (C6: all three filters `None`; Choices made 13).
63. Concatenate: which wells, which dataset — closed (C6: every well of either source with track files; never carried).
64. Validate: codes, severity, text, layering — closed (C6 table; reads through `pipeline.track_tables` only; Choices made 14).
65. Merge plates call sites — closed (C6: beside both `carry_nanowell_tables` calls).

## C11

66. The preservation rule was left to the implementer — closed on the pipeline side by the current C11 text and decision 16; found incomplete for remote runs and closed by correction 22 (`services/remote_fetch.py:1529-1531` replaces the local file).
67. Batched runs write the info per batch — could not verify that claim; the current C11 writes the block in `write_pipeline_info`, which `main` calls once before the image work, so no per-batch merge is specified or needed for the block.

## Closing remark of the report

68. "No row is fully implementable as written" — closed for the rows of §9.5–9.6; four facts are named as unverified at the end of the corrections file.
