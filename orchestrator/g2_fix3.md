# G2 round 4 (Opus REJECT of zstack/g2b 49500381b — one defect, small)

Work on zstack/g2b from 49500381b; merge origin/zstack/pr-next first (now 007688340+; merges clean). Follow round_brief.md.
F1. Non-square seam tiles are undercounted: _blend (nanowell_seams.py ~125-130) asks fused_crop for a square of side
    S = max(nw, nh), so geometry and the float32 output scale with S², but _tile_threads_why (nanowell_run.py ~2308-2315) passes
    pixels = img.size (h·w) to _seam_blend_bytes. Measured (scratchpad blendmem_rect.py in the session scratchpad
    /tmp/claude-0/-home-user-allwell/d14424ed-93a8-5454-9af6-eff5ec299f1a/scratchpad/): 2048×1536 11 planes 614 vs stated 462 MiB;
    600×450 60 planes 151 vs 90. Pass the seam tile's SHAPE; count working set and output at S²; when h ≠ w add the sub-rectangle
    copy at 4·Z·h·w (ascontiguousarray of a partial slice). Add a non-square case (600×450 and 2048×1536) to
    test_the_seam_blend_figure_covers_what_a_blend_holds_when_measured (it fails on 49500381b).
F2. The constant has no margin (1024² 21 planes: 198 measured vs 194 stated; 600² 60 planes: 126 vs 120).
Time: recomputing geometry per plane costs +26% (11 planes) to +28–47% (21) on a 2048² seam blend. Orchestrator decision: hold
    only w per tile (8 B/px a tile) and recompute u and v per plane (reviewer measured ~+8% then). Keep the 2-D bytes identical
    (the oracle), add a non-square tile to the oracle (its tiles are all square today, so swapping width/height in geometry()
    passes it), then set the constant from re-measurement over 600², 1024², 2048² and the non-square shapes with a margin, and
    state in ARCHITECTURE that it is per pixel of the blend's square. Report the time before/after.
README_WellViewer.md ~520-523: "With *Segment scope* set to the whole tile it counts tiles instead" → add "the placed tiles and,
    at most, the seam tiles blended for the nanowells on a seam".
Do NOT change the crop-scope card sentence (N7's, pending the user's approval).
Run the six G2 files + test_zstack_nanowell_threads + test_nanowell_parallel, the guard family, ruff.
