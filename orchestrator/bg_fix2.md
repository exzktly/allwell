# bgmesh round 3 (Opus REJECT of zstack/bgmesh d615af634). Reviewer scratch: scratchpad/rv/ (diff_cli.py, argv.py,
# e2e_refusal.txt, form_vs_cli.txt). Work on zstack/bgmesh from d615af634; rules impl_brief.md.

B1. Remote CLI drops --pixel_size_um unless --z_handling is given (services/pipeline_service.py::_emit_z_flags
    lines ~73-91), but resolve_background_radius reads it for robust_mesh. Emit --pixel_size_um whenever it is
    set (outside the z gate), so local and remote resolve the same radius. Fix --pixel_size_um help to:
    "The XY pixel size in micrometres, for a whole-volume run (--z_handling volume) and for robust_mesh's default
    background radius. Absent: the acquisition record's." Replace the membership-only guard with a ROUND-TRIP
    test: for each CARRIED_OPTS flag (one at a time, with any companion flag it needs), vars(parse(cli)) ==
    vars(parse(remote_argv)) for that destination; builder-gated flags in an explicit roster with reasons.
B2. F4 half fixed: use the phrase and absorb the radius keys under pixel_size_um whenever NEITHER side's radius
    was typed (source "scaled" or "default", or no block with the value == DEFAULT_BACKGROUND_RADIUS_PX).
    End-to-end test: plate with no record, run 1; write record 0.202; --incremental run 2 -> refusal lists only
    the pixel-size phrase and the radius phrase (or radius absorbed), never --tophat_radius_*.
    Same with --pixel_size_um typed and prior at the 100 px default.
B3. Run-log line: for methods other than robust_mesh, source "default" reads
    "(the default; only Robust local mesh scales with the pixel size)"; keep "(default, no pixel size recorded)"
    only for robust_mesh without a pixel size. Add a sliding_disk-with-record row to the log test.
B4. --no_save_tophat, --nanowell_segment_scale, --background_dir: carry each through the remote CLI (the runner
    already de-duplicates --no_save_tophat; for --background_dir, if the runner cannot stage a typed directory,
    reject it on the remote CLI with a parser error naming the flag instead). Fix their NOT_CARRIED reasons /
    remove them from the roster. Round-trip test covers them.
B5. Playground: reuse stated_scale's order (typed/sidecar-recorded, then record) — or better, when the dataset
    was run with this method, open on the sidecar's background_radius.radius_px. Fix the docstring. Test with
    sidecar z.pixel_size_um 0.5, record 0.202, recorded radius 120 -> opens on 120.
Non-blocking, do them: radius_typed only when the value differs from st.radius (test with editingFinished on an
unchanged box, then a dataset switch); README "100 px gives about 33 px" -> the current rule's numbers.
Pre-existing builder gating (lone --pos_control_well, lone --nanowell_pixel_size_um, --min_nucleus_area_px 0):
make the remote CLI refuse each with the same error the local CLI gives (parser error), with a test each.
Report per item, mutation results, every changed string verbatim. Guard family as a set after the last commit.
