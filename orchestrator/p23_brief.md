# P23 — a forced well's rows replace its old ones in an incremental run

Tracker row P23 in _Docs/Markdowns/Z_STACK_TRACKER.md (read it, and Q119, P12, P21's row). Base: origin/zstack/pr-next. Branch: zstack/p23.

Defect (pre-existing, reproduced by the P21 reviewer): `process_microscopy.py --incremental --force_wells C01` recomputes C01, but
`pipeline/io.merge_well_records` keeps C01's old rows and drops the new ones (log: "+0 row(s), merged"), so the force does nothing
and pipeline_info.json can describe settings C01's rows were not measured with. P12's refusal sentence (MIXED_INCREMENTAL_REFUSAL,
MIXED_RECOVERED_REFUSAL) recommends exactly --force_wells to escape a mixed incremental run, so today that advice is wrong.

Do:
1. Reproduce first with a script driving the real sequence through `tests` helpers (run_main as in tests/test_classical_seeding_follows_pixel_size.py):
   run 1 measures the plate; change a keyed setting (or the acquisition record's pixel size); run 2 with --incremental --force_wells C01.
   Print C01's row count/settings before and after. Then find every merge site that decides "old rows win" (local pipeline/io.py, the
   per-well settings sidecar, the remote fetch/merge path in services/ — search for merge_well_records and for the concept "keep existing rows"
   rather than the name only).
2. Fix: when a well is forced (or otherwise recomputed in full) in an incremental run, its old rows (and its per-well settings record) are
   replaced by the new ones; untouched wells keep theirs byte for byte. Do the same on the remote path if it merges separately.
3. Re-read P12's two sentences: after the fix they are true; leave the wording unless it is now inaccurate, and say so.
4. Tests: one drives the real sequence above and asserts C01's rows are exactly the new run's (row count and a value that differs between the
   two settings), the other wells' CSV bytes are unchanged, and pipeline_info.json / the sidecar describe the new settings. A remote-path test
   if the remote merges separately (offline_transport / the fake remote helpers, REMOTE_FILES roster). Break it: revert the merge change and
   watch the test fail with an AssertionError naming the rows.
5. Docs: ARCHITECTURE (the incremental merge paragraph) and README (Force these wells under Fill in what's missing) state the behaviour.

Follow /tmp/claude-0/s/965629431244/scratchpad/impl_brief.md for everything else (ALLWELL_TEST_WORKERS=1, guard family as a set,
ruff, never a whole lane, commit and push zstack/p23, the stat check before committing, report format).
