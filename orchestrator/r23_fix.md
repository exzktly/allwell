# R23 round 2 (review REJECT of zstack/r23 150e4397b)
1. The BaSiC (`basic`) flat-field frames use the nuclear channel's recorded plane, not the channel's own sharpest plane.
   The run: pipeline/empty_well.py::_basic_flatfield_models -> _load_capped(..., blank=False) -> load_2d_reduced(...,
   blank=False) with NO focus_index -> pipeline/io.py ~305-306 held[best_focus_index(st, pages)] — the sharpest plane of
   that channel's own stack. Review: frame_load.reference_array's `if read is None and not blank: read =
   read_for_field(ctx, ZView.MEASURED, …)` returns the field's recorded best_focus_plane_index (chosen on the nuclear
   channel). Probe: /tmp/claude-0/s/965629431244/scratchpad/probe_r23.py (record says plane 1, pipeline samples plane 3).
   Fix: treat every None from reference_read as "own sharpest plane": `if read is None: read = _sharpest_read(ref,
   z_block, depth, kept)`; drop the read_for_field branch and the "no record -> None, left out" path. Fix the fixture:
   _expected_and_ctx records plane_index=oracle.plane_index, so right and wrong rules give the same bytes (§7.8 rule 2) —
   oracle tests must run with NO record and with a record naming ANOTHER plane (e.g. 1). Rewrite
   test_a_best_focus_plate_frame_with_no_recorded_plane_is_left_out_not_read_at_page_zero as such an oracle test.
   Correct the docstring and the ARCHITECTURE paragraph ("takes the plane the run recorded for the field").
2. With fix 1 no frame is silently left out. If any path can still return None (e.g. a decode failure), the view must say
   so (§7: degraded output must not look like good output) rather than show the raw frame as if uncorrected and cache None.
3. collect.py::flatfield_field_for caches basic under (chan, "basic", "", ()) — no well — but builds it from the current
   well (ctx.state.preview.fluor) and serves it to every well. Under mode == "basic" put the well in the key. Two-well test:
   each well's field is that well's.
4. PR-body note (no code): Segmentation's flatfield_field_for runs on the GUI thread (renderer.py ~417) and now decodes up
   to 8 frames x considered planes once per key; say so in ARCHITECTURE where the reads are described.
