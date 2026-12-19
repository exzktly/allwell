# G2 round 2 (Opus REJECT of zstack/g2b dda58ccd7)

Work on branch zstack/g2b from dda58ccd7. First `git fetch origin zstack/pr-next && git merge --no-edit origin/zstack/pr-next`.
Follow /tmp/claude-0/s/965629431244/scratchpad/round_brief.md (rules, tests, report). Note: row G5 is being built in parallel and also
touches pipeline/tile_register.py (lattice placement only); keep away from placement.

Fix every item:
F1. An unmeasured drift is reported as 0.00 px: the focus plane always contributes (0,0), so tiles_measured counts tiles that
    matched nothing and max_shift_px is 0.0 when no other plane matched (reviewer reproduced it on build_well(rows=1, cols=2) with
    stacks [flat 0.7, image, flat 0.7]: "by up to 0.00 px ... the median over 2 of 2 tile(s)"). Leave the focus plane out of
    max_shift_px; count a tile as measured only when it matched at least one non-focus plane; when no non-focus plane matched, use
    the "was not measured" sentence. Test through _plane_drift (or run_well) with exactly that input.
F2. Two mutations survive: (M3) recording an unmatched plane as (0.0, 0.0) in _plane_drift; (M6) dropping the "- fx, - fy" that
    brings a tile located on another plane to the focus plane. Add tests that kill both: an unmatched plane through _plane_drift
    asserting shift_px is None; a fixture where one tile's locating plane differs from the median, asserting the corrected shift.
    Replace (or keep, but do not rely on) the hand-built-block test.
F3. Memory: _blend converts each covering tile's whole stack to float64 (tile_register.py ~1074) and holds a float64 (Z,n,n) total
    (~1068); measured 1,863 MiB above inputs at 11 planes x four 2048² tiles (3,303 MiB at 21) against _stack_bytes' 184/264 MiB
    per thread. Convert one plane at a time inside the plane loop and accumulate per plane (float32 total per plane, or write each
    blended plane into the output as you go), so the peak is O(one plane x tiles) plus the output. Re-measure with tracemalloc
    and report before/after. Count the seam-tile blend in the tile-thread memory reasoning (_tile_threads_why /
    _locate_threads_why) so the worker cap reflects it. _plane_drift holds up to 9 whole stacks at once: stream them one at a time.
    The 2-D fused_crop must stay byte-identical (re-run your 2-D oracle comparison and report it).
F4. Tile-scope cost undercount: nanowell_parallel.py ~460 counts len(placed.placements) but seam tiles are now each segmented
    whole under --nanowell_segment_scope tile. Count the seam tiles in the estimate (preferred) with a test, so the figure is not
    silently low.
F5. "the median over A of B tile(s)": B is the sample, not the well's tiles. Say e.g. "the median over A of the 9 tiles sampled
    (of 25)" — or the clearest wording you can; report it verbatim (the user approves wording).

Run: tests/test_tile_register.py tests/test_zstack_nanowell_volume.py tests/test_zstack_nanowell_card.py tests/test_nanowell_seams.py
tests/test_nanowell_identity.py tests/test_nanowell_identity_run.py, the guard family, ruff. Report mutations M3/M6 now failing.
