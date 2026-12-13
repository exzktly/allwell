# V4 round 2 (review: ACCEPT WITH SMALL FIXES of zstack/v4 5ef6497a2, base zstack/v3 4593a44bc)

Work on branch zstack/v4 (fetch it; commit on top; push to zstack/v4). Base for diffs: 4593a44bc.

1. Plane numbering is the acquisition index everywhere (the tracker's Q answer for P13: records store original
   plane numbers). (a) `review/data/effective_mask.py::read_label_frame` docstring and the ARCHITECTURE.md paragraph
   say "a stored page number": change both to "acquisition (original) plane index", which is what the tag
   `zstack_volume.Z_INDICES` holds and what the code looks up. (b) Add a test through `process_image_group` with
   `z_spec.with_kept([0,2,4,6,8])` (a Subset-cut dataset) asserting the label stack's indices tag is the
   acquisition indices and `read_label_frame(plane=2)` returns stored page 1 while `plane=1` is refused; check
   writing `plane_indices=pages` fails it. (c) Cross-row ruling: V3's `centroid_z_index` is on the stored-page
   axis (`zstack_cells.stored_page_position`) while the label tag is on the acquisition axis, so a cell's CSV Z
   index and its label-stack plane differ on a cut dataset. Move `centroid_z_index` to the acquisition axis
   (map the fractional stored-page mean through the kept index list by linear interpolation; an uncut dataset is
   unchanged). Leave `centroid_z_um` physically right: read what the record's `z_step_um` means (stored-plane
   spacing per the V3 spec) and compute µm so a cut dataset gives the same µm as the uncut one for the same
   cell; say in the docstring which step it uses. Test: kept [0,2,4,6,8], a cell centred on stored page 1.5
   reads `centroid_z_index == 3.0` and the same µm as the uncut run. Update the V3 spec lines in the tracker?
   No — do not edit the tracker; list the lines that now need rewording (around "#### V3", "stored page") in
   your report.
2. Duplication: `pipeline/io.py::save_volume_overlay` repeats `save_overlay`'s min/max→uint8 normalisation,
   3-channel stack and red painting. One helper (grey source + boolean outline mask → PNG) used by both; the 2-D
   overlay bytes stay identical (prove it with the existing 2-D byte-identity run). Move the per-footprint
   outline union into `pipeline/zstack_cells.py` beside `cell_footprints` (V5 and N5 will reuse it).
3. Review's Cell Gating Auto-threshold button (`review/data/auto_threshold.py::_open_image_at`) reads page 0 of
   each stack and gives a silently wrong number on a volume dataset (measured: {'gfp': 1.95}). Make it refuse
   when the dataset's z block says `outputs == "stacks"`, with the same sentence the pipeline pass uses when it
   skips a volume run (reuse that constant; do not write a second sentence), shown where the button reports.
   Test through the real button path.
4. Drop the `OUTPUTS_NONE` / `outputs_none` legacy branch entirely: no released version wrote "none" (only
   integration builds of this work did), and keeping it leaves an `--incremental` re-run of such a well
   archive-less and then reported `csv_only`. Remove the constant, `zstack_record.outputs_none`, and its three
   readers' branches (`pipeline/completeness.py`, `datasets/validate/validate_compute.py`,
   `services/remote_fetch_verify.py`), plus their tests; every volume record now expects an archive. Grep for
   any other "none" outputs reader.
5. README: one sentence that a whole-volume run writes no seeded-watershed intermediates (`_nuclear_points`,
   `_cytoplasm_*`), next to where the volume archive is described.

Run: the row's tests, the files naming what you changed (auto_threshold, completeness, validate, remote_fetch_verify,
zstack_cells, effective_mask, io overlay), the guard family as a set, ruff. ALLWELL_TEST_WORKERS=1. Report Break-it
mutations for 1(b), 1(c), 3.
