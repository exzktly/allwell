# R12 round-1 fix list (Opus review REJECT) and user rulings
Branch zstack/r12 at f84875a46. Merge claude/kind-hypatia-zqnzam (latest) in first.
1. A run with a handling that kept every well at page 0 (re-run of an earlier-version folder without Redo it; merge_z_block writes handling=max with page0_wells = every well) reads `Measured on: Max projection` / `Planes used: all 3`. Spec: `Plane 1 (earlier version)` when page0_wells covers every well with results, whatever the handling. Add `wells=` to pipeline_info_z_rows (orchestrator ruling: the signature change is accepted), passed from the tab's dataset; decide coverage against wells with results (reuse mixed_wells logic). In that all-page-0 case `Planes used` reads `1 of N`. Tests: (max, every well page-0) -> Plane 1 (earlier version) and Planes used `1 of 3`; (max, some wells page-0) -> Max projection (R15b adds the suffix later).
2. Remove the Z step fallback to the acquisition record (orchestrator ruling: Pipeline info reports what the run recorded) and its README sentence; a run that recorded no step reads `not recorded`. Test: block without step + acquisition with step -> not recorded.
3. User ruling Q80: for a converter-projected dataset (no z block, z_import present), `Z planes` shows the acquired plane count from the acquisition record (the count `Measured on` names). Test it.
4. Test the `volume` branch (`Whole volume (3-D)`) or drop it until the V rows; testing is preferred.
5. Read grid files only when info["z"]["handling"] is set (no reads for 2-D nanowell runs). Test it.
6. Use pipeline.zstack.plane_number instead of z_view._number.
A 2-D input run with a handling reading `Z planes: 1` is accepted (recorded and true).
Mutate each fix, record the failing test. ALLWELL_TEST_WORKERS=1 via scripts/test.sh. Do not push.
