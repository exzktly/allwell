# Gaps-report points for §9.9, §9.10 and the whole document

"L1" etc. are row blocks of s99_910.md; "§4", "§9.0" are s4_s90.md;
"sec5 #n" is entry n of s99_910_sec5.md.

## Whole-document checks

- (a) Row ids and the Counts line — closed: every id L1–L10, U1, G1–G3, P1 has a block; §9.0 rule 2 carries the script that derives the line (it reproduces the tracker's current line).
- (b) §4 never names C11 — closed: §4 phase 5, after D1.
- (b) J2's help topic before G1's heading — closed: §4 phase 2 lands "J2 + the first part of G1"; G1 gives the heading (`### Cell tracking`, after `### Nanowells`), the `SECTION_BY_PAGE` and `README_SECTION_FEATURES` entries.
- (b) J12 tests the corrections summary before L7 — closed: §4 phase 3 puts J12 after L10.
- (b) Nothing builds the *Correct tracks* button — closed: L5 (menu button on the band, four actions).
- (b) Which field is sent with no track focused — closed: L5 "Which field"; sec5 #5.
- (c) §9.0 omits preflight, trailer, push cadence; "update the counts line" — closed: §9.0 rules 2, 8, 9, 10.

## L1

- Checksum spelling, CRC base, `frames` key, type of `frame_checksums`, how many archives are opened — closed: L1 (the string is C2's `frame_checksum_text`; `frames` maps timepoint to that string, the fov is the cell's; `dict[(fov, timepoint), str] | None`), L2 step 2 (one listing per load); sec5 #20.
- "Touched cells" — closed: L1 "Touched cells" (a cut marks the child and the former parent).
- Not-applicable reasons — closed: L1, seven `REASON_*` constants with exact text.
- `STORED_AT` / registry / `reset_scopes` — closed: L1 states the file joins none of the three and why, and which guard holds each.
- Unknown ops on rewrite, duplicates on a second Apply, the two meanings of `out_dir` — closed: L1 (`append_ops` keeps unknown ops and keys, drops an identical op), shared names block (`out_dir`).

## L2

- `step_px` and the path columns stale after a correction — closed by §9.1a decision 4 and C7's rewritten `derive_track_columns`; L2 step 4 states the call.
- No field shape in the record for `left_field` — closed by C7/C10's rewritten `track_table(cells, well_timepoints=…, fields=…)`; L2 step 6 states the call.
- `track_edited` not in `describe_columns` — declined for `describe_columns` (the column is derived in Review and written to no file, so the writer's roster must not list it); closed in L2, which says so, and sec5 #2.

## L3

- `labels` / `images` arrays or callables, and the Review loaders — closed: L3 takes `in_zip`, `out_zip` and reads with B1's `list_well_frames` and `read_field_stacks`; no `ctx`, no cache.
- Nuclear channel not identified — closed: `record["parameters"]["nuclear_token"]` (C10 as rewritten), L3.
- `y`/`x` raw or corrected — closed: L3 files table (image coordinates, corrected minus drift); sec5 #6.
- Dtypes, `bundle.json` fields, missing timepoint, empty parent — closed: L3 files and keys tables.
- Test file names — closed: every row block names its `tests/test_tracking_*.py` file and lane.

## L4

- `motile_tracker.__version__` — closed: L5 `CHECK_SNIPPET` uses `importlib.metadata.version`.
- Exact `geff.write` and `geff.read` calls — closed: L4 "The calls", run in a real window.
- Export paths — closed: L4 (`<dir>/tracks.geff`, `<dir>.parent/segmentation.tif`).
- Label values are node ids, int32, overflow — closed: decision 7 (now run, sec5 #18), L3 `BundleRefused` on `max_node_id > MAX_EDITOR_NODE_ID`, L7 decoding.
- `done.json` fields — closed: L4.
- Two parents in returned `links.csv` — closed: L4 (one row per parent), L7 step for it.
- Which edit `--self-check` makes — closed: L4, five steps.
- `name` for `add_tracks`, the temporary GEFF, the error report — closed: L4 (`launcher_error.json`, exit codes).

## L5

- No settings dialog — closed: L5 (*Set Motile Tracker location…* in the menu); sec5 #10.
- "Images not on this machine" — closed: L5 disabled sentences and `bundle_sources`.

## L6

- Environment — closed: L5 `child_environment` (exact variable list). Could not verify: which variables a frozen build of this app actually sets; the list is from PyInstaller's documented behaviour and the app's own `MPLCONFIGDIR`.
- Detach flags, stdout/stderr — closed: L6 (a `QProcess` the controller owns, not detached; merged output to `launcher.log`).
- Process exit not watched — closed: L6 states table (`finished` signal; exit 0 without `done.json` is `failed` with its own text).
- Cancel, poll interval, dataset change, quit, restart — closed: L6.
- "Cleared first" deletes an unapplied return — closed: L6 (never overwritten; offered until applied or discarded).
- UI states — closed: L6 (idle, starting, open, returned, failed; cancel returns to idle).

## L7 and L8

- Changed parent: cut plus link or link only — closed: L7 algorithm and worked example.
- Bridging link on delete — closed: L7.
- Links touching deleted, changed or added cells — closed: L7, with decision 8a for changed masks.
- Op order — closed: L7 `to_ops`.
- Two parents — closed: L7 (`links_not_importable`).
- Label decoding — closed: L7 step 1.
- UI differs from DESIGN.md — closed: L7 uses `widgets.notice.Notice` with *Apply* and the close symbol as Discard (a Notice has one action button), five counts, no "division set"; U1 notes where DESIGN.md differs.

## L9

- The spec already ships `review` — closed: L9 adds nothing to the spec; `launcher_path()` lives in `_motile_env.py`; test and Break-it rewritten. Could not verify: a frozen build was not made here.

## U1, G1, G2, G3, P1

- G1 heading, level, parent, `README_SECTION_FEATURES` — closed: G1.
- G2 references — closed (kept).
- P1 has no procedure — closed: P1, seven steps, where output goes, the threshold rule; needs `--tile_max_cells` on B8 (sec5 #21). Could not verify: no host here, so the commands were not run.
- ".aw_* folders" — closed: sec5 #5; U1 note.

## Not verifiable here, stated in the rows

A person editing by hand in the window; Windows and macOS; a frozen
build starting the launcher.
