# G2 round 3 (Opus REJECT of zstack/g2b e635bc493 — small)

Work on zstack/g2b from e635bc493 (merge origin/zstack/pr-next first: it moved to 88394caeb). Follow round_brief.md.
R1. The memory model undercounts the seam blend. Measured whole blend (_blended_loader("seam:0"), four uint16 2048² tiles, one
    2048² seam tile; script /tmp/claude-0/-home-user-allwell/d14424ed-93a8-5454-9af6-eff5ec299f1a/scratchpad/blendmem.py), peak
    above inputs: 871 MiB at 11 planes, 1,031 MiB at 21 (output float32 176/336 MiB); a fixed ~695 MiB (~166 B/px) is fused_crop's
    per-tile sampling geometry (u, v, w float64 n² per tile = 96 B/px) plus gx/gy/weight/ramp temporaries and map_coordinates
    copies. SEAM_BLEND_BYTES_PER_PX = 8 is wrong. Either (preferred) cut the fixed part (float32 geometry where the result stays
    byte-identical in 2-D — prove it with the 2-D oracle; release temporaries) and then set the constant from a re-measurement,
    or set it from this measurement (~170 B/px). Count the blended output at 4 B/px/plane (it is float32; _stack_bytes assumes the
    file itemsize). Re-run blendmem.py and report before/after. Correct ARCHITECTURE: your "712 → 34 MiB" figure was a 100×100
    site crop; state the seam-tile figures and what they measure.
R2. seam_tile_estimate is the mean over lattice phases, not an upper bound (fixture A01: counts by phase [0,0,0,0,3,3,6,7], estimate
    2). Orchestrator decision: take the MAX over phases (a cost is stated conservatively) and say "up to" in the card sentence;
    fix the docstring and ARCHITECTURE ("upper bound" becomes true). Test with that fixture.
R3. The seam surround `template_half(diameter / 2 / px) * px + 0.5 * pitch` is written at nanowell_run.py ~1965 and
    nanowell_parallel.py ~463: one helper in nanowell_seams (e.g. seam_surround_um(diameter, pitch, px)) called by both
    (the test's independent oracle copy stays).
Wording (report verbatim; the user approves): the card's tile-scope sentence must not read "for 10 tiles (seam tiles included)
in 2 wells (4 tiles × 11 planes)" — make the counts reconcile, e.g. "for up to 10 tiles (8 placed and up to 2 seam tiles) in
2 wells (4 tiles a well × 11 planes)". The drift sentence drops "(of N in the well)" when every tile was sampled.
Run the six G2 test files, the guard family, ruff.
