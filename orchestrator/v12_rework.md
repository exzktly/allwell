# V12 rework after V4 (V4 accepted on zstack/v4 e66104824: volume runs write <well>_out.zip; outputs "stacks";
# the legacy "none" reading is gone). Reviews of V12 r2 (f3134b0ed) and V4 r1 both said: remove V12's remote no-archive
# machinery rather than re-key it; never key anything on `--z_handling volume` alone.
Branch: create zstack/v12b from origin/zstack/v4 (e66104824). Do NOT merge zstack/v12; read it (origin/zstack/v12
f3134b0ed) for its test harness only. The integration branch already has P20's well_of_csv work pending on zstack/p20 —
do not re-create well_of_csv / wells_with_csvs unification here (P20 owns it).
Build on zstack/v12b:
1. tests/test_remote_volume_runs.py, re-pointed at V4 volume runs: a remote whole-volume run's <well>_out.zip (stacked
   _labels / _tophat TIFFs, overlay PNG) and CSV flow through spawn, fetch, end-of-run retry, the listings
   (list_remote_outputs, list_completed_wells, find_leftovers), reuse preflight and Resume exactly like a 2-D well's;
   the fetched archive's stacks read back with their acquisition plane tags intact (pipeline.zstack.read_plane_indices).
   FakeRemote / offline_transport only; never spawn ssh/rsync. Join REMOTE_FILES in tests/_lanes.py.
2. The remote manifest (services/remote_manifest.py and the mirror in tests/test_remote_runner.py) includes every
   module a volume run imports on the host (pipeline/zstack_volume.py, zstack_cells.py, zstack_quantify.py, zstack_link.py
   if present, …): check by importing process_microscopy's volume path's closure, and add a test if the existing manifest
   test does not cover it.
3. One sentence in README_WellViewer.md and ARCHITECTURE.md: a volume plate measured by an earlier build of this work
   (no archive) is recomputed when resumed or re-run, gaining its masks.
Report test counts and Break-it (e.g. drop zstack_cells from the manifest; make the fetch skip a volume well's zip).
