2026-12-31 10:20 UTC: A21 + C23 being built by Sonnet on claude/quality-a21; then an Opus review.
2026-12-31 11:00 UTC: A21 + C23 built at 177d23907 (claude/quality-a21); Opus review going on. On ACCEPT: whole selection, merge.

## 2026-12-31 11:10 UTC: first review at 177d23907 REJECTED both rows (code right; a broken stub, an incomplete list, missing tests). Fix by Sonnet ad8dd16f1a824ddb7 when a fix slot frees (A11 and A24/A25 hold both). Same branch claude/quality-a21. Then re-review by Opus ad087814ff1732b53.
Fix list:
1. tests/test_agent_batch_export_modes_app.py:153 stubs _save_figure with "no room": return Outcome(False, "no room"). Run it with -m "" -k test_saved_plots_get_every_figure. Search all full-app tests for other stubs of the save.
2. C23 list of text-decided outcomes is incomplete. Convert nanowell/table_frame_compute.py:233 ("have no image" in source.reason; written at full_montage_compute.py:132): rewording it silently drops the note on missing tiles, no test notices. Convert analyze/run_problems.py:67 (_numeric_section, startswith) and use the constant ALLOCATION_GRANTED at analyze/scheduler_test_dialog.py:102 and analyze/agent_connection.py:93, or list each with its reason. List: _array_key.py:97, domain/plate_map.py:279, domain/z_view.py:807, job_queue/row.py:120. Also convert the two "cheap" ones the builder named (cell_inspector/collect.py:75, stats/_report.py:85) if each is a few lines.
3. Queue: let JobQueue._repair_after_load record the ids it repaired, beside repair_notes, and read those; remove _stored_running_ids and its second read (services/job_queue may be edited for this). Test: QueueBridge over a corrupt, truncated file starts; a running job is journalled once, also when saved by an earlier version.
4. Tests that kill: plot_card_actions.py:167 default Outcome(False) -> True; batch export with some records refused and others filed (counts of both); a refused Redo does not mark the chip.
5. Chip: after a refused edit, a successful Redo leaves "Last edit not saved" (_refused is cleared only in _commit, editor_tools_view.py:929). Drive it; if true, clear it there too, with a test.
6. _dispatch_saved_png reads outcome.message inside the try that swallows: a handler returning anything else shows no toast. Make that a failure toast or let it raise in tests.
7. Text: README clause that Image Table and Cell Inspector say it on the status line, without colour; C11's Evidence (CopyResult, is_refusal, queue prefix, toned save) made true; docstring of test_a_record_the_gallery_refused_is_not_counted_as_filed; alignment at fig_clipboard.py:572-573.
(macOS "Copied as raster" ok=False surviving is C24's item 2: leave.)
2026-12-31 12:00 UTC: fix round started by ad8dd16f1a824ddb7.
2026-12-31 12:35 UTC: fix round done at d94e15326; re-review by ad087814ff1732b53.
2026-12-31 12:40 UTC: ACCEPTED at d94e15326; merged with a-gating on its branch; whole selection after a-gating ends, then merge.
2026-12-31 13:55 UTC: MERGED.
