# N6 round 2 (Opus REJECT of zstack/n6 41f20795b)

Work on `zstack/n6`, starting from 41f20795b. First merge the current `origin/zstack/pr-next`. Push `origin zstack/n6` after each commit.
`ALLWELL_TEST_WORKERS=1` throughout; never run a whole lane. Before each commit, check that `git diff origin/zstack/pr-next --stat` lists only N6's files.

1. **(Blocking) Share the dashed outline drawer; do not copy it.**
   - Move `review/features/image_browser/review_image/renderer.py:987 look_only_dash_mask(h, w)` into a root shared Qt-free module, wherever CLAUDE.md §3 places a drawing helper that two panes use. That is probably `domain/` or a new small module beside the footprint code; decide by §3's rules and say why in the commit.
   - Make `renderer.py` (its call around :1080), `review/features/image_browser/image_table/image_compose.py` (:57, :474) and `analyze/nanowell_preview.render_crop` all call it.
   - Delete `DASH_PERIOD_PX`.
   - The Review sites must draw byte-identical pixels to before. Prove this with an oracle comparison against the old function in the test, as CLAUDE.md "Finding where a lane's time goes" asks of an optimisation.
   - If the module is a new root package, add it to `tests/_repo_scan.PACKAGE_ROOTS`.
   - Strengthen `test_a_footprint_outline_is_drawn_dashed_and_a_two_d_outline_whole` so it asserts the exact pixels the shared mask selects, not merely "some of the ring" (§7.8 rule 1).
2. **Test that the preview calls the production segmenter.**
   - Add a test that patches `nm.cellpose_volume_segmenter` to record its arguments and asserts it was called with the job's resolved plan (the plan's anisotropy and method).
   - Add a second case where it raises ImportError, and assert that the "Cellpose cannot load" fallback measure received `volume=`.
   - Mutation that must fail: replace `nr._production_segmenter(settings, px, volume)` (`pipeline/nanowell_preview.py:249`) with `nm.cellpose_segmenter(...)`.
3. **One function for the locating plane, and a test of it.**
   - `(considered, plane) = tile_planes(z_spec, frame)` in `pipeline/nanowell_tiles.py`, used by `TileReads._record` (:496-497) and by the preview's `_volume_inputs.planes` (:376-377).
   - Fix `volume_planes_of`'s docstring to match.
   - Add a test whose stand-in segmenter reads `lowhigh` or `VolumeMeasure.locating`, so that making `planes` return position 0 fails it.
4. **The engine name.** The run's nanowell path sets `segmentation_method = "cellpose_labelfree"` (`pipeline/cli_args.py:950`). Pass the same value through one constant that both the CLI and `services/nanowell_preview_job.py:146` use, and drop the `"a:b"` round trip for `z_range_index`.
5. **The unreachable refusal.** A missing plan is a programming error. Raise `ValueError` with the run's sentence or a terse internal message, delete the user-facing sentence, and update `test_a_volume_preview_without_a_plan_is_a_refusal` to match.
6. **The no-Z-step wording, for a Cellpose engine.**
   - The note "volume_method: 3d asked, linked used (no Z step)." carries an internal option name, and for Cellpose "linked" means each plane is segmented and stitched.
   - In `pipeline/zstack_volume.py` (`plan_volume`'s fallback text, about :316-318), word the fallback reason plainly, for every engine, through one function.
   - Proposed wording, for the user to approve; list it verbatim in your report:
     - Cellpose: "Cellpose in 3-D needs the Z step, so each plane was segmented and stitched into 3-D cells."
     - Other engines: "The 3-D watershed needs the Z step, so each plane was segmented and the planes linked into 3-D cells."
   - Keep the machine-readable `fallbacks` record unchanged.
   - Find every test and doc that quotes the old sentence and update them.
7. **For N10 (do not do it; say in the report whether you saw it):** the run keeps the locating-plane slice as a Volume run's crop labels (`nanowell_run.py:1480`, `labels[vol.measure.locating]`), while the preview shows footprints (Q64). I am raising this with N10.

Report: the sha, per-item evidence (each mutation's failure message verbatim), test counts for the files you touched plus the guard family as a set, ruff, and every new or changed user-visible sentence verbatim.
