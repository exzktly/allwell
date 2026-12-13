# V1b round 3 (re-review of 1ff259488: ACCEPT WITH SMALL FIXES)

On zstack/v1b from 1ff259488. One commit, push. ALLWELL_TEST_WORKERS=1; touched files + guard family; ruff. Mutations
on copies, restored by cp. NOTE: zstack/v1c, v1d, v2, v3 are built on top of this branch; keep the change small.

1. pipeline/zstack_record.py outputs_none (~713-716) checks both sidecars with any(...); the tree's rule is the output
   folder's own sidecar wins and the parent's is used only when the own one is absent
   (pipeline/auto_threshold_pass.py::_sidecar_path, review/domain/viewer_state.resolve_pipeline_info_path). Take the
   first sidecar that exists by sharing _sidecar_path (both in pipeline/). Test: out/pipeline_info.json from a later
   2-D run (z.outputs null) beside a dataset-root sidecar from an earlier volume run → outputs_none False (today
   True, so a 2-D well whose archive is gone reads complete instead of csv_only).
2. services/remote_fetch_verify.py:92 (`and not outputs_none(out_dir)`) has no test — reverting it leaves everything
   green. Add a test (a fetched volume output with the z block and no <well>_out.zip passes verification; the same
   without the z block is reported), and prove the revert fails it.
3. read_input_record's docstring says "a run reads the file once" — untrue (resolve_volume_plan, plate_kept,
   block_arguments each read it). Say "the one reader of it".
4. ARCHITECTURE: the remote paragraph names only list_remote_outputs; also name the in-stream Fetcher
   (remote_fetch.Fetcher._fetch_one returns before pulling the CSV when <well>_out.zip is missing) and say a later
   row (V12) handles remote volume runs before V10 offers them.
