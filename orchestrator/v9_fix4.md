# V9 round 5 (Opus REJECT of zstack/v9 3b9d45cab): one voxel/spot rule

Work on zstack/v9 from 3b9d45cab (merge origin/zstack/pr-next first).

Must fix
M1+S1. ThreshCountOn counts VOXELS in a whole-volume dataset, spots otherwise. Today that is decided in three places
   (gating_compute.py:211 header 'voxel' if volume; channel_state_controller.py:1506-1509 quick_edit_cutoff_is_voxels;
   cell_gating/controller.py:1931 bank is COUNT_BANK and dataset_is_volume) and NOT in the scatter cut-cells notice:
   review/features/scatter/_messages.py:68-69 reads COUNT_BANK.quantity = "spot count" unconditionally, so a volume dataset prints
   "MCHERRY spot count > 4 kept 0 of 10 cells…" while the header says voxel count, the band "ON voxels". Make ONE rule (e.g. a function in
   review/domain/gating_state.py: bank_quantity(bank, volume) / bank_counts_voxels(bank, volume)) used by all four: header, quick-edit,
   Cell Gating box tooltip, scatter message. In a volume dataset the notice says "voxel count" (the wording the header already uses; no new
   words beyond that). Add a volume case to the scatter message test asserting the exact sentence.

Should fix
S2. "the 3-D spot column exists only in a volume dataset" is decided again in gating_compute.gate_table_headers (:216) and
   review/data/metric_labels.py:63. One metric_registry helper (column exists here: volume or metric not in VOLUME_ONLY_METRICS) used by
   headers, cells (_bank_column_exists_here) and metric_labels.
S3. quick_edit_cutoff_tip (channel_state_controller.py:1500) hand-writes `active_metric == "smfish_spots3d"`: make it a table walk (a
   per-bank tooltip field, or a dict keyed by bank.kind), with the voxel variant from the M1 rule.
S4. ARCHITECTURE.md:6891-6897 and the CutoffBank docstring (gating_state.py:142-145): the list of what a further cutoff needs is
   incomplete. After S2/S3, list truthfully what remains: a header entry at the matching _COUNT_CELL_TEXT position (unless S2 derives it),
   its sidecar key in pipeline/zstack_record.has_user_gating:288 (which names thresh_count_on / thresh_spots3d_on by hand — better: derive
   it from the bank keys if pipeline may import that, else say so; note pipeline must not import review), the quick-edit tooltip (unless S3
   derives it), and "the metric must exist" (MetricDef, COLUMN_METRIC_CHANNELS, ChannelState field, data_loading detection,
   VOLUME_ONLY_METRICS / NO_COLUMN_TIPS as needed).
S5. Add the cached-box tooltip test: copy /tmp/claude-0/s/965629431244/scratchpad/test_zz_review_cached_tip.py into the right test file
   (plane → volume on the same box object), plus the reverse (volume → 2-D). Mutation: setToolTip back inside `if channel not in edits:`
   must fail.
S6. The dead-edit sweep's _bank_column_exists_here call (controller.py:1975) survives `if True else set()`. Test a volume → 2-D switch
   that leaves a dead spots3d edit, or write at the site why it is equivalent today.
