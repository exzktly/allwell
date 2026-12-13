# I16 round 2 (review REJECT of zstack/i16 f201cd0d0)
1. "Too many open files": pipeline/ome_explode.py ~1718 wraps a position's whole timepoint loop in
   `with _files_open(series):`, opening every companion of the position at once (tubhiswt: 86; the packed path passes
   series0, the whole plate's series, so every position opens every file; each worker holds its own set). Reproduced:
   tubhiswt with RLIMIT_NOFILE=64, workers=1 -> base converts, HEAD fails OSError Errno 24 (script
   /tmp/claude-0/s/965629431244/scratchpad/ulim.py). Fix: scope the open to ONE member — pass _files_open only the pages
   that one (t, c) member reads (the Z pages _series_page resolves for _position_planes) and wrap only the _encode_member
   call, so at most `depth` files are open per worker. Test: lower RLIMIT_NOFILE (POSIX only; skip elsewhere, restore it
   in a finally) below the companion count — e.g. ~40 single-plane companions with the limit ~30 — and convert
   successfully with no closed-file warning. Prove it fails on f201cd0d0.
2. The test cannot tell a fix from hiding the warning (an inner warnings.filterwarnings("ignore") would pass it). Spy on
   tifffile.FileHandle.open and assert at most one open per companion per member (measure the reopen itself).
