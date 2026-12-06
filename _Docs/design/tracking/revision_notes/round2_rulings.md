# Rulings on the seams the second dry run found between sections

These settle the points on which independently rewritten sections disagree.
Each section's writer applies the ones that touch its rows.

1. **Field token.** On disk (links, tracks, record keys, edit operations,
   bundle, frame checksums) and in `WellTracks`, `fov` is the raw token exactly
   as the pipeline writes it in the per-cell CSV (for example "001"). The join
   normalises both sides only inside the merge, on a temporary key; nothing
   stored or returned holds a normalised field. Operations, previews and
   "field 001" in user text use the raw token.
2. **`WellTracks`** is a frozen dataclass with exactly: `well`, `record` (the
   parsed record dict), `links`, `table`, `field_states` (fov -> state),
   `deleted` (frame of addresses removed by edits), `ops` (the operations read
   from the edits file), `edit_report` (`EditReport` from
   `review/domain/track_edits.py`: `applied`, `not_applicable` with reasons,
   `stale`, `unknown`, `problem`). There is no `edit_counts` and no separate
   state object; counts are read from `edit_report`. `apply_track_ops` and
   `withdraw_track_ops` return the `edit_report` of the store's rebuilt entry.
3. **Field status in the record** is one of `tracked`, `skipped`, `failed`
   only. Whether a field was split at gaps is its `gaps` list; whether it was
   tiled is its `tiling` object. A failed or skipped field carries `reason`
   (never `error`). In a failed or skipped field: `timepoints` is the list
   found if frames were listed, else `[]`; `gaps` `[]`; `shape_px` null;
   `labels_digest` the digest if the labels were readable, else null; `drift`
   `{}`; `tiling` null; counts 0. In provenance, `weights_hash` and
   `trackastra_version` are null when they could not be read. Review adds the
   derived states `stale` and `unverified` to `tracked`; "usable" means
   `tracked` or `unverified`.
4. **Provenance keys** are C10's: `mode`, `model`, `drift_correction`,
   `weights_hash`, `trackastra_version`, `frame_interval_min`,
   `nuclear_token`. Modes are `greedy`, `greedy_nodiv`, `ilp`.
5. **Signatures used across sections** are the defining row's:
   `track_table(cells, *, well_timepoints, fields, edge_margin_px)` (C8);
   `field_digests(out_zip, *, schema, sep)` (C2);
   `load_well_tracks(out_dir, well, *, schema, sep)` (C3), whose Review callers
   read `ctx.state.dataset.pipeline_info["schema"]` and `["separator"]`.
   `ctc_rows(links, timepoints)` takes the well's ordered timepoints.
6. **The synthetic dataset (J13)** is built with those signatures and keys;
   its second field has non-zero cumulative drift; its raw frames are uint16;
   `append_ops` is not used to build its optional edits file with incomplete
   operations: the builder writes complete operations (id, source,
   written_at).
7. **`append_ops`** fills a missing `id` and `written_at` itself and rejects
   an operation with no kind or address; callers need not complete them.
8. **Viewer handles.** `current_cell() -> tuple[str, str, int] | None` is
   `(fov, timepoint, nucleus_id)`; `focused_track() -> tuple[str, int] | None`
   is `(well, track_id)`. The edit row is registered as
   `_tr_viewer_edit_row`, object name `TrackViewerEditRow`. The viewer has no
   `reload()`.
9. **One refresh path.** `apply_track_ops` and `withdraw_track_ops` (L10) do,
   in order: write through the persistence module;
   `track_store.invalidate(out_dir, well)` (defined in C3);
   re-project the well's track columns; call
   `controller.tr_refresh_well(ctx, well)` (defined in section 9.7), which
   recomputes the page's data for the well, keeps the focus if the focused
   track still exists (calling `set_track` again) and clears it otherwise, and
   redraws. L10 defines no second refresh routine.
10. **A step across a skipped timepoint is not counted** in `path_px` or
    `mean_step_px` (C8), before and after an edit. A `link` across a gap joins
    the tracks and leaves the path length the sum of the counted steps.
11. **Exit codes of `python -m pipeline.tracking`.** 0: finished; 3: wrote a
    record in which every field is skipped; anything else, including
    argparse's 2: failure. The launcher reads the record as this run's only
    after 0 or 3.
12. **The edits file** is written only by `append_ops` and `remove_ops` in
    the persistence module, which only `apply_track_ops` and
    `withdraw_track_ops` call. Section 5 wording follows this.
13. **Deterministic files.** The gzip tables are written with an empty header
    filename and zero mtime so the same table gives the same bytes from any
    process.
14. **Moved helpers keep their signatures.** `_is_nuclear_filename` moves
    with its positional signature unchanged.
15. **`--tile_max_cells`** reaches `track_well` and `track_field(max_cells=)`,
    the key, and the record's `parameters["tile_max_cells"]`.
16. **`check_ids_fit`** is called in `track_field` after the labels are read;
    a field that fails it is `failed` with the message as `reason`. There is
    no `export_refused` key.
17. **Order.** Section 4 is the one place order is stated. A test that needs
    a later row lands with the later row, and each specification says so
    ("this test lands with X"). L10 comes before L7; L5's tests of the
    discard action and of the session states land with L6 and L10; the
    command-line tests of A4 and A5 land with B8; B4's no-link-across-a-gap
    test lands with B8; `weights_path` is defined in A4 with no dependency on
    B3; `well_timepoints` is defined in B1's commit; K2's gap test lands with
    L2; D6 follows E1; J10 is split so that J5 depends only on the focus
    state, not on the viewer.
18. **Design conflicts.** *Correct tracks…* is in the page's band, not in the
    viewer. Hover tooltips and hover thickening are not part of this work.
    The rail icon is `move`. DESIGN.md is changed to match.
