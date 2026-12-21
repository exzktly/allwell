# K9 — the Motile Tracker round trip in 3-D

Build on branch zstack/k9 in /home/user/allwell/.claude/worktrees/k9 (from origin/zstack/pr-next). Read CLAUDE.md,
the tracker rows K9, K7, K8, K11, M7 and Q165, and /tmp/claude-0/s/965629431244/scratchpad/m7_report.md (M7 measured
the round trip headlessly; its scratch extension is in /tmp/claude-0/s/965629431244/scratchpad/m7work/ — read it, do not
copy its hard-coded scale).

What to build (review/features/tracking/bundle_compute.py, _motile_launcher.py, roundtrip_compute.py):
1. `write_bundle` on a whole-volume run: `_scatter` writes (T, Z, Y, X); the bundle is format_version 2 with `shape_vox`
   and the scale [1, z_um, y_um, x_um] read from the acquisition record by the shared Z-step rule (Q150: the record
   always wins; see the shared um-per-plane helper K5 introduced). `_sent_shape` returns 4 numbers on a volume.
   A 2-D run's bundle stays byte-identical to today's format 1 (test it).
2. An unevenly cut volume (kept planes not evenly spaced) is refused with BundleRefused and this sentence (Q165,
   approved): "Motile Tracker needs evenly spaced planes; this dataset keeps planes 3, 5 and 8." (plane list from the
   shared plane_list helper, original plane numbers). Today a volume crashes with an uncaught ValueError in _scatter:
   no path may raise anything but BundleRefused.
3. The launcher accepts format 2 and passes `scale=` to `add_image` and `import_from_geff`; format 1 unchanged.
4. `read_returned` accepts a 4-D return whose shape matches the sent shape_vox (today it rejects every 4-D return with
   SENTENCE_WRONG_SIZE).
5. `to_ops` splits a returned paint into one paint per plane, each naming its `plane_index` (original plane numbering as
   V5's apply_mask_edits expects), so V5 applies it; a 2-D return is unchanged.
Tests (fast lane where possible; one through the real roundtrip path on K11's volume fixture): a volume bundle's shape,
format and scale; the uneven refusal sentence; a returned 4-D labels file with a cut link, a deleted node and a cell
painted into a new plane reading back as "1 link removed, 1 cell deleted. Masks: 1 cell redrawn." and applying through
apply_mask_edits to exactly the returned cell; a cell that moves in Z across timepoints (M7's fixture had none — build
one); 2-D byte-identity. For each test name the wrong implementation it rules out and prove it by mutation. If
motile-tracker itself is needed, use M7's venv /tmp/claude-0/s/965629431244/scratchpad/m7venv under xvfb-run only in
a test gated like the other real-tool tests; never pip install into ~/.allwell-test-venv.
Docs: ARCHITECTURE.md (the bundle format section), README_WellViewer.md (Motile Tracker round trip, volume runs).
Any new user-visible string other than the approved one goes in your report for approval, not silently in code.
ALLWELL_TEST_WORKERS=1, run the touched test files, the guard family as a set, ruff. Never the whole lane. Commit
and push with `timeout 110 git push origin HEAD:zstack/k9`; push WIP early. Disk is limited: delete any
/tmp/pytest-of-root you create.
